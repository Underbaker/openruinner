from collections.abc import Generator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from api.routers.api.app import require_caller
from api.routers.api.app import parcours as parcours_router
from db.models.parcours import Parcours

from conftest import build_app
from test_parcours_services import LOOP_GPX


@pytest.fixture
def client_and_records(monkeypatch: pytest.MonkeyPatch) -> Generator[tuple[TestClient, list[Parcours]]]:
    records: list[Parcours] = []

    async def list_mock() -> list[Parcours]:
        return list(records)

    async def add_mock(record: Parcours) -> Parcours:
        records.append(record)
        return record

    async def get_mock(parcours_id):
        return next((record for record in records if str(record.id) == str(parcours_id)), None)

    async def delete_mock(parcours_id):
        for index, record in enumerate(records):
            if str(record.id) == str(parcours_id):
                records.pop(index)
                return True
        return False

    monkeypatch.setattr(parcours_router, "list_parcours", list_mock)
    monkeypatch.setattr(parcours_router, "add_parcours", add_mock)
    monkeypatch.setattr(parcours_router, "get_parcours", get_mock)
    monkeypatch.setattr(parcours_router, "delete_parcours", delete_mock)
    app: FastAPI = build_app()
    app.dependency_overrides[require_caller] = lambda: None
    with TestClient(app) as client:
        yield client, records


def test_import_list_duplicate_and_export(client_and_records) -> None:
    client, records = client_and_records
    assert client.get("/api/parcours").json() == []

    first = client.post(
        "/api/parcours/import",
        files={"file": ("boucle.gpx", LOOP_GPX.encode(), "application/gpx+xml")},
    )
    assert first.status_code == 200
    assert first.json()["parcours"]["name"] == "Boucle test"
    assert first.json()["duplicates"] == []
    assert len(records) == 1

    second = client.post(
        "/api/parcours/import",
        files={"file": ("boucle.gpx", LOOP_GPX.encode(), "application/gpx+xml")},
    )
    assert second.status_code == 200
    assert second.json()["duplicates"][0]["level"] == "exact"
    assert len(client.get("/api/parcours").json()) == 2

    parcours_id = records[0].id
    exported = client.get(f"/api/parcours/{parcours_id}/gpx")
    assert exported.status_code == 200
    assert exported.headers["content-type"].startswith("application/gpx+xml")
    assert "Boucle test" in exported.text
    assert "<trkpt" in exported.text


def test_delete_route(client_and_records) -> None:
    client, records = client_and_records
    imported = client.post(
        "/api/parcours/import",
        files={"file": ("boucle.gpx", LOOP_GPX.encode(), "application/gpx+xml")},
    )
    assert imported.status_code == 200
    parcours_id = records[0].id

    response = client.delete(f"/api/parcours/{parcours_id}")

    assert response.status_code == 204
    assert records == []
    assert client.get(f"/api/parcours/{parcours_id}/gpx").status_code == 404
    assert client.delete(f"/api/parcours/{parcours_id}").status_code == 404


def test_generate_demo_route(client_and_records, monkeypatch: pytest.MonkeyPatch) -> None:
    client, records = client_and_records
    monkeypatch.setenv("VALHALLA_BASE_URL", "demo")
    response = client.post(
        "/api/parcours/generate",
        json={
            "name": "Nouvelle boucle",
            "distance_km": 8,
            "shape": "boucle",
            "start": [45.0, 6.0],
        },
    )
    assert response.status_code == 200
    data = response.json()
    assert data["routing_mode"] == "demo"
    assert "Mode démo" in data["warning"]
    assert data["parcours"]["shape"] == "boucle"
    assert len(records) == 1


def test_generate_requires_arrival_for_line(client_and_records) -> None:
    client, _ = client_and_records
    response = client.post(
        "/api/parcours/generate",
        json={"name": "Ligne", "distance_km": 5, "shape": "ligne", "start": [45.0, 6.0]},
    )
    assert response.status_code == 422
    assert "arrivée" in response.json()["detail"]


def test_import_batch_handles_multiple_files_and_duplicates(client_and_records) -> None:
    client, records = client_and_records
    response = client.post(
        "/api/parcours/import-batch",
        files=[
            ("files", ("boucle.gpx", LOOP_GPX.encode(), "application/gpx+xml")),
            ("files", ("invalide.gpx", b"not a gpx", "application/gpx+xml")),
            ("files", ("boucle-bis.gpx", LOOP_GPX.encode(), "application/gpx+xml")),
        ],
    )
    assert response.status_code == 200
    data = response.json()
    assert len(data["results"]) == 2
    assert data["results"][0]["duplicates"] == []
    assert data["results"][1]["duplicates"][0]["level"] == "exact"
    assert len(data["errors"]) == 1
    assert data["errors"][0]["filename"] == "invalide.gpx"
    assert len(records) == 2
