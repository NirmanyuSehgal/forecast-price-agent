from __future__ import annotations

import os
import time
from datetime import datetime
from typing import Any

import pandas as pd
import requests

from ..config_loader import ConnectorConfig, DomainConfig, SourceSpec
from .base import BaseConnector, CanonicalFrame
from .store import apply_store_to_spec

_MAX_RETRIES = 3
_BACKOFF_BASE = 1.0


class RESTConnector(BaseConnector):
    """Fetches canonical time-series via a paginated REST endpoint.

    Expects JSON: ``{"data": [ {entity_id, timestamp, target, ...}, ... ]}``.
    The base URL may come from the per-store override (``spec.base_url``) or an
    environment variable; the auth token likewise (``spec.token`` > env). Retries
    transient failures with exponential backoff.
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
    ) -> RESTConnector:
        name = source_name or cfg.default_source
        if name not in cfg.sources:
            raise KeyError(f"Source '{name}' not found in connector config")
        spec = cfg.sources[name]
        if store is not None:
            spec = apply_store_to_spec(spec, store)
        return cls(spec, domain)

    def _get_base_url(self) -> str:
        if self.spec.base_url:
            return self.spec.base_url.rstrip("/")
        env_name = self.spec.base_url_env
        if not env_name:
            raise ValueError("base_url_env is not configured for this REST source")
        url = os.environ.get(env_name, "")
        if not url:
            raise ValueError(f"Environment variable '{env_name}' is not set")
        return url.rstrip("/")

    def _get_token(self) -> str:
        if self.spec.token:
            return self.spec.token
        env_name = self.spec.token_env
        if not env_name:
            return ""
        return os.environ.get(env_name, "")

    def _build_headers(self) -> dict[str, str]:
        token = self._get_token()
        return {"Authorization": f"Bearer {token}"} if token else {}

    def _request_with_retry(
        self, url: str, headers: dict[str, str], params: dict[str, Any]
    ) -> requests.Response:
        last_exc: Exception | None = None
        for attempt in range(_MAX_RETRIES):
            try:
                resp = requests.get(url, headers=headers, params=params, timeout=30)
                if resp.status_code >= 500:
                    raise requests.HTTPError(f"Server error {resp.status_code}", response=resp)
                return resp
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
                last_exc = exc
                if attempt < _MAX_RETRIES - 1:
                    time.sleep(_BACKOFF_BASE * (2**attempt))
        raise last_exc  # type: ignore[misc]

    def fetch(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> CanonicalFrame:
        base_url = self._get_base_url()
        headers = self._build_headers()
        rows: list[dict] = []
        path = self.spec.path or "data"
        url = f"{base_url}/{path.lstrip('/')}"
        params: dict[str, Any] = {"start": str(start), "end": str(end), "cursor": None}
        while True:
            resp = self._request_with_retry(url, headers, params)
            resp.raise_for_status()
            payload = resp.json()
            rows.extend(payload.get("data", []))
            params["cursor"] = payload.get("next_cursor")
            if not params["cursor"]:
                break
        df = pd.DataFrame(rows)
        if "timestamp" in df.columns:
            df["timestamp"] = pd.to_datetime(df["timestamp"])
        return CanonicalFrame(domain=self.domain.domain, frequency=self.spec.freq, data=df)

    def health(self) -> dict[str, Any]:
        try:
            base_url = self._get_base_url()
        except ValueError as exc:
            return {"status": "error", "detail": str(exc)}
        try:
            headers = self._build_headers()
            resp = self._request_with_retry(base_url, headers, {})
            if resp.status_code < 400:
                detail = f"REST endpoint reachable (HTTP {resp.status_code})"
                return {"status": "ok", "detail": detail}
            return {"status": "error", "detail": f"REST endpoint returned HTTP {resp.status_code}"}
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "detail": str(exc)}
