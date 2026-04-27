import io
import json
import os
import re
import textwrap
from datetime import datetime
from time import perf_counter

from django.conf import settings
from django.core.mail import EmailMessage
from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from PIL import ExifTags, Image
from reportlab.lib.pagesizes import A4
from reportlab.pdfgen import canvas

import google.generativeai as genai
from .models import IncidentReport, Region, ensure_dummy_data


ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".tif", ".tiff", ".webp"}
GIR_SANCTUARY_NAME = "Gir Wildlife Sanctuary"
GIR_SANCTUARY_GPS = {"lat": 21.1240, "lng": 70.8240}


def _has_allowed_extension(filename):
	if not filename:
		return False
	_, ext = os.path.splitext(filename.lower())
	return ext in ALLOWED_IMAGE_EXTENSIONS


def _to_float(value):
	try:
		return float(value)
	except (TypeError, ValueError):
		return None


def _gps_dms_to_decimal(dms_values, ref):
	if not dms_values or len(dms_values) != 3:
		return None
	degrees = _to_float(dms_values[0])
	minutes = _to_float(dms_values[1])
	seconds = _to_float(dms_values[2])
	if degrees is None or minutes is None or seconds is None:
		return None
	decimal = degrees + (minutes / 60.0) + (seconds / 3600.0)
	if str(ref).upper() in {"S", "W"}:
		decimal = -decimal
	return round(decimal, 6)


def _extract_drone_metadata_gps(pil_image):
	try:
		exif_data = pil_image.getexif()
		if not exif_data:
			return None

		gps_info_tag = next(
			(tag for tag, name in ExifTags.TAGS.items() if name == "GPSInfo"),
			None,
		)
		if gps_info_tag is None:
			return None

		gps_info = exif_data.get(gps_info_tag)
		if not gps_info:
			return None

		gps_lookup = {
			ExifTags.GPSTAGS.get(key, key): value for key, value in dict(gps_info).items()
		}
		latitude = _gps_dms_to_decimal(
			gps_lookup.get("GPSLatitude"), gps_lookup.get("GPSLatitudeRef", "N")
		)
		longitude = _gps_dms_to_decimal(
			gps_lookup.get("GPSLongitude"), gps_lookup.get("GPSLongitudeRef", "E")
		)
		if latitude is None or longitude is None:
			return None

		return {"lat": latitude, "lng": longitude}
	except Exception:
		return None


def _is_quota_error(exc):
	message = str(exc).lower()
	quota_signals = [
		"429",
		"quota",
		"resource_exhausted",
		"rate",
		"too many requests",
	]
	return any(signal in message for signal in quota_signals)


def _local_heuristic_analysis(pil_image):
	# Lightweight fallback: identifies hot fire-like pixels and smoke-like gray plumes.
	resized = pil_image.convert("RGB").resize((256, 256))
	pixels = resized.load()
	width, height = resized.size

	fire_points = []
	smoke_points = []
	for y in range(height):
		for x in range(width):
			r, g, b = pixels[x, y]

			is_fire_like = r > 180 and g > 70 and b < 130 and r > g * 1.12
			is_smoke_like = (
				70 < r < 220
				and abs(r - g) < 24
				and abs(g - b) < 24
				and max(r, g, b) - min(r, g, b) < 35
			)

			if is_fire_like:
				fire_points.append((x, y))
			elif is_smoke_like:
				smoke_points.append((x, y))

	fire_ratio = len(fire_points) / float(width * height)
	smoke_ratio = len(smoke_points) / float(width * height)
	smoke_only_candidate = fire_ratio <= 0.002 and smoke_ratio > 0.12
	fire_detected = (
		fire_ratio > 0.006
		or (fire_ratio > 0.002 and smoke_ratio > 0.03)
		or smoke_only_candidate
	)

	if fire_detected and fire_points:
		x_values = [point[0] for point in fire_points]
		y_values = [point[1] for point in fire_points]
		coordinates = _normalize_coordinates(
			[
				min(y_values) / height,
				min(x_values) / width,
				max(y_values) / height,
				max(x_values) / width,
			]
		)
	elif fire_detected and smoke_points:
		x_values = [point[0] for point in smoke_points]
		y_values = [point[1] for point in smoke_points]
		coordinates = _normalize_coordinates(
			[
				min(y_values) / height,
				min(x_values) / width,
				max(y_values) / height,
				max(x_values) / width,
			]
		)
	else:
		coordinates = [0.0, 0.0, 0.0, 0.0]

	if fire_detected and fire_ratio > 0.02:
		confidence = "High"
	elif fire_detected and smoke_only_candidate:
		confidence = "Low"
	elif fire_detected:
		confidence = "Low"
	else:
		confidence = "Low"

	return {
		"fire_detected": fire_detected,
		"confidence": confidence,
		"coordinates": coordinates,
	}


