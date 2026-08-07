from __future__ import annotations

from datetime import datetime
from pathlib import Path
from typing import Any

import pandas as pd

from ..config_loader import ConnectorConfig, DomainConfig, SourceSpec
from .base import BaseConnector, CanonicalFrame
from .store import apply_store_to_spec


class CSVConnector(BaseConnector):
    """Reads canonical time-series data from a local CSV file.

    The CSV must contain at least ``entity_id``, ``timestamp``, and ``target``
    columns.  Additional columns are treated as covariates.

    Config fields used:
    - ``csv_path`` – path to the CSV file (absolute or relative to cwd), which
      may be overridden per store via the store's ``config_json``
    - ``csv_encoding`` – file encoding, default ``utf-8``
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
    ) -> CSVConnector:
        name = source_name or cfg.default_source
        if name not in cfg.sources:
            raise KeyError(f"Source '{name}' not found in connector config")
        spec = cfg.sources[name]
        if store is not None:
            spec = apply_store_to_spec(spec, store)
        return cls(spec, domain)

    def _get_path(self) -> Path:
        csv_path = self.spec.csv_path
        if not csv_path:
            raise ValueError("csv_path is not configured for this CSV source")
        p = Path(csv_path)
        if not p.exists():
            raise FileNotFoundError(f"CSV file not found: {p}")
        return p

    def fetch(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> CanonicalFrame:
        path = self._get_path()
        encoding = self.spec.csv_encoding or "utf-8"
        df = pd.read_csv(path, encoding=encoding)

        # Ensure timestamp is datetime
        if "timestamp" in df.columns:
            df["timestamp"] = pd.to_datetime(df["timestamp"])
        else:
            raise ValueError("CSV file must contain a 'timestamp' column")

        # Filter by date range if provided
        if start is not None:
            df = df[df["timestamp"] >= pd.Timestamp(start)]
        if end is not None:
            df = df[df["timestamp"] <= pd.Timestamp(end)]

        df = df.reset_index(drop=True)
        return CanonicalFrame(domain=self.domain.domain, frequency=self.spec.freq, data=df)

    def health(self) -> dict[str, Any]:
        try:
            path = self._get_path()
            size = path.stat().st_size
            return {"status": "ok", "detail": f"CSV file exists: {path} ({size} bytes)"}
        except (ValueError, FileNotFoundError) as exc:
            return {"status": "error", "detail": str(exc)}
