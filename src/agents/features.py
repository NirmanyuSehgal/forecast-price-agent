from __future__ import annotations

from typing import Any

import pandas as pd

from ..state import AgentState
from ..utils.logging import get_logger
from ..utils.run_store import get as store_get
from ..utils.run_store import put as store_put

logger = get_logger("features")

DEFAULT_LAGS = [1, 7, 14, 28]
DEFAULT_ROLLING = [7, 14, 28]


def features_node(state: AgentState) -> dict[str, Any]:
    """Engineer time-series features per entity for downstream forecasting.

    Reads the raw frame from the run store. Adds, per ``entity_id`` (sorted by
    timestamp): calendar features, target lags/rolling stats, and lag-1 diff.
    The original target column is preserved (forecast target). Result is stored
    back in the run store; state receives a ``data_refs`` pointer.
    """
    run_id = state.get("run_id", "default")
    ref = state.get("data_refs", {}).get("raw_data")
    df = store_get(run_id, ref) if ref else None
    if df is None or len(df) == 0:
        return {
            "errors": ["features: no raw_data to transform"],
            "error_count": state.get("error_count", 0) + 1,
        }

    lags = state.get("lags", DEFAULT_LAGS)
    rolling = state.get("rolling", DEFAULT_ROLLING)

    frames = []
    for _, g in df.sort_values(["entity_id", "timestamp"]).groupby("entity_id"):
        g = g.copy()
        g = g.sort_values("timestamp")
        g["day_of_week"] = g["timestamp"].dt.dayofweek
        g["month"] = g["timestamp"].dt.month
        g["is_weekend"] = (g["day_of_week"] >= 5).astype(int)

        for L in lags:
            g[f"target_lag_{L}"] = g["target"].shift(L)
        for W in rolling:
            g[f"target_roll_mean_{W}"] = g["target"].rolling(W).mean()
            g[f"target_roll_std_{W}"] = g["target"].rolling(W).std()

        g["target_diff_1"] = g["target"].diff(1)
        g["target_rel_change_1"] = g["target"].pct_change(1)
        frames.append(g)

    out = pd.concat(frames, ignore_index=True)
    # drop rows with NaN from lag/rolling at the series head
    feat_cols = [
        c for c in out.columns if "lag_" in c or "roll_" in c or "diff" in c or "rel_change" in c
    ]
    out = out.dropna(subset=feat_cols).reset_index(drop=True)

    store_put(run_id, "feature_data", out)
    logger.info("features_built", rows=len(out), feature_cols=len(feat_cols))
    n_feat, n_rows = len(feat_cols), len(out)
    return {
        "data_refs": {**state.get("data_refs", {}), "feature_data": "feature_data"},
        "findings": [f"Built {n_feat} feature columns; {n_rows} usable rows after head-drop."],
    }
