from __future__ import annotations

import os

from fastapi.testclient import TestClient

from src.api import app
from src.auth import load_keys
from src.utils.run_store import clear

os.environ["FPA_API_KEYS"] = "testkey:admin"
load_keys()


def test_api_run_lifecycle():
    clear("api-test")
    with TestClient(app) as client:
        headers = {"X-API-Key": "testkey"}

        # health + metrics (no auth required)
        assert client.get("/health").status_code == 200
        assert client.get("/metrics").status_code == 200
        assert client.get("/").status_code == 200

        # start a run -> should pause for HITL approval
        resp = client.post("/runs", headers=headers)
        assert resp.status_code == 202
        run = resp.json()
        run_id = run["run_id"]
        assert run["status"] == "awaiting_approval"

        # approve via API
        aresp = client.post(
            f"/runs/{run_id}/approve",
            json={"approved": True, "reviewer": "tester", "reason": "ok"},
            headers=headers,
        )
        assert aresp.status_code == 200
        approved = aresp.json()
        assert approved["approved"] is True
        assert approved["applied_at"] is not None

        # fetch + list
        assert client.get(f"/runs/{run_id}", headers=headers).status_code == 200
        assert any(r["run_id"] == run_id for r in client.get("/runs", headers=headers).json())

        # delete
        assert client.delete(f"/runs/{run_id}", headers=headers).status_code == 200
        assert client.get(f"/runs/{run_id}", headers=headers).status_code == 404