def _list_generate_content_models():
	try:
		models = genai.list_models()
	except Exception:
		return []

	available = []
	for model in models:
		methods = getattr(model, "supported_generation_methods", []) or []
		if "generateContent" not in methods:
			continue
		name = getattr(model, "name", "")
		if name.startswith("models/"):
			name = name.split("models/", 1)[1]
		if name:
			available.append(name)
	return available


def _unique_model_candidates(candidates):
	unique = []
	seen = set()
	for candidate in candidates:
		if not candidate or candidate in seen:
			continue
		seen.add(candidate)
		unique.append(candidate)
	return unique


def _resolve_model_name(candidates, available_models):
	for candidate in candidates:
		if candidate in available_models:
			return candidate

	for candidate in candidates:
		if candidate:
			return candidate

	if available_models:
		return available_models[0]
	return "gemini-2.0-flash"


def _split_model_candidates(raw_value):
	if not raw_value:
		return []
	return [item.strip() for item in str(raw_value).split(",") if item.strip()]


def _build_model_candidates(request, role, profile, default_candidates):
	profile_map = {
		"fast": ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-1.5-flash"],
		"balanced": ["gemini-2.5-flash", "gemini-2.0-flash", "gemini-2.5-pro"],
		"deep": ["gemini-2.5-pro", "gemini-2.0-flash", "gemini-1.5-pro"],
	}

	request_value = request.POST.get(f"{role}_model") or request.GET.get(f"{role}_model")
	request_candidates = _split_model_candidates(request_value)
	if request_candidates:
		return _unique_model_candidates(request_candidates)

	profile_candidates = profile_map.get(profile, [])
	if profile_candidates:
		return _unique_model_candidates(profile_candidates + list(default_candidates))

	return _unique_model_candidates(list(default_candidates))


def _prepare_image_for_model(pil_image):
	# Reduces upload and model processing time while preserving useful scene context.
	prepared = pil_image.convert("RGB")
	prepared.thumbnail((1280, 1280), Image.Resampling.LANCZOS)
	return prepared


def _extract_json_block(raw_text):
	if not raw_text:
		return {}
	cleaned = raw_text.strip()
	if cleaned.startswith("```"):
		cleaned = re.sub(r"^```json\s*", "", cleaned)
		cleaned = re.sub(r"^```\s*", "", cleaned)
		cleaned = re.sub(r"\s*```$", "", cleaned)
	match = re.search(r"\{.*\}", cleaned, flags=re.DOTALL)
	if not match:
		return {}
	try:
		return json.loads(match.group(0))
	except json.JSONDecodeError:
		return {}


def _normalize_coordinates(coords):
	if not isinstance(coords, list) or len(coords) != 4:
		return [0.0, 0.0, 0.0, 0.0]
	normalized = []
	for value in coords:
		try:
			numeric = float(value)
		except (TypeError, ValueError):
			numeric = 0.0
		normalized.append(max(0.0, min(1.0, numeric)))

	ymin, xmin, ymax, xmax = normalized
	if ymax < ymin:
		ymin, ymax = ymax, ymin
	if xmax < xmin:
		xmin, xmax = xmax, xmin
	return [ymin, xmin, ymax, xmax]


def _db_logistics_mapping(fire_detected, coordinates):
	ensure_dummy_data()
	region = Region.objects.prefetch_related("stakeholders").filter(name=GIR_SANCTUARY_NAME).first()
	if region is None:
		region = Region.objects.create(
			name=GIR_SANCTUARY_NAME,
			latitude=GIR_SANCTUARY_GPS["lat"],
			longitude=GIR_SANCTUARY_GPS["lng"],
		)

	if not fire_detected:
		return {
			"region": region,
			"location_name": GIR_SANCTUARY_NAME,
			"alerts_sent_to": [],
			"ngo_contacts": [],
			"gps": {"lat": region.latitude, "lng": region.longitude},
		}

	ngo_contacts = []
	for item in region.stakeholders.all():
		if item.stakeholder_type != "NGO":
			continue
		ngo_contacts.append(
			{
				"name": item.name,
				"email": item.email,
				"phone_number": item.phone_number,
			}
		)

	return {
		"region": region,
		"location_name": region.name,
		"alerts_sent_to": [item.name for item in region.stakeholders.all()],
		"ngo_contacts": ngo_contacts,
		"gps": {"lat": region.latitude, "lng": region.longitude},
	}


