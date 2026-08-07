from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np

from .demand import demand_at


@dataclass
class SimulationResult:
    entity_ids: list[str]
    timestamps: list[str]
    baseline_profit: dict[str, list[float]]
    scenario_profit: dict[str, list[float]]
    scenario_demand: dict[str, list[float]]
    scenario_price: dict[str, list[float]]
    total_baseline_profit: float
    total_scenario_profit: float
    lift_pct: float
    metadata: dict[str, Any] = field(default_factory=dict)


class ScenarioSimulator:
    """Simulate demand/profit under a candidate price path vs the baseline.

    Uses the same demand model as the optimizer:
    D(p) = forecast_base * (p / base_price) ** (-elasticity) + promo_uplift,
    profit(p) = (p - cost) * D(p).
    Compares a scenario price path against the (constant baseline) price.
    """

    def __init__(self, cost_pct_of_price: float = 0.6) -> None:
        self.cost_pct_of_price = cost_pct_of_price

    def simulate(
        self,
        forecast_point: dict,  # entity -> [base demand steps]
        forecast_ts: list[str],
        elasticity: dict[str, float],
        base_price: dict[str, float],
        scenario_price: dict[str, list[float]],
        promo_uplift: dict[str, float] | None = None,
        baseline_price: dict[str, list[float]] | None = None,
        cross_elasticity: dict[str, float] | None = None,
        competitor_price: dict[str, list[float]] | None = None,
        comp_base_price: dict[str, float] | None = None,
    ) -> SimulationResult:
        """Simulate profit under a scenario price path vs baseline.

        Competitor-aware: demand responds to the competitor price path via
        ``cross_elasticity`` (see ``models.demand``). ``competitor_price`` and
        ``comp_base_price`` default to each entity's base price when omitted.
        """
        entity_ids = list(forecast_point.keys())
        horizon = len(forecast_ts)
        base_p = self.cost_pct_of_price

        baseline_profit: dict[str, list[float]] = {}
        scenario_profit: dict[str, list[float]] = {}
        scenario_demand: dict[str, list[float]] = {}
        scenario_price_out: dict[str, list[float]] = {}
        tot_base = 0.0
        tot_scen = 0.0

        for ent in entity_ids:
            fcast = np.asarray(forecast_point[ent], dtype=float)
            eps = elasticity.get(ent, 1.0)
            cross = cross_elasticity.get(ent, 0.0) if cross_elasticity else 0.0
            bp = float(base_price.get(ent, 1.0))
            comp_base = float(comp_base_price.get(ent, bp)) if comp_base_price else bp
            comp_path = (
                list(competitor_price.get(ent, [comp_base] * horizon))
                if competitor_price
                else [comp_base] * horizon
            )
            uplift = promo_uplift.get(ent, 0.0) if promo_uplift else 0.0
            cost = base_p * bp
            bl_prices = [bp] * horizon
            if baseline_price is not None:
                per_ent = baseline_price.get(ent)
                if per_ent is not None:
                    bl_prices = per_ent

            bprof, sprof, sdem, sprice = [], [], [], []
            for s in range(horizon):
                comp = comp_path[min(s, len(comp_path) - 1)]
                # baseline
                d_base = demand_at(
                    base_demand=float(fcast[s]),
                    own_price=bl_prices[s],
                    base_price=bp,
                    comp_price=comp,
                    comp_base_price=comp_base,
                    own_elasticity=eps,
                    cross_elasticity=cross,
                    promo_uplift=uplift,
                )
                bprof.append((bl_prices[s] - cost) * d_base)
                # scenario
                p = float(scenario_price[ent][s])
                d_scen = demand_at(
                    base_demand=float(fcast[s]),
                    own_price=p,
                    base_price=bp,
                    comp_price=comp,
                    comp_base_price=comp_base,
                    own_elasticity=eps,
                    cross_elasticity=cross,
                    promo_uplift=uplift,
                )
                sprof.append((p - cost) * d_scen)
                sdem.append(d_scen)
                sprice.append(p)
            baseline_profit[ent] = bprof
            scenario_profit[ent] = sprof
            scenario_demand[ent] = sdem
            scenario_price_out[ent] = sprice
            tot_base += sum(bprof)
            tot_scen += sum(sprof)

        lift = (tot_scen - tot_base) / tot_base if tot_base else 0.0
        return SimulationResult(
            entity_ids=entity_ids,
            timestamps=forecast_ts,
            baseline_profit=baseline_profit,
            scenario_profit=scenario_profit,
            scenario_demand=scenario_demand,
            scenario_price=scenario_price_out,
            total_baseline_profit=tot_base,
            total_scenario_profit=tot_scen,
            lift_pct=round(lift * 100, 2),
            metadata={},
        )
