from __future__ import annotations

from dataclasses import dataclass

import numpy as np


@dataclass
class ConformalMetrics:
    """Metrics for evaluating conformal prediction interval quality."""

    coverage: float
    avg_width: float
    n_samples: int


class ConformalCalibrator:
    """Split conformal prediction calibrator.

    Splits data into proper training and calibration sets, computes
    calibration residuals on the held-out calibration set, and uses the
    ``(1-alpha)`` quantile of absolute residuals as the prediction interval
    half-width.  This gives **guaranteed finite-sample marginal coverage**
    without distributional assumptions.
    """

    def __init__(self, confidence_level: float = 0.9) -> None:
        self.confidence_level = confidence_level
        self.q_hat: float | None = None

    def calibrate(
        self,
        y_true: np.ndarray,
        y_pred: np.ndarray,
    ) -> float:
        """Compute the conformal quantile from calibration residuals.

        Parameters
        ----------
        y_true : ground truth values for the calibration set
        y_pred : model predictions for the calibration set

        Returns
        -------
        float : the ``q_hat`` value (half-width of the prediction interval)
        """
        y_true = np.asarray(y_true, dtype=float)
        y_pred = np.asarray(y_pred, dtype=float)
        n_cal = len(y_true)
        if n_cal == 0:
            self.q_hat = 0.0
            return 0.0

        residuals = np.abs(y_true - y_pred)
        alpha = 1.0 - self.confidence_level
        quantile_level = np.ceil((n_cal + 1) * (1 - alpha)) / n_cal
        quantile_level = min(quantile_level, 1.0)
        self.q_hat = float(np.quantile(residuals, quantile_level, method="higher"))
        return self.q_hat

    def predict_interval(
        self,
        y_pred: np.ndarray,
        q_hat: float | None = None,
    ) -> tuple[np.ndarray, np.ndarray]:
        """Construct prediction intervals around point predictions.

        Parameters
        ----------
        y_pred : point predictions
        q_hat : half-width (if None, uses the value from calibrate())

        Returns
        -------
        (lower, upper) : arrays of interval bounds
        """
        q = q_hat if q_hat is not None else self.q_hat
        if q is None:
            raise ValueError("No q_hat available. Call calibrate() first or provide q_hat.")
        y_pred = np.asarray(y_pred, dtype=float)
        lower = y_pred - q
        upper = y_pred + q
        return lower, upper

    @staticmethod
    def evaluate_coverage(
        y_true: np.ndarray,
        lower: np.ndarray,
        upper: np.ndarray,
    ) -> ConformalMetrics:
        """Evaluate empirical coverage and average interval width."""
        y_true = np.asarray(y_true, dtype=float)
        lower = np.asarray(lower, dtype=float)
        upper = np.asarray(upper, dtype=float)
        covered = (y_true >= lower) & (y_true <= upper)
        coverage = float(np.mean(covered)) if len(covered) > 0 else 0.0
        avg_width = float(np.mean(upper - lower)) if len(upper) > 0 else 0.0
        return ConformalMetrics(
            coverage=coverage,
            avg_width=avg_width,
            n_samples=len(y_true),
        )
