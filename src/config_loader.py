from __future__ import annotations

from pathlib import Path
from typing import Any

import yaml
from pydantic import BaseModel, Field


class SourceSpec(BaseModel):
    enabled: bool = True
    type: str
    # When set, this source is the connector for stores of that platform
    # (e.g. ``shopify``). Store-scoped runs pick the bound source and override
    # credentials from the ``stores`` table.
    platform: str | None = None
    # synthetic
    n_entities: int = 12
    days: int = 730
    freq: str = "D"
    seed: int = 42
    start_date: str = "2024-01-01"
    # sql / rest (reserved)
    uri_env: str | None = None
    query: str | None = None
    base_url_env: str | None = None
    token_env: str | None = None
    path: str | None = None
    # shopify
    shopify_domain_env: str | None = None
    shopify_token_env: str | None = None
    # csv
    csv_path: str | None = None
    csv_encoding: str | None = None
    # Per-store credential overrides (resolved from the stores table at build
    # time; take precedence over the ``*_env`` values above).
    uri: str | None = None
    base_url: str | None = None
    token: str | None = None
    shopify_domain: str | None = None


class ConnectorConfig(BaseModel):
    default_source: str = "synthetic"
    sources: dict[str, SourceSpec] = Field(default_factory=dict)


class DomainConfig(BaseModel):
    domain: str
    description: str = ""
    frequency: str = "D"
    target: str = "demand"
    covariates: list[str] = Field(default_factory=list)
    entity_levels: list[str] = Field(default_factory=list)
    constraints: dict[str, Any] = Field(default_factory=dict)


class Settings(BaseModel):
    logging: dict[str, Any] = Field(default_factory=dict)
    data_dir: str = "data"
    random_seed: int = 42
    checkpoint: dict[str, Any] = Field(default_factory=dict)
    api: dict[str, Any] = Field(default_factory=dict)
    email: dict[str, Any] = Field(default_factory=dict)
    auth: dict[str, Any] = Field(default_factory=dict)
    scheduler: dict[str, Any] = Field(default_factory=dict)
    supervisor: dict[str, Any] = Field(default_factory=dict)


def _read_yaml(path: str | Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as fh:
        return yaml.safe_load(fh) or {}


def load_connector_config(path: str | Path = "config/connectors.yaml") -> ConnectorConfig:
    data = _read_yaml(path)
    sources = {k: SourceSpec(**v) for k, v in data.get("sources", {}).items()}
    return ConnectorConfig(default_source=data.get("default_source", "synthetic"), sources=sources)


def load_domain_config(path: str | Path = "config/domains/retail.yaml") -> DomainConfig:
    return DomainConfig(**_read_yaml(path))


def load_settings(path: str | Path = "config/settings.yaml") -> Settings:
    return Settings(**_read_yaml(path))
