from __future__ import annotations

import base64
import json
import os
from datetime import datetime, timezone
from unittest.mock import MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from src.agents.ingestion import ingestion_node
from src.api import app
from src.auth import _system_store, create_merchant, create_session
from src.config_loader import (
    ConnectorConfig,
    DomainConfig,
    SourceSpec,
    load_connector_config,
    load_domain_config,
)
from src.connectors import build_connector
from src.connectors.store import apply_store_to_spec, source_for_store
from src.utils import persistence
from src.utils.crypto import decrypt_secret, encrypt_secret
from src.utils.run_store import get as store_get
from src.utils.run_store import has as store_has

os.environ["FPA_ENCRYPTION_KEY"] = base64.urlsafe_b64encode(os.urandom(32)).decode()

_DOMAIN = DomainConfig(
    domain="retail",
    frequency="D",
    target="demand",
    covariates=["price", "promo", "temperature", "competitor_price"],
)


@pytest.fixture(autouse=True)
def _clean_keys():
    _system_store.clear()
    yield
    _system_store.clear()


@pytest.fixture
def tenant_db(tmp_path):
    prev = persistence._db
    db = persistence.Database(
        db_path=str(tmp_path / "fpa.db"),
        data_dir=str(tmp_path / "data"),
    )
    persistence._db = db
    yield db
    persistence._db = prev


@pytest.fixture
def merchant(tenant_db):
    mid = create_merchant("store@example.com", "hunter22secret", "Store Owner")["merchant_id"]
    tenant_db.mark_merchant_verified(mid)
    return mid


