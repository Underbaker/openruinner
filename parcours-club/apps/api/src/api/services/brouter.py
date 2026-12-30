import asyncio
import os
import random
import time
from math import pi, sin

import httpx

from api.schemas.parcours import Coordinate, GenerateRequest
from api.services.geo import destination, path_distance_m

BROUTER_URL = "https://brouter.de/brouter"

_brouter_lock = asyncio.Lock()
_last_brouter_request = 0.0


async def _throttle_brouter() -> None:
    global _last_brouter_request
    interval = float(os.environ.get("BROUTER_MIN_INTERVAL", "1.0"))
    if interval <= 0:
        return
    async with _brouter_lock:
        now = time.monotonic()
        wait = interval - (now - _last_brouter_request)
        if wait > 0:
            await asyncio.sleep(wait)
        _last_brouter_request = time.monotonic()


async def brouter_route_leg(
    client: httpx.AsyncClient, start: Coordinate, end: Coordinate
) -> list[Coordinate]:
    params = {
        "lonlats": f"{start[1]},{start[0]}|{end[1]},{end[0]}",
        "profile": "trekking",
        "alternativeidx": "0",
        "format": "geojson",
    }
    for attempt in range(2):
        try:
            await _throttle_brouter()
            response = await client.get(BROUTER_URL, params=params)
            response.raise_for_status()
            payload = response.json()
            features = payload.get("features", [])
            if not features:
                raise ValueError("BRouter n’a renvoyé aucun itinéraire.")
            coordinates = features[0]["geometry"]["coordinates"]
            return [(float(point[1]), float(point[0])) for point in coordinates]
        except (httpx.ConnectError, httpx.ReadTimeout):
            if attempt == 1:
                raise
            await asyncio.sleep(1)
    raise httpx.ConnectError("BRouter retry failed")


async def brouter_route_locations(
    client: httpx.AsyncClient, locations: list[Coordinate]
) -> list[Coordinate]:
    coordinates: list[Coordinate] = []
    for index in range(len(locations) - 1):
        leg = await brouter_route_leg(client, locations[index], locations[index + 1])
        if len(leg) < 2:
            raise ValueError("BRouter n’a renvoyé un segment exploitable.")
        if coordinates:
            leg = leg[1:]
        coordinates.extend(leg)
    return coordinates


def _loop_radius(expected_m: float, count: int, scale: float) -> float:
    straight_perimeter = expected_m / 1.25
    perimeter_factor = 2 * count * sin(pi / count)
    return max(100.0, straight_perimeter / perimeter_factor * scale)


def _loop_waypoints(
    center: Coordinate, radius: float, start_angle: float, count: int, rng: random.Random
) -> list[Coordinate]:
    step = 360 / count
    waypoints: list[Coordinate] = []
    for index in range(1, count):
        angle = start_angle + index * step + rng.uniform(-step * 0.1, step * 0.1)
        point_radius = radius * rng.uniform(0.9, 1.1)
        waypoints.append(destination(center, angle, point_radius))
    return waypoints


async def _brouter_loop(
    request: GenerateRequest, rng: random.Random, wind: dict | None
) -> tuple[list[Coordinate], float]:
    expected_m = request.distance_km * 1000
    base_bearing = wind["direction_deg"] if wind else None
    best: tuple[bool, int, float, list[Coordinate]] | None = None
    radius_scale = 1.0
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for _ in range(3):
            count = rng.randint(4, 6)
            radius = _loop_radius(expected_m, count, radius_scale)
            center_bearing = (
                base_bearing + 90 if base_bearing is not None else rng.uniform(0, 360)
            ) + rng.uniform(-15, 15)
            center = destination(request.start, center_bearing, radius)
            start_angle = (center_bearing + 180) % 360
            waypoints = _loop_waypoints(center, radius, start_angle, count, rng)
            locations = [request.start, *waypoints, request.start]
            try:
                coordinates = await brouter_route_locations(client, locations)
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                continue
            distance_m = path_distance_m(coordinates)
            distance_error = abs(distance_m - expected_m) / expected_m
            if wind is None:
                wind_bucket = 0
            else:
                from api.services.wind import route_headwind_halves

                _, second_half_headwind = route_headwind_halves(
                    coordinates, wind["speed_kmh"], wind["direction_deg"]
                )
                wind_bucket = round(second_half_headwind / 5)
            candidate = (distance_error > 0.2, wind_bucket, distance_error, coordinates)
            if best is None or candidate[:3] < best[:3]:
                best = candidate
            if distance_error <= 0.2 and wind_bucket <= 0:
                break
            if distance_error > 0.2:
                radius_scale *= min(2.0, max(0.5, expected_m / (distance_m or expected_m)))
    if best is None:
        raise ValueError("BRouter n’a pas permis de construire une boucle exploitable.")
    _, _, distance_error, coordinates = best
    return coordinates, distance_error


async def generate_brouter_coordinates(
    request: GenerateRequest, rng: random.Random | None = None, wind: dict | None = None
) -> tuple[list[Coordinate], float]:
    rng = rng or random.Random()
    expected_m = request.distance_km * 1000
    if request.shape == "boucle":
        return await _brouter_loop(request, rng, wind)

    if request.end is None:
        raise ValueError("Le point d’arrivée est requis pour ce type de parcours.")
    locations = (
        [request.start, request.end]
        if request.shape == "ligne"
        else [request.start, request.end, request.start]
    )
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        coordinates = await brouter_route_locations(client, locations)
    distance_error = abs(path_distance_m(coordinates) - expected_m) / expected_m
    return coordinates, distance_error
