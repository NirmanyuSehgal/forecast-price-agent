from __future__ import annotations

from dataclasses import dataclass, field

import numpy as np
from scipy import stats


@dataclass
class DriftTestResult:
    """Result of distribution drift tests between reference and monitored data."""

    psi: float
    ks_statistic: float
    ks_pvalue: float
    drift_detected: bool
    severity: str  # "none" | "moderate" | "significant"
    drifted_features: dict[str, float] = field(default_factory=dict)
    metadata: dict = field(default_factory=dict)


def psi(
    reference: np.ndarray,
    monitored: np.ndarray,
    bins: int = 10,
    mode: str = "fixed",
    epsilon: float = 1e-4,
) -> float:
    """Population Stability Index between two distributions.

    PSI < 0.1: no significant change.
    0.1 <= PSI < 0.2: moderate drift.
    PSI >= 0.2: significant drift.
    """
    reference = np.asarray(reference, dtype=float).flatten()
    monitored = np.asarray(monitored, dtype=float).flatten()

    if len(reference) < 2 or len(monitored) < 2:
        return 0.0

    if mode == "fixed":
        min_val = min(reference.min(), monitored.min())
        max_val = max(reference.max(), monitored.max())
        if min_val == max_val:
            return 0.0
        bin_edges = np.linspace(min_val, max_val, bins + 1)
    elif mode == "quantile":
        bin_edges = np.quantile(reference, np.linspace(0, 1, bins + 1))
        bin_edges[0] = min(reference.min(), monitored.min()) - epsilon
        bin_edges[-1] = max(reference.max(), monitored.max()) + epsilon
    else:
        raise ValueError(f"Unknown mode: {mode}")

    ref_counts, _ = np.histogram(reference, bins=bin_edges)
    mon_counts, _ = np.histogram(monitored, bins=bin_edges)

    ref_pct = ref_counts / ref_counts.sum()
    mon_pct = mon_counts / mon_counts.sum()

    ref_pct = np.where(ref_pct == 0, epsilon, ref_pct)
    mon_pct = np.where(mon_pct == 0, epsilon, mon_pct)

    psi_values = (mon_pct - ref_pct) * np.log(mon_pct / ref_pct)
    return float(psi_values.sum())


def ks_test(
    reference: np.ndarray,
    monitored: np.ndarray,
) -> tuple[float, float]:
    """Kolmogorov-Smirnov two-sample test.

    Returns (statistic, p-value).
    """
    reference = np.asarray(reference, dtype=float).flatten()
    monitored = np.asarray(monitored, dtype=float).flatten()

    if len(reference) < 2 or len(monitored) < 2:
        return 0.0, 1.0

    result = stats.ks_2samp(reference, monitored)
    return float(result.statistic), float(result.pvalue)


def compute_drift(
    reference: np.ndarray,
    monitored: np.ndarray,
    psi_threshold: float = 0.1,
    ks_alpha: float = 0.05,
) -> DriftTestResult:
    """Run both PSI and KS tests and produce a combined drift assessment."""
    psi_val = psi(reference, monitored)
    ks_stat, ks_pval = ks_test(reference, monitored)

    if psi_val >= 0.2 or ks_pval < ks_alpha:
        severity = "significant"
        drift = True
    elif psi_val >= psi_threshold or ks_pval < 0.1:
        severity = "moderate"
        drift = True
    else:
        severity = "none"
        drift = False

    return DriftTestResult(
        psi=psi_val,
        ks_statistic=ks_stat,
        ks_pvalue=ks_pval,
        drift_detected=drift,
        severity=severity,
    )


def compute_feature_drift(
    reference_df: np.ndarray,
    monitored_df: np.ndarray,
    feature_names: list[str],
    psi_threshold: float = 0.1,
) -> dict[str, float]:
    """Per-feature PSI breakdown (Characteristic Stability Index)."""
    result: dict[str, float] = {}
    n_features = reference_df.shape[1] if reference_df.ndim == 2 else 0
    for i, name in enumerate(feature_names):
        if i < n_features:
            result[name] = psi(reference_df[:, i], monitored_df[:, i])
        else:
            result[name] = 0.0
    return result
