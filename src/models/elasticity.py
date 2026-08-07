from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd


@dataclass
class ElasticityResult:
    """Estimated price elasticity + promo effects per entity."""

    entity_ids: list[str]
    elasticity: dict[str, float]  # own-price elasticity (negative = demand falls w/ price)
    promo_uplift: dict[str, float]  # additive demand uplift when promo active
    base_price: dict[str, float]
    r_squared: dict[str, float]
    cross_elasticity: dict[str, float] = field(default_factory=dict)  # competitor response
    comp_base_price: dict[str, float] = field(default_factory=dict)
    method: str = "ols"  # "ols" or "dml"
    metadata: dict[str, Any] = field(default_factory=dict)


class ElasticityEstimatorLegacy:
    """Own-price elasticity + promo uplift (log-log OLS), per entity."""

    def __init__(self, price_col: str = "price", promo_col: str = "promo") -> None:
        self.price_col = price_col
        self.promo_col = promo_col

    def fit(self, df: pd.DataFrame) -> ElasticityResult:
        eps = 1e-6
        entity_ids: list[str] = []
        elasticity: dict[str, float] = {}
        promo_uplift: dict[str, float] = {}
        base_price: dict[str, float] = {}
        r2: dict[str, float] = {}

        for ent, g in df.groupby("entity_id"):
            g = g.dropna(subset=["target", self.price_col])
            if len(g) < 10:
                continue
            log_q = np.log(g["target"].clip(lower=eps))
            log_p = np.log(g[self.price_col].clip(lower=eps))
            promo = g[self.promo_col].values if self.promo_col in g.columns else np.zeros(len(g))
            X = np.column_stack([np.ones(len(g)), log_p, promo])
            try:
                beta, *_ = np.linalg.lstsq(X, log_q, rcond=None)
            except Exception:
                continue
            pred = X @ beta
            ss_res = float(np.sum((log_q - pred) ** 2))
            ss_tot = float(np.sum((log_q - log_q.mean()) ** 2))
            r2_ent = 1 - ss_res / ss_tot if ss_tot > 0 else 0.0

            entity_ids.append(ent)
            elasticity[ent] = float(-beta[1])  # elasticity is -slope in log-log
            promo_uplift[ent] = float(beta[2])
            base_price[ent] = float(g[self.price_col].mean())
            r2[ent] = float(max(r2_ent, 0.0))

        return ElasticityResult(
            entity_ids=entity_ids,
            elasticity=elasticity,
            promo_uplift=promo_uplift,
            base_price=base_price,
            r_squared=r2,
            metadata={"price_col": self.price_col, "promo_col": self.promo_col},
        )


class ElasticityEstimator:
    """Estimate own-price + competitor elasticity and promo uplift from history.

    Supports two methods:

    - ``"dml"`` (default): Double/Debiased Machine Learning via ``econml``.
      Uses cross-fitting and Neyman-orthogonal moments to handle endogenous
      pricing.  Falls back to OLS if econml is unavailable or the fit fails.

    - ``"ols"``: Log-log OLS (legacy). Cheap and explainable but biased when
      prices are endogenous (set by the firm based on demand signals).
    """

    def __init__(
        self,
        price_col: str = "price",
        comp_price_col: str = "competitor_price",
        promo_col: str = "promo",
        method: str = "dml",
        n_splits: int = 5,
        random_state: int = 42,
    ) -> None:
        self.price_col = price_col
        self.comp_price_col = comp_price_col
        self.promo_col = promo_col
        self.method = method
        self.n_splits = n_splits
        self.random_state = random_state

    def fit(self, df: pd.DataFrame) -> ElasticityResult:
        if self.method == "dml":
            return self._fit_dml(df)
        return self._fit_ols(df)

    def _fit_dml(self, df: pd.DataFrame) -> ElasticityResult:
        from .demand_dml import DMLElasticityEstimator

        try:
            dml = DMLElasticityEstimator(
                price_col=self.price_col,
                comp_price_col=self.comp_price_col,
                promo_col=self.promo_col,
                n_splits=self.n_splits,
                random_state=self.random_state,
            )
            spec = dml.fit(df)
        except Exception:
            import logging

            logging.getLogger(__name__).warning("DML fit failed, falling back to OLS")
            return self._fit_ols(df)

        return ElasticityResult(
            entity_ids=spec.entity_ids,
            elasticity=spec.own_elasticity,
            promo_uplift=spec.promo_uplift,
            base_price=spec.base_price,
            r_squared=spec.r_squared,
            cross_elasticity=spec.cross_elasticity,
            comp_base_price=spec.comp_base_price,
            method="dml",
            metadata=spec.metadata,
        )

    def _fit_ols(self, df: pd.DataFrame) -> ElasticityResult:
        own_est = ElasticityEstimatorLegacy(price_col=self.price_col, promo_col=self.promo_col).fit(
            df
        )
        cross: dict[str, float] = {}
        comp_base: dict[str, float] = {}
        if self.comp_price_col in df.columns:
            from .demand import DemandEstimator

            spec = DemandEstimator(
                price_col=self.price_col,
                comp_price_col=self.comp_price_col,
                promo_col=self.promo_col,
            ).fit(df)
            cross = spec.cross_elasticity
            comp_base = spec.comp_base_price

        return ElasticityResult(
            entity_ids=own_est.entity_ids,
            elasticity=own_est.elasticity,
            promo_uplift=own_est.promo_uplift,
            base_price=own_est.base_price,
            r_squared=own_est.r_squared,
            cross_elasticity=cross,
            comp_base_price=comp_base,
            metadata={
                "method": "ols",
                "price_col": self.price_col,
                "comp_price_col": self.comp_price_col,
                "has_competitor": self.comp_price_col in df.columns,
            },
        )