def _headers(merchant_id: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {create_session(merchant_id)['token']}"}


def _cfg(sources: dict[str, dict], default: str = "synthetic") -> ConnectorConfig:
    return ConnectorConfig(
        default_source=default,
        sources={k: SourceSpec(**v) for k, v in sources.items()},
    )


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


# ===========================================================================
# apply_store_to_spec
# ===========================================================================
class TestApplyStoreToSpec:
    def test_none_store_unchanged(self):
        spec = SourceSpec(type="shopify")
        assert apply_store_to_spec(spec, None) is spec

    def test_shopify_uses_store_id_and_secret(self):
        store = {
            "store_id": "acme.myshopify.com",
            "platform": "shopify",
            "access_token_enc": encrypt_secret("shpat_secret"),
        }
        spec = apply_store_to_spec(SourceSpec(type="shopify"), store)
        assert spec.shopify_domain == "acme.myshopify.com"
        assert spec.token == "shpat_secret"
        # env fallbacks untouched
        assert spec.shopify_domain_env is None

    def test_shopify_no_secret_leaves_token_empty(self):
        store = {"store_id": "acme.myshopify.com", "platform": "shopify"}
        spec = apply_store_to_spec(SourceSpec(type="shopify"), store)
        assert spec.shopify_domain == "acme.myshopify.com"
        assert spec.token is None

    def test_rest_uses_config_and_secret(self):
        store = {
            "store_id": "rest-1",
            "platform": "rest",
            "access_token_enc": encrypt_secret("abc123"),
            "config_json": json.dumps({"base_url": "https://api.example.com"}),
        }
        spec = apply_store_to_spec(SourceSpec(type="rest"), store)
        assert spec.base_url == "https://api.example.com"
        assert spec.token == "abc123"

    def test_sql_uses_secret_as_uri(self):
        store = {
            "store_id": "sql-1",
            "platform": "sql",
            "access_token_enc": encrypt_secret("postgresql://u:p@host/db"),
        }
        spec = apply_store_to_spec(SourceSpec(type="sql"), store)
        assert spec.uri == "postgresql://u:p@host/db"

    def test_csv_uses_config_path(self):
        store = {
            "store_id": "csv-1",
            "platform": "csv",
            "config_json": json.dumps({"csv_path": "data/x.csv"}),
        }
        spec = apply_store_to_spec(SourceSpec(type="csv"), store)
        assert spec.csv_path == "data/x.csv"

    def test_unknown_platform_unchanged(self):
        store = {"store_id": "x", "platform": "alien", "access_token_enc": encrypt_secret("t")}
        spec = apply_store_to_spec(SourceSpec(type="synthetic"), store)
        assert spec.token is None


# ===========================================================================
# source_for_store
# ===========================================================================
class TestSourceForStore:
    def test_explicit_source_wins(self):
        cfg = _cfg({"syn": {"type": "synthetic"}, "sh": {"type": "shopify", "platform": "shopify"}})
        assert source_for_store(cfg, None, source_name="syn") == "syn"

    def test_platform_match(self):
        cfg = _cfg({"syn": {"type": "synthetic"}, "sh": {"type": "shopify", "platform": "shopify"}})
        store = {"platform": "shopify"}
        assert source_for_store(cfg, store) == "sh"

    def test_disabled_platform_source_skipped(self):
        cfg = _cfg(
            {
                "syn": {"type": "synthetic"},
                "sh": {"type": "shopify", "platform": "shopify", "enabled": False},
            },
            default="syn",
        )
        store = {"platform": "shopify"}
        assert source_for_store(cfg, store) == "syn"

    def test_no_store_uses_default(self):
        cfg = _cfg(
            {"syn": {"type": "synthetic"}, "sh": {"type": "shopify", "platform": "shopify"}},
            default="syn",
        )
        assert source_for_store(cfg, None) == "syn"


# ===========================================================================
# build_connector with a store
# ===========================================================================
class TestBuildConnectorWithStore:
    def test_picks_bound_source_and_applies_credentials(self):
        cfg = _cfg(
            {
                "syn": {"type": "synthetic"},
                "sh": {
                    "type": "shopify",
                    "platform": "shopify",
                    "shopify_domain_env": "NONEXIST_SH_DOMAIN",
                    "shopify_token_env": "NONEXIST_SH_TOKEN",
                },
            }
        )
        store = {
            "store_id": "acme.myshopify.com",
            "platform": "shopify",
            "access_token_enc": encrypt_secret("shpat_x"),
        }
        conn = build_connector(cfg, _DOMAIN, store=store)
        from src.connectors.shopify import ShopifyConnector

        assert isinstance(conn, ShopifyConnector)
        assert conn._get_domain() == "acme.myshopify.com"
        assert conn._get_token() == "shpat_x"

    def test_store_with_no_bound_source_falls_back_to_default(self):
        cfg = _cfg({"syn": {"type": "synthetic"}}, default="syn")
        store = {"store_id": "x", "platform": "shopify"}
        conn = build_connector(cfg, _DOMAIN, store=store)
        from src.connectors.synthetic import SyntheticConnector

        assert isinstance(conn, SyntheticConnector)

    def test_csv_store_health_and_fetch(self, tenant_db, tmp_path):
        csv_file = tmp_path / "store_demand.csv"
        csv_file.write_text(
            "entity_id,timestamp,target,price,promo\n"
            "E001,2024-01-01,100.0,9.99,0\n"
            "E001,2024-01-02,110.0,9.49,1\n",
            encoding="utf-8",
        )
        store = {
            "store_id": "csv-a",
            "platform": "csv",
            "config_json": json.dumps({"csv_path": str(csv_file)}),
        }
        cfg = load_connector_config()
        conn = build_connector(cfg, load_domain_config(), store=store)
        h = conn.health()
        assert h["status"] == "ok"
        df = conn.fetch().validate_schema()
        assert len(df) == 2


# ===========================================================================
# Connectors honor spec-level overrides (no env vars needed)
# ===========================================================================
class TestSpecOverridePrecedence:
    def test_shopify_fetch_with_spec_credentials(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "orders": [
                {
                    "created_at": "2024-01-01T12:00:00Z",
                    "line_items": [{"sku": "SKU-1", "quantity": 3, "price": "9.99"}],
                }
            ]
        }
        mock_resp.headers = {"Link": ""}

        cfg = _cfg(
            {
                "sh": {
                    "type": "shopify",
                    "platform": "shopify",
                    "shopify_domain_env": "NONEXIST_SH_DOMAIN",
                    "shopify_token_env": "NONEXIST_SH_TOKEN",
                }
            }
        )
        store = {
            "store_id": "store.myshopify.com",
            "platform": "shopify",
            "access_token_enc": encrypt_secret("shpat_over"),
        }
        conn = build_connector(cfg, _DOMAIN, store=store)
        with patch("src.connectors.shopify.requests.get", return_value=mock_resp):
            frame = conn.fetch()
        assert len(frame.data) == 1
        assert frame.data["entity_id"].iloc[0] == "SKU-1"

    def test_rest_fetch_with_spec_credentials(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "data": [{"entity_id": "E1", "timestamp": "2024-01-01", "target": 10.0}]
        }
        mock_resp.headers = {}

        cfg = _cfg(
            {
                "r": {
                    "type": "rest",
                    "platform": "rest",
                    "base_url_env": "NONEXIST_REST_URL",
                    "path": "/s",
                }
            }
        )
        store = {
            "store_id": "rest-1",
            "platform": "rest",
            "access_token_enc": encrypt_secret("tok_over"),
            "config_json": json.dumps({"base_url": "http://localhost:9999"}),
        }
        conn = build_connector(cfg, _DOMAIN, store=store)
        with patch("src.connectors.rest.requests.get", return_value=mock_resp):
            frame = conn.fetch()
        assert len(frame.data) == 1

    def test_sql_fetch_with_spec_uri(self, tmp_path):
        import sqlalchemy

        db_path = tmp_path / "t.db"
        engine = sqlalchemy.create_engine(f"sqlite:///{db_path}")
        with engine.connect() as conn:
            conn.execute(
                sqlalchemy.text("CREATE TABLE sales (entity_id TEXT, ts TEXT, demand REAL)")
            )
            conn.execute(
                sqlalchemy.text("INSERT INTO sales VALUES ('E1', '2024-01-01T00:00:00', 50.0)")
            )
            conn.commit()

        cfg = _cfg(
            {
                "s": {
                    "type": "sql",
                    "platform": "sql",
                    "query": "SELECT entity_id, ts AS timestamp, demand AS target FROM sales",
                }
            }
        )
        store = {
            "store_id": "sql-1",
            "platform": "sql",
            "access_token_enc": encrypt_secret(f"sqlite:///{db_path}"),
        }
        conn = build_connector(cfg, _DOMAIN, store=store)
        frame = conn.fetch()
        assert len(frame.validate_schema()) == 1


# ===========================================================================
# ingestion_node resolves store-scoped connectors
# ===========================================================================
class TestIngestionStoreScoped:
    def _state(self, run_id: str, store_id: str | None) -> dict:
        connector_cfg = load_connector_config()
        domain_cfg = load_domain_config()
        return {
            "run_id": run_id,
            "store_id": store_id,
            "connector_config": connector_cfg.model_dump(),
            "domain_config": domain_cfg.model_dump(),
            "error_count": 0,
            "errors": [],
            "findings": [],
            "data_refs": {},
        }

    def test_store_scoped_csv_ingestion(self, tenant_db, tmp_path):
        csv_file = tmp_path / "store_demand.csv"
        csv_file.write_text(
            "entity_id,timestamp,target\nE001,2024-01-01,100.0\nE001,2024-01-02,110.0\n",
            encoding="utf-8",
        )
        tenant_db.upsert_store(
            "csv-store",
            "merch-1",
            "csv",
            "Store CSV",
            access_token_enc=None,
            config_json=json.dumps({"csv_path": str(csv_file)}),
            connected_at=_now(),
        )
        run_id = "run-csv-1"
        out = ingestion_node(self._state(run_id, "csv-store"))
        assert "errors" not in out
        assert store_has(run_id, "raw_data")
        df = store_get(run_id, "raw_data")
        assert len(df) == 2
        assert "Ingested 2 rows" in out["findings"][0]

    def test_missing_store_records_error(self, tenant_db):
        run_id = "run-missing-1"
        out = ingestion_node(self._state(run_id, "does-not-exist"))
        assert out["error_count"] == 1
        assert any("does-not-exist" in e for e in out["errors"])

    def test_inactive_store_records_error(self, tenant_db):
        tenant_db.upsert_store(
            "inactive-store",
            "merch-1",
            "csv",
            "Off",
            access_token_enc=None,
            config_json=json.dumps({"csv_path": "data/whatever.csv"}),
            is_active=False,
            connected_at=_now(),
        )
        run_id = "run-inactive-1"
        out = ingestion_node(self._state(run_id, "inactive-store"))
        assert out["error_count"] == 1
        assert any("inactive" in e for e in out["errors"])

    def test_default_synthetic_run_unaffected(self, tenant_db):
        run_id = "run-syn-1"
        out = ingestion_node(self._state(run_id, None))
        assert "errors" not in out
        assert store_has(run_id, "raw_data")


# ===========================================================================
# Merchant store management API
# ===========================================================================
class TestStoreManagementAPI:
    def test_create_store_encrypts_token(self, tenant_db, merchant, tmp_path):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/merchants/me/stores",
            headers=_headers(merchant),
            json={
                "name": "Analytics",
                "platform": "rest",
                "store_id": "analytics-1",
                "token": "plain-secret",
                "config": {"base_url": "https://api.example.com"},
            },
        )
        assert resp.status_code == 201
        body = resp.json()
        assert body["store_id"] == "analytics-1"
        stored = tenant_db.get_store("analytics-1")
        assert stored["access_token_enc"] != "plain-secret"
        assert decrypt_secret(stored["access_token_enc"]) == "plain-secret"
        assert json.loads(stored["config_json"])["base_url"] == "https://api.example.com"

    def test_create_store_unsupported_platform(self, tenant_db, merchant):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post(
            "/merchants/me/stores",
            headers=_headers(merchant),
            json={"name": "Bad", "platform": "ftp", "token": "x"},
        )
        assert resp.status_code == 422
        assert resp.json()["detail"]["error"]["code"] == "UNSUPPORTED_PLATFORM"

    def test_create_store_conflict(self, tenant_db, merchant):
        client = TestClient(app, raise_server_exceptions=False)
        tenant_db.upsert_store(
            "dup-1", merchant, "csv", "Dup", access_token_enc=None, connected_at=_now()
        )
        resp = client.post(
            "/merchants/me/stores",
            headers=_headers(merchant),
            json={"name": "Dup", "platform": "csv", "store_id": "dup-1"},
        )
        assert resp.status_code == 409

    def test_delete_store(self, tenant_db, merchant):
        client = TestClient(app, raise_server_exceptions=False)
        tenant_db.upsert_store(
            "gone-1", merchant, "csv", "Gone", access_token_enc=None, connected_at=_now()
        )
        resp = client.delete("/merchants/me/stores/gone-1", headers=_headers(merchant))
        assert resp.status_code == 200
        assert tenant_db.get_store("gone-1") is None

    def test_store_not_owned_404(self, tenant_db, merchant):
        client = TestClient(app, raise_server_exceptions=False)
        tenant_db.upsert_store(
            "other-1",
            "someone-else",
            "csv",
            "Other",
            access_token_enc=None,
            connected_at=_now(),
        )
        resp = client.delete("/merchants/me/stores/other-1", headers=_headers(merchant))
        assert resp.status_code == 404
        assert tenant_db.get_store("other-1") is not None


