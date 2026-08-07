from __future__ import annotations

import numpy as np
import pandas as pd

from src.models import LightGBMForecastModel, rolling_origin_backtest
from src.utils.run_store import clear, put


def _make_history(n_entities: int = 3, days: int = 120, seed: int = 7) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    dates = pd.date_range("2024-01-01", periods=days, freq="D")
    for e in range(n_entities):
        base = 100 + rng.uniform(-20, 20)
        for i, d in enumerate(dates):
            target = base + 10 * np.sin(2 * np.pi * i / 7) + rng.normal(0, 3)
            rows.append(
                {
                    "entity_id": f"E{e:03d}",
                    "timestamp": d,
                    "target": float(max(target, 1.0)),
                    "promo": float(rng.integers(0, 2)),
                    "price": float(rng.uniform(8, 12)),
                }
            )
    return pd.DataFrame(rows)


def _featured(hist: pd.DataFrame) -> pd.DataFrame:
    frames = []
    for _ent, g in hist.groupby("entity_id"):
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


def test_lightgbm_backtest_runs_and_scores():
    hist = _featured(_make_history())
    model = LightGBMForecastModel(quantiles=[0.1, 0.5, 0.9])
    score = rolling_origin_backtest(model, hist, horizon=14, n_windows=2, quantiles=[0.1, 0.5, 0.9])
    assert score.n_windows >= 1
    assert score.smape > 0
    assert score.rmse >= 0


def test_forecasting_node_end_to_end_lgbm_only():
    # Build a small featured dataset and run the forecasting node with LightGBM only.
    from src.agents.forecasting import forecasting_node

    hist = _make_history(n_entities=3, days=150)
    # emulate features agent output (lag/rolling/calendar cols)
    feat_frames = []
    for _ent, g in hist.groupby("entity_id"):
        g = g.sort_values("timestamp").copy()
        for L in [1, 7, 14, 28]:
            g[f"target_lag_{L}"] = g["target"].shift(L)
        for W in [7, 14, 28]:
            g[f"target_roll_mean_{W}"] = g["target"].rolling(W).mean()
            g[f"target_roll_std_{W}"] = g["target"].rolling(W).std()
        g["day_of_week"] = g["timestamp"].dt.dayofweek
        g["month"] = g["timestamp"].dt.month
        g["is_weekend"] = (g["day_of_week"] >= 5).astype(int)
        feat_frames.append(g.dropna())
    feat = pd.concat(feat_frames, ignore_index=True)

    run_id = "fc-test"
    clear(run_id)
    put(run_id, "feature_data", feat)

    state = {
        "run_id": run_id,
        "domain": "retail",
        "data_refs": {"feature_data": "feature_data"},
        "horizon": 14,
        "quantiles": [0.1, 0.5, 0.9],
        "covariates": ["promo", "price"],
        "forecast_models": ["lightgbm"],
        "error_count": 0,
        "findings": [],
        "errors": [],
    }
    out = forecasting_node(state)
    assert out["error_count"] == 0, out.get("errors")
    assert "forecast" in out and out["forecast"]["model_name"]
    assert len(out["forecast"]["entity_ids"]) == 3
    assert len(out["forecast"]["timestamps"]) == 14
    assert 0.1 in {float(q) for q in out["forecast"]["quantiles"].keys()}
