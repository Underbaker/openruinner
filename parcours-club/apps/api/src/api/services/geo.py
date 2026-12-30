import random
from math import asin, atan2, cos, degrees, pi, radians, sin, sqrt

from api.schemas.parcours import Coordinate

EARTH_RADIUS_M = 6_371_008.8


def haversine_m(a: Coordinate, b: Coordinate) -> float:
    lat1, lon1 = radians(a[0]), radians(a[1])
    lat2, lon2 = radians(b[0]), radians(b[1])
    dlat, dlon = lat2 - lat1, lon2 - lon1
    h = sin(dlat / 2) ** 2 + cos(lat1) * cos(lat2) * sin(dlon / 2) ** 2
    return 2 * EARTH_RADIUS_M * asin(sqrt(h))


def path_distance_m(points: list[Coordinate]) -> float:
    return sum(haversine_m(a, b) for a, b in zip(points, points[1:]))


def destination(point: Coordinate, bearing_deg: float, distance_m: float) -> Coordinate:
    lat1, lon1 = radians(point[0]), radians(point[1])
    bearing = radians(bearing_deg)
    angular = distance_m / EARTH_RADIUS_M
    lat2 = asin(sin(lat1) * cos(angular) + cos(lat1) * sin(angular) * cos(bearing))
    lon2 = lon1 + atan2(
        sin(bearing) * sin(angular) * cos(lat1),
        cos(angular) - sin(lat1) * sin(lat2),
    )
    longitude = (degrees(lon2) + 540) % 360 - 180
    return degrees(lat2), longitude


def loop_radius(expected_m: float, count: int, scale: float) -> float:
    straight_perimeter = expected_m / 1.25
    perimeter_factor = 2 * count * sin(pi / count)
    return max(100.0, straight_perimeter / perimeter_factor * scale)


def loop_waypoints(
    center: Coordinate,
    radius: float,
    start_angle: float,
    count: int,
    rng: random.Random,
    radial_jitter: float = 0.15,
    angle_jitter: float = 0.15,
) -> list[Coordinate]:
    step = 360 / count
    waypoints: list[Coordinate] = []
    for index in range(1, count):
        angle = start_angle + index * step + rng.uniform(-step * angle_jitter, step * angle_jitter)
        point_radius = radius * rng.uniform(1 - radial_jitter, 1 + radial_jitter)
        waypoints.append(destination(center, angle, point_radius))
    return waypoints


def loop_shape_parameters(style: str, rng: random.Random) -> tuple[int, float, float, float, float]:
    if style == "circle":
        return 12, 0.02, 0.02, 5, 0.0
    if style == "square":
        return 4, 0.02, 0.02, 5, 0.0
    return rng.randint(3, 8), 0.3, 0.15, 45, 0.15


def initial_bearing_deg(a: Coordinate, b: Coordinate) -> float:
    lat1, lat2 = radians(a[0]), radians(b[0])
    dlon = radians(b[1] - a[1])
    y = sin(dlon) * cos(lat2)
    x = cos(lat1) * sin(lat2) - sin(lat1) * cos(lat2) * cos(dlon)
    return (degrees(atan2(y, x)) + 360) % 360


def interpolate(a: Coordinate, b: Coordinate, ratio: float) -> Coordinate:
    return a[0] + (b[0] - a[0]) * ratio, a[1] + (b[1] - a[1]) * ratio


def sample_points(points: list[Coordinate], max_points: int = 120) -> list[Coordinate]:
    if len(points) <= max_points:
        return points
    if max_points < 2:
        raise ValueError("max_points must be at least 2")
    step = (len(points) - 1) / (max_points - 1)
    return [points[round(index * step)] for index in range(max_points)]


def average_nearest_m(a: list[Coordinate], b: list[Coordinate]) -> float:
    if not a or not b:
        return float("inf")
    return sum(min(haversine_m(point, other) for other in b) for point in a) / len(a)


def decode_polyline(encoded: str, precision: int = 6) -> list[Coordinate]:
    factor = 10**precision
    index = 0
    lat = 0
    lon = 0
    points: list[Coordinate] = []

    def read_value() -> int:
        nonlocal index
        result = 0
        shift = 0
        while True:
            if index >= len(encoded):
                raise ValueError("Encoded polyline is truncated")
            byte = ord(encoded[index]) - 63
            index += 1
            result |= (byte & 0x1F) << shift
            shift += 5
            if byte < 0x20:
                return (result >> 1) ^ -(result & 1)

    while index < len(encoded):
        lat += read_value()
        lon += read_value()
        points.append((lat / factor, lon / factor))
    return points


def encode_polyline(points: list[Coordinate], precision: int = 6) -> str:
    factor = 10**precision
    previous_lat = 0
    previous_lon = 0
    encoded: list[str] = []

    for latitude, longitude in points:
        lat = round(latitude * factor)
        lon = round(longitude * factor)
        for value in (lat - previous_lat, lon - previous_lon):
            shifted = ~(value << 1) if value < 0 else value << 1
            while shifted >= 0x20:
                encoded.append(chr((0x20 | (shifted & 0x1F)) + 63))
                shifted >>= 5
            encoded.append(chr(shifted + 63))
        previous_lat = lat
        previous_lon = lon

    return "".join(encoded)
