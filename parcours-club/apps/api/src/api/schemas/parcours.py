from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Coordinate = tuple[Latitude, Longitude]
RouteShape = Literal["boucle", "aller_retour", "ligne"]
StoredShape = Literal["boucle", "aller_retour", "ligne", "inconnu"]
RoadSegmentKind = Literal["cycleway", "national", "departmental", "primary", "local", "other"]


class RoadSegment(BaseModel):
    start_index: int = Field(ge=0)
    end_index: int = Field(ge=0)
    kind: RoadSegmentKind
    names: list[str] = Field(default_factory=list)
    road_class: str | None = None
    use: str | None = None
    cycle_lane: str | None = None
    bicycle_network: int | None = None


class ParcoursResponse(BaseModel):
    id: UUID
    name: str
    source: str
    shape: StoredShape
    distance_m: float
    coordinates: list[Coordinate]
    road_segments: list[RoadSegment] = Field(default_factory=list)
    cycleway_distance_m: float = Field(default=0, ge=0)
    created_at: datetime


class DuplicateWarning(BaseModel):
    id: UUID
    name: str
    level: Literal["exact", "proche"]


class ImportResponse(BaseModel):
    parcours: ParcoursResponse
    duplicates: list[DuplicateWarning]


class ImportErrorItem(BaseModel):
    filename: str
    error: str


class BatchImportResponse(BaseModel):
    results: list[ImportResponse]
    errors: list[ImportErrorItem] = Field(default_factory=list)


class WindInfo(BaseModel):
    speed_kmh: float
    direction_deg: float
    headwind_first_half_kmh: float
    headwind_second_half_kmh: float
    summary: str


class GenerateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    distance_km: float = Field(gt=0, le=1000)
    shape: RouteShape
    start: Coordinate
    end: Coordinate | None = None
    avoid_national_roads: bool = False
    departure_at: datetime | None = None
    loop_style: Literal["random", "circle", "square"] = "random"


class GenerateResponse(ImportResponse):
    routing_mode: Literal["valhalla", "brouter", "demo"]
    warning: str | None = None
    wind: WindInfo | None = None
