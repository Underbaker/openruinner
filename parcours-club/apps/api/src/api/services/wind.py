import os
from datetime import datetime, timezone
from math import cos, radians

import httpx

from api.schemas.parcours import Coordinate, GenerateRequest, WindInfo
from api.services.geo import initial_bearing_deg, path_distance_m

DEFAULT_OPEN_METEO_BASE_URL = "https://api.open-meteo.com"
WIND_LABELS = ("Nord", "Nord-est", "Est", "Sud-est", "Sud", "Sud-ouest", "Ouest", "Nord-ouest")


def open_meteo_base_url() -> str:
    return os.environ.get("OPEN_METEO_BASE_URL", "").strip() or DEFAULT_OPEN_METEO_BASE_URL


def wind_label(direction_deg: float) -> str:
    index = int(((direction_deg % 360) + 22.5) // 45) % 8
    return WIND_LABELS[index]


def headwind_component_kmh(speed_kmh: float, wind_from_deg: float, bearing_deg: float) -> float:
    return speed_kmh * cos(radians(wind_from_deg - bearing_deg))


def route_headwind_halves(
    coordinates: list[Coordinate], speed_kmh: float, wind_from_deg: float
) -> tuple[float, float]:
    segments: list[tuple[float, float]] = []
    total = 0.0
    for start, end in zip(coordinates, coordinates[1:]):
        length = path_distance_m([start, end])
        if length <= 0:
            continue
        bearing = initial_bearing_deg(start, end)
        segments.append((length, headwind_component_kmh(speed_kmh, wind_from_deg, bearing)))
        total += length
    if total <= 0:
        return 0.0, 0.0

    halfway = total / 2
    covered = 0.0
    first_weighted = first_weight = second_weighted = second_weight = 0.0
    for length, headwind in segments:
        segment_start = covered
        covered += length
        if covered <= halfway:
            first_weighted += length * headwind
            first_weight += length
        elif segment_start >= halfway:
            second_weighted += length * headwind
            second_weight += length
        else:
            first_part = halfway - segment_start
            second_part = covered - halfway
            first_weighted += first_part * headwind
            first_weight += first_part
            second_weighted += second_part * headwind
            second_weight += second_part

    first_average = first_weighted / first_weight if first_weight else 0.0
    second_average = second_weighted / second_weight if second_weight else 0.0
    return first_average, second_average


async def fetch_wind(
    client: httpx.AsyncClient, latitude: float, longitude: float, when: datetime
) -> dict | None:
    if when.tzinfo is None:
        when = when.replace(tzinfo=timezone.utc)
    target = when.astimezone(timezone.utc)
    date = target.date().isoformat()
    response = await client.get(
        f"{open_meteo_base_url().rstrip('/')}/v1/forecast",
        params={
            "latitude": latitude,
            "longitude": longitude,
            "hourly": "wind_speed_10m,wind_direction_10m",
            "start_date": date,
            "end_date": date,
            "wind_speed_unit": "kmh",
            "timezone": "UTC",
        },
    )
    response.raise_for_status()
    hourly = response.json().get("hourly", {})
    times = hourly.get("time") or []
    target_text = target.replace(minute=0, second=0, microsecond=0).strftime("%Y-%m-%dT%H:%M")
    if target_text not in times:
        return None
    index = times.index(target_text)
    speeds = hourly.get("wind_speed_10m") or []
    directions = hourly.get("wind_direction_10m") or []
    if index >= len(speeds) or index >= len(directions):
        return None
    speed = speeds[index]
    direction = directions[index]
    if speed is None or direction is None:
        return None
    return {"speed_kmh": float(speed), "direction_deg": float(direction)}


def _wind_text(headwind_kmh: float) -> str:
    if headwind_kmh >= 5:
        return f"vent de face d’environ {headwind_kmh:.0f} km/h"
    if headwind_kmh <= -5:
        return f"vent dans le dos d’environ {-headwind_kmh:.0f} km/h"
    return "vent de travers"


def build_wind_info(coordinates: list[Coordinate], raw: dict) -> WindInfo:
    speed = raw["speed_kmh"]
    direction = raw["direction_deg"]
    first_half, second_half = route_headwind_halves(coordinates, speed, direction)
    summary = (
        f"Vent {wind_label(direction)} {speed:.0f} km/h. "
        f"Première moitié : {_wind_text(first_half)}. Deuxième moitié : {_wind_text(second_half)}."
    )
    return WindInfo(
        speed_kmh=speed,
        direction_deg=direction,
        headwind_first_half_kmh=first_half,
        headwind_second_half_kmh=second_half,
        summary=summary,
    )


async def request_wind(request: GenerateRequest) -> tuple[dict | None, str | None]:
    if request.departure_at is None:
        return None, None
    timeout = httpx.Timeout(30.0, connect=10.0)
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            raw = await fetch_wind(client, request.start[0], request.start[1], request.departure_at)
    except (httpx.HTTPError, KeyError, TypeError, ValueError):
        return None, "Prévision de vent indisponible pour cette date et ce lieu."
    if raw is None:
        return None, "Prévision de vent indisponible pour cette date (date passée ou au-delà de 16 jours)."
    return raw, None
