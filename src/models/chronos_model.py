from __future__ import annotations

import pandas as pd

from .base import ForecastModel, ForecastResult


class ChronosForecastModel(ForecastModel):
    """Zero-shot probabilistic forecasting via Amazon Chronos-2.

    Supports covariate-informed forecasting when ``covariates`` are supplied.
    Loads the pretrained pipeline lazily (heavy torch model) on first use.
    """

    name = "chronos-2"

    def __init__(
        self,
        model_id: str = "amazon/chronos-2",
        device_map: str = "cpu",
        quantile_levels: list[float] | None = None,
    ) -> None:
        self.model_id = model_id
        self.device_map = device_map
        self.quantile_levels = quantile_levels or [0.1, 0.5, 0.9]
        self._pipe = None
        self.covariates: list[str] = []

    def _ensure_pipe(self):
        if self._pipe is None:
            from chronos import Chronos2Pipeline

            self._pipe = Chronos2Pipeline.from_pretrained(self.model_id, device_map=self.device_map)
        return self._pipe

    def fit(self, history: pd.DataFrame, **kwargs) -> "ChronosForecastModel":
        self.covariates = [c for c in (kwargs.get("covariates") or []) if c in history.columns]
        return self

    def predict(
        self,
        history: pd.DataFrame,
        horizon: int,
        quantiles: list[float] | None = None,
        covariates_future: pd.DataFrame | None = None,
    ) -> ForecastResult:
        pipe = self._ensure_pipe()
        q_levels = quantiles or self.quantile_levels

        context_df = history.copy()
        context_df = context_df.rename(columns={"timestamp": "timestamp"})
        future_df = None
        if self.covariates and covariates_future is not None:
            future_df = covariates_future.copy()

        pred_df = pipe.predict_df(
            context_df,  # type: ignore[arg-type]
            future_df=future_df,  # type: ignore[arg-type]
            prediction_length=horizon,
            quantile_levels=q_levels,
            id_column="entity_id",
            timestamp_column="timestamp",
            target="target",
        )

        entity_ids = sorted(pred_df["entity_id"].unique().tolist())
        ts = sorted(pd.to_datetime(pred_df["timestamp"].unique()).tolist())
        point = self._pivot(pred_df, "target", entity_ids, ts)
        quantiles_out: dict[float, pd.DataFrame] = {}
        for q in q_levels:
            col = f"target_q{q}"
            if col in pred_df.columns:
                quantiles_out[q] = self._pivot(pred_df, col, entity_ids, ts)

        return ForecastResult(
            entity_ids=entity_ids,
            timestamps=ts,
            point=point,
            quantiles=quantiles_out,
            model_name=self.name,
            metadata={"model_id": self.model_id, "covariates": self.covariates},
        )

    @staticmethod
    def _pivot(
        df: pd.DataFrame,
        value_col: str,
        entity_ids: list[str],
        ts: list[pd.Timestamp],
    ) -> pd.DataFrame:
        piv = df.pivot(index="entity_id", columns="timestamp", values=value_col)
        piv = piv.reindex(index=entity_ids, columns=ts)
        return piv
