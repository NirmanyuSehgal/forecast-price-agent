"use client";

import type { Evaluation } from "@/lib/types";
import { MetricCard } from "@/components/ui";

function fmt(value: unknown) {
  if (typeof value !== "number") return "—";
  return Number.isInteger(value) ? String(value) : value.toFixed(3);
}

export function EvaluationCards({ evaluation }: { evaluation: Evaluation }) {
  const lift = evaluation.pricing_lift_pct;
  return (
    <div className="grid grid-cols-2 gap-3 sm:grid-cols-4">
      <MetricCard
        label="Profit lift"
        value={typeof lift === "number" ? `${lift.toFixed(2)}%` : "—"}
        tone={
          typeof lift === "number"
            ? lift >= 0
              ? "positive"
              : "negative"
            : "neutral"
        }
      />
      <MetricCard label="Forecast SMAPE" value={fmt(evaluation.forecast_smape)} />
      <MetricCard label="Forecast RMSE" value={fmt(evaluation.forecast_rmse)} />
      <MetricCard label="Forecast MAE" value={fmt(evaluation.forecast_mae)} />
      <MetricCard label="Pinball" value={fmt(evaluation.forecast_pinball)} />
      <MetricCard
        label="Drift"
        value={evaluation.drift_flag ? "Flagged" : "OK"}
        tone={evaluation.drift_flag ? "warning" : "positive"}
      />
      <MetricCard label="PSI target" value={fmt(evaluation.psi_target)} />
      <MetricCard label="PSI price" value={fmt(evaluation.psi_price)} />
    </div>
  );
}
