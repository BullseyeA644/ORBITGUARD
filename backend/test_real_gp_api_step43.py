"""Offline FastAPI authentication/route test for Step 43.

Runs against existing backend auth without contacting CelesTrak or opening
coordination event storage. Do not interpret fixture records as real observations.
"""
from os import environ
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.real_gp_catalog import router
from app.services.real_gp_catalog import ProviderFetchError

DEMO = {
    "mode": "real_gp_catalog_only", "source_id": "celestrak_gp_stations",
    "provider": "CelesTrak", "records": [], "object_count": 0,
}


def main():
    app = FastAPI()
    app.include_router(router)
    with patch.dict(environ, {
        "ORBITGUARD_OPERATOR_A_KEY": "step43-integration-operator-a-key",
        "ORBITGUARD_OPERATOR_B_KEY": "step43-integration-operator-b-key",
    }):
        with TestClient(app) as client:
            path = "/api/v1/coordination/real-data/stations"
            with patch("app.api.real_gp_catalog.get_station_catalog", return_value=DEMO) as fake_fetch:
                assert client.get(path).status_code == 401, "Missing key must be blocked"
                assert client.get(path, headers={"X-Operator-Key": "wrong"}).status_code == 401, "Invalid key blocked"
                a = client.get(path, headers={"X-Operator-Key": "step43-integration-operator-a-key"})
                b = client.get(path, headers={"X-Operator-Key": "step43-integration-operator-b-key"})
                assert a.status_code == b.status_code == 200, (a.status_code, b.status_code)
                assert a.json() == b.json(), "Both operators see same catalogue"
                assert fake_fetch.call_count == 2, "No provider fetch for unauthorized requests"
                assert client.post(path, headers={"X-Operator-Key": "step43-integration-operator-a-key"}).status_code == 405, "Read-only endpoint"
            with patch("app.api.real_gp_catalog.get_station_catalog", side_effect=ProviderFetchError("offline provider error")):
                unavailable = client.get(path, headers={"X-Operator-Key": "step43-integration-operator-a-key"})
                assert unavailable.status_code == 503, unavailable.text
                assert "offline provider error" in unavailable.json().get("detail", "")
    print("STEP 43 AUTHENTICATED READ-ONLY REAL GP API SUCCESSFUL!")

if __name__ == '__main__':
    main()
