from __future__ import annotations

import os
from typing import Any

from .backtest import BacktestScore


def mlflow_log_backtest(score: BacktestScore, params: dict[str, Any] | None = None) -> str | None:
    """Log a backtest score + params to MLflow (tracking URI from env or local)."""
    tracking_uri = os.environ.get("MLFLOW_TRACKING_URI")
    try:
        import mlflow

        if tracking_uri:
            mlflow.set_tracking_uri(tracking_uri)
        mlflow.set_experiment(os.environ.get("MLFLOW_EXPERIMENT", "fpa-forecasting"))
        with mlflow.start_run(run_name=score.model_name) as run:
            for k, v in (params or {}).items():
                mlflow.log_param(k, v)
            mlflow.log_metric("smape", score.smape)
            mlflow.log_metric("rmse", score.rmse)
            mlflow.log_metric("mae", score.mae)
            mlflow.log_metric("pinball", score.pinball)
            mlflow.log_metric("coverage", score.coverage)
            mlflow.log_metric("avg_interval_width", score.avg_interval_width)
            mlflow.log_metric("n_windows", score.n_windows)
            return run.info.run_id
    except Exception:  # noqa: BLE001 - MLflow is non-critical for the pipeline
        return None
    return None
