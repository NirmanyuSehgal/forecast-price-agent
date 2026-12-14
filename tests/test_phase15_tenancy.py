from __future__ import annotations

import sqlite3
from datetime import datetime, timezone

import pandas as pd
import pytest
from fastapi.testclient import TestClient

from src.api import app
from src.auth import Role, _system_store, create_test_key, register_api_key
from src.utils import persistence
from src.utils.persistence import Database


@pytest.fixture(autouse=True)
def _clean_keys():
    """Keep the platform key store deterministic for tenant tests."""
    _system_store.clear()
    yield
    _system_store.clear()


@pytest.fixture
def tenant_db(tmp_path):
    """Fresh temp SQLite DB + data dir with two seeded merchants."""
    prev = persistence._db
    db = persistence.Database(
        db_path=str(tmp_path / "fpa.db"),
        data_dir=str(tmp_path / "data"),
    )
    persistence._db = db
    now = datetime.now(timezone.utc).isoformat()
    db.upsert_merchant("merch-a", "Acme", "a@example.com", "active", now)
    db.upsert_merchant("merch-b", "Beta", "b@example.com", "active", now)
    yield db
    persistence._db = prev


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


class TestMerchantTables:
    def test_merchant_crud(self, tenant_db):
        db = tenant_db
        assert db.get_merchant("merch-a")["name"] == "Acme"
        assert db.get_merchant_by_email("b@example.com")["merchant_id"] == "merch-b"
        assert {m["merchant_id"] for m in db.list_merchants()} == {"merch-a", "merch-b"}
        db.upsert_merchant("merch-a", "Acme 2", "a@example.com", "suspended", _now())
        assert db.get_merchant("merch-a")["status"] == "suspended"
        assert db.get_merchant("missing") is None

    def test_merchant_settings(self, tenant_db):
        db = tenant_db
        db.upsert_merchant_settings("merch-a", '{"tier":"pro"}')
        assert db.get_merchant_settings("merch-a")["settings_json"] == '{"tier":"pro"}'
        assert db.get_merchant_settings("merch-b")["settings_json"] is None

    def test_store_scoped_to_merchant(self, tenant_db):
        db = tenant_db
        db.upsert_store(
            "store-1",
            "merch-a",
            "shopify",
            "Acme Shop",
            access_token_enc="tok",
            connected_at=_now(),
        )
        db.upsert_store(
            "store-2",
            "merch-b",
            "shopify",
            "Beta Shop",
            access_token_enc="tok2",
            connected_at=_now(),
        )
        assert db.get_store("store-1")["merchant_id"] == "merch-a"
        assert {s["store_id"] for s in db.list_stores("merch-a")} == {"store-1"}
        assert len(db.list_stores()) == 2
        db.delete_store("store-1")
        assert db.get_store("store-1") is None


class TestApiKeyTable:
    def test_put_and_get_owner(self, tenant_db):
        db = tenant_db
        db.put_api_key("hash-a", "merch-a", "analyst", "a key", _now())
        row = db.get_api_key_owner("hash-a")
        assert row["merchant_id"] == "merch-a"
        assert row["role"] == "analyst"
        assert row["revoked_at"] is None
        assert db.get_api_key_owner("hash-zzz") is None

    def test_revoke(self, tenant_db):
        db = tenant_db
        db.put_api_key("hash-a", "merch-a", "analyst", None, _now())
        db.revoke_api_key("hash-a", _now())
        assert db.get_api_key_owner("hash-a")["revoked_at"] is not None

    def test_list_scoped_by_merchant(self, tenant_db):
        db = tenant_db
        db.put_api_key("h-a1", "merch-a", "analyst", None, _now())
        db.put_api_key("h-a2", "merch-a", "admin", None, _now())
        db.put_api_key("h-b1", "merch-b", "viewer", None, _now())
        assert len(db.list_api_keys("merch-a")) == 2
        assert len(db.list_api_keys("merch-b")) == 1
        assert len(db.list_api_keys()) == 3


