from __future__ import annotations

import os
from datetime import datetime
from typing import Any

import pandas as pd

from ..config_loader import ConnectorConfig, DomainConfig, SourceSpec
from .base import BaseConnector, CanonicalFrame
from .store import apply_store_to_spec


class SQLConnector(BaseConnector):
    """Fetches data via a SQL query using a connection URI.

    The URI may come from the per-store credential override (``spec.uri``),
    or an env-provided connection URI. The query should return canonical
    columns (entity_id, timestamp, target) plus any domain covariates.
    ``:start`` / ``:end`` placeholders are bound.
    """

    def __init__(self, spec: SourceSpec, domain: DomainConfig) -> None:
        self.spec = spec
        self.domain = domain

    @classmethod
    def from_config(
        cls,
        cfg: ConnectorConfig,
        domain: DomainConfig,
        source_name: str | None = None,
        store: dict | None = None,
    ) -> SQLConnector:
        name = source_name or cfg.default_source
        if name not in cfg.sources:
            raise KeyError(f"Source '{name}' not found in connector config")
        spec = cfg.sources[name]
        if store is not None:
            spec = apply_store_to_spec(spec, store)
        return cls(spec, domain)

    def _get_uri(self) -> str:
        if self.spec.uri:
            return self.spec.uri
        env_name = self.spec.uri_env
        if not env_name:
            raise ValueError("uri_env is not configured for this SQL source")
        uri = os.environ.get(env_name, "")
        if not uri:
            raise ValueError(f"Environment variable '{env_name}' is not set")
        return uri

    def fetch(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> CanonicalFrame:
        import sqlalchemy

        uri = self._get_uri()
        engine = sqlalchemy.create_engine(uri)
        params: dict[str, Any] = {
            "start": pd.Timestamp(start).isoformat() if start else None,
            "end": pd.Timestamp(end).isoformat() if end else None,
        }
        with engine.connect() as conn:
            df = pd.read_sql(self.spec.query, conn, params=params)
        if "timestamp" in df.columns:
            df["timestamp"] = pd.to_datetime(df["timestamp"])
        return CanonicalFrame(domain=self.domain.domain, frequency=self.spec.freq, data=df)

    def health(self) -> dict[str, Any]:
        try:
            uri = self._get_uri()
        except ValueError as exc:
            return {"status": "error", "detail": str(exc)}
        try:
            import sqlalchemy

            engine = sqlalchemy.create_engine(uri)
            with engine.connect() as conn:
                conn.execute(sqlalchemy.text("SELECT 1"))
            return {"status": "ok", "detail": "SQL connection successful"}
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "detail": str(exc)}
