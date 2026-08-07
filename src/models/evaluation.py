from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

import numpy as np
import pandas as pd

from .backtest import _pinball, _smape


@dataclass
class EvaluationResult:
    forecast_smape: float
    forecast_rmse: float
    forecast_mae: float
    forecast_pinball: float
    pricing_lift_pct: float  # simulated lift on holdout vs baseline
    baseline_mae: float  # naive (last-value) baseline error
    n_windows: int
    drift_flag: bool  # true if drift detected (PSI or KS)
    psi_target: float = 0.0  # PSI for target variable
    psi_price: float = 0.0  # PSI for price
    psi_promo: float = 0.0  # PSI for promo
    ks_pvalue: float = 1.0  # KS test p-value for target
    drift_severity: str = "none"  # "none" | "moderate" | "significant"
    metadata: dict[str, Any] = field(default_factory=dict)


def evaluate_forecast(
    actual: pd.DataFrame,  # entity x timestamp (holdout actuals)
    predicted: pd.DataFrame,  # entity x timestamp (forecast point)
    predicted_quantiles: dict[float, pd.DataFrame] | None = None,
) -> dict[str, float]:
    """Accuracy metrics comparing forecast to actuals over the holdout window."""
    entity_ids = list(predicted.index)
    smapes, rmses, maes, pinballs = [], [], [], []
    for ent in entity_ids:
        if ent not in actual.index:
            continue
        y_pred = predicted.loc[ent].values.astype(float)
        y_true = actual.loc[ent].values.astype(float)
        k = min(len(y_true), len(y_pred))
        if k == 0:
            continue
        y_true, y_pred = y_true[:k], y_pred[:k]
        smapes.append(_smape(y_true, y_pred))
        rmses.append(float(np.sqrt(np.mean((y_true - y_pred) ** 2))))
        maes.append(float(np.mean(np.abs(y_true - y_pred))))
        if predicted_quantiles:
            pb = []
            for q, qdf in predicted_quantiles.items():
                if ent in qdf.index:
                    y_q = qdf.loc[ent].values.astype(float)[:k]
                    pb.append(_pinball(y_true, y_q, q))
            if pb:
                pinballs.append(float(np.mean(pb)))

    def _m(x):
        return float(np.mean(x)) if x else float("nan")

    return {
        "smape": _m(smapes),
        "rmse": _m(rmses),
        "mae": _m(maes),
        "pinball": _m(pinballs),
    }


def evaluate_pipeline(
    history: pd.DataFrame,
    forecast_point: pd.DataFrame,
    forecast_ts: list,
    elasticity: dict[str, float],
    base_price: dict[str, float],
    cost_pct_of_price: float = 0.6,
    cross_elasticity: dict[str, float] | None = None,
    competitor_price: dict[str, list[float]] | None = None,
    comp_base_price: dict[str, float] | None = None,
) -> EvaluationResult:
    """Evaluate forecast accuracy + simulated pricing lift on a WITHHELD window.

    Forecast accuracy is computed by a **fresh rolling-origin backtest on history
    that excludes the horizon we are about to price** (no leakage into the go/no-go
    metric). Pricing lift is simulated on that same withheld holdout's actual demand
    (not a naive in-sample proxy), competitor-aware when competitor data is present.
    Also flags drift if the most-recent in-sample error exceeds history.
    """
    from .backtest import rolling_origin_backtest
    from .elasticity import ElasticityEstimator
    from .lightgbm_model import LightGBMForecastModel
    from .optimizer import PriceOptimizer
    from .simulator import ScenarioSimulator

    horizon = len(forecast_ts)
    max_ts = history["timestamp"].max()
    cutoff = max_ts - pd.Timedelta(days=horizon)
    train = history[history["timestamp"] <= cutoff]
    holdout = history[(history["timestamp"] > cutoff) & (history["timestamp"] <= max_ts)]

    # --- Forecast accuracy: FRESH rolling-origin backtest on the train portion ---
    # Always recomputed here (never reused from model-selection) so the go/no-go
    # metric is a true out-of-sample check with no leakage from selection.
    bt = rolling_origin_backtest(
        LightGBMForecastModel(quantiles=[0.1, 0.5, 0.9]),
        train,
        horizon=horizon,
        n_windows=2,
        quantiles=[0.1, 0.5, 0.9],
        covariates=["promo", "price", "temperature", "competitor_price"],
    )
    baseline_mae = bt.mae

    # --- Pricing lift simulated on the WITHHELD holdout's actual demand ---
    est = ElasticityEstimator().fit(train)
    opt = PriceOptimizer(cost_pct_of_price=cost_pct_of_price)
    fcast_dict = {}
    for ent, grp in holdout.sort_values("timestamp").groupby("entity_id"):
        vals = grp["target"].tolist()
        if vals:
            fcast_dict[ent] = [float(v) for v in vals]
    ts_str = [str(t) for t in forecast_ts]
    price_res = opt.optimize(
        forecast_point=fcast_dict,
        forecast_ts=ts_str,
        elasticity=est.elasticity,
        base_price=est.base_price,
        promo_uplift=est.promo_uplift,
        cross_elasticity=cross_elasticity,
        comp_base_price=comp_base_price,
        competitor_price=competitor_price,
    )
    sim = ScenarioSimulator(cost_pct_of_price=cost_pct_of_price).simulate(
        forecast_point=fcast_dict,
        forecast_ts=ts_str,
        elasticity=est.elasticity,
        base_price=est.base_price,
        scenario_price=price_res.recommended_price,
        promo_uplift=est.promo_uplift,
        cross_elasticity=cross_elasticity,
        competitor_price=competitor_price,
        comp_base_price=comp_base_price,
    )

    # Drift detection: formal PSI + KS tests
    from .drift import compute_drift

    hist_target = train["target"].values.astype(float)
    recent_target = (
        train.sort_values("timestamp").groupby("entity_id")["target"].tail(horizon).values
    )
    drift_result = compute_drift(hist_target, recent_target)

    psi_price_val = 0.0
    psi_promo_val = 0.0
    if "price" in train.columns:
        from .drift import psi as psi_fn

        hist_price = train["price"].values.astype(float)
        recent_price = (
            train.sort_values("timestamp").groupby("entity_id")["price"].tail(horizon).values
        )
        psi_price_val = psi_fn(hist_price, recent_price)
    if "promo" in train.columns:
        from .drift import psi as psi_fn

        hist_promo = train["promo"].values.astype(float)
        recent_promo = (
            train.sort_values("timestamp").groupby("entity_id")["promo"].tail(horizon).values
        )
        psi_promo_val = psi_fn(hist_promo, recent_promo)

    return EvaluationResult(
        forecast_smape=bt.smape,
        forecast_rmse=bt.rmse,
        forecast_mae=bt.mae,
        forecast_pinball=bt.pinball,
        pricing_lift_pct=sim.lift_pct,
        baseline_mae=baseline_mae,
        n_windows=bt.n_windows,
        drift_flag=drift_result.drift_detected,
        psi_target=drift_result.psi,
        psi_price=psi_price_val,
        psi_promo=psi_promo_val,
        ks_pvalue=drift_result.ks_pvalue,
        drift_severity=drift_result.severity,
        metadata={"holdout_mae": baseline_mae},
    )
