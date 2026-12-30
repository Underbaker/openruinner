from dataclasses import dataclass
from xml.etree import ElementTree as ET

from api.schemas.parcours import Coordinate
from api.services.geo import haversine_m, path_distance_m, sample_points

MAX_STORED_POINTS = 1000
MAX_GPX_BYTES = 10_000_000


@dataclass
class ParsedRoute:
    name: str
    coordinates: list[Coordinate]
    distance_m: float
    shape: str


def _local_name(tag: str) -> str:
    return tag.rpartition("}")[2]


def classify_shape(points: list[Coordinate], distance_m: float) -> str:
    if len(points) < 2 or distance_m <= 0:
        return "inconnu"
    start_end = haversine_m(points[0], points[-1])
    if start_end > max(500, distance_m * 0.2):
        return "ligne"
    max_from_start = max(haversine_m(points[0], point) for point in points)
    if max_from_start > 0 and distance_m / max_from_start < 2.5:
        return "aller_retour"
    return "boucle"


def parse_gpx(content: bytes, filename: str) -> ParsedRoute:
    if len(content) > MAX_GPX_BYTES:
        raise ValueError("Le fichier GPX est trop volumineux (10 Mo maximum).")
    try:
        root = ET.fromstring(content)
    except ET.ParseError as exc:
        raise ValueError("Le fichier GPX est invalide.") from exc
    if _local_name(root.tag) != "gpx":
        raise ValueError("Le fichier ne contient pas de document GPX.")

    name = filename or "Parcours importé"
    for element in root.iter():
        if _local_name(element.tag) == "name" and element.text and element.text.strip():
            name = element.text.strip()
            break

    points: list[Coordinate] = []
    for element in root.iter():
        if _local_name(element.tag) not in {"trkpt", "rtept"}:
            continue
        try:
            point = (float(element.attrib["lat"]), float(element.attrib["lon"]))
        except (KeyError, TypeError, ValueError):
            continue
        if -90 <= point[0] <= 90 and -180 <= point[1] <= 180:
            points.append(point)

    if len(points) < 2:
        waypoints = []
        for element in root.iter():
            if _local_name(element.tag) != "wpt":
                continue
            try:
                point = (float(element.attrib["lat"]), float(element.attrib["lon"]))
            except (KeyError, TypeError, ValueError):
                continue
            if -90 <= point[0] <= 90 and -180 <= point[1] <= 180:
                waypoints.append(point)
        points = waypoints

    distance_m = path_distance_m(points)
    if len(points) < 2 or distance_m <= 0:
        raise ValueError("Le GPX ne contient pas de trace exploitable.")

    return ParsedRoute(
        name=name,
        coordinates=sample_points(points, MAX_STORED_POINTS),
        distance_m=distance_m,
        shape=classify_shape(points, distance_m),
    )


def coordinates_to_gpx(name: str, coordinates: list[Coordinate]) -> str:
    namespace = "http://www.topografix.com/GPX/1/1"
    ET.register_namespace("", namespace)
    root = ET.Element(f"{{{namespace}}}gpx", {"version": "1.1", "creator": "Parcours club"})
    track = ET.SubElement(root, f"{{{namespace}}}trk")
    ET.SubElement(track, f"{{{namespace}}}name").text = name
    segment = ET.SubElement(track, f"{{{namespace}}}trkseg")
    for lat, lon in coordinates:
        ET.SubElement(
            segment,
            f"{{{namespace}}}trkpt",
            {"lat": f"{lat:.6f}", "lon": f"{lon:.6f}"},
        )
    return ET.tostring(root, encoding="utf-8", xml_declaration=True).decode()
