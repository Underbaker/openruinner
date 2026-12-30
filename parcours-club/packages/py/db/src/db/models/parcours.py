from datetime import UTC, datetime
from uuid import UUID, uuid4

from sqlalchemy import JSON, Column
from sqlmodel import Field, SQLModel


class Parcours(SQLModel, table=True):
    __tablename__ = "parcours"

    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(max_length=200)
    source: str = Field(max_length=30)
    shape: str = Field(max_length=30)
    distance_m: float = Field(ge=0)
    coordinates: list[list[float]] = Field(sa_column=Column(JSON, nullable=False))
    road_segments: list[dict] = Field(default_factory=list, sa_column=Column(JSON, nullable=True))
    created_at: datetime = Field(default_factory=lambda: datetime.now(UTC))
