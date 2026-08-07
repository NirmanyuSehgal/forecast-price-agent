from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.auth import Role, create_test_key, get_key_store, load_keys


@pytest.fixture(autouse=True)
def _reset_keys():
    """Reset key store before each test, then restore."""
    load_keys()
    yield


class TestAuth:
    def test_missing_api_key_returns_401(self):
        os.environ["FPA_API_KEYS"] = "testkey123:admin"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs")
        assert resp.status_code == 401
        body = resp.json()
        assert body["detail"]["error"]["code"] == "MISSING_API_KEY"

    def test_invalid_api_key_returns_401(self):
        os.environ["FPA_API_KEYS"] = "realkey:admin"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": "wrongkey"})
        assert resp.status_code == 401
        body = resp.json()
        assert body["detail"]["error"]["code"] == "INVALID_API_KEY"

    def test_valid_api_key_allows_access(self):
        os.environ["FPA_API_KEYS"] = "mysecretkey:admin"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": "mysecretkey"})
        assert resp.status_code == 200
        assert isinstance(resp.json(), list)

    def test_dev_mode_requires_key(self):
        os.environ.pop("FPA_API_KEYS", None)
        # Clear the key store to simulate no keys configured
        from src import auth

        auth._system_store.clear()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs")
        # No dev backdoor: unauthenticated requests are rejected.
        assert resp.status_code == 401


class TestRBAC:
    def test_viewer_cannot_create_run(self):
        os.environ["FPA_API_KEYS"] = "viewerkey:viewer"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/runs", headers={"X-API-Key": "viewerkey"})
        assert resp.status_code == 403
        body = resp.json()
        assert body["detail"]["error"]["code"] == "INSUFFICIENT_ROLE"

    def test_analyst_can_create_run(self):
        os.environ["FPA_API_KEYS"] = "analystkey:analyst"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/runs", headers={"X-API-Key": "analystkey"})
        # Should not be 403 (might be 202 or 500 depending on pipeline)
        assert resp.status_code != 403

    def test_viewer_cannot_approve(self):
        os.environ["FPA_API_KEYS"] = "viewerkey:viewer"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/runs/nonexistent/approve",
            json={"approved": True},
            headers={"X-API-Key": "viewerkey"},
        )
        assert resp.status_code == 403

    def test_approver_can_approve(self):
        os.environ["FPA_API_KEYS"] = "approverkey:approver"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/runs/nonexistent/approve",
            json={"approved": True},
            headers={"X-API-Key": "approverkey"},
        )
        # Should not be 403 (will be 404 since run doesn't exist)
        assert resp.status_code != 403

    def test_analyst_cannot_delete(self):
        os.environ["FPA_API_KEYS"] = "analystkey:analyst"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.delete("/runs/someid", headers={"X-API-Key": "analystkey"})
        assert resp.status_code == 403

    def test_admin_can_delete(self):
        os.environ["FPA_API_KEYS"] = "adminkey:admin"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.delete("/runs/nonexistent", headers={"X-API-Key": "adminkey"})
        # Should not be 403 (will be 404 since run doesn't exist)
        assert resp.status_code != 403


class TestDevKeyEndpoint:
    def test_generate_dev_key(self):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/auth/dev-key")
        assert resp.status_code == 200
        body = resp.json()
        assert "api_key" in body
        assert body["role"] == "admin"


class TestStructuredErrors:
    def test_domain_not_found_returns_422(self):
        os.environ["FPA_API_KEYS"] = "adminkey:admin"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/runs?domain=nonexistent", headers={"X-API-Key": "adminkey"})
        assert resp.status_code == 422
        body = resp.json()
        assert body["detail"]["error"]["code"] == "DOMAIN_NOT_FOUND"

    def test_run_not_found_returns_404(self):
        os.environ["FPA_API_KEYS"] = "adminkey:admin"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs/nonexistent", headers={"X-API-Key": "adminkey"})
        assert resp.status_code == 404
        body = resp.json()
        assert body["error"]["code"] == "RUN_NOT_FOUND"


class TestHealthBypassesAuth:
    def test_health_no_auth_needed(self):
        os.environ["FPA_API_KEYS"] = "somekey:viewer"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/health")
        assert resp.status_code == 200
        assert resp.json()["status"] == "ok"

    def test_metrics_no_auth_needed(self):
        os.environ["FPA_API_KEYS"] = "somekey:viewer"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/metrics")
        assert resp.status_code == 200


class TestRoleHierarchy:
    def test_admin_can_do_everything(self):
        os.environ["FPA_API_KEYS"] = "superadmin:admin"
        load_keys()
        client = TestClient(app, raise_server_exceptions=False)
        # list (any role)
        assert client.get("/runs", headers={"X-API-Key": "superadmin"}).status_code == 200
        # create (analyst+)
        assert client.post("/runs", headers={"X-API-Key": "superadmin"}).status_code != 403
        # delete (admin only)
        assert client.delete("/runs/x", headers={"X-API-Key": "superadmin"}).status_code != 403

    def test_create_test_key_helper(self):
        key = create_test_key(Role.ANALYST)
        store = get_key_store()
        import hashlib

        key_hash = hashlib.sha256(key.encode()).hexdigest()
        assert key_hash in store
        assert store[key_hash] == Role.ANALYST
