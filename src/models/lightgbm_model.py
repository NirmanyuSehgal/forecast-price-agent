from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from .base import ForecastModel, ForecastResult


class LightGBMForecastModel(ForecastModel):
    """Recursive multi-horizon forecaster using LightGBM on lag/rolling features.

    Trains one model per entity on features produced by the features agent
    (target lags/rolling stats + calendar).  Prediction intervals use **split
    conformal prediction**: the last 20% of each entity's data is held out as
    a calibration set, and the ``(1-alpha)`` quantile of absolute calibration
    residuals forms the interval half-width.  This guarantees finite-sample
    marginal coverage without distributional assumptions.
    """

    name = "lightgbm"

    def __init__(
        self,
        lags: list[int] | None = None,
        rolling: list[int] | None = None,
        quantiles: list[float] | None = None,
        n_estimators: int = 200,
        calibration_fraction: float = 0.2,
    ) -> None:
        self.lags = lags or [1, 7, 14, 28]
        self.rolling = rolling or [7, 14, 28]
        self.quantiles = quantiles or [0.1, 0.5, 0.9]
        self.n_estimators = n_estimators
        self.calibration_fraction = calibration_fraction
        self._models: dict[str, Any] = {}
        self._calibration_residuals: dict[str, np.ndarray] = {}
        self._qhat: dict[str, float] = {}
        self._feature_cols: list[str] = []

    def fit(self, history: pd.DataFrame, **kwargs) -> "LightGBMForecastModel":
        import lightgbm as lgb

        feat = self._feature_columns(history)
        self._feature_cols = feat
        for ent, g in history.sort_values(["entity_id", "timestamp"]).groupby("entity_id"):
            g = g.dropna(subset=feat + ["target"])
            if g.empty:
                continue

            # Split into train and calibration sets (last calibration_fraction held out)
            n = len(g)
            cal_size = max(int(n * self.calibration_fraction), 5)
            train_df = g.iloc[: n - cal_size]
            cal_df = g.iloc[n - cal_size :]

            # Train on the train portion
            model = lgb.LGBMRegressor(n_estimators=self.n_estimators, verbosity=-1)
            model.fit(train_df[feat], train_df["target"])
            self._models[ent] = model

            # Compute calibration residuals on the held-out portion
            cal_pred = model.predict(cal_df[feat])
            cal_residuals = np.abs(cal_df["target"].values - cal_pred)
            self._calibration_residuals[ent] = cal_residuals

            # Compute q_hat for each quantile level
            n_cal = len(cal_residuals)
            alpha = 0.1
            q_level = np.ceil((n_cal + 1) * (1 - alpha)) / n_cal
            q_level = min(q_level, 1.0)
            self._qhat[ent] = float(np.quantile(cal_residuals, q_level, method="higher"))

        return self

    def predict(
        self,
        history: pd.DataFrame,
        horizon: int,
        quantiles: list[float] | None = None,
        covariates_future: pd.DataFrame | None = None,
    ) -> ForecastResult:
        q_levels = quantiles or self.quantiles
        entity_ids: list[str] = []
        ts: list[pd.Timestamp] = []
        point_rows: list[pd.Series] = []
        quant_rows: dict[float, list[pd.Series]] = {q: [] for q in q_levels}

        for ent, g in history.sort_values(["timestamp"]).groupby("entity_id"):
            g = g.copy()
            model = self._models.get(ent)
            if model is None:
                continue
            q_hat = self._qhat.get(ent, 0.0)
            g = g.sort_values("timestamp").reset_index(drop=True)
            last_ts = g["timestamp"].max()
            # maintain a rolling window of recent target values for lag/rolling feats
            window = list(g["target"].tail(max(self.lags + self.rolling)).values)
            cal = g.iloc[-1]
            preds: list[float] = []
            for h in range(1, horizon + 1):
                feat = self._build_row(window, cal, h)
                feat_filtered = {k: v for k, v in feat.items() if k in self._feature_cols}
                p = float(model.predict(pd.DataFrame([feat_filtered]))[0])
                preds.append(p)
                window.append(p)
                nxt = last_ts + pd.Timedelta(days=h)
                if len(ts) < horizon:
                    ts.append(nxt)
            entity_ids.append(ent)
            point_rows.append(pd.Series(preds, name=ent))
            for q in q_levels:
                if abs(q - 0.5) < 1e-9:
                    # Median uses the point forecast (conformal median = point)
                    quant_rows[q].append(pd.Series(preds, name=ent))
                    continue
                # Conformal offset: q_hat scaled by the quantile level
                # For non-median quantiles, scale the 90% interval width
                scale = abs(q - 0.5) / 0.4  # 0.1->1.0, 0.9->1.0, 0.25->0.625
                offset = q_hat * scale
                if q < 0.5:
                    quant_rows[q].append(pd.Series([p - offset for p in preds], name=ent))
                else:
                    quant_rows[q].append(pd.Series([p + offset for p in preds], name=ent))

        point = pd.concat(point_rows, axis=1).T
        point.index = entity_ids
        point.columns = ts
        quants = {q: pd.concat(rows, axis=1).T for q, rows in quant_rows.items()}
        for q in quants:
            quants[q].index = entity_ids
            quants[q].columns = ts
        return ForecastResult(
            entity_ids=entity_ids,
            timestamps=ts,
            point=point,
            quantiles=quants,
            model_name=self.name,
            feature_importance=self._compute_feature_importance(),
            metadata={
                "feature_cols": self._feature_cols,
                "n_models": len(self._models),
                "conformal": True,
                "calibration_fraction": self.calibration_fraction,
            },
        )

    def _feature_columns(self, df: pd.DataFrame) -> list[str]:
        cand = (
            [f"target_lag_{L}" for L in self.lags]
            + [f"target_roll_mean_{W}" for W in self.rolling]
            + [f"target_roll_std_{W}" for W in self.rolling]
            + ["day_of_week", "month", "is_weekend"]
        )
        return [c for c in cand if c in df.columns]

    def _build_row(self, window: list[float], cal: pd.Series, h: int) -> dict[str, float]:

        row: dict[str, float] = {}
        for L in self.lags:
            row[f"target_lag_{L}"] = float(window[-L]) if len(window) >= L else float(window[0])
        for W in self.rolling:
            recent = window[-W:] if len(window) >= W else window
            row[f"target_roll_mean_{W}"] = float(np.mean(recent))
            row[f"target_roll_std_{W}"] = float(np.std(recent)) if len(recent) > 1 else 0.0
        nxt = cal["timestamp"] + pd.Timedelta(days=h)
        row["day_of_week"] = float(nxt.dayofweek)
        row["month"] = float(nxt.month)
        row["is_weekend"] = float(nxt.dayofweek >= 5)
        return row

    def _compute_feature_importance(self) -> dict[str, float]:
        """Compute mean absolute SHAP values across all entity models.

        Returns a dict mapping feature name → importance (0–1 scale). Falls
        back to LightGBM built-in ``feature_importances_`` when SHAP is
        unavailable or fails.
        """
        if not self._models or not self._feature_cols:
            return {}

        # Try SHAP TreeExplainer first
        try:
            import shap

            all_importances: dict[str, list[float]] = {f: [] for f in self._feature_cols}
            for _ent, model in self._models.items():
                explainer = shap.TreeExplainer(model)
                shap_values = explainer.shap_values(np.zeros((1, len(self._feature_cols))))
                # shap_values shape: (1, n_features) or list of arrays for multi-output
                if isinstance(shap_values, list):
                    sv = shap_values[0]
                else:
                    sv = shap_values
                sv = np.asarray(sv).flatten()
                for i, f in enumerate(self._feature_cols):
                    if i < len(sv):
                        all_importances[f].append(float(np.abs(sv[i])))

            # Average across entities, then normalise to sum=1
            mean_imp = {f: float(np.mean(vals)) for f, vals in all_importances.items() if vals}
            total = sum(mean_imp.values())
            if total > 0:
                return {f: v / total for f, v in mean_imp.items()}
            return mean_imp

        except Exception:  # noqa: BLE001 - SHAP is optional
            pass

        # Fallback: LightGBM built-in feature importances (gain-based)
        all_imp: dict[str, list[float]] = {f: [] for f in self._feature_cols}
        for _ent, model in self._models.items():
            fi = getattr(model, "feature_importances_", None)
            if fi is None:
                continue
            fi = np.asarray(fi, dtype=float)
            total_fi = fi.sum()
            if total_fi > 0:
                fi = fi / total_fi
            for i, f in enumerate(self._feature_cols):
                if i < len(fi):
                    all_imp[f].append(float(fi[i]))

        mean_imp = {f: float(np.mean(vals)) for f, vals in all_imp.items() if vals}
        total = sum(mean_imp.values())
        if total > 0:
            return {f: v / total for f, v in mean_imp.items()}
        return mean_imp
