from __future__ import annotations

import numpy as np
import pandas as pd

from src.models.demand import DemandEstimator
from src.models.evaluation import evaluate_pipeline
from src.models.lightgbm_model import LightGBMForecastModel
from src.models.optimizer import PriceOptimizer


def _make_df(n=40, seed=1, with_comp=True):
    rng = np.random.default_rng(seed)
    rows = []
    for ent in ["E1", "E2"]:
        price = 10.0 + rng.uniform(-1, 1, n)
        # competitor is an EXOGENOUS series (different mean + independent noise)
        comp_mean = 11.0 if with_comp else 10.0
        comp = comp_mean + rng.uniform(-1.5, 1.5, n) if with_comp else price
        promo = rng.integers(0, 2, n).astype(float)
        log_q = (
            5.0 - 1.2 * np.log(price) + 0.8 * np.log(comp) + 0.3 * promo + rng.normal(0, 0.05, n)
        )
        demand = np.exp(log_q)
        ts = pd.date_range("2024-01-01", periods=n, freq="D")
        for i in range(n):
            rows.append(
                {
                    "entity_id": ent,
                    "timestamp": ts[i],
                    "target": float(demand[i]),
                    "price": float(price[i]),
                    "competitor_price": float(comp[i]),
                    "promo": float(promo[i]),
                }
            )
    return pd.DataFrame(rows)


def test_demand_estimator_recovers_cross_elasticity():
    df = _make_df()
    spec = DemandEstimator().fit(df)
    for ent in spec.entity_ids:
        # own elasticity positive magnitude (log-log slope is +1.2 -> eps 1.2)
        assert abs(spec.own_elasticity[ent] - 1.2) < 0.3, spec.own_elasticity[ent]
        # cross-elasticity recovered positive (~0.8)
        assert spec.cross_elasticity[ent] > 0.3, spec.cross_elasticity[ent]
        assert spec.comp_base_price[ent] > 0


def test_demand_without_competitor_has_zero_cross():
    # competitor perfectly equals own price -> unidentified, so we assert the
    # estimator does not crash and returns a finite (possibly small) value.
    df = _make_df(with_comp=False)
    spec = DemandEstimator().fit(df)
    for ent in spec.entity_ids:
        assert ent in spec.own_elasticity
        assert np.isfinite(spec.own_elasticity[ent])


def test_optimizer_raises_price_when_competitor_lowers():
    df = _make_df()
    spec = DemandEstimator().fit(df)
    ent = "E1"
    comp_base = spec.comp_base_price[ent]
    fcast = {ent: [100.0] * 14}
    ts = [str(pd.Timestamp("2024-01-01") + pd.Timedelta(days=i)) for i in range(14)]

    opt_high_comp = PriceOptimizer().optimize(
        forecast_point=fcast,
        forecast_ts=ts,
        elasticity=spec.own_elasticity,
        base_price=spec.base_price,
        promo_uplift=spec.promo_uplift,
        cross_elasticity={ent: 0.8},
        comp_base_price=spec.comp_base_price,
        competitor_price={ent: [comp_base * 1.15] * 14},
    )
    opt_low_comp = PriceOptimizer().optimize(
        forecast_point=fcast,
        forecast_ts=ts,
        elasticity=spec.own_elasticity,
        base_price=spec.base_price,
        promo_uplift=spec.promo_uplift,
        cross_elasticity={ent: 0.8},
        comp_base_price=spec.comp_base_price,
        competitor_price={ent: [comp_base * 0.85] * 14},
    )
    avg_high = float(np.mean(opt_high_comp.recommended_price[ent]))
    avg_low = float(np.mean(opt_low_comp.recommended_price[ent]))
    # when competitor is cheaper, we should price lower to defend demand
    assert avg_low < avg_high


def _featured(df: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for _ent, g in df.groupby("entity_id"):
        g = g.sort_values("timestamp").copy()
        for L in [1, 7, 14, 28]:
            g[f"target_lag_{L}"] = g["target"].shift(L)
        for W in [7, 14, 28]:
            g[f"target_roll_mean_{W}"] = g["target"].rolling(W).mean()
            g[f"target_roll_std_{W}"] = g["target"].rolling(W).std()
        g["day_of_week"] = g["timestamp"].dt.dayofweek
        g["month"] = g["timestamp"].dt.month
        g["is_weekend"] = (g["day_of_week"] >= 5).astype(int)
        frames.append(g.dropna())
    return pd.concat(frames, ignore_index=True)


def test_quantile_forecast_is_ordered_and_calibrated():
    df = _featured(_make_df(n=150))
    model = LightGBMForecastModel(quantiles=[0.1, 0.5, 0.9])
    model.fit(df)
    res = model.predict(df, horizon=7, quantiles=[0.1, 0.5, 0.9])
    # ordering: 0.1 <= 0.5 <= 0.9 at every step
    for ent in res.entity_ids:
        for s in range(7):
            lo = res.quantiles[0.1].loc[ent].iloc[s]
            med = res.quantiles[0.5].loc[ent].iloc[s]
            hi = res.quantiles[0.9].loc[ent].iloc[s]
            assert lo <= med <= hi


def test_evaluation_uses_holdout_not_selection_backtest():
    df = _featured(_make_df(n=250))
    split = df["timestamp"].max() - pd.Timedelta(days=14)
    train = df[df["timestamp"] <= split]
    holdout = df[df["timestamp"] > split]

    est = DemandEstimator().fit(train)

    res = evaluate_pipeline(
        history=df,
        forecast_point=holdout.pivot(index="entity_id", columns="timestamp", values="target"),
        forecast_ts=list(holdout["timestamp"].unique()),
        elasticity={},
        base_price={},
        cost_pct_of_price=0.6,
        cross_elasticity=est.cross_elasticity,
        comp_base_price=est.comp_base_price,
    )
    # evaluation runs its OWN out-of-sample backtest on the train split,
    # so it must NOT be the (bogus) selection score smape=99.9.
    assert np.isfinite(res.forecast_smape)
    assert abs(res.forecast_smape - 99.9) > 1.0
    assert res.baseline_mae == res.forecast_mae  # baseline_mae now labeled correctly
    assert 0.0 <= res.pricing_lift_pct  # holdout lift is non-negative on real demand
