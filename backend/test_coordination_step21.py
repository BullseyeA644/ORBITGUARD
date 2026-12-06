r"""Run from backend with: .\venv\Scripts\python.exe test_coordination_step21.py

Test keys stay inside this Python process; do not use them for a public server.
Adds demo intents to the existing SQLite database when successful.
"""

import os
from datetime import datetime, timedelta, timezone

from fastapi import FastAPI
from fastapi.testclient import TestClient
from app.api.coordination import router

os.environ["ORBITGUARD_OPERATOR_A_KEY"] = "local-only-test-key-operator-a-2026"
os.environ["ORBITGUARD_OPERATOR_B_KEY"] = "local-only-test-key-operator-b-2026"

app = FastAPI()
app.include_router(router)
client = TestClient(app)
base = "/api/v1/coordination"
headers_a = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_A_KEY"]}
headers_b = {"X-Operator-Key": os.environ["ORBITGUARD_OPERATOR_B_KEY"]}

# These are separate simulated operator clients, not real spacecraft owners.
a = client.get(f"{base}/me", headers=headers_a)
b = client.get(f"{base}/me", headers=headers_b)
assert a.status_code == b.status_code == 200, (a.text, b.text)
assert a.json()["owned_norad_ids"] == [10001]
assert b.json()["owned_norad_ids"] == [10002]
print("Operator A owns:", a.json()["owned_norad_ids"])
print("Operator B owns:", b.json()["owned_norad_ids"])

future = (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()
intent_a = {
    "norad_id": 10001,
    "direction": "prograde",
    "delta_v_m_s": 0.1,
    "planned_at_utc": future,
}

# A cannot claim ownership of B's satellite.
invalid = client.post(
    f"{base}/events/DEMO-001/intents", headers=headers_a,
    json={**intent_a, "norad_id": 10002},
)
assert invalid.status_code == 403, invalid.text
print("A submitting for B's satellite:", invalid.status_code, "(blocked)")

created_a = client.post(
    f"{base}/events/DEMO-001/intents", headers=headers_a, json=intent_a,
)
assert created_a.status_code == 201, created_a.text
id_a = created_a.json()["intent"]["intent_id"]

shared_for_b = client.get(f"{base}/events/DEMO-001/intents", headers=headers_b)
assert shared_for_b.status_code == 200
assert id_a in {item["intent_id"] for item in shared_for_b.json()["intents"]}
print("B sees A's new intent: YES")

created_b = client.post(
    f"{base}/events/DEMO-001/intents", headers=headers_b,
    json={**intent_a, "norad_id": 10002, "direction": "retrograde"},
)
assert created_b.status_code == 201, created_b.text
id_b = created_b.json()["intent"]["intent_id"]

shared_for_a = client.get(f"{base}/events/DEMO-001/intents", headers=headers_a)
assert shared_for_a.status_code == 200
assert id_b in {item["intent_id"] for item in shared_for_a.json()["intents"]}
print("A sees B's new intent: YES")
print("Event version:", shared_for_a.json()["event_version"])
print("MULTI-OPERATOR COORDINATION SUCCESSFUL!")
