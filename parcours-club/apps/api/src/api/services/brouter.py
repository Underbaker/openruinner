import asyncio
import os
import random
import time

import httpx

from api.schemas.parcours import Coordinate, GenerateRequest
from api.services.geo import (
    destination,
    loop_radius,
    loop_shape_parameters,
    loop_waypoints,
    path_distance_m,
)
from api.services.wind import route_headwind_halves

BROUTER_URL = "https://brouter.de/brouter"

_brouter_lock = asyncio.Lock()
_last_brouter_request = 0.0


async def _throttle_brouter() -> None:
    global _last_brouter_request
    interval = float(os.environ.get("BROUTER_MIN_INTERVAL", "0.5"))
    if interval <= 0:
        return
    async with _brouter_lock:
        now = time.monotonic()
        wait = interval - (now - _last_brouter_request)
        if wait > 0:
            await asyncio.sleep(wait)
        _last_brouter_request = time.monotonic()


async def brouter_route_locations(
    client: httpx.AsyncClient, locations: list[Coordinate], profile: str = "trekking"
) -> tuple[list[Coordinate], dict]:
    params = {
        "lonlats": "|".join(f"{lon},{lat}" for lat, lon in locations),
        "profile": profile,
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
            coordinates = [
                (float(point[1]), float(point[0]))
                for point in features[0]["geometry"]["coordinates"]
            ]
            if len(coordinates) < 2:
                raise ValueError("BRouter n’a renvoyé un tracé exploitable.")
            return coordinates, payload
        except (httpx.ConnectError, httpx.ReadTimeout):
            if attempt == 1:
                raise
            await asyncio.sleep(1)
    raise httpx.ConnectError("BRouter retry failed")


def coordinate_repeats(coordinates: list[Coordinate]) -> int:
    step = max(1, len(coordinates) // 500)
    samples = coordinates[::step]
    gap = max(2, min(15, len(samples) // 15))
    repeats = 0
    for first in range(len(samples)):
        lat1, lon1 = samples[first]
        for second in range(first + gap, len(samples)):
            lat2, lon2 = samples[second]
            if abs(lat1 - lat2) < 0.00012 and abs(lon1 - lon2) < 0.00012:
                repeats += 1
                break
    return repeats


def brouter_route_repetitions(payload: dict, coordinates: list[Coordinate]) -> int:
    features = payload.get("features", [])
    if not features:
        return coordinate_repeats(coordinates)
    messages = features[0].get("properties", {}).get("messages", [])
    if len(messages) < 2:
        return coordinate_repeats(coordinates)
    header = messages[0]
    try:
        lon_index = header.index("Longitude")
        lat_index = header.index("Latitude")
        way_tags_index = header.index("WayTags")
    except ValueError:
        return coordinate_repeats(coordinates)
    rows = messages[1:]
    if not rows:
        return 0
    keys: dict[tuple, int] = {}
    for index, row in enumerate(rows):
        start = (int(row[lon_index]), int(row[lat_index]))
        if index + 1 < len(rows):
            end = (int(rows[index + 1][lon_index]), int(rows[index + 1][lat_index]))
        else:
            end = (round(coordinates[-1][1] * 10_000_000), round(coordinates[-1][0] * 10_000_000))
        way_tags = " ".join(
            token
            for token in row[way_tags_index].split()
            if not token.startswith("reversedirection=")
        )
        key = (tuple(sorted([start, end])), way_tags)
        keys[key] = keys.get(key, 0) + 1
    return sum(count - 1 for count in keys.values() if count > 1)


def _brouter_way_info(way_tags: str) -> tuple[str, list[str], str | None]:
    tags = dict(item.split("=", 1) for item in way_tags.split() if "=" in item)
    highway = tags.get("highway", "")
    name = tags.get("name")
    bicycle = tags.get("bicycle")
    if highway in {"trunk", "motorway"}:
        kind = "national"
    elif highway == "primary":
        kind = "primary"
    elif highway in {"secondary", "tertiary"}:
        kind = "departmental"
    elif highway in {"cycleway", "path", "footway", "pedestrian", "bridleway", "steps"}:
        kind = "cycleway" if highway != "footway" or bicycle in {"yes", "designated"} else "other"
    elif highway in {"residential", "service", "unclassified", "track", "road", "living_street"}:
        kind = "local"
    else:
        kind = "other"
    return kind, ([name] if name else []), highway or None


def brouter_road_segments(payload: dict, coordinates: list[Coordinate]) -> list[dict]:
    features = payload.get("features", [])
    if not features or len(coordinates) < 2:
        return []
    properties = features[0].get("properties", {})
    messages = properties.get("messages", [])
    if len(messages) < 2:
        return []
    header = messages[0]
    try:
        distance_index = header.index("Distance")
        way_tags_index = header.index("WayTags")
    except ValueError:
        return []
    rows = messages[1:]
    lengths = [
        path_distance_m([coordinates[index], coordinates[index + 1]])
        for index in range(len(coordinates) - 1)
    ]
    total_geometry = sum(lengths)
    total_rows = sum(float(row[distance_index]) for row in rows)
    if total_geometry <= 0 or total_rows <= 0:
        return []
    scale = total_rows / total_geometry
    intervals = []
    cursor = 0.0
    for row in rows:
        length = float(row[distance_index]) / scale
        intervals.append((cursor, cursor + length, row))
        cursor += length

    segments: list[dict] = []
    previous_key = None
    row_index = 0
    geometry_cursor = 0.0
    for index, length in enumerate(lengths):
        midpoint = geometry_cursor + length / 2
        while row_index < len(intervals) and midpoint > intervals[row_index][1]:
            row_index += 1
        if row_index >= len(intervals):
            break
        way_tags = intervals[row_index][2][way_tags_index]
        kind, names, road_class = _brouter_way_info(way_tags)
        key = (kind, tuple(names), road_class)
        if previous_key == key and segments and index <= segments[-1]["end_index"] + 1:
            segments[-1]["end_index"] = index + 1
        else:
            segments.append(
                {
                    "start_index": index,
                    "end_index": index + 1,
                    "kind": kind,
                    "names": names,
                    "road_class": road_class,
                    "use": None,
                    "cycle_lane": None,
                    "bicycle_network": None,
                }
            )
        previous_key = key
        geometry_cursor += length
    return segments


async def _brouter_loop(
    request: GenerateRequest, rng: random.Random, wind: dict | None
) -> tuple[list[Coordinate], float, list[dict], int]:
    expected_m = request.distance_km * 1000
    base_bearing = wind["direction_deg"] if wind else None
    best: tuple[bool, bool, int, int, float, list[Coordinate], dict] | None = None
    radius_scale = 1.0
    timeout = httpx.Timeout(60.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for _ in range(8):
            count, radial_jitter, angle_jitter, center_jitter, size_jitter = loop_shape_parameters(
                request.loop_style, rng
            )
            radius = loop_radius(expected_m, count, radius_scale)
            if size_jitter:
                radius *= 1 + rng.uniform(-size_jitter, size_jitter)
            if base_bearing is not None:
                center_jitter = min(center_jitter, 20)
            center_bearing = (
                base_bearing + 90 if base_bearing is not None else rng.uniform(0, 360)
            ) + rng.uniform(-center_jitter, center_jitter)
            center = destination(request.start, center_bearing, radius)
            start_angle = (center_bearing + 180) % 360
            waypoints = loop_waypoints(
                center, radius, start_angle, count, rng, radial_jitter, angle_jitter
            )
            locations = [request.start, *waypoints, request.start]
            try:
                profile = rng.choice(["trekking", "safety"])
                coordinates, payload = await brouter_route_locations(client, locations, profile)
            except (httpx.HTTPError, KeyError, TypeError, ValueError):
                continue
            distance_m = path_distance_m(coordinates)
            distance_error = abs(distance_m - expected_m) / expected_m
            repetition = brouter_route_repetitions(payload, coordinates)
            if wind is None:
                wind_bucket = 0
            else:
                _, second_half_headwind = route_headwind_halves(
                    coordinates, wind["speed_kmh"], wind["direction_deg"]
                )
                wind_bucket = round(second_half_headwind / 5)
            candidate = (
                repetition > 1,
                distance_error > 0.2,
                wind_bucket,
                repetition,
                distance_error,
                coordinates,
                payload,
            )
            if best is None or candidate[:5] < best[:5]:
                best = candidate
            if repetition <= 1 and distance_error <= 0.2 and wind_bucket <= 0:
                break
            if distance_error > 0.2:
                radius_scale *= min(2.0, max(0.5, expected_m / (distance_m or expected_m)))
    if best is None:
        raise ValueError("BRouter n’a pas permis de construire une boucle exploitable.")
    _, _, _, repetition, distance_error, coordinates, payload = best
    return coordinates, distance_error, brouter_road_segments(payload, coordinates), repetition


async def generate_brouter_coordinates(
    request: GenerateRequest, rng: random.Random | None = None, wind: dict | None = None
) -> tuple[list[Coordinate], float, list[dict], int]:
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
        coordinates, payload = await brouter_route_locations(client, locations)
    distance_error = abs(path_distance_m(coordinates) - expected_m) / expected_m
    return coordinates, distance_error, brouter_road_segments(payload, coordinates), 0
