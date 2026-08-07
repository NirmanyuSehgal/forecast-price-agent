"use client";

import { useQuery } from "@tanstack/react-query";
import { useState } from "react";

import { Button, EmptyState, ErrorBox, Spinner } from "@/components/ui";
import { ApiError, api } from "@/lib/api";
import type { ArtifactResponse } from "@/lib/types";

export const ARTIFACT_KEYS = [
  "raw_data",
  "feature_data",
  "prices",
  "evaluation",
  "approved_prices",
] as const;

export const ARTIFACT_LABELS: Record<string, string> = {
  raw_data: "Raw data",
  feature_data: "Features",
  prices: "Prices",
  evaluation: "Evaluation",
  approved_prices: "Approved",
};

function cellValue(value: unknown): string {
  if (value === null || value === undefined) return "";
  if (typeof value === "object") return JSON.stringify(value);
  return String(value);
}

function DataTable({ data, label }: { data: Array<Record<string, unknown>>; label: string }) {
  if (!data.length) {
    return <EmptyState>No rows in {label}.</EmptyState>;
  }
  const columns = Object.keys(data[0] ?? {});
  return (
    <div>
      <div className="mb-2 text-xs text-slate-500">
        {data.length} rows · showing first 100
      </div>
      <div className="overflow-x-auto rounded-lg border border-slate-800">
        <table className="w-full text-left text-sm">
          <thead className="bg-slate-900">
            <tr>
              {columns.map((c) => (
                <th
                  key={c}
                  className="whitespace-nowrap border-b border-slate-800 px-3 py-2 text-xs font-semibold uppercase tracking-wide text-slate-500"
                >
                  {c}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {data.slice(0, 100).map((row, i) => (
              <tr key={i} className="border-b border-slate-800/60">
                {columns.map((c) => (
                  <td
                    key={c}
                    className="max-w-[240px] truncate px-3 py-2 text-slate-300"
                  >
                    {cellValue(row[c])}
                  </td>
                ))}
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}

export function ArtifactViewer({
  runId,
  initialKey,
}: {
  runId: string;
  initialKey?: (typeof ARTIFACT_KEYS)[number];
}) {
  const [key, setKey] = useState<(typeof ARTIFACT_KEYS)[number]>(
    initialKey ?? "raw_data",
  );
  const artifact = useQuery({
    queryKey: ["artifact", runId, key],
    queryFn: () => api.getArtifact(runId, key),
  });

  const response = artifact.data as ArtifactResponse | undefined;
  const rows = response?.data ?? [];

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap gap-1.5">
        {ARTIFACT_KEYS.map((k) => (
          <Button
            key={k}
            variant={key === k ? "primary" : "neutral"}
            className="px-3 py-1.5 text-xs"
            onClick={() => setKey(k)}
          >
            {ARTIFACT_LABELS[k] ?? k}
          </Button>
        ))}
      </div>

      {artifact.isLoading ? (
        <div className="flex justify-center py-10">
          <Spinner className="size-6 text-slate-500" />
        </div>
      ) : artifact.isError ? (
        artifact.error instanceof ApiError && artifact.error.status === 404 ? (
          <EmptyState>
            This artifact was not persisted for this run. Evaluation and
            recommended prices are available in the sections above.
          </EmptyState>
        ) : (
          <ErrorBox error={artifact.error} onRetry={() => artifact.refetch()} />
        )
      ) : (
        <DataTable data={rows} label={key} />
      )}
    </div>
  );
}
