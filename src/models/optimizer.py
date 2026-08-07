from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

# ruff: noqa: B023  (see note: per-entity closures run synchronously)
import numpy as np
from scipy.optimize import minimize

from .demand import demand_at


@dataclass
class PriceResult:
    entity_ids: list[str]
    timestamps: list[str]
    recommended_price: dict[str, list[float]]  # entity_id -> price per horizon step
    expected_demand: dict[str, list[float]]
    expected_profit: dict[str, list[float]]
    baseline_price: dict[str, list[float]]
    baseline_profit: dict[str, list[float]]
    metadata: dict[str, Any] = field(default_factory=dict)


class PriceOptimizer:
    """Optimize price to maximize expected profit under business constraints.

    Demand model per entity/step (competitor-aware, see ``models.demand``):
        D(p, p_c) = forecast_base * (p/base)^(-own_eps)
                                * (p_c/comp_base)^(cross_eps) + promo_uplift
    Profit(p) = (p - cost) * D(p, p_c). Solved per horizon step (or jointly
    with a max-change constraint) via SciPy SLSQP subject to:
      - price in [price_min, price_max]
      - |p_t - p_{t-1}| <= max_abs_change * base_price
      - margin (p - cost)/p >= margin_floor
    Competitor price is treated as an exogenous scenario input (``competitor_price``);
    pass a competitor-reaction function via ``competitor_reaction`` to endogenize it.
    """

    def __init__(
        self,
        cost_pct_of_price: float = 0.6,
        price_min_pct: float = 0.70,
        price_max_pct: float = 1.30,
        max_abs_change_pct: float = 0.15,
        margin_floor: float = 0.20,
        joint: bool = True,
    ) -> None:
        self.cost_pct_of_price = cost_pct_of_price
        self.price_min_pct = price_min_pct
        self.price_max_pct = price_max_pct
        self.max_abs_change_pct = max_abs_change_pct
        self.margin_floor = margin_floor
        self.joint = joint

    def optimize(
        self,
        forecast_point: dict,  # entity_id -> list[float] (base demand per step)
        forecast_ts: list[str],
        elasticity: dict[str, float],
        base_price: dict[str, float],
        promo_uplift: dict[str, float] | None = None,
        cross_elasticity: dict[str, float] | None = None,
        competitor_price: dict[str, list[float]] | None = None,
        comp_base_price: dict[str, float] | None = None,
        competitor_reaction: Any | None = None,
    ) -> PriceResult:
        """Compute profit-maximizing prices.

        ``competitor_price`` is the exogenous competitor price path per entity
        (defaults to each entity's ``comp_base_price``). ``competitor_reaction``,
        if given, is ``callable(our_price_path: list[float], ent: str) -> list[float]``
        returning the competitor's *response* path, enabling best-response pricing.
        """
        entity_ids = list(forecast_point.keys())
        horizon = len(forecast_ts)
        rec_price: dict[str, list[float]] = {}
        exp_demand: dict[str, list[float]] = {}
        exp_profit: dict[str, list[float]] = {}
        base_price_out: dict[str, list[float]] = {}
        base_profit_out: dict[str, list[float]] = {}

        for ent in entity_ids:
            base = float(base_price.get(ent, 1.0))
            eps = elasticity.get(ent, 1.0)
            cross = cross_elasticity.get(ent, 0.0) if cross_elasticity else 0.0
            uplift = promo_uplift.get(ent, 0.0) if promo_uplift else 0.0
            fcast = np.asarray(forecast_point[ent], dtype=float)
            cost = self.cost_pct_of_price * base
            pmin = self.price_min_pct * base
            pmax = self.price_max_pct * base
            pmax_change = self.max_abs_change_pct * base
            comp_base = float(comp_base_price.get(ent, base)) if comp_base_price else base
            comp_path = (
                list(competitor_price.get(ent, [comp_base] * horizon))
                if competitor_price
                else [comp_base] * horizon
            )

            def profit(
                p: float,
                step: int,
                comp: float,
                _fcast=fcast,
                _base=base,
                _comp_base=comp_base,
                _eps=eps,
                _cross=cross,
                _uplift=uplift,
                _cost=cost,
            ) -> float:
                d = demand_at(
                    base_demand=float(_fcast[step]),
                    own_price=p,
                    base_price=_base,
                    comp_price=comp,
                    comp_base_price=_comp_base,
                    own_elasticity=_eps,
                    cross_elasticity=_cross,
                    promo_uplift=_uplift,
                )
                return (p - _cost) * d

            # baseline using base price (competitor held at its path)
            base_p = [base] * horizon
            base_profit = [
                profit(base, s, comp_path[min(s, len(comp_path) - 1)]) for s in range(horizon)
            ]

            def solve(react_fn):
                prev = base
                if not self.joint:
                    best_p, best_pr = [], []
                    for s in range(horizon):
                        lo = max(pmin, prev - pmax_change, cost / (1 - self.margin_floor))
                        hi = min(pmax, prev + pmax_change)
                        x0 = np.clip(base, lo, hi)

                        def neg(p, _s=s, _rf=react_fn):
                            pc = (
                                _rf(float(p[0]), _s)
                                if _rf
                                else comp_path[min(_s, len(comp_path) - 1)]
                            )
                            return -profit(float(p[0]), _s, pc)

                        res = minimize(neg, [x0], bounds=[(lo, hi)], method="L-BFGS-B")
                        p_opt = float(np.clip(res.x[0], lo, hi))
                        best_p.append(p_opt)
                        best_pr.append(profit(p_opt, s, comp_path[min(s, len(comp_path) - 1)]))
                        prev = p_opt
                    return best_p, best_pr
                prev = base
                lo0 = max(pmin, prev - pmax_change, cost / (1 - self.margin_floor))
                hi0 = min(pmax, prev + pmax_change)
                x0 = [np.clip(base, lo0, hi0)] * horizon
                bounds = [
                    (
                        max(
                            pmin,
                            (x0[max(i - 1, 0)] if i > 0 else base) - pmax_change,
                            cost / (1 - self.margin_floor),
                        ),
                        min(pmax, (x0[max(i - 1, 0)] if i > 0 else base) + pmax_change),
                    )
                    for i in range(horizon)
                ]

                def neg_total(p_arr, _rf=react_fn):
                    tot = 0.0
                    for s in range(horizon):
                        pc = (
                            _rf(float(p_arr[s]), s)
                            if _rf
                            else comp_path[min(s, len(comp_path) - 1)]
                        )
                        tot -= profit(float(p_arr[s]), s, pc)
                    return tot

                res = minimize(neg_total, x0, bounds=bounds, method="SLSQP")
                best_p = [
                    float(np.clip(res.x[s], bounds[s][0], bounds[s][1])) for s in range(horizon)
                ]
                best_pr = [
                    profit(best_p[s], s, comp_path[min(s, len(comp_path) - 1)])
                    for s in range(horizon)
                ]
                return best_p, best_pr

            best_p, best_pr = solve(competitor_reaction)

            rec_price[ent] = best_p
            exp_profit[ent] = best_pr
            exp_demand[ent] = [
                demand_at(
                    base_demand=float(fcast[s]),
                    own_price=best_p[s],
                    base_price=base,
                    comp_price=comp_path[min(s, len(comp_path) - 1)],
                    comp_base_price=comp_base,
                    own_elasticity=eps,
                    cross_elasticity=cross,
                    promo_uplift=uplift,
                )
                for s in range(horizon)
            ]
            base_price_out[ent] = base_p
            base_profit_out[ent] = base_profit

        total_base = sum(sum(v) for v in base_profit_out.values())
        total_opt = sum(sum(v) for v in exp_profit.values())
        lift = (total_opt - total_base) / total_base if total_base else 0.0

        return PriceResult(
            entity_ids=entity_ids,
            timestamps=forecast_ts,
            recommended_price=rec_price,
            expected_demand=exp_demand,
            expected_profit=exp_profit,
            baseline_price=base_price_out,
            baseline_profit=base_profit_out,
            metadata={"total_profit_lift_pct": round(lift * 100, 2)},
        )
