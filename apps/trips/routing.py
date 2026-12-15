"""WebSocket URL routing for live trip and dispatcher tracking."""
from __future__ import annotations

from django.urls import path

from apps.trips.consumers import CompanyDispatchConsumer, DriverOffersConsumer, TripTrackingConsumer

websocket_urlpatterns = [
    path("ws/trips/<uuid:booking_id>/", TripTrackingConsumer.as_asgi()),
    path("ws/dispatch/company/<uuid:company_id>/", CompanyDispatchConsumer.as_asgi()),
    path("ws/driver/offers/", DriverOffersConsumer.as_asgi()),
]
