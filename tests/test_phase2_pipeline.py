from __future__ import annotations

from src.config_loader import load_connector_config, load_domain_config
from src.graph import build_phase2_graph
from src.utils.run_store import get as store_get


def _initial_state():
    conn = load_connector_config("config/connectors.yaml")
    dom = load_domain_config("config/domains/retail.yaml")
    return {
        "run_id": "test-run",
        "domain": dom.domain,
        "connector_config": conn.model_dump(),
        "domain_config": dom.model_dump(),
        "error_count": 0,
        "messages": [],
        "findings": [],
        "errors": [],
        "data_refs": {},
    }


def test_phase2_pipeline_runs_end_to_end():
    app = build_phase2_graph()
    cfg = {"configurable": {"thread_id": "t1"}}
    out = app.invoke(_initial_state(), config=cfg)

    assert out["data_refs"].get("raw_data") is not None
    assert out["quality_report"]["passed"] is True
    assert out["data_refs"].get("feature_data") is not None

    raw = store_get("test-run", out["data_refs"]["raw_data"])
    feat = store_get("test-run", out["data_refs"]["feature_data"])
    assert raw is not None and feat is not None

    assert any("target_lag_" in c for c in feat.columns)
    assert any("target_roll_mean_" in c for c in feat.columns)
    assert "day_of_week" in feat.columns
    # head rows dropped due to lag/rolling NaN
    assert len(feat) < len(raw)


def test_phase2_missing_raw_data_is_handled():
    # Run only data_quality on empty store to confirm graceful error
    from src.agents import data_quality_node

    res = data_quality_node({"run_id": "t2", "data_refs": {}, "error_count": 0})
    assert res["error_count"] == 1
    assert any("no raw_data" in e for e in res["errors"])
