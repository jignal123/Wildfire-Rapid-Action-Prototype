from django.db import models


class Stakeholder(models.Model):
	TYPE_CHOICES = [
		("LOGISTICS", "Logistics"),
		("NGO", "NGO"),
		("GOV", "Government"),
	]

	name = models.CharField(max_length=120, unique=True)
	stakeholder_type = models.CharField(max_length=20, choices=TYPE_CHOICES)
	email = models.EmailField(blank=True, default="")
	phone_number = models.CharField(max_length=20, blank=True, default="")

	def __str__(self):
		return f"{self.name} ({self.stakeholder_type})"


class Region(models.Model):
	name = models.CharField(max_length=120, unique=True)
	latitude = models.FloatField()
	longitude = models.FloatField()
	stakeholders = models.ManyToManyField(Stakeholder, related_name="regions", blank=True)

	def __str__(self):
		return self.name


class IncidentReport(models.Model):
	created_at = models.DateTimeField(auto_now_add=True)
	fire_detected = models.BooleanField(default=False)
	confidence = models.CharField(max_length=10, default="Low")
	coordinates = models.JSONField(default=list)
	source_model = models.CharField(max_length=40, default="gemini-1.5-flash")
	region = models.ForeignKey(
		Region, null=True, blank=True, on_delete=models.SET_NULL, related_name="incidents"
	)

	def __str__(self):
		return f"Incident {self.id} - {self.confidence}"


def ensure_dummy_data():
	if Region.objects.exists() and Stakeholder.objects.exists():
		# Keep existing records in sync when app starts with older seeded data.
		for item in Stakeholder.objects.all():
			if item.name == "Gir Wildlife NGO 1":
				changed = False
				if item.email != "gajjarjignal2020@gmail.com":
					item.email = "gajjarjignal2020@gmail.com"
					changed = True
				if not item.phone_number:
					item.phone_number = "+91-9876543210"
					changed = True
				if changed:
					item.save(update_fields=["email", "phone_number"])
			elif item.name == "Gir Wildlife NGO 2":
				changed = False
				if item.email != "202500819010083@glsu.edu.in":
					item.email = "202500819010083@glsu.edu.in"
					changed = True
				if not item.phone_number:
					item.phone_number = "+91-9988776655"
					changed = True
				if changed:
					item.save(update_fields=["email", "phone_number"])

		Region.objects.get_or_create(
			name="Gir Wildlife Sanctuary",
			defaults={"latitude": 21.1240, "longitude": 70.8240},
		)
		return

	stakeholder_rows = [
		("Gir Wildlife NGO 1", "NGO", "gajjarjignal2020@gmail.com", "+91-9876543210"),
		("Gir Wildlife NGO 2", "NGO", "202500819010083@glsu.edu.in", "+91-9988776655"),
		("Gir Field Logistics", "LOGISTICS", "", "+91-9012345678"),
	]
	stakeholder_map = {}
	for name, stakeholder_type, email, phone_number in stakeholder_rows:
		stakeholder, _ = Stakeholder.objects.get_or_create(
			name=name,
			defaults={
				"stakeholder_type": stakeholder_type,
				"email": email,
				"phone_number": phone_number,
			},
		)
		updates = []
		if stakeholder.stakeholder_type != stakeholder_type:
			stakeholder.stakeholder_type = stakeholder_type
			updates.append("stakeholder_type")
		if stakeholder.email != email:
			stakeholder.email = email
			updates.append("email")
		if stakeholder.phone_number != phone_number:
			stakeholder.phone_number = phone_number
			updates.append("phone_number")
		if updates:
			stakeholder.save(update_fields=updates)
		stakeholder_map[name] = stakeholder

	region_rows = [
		(
			"Gir Wildlife Sanctuary",
			21.1240,
			70.8240,
			["Gir Wildlife NGO 1", "Gir Wildlife NGO 2", "Gir Field Logistics"],
		),
	]

	for name, latitude, longitude, stakeholder_names in region_rows:
		region, _ = Region.objects.get_or_create(
			name=name,
			defaults={"latitude": latitude, "longitude": longitude},
		)
		region.stakeholders.set([stakeholder_map[stakeholder_name] for stakeholder_name in stakeholder_names])
