from __future__ import annotations

from typing import Any

import pandas as pd

from ..models import ScenarioSimulator
from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import get as store_get
from ..utils.run_store import put as store_put
from ..utils.run_store import to_native

logger = get_logger("simulation")


def simulation_node(state: AgentState) -> dict[str, Any]:
    """What-if simulation: compare a candidate price path vs baseline/profit.

    Reads forecast + elasticity from the run store. The candidate path defaults
    to the optimizer's recommended prices; an override may be supplied via
    ``state["scenario_price"]`` (entity -> [prices]). Produces a SimulationResult
    (stored) and a serializable summary with the lift vs baseline.
    """
    run_id = state.get("run_id", "default")
    forecast = store_get(run_id, "forecast")
    elasticity = store_get(run_id, "elasticity")
    if forecast is None or elasticity is None:
        return {
            "errors": ["simulation: forecast and elasticity required"],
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
    forecast_point = {ent: [float(x) for x in point_df.loc[ent].tolist()] for ent in point_df.index}
    forecast_ts = [str(t) for t in forecast.timestamps]

    scenario_price = state.get("scenario_price")
    if scenario_price is None:
        prices = state.get("prices") or store_get(run_id, "prices")
        if isinstance(prices, dict):
            scenario_price = prices.get("recommended_price")
        else:
            scenario_price = getattr(prices, "recommended_price", None)
    if scenario_price is None:
        return {
            "errors": ["simulation: no candidate price path available"],
            "error_count": state.get("error_count", 0) + 1,
        }

    sim = ScenarioSimulator(cost_pct_of_price=cost_pct).simulate(
        forecast_point=forecast_point,
        forecast_ts=forecast_ts,
        elasticity=elasticity.elasticity,
        base_price=elasticity.base_price,
        scenario_price=scenario_price,
        promo_uplift=elasticity.promo_uplift,
    )
    store_put(run_id, "simulation", sim)

    summary = {
        "entity_ids": sim.entity_ids,
        "timestamps": sim.timestamps,
        "scenario_price": sim.scenario_price,
        "scenario_demand": sim.scenario_demand,
        "total_baseline_profit": round(sim.total_baseline_profit, 2),
        "total_scenario_profit": round(sim.total_scenario_profit, 2),
        "lift_pct": sim.lift_pct,
    }
    logger.info("simulation_done", lift_pct=sim.lift_pct)
    return {
        "simulation": to_native(summary),
        "error_count": state.get("error_count", 0),
        "findings": [
            f"What-if simulation: expected profit lift vs baseline = {sim.lift_pct:.1f}%."
        ],
    }
