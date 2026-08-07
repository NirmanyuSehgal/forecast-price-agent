from __future__ import annotations

import os
from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pandas as pd
import pytest

from src.config_loader import (
    ConnectorConfig,
    DomainConfig,
    SourceSpec,
    load_connector_config,
    load_domain_config,
)
from src.connectors import (
    CSVConnector,
    RESTConnector,
    ShopifyConnector,
    SQLConnector,
    SyntheticConnector,
    build_connector,
)

# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
_DOMAIN = DomainConfig(
    domain="retail",
    frequency="D",
    target="demand",
    covariates=["price", "promo", "temperature", "competitor_price"],
)


def _make_connector_config(
    sources: dict[str, dict[str, Any]], default: str = "synthetic"
) -> ConnectorConfig:
    specs = {k: SourceSpec(**v) for k, v in sources.items()}
    return ConnectorConfig(default_source=default, sources=specs)


# ===========================================================================
# build_connector factory
# ===========================================================================
class TestBuildConnector:
    def test_build_synthetic(self):
        cfg = _make_connector_config({"s1": {"type": "synthetic", "n_entities": 2, "days": 10}})
        conn = build_connector(cfg, _DOMAIN, source_name="s1")
        assert isinstance(conn, SyntheticConnector)

    def test_unknown_source_raises(self):
        cfg = _make_connector_config({})
        with pytest.raises(KeyError, match="not found"):
            build_connector(cfg, _DOMAIN, source_name="missing")

    def test_disabled_source_raises(self):
        cfg = _make_connector_config({"s1": {"type": "synthetic", "enabled": False}})
        with pytest.raises(ValueError, match="disabled"):
            build_connector(cfg, _DOMAIN, source_name="s1")

    def test_unknown_type_raises(self):
        cfg = _make_connector_config({"s1": {"type": "alien_tech"}})
        with pytest.raises(ValueError, match="Unknown connector type"):
            build_connector(cfg, _DOMAIN, source_name="s1")

    def test_default_source_used(self):
        src = {"type": "synthetic", "n_entities": 1, "days": 5}
        cfg = _make_connector_config({"synthetic": src})
        conn = build_connector(cfg, _DOMAIN)
        assert isinstance(conn, SyntheticConnector)


# ===========================================================================
# SyntheticConnector
# ===========================================================================
class TestSyntheticConnector:
    def test_fetch_and_validate(self):
        cfg = load_connector_config("config/connectors.yaml")
        dom = load_domain_config("config/domains/retail.yaml")
        conn = SyntheticConnector.from_config(cfg, dom)
        frame = conn.fetch()
        df = frame.validate_schema()
        assert len(df) > 0
        assert df["entity_id"].nunique() == cfg.sources["synthetic"].n_entities

    def test_health(self):
        cfg = load_connector_config("config/connectors.yaml")
        dom = load_domain_config("config/domains/retail.yaml")
        conn = SyntheticConnector.from_config(cfg, dom)
        h = conn.health()
        assert h["status"] == "ok"


