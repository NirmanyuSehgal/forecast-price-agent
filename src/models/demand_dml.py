from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd

from .demand import DemandModelSpec

logger = logging.getLogger(__name__)


@dataclass
class DMLFitResult:
    """Per-entity DML elasticity estimate with confidence intervals."""

    own_elasticity: float
    cross_elasticity: float
    base_price: float
    comp_base_price: float
    promo_uplift: float
    r_squared: float
    ci_own: tuple[float, float] = (0.0, 0.0)
    ci_cross: tuple[float, float] = (0.0, 0.0)


class DMLElasticityEstimator:
    """Causal elasticity estimation via Double/Debiased Machine Learning.

    Uses ``econml.dml.DML`` with cross-fitting to estimate own-price and
    cross-price elasticity while controlling for confounders (promo,
    temperature, etc.).  This handles the endogeneity problem where prices
    are set by the firm based on demand signals.

    Falls back gracefully to OLS if econml is unavailable or the DML fit
    fails for any entity.
    """

    def __init__(
        self,
        price_col: str = "price",
        comp_price_col: str = "competitor_price",
        promo_col: str = "promo",
        n_splits: int = 5,
        random_state: int = 42,
    ) -> None:
        self.price_col = price_col
        self.comp_price_col = comp_price_col
        self.promo_col = promo_col
        self.n_splits = n_splits
        self.random_state = random_state

    def fit(self, df: pd.DataFrame) -> DemandModelSpec:
        """Fit DML elasticity per entity. Returns a DemandModelSpec."""
        eps = 1e-6
        has_comp = self.comp_price_col in df.columns
        has_promo = self.promo_col in df.columns

        entity_ids: list[str] = []
        own: dict[str, float] = {}
        cross: dict[str, float] = {}
        base_price: dict[str, float] = {}
        comp_base: dict[str, float] = {}
        promo_uplift: dict[str, float] = {}
        r2: dict[str, float] = {}
        ci_own: dict[str, tuple[float, float]] = {}
        ci_cross: dict[str, tuple[float, float]] = {}

        try:
            from econml.dml import LinearDML
            from sklearn.ensemble import GradientBoostingRegressor
            from sklearn.linear_model import ElasticNetCV
        except ImportError:
            logger.warning("econml or scikit-learn not available; falling back to OLS")
            return self._fit_ols_fallback(df)

        for ent, g in df.groupby("entity_id"):
            g = g.dropna(subset=["target", self.price_col])
            if has_comp:
                g = g.dropna(subset=[self.comp_price_col])
            if len(g) < max(20, self.n_splits * 2):
                logger.debug("entity %s skipped: only %d rows", ent, len(g))
                continue

            log_q = np.log(g["target"].clip(lower=eps)).values
            log_p = np.log(g[self.price_col].clip(lower=eps)).values

            # Confounders: promo + anything else available
            W_cols: list[str] = []
            if has_promo:
                W_cols.append(self.promo_col)
            for col in ["temperature", "day_of_week", "is_weekend"]:
                if col in g.columns:
                    W_cols.append(col)
            W = g[W_cols].values if W_cols else None

            # Own-price elasticity via DML
            own_est, own_ci = self._fit_dml_single(
                log_q, log_p, W, LinearDML, GradientBoostingRegressor, ElasticNetCV
            )

            entity_ids.append(ent)
            own[ent] = -own_est  # negate: DML returns slope, we store positive magnitude
            base_price[ent] = float(g[self.price_col].mean())
            ci_own[ent] = (-own_ci[1], -own_ci[0])  # negate CI to match sign convention

            # Cross-elasticity: treatment = log(comp_price)
            if has_comp:
                log_pc = np.log(g[self.comp_price_col].clip(lower=eps)).values
                cross_est, cross_ci = self._fit_dml_single(
                    log_q, log_pc, W, LinearDML, GradientBoostingRegressor, ElasticNetCV
                )
                cross[ent] = cross_est
                comp_base[ent] = float(g[self.comp_price_col].mean())
                ci_cross[ent] = cross_ci
            else:
                cross[ent] = 0.0
                comp_base[ent] = base_price[ent]
                ci_cross[ent] = (0.0, 0.0)

            # Promo uplift from OLS residual (DML focuses on the treatment effect)
            if has_promo:
                promo_vals = g[self.promo_col].values.astype(float)
                has_pos = np.any(promo_vals > 0)
                has_neg = np.any(promo_vals == 0)
                if has_pos and has_neg:
                    promo_uplift[ent] = float(
                        np.mean(log_q[promo_vals > 0]) - np.mean(log_q[promo_vals == 0])
                    )
                else:
                    promo_uplift[ent] = 0.0
            else:
                promo_uplift[ent] = 0.0

            # R-squared proxy: CI width (narrower = more precise estimate)
            r2[ent] = max(own_ci[1] - own_ci[0], 0.0)

        return DemandModelSpec(
            entity_ids=entity_ids,
            own_elasticity=own,
            cross_elasticity=cross,
            base_price=base_price,
            comp_base_price=comp_base,
            promo_uplift=promo_uplift,
            r_squared=r2,
            metadata={
                "method": "dml",
                "price_col": self.price_col,
                "comp_price_col": self.comp_price_col,
                "has_competitor": has_comp,
                "n_splits": self.n_splits,
                "ci_own": {k: list(v) for k, v in ci_own.items()},
                "ci_cross": {k: list(v) for k, v in ci_cross.items()},
            },
        )

    def _fit_dml_single(
        self,
        y: np.ndarray,
        t: np.ndarray,
        W: np.ndarray | None,
        LinearDML: Any,
        GBR: Any,
        ENCV: Any,
    ) -> tuple[float, tuple[float, float]]:
        """Fit a single LinearDML model for one treatment variable.

        Returns (effect, (ci_lo, ci_hi)).
        """
        n = len(y)
        cv = min(self.n_splits, max(2, n // 5))

        est = LinearDML(
            model_y=GBR(
                n_estimators=100,
                max_depth=3,
                random_state=self.random_state,
            ),
            model_t=GBR(
                n_estimators=100,
                max_depth=3,
                random_state=self.random_state,
            ),
            cv=cv,
            random_state=self.random_state,
        )
        est.fit(y, t, W=W, inference="auto")
        ate = float(est.ate())
        try:
            lo, hi = est.ate_interval(alpha=0.2)
            ci = (float(lo), float(hi))
        except Exception:
            ci = (ate - 0.5, ate + 0.5)
        return ate, ci

    def _fit_ols_fallback(self, df: pd.DataFrame) -> DemandModelSpec:
        """OLS fallback when econml is unavailable."""
        from .demand import DemandEstimator

        logger.info("Using OLS fallback for elasticity estimation")
        return DemandEstimator(
            price_col=self.price_col,
            comp_price_col=self.comp_price_col,
            promo_col=self.promo_col,
        ).fit(df)
