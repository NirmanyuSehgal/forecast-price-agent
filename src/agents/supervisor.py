from __future__ import annotations

from typing import Any

import pandas as pd

from ..config_loader import load_settings
from ..llm import build_supervisor_summary, create_llm_client
from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import put as store_put
from ..utils.run_store import to_native

logger = get_logger("supervisor")


def _load_llm_settings() -> dict[str, Any]:
    """Load LLM supervisor settings from config."""
    settings = load_settings()
    sup = settings.supervisor or {}
    return {
        "enabled": sup.get("enabled", False),
        "provider": sup.get("provider", "none"),
        "base_url": sup.get("base_url", "http://host.docker.internal:11434/v1"),
        "model": sup.get("model", "llama3.2:3b"),
        "api_key_env": sup.get("api_key_env", "FPA_LLM_API_KEY"),
        "timeout_s": sup.get("timeout_s", 30),
        "max_tokens": sup.get("max_tokens", 512),
        "temperature": sup.get("temperature", 0.1),
    }


def _make_llm_client(settings: dict[str, Any]):
    """Create the appropriate LLM client based on settings."""
    import os

    if not settings["enabled"] or settings["provider"] == "none":
        from ..llm.client import NullLLMClient

        return NullLLMClient()

    if settings["provider"] == "openai_compatible":
        api_key = os.getenv(settings.get("api_key_env", "FPA_LLM_API_KEY"))
        from ..llm.client import LLMClient

        return LLMClient(
            base_url=settings["base_url"],
            api_key=api_key,
            model=settings.get("model", "llama3.2:3b"),
            timeout_s=settings.get("timeout_s", 30),
            max_tokens=settings.get("max_tokens", 512),
            temperature=settings.get("temperature", 0.1),
        )

    from ..llm.client import NullLLMClient

    return NullLLMClient()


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
    # Deterministic hard blocks (LLM cannot override these)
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

    # Check LLM advisory verdict (if enabled)
    llm_settings = _load_llm_settings()
    if llm_settings["enabled"]:
        state_dict: dict[str, Any] = dict(state)  # type: ignore[attr-defined]
        review = state_dict.get("supervisor_review") or {}
        if review.get("decision") == "hold":
            logger.warning("supervisor_llm_hold", reason=review.get("reasons", []))
            return "skip_publish"

    return "publish"


def supervisor_node(state: AgentState) -> dict[str, Any]:
    """Run LLM supervisor review and store verdict in state.

    This runs before the conditional edge and stores the LLM verdict in state
    so that supervisor_should_publish can consult it.
    """
    # Load settings
    llm_settings = _load_llm_settings()

    # If LLM disabled, just return empty (deterministic path)
    if not llm_settings["enabled"] or llm_settings["provider"] == "none":
        return {}

    # Build summary for LLM

    import asyncio

    async def _run_llm_review(state_dict: dict) -> dict:

        summary = await build_supervisor_summary(state_dict)

        client = await create_llm_client(
            enabled=True,
            provider=llm_settings["provider"],
            base_url=llm_settings["base_url"],
            api_key=llm_settings.get("api_key_env"),  # Will be read from env in client
            model=llm_settings["model"],
            timeout_s=llm_settings["timeout_s"],
            max_tokens=512,
            temperature=0.1,
        )

        try:
            async with client:
                verdict = await client.review(summary)
            return {"supervisor_review": verdict.__dict__}
        except Exception as exc:  # noqa: BLE001
            logger.error("llm_review_failed", error=str(exc))
            return {
                "supervisor_review": {
                    "decision": "publish",
                    "confidence": 0.0,
                    "reasons": [f"LLM error: {exc}"],
                    "risks": ["LLM unavailable, deterministic rules applied"],
                    "degraded": True,
                }
            }

    # Run the async LLM call
    try:
        loop = asyncio.get_event_loop()
    except RuntimeError:
        loop = asyncio.new_event_loop()
        asyncio.set_event_loop(loop)

    result = loop.run_until_complete(_run_llm_review(dict(state)))  # type: ignore[arg-type]
    logger.info(
        "llm_supervisor_review", verdict=result.get("supervisor_review", {}).get("decision")
    )
    return result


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
