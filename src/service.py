from __future__ import annotations

import os
import traceback
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from .config_loader import load_connector_config, load_domain_config, load_settings
from .graph import build_phase5_graph
from .utils.logging import get_logger
from .utils.persistence import get_db
from .utils.run_store import clear as store_clear
from .utils.run_store import get as store_get
from .utils.run_store import to_native

logger = get_logger("service")

_SETTINGS = load_settings()
# Checkpointer cache keyed by (merchant_id or "", run_id).
_CHECKPOINTERS: dict[tuple[str, str], Any] = {}


def _db_path() -> str:
    return str(_SETTINGS.api.get("db_path", "data/fpa.db"))


def _build_initial_state(
    run_id: str,
    domain: str | None = None,
    merchant_id: str | None = None,
    store_id: str | None = None,
) -> dict[str, Any]:
    domain_cfg = (
        load_domain_config()
        if domain is None
        else load_domain_config(f"config/domains/{domain}.yaml")
    )
    connector_cfg = load_connector_config()
    return {
        "run_id": run_id,
        "domain": domain_cfg.domain,
        "merchant_id": merchant_id,
        "store_id": store_id,
        "connector_config": connector_cfg.model_dump(),
        "domain_config": domain_cfg.model_dump(),
        "config": _SETTINGS.model_dump(),
        "error_count": 0,
        "messages": [],
        "findings": [],
        "errors": [],
        "data_refs": {},
        "horizon": 14,
        "quantiles": [0.1, 0.5, 0.9],
        "covariates": ["promo", "price", "temperature", "competitor_price"],
        "forecast_models": ["lightgbm"],
        "lags": [1, 7, 14, 28],
        "rolling": [7, 14, 28],
        "start": None,
        "end": None,
        "constraints": domain_cfg.constraints,
    }


def _checkpoint_path(merchant_id: str | None, run_id: str) -> Path:
    if merchant_id:
        p = Path("data") / merchant_id / "checkpoints"
    else:
        p = Path("data") / "checkpoints"
    p.mkdir(parents=True, exist_ok=True)
    return p / f"{run_id}.sqlite"


def _checkpointer(merchant_id: str | None, run_id: str) -> Any:
    """Return a persistent SQLite-backed checkpointer for the given run.

    Checkpoints survive process restarts when the backend is ``sqlite``.
    Files are namespaced under ``data/{merchant_id}/checkpoints/``.
    """
    backend = _SETTINGS.checkpoint.get("backend", "memory") if _SETTINGS.checkpoint else "memory"
    key = (merchant_id or "", run_id)

    if backend == "sqlite":
        cp_path = str(_checkpoint_path(merchant_id, run_id))
        if key not in _CHECKPOINTERS:
            import sqlite3

            from langgraph.checkpoint.sqlite import SqliteSaver

            conn = sqlite3.connect(cp_path, check_same_thread=False)
            saver = SqliteSaver(conn)
            saver.setup()
            _CHECKPOINTERS[key] = saver
        return _CHECKPOINTERS[key]

    # Fallback: in-memory (dev/test)
    from langgraph.checkpoint.memory import MemorySaver

    if key not in _CHECKPOINTERS:
        _CHECKPOINTERS[key] = MemorySaver()
    return _CHECKPOINTERS[key]


