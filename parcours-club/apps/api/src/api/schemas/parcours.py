from datetime import datetime
from typing import Annotated, Literal
from uuid import UUID

from pydantic import BaseModel, Field

Latitude = Annotated[float, Field(ge=-90, le=90)]
Longitude = Annotated[float, Field(ge=-180, le=180)]
Coordinate = tuple[Latitude, Longitude]
RouteShape = Literal["boucle", "aller_retour", "ligne"]
StoredShape = Literal["boucle", "aller_retour", "ligne", "inconnu"]


class ParcoursResponse(BaseModel):
    id: UUID
    name: str
    source: str
    shape: StoredShape
    distance_m: float
    coordinates: list[Coordinate]
    created_at: datetime


class DuplicateWarning(BaseModel):
    id: UUID
    name: str
    level: Literal["exact", "proche"]


class ImportResponse(BaseModel):
    parcours: ParcoursResponse
    duplicates: list[DuplicateWarning]


class GenerateRequest(BaseModel):
    name: str = Field(min_length=1, max_length=200)
    distance_km: float = Field(gt=0, le=1000)
    shape: RouteShape
    start: Coordinate
    end: Coordinate | None = None
    avoid_national_roads: bool = False


class GenerateResponse(ImportResponse):
    routing_mode: Literal["valhalla", "demo"]
    warning: str | None = None
