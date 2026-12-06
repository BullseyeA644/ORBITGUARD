"""Verify live CelesTrak endpoints return HTTP 503 instead of 500 on provider failures."""

from unittest.mock import AsyncMock, patch

import httpx
from fastapi.testclient import TestClient

from app.main import app


client = TestClient(app)


def test_objects_returns_503_when_celestrak_unreachable():
    err = httpx.ConnectError("upstream offline")
    with patch("app.api.objects.fetch_space_objects", new=AsyncMock(side_effect=err)):
        resp = client.get("/api/v1/objects/")
        assert resp.status_code == 503
        assert "unavailable" in resp.json()["detail"].lower()

        pos = client.get("/api/v1/objects/25544/position")
        assert pos.status_code == 503


def test_conjunctions_returns_503_when_celestrak_malformed():
    with patch("app.api.conjunctions.fetch_space_objects", new=AsyncMock(side_effect=KeyError("OBJECT_NAME"))):
        closest = client.get("/api/v1/conjunctions/closest?norad_id_a=25544&norad_id_b=48274")
        assert closest.status_code == 503

        scan = client.get("/api/v1/conjunctions/scan")
        assert scan.status_code == 503

        save = client.post("/api/v1/conjunctions/scan-and-save")
        assert save.status_code == 503
