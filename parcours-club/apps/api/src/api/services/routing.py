import asyncio
import os
import random
import time
from dataclasses import dataclass
from math import ceil, pi, sin

import httpx
from fastapi import HTTPException

from api.schemas.parcours import Coordinate, GenerateRequest, WindInfo
from api.services.geo import (
    decode_polyline,
    destination,
    encode_polyline,
    initial_bearing_deg,
    interpolate,
    path_distance_m,
)
from api.services.road_types import classify_road
from api.services.wind import build_wind_info, request_wind, route_headwind_halves

DEFAULT_VALHALLA_BASE_URL = "https://valhalla1.openstreetmap.de"
MAX_AVOID_LOCATIONS = 50
MAX_OUTBOUND_EXCLUSIONS = 30
MAX_REPEAT_EXCLUSIONS = 20
MAX_PUBLIC_LOOP_DISTANCE_KM = 200

_valhalla_lock = asyncio.Lock()
_last_valhalla_request = 0.0


@dataclass
class GeneratedRoute:
    coordinates: list[Coordinate]
    routing_mode: str
    warning: str | None
    road_segments: list[dict]
    wind: WindInfo | None = None


def _loop_locations(request: GenerateRequest) -> list[Coordinate]:
    radius = request.distance_km * 1000 / (2 * pi)
    return [request.start] + [
        destination(request.start, bearing, radius) for bearing in (0, 90, 180, 270)
    ] + [request.start]


def _locations(request: GenerateRequest) -> list[Coordinate]:
    if request.shape == "boucle":
        return _loop_locations(request)
    if request.end is None:
        raise ValueError("Le point d’arrivée est requis pour ce type de parcours.")
    if request.shape == "ligne":
        return [request.start, request.end]
    return [request.start, request.end, request.start]


def _valhalla_locations(request: GenerateRequest, locations: list[Coordinate]) -> list[dict]:
    return [
        {
            "lat": point[0],
            "lon": point[1],
            **(
                {"type": "through"}
                if request.shape == "boucle" and 0 < index < len(locations) - 1
                else {}
            ),
        }
        for index, point in enumerate(locations)
    ]


def _scaled_end(request: GenerateRequest, distance_m: float) -> Coordinate:
    if request.end is None:
        raise ValueError("Le point d’arrivée est requis pour ce type de parcours.")
    if request.start == request.end:
        raise ValueError("Le départ et l’arrivée doivent être différents.")
    bearing = initial_bearing_deg(request.start, request.end)
    return destination(request.start, bearing, distance_m)


def _demo_coordinates(request: GenerateRequest) -> list[Coordinate]:
    if request.shape == "boucle":
        radius = request.distance_km * 1000 / (2 * pi)
        return [destination(request.start, index * 360 / 64, radius) for index in range(65)]

    if request.shape == "ligne":
        end = _scaled_end(request, request.distance_km * 1000)
        return [interpolate(request.start, end, index / 50) for index in range(51)]

    end = _scaled_end(request, request.distance_km * 500)
    forward = [interpolate(request.start, end, index / 40) for index in range(41)]
    return forward + list(reversed(forward[:-1]))


def _valhalla_coordinates(payload: dict) -> list[Coordinate]:
    legs = payload.get("trip", {}).get("legs", [])
    points: list[Coordinate] = []
    for leg in legs:
        shape = leg.get("shape")
        if not shape:
            continue
        decoded = decode_polyline(shape, precision=6)
        if points and decoded:
            decoded = decoded[1:]
        points.extend(decoded)
    return points


def _road_segments(payload: dict, coordinates: list[Coordinate]) -> list[dict]:
    if not coordinates:
        return []

    segments: list[dict] = []
    previous_key: tuple | None = None
    for edge in payload.get("edges", []):
        start = edge.get("begin_shape_index")
        end = edge.get("end_shape_index")
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        start = max(0, min(start, len(coordinates) - 1))
        end = max(0, min(end, len(coordinates) - 1))
        if end <= start:
            continue

        raw_names = edge.get("names") or []
        if isinstance(raw_names, str):
            names = [raw_names]
        else:
            names = [name for name in raw_names if isinstance(name, str)]
        road_class = edge.get("road_class") if isinstance(edge.get("road_class"), str) else None
        use = edge.get("use") if isinstance(edge.get("use"), str) else None
        cycle_lane = edge.get("cycle_lane") if isinstance(edge.get("cycle_lane"), str) else None
        bicycle_network = (
            edge.get("bicycle_network") if isinstance(edge.get("bicycle_network"), int) else None
        )
        kind = classify_road(road_class, use, cycle_lane, bicycle_network, names)
        key = (kind, tuple(names), road_class, use, cycle_lane, bicycle_network)
        segment = {
            "start_index": start,
            "end_index": end,
            "kind": kind,
            "names": names,
            "road_class": road_class,
            "use": use,
            "cycle_lane": cycle_lane,
            "bicycle_network": bicycle_network,
        }
        if previous_key == key and start <= segments[-1]["end_index"] + 1:
            segments[-1]["end_index"] = end
        else:
            segments.append(segment)
        previous_key = key

    return segments