# ===========================================================================
# Store health probe
# ===========================================================================
class TestStoreHealthProbe:
    def test_health_ok_for_csv_store(self, tenant_db, merchant, tmp_path):
        csv_file = tmp_path / "h.csv"
        csv_file.write_text("entity_id,timestamp,target\n", encoding="utf-8")
        tenant_db.upsert_store(
            "csv-h",
            merchant,
            "csv",
            "CSV",
            access_token_enc=None,
            config_json=json.dumps({"csv_path": str(csv_file)}),
            connected_at=_now(),
        )
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/merchants/me/stores/csv-h/health", headers=_headers(merchant))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "ok"
        assert body["store_id"] == "csv-h"

    def test_health_error_when_no_bound_source(self, tenant_db, merchant):
        tenant_db.upsert_store(
            "shop-h",
            merchant,
            "shopify",
            "Shop",
            access_token_enc=encrypt_secret("t"),
            connected_at=_now(),
        )
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/merchants/me/stores/shop-h/health", headers=_headers(merchant))
        assert resp.status_code == 200
        body = resp.json()
        assert body["status"] == "error"
        assert "No enabled connector source" in body["detail"]

    def test_health_404_unowned(self, tenant_db, merchant):
        tenant_db.upsert_store(
            "not-mine",
            "someone-else",
            "csv",
            "Other",
            access_token_enc=None,
            connected_at=_now(),
        )
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.get("/merchants/me/stores/not-mine/health", headers=_headers(merchant))
        assert resp.status_code == 404


