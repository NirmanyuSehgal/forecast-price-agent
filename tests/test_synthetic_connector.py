from __future__ import annotations

import pandas as pd

from src.config_loader import load_connector_config, load_domain_config
from src.connectors import SyntheticConnector


def test_synthetic_fetch_schema_and_reproducibility():
    cfg = load_connector_config("config/connectors.yaml")
    dom = load_domain_config("config/domains/retail.yaml")

    conn = SyntheticConnector.from_config(cfg, dom)
    frame = conn.fetch()
    df = frame.validate_schema()

    assert frame.domain == "retail"
    assert frame.frequency == "D"
    assert list(df.columns)[:3] == ["entity_id", "timestamp", "target"]
    for cov in dom.covariates:
        assert cov in df.columns
    assert df["entity_id"].nunique() == cfg.sources["synthetic"].n_entities
    assert pd.api.types.is_datetime64_any_dtype(df["timestamp"])

    # reproducibility: second fetch with same seed yields identical values
    df2 = conn.fetch().data
    assert df["target"].round(6).equals(df2["target"].round(6))


def test_synthetic_range_subset():
    cfg = load_connector_config("config/connectors.yaml")
    dom = load_domain_config("config/domains/retail.yaml")
    conn = SyntheticConnector.from_config(cfg, dom)
    frame = conn.fetch(start=pd.Timestamp("2024-01-01"), end=pd.Timestamp("2024-01-10"))
    assert frame.data["timestamp"].min() == pd.Timestamp("2024-01-01")
    assert frame.data["timestamp"].max() == pd.Timestamp("2024-01-10")