async def _throttle_valhalla() -> None:
    global _last_valhalla_request
    interval = float(os.environ.get("VALHALLA_MIN_INTERVAL", "1.05"))
    if interval <= 0:
        return
    async with _valhalla_lock:
        now = time.monotonic()
        wait = interval - (now - _last_valhalla_request)
        if wait > 0:
            await asyncio.sleep(wait)
        _last_valhalla_request = time.monotonic()


async def _post_with_retry(client: httpx.AsyncClient, url: str, payload: dict) -> dict:
    for attempt in range(2):
        try:
            await _throttle_valhalla()
            response = await client.post(url, json=payload)
            response.raise_for_status()
            return response.json()
        except (httpx.ConnectError, httpx.ReadTimeout):
            if attempt == 1:
                raise
            await asyncio.sleep(1)
    raise httpx.ConnectError("Valhalla retry failed")


async def _post_valhalla_route(
    client: httpx.AsyncClient,
    base_url: str,
    request: GenerateRequest,
    locations: list[dict],
    exclude_locations: list[dict] | None = None,
) -> dict:
    payload = {
        "locations": locations,
        "costing": "bicycle",
        "costing_options": {
            "bicycle": {"use_roads": 0.0 if request.avoid_national_roads else 0.25}
        },
        "directions_options": {"units": "kilometers"},
    }
    if exclude_locations:
        payload["exclude_locations"] = exclude_locations
    return await _post_with_retry(client, f"{base_url.rstrip('/')}/route", payload)


async def _post_valhalla_trace(
    client: httpx.AsyncClient, base_url: str, coordinates: list[Coordinate]
) -> dict:
    payload = {
        "encoded_polyline": encode_polyline(coordinates),
        "costing": "bicycle",
        "shape_match": "map_snap",
        "filters": {
            "attributes": [
                "edge.names",
                "edge.road_class",
                "edge.use",
                "edge.cycle_lane",
                "edge.bicycle_network",
                "edge.way_id",
                "edge.begin_shape_index",
                "edge.end_shape_index",
            ],
            "action": "include",
        },
    }
    return await _post_with_retry(client, f"{base_url.rstrip('/')}/trace_attributes", payload)


def _repeated_road_runs(edges: list[dict]) -> int:
    runs: dict[int, int] = {}
    previous = None
    for edge in edges:
        way_id = edge.get("way_id")
        if not isinstance(way_id, int):
            previous = None
            continue
        if way_id != previous:
            runs[way_id] = runs.get(way_id, 0) + 1
            previous = way_id
    return sum(count - 1 for count in runs.values() if count > 1)


def _exclusion_locations(coordinates: list[Coordinate]) -> list[dict]:
    inner = coordinates[1:-1]
    if not inner:
        return []
    step = max(1, ceil(len(inner) / MAX_OUTBOUND_EXCLUSIONS))
    return [{"lat": point[0], "lon": point[1]} for point in inner[::step]]