# ===========================================================================
# create_run with store_id
# ===========================================================================
class TestCreateRunWithStore:
    def test_create_run_unknown_store_404(self, tenant_db, merchant):
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/runs", headers=_headers(merchant), params={"store_id": "ghost"})
        assert resp.status_code == 404
        assert resp.json()["detail"]["error"]["code"] == "STORE_NOT_FOUND"

    def test_create_run_unowned_store_404(self, tenant_db, merchant):
        tenant_db.upsert_store(
            "other-mine",
            "someone-else",
            "csv",
            "Other",
            access_token_enc=None,
            connected_at=_now(),
        )
        client = TestClient(app, raise_server_exceptions=False)
        resp = client.post("/runs", headers=_headers(merchant), params={"store_id": "other-mine"})
        assert resp.status_code == 404

    def test_create_run_owned_store_passes_store_id(self, tenant_db, merchant):
        tenant_db.upsert_store(
            "mine", merchant, "csv", "Mine", access_token_enc=None, connected_at=_now()
        )
        fake_run = {
            "run_id": "fake123",
            "store_id": "mine",
            "merchant_id": merchant,
            "domain": "retail",
            "status": "running",
        }
        client = TestClient(app, raise_server_exceptions=False)
        with (
            patch("src.api.service.start_run", return_value="fake123") as sr,
            patch("src.api.service.get_run", return_value=fake_run),
        ):
            resp = client.post("/runs", headers=_headers(merchant), params={"store_id": "mine"})
        assert resp.status_code == 202
        assert resp.json()["store_id"] == "mine"
        assert sr.call_args.kwargs["store_id"] == "mine"
        assert sr.call_args.kwargs["merchant_id"] == merchant
