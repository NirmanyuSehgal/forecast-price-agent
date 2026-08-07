from __future__ import annotations

import json
from typing import Any

from ..config_loader import ConnectorConfig, SourceSpec
from ..utils.crypto import decrypt_secret
from ..utils.logging import get_logger

logger = get_logger("connectors.store")

_SUPPORTED_PLATFORMS = ("shopify", "rest", "sql", "csv")


def _store_config(store: dict[str, Any]) -> dict[str, Any]:
    raw = store.get("config_json") or "{}"
    try:
        cfg = json.loads(raw) if isinstance(raw, str) else dict(raw or {})
    except (ValueError, TypeError):
        logger.warning("invalid_store_config", store_id=store.get("store_id"))
        cfg = {}
    return {str(k): v for k, v in cfg.items()}


def _decrypted_secret(store: dict[str, Any]) -> str | None:
    enc = store.get("access_token_enc")
    if not enc:
        return None
    try:
        return decrypt_secret(enc)
    except Exception:  # noqa: BLE001 - surface as missing secret, do not crash
        logger.warning("store_secret_decrypt_failed", store_id=store.get("store_id"))
        return None


def apply_store_to_spec(spec: SourceSpec, store: dict[str, Any] | None) -> SourceSpec:
    """Return a copy of ``spec`` with per-store credentials applied.

    Secret values are decrypted in memory only and are never persisted back to
    run state or checkpoints. Credential resolution is platform-driven:
    - ``shopify``: domain from ``store_id``, token from ``access_token_enc``
    - ``rest``: ``base_url`` from ``config_json``, token from ``access_token_enc``
    - ``sql``: ``uri`` from ``access_token_enc`` (or ``config_json``)
    - ``csv``: ``csv_path`` from ``config_json``

    With no store (or an unrecognised platform) the spec is returned unchanged.
    """
    if store is None:
        return spec
    platform = (store.get("platform") or "").lower()
    if platform not in _SUPPORTED_PLATFORMS:
        return spec

    config = _store_config(store)
    updates: dict[str, Any] = {}

    if platform == "shopify":
        shop_domain = store.get("store_id")
        if shop_domain:
            updates["shopify_domain"] = shop_domain.rstrip("/")
        token = _decrypted_secret(store)
        if token:
            updates["token"] = token
    elif platform == "rest":
        if config.get("base_url"):
            updates["base_url"] = str(config["base_url"]).rstrip("/")
        token = _decrypted_secret(store) or config.get("token")
        if token:
            updates["token"] = str(token)
    elif platform == "sql":
        uri = _decrypted_secret(store) or config.get("uri")
        if uri:
            updates["uri"] = str(uri)
    elif platform == "csv":
        if config.get("csv_path"):
            updates["csv_path"] = str(config["csv_path"])

    if not updates:
        return spec
    return spec.model_copy(update=updates)


def source_for_store(
    cfg: ConnectorConfig,
    store: dict[str, Any] | None,
    source_name: str | None = None,
) -> str:
    """Pick the source used to build a connector for a store.

    An explicit ``source_name`` wins. Otherwise the first *enabled* source whose
    ``platform`` matches the store's platform is used. With no store the
    default source is returned.
    """
    if source_name:
        return source_name
    if store is not None:
        platform = (store.get("platform") or "").lower()
        for name, spec in cfg.sources.items():
            if spec.enabled and (spec.platform or "").lower() == platform:
                return name
    return cfg.default_source
