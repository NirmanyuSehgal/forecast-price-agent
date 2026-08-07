from __future__ import annotations

import numpy as np
import pandas as pd

from src.models.backtest import BacktestScore, rolling_origin_backtest
from src.models.conformal import ConformalCalibrator, ConformalMetrics
from src.models.lightgbm_model import LightGBMForecastModel


class TestConformalCalibrator:
    def test_calibrate_basic(self):
        rng = np.random.default_rng(42)
        y_true = rng.normal(10, 2, 100)
        y_pred = y_true + rng.normal(0, 0.5, 100)
        cal = ConformalCalibrator(confidence_level=0.9)
        q_hat = cal.calibrate(y_true, y_pred)
        assert q_hat > 0
        assert cal.q_hat == q_hat

    def test_predict_interval_width_positive(self):
        rng = np.random.default_rng(0)
        y_true = rng.normal(10, 2, 100)
        y_pred = y_true + rng.normal(0, 0.5, 100)
        cal = ConformalCalibrator(confidence_level=0.9)
        cal.calibrate(y_true, y_pred)
        lower, upper = cal.predict_interval(np.array([10.0, 11.0, 12.0]))
        assert np.all(lower < upper)
        assert np.allclose(upper - lower, 2 * cal.q_hat)

    def test_calibrate_higher_confidence_wider_interval(self):
        rng = np.random.default_rng(1)
        y_true = rng.normal(10, 2, 100)
        y_pred = y_true + rng.normal(0, 0.5, 100)
        cal80 = ConformalCalibrator(confidence_level=0.8)
        cal95 = ConformalCalibrator(confidence_level=0.95)
        q80 = cal80.calibrate(y_true, y_pred)
        q95 = cal95.calibrate(y_true, y_pred)
        assert q95 >= q80

    def test_evaluate_coverage(self):
        rng = np.random.default_rng(2)
        y_true = rng.normal(10, 2, 200)
        y_pred = y_true + rng.normal(0, 0.5, 200)
        cal = ConformalCalibrator(confidence_level=0.9)
        cal.calibrate(y_true, y_pred)
        lower, upper = cal.predict_interval(y_pred)
        metrics = ConformalCalibrator.evaluate_coverage(y_true, lower, upper)
        assert isinstance(metrics, ConformalMetrics)
        assert 0.8 <= metrics.coverage <= 1.0
        assert metrics.avg_width > 0
        assert metrics.n_samples == 200

    def test_empty_calibration(self):
        cal = ConformalCalibrator(confidence_level=0.9)
        q_hat = cal.calibrate(np.array([]), np.array([]))
        assert q_hat == 0.0

    def test_predict_interval_without_calibrate_raises(self):
        cal = ConformalCalibrator(confidence_level=0.9)
        with np.errstate(all="ignore"):
            raised = False
            try:
                cal.predict_interval(np.array([1.0, 2.0]))
            except ValueError:
                raised = True
        assert raised


