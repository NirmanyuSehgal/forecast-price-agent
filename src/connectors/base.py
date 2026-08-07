from __future__ import annotations

from abc import ABC, abstractmethod
from datetime import datetime
from typing import Any

import pandas as pd
from pydantic import BaseModel, ConfigDict, Field

CANONICAL_COLUMNS = ["entity_id", "timestamp", "target"]


class CanonicalFrame(BaseModel):
    """Normalized time-series signal contract shared by all connectors."""

    model_config = ConfigDict(arbitrary_types_allowed=True)

    domain: str
    frequency: str
    data: pd.DataFrame = Field(repr=False)

    def validate_schema(self) -> pd.DataFrame:
        missing = {c for c in CANONICAL_COLUMNS if c not in self.data.columns}
        if missing:
            raise ValueError(f"Canonical frame missing columns: {sorted(missing)}")
        if not pd.api.types.is_datetime64_any_dtype(self.data["timestamp"]):
            raise ValueError("`timestamp` must be datetime64")
        if self.data["entity_id"].dtype != object:
            self.data["entity_id"] = self.data["entity_id"].astype(str)
        return self.data


class BaseConnector(ABC):
    """Interface every data source must implement."""

    @abstractmethod
    def fetch(
        self,
        start: datetime | None = None,
        end: datetime | None = None,
    ) -> CanonicalFrame:
        """Return data normalized to the canonical schema."""
        raise NotImplementedError

    @abstractmethod
    def health(self) -> dict[str, Any]:
        """Return connectivity health status.

        Must return at least ``{"status": "ok" | "error", "detail": ...}``.
        """
        raise NotImplementedError

    @classmethod
    def from_config(cls, *args: Any, **kwargs: Any) -> "BaseConnector":
        raise NotImplementedError
