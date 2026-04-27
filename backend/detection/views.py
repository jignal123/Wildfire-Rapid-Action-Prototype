import io
import json
import os
import re

from django.http import JsonResponse
from django.views.decorators.csrf import csrf_exempt
from PIL import ExifTags, Image

import google.generativeai as genai
from .models import IncidentReport, Region, ensure_dummy_data


ALLOWED_IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".tif", ".tiff", ".webp"}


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
	fire_detected = fire_ratio > 0.006 or (fire_ratio > 0.002 and smoke_ratio > 0.03)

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
	else:
		coordinates = [0.0, 0.0, 0.0, 0.0]

	if fire_detected and fire_ratio > 0.02:
		confidence = "High"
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
		return request_candidates

	profile_candidates = profile_map.get(profile, [])
	if profile_candidates:
		return profile_candidates + list(default_candidates)

	return list(default_candidates)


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
	if not fire_detected:
		return {
			"region": None,
			"location_name": "No Incident Zone",
			"alerts_sent_to": [],
			"gps": {"lat": 23.0225, "lng": 72.5714},
		}

	ensure_dummy_data()
	regions = list(Region.objects.prefetch_related("stakeholders").order_by("id"))
	if not regions:
		return {
			"region": None,
			"location_name": "No Incident Zone",
			"alerts_sent_to": [],
			"gps": {"lat": 23.0225, "lng": 72.5714},
		}

	center_weight = sum(coordinates) if coordinates else 0.0
	region_index = int(center_weight * 100) % len(regions)
	region = regions[region_index]

	return {
		"region": region,
		"location_name": region.name,
		"alerts_sent_to": [item.name for item in region.stakeholders.all()],
		"gps": {"lat": region.latitude, "lng": region.longitude},
	}


def _analyze_with_model(model_name, pil_image):
	prompt = """
	You are a wildfire emergency vision analyst.
	Task: detect only true wildfire indicators.

	Strict rules:
	1) Only mark fire_detected=true for visible flames, active burn front, or smoke plumes clearly linked to a burn source.
	2) Do NOT classify dense white clouds, fog, haze, bright dry autumn forest, sun glare, or dust as fire.
	3) If uncertain, set fire_detected=false and confidence_level='None' or 'Low'.
	4) If fire/smoke exists, return a normalized bounding box in [ymin, xmin, ymax, xmax] where each value is between 0 and 1.

	Return valid JSON only:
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
		pil_image = raw_image.convert("RGB")
	except Exception:
		return JsonResponse({"error": "Invalid image file."}, status=400)

	genai.configure(api_key=api_key)

	try:
		ensure_dummy_data()
		available_models = _list_generate_content_models()
		analysis_profile = (
			request.POST.get("analysis_profile")
			or request.GET.get("analysis_profile")
			or "balanced"
		).strip().lower()
		analysis_mode = (
			request.POST.get("analysis_mode")
			or request.GET.get("analysis_mode")
			or "ai"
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
			if analysis_mode != "fast" and flash_result["confidence"] == "Low":
				final_result = _analyze_with_model(pro_model, pil_image)
				source_model = pro_model
		except Exception as model_exc:
			if not _is_quota_error(model_exc):
				raise
			final_result = _local_heuristic_analysis(pil_image)
			source_model = "local-heuristic-pillow"
			analysis_mode = "fallback"
			warning = "Gemini quota exceeded. Used local heuristic analysis mode."

		logistics = _db_logistics_mapping(
			final_result["fire_detected"], final_result["coordinates"]
		)
		final_gps = drone_gps if drone_gps else logistics["gps"]
		gps_source = "drone_metadata" if drone_gps else "logistics_region_mapping"

		IncidentReport.objects.create(
			fire_detected=final_result["fire_detected"],
			confidence=final_result["confidence"],
			coordinates=final_result["coordinates"],
			source_model=source_model,
			region=logistics["region"],
		)

		response = {
			"fire_detected": final_result["fire_detected"],
			"coordinates": final_result["coordinates"],
			"confidence": final_result["confidence"],
			"location_name": logistics["location_name"],
			"alerts_sent_to": logistics["alerts_sent_to"],
			"gps": final_gps,
			"gps_source": gps_source,
			"drone_metadata": {
				"has_gps": bool(drone_gps),
				"gps": drone_gps,
			},
			"analysis_mode": analysis_mode,
			"model_used": source_model,
			"warning": warning,
			"requested_models": requested_models,
		}
		return JsonResponse(response)
	except Exception as exc:
		return JsonResponse({"error": f"Analysis failed: {str(exc)}"}, status=500)
