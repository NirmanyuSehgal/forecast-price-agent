from __future__ import annotations

from datetime import datetime
from typing import Any

from ..config_loader import ConnectorConfig, DomainConfig
from ..connectors import build_connector
from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import put as store_put

logger = get_logger("ingestion")


def _as_connector_config(obj: Any) -> ConnectorConfig:
    if isinstance(obj, ConnectorConfig):
        return obj
    return ConnectorConfig(**(obj or {}))


def _as_domain_config(obj: Any) -> DomainConfig:
    if isinstance(obj, DomainConfig):
        return obj
    return DomainConfig(**(obj or {}))


def ingestion_node(state: AgentState) -> dict[str, Any]:
    """Pull canonical time-series data for the configured domain/source.

    Configs are read from state as serializable dicts (or pydantic objects) and
    normalized to pydantic models. When ``store_id`` is set, the matching store
    is looked up from persistence and its credentials drive a store-scoped
    connector (domain/token/uri resolved at build time, never persisted into
    state). The frame is persisted in the run store (keyed by run_id) so the
    LangGraph checkpoint stays serializable; state holds only a ``data_refs``
    pointer. On failure, records an error and increments ``error_count``.
    """
    connector_cfg = _as_connector_config(state.get("connector_config"))
    domain_cfg = _as_domain_config(state.get("domain_config"))
    run_id = state.get("run_id", "default")
    start = state.get("start")
    end = state.get("end")

    try:
        store = None
        store_id = state.get("store_id")
        if store_id:
            from ..utils.persistence import get_db

            store = get_db().get_store(store_id)
            if store is None:
                raise ValueError(f"Store '{store_id}' not found")
            if not store.get("is_active"):
                raise ValueError(f"Store '{store_id}' is inactive")
        connector = build_connector(connector_cfg, domain_cfg, store=store)
        frame = connector.fetch(
            start=datetime.fromisoformat(start) if start else None,
            end=datetime.fromisoformat(end) if end else None,
        )
        df = frame.validate_schema().sort_values(["entity_id", "timestamp"]).reset_index(drop=True)
        store_put(run_id, "raw_data", df)
        logger.info("ingestion_complete", rows=len(df), entities=df["entity_id"].nunique())
        return {
            "data_refs": {**state.get("data_refs", {}), "raw_data": "raw_data"},
            "findings": [f"Ingested {len(df)} rows across {df['entity_id'].nunique()} entities."],
        }
    except Exception as exc:  # noqa: BLE001 - surface as state error, do not crash graph
        logger.error("ingestion_failed", error=str(exc))
        return {
            "errors": [f"ingestion: {exc}"],
            "error_count": state.get("error_count", 0) + 1,
        }