def _build_map_link(gps):
	return f"https://www.google.com/maps?q={gps['lat']:.6f},{gps['lng']:.6f}"


def _generate_incident_pdf_bytes(payload, ngo_contact):
	# Creates a text-based PDF so recipients can copy/paste report content.
	buffer = io.BytesIO()
	pdf = canvas.Canvas(buffer, pagesize=A4)
	page_width, page_height = A4

	lines = [
		"Wildfire Incident Alert",
		"",
		f"Generated At (UTC): {payload['generated_at_utc']}",
		f"Status: {'FIRE DETECTED' if payload['fire_detected'] else 'NO FIRE'}",
		f"Confidence: {payload['confidence']}",
		f"Location: {payload['location_name']}",
		f"Coordinates: {payload['lat']:.6f}, {payload['lng']:.6f}",
		f"Map Link: {payload['map_link']}",
		"",
		"NGO Recipient Details:",
		f"Name: {ngo_contact['name']}",
		f"Email: {ngo_contact['email'] or 'N/A'}",
		f"Phone: {ngo_contact['phone_number'] or 'N/A'}",
	]

	pdf.setTitle("Wildfire Incident Alert")
	pdf.setAuthor("Wildfire Detection System")

	y_position = page_height - 56
	pdf.setFont("Helvetica-Bold", 18)
	pdf.drawString(40, y_position, lines[0])
	y_position -= 34

	pdf.setFont("Helvetica", 12)
	line_height = 18
	for raw_line in lines[1:]:
		for wrapped in textwrap.wrap(raw_line, width=95) or [""]:
			if y_position < 44:
				pdf.showPage()
				pdf.setFont("Helvetica", 12)
				y_position = page_height - 56
			pdf.drawString(40, y_position, wrapped)
			y_position -= line_height

	pdf.save()
	buffer.seek(0)
	return buffer.read()


def _dispatch_email_alerts(payload):
	contacts_with_email = [
		contact for contact in payload["ngo_contacts"] if contact.get("email")
	]
	recipients = [contact["email"] for contact in contacts_with_email]
	if not contacts_with_email:
		return {
			"enabled": False,
			"sent": False,
			"message": "No NGO email addresses configured.",
			"recipients": [],
			"pdf_filenames": [],
		}

	email_backend = getattr(settings, "EMAIL_BACKEND", "")
	if "console.EmailBackend" in email_backend:
		return {
			"enabled": False,
			"sent": False,
			"message": "Email backend is console mode. Configure SMTP for real email sending.",
			"recipients": recipients,
			"pdf_filenames": [],
		}

	smtp_host_user = getattr(settings, "EMAIL_HOST_USER", "")
	smtp_host_password = getattr(settings, "EMAIL_HOST_PASSWORD", "")
	if not smtp_host_user or not smtp_host_password:
		return {
			"enabled": False,
			"sent": False,
			"message": "SMTP credentials missing. Set EMAIL_HOST_USER and EMAIL_HOST_PASSWORD.",
			"recipients": recipients,
			"pdf_filenames": [],
		}
	sent_recipients = []
	failed_recipients = []
	pdf_filenames = []

	for ngo_contact in contacts_with_email:
		timestamp = datetime.utcnow().strftime("%Y%m%d_%H%M%S")
		safe_name = re.sub(r"[^a-zA-Z0-9]+", "_", ngo_contact["name"]).strip("_").lower()
		pdf_filename = f"wildfire_incident_{safe_name}_{timestamp}.pdf"
		pdf_bytes = _generate_incident_pdf_bytes(payload, ngo_contact)
		subject = f"Wildfire Alert for {ngo_contact['name']} - {payload['location_name']}"
		body = (
			f"Dear {ngo_contact['name']},\n\n"
			"Wildfire has been detected near Gir Wildlife Sanctuary.\n\n"
			f"Location: {payload['location_name']}\n"
			f"Confidence: {payload['confidence']}\n"
			f"Coordinates: {payload['lat']:.6f}, {payload['lng']:.6f}\n"
			f"Map Link: {payload['map_link']}\n\n"
			"Attached PDF contains this alert for your NGO contact only."
		)

		message = EmailMessage(
			subject=subject,
			body=body,
			from_email=getattr(settings, "DEFAULT_FROM_EMAIL", "no-reply@example.com"),
			to=[ngo_contact["email"]],
		)
		message.attach(pdf_filename, pdf_bytes, "application/pdf")
		try:
			message.send(fail_silently=False)
			sent_recipients.append(ngo_contact["email"])
			pdf_filenames.append(pdf_filename)
		except Exception:
			failed_recipients.append(ngo_contact["email"])

	return {
		"enabled": True,
		"sent": len(failed_recipients) == 0 and len(sent_recipients) > 0,
		"message": (
			"Alert email sent with personalized PDF attachment."
			if not failed_recipients
			else f"Partial delivery. Failed recipients: {', '.join(failed_recipients)}"
		),
		"recipients": sent_recipients,
		"failed_recipients": failed_recipients,
		"pdf_filenames": pdf_filenames,
	}


