"""Delivery ETA calculator using Haversine distance + prep time."""
from __future__ import annotations

import math
from backend.config import BASE_DISPATCH_MINUTES, DEFAULT_TRAVEL_SPEED_KMPH


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    phi1 = math.radians(lat1)
    phi2 = math.radians(lat2)
    dphi = math.radians(lat2 - lat1)
    dlambda = math.radians(lng2 - lng1)
    a = (
        math.sin(dphi / 2.0) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(dlambda / 2.0) ** 2
    )
    c = 2.0 * math.atan2(math.sqrt(a), math.sqrt(1.0 - a))
    return round(r * c, 2)


def calculate_eta(
    restaurant_id: str,
    rest_lat: float,
    rest_lng: float,
    user_lat: float,
    user_lng: float,
    prep_minutes: int,
    speed_kmph: float = DEFAULT_TRAVEL_SPEED_KMPH,
) -> dict:
    dist_km = haversine_km(rest_lat, rest_lng, user_lat, user_lng)
    travel_minutes = max(3, int(math.ceil((dist_km / max(speed_kmph, 1.0)) * 60.0)))
    total_eta = int(prep_minutes) + travel_minutes + BASE_DISPATCH_MINUTES
    return {
        "restaurant_id": restaurant_id,
        "distance_km": dist_km,
        "prep_minutes": int(prep_minutes),
        "travel_minutes": travel_minutes,
        "dispatch_minutes": BASE_DISPATCH_MINUTES,
        "estimated_eta_minutes": total_eta,
        "speed_assumption_kmph": speed_kmph,
        "disclaimer": (
            f"Estimated using straight-line Haversine distance at {speed_kmph:.0f} km/h "
            f"(not live road traffic)."
        ),
    }
