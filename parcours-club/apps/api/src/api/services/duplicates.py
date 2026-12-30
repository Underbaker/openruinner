from collections.abc import Sequence

from db.models.parcours import Parcours

from api.schemas.parcours import Coordinate, DuplicateWarning
from api.services.geo import average_nearest_m, sample_points


def _coordinates(record: Parcours) -> list[Coordinate]:
    return [(float(point[0]), float(point[1])) for point in record.coordinates]


def find_duplicates(candidate: Parcours, existing: Sequence[Parcours]) -> list[DuplicateWarning]:
    warnings: list[DuplicateWarning] = []
    candidate_points = sample_points(_coordinates(candidate), 100)
    for record in existing:
        if record.id == candidate.id:
            continue
        record_points = sample_points(_coordinates(record), 100)
        forward = average_nearest_m(candidate_points, record_points)
        backward = average_nearest_m(record_points, candidate_points)
        proximity = (forward + backward) / 2
        distance_ratio = abs(candidate.distance_m - record.distance_m) / max(
            candidate.distance_m, record.distance_m, 1
        )
        if proximity <= 30 and distance_ratio <= 0.08:
            level = "exact"
        elif proximity <= 150 and distance_ratio <= 0.25:
            level = "proche"
        else:
            continue
        warnings.append(DuplicateWarning(id=record.id, name=record.name, level=level))
    return warnings