def _analyze_with_model(model_name, pil_image):
	prompt = """
	You are an expert wildfire emergency vision analyst capable of interpreting natural color, false-color, and infrared aerial/satellite imagery.
Task: detect wildfire indicators from drone, aerial, or satellite images.

Strict rules:
1) Mark fire_detected=true for visible flames, active burn fronts, OR large, continuous smoke plumes originating from a specific point on land.
2) False-Color/Infrared Rule: In false-color or IR satellite imagery, actively burning fires often appear as unnaturally bright, glowing red, orange, pink, or yellow pixels. Treat these high-contrast thermal signatures as HIGH confidence fires, even if the colors look unnatural.
3) Plume Trajectory Rule: For high-altitude satellite views, large, directional smoke plumes originating on land are HIGH confidence indicators, even if the majority of the smoke is blowing over the ocean or large bodies of water. Distinguish smoke from clouds by looking for a localized land source, a directional wind-blown shape, and a grayish/brownish tint.
4) Do NOT classify isolated puffy white clouds, uniform marine layer fog, sun glare, or ocean mist as wildfire.
5) If uncertain (e.g., general haze with no clear point of origin), set fire_detected=false and confidence_level="Low" or "None".
6) If fire/smoke exists, return a normalized bounding box encompassing the visible fire front and/or the main body of the smoke plume. Format: [ymin, xmin, ymax, xmax] where each value is a float between 0.0 and 1.0.

Return valid JSON strictly matching this schema, with no markdown formatting or extra text:
{
  "fire_detected": true/false,
  "confidence_level": "High" or "Low" or "None",
  "coordinates": [ymin, xmin, ymax, xmax]
}
	"""

	model = genai.GenerativeModel(model_name)
	response = model.generate_content([prompt, pil_image])
	parsed = _extract_json_block(getattr(response, "text", ""))

	fire_detected = bool(parsed.get("fire_detected", False))
	confidence_raw = str(parsed.get("confidence_level", "None")).strip().lower()
	if confidence_raw == "high":
		confidence_level = "High"
	elif confidence_raw in {"low", "none"}:
		confidence_level = "Low"
	else:
		confidence_level = "Low"

	coordinates = _normalize_coordinates(parsed.get("coordinates", [0, 0, 0, 0]))
	return {
		"fire_detected": fire_detected,
		"confidence": confidence_level,
		"coordinates": coordinates,
	}


def health_check(request):
	return JsonResponse(
		{
			"status": "ok",
			"service": "wildfire-backend",
			"message": "Wildfire detection API is running.",
		}
	)


