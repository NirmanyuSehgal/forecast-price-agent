from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any

import pandas as pd


@dataclass
class ForecastResult:
    """Probabilistic forecast for one or more entities.

    ``point`` shape: (n_entities, horizon); ``quantiles`` keyed by level
    (e.g. 0.1/0.5/0.9) each with shape (n_entities, horizon).
    """

    entity_ids: list[str]
    timestamps: list[pd.Timestamp]
    point: pd.DataFrame  # index entity_id, columns = timestamp
    quantiles: dict[float, pd.DataFrame] = field(default_factory=dict)
    model_name: str = ""
    metadata: dict[str, Any] = field(default_factory=dict)
    feature_importance: dict[str, float] = field(default_factory=dict)


class ForecastModel(ABC):
    name: str = "base"

    @abstractmethod
    def fit(self, history: pd.DataFrame, **kwargs) -> "ForecastModel":
        """Fit on a long-format frame with columns [entity_id, timestamp, target, ...]."""

    @abstractmethod
    def predict(
        self,
        history: pd.DataFrame,
        horizon: int,
        quantiles: list[float] | None = None,
        covariates_future: pd.DataFrame | None = None,
    ) -> ForecastResult:
        """Produce a probabilistic forecast for each entity in ``history``."""
