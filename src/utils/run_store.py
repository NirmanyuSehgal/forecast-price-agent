from __future__ import annotations

import dataclasses
import json
from typing import Any, Callable

import numpy as np
import pandas as pd

from ..utils.logging import get_logger
from ..utils.persistence import get_db

logger = get_logger("run_store")

_SENTINEL_COL = "__fpa_json__"
_TYPE_FIELD = "__fpa_type__"

# Legacy in-memory fallback (used only if persistence is not initialised).
_LEGACY: dict[str, dict[str, Any]] = {}

# Registry of known dataclass types for reconstruction
_DATACLASS_REGISTRY: dict[str, type] = {}

# Custom serializers for dataclasses that contain DataFrames
# Format: {type_name: (serialize_func, deserialize_func)}
_DATACLASS_SERIALIZERS: dict[str, tuple[Callable, Callable]] = {}


def register_dataclass(cls: type) -> type:
    """Register a dataclass for reconstruction from JSON."""
    _DATACLASS_REGISTRY[cls.__name__] = cls
    return cls


def register_dataclass_serializer(
    cls: type, serialize: Callable, deserialize: Callable
) -> type:
    """Register custom serializer/deserializer for a dataclass that contains DataFrames."""
    _DATACLASS_REGISTRY[cls.__name__] = cls
    _DATACLASS_SERIALIZERS[cls.__name__] = (serialize, deserialize)
    return cls


def _json_sanitize(val: Any) -> Any:
    """Recursively sanitize values for JSON serialization."""
    if dataclasses.is_dataclass(val):
        cls_name = val.__class__.__name__
        if cls_name in _DATACLASS_SERIALIZERS:
            serialize, _ = _DATACLASS_SERIALIZERS[cls_name]
            return serialize(val)
        return {**val.__dict__, _TYPE_FIELD: val.__class__.__name__}
    if isinstance(val, (np.generic, np.ndarray)):
        return val.tolist() if isinstance(val, np.ndarray) else val.item()
    if isinstance(val, pd.DataFrame):
        return val.to_dict(orient="records")
    if isinstance(val, pd.Series):
        return val.to_dict()
    if isinstance(val, (pd.Timestamp, pd.Timedelta)):
        return str(val)
    if isinstance(val, dict):
        return {str(k): _json_sanitize(v) for k, v in val.items()}
    if isinstance(val, (list, tuple)):
        return [_json_sanitize(v) for v in val]
    return val


def _json_default(obj: Any) -> Any:
    """JSON default handler for numpy/pandas/dataclass/DataFrame types."""
    if dataclasses.is_dataclass(obj):
        cls_name = obj.__class__.__name__
        if cls_name in _DATACLASS_SERIALIZERS:
            serialize, _ = _DATACLASS_SERIALIZERS[cls_name]
            return serialize(obj)
        # Include type info for reconstruction
        d = {**obj.__dict__, _TYPE_FIELD: obj.__class__.__name__}
        return {k: _json_sanitize(v) for k, v in d.items()}
    if isinstance(obj, (np.generic, np.ndarray)):
        return obj.tolist() if isinstance(obj, np.ndarray) else obj.item()
    if isinstance(obj, pd.DataFrame):
        return obj.to_dict(orient="records")
    if isinstance(obj, pd.Series):
        return obj.to_dict()
    if isinstance(obj, (pd.Timestamp, pd.Timedelta)):
        return str(obj)
    raise TypeError(f"Object of type {type(obj).__name__} is not JSON serializable")


def _serialize_for_storage(obj: Any) -> pd.DataFrame:
    """Convert any object to a DataFrame suitable for parquet storage.

    - DataFrames are returned as-is.
    - Everything else is JSON-serialized and stored in a single-row DataFrame
      with a sentinel column so we can round-trip on retrieval.
    """
    if isinstance(obj, pd.DataFrame):
        return obj
    # JSON-serialize with default handling for numpy/pandas/dataclass types
    json_str = json.dumps(obj, default=_json_default)
    return pd.DataFrame({_SENTINEL_COL: [json_str]})


