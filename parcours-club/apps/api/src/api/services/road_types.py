import re

from api.schemas.parcours import Coordinate, RoadSegment, RoadSegmentKind
from api.services.geo import path_distance_m

NATIONAL_ROAD = re.compile(r"(?:^|\b)N\s?\d+(?:\b|$)", re.IGNORECASE)
DEPARTMENTAL_ROAD = re.compile(r"(?:^|\b)D\s?\d+(?:\b|$)", re.IGNORECASE)


def classify_road(
    road_class: str | None,
    use: str | None,
    cycle_lane: str | None,
    bicycle_network: int | None,
    names: list[str],
) -> RoadSegmentKind:
    if use == "cycleway" or cycle_lane in {"dedicated", "shared", "exclusive"} or bicycle_network:
        return "cycleway"
    if road_class in {"motorway", "trunk"} or any(NATIONAL_ROAD.search(name) for name in names):
        return "national"
    if any(DEPARTMENTAL_ROAD.search(name) for name in names):
        return "departmental"
    if road_class in {"primary", "secondary"}:
        return "primary"
    if road_class in {"tertiary", "unclassified", "residential", "service_other", "living_street"}:
        return "local"
    if use in {"road", "living_street"}:
        return "local"
    return "other"


def cycleway_distance_m(coordinates: list[Coordinate], segments: list[RoadSegment]) -> float:
    total = 0.0
    for segment in segments:
        if segment.kind != "cycleway":
            continue
        start = min(segment.start_index, len(coordinates) - 1)
        end = min(segment.end_index, len(coordinates) - 1)
        if start < 0 or end <= start:
            continue
        total += path_distance_m(coordinates[start : end + 1])
    return total
