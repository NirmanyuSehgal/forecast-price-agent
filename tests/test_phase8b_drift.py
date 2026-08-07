from __future__ import annotations

import numpy as np

from src.models.drift import (
    DriftTestResult,
    compute_drift,
    compute_feature_drift,
    ks_test,
    psi,
)


def test_psi_identical_is_zero():
    rng = np.random.default_rng(42)
    data = rng.normal(10, 2, 500)
    assert psi(data, data) < 0.01


def test_psi_detects_shift():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, 500)
    mon = rng.normal(12, 2, 500)
    assert psi(ref, mon) > 0.1


def test_psi_detects_big_shift():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, 500)
    mon = rng.normal(15, 2, 500)
    assert psi(ref, mon) > 0.5


def test_ks_accepts_same_distribution():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, 500)
    stat, pval = ks_test(ref, ref)
    assert stat < 0.05
    assert pval > 0.05


def test_ks_rejects_different_distribution():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, 500)
    mon = rng.normal(14, 2, 500)
    stat, pval = ks_test(ref, mon)
    assert stat > 0.1
    assert pval < 0.05


def test_compute_drift_none_for_same():
    rng = np.random.default_rng(42)
    data = rng.normal(10, 2, 500)
    result = compute_drift(data, data)
    assert result.severity == "none"
    assert result.drift_detected is False


def test_compute_drift_significant_for_large_shift():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, 500)
    mon = rng.normal(15, 2, 500)
    result = compute_drift(ref, mon)
    assert result.severity == "significant"
    assert result.drift_detected is True


def test_compute_drift_moderate():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, 1000)
    mon = rng.normal(10.8, 2, 1000)
    result = compute_drift(ref, mon)
    assert result.psi > 0.0
    assert result.ks_pvalue > 0.0


def test_compute_feature_drift():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, (500, 3))
    mon = rng.normal(12, 2, (500, 3))
    result = compute_feature_drift(ref, mon, ["price", "promo", "temperature"])
    assert len(result) == 3
    for name in ["price", "promo", "temperature"]:
        assert result[name] > 0.0


def test_drift_result_dataclass():
    r = DriftTestResult(
        psi=0.05,
        ks_statistic=0.03,
        ks_pvalue=0.9,
        drift_detected=False,
        severity="none",
    )
    assert r.psi == 0.05
    assert r.drift_detected is False


def test_psi_empty_arrays():
    assert psi(np.array([]), np.array([])) == 0.0


def test_psi_quantile_mode():
    rng = np.random.default_rng(42)
    ref = rng.normal(10, 2, 500)
    mon = rng.normal(12, 2, 500)
    psi_fixed = psi(ref, mon, mode="fixed")
    psi_quant = psi(ref, mon, mode="quantile")
    assert psi_fixed > 0.0
    assert psi_quant > 0.0


def test_evaluation_result_has_drift_fields():
    from src.models.evaluation import EvaluationResult

    r = EvaluationResult(
        forecast_smape=10.0,
        forecast_rmse=5.0,
        forecast_mae=3.0,
        forecast_pinball=2.0,
        pricing_lift_pct=5.0,
        baseline_mae=3.0,
        n_windows=2,
        drift_flag=False,
        psi_target=0.05,
        psi_price=0.03,
        psi_promo=0.01,
        ks_pvalue=0.8,
        drift_severity="none",
    )
    assert r.drift_severity == "none"
    assert r.ks_pvalue == 0.8
