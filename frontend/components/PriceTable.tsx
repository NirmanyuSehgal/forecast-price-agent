"use client";

import type { PricesSummary } from "@/lib/types";
import { EmptyState, Table } from "@/components/ui";

function mean(arr: number[]) {
  return arr.length ? arr.reduce((a, b) => a + b, 0) / arr.length : 0;
}

function pct(a: number, b: number) {
  if (!b) return 0;
  return ((a - b) / Math.abs(b)) * 100;
}

export function PriceTable({
  prices,
  limit = 100,
}: {
  prices: PricesSummary;
  limit?: number;
}) {
  const entities = prices.entity_ids.slice(0, limit);
  if (entities.length === 0) {
    return <EmptyState>No pricing data for this run.</EmptyState>;
  }

  return (
    <div>
      <div className="mb-3 text-sm text-slate-400">
        Projected total profit lift:{" "}
        <span className="font-semibold text-emerald-400">
          {prices.total_profit_lift_pct.toFixed(2)}%
        </span>
        {prices.entity_ids.length > limit && (
          <span className="ml-2 text-xs text-slate-500">
            Showing first {limit} of {prices.entity_ids.length} entities
          </span>
        )}
      </div>
      <Table
        columns={["Entity", "Recommended price", "Expected profit", "Baseline profit", "Δ"]}
      >
        {entities.map((entity) => {
          const rec = mean(prices.recommended_price[entity] ?? []);
          const expected = mean(prices.expected_profit[entity] ?? []);
          const baseline = mean(prices.baseline_profit[entity] ?? []);
          const delta = pct(expected, baseline);
          return (
            <tr
              key={entity}
              className="border-b border-slate-800/60 hover:bg-slate-900/40"
            >
              <td className="px-3 py-2.5 font-mono text-sm text-slate-300">
                {entity}
              </td>
              <td className="px-3 py-2.5 text-sm">
                {rec ? `$${rec.toFixed(2)}` : "—"}
              </td>
              <td className="px-3 py-2.5 text-sm">
                {expected ? `$${expected.toFixed(2)}` : "—"}
              </td>
              <td className="px-3 py-2.5 text-sm text-slate-400">
                {baseline ? `$${baseline.toFixed(2)}` : "—"}
              </td>
              <td
                className={`px-3 py-2.5 text-sm ${delta >= 0 ? "text-emerald-400" : "text-rose-400"}`}
              >
                {delta ? `${delta.toFixed(2)}%` : "—"}
              </td>
            </tr>
          );
        })}
      </Table>
    </div>
  );
}
