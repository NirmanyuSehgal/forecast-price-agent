from __future__ import annotations

import pandas as pd

from src.agents.supervisor import supervisor_should_publish
from src.graph import build_phase5_graph
from src.models import ScenarioSimulator
from src.utils.run_store import clear, get


def _base_state():
    from src.config_loader import load_connector_config, load_domain_config

    cfg = load_connector_config()
    dom = load_domain_config()
    return {
        "run_id": "p5",
        "domain": dom.domain,
        "connector_config": cfg.model_dump(),
        "domain_config": dom.model_dump(),
        "error_count": 0,
        "messages": [],
        "findings": [],
        "errors": [],
        "data_refs": {},
        "horizon": 14,
        "quantiles": [0.1, 0.5, 0.9],
        "covariates": ["promo", "price", "temperature", "competitor_price"],
        "forecast_models": ["lightgbm"],
        "lags": [1, 7, 14, 28],
        "rolling": [7, 14, 28],
        "start": None,
        "end": None,
        "constraints": dom.constraints,
    }


def test_supervisor_routing():
    good = {"error_count": 0, "prices": {"total_profit_lift_pct": 12.0}}
    assert supervisor_should_publish(good) == "publish"
    # errors block publish
    assert supervisor_should_publish({"error_count": 1, "prices": {}}) == "skip_publish"
    # large negative lift blocks publish
    assert (
        supervisor_should_publish({"error_count": 0, "prices": {"total_profit_lift_pct": -20.0}})
        == "skip_publish"
    )


def test_simulation_compares_scenario_to_baseline():
    sim = ScenarioSimulator(cost_pct_of_price=0.6)
    forecast_point = {"E000": [100.0] * 14}
    base_price = {"E000": 10.0}
    elasticity = {"E000": 1.5}
    # scenario: raise price 10% -> demand falls, profit may rise (inelastic)
    scenario = {"E000": [11.0] * 14}
    ts_list = [str(pd.Timestamp("2025-01-01") + pd.Timedelta(days=i)) for i in range(14)]
    res = sim.simulate(
        forecast_point, ts_list, elasticity, base_price, scenario, promo_uplift={"E000": 0.0}
    )
    assert res.total_scenario_profit != res.total_baseline_profit
    assert res.lift_pct is not None


def test_phase5_full_flow_with_hitl_approve():
    clear("p5")
    app = build_phase5_graph(hitl=True)
    cfg = {"configurable": {"thread_id": "p5"}}
    # run until the HITL interrupt before 'publish'
    app.invoke(_base_state(), config=cfg)
    # verify interrupt state: prices computed, not yet published
    st = app.get_state(cfg)
    assert st.next == ("publish",)
    assert get("p5", "prices") is not None
    assert get("p5", "approved_prices") is None

    # human approves -> update state and resume
    approval = {"approval": {"approved": True, "reviewer": "alice", "reason": "looks good"}}
    app.update_state(cfg, approval)
    for _ in app.stream(None, config=cfg):
        pass
    approved = get("p5", "approved_prices")
    assert approved is not None
    assert approved["approved"] is True
    assert approved["applied_at"] is not None


def test_phase5_full_flow_skip_publish_on_error():
    clear("p5b")
    st0 = _base_state()
    st0["run_id"] = "p5b"
    st0["error_count"] = 1  # force supervisor to skip publish
    app = build_phase5_graph(hitl=True)
    cfg = {"configurable": {"thread_id": "p5b"}}
    app.invoke(st0, config=cfg)
    # no interrupt -> went straight to END; nothing published
    assert get("p5b", "approved_prices") is None
