from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, File, HTTPException, UploadFile
from fastapi.responses import Response

from db.accessors.parcours import add_parcours, delete_parcours, get_parcours, list_parcours
from db.models.parcours import Parcours

from api.schemas.parcours import (
    BatchImportResponse,
    GenerateRequest,
    GenerateResponse,
    ImportErrorItem,
    ImportResponse,
    ParcoursResponse,
    RoadSegment,
)
from api.services.duplicates import find_duplicates
from api.services.geo import path_distance_m
from api.services.gpx import coordinates_to_gpx, parse_gpx
from api.services.road_types import cycleway_distance_m
from api.services.routing import generate_route as build_route

router = APIRouter(tags=["parcours"])


def _coordinates(record: Parcours) -> list[tuple[float, float]]:
    return [(float(point[0]), float(point[1])) for point in record.coordinates]


def _response(record: Parcours) -> ParcoursResponse:
    coordinates = _coordinates(record)
    segments = [RoadSegment.model_validate(segment) for segment in record.road_segments or []]
    return ParcoursResponse(
        id=record.id,
        name=record.name,
        source=record.source,
        shape=record.shape,
        distance_m=record.distance_m,
        coordinates=coordinates,
        road_segments=segments,
        cycleway_distance_m=cycleway_distance_m(coordinates, segments),
        created_at=record.created_at,
    )


def _record(
    name: str,
    source: str,
    shape: str,
    coordinates: list[tuple[float, float]],
    road_segments: list[dict] | None = None,
) -> Parcours:
    return Parcours(
        name=name,
        source=source,
        shape=shape,
        distance_m=path_distance_m(coordinates),
        coordinates=[[lat, lon] for lat, lon in coordinates],
        road_segments=road_segments or [],
    )


@router.get("", response_model=list[ParcoursResponse])
async def list_routes() -> list[ParcoursResponse]:
    return [_response(record) for record in await list_parcours()]


async def _import_upload(file: UploadFile, existing: list[Parcours]) -> tuple[ImportResponse, Parcours]:
    content = await file.read()
    parsed = parse_gpx(content, file.filename or "parcours.gpx")
    record = _record(parsed.name, "import", parsed.shape, parsed.coordinates)
    record.distance_m = parsed.distance_m
    duplicates = find_duplicates(record, existing)
    saved = await add_parcours(record)
    return ImportResponse(parcours=_response(saved), duplicates=duplicates), saved


@router.post("/import", response_model=ImportResponse)
async def import_route(file: Annotated[UploadFile, File()]) -> ImportResponse:
    try:
        response, _ = await _import_upload(file, await list_parcours())
    except ValueError as exc:
        raise HTTPException(status_code=400, detail=str(exc)) from exc
    return response


@router.post("/import-batch", response_model=BatchImportResponse)
async def import_routes(files: Annotated[list[UploadFile], File()]) -> BatchImportResponse:
    existing = await list_parcours()
    results: list[ImportResponse] = []
    errors: list[ImportErrorItem] = []
    for file in files:
        try:
            result, saved = await _import_upload(file, existing)
        except ValueError as exc:
            errors.append(ImportErrorItem(filename=file.filename or "parcours.gpx", error=str(exc)))
            continue
        existing.append(saved)
        results.append(result)
    return BatchImportResponse(results=results, errors=errors)


@router.post("/generate", response_model=GenerateResponse)
async def generate_route(payload: GenerateRequest) -> GenerateResponse:
    try:
        generated = await build_route(payload)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    existing = await list_parcours()
    record = _record(
        payload.name,
        "generated",
        payload.shape,
        generated.coordinates,
        generated.road_segments,
    )
    duplicates = find_duplicates(record, existing)
    saved = await add_parcours(record)
    return GenerateResponse(
        parcours=_response(saved),
        duplicates=duplicates,
        routing_mode=generated.routing_mode,
        warning=generated.warning,
        wind=generated.wind,
    )


@router.delete("/{parcours_id}", status_code=204)
async def delete_route(parcours_id: UUID) -> Response:
    if not await delete_parcours(parcours_id):
        raise HTTPException(status_code=404, detail="Parcours introuvable")
    return Response(status_code=204)


@router.get("/{parcours_id}/gpx")
async def export_route(parcours_id: UUID) -> Response:
    record = await get_parcours(parcours_id)
    if record is None:
        raise HTTPException(status_code=404, detail="Parcours introuvable")
    filename = "".join(character if character.isalnum() else "-" for character in record.name.lower()).strip("-")
    filename = filename or "parcours"
    return Response(
        content=coordinates_to_gpx(record.name, _coordinates(record)),
        media_type="application/gpx+xml",
        headers={"Content-Disposition": f'attachment; filename="{filename}.gpx"'},
    )