# ===========================================================================
# SQLConnector
# ===========================================================================
class TestSQLConnector:
    def test_from_config(self):
        cfg = _make_connector_config(
            {"sql1": {"type": "sql", "uri_env": "TEST_SQL_URI", "query": "SELECT 1"}}
        )
        conn = SQLConnector.from_config(cfg, _DOMAIN, source_name="sql1")
        assert isinstance(conn, SQLConnector)

    def test_fetch_raises_without_env(self):
        cfg = _make_connector_config(
            {"sql1": {"type": "sql", "uri_env": "NONEXISTENT_SQL_URI_12345", "query": "SELECT 1"}}
        )
        conn = SQLConnector.from_config(cfg, _DOMAIN, source_name="sql1")
        with pytest.raises(ValueError, match="not set"):
            conn.fetch()

    def test_fetch_raises_without_uri_env(self):
        cfg = _make_connector_config({"sql1": {"type": "sql", "query": "SELECT 1"}})
        conn = SQLConnector.from_config(cfg, _DOMAIN, source_name="sql1")
        with pytest.raises(ValueError, match="uri_env is not configured"):
            conn.fetch()

    def test_health_error_without_env(self):
        cfg = _make_connector_config(
            {"sql1": {"type": "sql", "uri_env": "NONEXISTENT_SQL_URI_12345", "query": "SELECT 1"}}
        )
        conn = SQLConnector.from_config(cfg, _DOMAIN, source_name="sql1")
        h = conn.health()
        assert h["status"] == "error"

    def test_health_error_bad_uri(self):
        os.environ["TEST_SQL_BAD_URI"] = "not-a-valid-uri"
        try:
            cfg = _make_connector_config(
                {"sql1": {"type": "sql", "uri_env": "TEST_SQL_BAD_URI", "query": "SELECT 1"}}
            )
            conn = SQLConnector.from_config(cfg, _DOMAIN, source_name="sql1")
            h = conn.health()
            assert h["status"] == "error"
        finally:
            del os.environ["TEST_SQL_BAD_URI"]

    def test_fetch_with_sqlite(self, tmp_path: Path):
        import sqlalchemy

        db_path = tmp_path / "test.db"
        engine = sqlalchemy.create_engine(f"sqlite:///{db_path}")
        with engine.connect() as conn:
            conn.execute(
                sqlalchemy.text(
                    "CREATE TABLE sales (entity_id TEXT, ts TEXT, demand REAL, price REAL)"
                )
            )
            conn.execute(
                sqlalchemy.text(
                    "INSERT INTO sales VALUES ('E001', '2024-01-01T00:00:00', 100.0, 9.99)"
                )
            )
            conn.execute(
                sqlalchemy.text(
                    "INSERT INTO sales VALUES ('E001', '2024-01-02T00:00:00', 110.0, 9.49)"
                )
            )
            conn.commit()

        os.environ["TEST_SQLITE_URI"] = f"sqlite:///{db_path}"
        try:
            cfg = _make_connector_config(
                {
                    "sql1": {
                        "type": "sql",
                        "uri_env": "TEST_SQLITE_URI",
                        "query": (
                            "SELECT entity_id, ts AS timestamp, demand AS target, "
                            "price FROM sales WHERE ts BETWEEN :start AND :end"
                        ),
                        "freq": "D",
                    }
                }
            )
            conn = SQLConnector.from_config(cfg, _DOMAIN, source_name="sql1")
            frame = conn.fetch(start=pd.Timestamp("2024-01-01"), end=pd.Timestamp("2024-01-02"))
            df = frame.validate_schema()
            assert len(df) == 2
            assert df["entity_id"].iloc[0] == "E001"
        finally:
            del os.environ["TEST_SQLITE_URI"]


# ===========================================================================
# RESTConnector
# ===========================================================================
class TestRESTConnector:
    def test_from_config(self):
        cfg = _make_connector_config(
            {"rest1": {"type": "rest", "base_url_env": "TEST_REST_URL", "path": "/data"}}
        )
        conn = RESTConnector.from_config(cfg, _DOMAIN, source_name="rest1")
        assert isinstance(conn, RESTConnector)

    def test_fetch_raises_without_env(self):
        cfg = _make_connector_config(
            {
                "rest1": {
                    "type": "rest",
                    "base_url_env": "NONEXISTENT_REST_URL_12345",
                    "path": "/data",
                }
            }
        )
        conn = RESTConnector.from_config(cfg, _DOMAIN, source_name="rest1")
        with pytest.raises(ValueError, match="not set"):
            conn.fetch()

    def test_fetch_raises_without_base_url_env(self):
        cfg = _make_connector_config({"rest1": {"type": "rest", "path": "/data"}})
        conn = RESTConnector.from_config(cfg, _DOMAIN, source_name="rest1")
        with pytest.raises(ValueError, match="base_url_env is not configured"):
            conn.fetch()

    def test_health_error_without_env(self):
        cfg = _make_connector_config(
            {
                "rest1": {
                    "type": "rest",
                    "base_url_env": "NONEXISTENT_REST_URL_12345",
                    "path": "/data",
                }
            }
        )
        conn = RESTConnector.from_config(cfg, _DOMAIN, source_name="rest1")
        h = conn.health()
        assert h["status"] == "error"

    def test_fetch_with_mock(self):
        mock_resp = MagicMock()
        mock_resp.status_code = 200
        mock_resp.raise_for_status = MagicMock()
        mock_resp.json.return_value = {
            "data": [
                {"entity_id": "E001", "timestamp": "2024-01-01", "target": 100.0, "price": 9.99},
                {"entity_id": "E001", "timestamp": "2024-01-02", "target": 110.0, "price": 9.49},
            ]
        }
        mock_resp.headers = {}

        os.environ["TEST_REST_URL_MOCK"] = "http://localhost:9999"
        try:
            cfg = _make_connector_config(
                {
                    "rest1": {
                        "type": "rest",
                        "base_url_env": "TEST_REST_URL_MOCK",
                        "path": "/series",
                        "freq": "D",
                    }
                }
            )
            conn = RESTConnector.from_config(cfg, _DOMAIN, source_name="rest1")
            with patch("src.connectors.rest.requests.get", return_value=mock_resp):
                frame = conn.fetch(start=pd.Timestamp("2024-01-01"), end=pd.Timestamp("2024-01-02"))
            df = frame.validate_schema()
            assert len(df) == 2
            assert df["entity_id"].iloc[0] == "E001"
        finally:
            del os.environ["TEST_REST_URL_MOCK"]

    def test_retry_on_500(self):
        import requests as req_lib

        error_resp = MagicMock()
        error_resp.status_code = 500

        ok_resp = MagicMock()
        ok_resp.status_code = 200
        ok_resp.raise_for_status = MagicMock()
        ok_resp.json.return_value = {
            "data": [{"entity_id": "X", "timestamp": "2024-01-01", "target": 1.0}]
        }
        ok_resp.headers = {}

        os.environ["TEST_REST_RETRY"] = "http://localhost:9999"
        try:
            cfg = _make_connector_config(
                {"rest1": {"type": "rest", "base_url_env": "TEST_REST_RETRY", "path": "/d"}}
            )
            conn = RESTConnector.from_config(cfg, _DOMAIN, source_name="rest1")
            with patch(
                "src.connectors.rest.requests.get",
                side_effect=[req_lib.HTTPError(response=error_resp), ok_resp],
            ):
                frame = conn.fetch()
            assert len(frame.data) == 1
        finally:
            del os.environ["TEST_REST_RETRY"]


