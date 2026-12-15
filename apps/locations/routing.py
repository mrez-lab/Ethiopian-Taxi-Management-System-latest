"""Real-world road distance & duration routing for Ethiopia (OSRM, Google Maps, and Haversine fallback)."""
from __future__ import annotations

import math
import threading
from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

import requests
from django.conf import settings
from django.core.cache import cache
from django.core.exceptions import ValidationError


@dataclass(frozen=True)
class RouteEstimate:
    distance_km: Decimal
    duration_minutes: int
    provider: str
    geometry_geojson: dict | None = None
    is_fallback_estimate: bool = False


def validate_coordinates(lat: float | Decimal, lon: float | Decimal, label: str = "coordinate") -> tuple[float, float]:
    try:
        lat_f = float(lat)
        lon_f = float(lon)
    except (TypeError, ValueError) as exc:
        raise ValidationError(f"Invalid {label} values.") from exc
    if not (-90.0 <= lat_f <= 90.0) or not (-180.0 <= lon_f <= 180.0):
        raise ValidationError(f"{label} out of valid WGS84 bounds: ({lat_f}, {lon_f}).")
    return lat_f, lon_f


def _quantize_km(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


_HTTP_SESSION = requests.Session()
_THREAD_LOCAL = threading.local()


def _http_get(url: str, *, params: dict, timeout: float):
    if threading.current_thread() is threading.main_thread():
        return _HTTP_SESSION.get(url, params=params, timeout=timeout)
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        _THREAD_LOCAL.session = session
    return session.get(url, params=params, timeout=timeout)


class BaseRoutingProvider(ABC):
    provider_name: str = "base"

    @abstractmethod
    def route(
        self,
        *,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> RouteEstimate:
        raise NotImplementedError


class OSRMRoutingProvider(BaseRoutingProvider):
    """Open Source Routing Machine (OSRM) HTTP driving route provider."""

    provider_name = "osrm"

    def __init__(self, base_url: str | None = None, timeout_seconds: float | None = None):
        self.base_url = (base_url or getattr(settings, "OSRM_BASE_URL", "https://router.project-osrm.org")).rstrip("/")
        self.timeout_seconds = float(timeout_seconds or getattr(settings, "ROUTING_TIMEOUT_SECONDS", 5.0))

    def route(
        self,
        *,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> RouteEstimate:
        url = (
            f"{self.base_url}/route/v1/driving/"
            f"{origin_lon},{origin_lat};{dest_lon},{dest_lat}"
        )
        resp = _http_get(
            url,
            params={"overview": "simplified", "geometries": "geojson"},
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("code") != "Ok" or not payload.get("routes"):
            raise ValidationError(f"OSRM routing failed: {payload.get('message', payload.get('code', 'no route'))}")

        best = payload["routes"][0]
        distance_km = max(_quantize_km(best["distance"] / 1000.0), Decimal("0.10"))
        duration_minutes = max(1, int(round(best["duration"] / 60.0)))
        return RouteEstimate(
            distance_km=distance_km,
            duration_minutes=duration_minutes,
            provider=self.provider_name,
            geometry_geojson=best.get("geometry"),
            is_fallback_estimate=False,
        )


class GoogleMapsRoutingProvider(BaseRoutingProvider):
    """Google Maps Directions API provider (requires GOOGLE_MAPS_API_KEY)."""

    provider_name = "google_maps"

    def __init__(self, api_key: str | None = None, timeout_seconds: float | None = None):
        self.api_key = api_key if api_key is not None else getattr(settings, "GOOGLE_MAPS_API_KEY", "")
        self.timeout_seconds = float(timeout_seconds or getattr(settings, "ROUTING_TIMEOUT_SECONDS", 5.0))

    def route(
        self,
        *,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> RouteEstimate:
        if not self.api_key:
            raise ValidationError("GOOGLE_MAPS_API_KEY is not configured.")
        resp = _http_get(
            "https://maps.googleapis.com/maps/api/directions/json",
            params={
                "origin": f"{origin_lat},{origin_lon}",
                "destination": f"{dest_lat},{dest_lon}",
                "mode": "driving",
                "key": self.api_key,
            },
            timeout=self.timeout_seconds,
        )
        resp.raise_for_status()
        payload = resp.json()
        if payload.get("status") != "OK" or not payload.get("routes"):
            raise ValidationError(f"Google Maps routing failed: {payload.get('status', 'UNKNOWN')}")

        leg = payload["routes"][0]["legs"][0]
        distance_km = max(_quantize_km(leg["distance"]["value"] / 1000.0), Decimal("0.10"))
        duration_minutes = max(1, int(round(leg["duration"]["value"] / 60.0)))
        encoded = payload["routes"][0].get("overview_polyline", {}).get("points", "")
        geometry = _decode_google_polyline(encoded) if encoded else None
        return RouteEstimate(
            distance_km=distance_km,
            duration_minutes=duration_minutes,
            provider=self.provider_name,
            geometry_geojson=geometry,
            is_fallback_estimate=False,
        )


def _decode_google_polyline(encoded: str) -> dict | None:
    """Decode a Google encoded polyline string into GeoJSON LineString ([lon, lat] pairs)."""
    coords: list[list[float]] = []
    index = 0
    lat = 0
    lng = 0
    length = len(encoded)
    try:
        while index < length:
            shift = 0
            result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            dlat = ~(result >> 1) if (result & 1) else (result >> 1)
            lat += dlat

            shift = 0
            result = 0
            while True:
                b = ord(encoded[index]) - 63
                index += 1
                result |= (b & 0x1F) << shift
                shift += 5
                if b < 0x20:
                    break
            dlng = ~(result >> 1) if (result & 1) else (result >> 1)
            lng += dlng
            coords.append([round(lng / 1e5, 6), round(lat / 1e5, 6)])
    except (IndexError, ValueError):
        return None
    if len(coords) < 2:
        return None
    return {"type": "LineString", "coordinates": coords}


class HaversineFallbackProvider(BaseRoutingProvider):
    """Great-circle distance with 1.3x urban road factor for offline/fallback estimation."""

    provider_name = "haversine_fallback"
    ROAD_DETOUR_FACTOR = 1.30
    URBAN_AVG_KMH = 28.0

    def route(
        self,
        *,
        origin_lat: float,
        origin_lon: float,
        dest_lat: float,
        dest_lon: float,
    ) -> RouteEstimate:
        r_km = 6371.0
        phi1, phi2 = math.radians(origin_lat), math.radians(dest_lat)
        d_phi = math.radians(dest_lat - origin_lat)
        d_lam = math.radians(dest_lon - origin_lon)
        a = math.sin(d_phi / 2) ** 2 + math.cos(phi1) * math.cos(phi2) * math.sin(d_lam / 2) ** 2
        straight_km = 2 * r_km * math.atan2(math.sqrt(a), math.sqrt(1 - a))
        road_km = max(_quantize_km(straight_km * self.ROAD_DETOUR_FACTOR), Decimal("0.50"))
        duration_minutes = max(2, int(round((float(road_km) / self.URBAN_AVG_KMH) * 60.0)))
        return RouteEstimate(
            distance_km=road_km,
            duration_minutes=duration_minutes,
            provider=self.provider_name,
            geometry_geojson={
                "type": "LineString",
                "coordinates": [[origin_lon, origin_lat], [dest_lon, dest_lat]],
            },
            is_fallback_estimate=True,
        )


def get_routing_provider(provider_name: str | None = None) -> BaseRoutingProvider:
    name = (provider_name or getattr(settings, "ROUTING_PROVIDER", "osrm")).strip().lower()
    if name == "osrm":
        return OSRMRoutingProvider()
    if name == "google_maps":
        return GoogleMapsRoutingProvider()
    if name in {"haversine", "haversine_fallback"}:
        return HaversineFallbackProvider()
    raise ValidationError(f"Unsupported routing provider: {name}")


def calculate_route(
    *,
    origin_lat: float | Decimal,
    origin_lon: float | Decimal,
    dest_lat: float | Decimal,
    dest_lon: float | Decimal,
    provider_override: str | None = None,
) -> RouteEstimate:
    """Compute driving distance and duration with connection pooling, caching, and Haversine fallback."""
    o_lat, o_lon = validate_coordinates(origin_lat, origin_lon, "pickup coordinate")
    d_lat, d_lon = validate_coordinates(dest_lat, dest_lon, "destination coordinate")
    provider = get_routing_provider(provider_override)
    cache_ttl = int(getattr(settings, "ROUTING_CACHE_TTL_SECONDS", 300))
    cache_key = (
        f"route:{provider.provider_name}:{o_lat:.4f},{o_lon:.4f}:{d_lat:.4f},{d_lon:.4f}"
    )
    if cache_ttl > 0:
        cached = cache.get(cache_key)
        if cached is not None:
            return cached

    try:
        estimate = provider.route(origin_lat=o_lat, origin_lon=o_lon, dest_lat=d_lat, dest_lon=d_lon)
        if cache_ttl > 0 and not estimate.is_fallback_estimate:
            cache.set(cache_key, estimate, timeout=cache_ttl)
        return estimate
    except (requests.RequestException, ValidationError):
        if provider.provider_name != "haversine_fallback" and getattr(
            settings, "ROUTING_ALLOW_HAVERSINE_FALLBACK", True
        ):
            return HaversineFallbackProvider().route(
                origin_lat=o_lat, origin_lon=o_lon, dest_lat=d_lat, dest_lon=d_lon
            )
        raise
