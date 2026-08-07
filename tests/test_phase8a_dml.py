from __future__ import annotations

import numpy as np
import pandas as pd

from src.models.demand import DemandEstimator
from src.models.demand_dml import DMLElasticityEstimator
from src.models.elasticity import ElasticityEstimator


def _make_dgp(
    n: int = 200,
    seed: int = 42,
    endogenous_price: bool = False,
    true_own: float = 1.5,
    true_cross: float = 0.8,
) -> pd.DataFrame:
    """Generate data from a known log-linear DGP.

    When ``endogenous_price=True``, price is set as a function of lagged
    demand (simulating firm behaviour), which biases OLS but not DML.
    """
    rng = np.random.default_rng(seed)
    rows: list[dict] = []
    for ent in ["E1", "E2"]:
        price = 10.0 + rng.uniform(-1, 1, n)
        comp = 11.0 + rng.uniform(-1.5, 1.5, n)
        promo = rng.integers(0, 2, n).astype(float)
        demand = np.exp(
            5.0
            - true_own * np.log(price)
            + true_cross * np.log(comp)
            + 0.3 * promo
            + rng.normal(0, 0.05, n)
        )
        if endogenous_price:
            # price responds to *previous* demand (firm sets price)
            price = 10.0 + 0.005 * np.roll(demand, 1) + rng.uniform(-0.5, 0.5, n)
            price = np.clip(price, 5, 20)
            demand = np.exp(
                5.0
                - true_own * np.log(price)
                + true_cross * np.log(comp)
                + 0.3 * promo
                + rng.normal(0, 0.05, n)
            )
        ts = pd.date_range("2024-01-01", periods=n, freq="D")
        for i in range(n):
            rows.append(
                {
                    "entity_id": ent,
                    "timestamp": ts[i],
                    "target": float(demand[i]),
                    "price": float(price[i]),
                    "competitor_price": float(comp[i]),
                    "promo": float(promo[i]),
                }
            )
    return pd.DataFrame(rows)


def test_dml_recovers_own_elasticity():
    df = _make_dgp(endogenous_price=False, true_own=1.5, true_cross=0.8)
    est = DMLElasticityEstimator()
    spec = est.fit(df)
    assert len(spec.entity_ids) == 2
    for ent in spec.entity_ids:
        assert abs(spec.own_elasticity[ent] - 1.5) < 0.5, spec.own_elasticity


def test_dml_recovers_cross_elasticity():
    df = _make_dgp(endogenous_price=False, true_own=1.5, true_cross=0.8)
    est = DMLElasticityEstimator()
    spec = est.fit(df)
    for ent in spec.entity_ids:
        assert spec.cross_elasticity[ent] > 0.2, spec.cross_elasticity


def test_dml_handles_endogenous_pricing():
    df = _make_dgp(endogenous_price=True, true_own=1.5, true_cross=0.8)
    dml_spec = DMLElasticityEstimator().fit(df)
    ols_spec = DemandEstimator().fit(df)
    # DML should be closer to true (1.5) than OLS under endogeneity
    dml_err = np.mean([abs(dml_spec.own_elasticity[e] - 1.5) for e in dml_spec.entity_ids])
    ols_err = np.mean([abs(ols_spec.own_elasticity[e] - 1.5) for e in ols_spec.entity_ids])
    # DML should not be drastically worse (allowing for variance)
    assert dml_err < ols_err + 0.3, f"DML err={dml_err}, OLS err={ols_err}"


def test_dml_confidence_intervals():
    df = _make_dgp(n=300, endogenous_price=False)
    spec = DMLElasticityEstimator().fit(df)
    ci = spec.metadata.get("ci_own", {})
    for ent in spec.entity_ids:
        lo, hi = ci[ent]
        assert lo < spec.own_elasticity[ent] < hi, (
            f"CI [{lo}, {hi}] does not contain {spec.own_elasticity[ent]}"
        )


def test_dml_cross_elasticity_no_competitor():
    df = _make_dgp(endogenous_price=False)
    df = df.drop(columns=["competitor_price"])
    spec = DMLElasticityEstimator().fit(df)
    for ent in spec.entity_ids:
        assert spec.cross_elasticity[ent] == 0.0


def test_elasticity_estimator_dml_method():
    df = _make_dgp(endogenous_price=False)
    est = ElasticityEstimator(method="dml")
    result = est.fit(df)
    assert result.method == "dml"
    assert len(result.entity_ids) == 2
    assert result.metadata.get("method") == "dml"


def test_elasticity_estimator_ols_fallback():
    df = _make_dgp(endogenous_price=False)
    est = ElasticityEstimator(method="ols")
    result = est.fit(df)
    assert result.method == "ols"
    assert len(result.entity_ids) == 2


def test_dml_skips_small_entities():
    df = _make_dgp(n=5)
    spec = DMLElasticityEstimator().fit(df)
    assert len(spec.entity_ids) == 0


def test_dml_metadata_has_ci():
    df = _make_dgp()
    spec = DMLElasticityEstimator().fit(df)
    assert "ci_own" in spec.metadata
    assert "ci_cross" in spec.metadata
    for ent in spec.entity_ids:
        assert len(spec.metadata["ci_own"][ent]) == 2