def _reconstruct_dataclasses(obj: Any) -> Any:
    """Recursively reconstruct registered dataclasses from dicts with __fpa_type__."""
    if isinstance(obj, dict):
        type_name = obj.pop(_TYPE_FIELD, None)
        # Recursively reconstruct children first
        reconstructed = {k: _reconstruct_dataclasses(v) for k, v in obj.items()}
        if type_name and type_name in _DATACLASS_REGISTRY:
            cls = _DATACLASS_REGISTRY[type_name]
            if type_name in _DATACLASS_SERIALIZERS:
                _, deserialize = _DATACLASS_SERIALIZERS[type_name]
                return deserialize(reconstructed)
            return cls(**reconstructed)
        return reconstructed
    if isinstance(obj, list):
        return [_reconstruct_dataclasses(v) for v in obj]
    return obj


def _deserialize_from_storage(df: pd.DataFrame) -> Any:
    """Deserialize a DataFrame returned from storage.

    If the DataFrame contains the sentinel column, deserialize the JSON payload
    and reconstruct dataclasses if type info is present.
    """
    if _SENTINEL_COL in df.columns:
        # Single-row sentinel frame: extract and deserialize the JSON string
        json_str = df.iloc[0][_SENTINEL_COL]
        data = json.loads(json_str)
        return _reconstruct_dataclasses(data)
    return df


def put(run_id: str, key: str, obj: Any) -> None:
    """Store an artifact (DataFrame, dict, dataclass, list, etc.)."""
    try:
        storage_df = _serialize_for_storage(obj)
        get_db().put_artifact(run_id, key, storage_df)
        # Also cache in legacy for immediate in-process retrieval
        _LEGACY.setdefault(run_id, {})[key] = obj
    except Exception as exc:  # noqa: BLE001
        logger.error("artifact_put_failed", run_id=run_id, key=key, error=str(exc))
        # Fallback to in-memory so the current run doesn't break
        _LEGACY.setdefault(run_id, {})[key] = obj


def get(run_id: str, key: str) -> Any:
    """Retrieve an artifact, deserializing if it was stored as JSON."""
    try:
        val = get_db().get_artifact(run_id, key)
        if val is not None:
            return _deserialize_from_storage(val)
    except Exception as exc:  # noqa: BLE001
        logger.error("artifact_get_failed", run_id=run_id, key=key, error=str(exc))
    # Fallback to in-memory legacy cache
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


# Register known dataclasses for reconstruction
# Import here to avoid circular imports
try:
    from ..models.base import ForecastResult

    def _serialize_forecast_result(fr) -> dict:
        """Serialize ForecastResult preserving DataFrame structure."""
        return {
            _TYPE_FIELD: "ForecastResult",
            "entity_ids": fr.entity_ids,
            "timestamps": [str(t) for t in fr.timestamps],
            "point": fr.point.to_dict(orient="split"),
            "quantiles": {
                q: df.to_dict(orient="split") for q, df in fr.quantiles.items()
            },
            "model_name": fr.model_name,
            "metadata": fr.metadata,
            "feature_importance": fr.feature_importance,
        }

    def _deserialize_forecast_result(d: dict):
        return ForecastResult(
            entity_ids=d["entity_ids"],
            timestamps=[pd.Timestamp(t) for t in d["timestamps"]],
            point=pd.DataFrame(**d["point"]),
            quantiles={q: pd.DataFrame(**df) for q, df in d["quantiles"].items()},
            model_name=d["model_name"],
            metadata=d["metadata"],
            feature_importance=d["feature_importance"],
        )

    register_dataclass_serializer(ForecastResult, _serialize_forecast_result, _deserialize_forecast_result)
    register_dataclass(ForecastResult)
except ImportError:
    pass

try:
    from ..models.elasticity import ElasticityResult

    register_dataclass(ElasticityResult)
except ImportError:
    pass