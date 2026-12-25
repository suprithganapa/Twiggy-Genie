"""Delivery-time model: ETA = slowest dish in the order + travel time."""

import math
from datetime import datetime, time
from zoneinfo import ZoneInfo

from .config import settings

IST = ZoneInfo("Asia/Kolkata")


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = math.sin((p2 - p1) / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lng2 - lng1) / 2) ** 2
    return 2 * 6371.0088 * math.asin(math.sqrt(a))


def travel_minutes(distance_km: float) -> int:
    return max(1, math.ceil(distance_km * settings.road_factor / settings.avg_speed_kmph * 60))


def within_hours(open_hours: str, at: datetime | None = None) -> bool:
    """True inside e.g. '10:00-23:00'. Handles windows that cross midnight ('18:00-02:00')."""
    local = (at or datetime.now(IST)).astimezone(IST).time()
    start, end = (time.fromisoformat(p) for p in open_hours.split("-"))
    return start <= local < end if start < end else local >= start or local < end
