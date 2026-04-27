from django.urls import path

from .views import analyze_fire_incident, health_check

urlpatterns = [
    path("health/", health_check, name="health-check"),
    path("analyze/", analyze_fire_incident, name="analyze-fire-incident"),
]