# ===========================================================================
# ShopifyConnector
# ===========================================================================
class TestShopifyConnector:
    def test_from_config(self):
        cfg = _make_connector_config(
            {
                "sh1": {
                    "type": "shopify",
                    "shopify_domain_env": "TEST_SH_DOMAIN",
                    "shopify_token_env": "TEST_SH_TOKEN",
                }
            }
        )
        conn = ShopifyConnector.from_config(cfg, _DOMAIN, source_name="sh1")
        assert isinstance(conn, ShopifyConnector)

    def test_fetch_raises_without_domain(self):
        cfg = _make_connector_config(
            {
                "sh1": {
                    "type": "shopify",
                    "shopify_domain_env": "NONEXIST_SH_DOMAIN",
                    "shopify_token_env": "NONEXIST_SH_TOKEN",
                }
            }
        )
        conn = ShopifyConnector.from_config(cfg, _DOMAIN, source_name="sh1")
        with pytest.raises(ValueError, match="not set"):
            conn.fetch()

    def test_health_error_without_env(self):
        cfg = _make_connector_config(
            {
                "sh1": {
                    "type": "shopify",
                    "shopify_domain_env": "NONEXIST_SH_DOMAIN2",
                    "shopify_token_env": "NONEXIST_SH_TOKEN2",
                }
            }
        )
        conn = ShopifyConnector.from_config(cfg, _DOMAIN, source_name="sh1")
        h = conn.health()
        assert h["status"] == "error"

    def test_fetch_with_mock(self):
        shop_resp = MagicMock()
        shop_resp.status_code = 200
        shop_resp.raise_for_status = MagicMock()
        shop_resp.json.return_value = {
            "orders": [
                {
                    "created_at": "2024-01-01T12:00:00Z",
                    "line_items": [
                        {"sku": "SKU-001", "quantity": 3, "price": "19.99", "product_id": 100},
                        {"sku": "SKU-002", "quantity": 1, "price": "29.99", "product_id": 200},
                    ],
                },
                {
                    "created_at": "2024-01-02T12:00:00Z",
                    "line_items": [
                        {"sku": "SKU-001", "quantity": 2, "price": "19.99", "product_id": 100},
                    ],
                },
            ]
        }
        shop_resp.headers = {"Link": ""}

        os.environ["TEST_SH_DOMAIN_MOCK"] = "test-store.myshopify.com"
        os.environ["TEST_SH_TOKEN_MOCK"] = "shpat_test123"
        try:
            cfg = _make_connector_config(
                {
                    "sh1": {
                        "type": "shopify",
                        "shopify_domain_env": "TEST_SH_DOMAIN_MOCK",
                        "shopify_token_env": "TEST_SH_TOKEN_MOCK",
                        "freq": "D",
                    }
                }
            )
            conn = ShopifyConnector.from_config(cfg, _DOMAIN, source_name="sh1")
            with patch("src.connectors.shopify.requests.get", return_value=shop_resp):
                frame = conn.fetch(start=pd.Timestamp("2024-01-01"), end=pd.Timestamp("2024-01-02"))
            df = frame.validate_schema()
            assert len(df) == 3
            assert df[df["entity_id"] == "SKU-001"]["target"].sum() == 5
            assert df[df["entity_id"] == "SKU-002"]["target"].sum() == 1
        finally:
            del os.environ["TEST_SH_DOMAIN_MOCK"]
            del os.environ["TEST_SH_TOKEN_MOCK"]

    def test_fetch_empty_orders(self):
        empty_resp = MagicMock()
        empty_resp.status_code = 200
        empty_resp.raise_for_status = MagicMock()
        empty_resp.json.return_value = {"orders": []}
        empty_resp.headers = {"Link": ""}

        os.environ["TEST_SH_EMPTY_DOM"] = "empty-store.myshopify.com"
        os.environ["TEST_SH_EMPTY_TOK"] = "shpat_empty"
        try:
            cfg = _make_connector_config(
                {
                    "sh1": {
                        "type": "shopify",
                        "shopify_domain_env": "TEST_SH_EMPTY_DOM",
                        "shopify_token_env": "TEST_SH_EMPTY_TOK",
                        "freq": "D",
                    }
                }
            )
            conn = ShopifyConnector.from_config(cfg, _DOMAIN, source_name="sh1")
            with patch("src.connectors.shopify.requests.get", return_value=empty_resp):
                frame = conn.fetch()
            assert len(frame.data) == 0
        finally:
            del os.environ["TEST_SH_EMPTY_DOM"]
            del os.environ["TEST_SH_EMPTY_TOK"]


