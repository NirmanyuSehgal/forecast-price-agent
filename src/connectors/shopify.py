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

_SHOPIFY_API_VERSION = "2024-10"
_SHOPIFY_PAGE_LIMIT = 250
_SHOPIFY_MAX_RETRIES = 3
_SHOPIFY_BACKOFF_BASE = 1.0


class ShopifyConnector(BaseConnector):
    """Fetches orders + products from a Shopify store via the Admin REST API.

    Credentials are resolved from the per-store override first (``spec.
    shopify_domain`` / ``spec.token``), then from env vars:
    - ``SHOPIFY_STORE_DOMAIN`` – e.g. ``mystore.myshopify.com``
    - ``SHOPIFY_ACCESS_TOKEN`` – Admin API access token

    The connector fetches orders and line items, pivots them into daily
    per-SKU demand rows with price, and returns a canonical frame.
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
    ) -> ShopifyConnector:
        name = source_name or cfg.default_source
        if name not in cfg.sources:
            raise KeyError(f"Source '{name}' not found in connector config")
        spec = cfg.sources[name]
        if store is not None:
            spec = apply_store_to_spec(spec, store)
        return cls(spec, domain)

    def _get_domain(self) -> str:
        if self.spec.shopify_domain:
            return self.spec.shopify_domain.rstrip("/")
        env_name = self.spec.shopify_domain_env or "SHOPIFY_STORE_DOMAIN"
        domain_val = os.environ.get(env_name, "")
        if not domain_val:
            raise ValueError(f"Environment variable '{env_name}' is not set")
        return domain_val.rstrip("/")

    def _get_token(self) -> str:
        if self.spec.token:
            return self.spec.token
        env_name = self.spec.shopify_token_env or "SHOPIFY_ACCESS_TOKEN"
        token = os.environ.get(env_name, "")
        if not token:
            raise ValueError(f"Environment variable '{env_name}' is not set")
        return token

    def _request_with_retry(
        self, url: str, headers: dict[str, str], params: dict[str, Any]
    ) -> requests.Response:
        last_exc: Exception | None = None
        for attempt in range(_SHOPIFY_MAX_RETRIES):
            try:
                resp = requests.get(url, headers=headers, params=params, timeout=30)
                if resp.status_code == 429:
                    wait = resp.headers.get(
                        "Retry-After",
                        str(_SHOPIFY_BACKOFF_BASE * (2**attempt)),
                    )
                    time.sleep(float(wait))
                    continue
                if resp.status_code >= 500:
                    raise requests.HTTPError(f"Server error {resp.status_code}", response=resp)
                return resp
            except (requests.ConnectionError, requests.Timeout, requests.HTTPError) as exc:
                last_exc = exc
                if attempt < _SHOPIFY_MAX_RETRIES - 1:
                    time.sleep(_SHOPIFY_BACKOFF_BASE * (2**attempt))
        raise last_exc  # type: ignore[misc]

    def _fetch_paginated(self, endpoint: str, headers: dict[str, str]) -> list[dict]:
        domain = self._get_domain()
        url = f"https://{domain}/admin/api/{_SHOPIFY_API_VERSION}/{endpoint}"
        params: dict[str, Any] = {"limit": _SHOPIFY_PAGE_LIMIT}
        rows: list[dict] = []
        while True:
            resp = self._request_with_retry(url, headers, params)
            resp.raise_for_status()
            data = resp.json()
            key = endpoint.split("/")[0]
            rows.extend(data.get(key, []))
            link_header = resp.headers.get("Link", "")
            if 'rel="next"' not in link_header:
                break
            for part in link_header.split(","):
                if 'rel="next"' in part:
                    next_url = part.split(";")[0].strip().strip("<>")
                    url = next_url
                    params = {}
                    break
        return rows

    def fetch(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> CanonicalFrame:
        headers = {
            "X-Shopify-Access-Token": self._get_token(),
            "Content-Type": "application/json",
        }

        order_params: dict[str, str] = {"status": "any"}
        if start:
            order_params["created_at_min"] = pd.Timestamp(start).isoformat()
        if end:
            order_params["created_at_max"] = pd.Timestamp(end).isoformat()

        domain = self._get_domain()
        url = f"https://{domain}/admin/api/{_SHOPIFY_API_VERSION}/orders.json"
        all_params: dict[str, Any] = {"limit": _SHOPIFY_PAGE_LIMIT, **order_params}
        orders: list[dict] = []
        while True:
            resp = self._request_with_retry(url, headers, all_params)
            resp.raise_for_status()
            orders.extend(resp.json().get("orders", []))
            link_header = resp.headers.get("Link", "")
            if 'rel="next"' not in link_header:
                break
            for part in link_header.split(","):
                if 'rel="next"' in part:
                    next_url = part.split(";")[0].strip().strip("<>")
                    url = next_url
                    all_params = {}
                    break

        rows: list[dict] = []
        for order in orders:
            order_date = pd.Timestamp(order["created_at"]).normalize()
            for item in order.get("line_items", []):
                sku = item.get("sku") or str(item.get("product_id", "unknown"))
                qty = item.get("quantity", 0)
                price = float(item.get("price", 0))
                rows.append(
                    {
                        "entity_id": sku,
                        "timestamp": order_date,
                        "target": float(qty),
                        "price": price,
                        "promo": 0.0,
                    }
                )

        if not rows:
            empty = pd.DataFrame(columns=["entity_id", "timestamp", "target", "price", "promo"])
            empty["timestamp"] = pd.to_datetime(empty["timestamp"])
            return CanonicalFrame(domain=self.domain.domain, frequency=self.spec.freq, data=empty)

        df = pd.DataFrame(rows)
        df = df.groupby(["entity_id", "timestamp"], as_index=False).agg(
            {
                "target": "sum",
                "price": "mean",
                "promo": "max",
            }
        )
        return CanonicalFrame(domain=self.domain.domain, frequency=self.spec.freq, data=df)

    def health(self) -> dict[str, Any]:
        try:
            domain = self._get_domain()
            token = self._get_token()
        except ValueError as exc:
            return {"status": "error", "detail": str(exc)}
        try:
            url = f"https://{domain}/admin/api/{_SHOPIFY_API_VERSION}/shop.json"
            headers = {"X-Shopify-Access-Token": token, "Content-Type": "application/json"}
            resp = self._request_with_retry(url, headers, {})
            if resp.status_code == 200:
                shop = resp.json().get("shop", {})
                name = shop.get("name", domain)
                return {"status": "ok", "detail": f"Shopify store '{name}' reachable"}
            return {"status": "error", "detail": f"Shopify API returned HTTP {resp.status_code}"}
        except Exception as exc:  # noqa: BLE001
            return {"status": "error", "detail": str(exc)}