class TestRunTenancy:
    def test_run_metadata_carries_merchant_and_store(self, tenant_db):
        db = tenant_db
        db.upsert_run("ra", "retail", "running", _now(), merchant_id="merch-a", store_id="store-1")
        run = db.get_run("ra")
        assert run["merchant_id"] == "merch-a"
        assert run["store_id"] == "store-1"

    def test_list_runs_filters_by_merchant(self, tenant_db):
        db = tenant_db
        db.upsert_run("ra", "retail", "running", "2025-01-02T00:00:00", merchant_id="merch-a")
        db.upsert_run("rb", "retail", "completed", "2025-01-03T00:00:00", merchant_id="merch-b")
        db.upsert_run("rc", "retail", "running", "2025-01-01T00:00:00")
        assert [r["run_id"] for r in db.list_runs("merch-a")] == ["ra"]
        assert [r["run_id"] for r in db.list_runs("merch-b")] == ["rb"]
        assert [r["run_id"] for r in db.list_runs()] == ["rb", "ra", "rc"]

    def test_artifact_paths_namespaced_by_merchant(self, tenant_db, tmp_path):
        db = tenant_db
        db.upsert_run("ra", "retail", "running", _now(), merchant_id="merch-a")
        db.upsert_run("rb", "retail", "running", _now())
        db.put_artifact("ra", "prices", pd.DataFrame({"v": [1]}))
        db.put_artifact("rb", "prices", pd.DataFrame({"v": [2]}))
        a_path = tmp_path / "data" / "merch-a" / "runs" / "ra" / "prices.parquet"
        b_path = tmp_path / "data" / "runs" / "rb" / "prices.parquet"
        assert a_path.exists()
        assert b_path.exists()
        assert db.get_artifact("ra", "prices")["v"].iloc[0] == 1
        assert db.get_artifact("rb", "prices")["v"].iloc[0] == 2

    def test_delete_run_cleans_namespaced_dir(self, tenant_db, tmp_path):
        db = tenant_db
        db.upsert_run("ra", "retail", "running", _now(), merchant_id="merch-a")
        db.put_artifact("ra", "prices", pd.DataFrame({"v": [1]}))
        db.delete_run("ra")
        assert not (tmp_path / "data" / "merch-a" / "runs" / "ra").exists()
        assert db.get_run("ra") is None

    def test_checkpoint_dir_namespaced(self, tenant_db, tmp_path):
        db = tenant_db
        assert db._checkpoint_dir("merch-a") == tmp_path / "data" / "merch-a" / "checkpoints"
        assert db._checkpoint_dir(None) == tmp_path / "data" / "checkpoints"


class TestLegacyMigration:
    def test_legacy_runs_table_gains_tenant_columns(self, tmp_path):
        db_path = str(tmp_path / "legacy.db")
        raw = sqlite3.connect(db_path)
        raw.executescript(
            """CREATE TABLE runs (
                   run_id TEXT PRIMARY KEY,
                   domain TEXT NOT NULL,
                   status TEXT NOT NULL DEFAULT 'running',
                   started_at TEXT NOT NULL,
                   completed_at TEXT,
                   paused_before TEXT,
                   error_count INTEGER NOT NULL DEFAULT 0,
                   error TEXT
               );"""
        )
        raw.commit()
        raw.close()

        db = Database(db_path=db_path, data_dir=str(tmp_path / "data"))
        db.upsert_run("r1", "retail", "running", _now(), merchant_id="merch-a", store_id="s1")
        run = db.get_run("r1")
        assert run["merchant_id"] == "merch-a"
        assert run["store_id"] == "s1"
        assert db.list_runs("merch-a")[0]["run_id"] == "r1"


class TestAuthTenancy:
    def test_merchant_key_resolves_to_merchant(self, tenant_db):
        key = register_api_key("merch-a", Role.ANALYST, "acme")
        key_b = register_api_key("merch-b", Role.ANALYST, "beta")
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": key})
        assert resp.status_code == 200
        resp_b = client.get("/runs", headers={"X-API-Key": key_b})
        assert resp_b.status_code == 200

    def test_revoked_merchant_key_rejected(self, tenant_db):
        key = register_api_key("merch-a", Role.ANALYST)
        from src.auth import _hash_key

        tenant_db.revoke_api_key(_hash_key(key), _now())
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": key})
        assert resp.status_code == 401
        assert resp.json()["detail"]["error"]["code"] == "INVALID_API_KEY"

    def test_unknown_merchant_key_rejected(self, tenant_db):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": "no-such-key"})
        assert resp.status_code == 401

    def test_system_key_is_platform_wide(self, tenant_db):
        key = create_test_key(Role.ADMIN)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": key})
        assert resp.status_code == 200


