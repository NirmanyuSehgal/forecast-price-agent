from __future__ import annotations

from datetime import datetime
from typing import Any

import pandas as pd

from src.config_loader import load_connector_config, load_domain_config
from src.connectors import _REGISTRY, build_connector
from src.utils.persistence import get_db, init_db


def _ensure_db() -> None:
    init_db("data/fpa.db")


def list_runs(limit: int = 100) -> list[dict[str, Any]]:
    _ensure_db()
    return get_db().list_runs(limit=limit)


def get_run(run_id: str) -> dict[str, Any] | None:
    _ensure_db()
    return get_db().get_run(run_id)


def get_artifact(run_id: str, key: str) -> pd.DataFrame | None:
    _ensure_db()
    return get_db().get_artifact(run_id, key)


def get_run_summary(run_id: str) -> dict[str, Any]:
    """Return enriched run metadata with artifact keys."""
    _ensure_db()
    meta = get_db().get_run(run_id)
    if meta is None:
        return {}
    result = dict(meta)
    db = get_db()
    for key in ("raw_data", "feature_data", "prices", "evaluation", "approved_prices"):
        if db.has_artifact(run_id, key):
            result[f"has_{key}"] = True
        else:
            result[f"has_{key}"] = False
    return result


def get_forecast_df(run_id: str) -> pd.DataFrame | None:
    """Get the raw data (used as proxy for forecast visualization)."""
    return get_artifact(run_id, "raw_data")


def get_feature_df(run_id: str) -> pd.DataFrame | None:
    """Get the engineered feature data."""
    return get_artifact(run_id, "feature_data")


def get_prices_df(run_id: str) -> pd.DataFrame | None:
    """Get the pricing optimization results."""
    return get_artifact(run_id, "prices")


def get_evaluation_dict(run_id: str) -> dict[str, Any] | None:
    """Get the evaluation results."""
    _ensure_db()
    val = get_db().get_artifact(run_id, "evaluation")
    if val is None:
        return None
    if isinstance(val, pd.DataFrame) and len(val) > 0:
        return val.iloc[0].to_dict() if len(val) == 1 else val.to_dict(orient="records")
    return {}


def get_connector_health() -> list[dict[str, Any]]:
    """Check health of all configured connectors."""
    cfg = load_connector_config()
    results: list[dict[str, Any]] = []
    for name, spec in cfg.sources.items():
        try:
            dom = load_domain_config("config/domains/retail.yaml")
            cls = _REGISTRY.get(spec.type)
            if cls is None:
                results.append(
                    {
                        "name": name,
                        "type": spec.type,
                        "status": "error",
                        "detail": f"Unknown type: {spec.type}",
                        "enabled": spec.enabled,
                    }
                )
                continue
            conn = build_connector(cfg, dom, source_name=name)
            h = conn.health()
            results.append(
                {
                    "name": name,
                    "type": spec.type,
                    "enabled": spec.enabled,
                    **h,
                }
            )
        except Exception as exc:  # noqa: BLE001
            results.append(
                {
                    "name": name,
                    "type": spec.type,
                    "enabled": spec.enabled,
                    "status": "error",
                    "detail": str(exc),
                }
            )
    return results


def format_status(status: str) -> str:
    """Return a display-friendly status badge."""
    badges = {
        "running": ":hourglass_flowing_sand: Running",
        "awaiting_approval": ":clock10: Awaiting Approval",
        "completed": ":white_check_mark: Completed",
        "failed": ":x: Failed",
    }
    return badges.get(status, status)


def format_duration(started_at: str, completed_at: str | None = None) -> str:
    """Format duration between two ISO timestamps."""
    try:
        start = datetime.fromisoformat(started_at)
        end = datetime.fromisoformat(completed_at) if completed_at else datetime.now(start.tzinfo)
        delta = end - start
        seconds = int(delta.total_seconds())
        if seconds < 60:
            return f"{seconds}s"
        if seconds < 3600:
            return f"{seconds // 60}m {seconds % 60}s"
        return f"{seconds // 3600}h {(seconds % 3600) // 60}m"
    except (ValueError, TypeError):
        return "N/A"


def get_scheduler_status() -> dict[str, Any]:
    """Get scheduler status from the scheduler module."""
    try:
        from src.scheduler_app import get_scheduler_status as _get_status

        return _get_status()
    except Exception:  # noqa: BLE001
        return {"running": False, "error": "Could not read scheduler status"}
