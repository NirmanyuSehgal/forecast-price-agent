from __future__ import annotations

from dataclasses import dataclass

import numpy as np
import pandas as pd

from .base import ForecastModel, ForecastResult


@dataclass
class BacktestScore:
    model_name: str
    smape: float
    rmse: float
    mae: float
    pinball: float  # mean pinball over available quantiles
    coverage: float  # empirical coverage of conformal intervals
    avg_interval_width: float  # average width of conformal intervals
    n_windows: int


def _smape(y_true: np.ndarray, y_pred: np.ndarray) -> float:
    denom = np.abs(y_true) + np.abs(y_pred)
    return float(np.mean(2 * np.abs(y_true - y_pred) / np.where(denom == 0, 1e-9, denom)) * 100)


def _pinball(y_true: np.ndarray, y_q: np.ndarray, q: float) -> float:
    err = y_true - y_q
    return float(np.mean(np.maximum(q * err, (q - 1) * err)))


def rolling_origin_backtest(
    model: ForecastModel,
    history: pd.DataFrame,
    horizon: int,
    n_windows: int = 3,
    quantiles: list[float] | None = None,
    covariates: list[str] | None = None,
) -> BacktestScore:
    """Rolling-origin evaluation: slide a cutoff back in time, forecast, score."""
    entity_ids = history["entity_id"].unique().tolist()
    smapes, rmses, maes, pinballs = [], [], [], []
    coverage_hits, coverage_total = 0, 0
    interval_widths: list[float] = []
    wins = 0

    max_ts = history["timestamp"].max()
    for w in range(1, n_windows + 1):
        cutoff = max_ts - pd.Timedelta(days=horizon * w)
        train = history[history["timestamp"] <= cutoff]
        test = history[
            (history["timestamp"] > cutoff)
            & (history["timestamp"] <= cutoff + pd.Timedelta(days=horizon))
        ]
        if train.empty or test.empty:
            continue
        wins += 1
        try:
            model.fit(train, covariates=covariates)
            res: ForecastResult = model.predict(train, horizon=horizon, quantiles=quantiles)
        except Exception:
            continue

        # Compute conformal coverage if lower/upper quantiles available
        q_keys = sorted(res.quantiles.keys())
        lower_q = q_keys[0] if q_keys else None
        upper_q = q_keys[-1] if q_keys else None
        if lower_q is not None and upper_q is not None and lower_q != upper_q:
            for ent in entity_ids:
                if ent not in res.entity_ids:
                    continue
                idx = res.entity_ids.index(ent)
                y_true = test[test["entity_id"] == ent]["target"].values[:horizon]
                if len(y_true) == 0:
                    continue
                lower = res.quantiles[lower_q].iloc[idx].values[: len(y_true)]
                upper = res.quantiles[upper_q].iloc[idx].values[: len(y_true)]
                hits = np.sum((y_true >= lower) & (y_true <= upper))
                coverage_hits += int(hits)
                coverage_total += len(y_true)
                interval_widths.extend((upper - lower).tolist())

        for ent in entity_ids:
            if ent not in res.entity_ids:
                continue
            idx = res.entity_ids.index(ent)
            y_pred = res.point.iloc[idx].values
            y_true = test[test["entity_id"] == ent]["target"].values[:horizon]
            if len(y_true) == 0:
                continue
            k = min(len(y_true), len(y_pred))
            y_true, y_pred = y_true[:k], y_pred[:k]
            smapes.append(_smape(y_true, y_pred))
            rmses.append(float(np.sqrt(np.mean((y_true - y_pred) ** 2))))
            maes.append(float(np.mean(np.abs(y_true - y_pred))))
            pb = []
            for q, qdf in res.quantiles.items():
                y_q = qdf.iloc[idx].values[:k]
                pb.append(_pinball(y_true, y_q, q))
            if pb:
                pinballs.append(float(np.mean(pb)))

    def _m(x):
        return float(np.mean(x)) if x else float("nan")

    cov = float(coverage_hits / coverage_total) if coverage_total > 0 else float("nan")
    avg_w = float(np.mean(interval_widths)) if interval_widths else float("nan")

    return BacktestScore(
        model_name=model.name,
        smape=_m(smapes),
        rmse=_m(rmses),
        mae=_m(maes),
        pinball=_m(pinballs),
        coverage=cov,
        avg_interval_width=avg_w,
        n_windows=wins,
    )