class TestAPIIsolation:
    def _seed_runs(self, tenant_db):
        db = tenant_db
        db.upsert_run("ra1", "retail", "running", "2025-01-01T00:00:00", merchant_id="merch-a")
        db.upsert_run("ra2", "retail", "completed", "2025-01-02T00:00:00", merchant_id="merch-a")
        db.upsert_run(
            "rb1",
            "retail",
            "awaiting_approval",
            "2025-01-03T00:00:00",
            merchant_id="merch-b",
        )
        db.put_artifact("ra1", "prices", pd.DataFrame({"v": [1, 2]}))

    def test_merchant_b_cannot_read_merchant_a_run(self, tenant_db):
        self._seed_runs(tenant_db)
        key = register_api_key("merch-b", Role.ANALYST)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs/ra1", headers={"X-API-Key": key})
        assert resp.status_code == 404

    def test_merchant_a_can_read_own_run(self, tenant_db):
        self._seed_runs(tenant_db)
        key = register_api_key("merch-a", Role.ANALYST)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs/ra1", headers={"X-API-Key": key})
        assert resp.status_code == 200
        assert resp.json()["run_id"] == "ra1"
        assert resp.json()["merchant_id"] == "merch-a"

    def test_list_runs_is_scoped_to_merchant(self, tenant_db):
        self._seed_runs(tenant_db)
        key_a = register_api_key("merch-a", Role.ANALYST)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": key_a})
        assert resp.status_code == 200
        ids = [r["run_id"] for r in resp.json()]
        assert set(ids) == {"ra1", "ra2"}

    def test_merchant_b_cannot_delete_merchant_a_run(self, tenant_db):
        self._seed_runs(tenant_db)
        key_b = register_api_key("merch-b", Role.ADMIN)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.delete("/runs/ra1", headers={"X-API-Key": key_b})
        assert resp.status_code == 404
        assert tenant_db.get_run("ra1") is not None

    def test_merchant_a_can_delete_own_run(self, tenant_db):
        self._seed_runs(tenant_db)
        key_a = register_api_key("merch-a", Role.ADMIN)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.delete("/runs/ra1", headers={"X-API-Key": key_a})
        assert resp.status_code == 200
        assert tenant_db.get_run("ra1") is None

    def test_merchant_b_cannot_approve_merchant_a_run(self, tenant_db):
        self._seed_runs(tenant_db)
        key_b = register_api_key("merch-b", Role.APPROVER)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/runs/ra1/approve",
            json={"approved": True},
            headers={"X-API-Key": key_b},
        )
        assert resp.status_code == 404

    def test_approve_wrong_status_returns_409(self, tenant_db):
        self._seed_runs(tenant_db)
        key_a = register_api_key("merch-a", Role.APPROVER)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/runs/ra1/approve",
            json={"approved": True},
            headers={"X-API-Key": key_a},
        )
        assert resp.status_code == 409

    def test_merchant_b_cannot_fetch_merchant_a_artifact(self, tenant_db):
        self._seed_runs(tenant_db)
        key_b = register_api_key("merch-b", Role.ANALYST)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs/ra1/artifacts/prices", headers={"X-API-Key": key_b})
        assert resp.status_code == 404

    def test_merchant_a_can_fetch_own_artifact(self, tenant_db):
        self._seed_runs(tenant_db)
        key_a = register_api_key("merch-a", Role.ANALYST)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs/ra1/artifacts/prices", headers={"X-API-Key": key_a})
        assert resp.status_code == 200
        assert resp.json()["rows"] == 2

    def test_platform_key_sees_everything(self, tenant_db):
        self._seed_runs(tenant_db)
        key = create_test_key(Role.ADMIN)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/runs", headers={"X-API-Key": key})
        assert resp.status_code == 200
        assert len(resp.json()) == 3
        resp_run = client.get("/runs/ra1", headers={"X-API-Key": key})
        assert resp_run.status_code == 200

    def test_role_still_enforced_for_merchants(self, tenant_db):
        self._seed_runs(tenant_db)
        key_b = register_api_key("merch-b", Role.VIEWER)
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/runs/ra1/approve",
            json={"approved": True},
            headers={"X-API-Key": key_b},
        )
        assert resp.status_code == 403
