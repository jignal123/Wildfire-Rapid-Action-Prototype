from django.contrib import admin

from .models import IncidentReport, Region, Stakeholder


@admin.register(Stakeholder)
class StakeholderAdmin(admin.ModelAdmin):
	list_display = ("name", "stakeholder_type")
	search_fields = ("name",)


@admin.register(Region)
class RegionAdmin(admin.ModelAdmin):
	list_display = ("name", "latitude", "longitude")
	filter_horizontal = ("stakeholders",)
	search_fields = ("name",)


@admin.register(IncidentReport)
class IncidentReportAdmin(admin.ModelAdmin):
	list_display = ("id", "created_at", "fire_detected", "confidence", "source_model", "region")
	list_filter = ("fire_detected", "confidence", "source_model")