def start_run(
    merchant_id: str | None = None,
    store_id: str | None = None,
    domain: str | None = None,
) -> str:
    """Kick off a full Phase-5 pipeline run (with HITL pause before publish)."""
    run_id = uuid.uuid4().hex[:12]
    now = datetime.now(timezone.utc).isoformat()
    initial = _build_initial_state(run_id, domain, merchant_id, store_id)

    # Persist initial metadata
    get_db().upsert_run(
        run_id=run_id,
        domain=initial["domain"],
        status="running",
        started_at=now,
        merchant_id=merchant_id,
        store_id=store_id,
    )

    try:
        app = build_phase5_graph(checkpointer=_checkpointer(merchant_id, run_id), hitl=True)
        cfg = {"configurable": {"thread_id": run_id}}
        app.invoke(initial, config=cfg)

        paused = app.get_state(cfg).next == ("publish",)
        status = "awaiting_approval" if paused else "completed"
        paused_before = "publish" if paused else None
        error_msg = None
    except Exception as exc:
        status = "failed"
        paused_before = None
        error_msg = f"{type(exc).__name__}: {exc}\n{traceback.format_exc()}"
        # Don't re-raise, we handle the failure by marking the run as failed
    finally:
        finished = datetime.now(timezone.utc).isoformat()
        get_db().upsert_run(
            run_id=run_id,
            domain=initial["domain"],
            status=status,
            started_at=now,
            merchant_id=merchant_id,
            store_id=store_id,
            paused_before=paused_before,
            completed_at=finished if status in ("completed", "failed") else None,
            error=error_msg,
        )

    logger.info("run_started", run_id=run_id, status=status, merchant_id=merchant_id)
    return run_id


def resume_run(
    run_id: str,
    approval: dict[str, Any],
    reviewer: str | None = None,
    merchant_id: str | None = None,
) -> dict[str, Any]:
    """Approve or reject the pending price publication (HITL resume)."""
    meta = get_db().get_run(run_id)
    if meta is None:
        raise KeyError(f"unknown run_id: {run_id}")
    _assert_owned(meta, merchant_id)
    if meta["status"] != "awaiting_approval":
        raise ValueError(f"run {run_id} is not awaiting approval (status={meta['status']})")

    app = build_phase5_graph(checkpointer=_checkpointer(meta.get("merchant_id"), run_id), hitl=True)
    cfg = {"configurable": {"thread_id": run_id}}
    decision = {
        "approved": bool(approval.get("approved", False)),
        "reviewer": reviewer,
        "reason": approval.get("reason"),
    }
    app.update_state(cfg, {"approval": decision})
    app.invoke(None, config=cfg)

    get_db().upsert_run(
        run_id=run_id,
        domain=meta["domain"],
        status="completed",
        started_at=meta["started_at"],
        merchant_id=meta.get("merchant_id"),
        store_id=meta.get("store_id"),
        completed_at=datetime.now(timezone.utc).isoformat(),
    )

    approved = store_get(run_id, "approved_prices") or {}
    return {"run_id": run_id, **to_native(approved)}


def get_run(run_id: str, merchant_id: str | None = None) -> dict[str, Any]:
    meta = get_db().get_run(run_id)
    if meta is None:
        raise KeyError(f"unknown run_id: {run_id}")
    _assert_owned(meta, merchant_id)
    result: dict[str, Any] = dict(meta)
    for key in ("prices", "evaluation", "approved_prices"):
        val = store_get(run_id, key)
        if val is not None:
            result[key] = to_native(val)
    return result


def list_runs(merchant_id: str | None = None, limit: int = 50) -> list[dict[str, Any]]:
    return get_db().list_runs(merchant_id=merchant_id, limit=limit)


def delete_run(run_id: str, merchant_id: str | None = None) -> None:
    meta = get_db().get_run(run_id)
    if meta is None:
        raise KeyError(f"unknown run_id: {run_id}")
    _assert_owned(meta, merchant_id)
    run_merchant = meta.get("merchant_id")
    get_db().delete_run(run_id)
    store_clear(run_id)
    # Close and remove checkpointer
    cp = _CHECKPOINTERS.pop((run_merchant or "", run_id), None)
    if cp is not None:
        try:
            cp.conn.close()
        except Exception:  # noqa: BLE001
            pass
    # Clean up checkpoint file
    cp_path = _checkpoint_path(run_merchant, run_id)
    if cp_path.exists():
        cp_path.unlink()


def _assert_owned(meta: dict[str, Any], merchant_id: str | None) -> None:
    """Raise KeyError if the run belongs to a different merchant."""
    if merchant_id is not None and meta.get("merchant_id") != merchant_id:
        raise KeyError(f"unknown run_id: {meta.get('run_id')}")


def set_run_env() -> None:
    os.environ.setdefault("MLFLOW_TRACKING_URI", str(_SETTINGS.api.get("mlflow_uri", "")))
