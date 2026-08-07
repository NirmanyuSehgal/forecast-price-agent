from __future__ import annotations

from typing import Any

from ..config_loader import ConnectorConfig, DomainConfig
from .base import BaseConnector, CanonicalFrame
from .csv import CSVConnector
from .rest import RESTConnector
from .shopify import ShopifyConnector
from .sql import SQLConnector
from .store import source_for_store
from .synthetic import SyntheticConnector

_REGISTRY: dict[str, type[BaseConnector]] = {
    "synthetic": SyntheticConnector,
    "sql": SQLConnector,
    "rest": RESTConnector,
    "shopify": ShopifyConnector,
    "csv": CSVConnector,
}


def build_connector(
    cfg: ConnectorConfig,
    domain: DomainConfig,
    source_name: str | None = None,
    store: dict[str, Any] | None = None,
) -> BaseConnector:
    """Instantiate the connector for a source, optionally store-scoped.

    When ``store`` is provided, an enabled source bound to the store's platform
    is used and per-store credentials (domain/token/uri/base_url/csv_path) are
    resolved from the ``stores`` table and override env-var values.
    """
    name = source_for_store(cfg, store, source_name)
    if name not in cfg.sources:
        raise KeyError(f"Source '{name}' not found in connector config")
    spec = cfg.sources[name]
    if not spec.enabled:
        raise ValueError(f"Source '{name}' is disabled")
    connector_cls = _REGISTRY.get(spec.type)
    if connector_cls is None:
        raise ValueError(f"Unknown connector type '{spec.type}'")
    return connector_cls.from_config(cfg, domain, source_name=name, store=store)


__all__ = [
    "BaseConnector",
    "CanonicalFrame",
    "SyntheticConnector",
    "SQLConnector",
    "RESTConnector",
    "ShopifyConnector",
    "CSVConnector",
    "build_connector",
]
