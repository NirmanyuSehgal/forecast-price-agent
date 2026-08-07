from __future__ import annotations

from typing import Any

import pandas as pd

from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import put as store_put
from ..utils.run_store import to_native

logger = get_logger("supervisor")


def supervisor_should_publish(state: AgentState) -> str:
    """State-machine gate: decide whether to publish the recommended prices.

    Rules (deterministic, no LLM):
      - If any fatal error accumulated, do NOT publish.
      - If data quality failed (``quality_report.passed`` is False), do NOT
        publish (data is not trustworthy).
      - If evaluation flagged **significant** drift, do NOT publish (needs
        model retraining).
      - If evaluation flagged **moderate** drift, route to publish so a human
        can decide via the HITL interrupt.
      - If expected profit lift is strongly negative (policy would lose money),
        do not auto-publish.
      - Otherwise route to publish (human approval via HITL interrupt).
    """
    if state.get("error_count", 0) > 0:
        logger.warning("supervisor_hold", reason="errors", errors=state.get("error_count"))
        return "skip_publish"
    quality = state.get("quality_report") or {}
    if quality.get("passed") is False:
        logger.warning("supervisor_hold", reason="data_quality_failed")
        return "skip_publish"
    evaluation = state.get("evaluation") or {}
    severity = evaluation.get("drift_severity", "none")
    if severity == "significant":
        logger.warning("supervisor_hold", reason="significant_drift", severity=severity)
        return "skip_publish"
    prices = state.get("prices") or {}
    lift = float(prices.get("total_profit_lift_pct", 0.0) or 0.0)
    if lift < -5.0:  # policy materially worse than baseline
        logger.warning("supervisor_hold", reason="negative_lift", lift=lift)
        return "skip_publish"
    return "publish"


def supervisor_node(state: AgentState) -> dict[str, Any]:
    """No-op node; routing decision is made by the conditional edge.

    Exists only so the supervisor has a graph node (LangGraph requires a node
    to attach the conditional edge). The actual gate logic lives in
    ``supervisor_should_publish``.
    """
    return {}


def publish_node(state: AgentState) -> dict[str, Any]:
    """Apply (persist) the approved price recommendations. Idempotent.

    Writes the recommended prices to the run store under ``approved_prices`` and
    records the approval decision. This is the HITL-gated action: the graph is
    compiled with ``interrupt_before=['publish']`` so a human must approve
    (or modify) before execution. Re-invoking with the same state is a no-op.
    """
    run_id = state.get("run_id", "default")
    prices = state.get("prices") or {}
    decision = state.get("approval") or {}
    approved = bool(decision.get("approved", False))

    record = {
        "approved": approved,
        "reviewer": decision.get("reviewer"),
        "reason": decision.get("reason"),
        "recommended_price": prices.get("recommended_price"),
        "total_profit_lift_pct": prices.get("total_profit_lift_pct"),
        "applied_at": str(pd.Timestamp.now()) if approved else None,
    }
    store_put(run_id, "approved_prices", to_native(record))
    logger.info("publish", approved=approved, reviewer=decision.get("reviewer"))
    return {
        "approval": to_native({"approved": approved, "applied": approved}),
        "findings": ["Prices published." if approved else "Prices NOT published (rejected/held)."],
    }