@csrf_exempt
def analyze_fire_incident(request):
	request_start = perf_counter()

	if request.method != "POST":
		return JsonResponse({"error": "Use POST with an image file."}, status=405)

	api_key = os.getenv("GEMINI_API_KEY")
	if not api_key:
		return JsonResponse({"error": "GEMINI_API_KEY is missing."}, status=500)

	image_file = request.FILES.get("image")
	if not image_file:
		return JsonResponse({"error": "Missing image file field: image"}, status=400)
	if not _has_allowed_extension(image_file.name):
		return JsonResponse(
			{
				"error": "Unsupported image extension. Use .jpg, .jpeg, .tif, .tiff, or .webp."
			},
			status=400,
		)

	try:
		raw_image = Image.open(io.BytesIO(image_file.read()))
		drone_gps = _extract_drone_metadata_gps(raw_image)
		pil_image = _prepare_image_for_model(raw_image)
	except Exception:
		return JsonResponse({"error": "Invalid image file."}, status=400)

	genai.configure(api_key=api_key)

	try:
		ensure_dummy_data()
		# Avoid model listing call on every request; it adds extra network latency.
		available_models = []
		analysis_profile = (
			request.POST.get("analysis_profile")
			or request.GET.get("analysis_profile")
			or "balanced"
		).strip().lower()
		analysis_mode = "ai"

		default_flash_candidates = [
			os.getenv("GEMINI_FLASH_MODEL", "gemini-2.5-flash"),
			"gemini-2.5-flash",
			"gemini-2.0-flash",
			"gemini-1.5-flash-latest",
			"gemini-1.5-flash",
		]
		default_pro_candidates = [
			os.getenv("GEMINI_PRO_MODEL", "gemini-2.5-pro"),
			"gemini-2.5-pro",
			"gemini-2.0-flash",
			"gemini-1.5-pro-latest",
			"gemini-1.5-pro",
		]

		flash_candidates = _build_model_candidates(
			request, "flash", analysis_profile, default_flash_candidates
		)
		pro_candidates = _build_model_candidates(
			request, "pro", analysis_profile, default_pro_candidates
		)

		flash_model = _resolve_model_name(flash_candidates, available_models)
		pro_model = _resolve_model_name(pro_candidates, available_models)
		warning = ""
		requested_models = {
			"analysis_profile": analysis_profile,
			"analysis_mode": analysis_mode,
			"flash_candidates": flash_candidates,
			"pro_candidates": pro_candidates,
		}

		try:
			flash_result = _analyze_with_model(flash_model, pil_image)
			final_result = flash_result
			source_model = flash_model
			if analysis_profile == "deep" and flash_result["confidence"] == "Low":
				final_result = _analyze_with_model(pro_model, pil_image)
				source_model = pro_model

			# If model misses obvious large smoke plume scenes, recover with local smoke heuristic.
			if not final_result["fire_detected"]:
				local_hint = _local_heuristic_analysis(pil_image)
				if local_hint["fire_detected"]:
					final_result = {
						"fire_detected": True,
						"confidence": "Low",
						"coordinates": local_hint["coordinates"],
					}
					source_model = f"{source_model}+smoke-heuristic"
					warning = "AI result adjusted by smoke plume heuristic for aerial/satellite scene."
		except Exception as model_exc:
			if not _is_quota_error(model_exc):
				raise
			final_result = _local_heuristic_analysis(pil_image)
			source_model = "local-heuristic-pillow"
			analysis_mode = "fallback"
			warning = "Gemini quota exceeded. Used local heuristic analysis mode."

		logistics = _db_logistics_mapping(final_result["fire_detected"], final_result["coordinates"])
		final_gps = drone_gps if drone_gps else logistics["gps"]
		gps_source = "drone_metadata" if drone_gps else "logistics_region_mapping"
		map_link = _build_map_link(final_gps)

		IncidentReport.objects.create(
			fire_detected=final_result["fire_detected"],
			confidence=final_result["confidence"],
			coordinates=final_result["coordinates"],
			source_model=source_model,
			region=logistics["region"],
		)

		email_status = {
			"enabled": False,
			"sent": False,
			"message": "No email sent because no fire was detected.",
			"recipients": [],
			"failed_recipients": [],
			"pdf_filenames": [],
		}
		if final_result["fire_detected"]:
			email_payload = {
				"generated_at_utc": datetime.utcnow().isoformat(timespec="seconds") + "Z",
				"fire_detected": final_result["fire_detected"],
				"confidence": final_result["confidence"],
				"location_name": logistics["location_name"],
				"lat": round(float(final_gps["lat"]), 6),
				"lng": round(float(final_gps["lng"]), 6),
				"map_link": map_link,
				"model_used": source_model,
				"image_name": image_file.name,
				"bbox_coordinates": final_result["coordinates"],
				"ngo_contacts": logistics["ngo_contacts"],
			}
			try:
				email_status = _dispatch_email_alerts(email_payload)
			except Exception as email_exc:
				email_status = {
					"enabled": True,
					"sent": False,
					"message": f"Email dispatch failed: {str(email_exc)}",
					"recipients": [
						contact["email"]
						for contact in logistics["ngo_contacts"]
						if contact.get("email")
					],
					"failed_recipients": [],
					"pdf_filenames": [],
				}

		response = {
			"fire_detected": final_result["fire_detected"],
			"coordinates": final_result["coordinates"],
			"confidence": final_result["confidence"],
			"location_name": logistics["location_name"],
			"alerts_sent_to": logistics["alerts_sent_to"],
			"ngo_contacts": logistics["ngo_contacts"],
			"gps": final_gps,
			"map_link": map_link,
			"gps_source": gps_source,
			"drone_metadata": {
				"has_gps": bool(drone_gps),
				"gps": drone_gps,
			},
			"analysis_mode": analysis_mode,
			"model_used": source_model,
			"email_status": email_status,
			"warning": warning,
			"requested_models": requested_models,
			"processing_seconds": round(perf_counter() - request_start, 3),
		}
		return JsonResponse(response)
	except Exception as exc:
		return JsonResponse({"error": f"Analysis failed: {str(exc)}"}, status=500)
