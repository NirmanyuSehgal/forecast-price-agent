from __future__ import annotations

import numpy as np
import pandas as pd

from src.models import ElasticityEstimator, PriceOptimizer
from src.utils.run_store import clear, put


def _make_history(n_entities: int = 3, days: int = 120, seed: int = 3) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    rows = []
    dates = pd.date_range("2024-01-01", periods=days, freq="D")
    for e in range(n_entities):
        base_p = rng.uniform(9, 11)
        base_q = 200 + rng.uniform(-30, 30)
        for i, d in enumerate(dates):
            # price varies; demand responds with elasticity ~ -1.5
            price = base_p * (1 + 0.05 * np.sin(2 * np.pi * i / 30))
            promo = float(rng.integers(0, 2))
            target = base_q * (price / base_p) ** (-1.5) * (1 + 0.3 * promo) + rng.normal(0, 3)
            rows.append(
                {
                    "entity_id": f"E{e:03d}",
                    "timestamp": d,
                    "target": float(max(target, 1.0)),
                    "price": float(price),
                    "promo": promo,
                }
            )
    return pd.DataFrame(rows)


def test_elasticity_estimator_recovers_sign_and_magnitude():
    hist = _make_history()
    res = ElasticityEstimator(method="ols").fit(hist)
    assert len(res.entity_ids) == 3
    for ent in res.entity_ids:
        # own-price elasticity should be positive (we store elasticity = -slope)
        assert res.elasticity[ent] > 0.5
        assert res.r_squared[ent] > 0.5
    # promo uplift should be positive
    assert all(v >= 0 for v in res.promo_uplift.values())


def test_optimizer_increases_profit_within_constraints():
    hist = _make_history()
    elas = ElasticityEstimator().fit(hist)
    opt = PriceOptimizer(
        cost_pct_of_price=0.6,
        price_min_pct=0.7,
        price_max_pct=1.3,
        max_abs_change_pct=0.15,
        margin_floor=0.2,
    )
    forecast_point = {ent: [elas.base_price[ent] * 0.9] * 14 for ent in elas.entity_ids}
    res = opt.optimize(
        forecast_point=forecast_point,
        forecast_ts=[str(pd.Timestamp("2025-01-01") + pd.Timedelta(days=i)) for i in range(14)],
        elasticity=elas.elasticity,
        base_price=elas.base_price,
        promo_uplift=elas.promo_uplift,
    )
    # optimizer should not lower total profit vs baseline
    lift = res.metadata["total_profit_lift_pct"]
    assert lift >= -1e-6
    # constraints respected per entity/step
    for ent in res.entity_ids:
        base = elas.base_price[ent]
        prices = res.recommended_price[ent]
        for _i, p in enumerate(prices):
            assert base * 0.7 - 1e-6 <= p <= base * 1.3 + 1e-6
            assert (p - 0.6 * base) / p >= 0.2 - 1e-6
        for step in range(1, len(prices)):
            assert abs(prices[step] - prices[step - 1]) <= 0.15 * base + 1e-6


def test_phase4_node_flow_end_to_end():
    from src.agents.elasticity import elasticity_node
    from src.agents.optimizer import optimizer_node

    hist = _make_history(n_entities=3, days=200)
    run_id = "p4-test"
    clear(run_id)
    put(run_id, "raw_data", hist)

    # build a tiny forecast result (DataFrame entity x timestamp)
    entities = [f"E{e:03d}" for e in range(3)]
    ts = [pd.Timestamp("2025-01-01") + pd.Timedelta(days=i) for i in range(14)]
    forecast_point = pd.DataFrame(
        {str(t): [100.0 + j for j in range(3)] for j, t in enumerate(ts)}, index=entities
    )

    class _FR:
        point = forecast_point
        timestamps = ts
        entity_ids = entities
        model_name = "stub"

    put(run_id, "forecast", _FR())

    st = {
        "run_id": run_id,
        "domain": "retail",
        "data_refs": {"raw_data": "raw_data"},
        "error_count": 0,
        "findings": [],
        "errors": [],
    }
    e_out = elasticity_node(st)
    assert e_out["error_count"] == 0, e_out.get("errors")
    o_out = optimizer_node({**st, "elasticity": e_out["elasticity"], "data_refs": st["data_refs"]})
    # optimizer reads elasticity from run store, not state; pass via store only
    o_out = optimizer_node({**st})
    assert o_out["error_count"] == 0, o_out.get("errors")
    assert "prices" in o_out
    assert o_out["prices"]["total_profit_lift_pct"] is not None
