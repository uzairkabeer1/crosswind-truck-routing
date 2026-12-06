from django.urls import path

from planner import views

urlpatterns = [
    path("health/", views.HealthView.as_view(), name="health"),
    path("geocode/", views.GeocodeView.as_view(), name="geocode"),
    path("plan/", views.PlanView.as_view(), name="plan"),
]
