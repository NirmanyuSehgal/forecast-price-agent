"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useRouter } from "next/navigation";

import { NewRunForm } from "@/components/NewRunForm";
import { RunTable } from "@/components/RunTable";
import { Card, ErrorBox, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

export default function DashboardPage() {
  const queryClient = useQueryClient();
  const router = useRouter();

  const runs = useQuery({
    queryKey: ["runs"],
    queryFn: api.listRuns,
    refetchInterval: (query) => {
      const data = query.state.data as
        | Array<{ status: string }>
        | undefined;
      return data?.some((r) => r.status === "running") ? 3000 : false;
    },
  });

  const scheduler = useQuery({
    queryKey: ["scheduler"],
    queryFn: api.schedulerStatus,
  });

  const create = useMutation({
    mutationFn: (domain: string | undefined) => api.createRun(domain),
    onSuccess: (run) => {
      queryClient.invalidateQueries({ queryKey: ["runs"] });
      router.push(`/runs/${run.run_id}`);
    },
  });

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-end justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-slate-100">Runs</h1>
          <p className="mt-1 text-sm text-slate-500">
            Demand forecasts, elasticity, and optimized prices for your stores.
          </p>
        </div>
        <NewRunForm
          loading={create.isPending}
          onSubmit={(domain) => create.mutate(domain)}
        />
      </div>

      {scheduler.data?.enabled && (
        <div className="flex items-center gap-2 rounded-lg border border-sky-500/30 bg-sky-500/10 px-4 py-2.5 text-sm text-sky-200">
          <span className="size-2 rounded-full bg-sky-400" />
          Nightly scheduler is enabled
          {scheduler.data.cron ? (
            <span className="font-mono text-xs text-sky-400">
              ({scheduler.data.cron})
            </span>
          ) : null}
          {scheduler.data.next_run ? (
            <span className="ml-auto text-xs text-sky-400">
              Next: {new Date(scheduler.data.next_run).toLocaleString()}
            </span>
          ) : null}
        </div>
      )}

      <Card title="Run history">
        {runs.isLoading ? (
          <div className="flex justify-center py-10">
            <Spinner className="size-6 text-slate-500" />
          </div>
        ) : runs.isError ? (
          <ErrorBox error={runs.error} onRetry={() => runs.refetch()} />
        ) : (
          <RunTable runs={runs.data ?? []} />
        )}
      </Card>

      {create.isError && <ErrorBox error={create.error} />}
    </div>
  );
}
