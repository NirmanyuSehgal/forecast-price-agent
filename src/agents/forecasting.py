from __future__ import annotations

from typing import Any

from ..models import (
    ChronosForecastModel,
    ForecastModel,
    LightGBMForecastModel,
    mlflow_log_backtest,
    rolling_origin_backtest,
)
from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import get as store_get
from ..utils.run_store import put as store_put

logger = get_logger("forecasting")

DEFAULT_HORIZON = 14
DEFAULT_QUANTILES = [0.1, 0.5, 0.9]


def _stringify_keys(d: dict) -> dict:
    """Recursively convert non-string dict keys to str (checkpoint-safe)."""
    out = {}
    for k, v in d.items():
        nk = str(k)
        out[nk] = _stringify_keys(v) if isinstance(v, dict) else v
    return out


def forecasting_node(state: AgentState) -> dict[str, Any]:
    """Backtest candidate forecasters, select the best, and produce the forecast.

    Pipeline:
      1. Load featured frame from run store.
      2. Rolling-origin backtest of Chronos-2 + LightGBM; log to MLflow.
      3. Select the model with the lowest SMAPE (tie-break: pinball).
      4. Refit the winner on full history and forecast ``horizon`` steps.
    Writes ``forecast`` (dict with entity_ids, timestamps, point, quantiles) and
    ``forecast_model_name`` to state; persists the full ForecastResult to store.
    """
    run_id = state.get("run_id", "default")
    ref = state.get("data_refs", {}).get("feature_data")
    df = store_get(run_id, ref) if ref else None
    if df is None or len(df) == 0:
        return {
            "errors": ["forecasting: no feature_data available"],
            "error_count": state.get("error_count", 0) + 1,
        }

    horizon = int(state.get("horizon", DEFAULT_HORIZON))
    quantiles = state.get("quantiles", DEFAULT_QUANTILES)
    covariates = state.get("covariates", ["promo", "price", "temperature", "competitor_price"])

    # Candidate models: default includes Chronos-2 (heavy, downloads weights)
    # and LightGBM. Override via state["forecast_models"] (e.g. ["lightgbm"]).
    requested = state.get("forecast_models") or ["lightgbm", "chronos-2"]
    candidates: list[ForecastModel] = []
    for name in requested:
        if name == "lightgbm":
            candidates.append(LightGBMForecastModel(quantiles=quantiles))
        elif name == "chronos-2":
            candidates.append(ChronosForecastModel(quantile_levels=quantiles))

    # Pass the full featured frame through: it already contains lag/rolling
    # features (used by LightGBM) and the target/covariates (used by Chronos).
    # Chronos ignores columns it does not need.
    history = df

    scores: list = []
    for m in candidates:
        try:
            score = rolling_origin_backtest(
                m,
                history,
                horizon=horizon,
                n_windows=2,
                quantiles=quantiles,
                covariates=covariates,
            )
            mlflow_log_backtest(score, params={"horizon": horizon, "quantiles": str(quantiles)})
            scores.append(score)
            logger.info("backtest", model=score.model_name, smape=round(score.smape, 2))
        except Exception as exc:  # noqa: BLE001 - a failing candidate shouldn't abort
            logger.warning("backtest_failed", model=m.name, error=str(exc))

    if not scores:
        return {
            "errors": ["forecasting: all candidate models failed backtest"],
            "error_count": state.get("error_count", 0) + 1,
        }

    best = min(scores, key=lambda s: (s.smape, s.pinball))
    logger.info("model_selected", model=best.model_name, smape=round(best.smape, 2))

    # refit winner on full history and forecast
    winner = candidates[[s.model_name for s in scores].index(best.model_name)]
    winner.fit(history, covariates=covariates)
    result = winner.predict(history, horizon=horizon, quantiles=quantiles)
    store_put(run_id, "forecast", result)

    forecast_payload = {
        "model_name": result.model_name,
        "entity_ids": result.entity_ids,
        "timestamps": [str(t) for t in result.timestamps],
        "point": _stringify_keys(result.point.to_dict()),
        "quantiles": {
            str(q): _stringify_keys(qdf.to_dict()) for q, qdf in result.quantiles.items()
        },
        "feature_importance": result.feature_importance,
        "backtest": {k: getattr(best, k) for k in ("smape", "rmse", "mae", "pinball", "n_windows")},
    }

    importance_str = ", ".join(
        f"{k}={v:.1%}"
        for k, v in sorted(result.feature_importance.items(), key=lambda x: -x[1])[:3]
    )

    return {
        "forecast": forecast_payload,
        "forecast_model_name": result.model_name,
        "error_count": state.get("error_count", 0),
        "findings": [
            f"Forecast via {result.model_name}; horizon={horizon}; "
            f"SMAPE={best.smape:.1f}%; pinball={best.pinball:.1f}; "
            f"top features: {importance_str}."
        ],
    }