# ===========================================================================
# CSVConnector
# ===========================================================================
class TestCSVConnector:
    def test_from_config(self):
        cfg = _make_connector_config({"csv1": {"type": "csv", "csv_path": "/tmp/test.csv"}})
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        assert isinstance(conn, CSVConnector)

    def test_fetch_raises_without_path(self):
        cfg = _make_connector_config({"csv1": {"type": "csv"}})
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        with pytest.raises(ValueError, match="csv_path is not configured"):
            conn.fetch()

    def test_fetch_raises_file_not_found(self):
        cfg = _make_connector_config(
            {"csv1": {"type": "csv", "csv_path": "/nonexistent/path/data.csv"}}
        )
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        with pytest.raises(FileNotFoundError, match="not found"):
            conn.fetch()

    def test_fetch_from_csv(self, tmp_path: Path):
        csv_file = tmp_path / "demand.csv"
        csv_file.write_text(
            "entity_id,timestamp,target,price,promo\n"
            "E001,2024-01-01,100.0,9.99,0\n"
            "E001,2024-01-02,110.0,9.49,1\n"
            "E002,2024-01-01,90.0,10.99,0\n",
            encoding="utf-8",
        )
        cfg = _make_connector_config(
            {"csv1": {"type": "csv", "csv_path": str(csv_file), "freq": "D"}}
        )
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        frame = conn.fetch()
        df = frame.validate_schema()
        assert len(df) == 3
        assert df["entity_id"].nunique() == 2

    def test_fetch_with_date_filter(self, tmp_path: Path):
        csv_file = tmp_path / "filtered.csv"
        csv_file.write_text(
            "entity_id,timestamp,target\n"
            "E001,2024-01-01,100.0\n"
            "E001,2024-01-02,110.0\n"
            "E001,2024-01-03,120.0\n",
            encoding="utf-8",
        )
        cfg = _make_connector_config(
            {"csv1": {"type": "csv", "csv_path": str(csv_file), "freq": "D"}}
        )
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        frame = conn.fetch(start=pd.Timestamp("2024-01-02"), end=pd.Timestamp("2024-01-02"))
        df = frame.validate_schema()
        assert len(df) == 1
        assert df["timestamp"].iloc[0] == pd.Timestamp("2024-01-02")

    def test_fetch_missing_timestamp_column(self, tmp_path: Path):
        csv_file = tmp_path / "bad.csv"
        csv_file.write_text("entity_id,target\nE001,100.0\n", encoding="utf-8")
        cfg = _make_connector_config(
            {"csv1": {"type": "csv", "csv_path": str(csv_file), "freq": "D"}}
        )
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        with pytest.raises(ValueError, match="timestamp"):
            conn.fetch()

    def test_health_ok(self, tmp_path: Path):
        csv_file = tmp_path / "ok.csv"
        csv_file.write_text("entity_id,timestamp,target\n", encoding="utf-8")
        cfg = _make_connector_config({"csv1": {"type": "csv", "csv_path": str(csv_file)}})
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        h = conn.health()
        assert h["status"] == "ok"

    def test_health_error_missing_file(self):
        cfg = _make_connector_config({"csv1": {"type": "csv", "csv_path": "/no/such/file.csv"}})
        conn = CSVConnector.from_config(cfg, _DOMAIN, source_name="csv1")
        h = conn.health()
        assert h["status"] == "error"


# ===========================================================================
# Health check interface
# ===========================================================================
class TestHealthInterface:
    def test_all_connectors_have_health(self):
        cfg = load_connector_config("config/connectors.yaml")
        dom = load_domain_config("config/domains/retail.yaml")
        conn = SyntheticConnector.from_config(cfg, dom)
        h = conn.health()
        assert "status" in h
        assert h["status"] in ("ok", "error")
