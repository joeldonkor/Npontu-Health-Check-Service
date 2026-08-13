"""Public HTTP routes."""

from django.urls import path

from src.api import views

app_name = "api"

urlpatterns = [
    path("health", views.health, name="health"),
]
