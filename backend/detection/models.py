from django.db import models


class Stakeholder(models.Model):
	TYPE_CHOICES = [
		("LOGISTICS", "Logistics"),
		("NGO", "NGO"),
		("GOV", "Government"),
	]

	name = models.CharField(max_length=120, unique=True)
	stakeholder_type = models.CharField(max_length=20, choices=TYPE_CHOICES)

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
		return

	stakeholder_rows = [
		("AgriFreight Logistics", "LOGISTICS"),
		("Red Cross Zone B", "NGO"),
		("Forest Relief Unit 3", "NGO"),
		("RapidAid NGO West", "NGO"),
		("Civic Rescue Network", "NGO"),
		("GujLogix Transport", "LOGISTICS"),
	]
	stakeholder_map = {}
	for name, stakeholder_type in stakeholder_rows:
		stakeholder, _ = Stakeholder.objects.get_or_create(
			name=name,
			defaults={"stakeholder_type": stakeholder_type},
		)
		stakeholder_map[name] = stakeholder

	region_rows = [
		(
			"Surendranagar Corridor",
			22.7276,
			71.6489,
			["AgriFreight Logistics", "Red Cross Zone B"],
		),
		(
			"Gir Foothill Response Belt",
			21.1240,
			70.8240,
			["Forest Relief Unit 3", "RapidAid NGO West"],
		),
		(
			"Ahmedabad Perimeter Grid",
			23.0225,
			72.5714,
			["Civic Rescue Network", "GujLogix Transport"],
		),
	]

	for name, latitude, longitude, stakeholder_names in region_rows:
		region, _ = Region.objects.get_or_create(
			name=name,
			defaults={"latitude": latitude, "longitude": longitude},
		)
		region.stakeholders.set([stakeholder_map[stakeholder_name] for stakeholder_name in stakeholder_names])
