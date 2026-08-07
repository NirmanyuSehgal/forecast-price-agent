from __future__ import annotations

from typing import Any

import numpy as np
import pandas as pd

from ..utils.logging import get_logger
from ..utils.persistence import get_db

logger = get_logger("run_store")

# Legacy in-memory fallback (used only if persistence is not initialised).
_LEGACY: dict[str, dict[str, pd.DataFrame]] = {}


def put(run_id: str, key: str, df: pd.DataFrame) -> None:
    try:
        get_db().put_artifact(run_id, key, df)
    except Exception:  # noqa: BLE001
        _LEGACY.setdefault(run_id, {})[key] = df


def get(run_id: str, key: str) -> pd.DataFrame | None:
    try:
        val = get_db().get_artifact(run_id, key)
        if val is not None:
            return val
    except Exception:  # noqa: BLE001
        pass
    return _LEGACY.get(run_id, {}).get(key)


def has(run_id: str, key: str) -> bool:
    try:
        if get_db().has_artifact(run_id, key):
            return True
    except Exception:  # noqa: BLE001
        pass
    return key in _LEGACY.get(run_id, {})


def clear(run_id: str | None = None) -> None:
    try:
        if run_id is None:
            _LEGACY.clear()
        else:
            get_db().clear_artifacts(run_id)
            _LEGACY.pop(run_id, None)
    except Exception:  # noqa: BLE001
        if run_id is None:
            _LEGACY.clear()
        else:
            _LEGACY.pop(run_id, None)


def to_native(obj: Any) -> Any:
    """Recursively convert pandas/numpy values to native Python (JSON-serializable)."""
    if isinstance(obj, pd.DataFrame):
        return obj.to_dict(orient="records")
    if isinstance(obj, pd.Series):
        return obj.tolist()
    if isinstance(obj, dict):
        return {str(k): to_native(v) for k, v in obj.items()}
    if isinstance(obj, (list, tuple)):
        return [to_native(v) for v in obj]
    if isinstance(obj, np.generic):
        return obj.item()
    if isinstance(obj, np.ndarray):
        return obj.tolist()
    return obj
