from __future__ import annotations

from typing import Any

import pandas as pd

from ..models import evaluate_pipeline
from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import get as store_get
from ..utils.run_store import put as store_put
from ..utils.run_store import to_native

logger = get_logger("evaluation")


def evaluation_node(state: AgentState) -> dict[str, Any]:
    """Backtest the forecast + pricing policy and flag drift.

    Uses a rolling-origin split on raw history to compute forecast accuracy
    (SMAPE/RMSE/MAE/pinball) vs a naive baseline, simulate the optimized
    pricing lift on the holdout, and flag distribution drift. Stores an
    EvaluationResult and returns a serializable summary used by the supervisor
    to decide whether prices are safe to publish.
    """
    run_id = state.get("run_id", "default")
    raw = store_get(run_id, "raw_data")
    forecast = store_get(run_id, "forecast")
    elasticity_res = store_get(run_id, "elasticity")
    if raw is None or forecast is None:
        return {
            "errors": ["evaluation: raw history and forecast required"],
            "error_count": state.get("error_count", 0) + 1,
        }

    from ..config_loader import DomainConfig

    dom_cfg = state.get("domain_config") or store_get(
        state.get("run_id", "default"), "domain_config"
    )
    if dom_cfg is None:
        constraints: dict = {}
    elif isinstance(dom_cfg, dict):
        constraints = dom_cfg.get("constraints", {}) or {}
    elif isinstance(dom_cfg, DomainConfig):
        constraints = dom_cfg.constraints or {}
    else:
        constraints = {}
    constraints = state.get("constraints") or constraints
    cost_pct = float(constraints.get("cost_pct_of_price", 0.6))

    point_df: pd.DataFrame = forecast.point
    forecast_ts = [pd.Timestamp(t) for t in forecast.timestamps]

    cross = getattr(elasticity_res, "cross_elasticity", None) if elasticity_res else None
    comp_base = getattr(elasticity_res, "comp_base_price", None) if elasticity_res else None
    try:
        result = evaluate_pipeline(
            history=raw,
            forecast_point=point_df,
            forecast_ts=forecast_ts,
            elasticity={},  # re-estimated internally on train split
            base_price={},
            cost_pct_of_price=cost_pct,
            cross_elasticity=cross,
            comp_base_price=comp_base,
        )
    except Exception as exc:  # noqa: BLE001 - evaluation must not abort the pipeline
        logger.error("evaluation_failed", error=str(exc))
        return {
            "errors": [f"evaluation: {exc}"],
            "error_count": state.get("error_count", 0) + 1,
        }

    summary = {
        "forecast_smape": round(result.forecast_smape, 2),
        "forecast_rmse": round(result.forecast_rmse, 2),
        "forecast_mae": round(result.forecast_mae, 2),
        "forecast_pinball": round(result.forecast_pinball, 2),
        "pricing_lift_pct": result.pricing_lift_pct,
        "baseline_mae": round(result.baseline_mae, 2),
        "drift_flag": result.drift_flag,
        "drift_severity": result.drift_severity,
        "psi_target": round(result.psi_target, 4),
        "psi_price": round(result.psi_price, 4),
        "psi_promo": round(result.psi_promo, 4),
        "ks_pvalue": round(result.ks_pvalue, 4),
        "n_windows": result.n_windows,
    }
    store_put(run_id, "evaluation", to_native(summary))
    logger.info(
        "evaluation_done",
        smape=summary["forecast_smape"],
        drift=summary["drift_flag"],
        severity=summary["drift_severity"],
    )
    return {
        "evaluation": to_native(summary),
        "error_count": state.get("error_count", 0),
        "findings": [
            f"Evaluation: SMAPE={summary['forecast_smape']:.1f}%, "
            f"pricing lift={summary['pricing_lift_pct']:.1f}%, "
            f"drift={summary['drift_flag']} (severity={summary['drift_severity']})."
        ],
    }