def _repeat_exclusions(
    payload: dict, coordinates: list[Coordinate], existing: list[dict]
) -> list[dict]:
    edges = payload.get("edges", [])
    positions: dict[int, list[int]] = {}
    runs: dict[int, int] = {}
    previous = None
    for index, edge in enumerate(edges):
        way_id = edge.get("way_id")
        if not isinstance(way_id, int):
            previous = None
            continue
        positions.setdefault(way_id, []).append(index)
        if way_id != previous:
            runs[way_id] = runs.get(way_id, 0) + 1
            previous = way_id

    repeated = sorted(
        ((way_id, indexes) for way_id, indexes in positions.items() if runs.get(way_id, 0) > 1),
        key=lambda item: len(item[1]),
        reverse=True,
    )
    limit = min(MAX_REPEAT_EXCLUSIONS, MAX_AVOID_LOCATIONS - len(existing))
    if limit <= 0:
        return existing
    additions: list[dict] = []
    seen = {(item["lat"], item["lon"]) for item in existing}
    for _, indexes in repeated:
        edge_index = indexes[len(indexes) // 2]
        if edge_index < 3 or edge_index >= len(edges) - 3:
            continue
        edge = edges[edge_index]
        start = edge.get("begin_shape_index")
        end = edge.get("end_shape_index")
        if not isinstance(start, int) or not isinstance(end, int):
            continue
        start = max(0, min(start, len(coordinates) - 1))
        end = max(0, min(end, len(coordinates) - 1))
        if end <= start:
            continue
        point = coordinates[(start + end) // 2]
        key = (round(point[0], 6), round(point[1], 6))
        if key in seen:
            continue
        seen.add(key)
        additions.append({"lat": point[0], "lon": point[1]})
        if len(additions) >= limit:
            break
    return existing + additions


async def _route_return(
    client: httpx.AsyncClient,
    base_url: str,
    request: GenerateRequest,
    return_locations: list[dict],
    exclusions: list[dict],
) -> dict:
    try:
        return await _post_valhalla_route(
            client, base_url, request, return_locations, exclude_locations=exclusions
        )
    except httpx.HTTPStatusError:
        if not exclusions:
            raise
        return await _post_valhalla_route(
            client, base_url, request, return_locations, exclude_locations=exclusions[:10]
        )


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


async def _route_loop_candidate(
    client: httpx.AsyncClient,
    base_url: str,
    request: GenerateRequest,
    locations: list[Coordinate],
    exclusions: list[dict],
) -> tuple[list[Coordinate], dict]:
    async def route_leg(start: Coordinate, end: Coordinate) -> list[Coordinate]:
        leg_locations = _valhalla_locations(request, [start, end])
        payload = await _route_return(client, base_url, request, leg_locations, exclusions)
        leg_coordinates = _valhalla_coordinates(payload)
        if len(leg_coordinates) < 2:
            raise ValueError("Valhalla n’a renvoyé aucun segment de boucle exploitable.")
        return leg_coordinates

    legs = await asyncio.gather(
        *(
            route_leg(locations[index], locations[index + 1])
            for index in range(len(locations) - 1)
        )
    )
    coordinates: list[Coordinate] = []
    for leg_coordinates in legs:
        if coordinates:
            leg_coordinates = leg_coordinates[1:]
        coordinates.extend(leg_coordinates)
    trace_payload = await _post_valhalla_trace(client, base_url, coordinates)
    return coordinates, trace_payload


async def _generate_loop_route(
    request: GenerateRequest,
    base_url: str,
    wind: dict | None = None,
    rng: random.Random | None = None,
) -> GeneratedRoute:
    expected_m = request.distance_km * 1000
    rng = rng or random.Random()
    base_bearing = wind["direction_deg"] if wind else None
    best: tuple[bool, bool, int, int, float, list[Coordinate], list[dict]] | None = None
    last_error: Exception | None = None
    radius_scale = 1.0

    timeout = httpx.Timeout(120.0, connect=10.0)
    async with httpx.AsyncClient(timeout=timeout) as client:
        for _ in range(4):
            count = rng.randint(4, 6)
            radius = _loop_radius(expected_m, count, radius_scale)
            center_bearing = (
                base_bearing + 90 if base_bearing is not None else rng.uniform(0, 360)
            ) + rng.uniform(-15, 15)
            center = destination(request.start, center_bearing, radius)
            start_angle = (center_bearing + 180) % 360
            waypoints = _loop_waypoints(center, radius, start_angle, count, rng)
            locations = [request.start, *waypoints, request.start]
            exclusions: list[dict] = []

            for _ in range(2):
                try:
                    coordinates, trace_payload = await _route_loop_candidate(
                        client, base_url, request, locations, exclusions
                    )
                except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
                    last_error = exc
                    break

                segments = _road_segments(trace_payload, coordinates)
                repetition = _repeated_road_runs(trace_payload.get("edges", []))
                distance_m = path_distance_m(coordinates)
                distance_error = abs(distance_m - expected_m) / expected_m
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
                    segments,
                )
                if best is None or candidate[:5] < best[:5]:
                    best = candidate
                if distance_error > 0.2 or repetition <= 1:
                    break
                updated_exclusions = _repeat_exclusions(trace_payload, coordinates, exclusions)
                if len(updated_exclusions) == len(exclusions):
                    break
                exclusions = updated_exclusions

            if best is not None and not best[0] and not best[1] and best[2] <= 0:
                break
            if best is not None and best[1]:
                best_distance = path_distance_m(best[5]) or expected_m
                radius_scale *= min(2.0, max(0.5, expected_m / best_distance))

    if best is None:
        if last_error is not None:
            raise last_error
        raise ValueError("Impossible de construire une boucle exploitable.")
    _, _, _, repetition, distance_error, coordinates, segments = best
    distance_m = path_distance_m(coordinates)
    warning = None
    if distance_error > 0.2:
        warning = (
            f"Distance réelle : {distance_m / 1000:.1f} km "
            f"(demandée : {request.distance_km:.1f} km)."
        )
    if repetition > 1:
        repetition_warning = f"Le tracé partage encore {repetition} portions de route."
        warning = f"{warning} {repetition_warning}" if warning else repetition_warning
    return GeneratedRoute(
        coordinates=coordinates,
        routing_mode="valhalla",
        warning=warning,
        road_segments=segments,
    )


async def generate_route(
    request: GenerateRequest, rng: random.Random | None = None
) -> GeneratedRoute:
    if request.shape == "boucle" and request.distance_km > MAX_PUBLIC_LOOP_DISTANCE_KM:
        raise HTTPException(
            status_code=422,
            detail=(
                f"Pour une boucle, la distance maximale est de {MAX_PUBLIC_LOOP_DISTANCE_KM} km "
                "avec le service Valhalla public."
            ),
        )
    base_url = os.environ.get("VALHALLA_BASE_URL", "").strip() or DEFAULT_VALHALLA_BASE_URL
    if base_url == "demo":
        return GeneratedRoute(
            coordinates=_demo_coordinates(request),
            routing_mode="demo",
            warning="Mode démo explicite : le tracé ne suit pas les routes.",
            road_segments=[],
        )

    raw_wind, wind_warning = await request_wind(request)
    locations = _locations(request) if request.shape != "boucle" else []
    try:
        if request.shape == "boucle":
            generated = await _generate_loop_route(request, base_url, raw_wind, rng)
        else:
            async with httpx.AsyncClient(timeout=30) as client:
                payload = await _post_valhalla_route(
                    client,
                    base_url,
                    request,
                    _valhalla_locations(request, locations),
                )
                coordinates = _valhalla_coordinates(payload)
                road_segments: list[dict] = []
                if len(coordinates) >= 2:
                    trace_payload = await _post_valhalla_trace(client, base_url, coordinates)
                    road_segments = _road_segments(trace_payload, coordinates)
            if len(coordinates) < 2:
                raise HTTPException(status_code=502, detail="Valhalla n’a renvoyé aucune trace exploitable.")

            distance_m = path_distance_m(coordinates)
            expected_m = request.distance_km * 1000
            warning = None
            if abs(distance_m - expected_m) / expected_m > 0.2:
                warning = (
                    f"Distance réelle : {distance_m / 1000:.1f} km "
                    f"(demandée : {request.distance_km:.1f} km)."
                )
            generated = GeneratedRoute(
                coordinates=coordinates,
                routing_mode="valhalla",
                warning=warning,
                road_segments=road_segments,
            )
    except (httpx.HTTPError, KeyError, TypeError, ValueError) as exc:
        if isinstance(exc, httpx.HTTPStatusError):
            status = exc.response.status_code
            try:
                valhalla_error = str(exc.response.json().get("error", ""))
            except ValueError:
                valhalla_error = ""
            if status == 400 and "max distance limit" in valhalla_error:
                raise HTTPException(
                    status_code=422,
                    detail="Trajet trop long pour le service Valhalla public (150 km maximum par trajet).",
                ) from exc
            if status == 400 and valhalla_error:
                raise HTTPException(
                    status_code=422, detail=f"Valhalla a refusé le trajet : {valhalla_error}"
                ) from exc
            if valhalla_error:
                raise HTTPException(
                    status_code=502,
                    detail=f"Valhalla a renvoyé une erreur {status} : {valhalla_error}",
                ) from exc
            raise HTTPException(
                status_code=502, detail=f"Valhalla a renvoyé une erreur HTTP {status}."
            ) from exc
        if isinstance(exc, httpx.TimeoutException):
            raise HTTPException(
                status_code=502, detail="Valhalla ne répond pas à temps (timeout)."
            ) from exc
        if isinstance(exc, httpx.ConnectError):
            raise HTTPException(
                status_code=502, detail="Impossible de contacter Valhalla (connexion impossible)."
            ) from exc
        if isinstance(exc, ValueError):
            raise HTTPException(status_code=502, detail=str(exc)) from exc
        raise HTTPException(status_code=502, detail="Valhalla inaccessible ou réponse invalide.") from exc

    if raw_wind is not None:
        generated.wind = build_wind_info(generated.coordinates, raw_wind)
        if request.shape != "boucle":
            wind_notes: list[str] = []
            if generated.wind.headwind_first_half_kmh > 15:
                wind_notes.append(
                    f"Vent de face sur la première moitié (~{generated.wind.headwind_first_half_kmh:.0f} km/h)."
                )
            if generated.wind.headwind_second_half_kmh > 15:
                wind_notes.append(
                    f"Vent de face sur la deuxième moitié (~{generated.wind.headwind_second_half_kmh:.0f} km/h) : prévois plus d’effort."
                )
            if wind_notes:
                note = " ".join(wind_notes)
                generated.warning = f"{generated.warning} {note}" if generated.warning else note
    if wind_warning:
        generated.warning = f"{generated.warning} {wind_warning}" if generated.warning else wind_warning
    return generated
