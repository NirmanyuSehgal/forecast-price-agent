from __future__ import annotations

from typing import Any

import pandas as pd

from ..models import PriceOptimizer
from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import get as store_get
from ..utils.run_store import put as store_put
from ..utils.run_store import to_native

logger = get_logger("optimizer")


def optimizer_node(state: AgentState) -> dict[str, Any]:
    """Optimize prices to maximize expected profit under business constraints.

    Reads the probabilistic forecast (point) and the elasticity estimates from
    the run store, then solves the per-entity constrained profit-maximization
    for each horizon step. Stores the ``PriceResult`` and a serializable
    recommendation summary (with expected profit lift) in state.
    """
    run_id = state.get("run_id", "default")
    forecast = store_get(run_id, "forecast")
    elasticity = store_get(run_id, "elasticity")
    if forecast is None:
        return {
            "errors": ["optimizer: no forecast available"],
            "error_count": state.get("error_count", 0) + 1,
        }
    if elasticity is None:
        return {
            "errors": ["optimizer: no elasticity estimates available"],
            "error_count": state.get("error_count", 0) + 1,
        }

    from ..config_loader import DomainConfig

    dom_cfg = state.get("domain_config") or store_get(
        state.get("run_id", "default"), "domain_config"
    )
    if dom_cfg is None:
        dom_constraints: dict = {}
    elif isinstance(dom_cfg, dict):
        dom_constraints = dom_cfg.get("constraints", {}) or {}
    elif isinstance(dom_cfg, DomainConfig):
        dom_constraints = dom_cfg.constraints or {}
    else:
        dom_constraints = {}
    constraints = state.get("constraints") or dom_constraints
    optimizer = PriceOptimizer(
        cost_pct_of_price=float(constraints.get("cost_pct_of_price", 0.6)),
        price_min_pct=float(constraints.get("price_min_pct_of_base", 0.70)),
        price_max_pct=float(constraints.get("price_max_pct_of_base", 1.30)),
        max_abs_change_pct=float(constraints.get("max_abs_change_pct_per_period", 0.15)),
        margin_floor=float(constraints.get("margin_floor", 0.20)),
    )

    # forecast.point is a DataFrame (entity x timestamp); convert to {entity: [steps]}
    point_df: pd.DataFrame = forecast.point
    forecast_point = {ent: [float(x) for x in point_df.loc[ent].tolist()] for ent in point_df.index}
    forecast_ts = [str(t) for t in forecast.timestamps]

    result = optimizer.optimize(
        forecast_point=forecast_point,
        forecast_ts=forecast_ts,
        elasticity=elasticity.elasticity,
        base_price=elasticity.base_price,
        promo_uplift=elasticity.promo_uplift,
        cross_elasticity=getattr(elasticity, "cross_elasticity", None),
        comp_base_price=getattr(elasticity, "comp_base_price", None),
    )
    lift = result.metadata.get("total_profit_lift_pct", 0.0)
    summary = {
        "entity_ids": result.entity_ids,
        "timestamps": result.timestamps,
        "recommended_price": _stringify(result.recommended_price),
        "expected_profit": _stringify(result.expected_profit),
        "baseline_profit": _stringify(result.baseline_profit),
        "total_profit_lift_pct": lift,
    }
    store_put(run_id, "prices", to_native(summary))

    logger.info("optimization_done", entities=len(result.entity_ids), lift_pct=lift)
    return {
        "prices": to_native(summary),
        "error_count": state.get("error_count", 0),
        "findings": [
            f"Optimized prices for {len(result.entity_ids)} entities over "
            f"{len(forecast_ts)} steps; expected profit lift={lift:.1f}%."
        ],
    }


def _stringify(d: dict) -> dict:
    return {str(k): v for k, v in d.items()}
