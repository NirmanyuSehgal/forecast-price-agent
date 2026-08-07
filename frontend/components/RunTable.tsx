"use client";

import Link from "next/link";

import type { Run } from "@/lib/types";
import { EmptyState, RunStatusBadge, Table } from "@/components/ui";

function formatDate(iso?: string | null) {
  if (!iso) return "—";
  return new Date(iso).toLocaleString(undefined, {
    dateStyle: "medium",
    timeStyle: "short",
  });
}

export function RunTable({ runs }: { runs: Run[] }) {
  if (runs.length === 0) {
    return (
      <EmptyState>
        No runs yet. Use the button above to start your first optimization.
      </EmptyState>
    );
  }

  return (
    <Table columns={["Run", "Domain", "Status", "Store", "Started"]}>
      {runs.map((r) => (
        <tr
          key={r.run_id}
          className="border-b border-slate-800/60 hover:bg-slate-900/40"
        >
          <td className="px-3 py-2.5">
            <Link
              href={`/runs/${r.run_id}`}
              className="font-mono text-sm text-emerald-400 hover:underline"
            >
              {r.run_id}
            </Link>
          </td>
          <td className="px-3 py-2.5 text-sm capitalize text-slate-300">
            {r.domain}
          </td>
          <td className="px-3 py-2.5">
            <RunStatusBadge status={r.status} />
          </td>
          <td className="px-3 py-2.5 text-sm text-slate-400">
            {r.store_id ?? "—"}
          </td>
          <td className="px-3 py-2.5 text-sm text-slate-400">
            {formatDate(r.started_at)}
          </td>
        </tr>
      ))}
    </Table>
  );
}