class TestLightGBMConformal:
    def _make_data(self, n_days: int = 120, entities: list[str] | None = None):
        rng = np.random.default_rng(42)
        entities = entities or ["SKU_A"]
        rows = []
        base_ts = pd.Timestamp("2025-01-01")
        for ent in entities:
            base = rng.uniform(50, 100)
            for d in range(n_days):
                ts = base_ts + pd.Timedelta(days=d)
                target = base + 10 * np.sin(d * 2 * np.pi / 7) + rng.normal(0, 2)
                rows.append(
                    {
                        "entity_id": ent,
                        "timestamp": ts,
                        "target": max(target, 0),
                        "price": rng.uniform(5, 20),
                        "promo": int(rng.uniform(0, 2)),
                        "day_of_week": float(ts.dayofweek),
                        "month": float(ts.month),
                        "is_weekend": float(ts.dayofweek >= 5),
                    }
                )
        return pd.DataFrame(rows)

    def test_fit_produces_conformal_fields(self):
        df = self._make_data(n_days=120)
        model = LightGBMForecastModel(lags=[1, 7], rolling=[7], calibration_fraction=0.2)
        model.fit(df)
        assert len(model._models) == 1
        assert len(model._calibration_residuals) == 1
        assert len(model._qhat) == 1
        q_hat = list(model._qhat.values())[0]
        assert q_hat >= 0

    def test_predict_with_conformal_metadata(self):
        df = self._make_data(n_days=120)
        model = LightGBMForecastModel(lags=[1, 7], rolling=[7], calibration_fraction=0.2)
        model.fit(df)
        res = model.predict(df, horizon=7)
        assert res.metadata["conformal"] is True
        assert res.metadata["calibration_fraction"] == 0.2

    def test_quantile_ordering(self):
        df = self._make_data(n_days=120)
        model = LightGBMForecastModel(
            lags=[1, 7],
            rolling=[7],
            quantiles=[0.1, 0.5, 0.9],
            calibration_fraction=0.2,
        )
        model.fit(df)
        res = model.predict(df, horizon=7)
        q10 = res.quantiles[0.1].iloc[0].values
        q50 = res.quantiles[0.5].iloc[0].values
        q90 = res.quantiles[0.9].iloc[0].values
        assert np.all(q10 <= q50 + 1e-9)
        assert np.all(q50 <= q90 + 1e-9)

    def test_intervals_wider_for_higher_confidence(self):
        df = self._make_data(n_days=120)
        model_low = LightGBMForecastModel(
            lags=[1, 7],
            rolling=[7],
            quantiles=[0.1, 0.5, 0.9],
            calibration_fraction=0.2,
        )
        model_low.fit(df)

        model_high = LightGBMForecastModel(
            lags=[1, 7],
            rolling=[7],
            quantiles=[0.1, 0.5, 0.9],
            calibration_fraction=0.2,
        )
        # Fit on data with more noise to get wider intervals
        rng = np.random.default_rng(99)
        df_noisy = df.copy()
        df_noisy["target"] = df_noisy["target"] + rng.normal(0, 10, len(df_noisy))
        model_high.fit(df_noisy)

        # High-noise model should have wider q_hat
        q_low = list(model_low._qhat.values())[0]
        q_high = list(model_high._qhat.values())[0]
        assert q_high > q_low

    def test_multi_entity(self):
        df = self._make_data(n_days=120, entities=["A", "B", "C"])
        model = LightGBMForecastModel(lags=[1, 7], rolling=[7], calibration_fraction=0.2)
        model.fit(df)
        assert len(model._models) == 3
        res = model.predict(df, horizon=7)
        assert len(res.entity_ids) == 3
        assert len(model._qhat) == 3


class TestBacktestConformalCoverage:
    def _make_data(self, n_days: int = 120):
        rng = np.random.default_rng(42)
        rows = []
        base_ts = pd.Timestamp("2025-01-01")
        for d in range(n_days):
            ts = base_ts + pd.Timedelta(days=d)
            target = 80 + 10 * np.sin(d * 2 * np.pi / 7) + rng.normal(0, 3)
            rows.append(
                {
                    "entity_id": "SKU_A",
                    "timestamp": ts,
                    "target": max(target, 0),
                    "price": rng.uniform(5, 20),
                    "promo": int(rng.uniform(0, 2)),
                    "day_of_week": float(ts.dayofweek),
                    "month": float(ts.month),
                    "is_weekend": float(ts.dayofweek >= 5),
                }
            )
        return pd.DataFrame(rows)

    def test_backtest_score_has_coverage_fields(self):
        df = self._make_data(n_days=120)
        model = LightGBMForecastModel(
            lags=[1, 7],
            rolling=[7],
            quantiles=[0.1, 0.5, 0.9],
            calibration_fraction=0.2,
        )
        score = rolling_origin_backtest(
            model, df, horizon=7, n_windows=2, quantiles=[0.1, 0.5, 0.9]
        )
        assert isinstance(score, BacktestScore)
        assert hasattr(score, "coverage")
        assert hasattr(score, "avg_interval_width")
        assert not np.isnan(score.coverage)
        assert score.avg_interval_width > 0
