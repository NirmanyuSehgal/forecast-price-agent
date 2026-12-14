from __future__ import annotations

from typing import Any

from .client import create_llm_client


async def build_supervisor_summary(state: dict) -> dict[str, Any]:
    """Build a compact, aggregate-only summary for LLM review.

    Only includes aggregate metrics; no raw customer/entity-level data.
    """
    quality = state.get("quality_report") or {}
    prices = state.get("prices") or {}
    evaluation = state.get("evaluation") or {}
    elasticity = state.get("elasticity") or {}
    forecasting = state.get("forecasting") or {}

    return {
        "run_id": state.get("run_id", "unknown"),
        "entity_count": len(state.get("entity_ids", [])) if state.get("entity_ids") else "unknown",
        "horizon": state.get("horizon", "unknown"),
        "quality_passed": quality.get("passed", False),
        "drift_severity": evaluation.get("drift_severity", "none"),
        "profit_lift_pct": float(prices.get("total_profit_lift_pct", 0.0) or 0.0),
        "forecast_smape": forecasting.get("smape", 0.0),
        "elasticity": (
            elasticity.get("elasticity", {}) if isinstance(elasticity, dict) else "unknown"
        ),
        "has_competitor": bool(state.get("competitor_ids")),
        "constraints": state.get("constraints", {}),
    }


async def review_with_llm(
    state: dict,
    enabled: bool,
    provider: str,
    base_url: str,
    api_key: str | None,
    model: str,
    timeout_s: float,
    max_tokens: int,
    temperature: float,
) -> dict:
    """Run LLM review and update state with the verdict."""

    summary = await build_supervisor_summary(state)

    client = await create_llm_client(
        enabled=enabled,
        provider=provider,
        base_url=base_url,
        api_key=None,
        model="llama3.2:3b",
        timeout_s=30.0,
        max_tokens=512,
        temperature=0.1,
    )

    try:
        verdict = await client.review(summary)
        return {"supervisor_review": verdict.__dict__}
    except Exception as exc:  # noqa: BLE001
        # Fallback to deterministic-only on any error
        return {
            "supervisor_review": {
                "decision": "publish",
                "confidence": 0.0,
                "reasons": [f"LLM error: {exc}"],
                "risks": ["LLM unavailable, deterministic rules applied"],
                "degraded": True,
            }
        }
