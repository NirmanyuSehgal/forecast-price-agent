from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd


@dataclass
class DemandModelSpec:
    """Estimated demand-response parameters per entity.

    Demand model (multiplicative log-log with competitor effect):
        D(p, p_c) = base * (p / base_price) ** (-eps_own)
                          * (p_c / comp_base_price) ** (eps_cross)
                          + promo_uplift
    where eps_cross > 0 means competitor price up -> our demand up.
    """

    entity_ids: list[str]
    own_elasticity: dict[str, float]  # negative = demand falls as own price rises
    cross_elasticity: dict[str, float]  # response to competitor price
    base_price: dict[str, float]
    comp_base_price: dict[str, float]
    promo_uplift: dict[str, float]
    r_squared: dict[str, float]
    metadata: dict[str, Any] = field(default_factory=dict)


class DemandEstimator:
    """Estimate own- and cross-price elasticity from historical data.

    Fits, per entity, a log-log model:
        log D = b0 + b_own * log(p) + b_cross * log(p_comp) + b_promo * promo
    so own_elasticity = -b_own, cross_elasticity = b_cross.
    Falls back to 0.0 cross-elasticity (competitor-unaware) when the
    competitor_price column is absent, so existing pipelines keep working.
    """

    def __init__(
        self,
        price_col: str = "price",
        comp_price_col: str = "competitor_price",
        promo_col: str = "promo",
    ) -> None:
        self.price_col = price_col
        self.comp_price_col = comp_price_col
        self.promo_col = promo_col

    def fit(self, df: pd.DataFrame) -> DemandModelSpec:
        eps = 1e-6
        entity_ids: list[str] = []
        own: dict[str, float] = {}
        cross: dict[str, float] = {}
        base_price: dict[str, float] = {}
        comp_base: dict[str, float] = {}
        promo_uplift: dict[str, float] = {}
        r2: dict[str, float] = {}

        has_comp = self.comp_price_col in df.columns
        has_promo = self.promo_col in df.columns

        for ent, g in df.groupby("entity_id"):
            g = g.dropna(subset=["target", self.price_col])
            if has_comp:
                g = g.dropna(subset=[self.comp_price_col])
            if len(g) < 10:
                continue
            log_q = np.log(g["target"].clip(lower=eps))
            cols = [np.ones(len(g)), np.log(g[self.price_col].clip(lower=eps))]
            if has_comp:
                cols.append(np.log(g[self.comp_price_col].clip(lower=eps)))
            if has_promo:
                cols.append(g[self.promo_col].values.astype(float))
            X = np.column_stack(cols)
            try:
                beta, *_ = np.linalg.lstsq(X, log_q, rcond=None)
            except Exception:
                continue
            pred = X @ beta
            ss_res = float(np.sum((log_q - pred) ** 2))
            ss_tot = float(np.sum((log_q - log_q.mean()) ** 2))
            r2_ent = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0

            entity_ids.append(ent)
            own[ent] = float(-beta[1])
            cross[ent] = float(beta[2]) if has_comp else 0.0
            base_price[ent] = float(g[self.price_col].mean())
            comp_base[ent] = (
                float(g[self.comp_price_col].mean())
                if has_comp
                else float(g[self.price_col].mean())
            )
            promo_uplift[ent] = float(beta[-1]) if has_promo else 0.0
            r2[ent] = float(max(r2_ent, 0.0))

        return DemandModelSpec(
            entity_ids=entity_ids,
            own_elasticity=own,
            cross_elasticity=cross,
            base_price=base_price,
            comp_base_price=comp_base,
            promo_uplift=promo_uplift,
            r_squared=r2,
            metadata={
                "price_col": self.price_col,
                "comp_price_col": self.comp_price_col,
                "has_competitor": has_comp,
            },
        )


def demand_at(
    base_demand: float,
    own_price: float,
    base_price: float,
    comp_price: float,
    comp_base_price: float,
    own_elasticity: float,
    cross_elasticity: float,
    promo_uplift: float = 0.0,
) -> float:
    """Multiplicative log-log demand at a given own/competitor price."""
    own_term = (own_price / base_price) ** (-own_elasticity) if base_price > 0 else 1.0
    comp_term = (comp_price / comp_base_price) ** cross_elasticity if comp_base_price > 0 else 1.0
    return max(base_demand * own_term * comp_term + promo_uplift, 0.0)
