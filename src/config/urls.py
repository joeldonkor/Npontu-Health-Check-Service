"""Root URL configuration.

Routing is delegated to the api package so transport concerns stay in one place.
"""

from django.urls import include, path

urlpatterns = [
    path("", include("src.api.urls")),
]
