"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import Link from "next/link";
import { useParams, useRouter } from "next/navigation";

import { ArtifactViewer } from "@/components/ArtifactViewer";
import { EvaluationCards } from "@/components/EvaluationCards";
import { PriceTable } from "@/components/PriceTable";
import { Button, Card, ErrorBox, RunStatusBadge, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

export default function RunDetailPage() {
  const params = useParams<{ runId: string }>();
  const runId = params.runId;
  const router = useRouter();
  const queryClient = useQueryClient();

  const run = useQuery({
    queryKey: ["run", runId],
    queryFn: () => api.getRun(runId),
    refetchInterval: (query) =>
      query.state.data?.status === "running" ? 3000 : false,
  });

  const me = useQuery({ queryKey: ["me"], queryFn: api.me });

  const approve = useMutation({
    mutationFn: (approved: boolean) => api.approveRun(runId, approved),
    onSuccess: () => {
      queryClient.invalidateQueries({ queryKey: ["run", runId] });
      queryClient.invalidateQueries({ queryKey: ["runs"] });
    },
  });

  const remove = useMutation({
    mutationFn: () => api.deleteRun(runId),
    onSuccess: () => router.push("/dashboard"),
  });

  if (run.isLoading) {
    return (
      <div className="flex justify-center py-20">
        <Spinner className="size-8 text-slate-500" />
      </div>
    );
  }

  if (run.isError || !run.data) {
    return <ErrorBox error={run.error ?? new Error("Run not found.")} />;
  }

  const data = run.data;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <Link
            href="/dashboard"
            className="text-sm text-slate-500 hover:text-slate-300"
          >
            ← Runs
          </Link>
          <div className="mt-1 flex items-center gap-3">
            <h1 className="font-mono text-lg font-semibold text-slate-100">
              {data.run_id}
            </h1>
            <RunStatusBadge status={data.status} />
          </div>
          <p className="mt-1 text-sm text-slate-500">
            {data.store_id ?? "Default store"} · {data.domain} · started{" "}
            {data.started_at
              ? new Date(data.started_at).toLocaleString()
              : "—"}
          </p>
        </div>
        <div className="flex gap-2">
          {data.status === "awaiting_approval" && (
            <>
              <Button
                variant="danger"
                loading={approve.isPending}
                onClick={() => approve.mutate(false)}
              >
                Reject
              </Button>
              <Button
                loading={approve.isPending}
                onClick={() => approve.mutate(true)}
              >
                Approve prices
              </Button>
            </>
          )}
          {me.data?.role === "admin" && (
            <Button
              variant="danger"
              loading={remove.isPending}
              onClick={() => remove.mutate()}
            >
              Delete
            </Button>
          )}
        </div>
      </div>

      {approve.isError && <ErrorBox error={approve.error} />}

      {data.status === "awaiting_approval" && (
        <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 px-4 py-3 text-sm text-amber-200">
          This run finished with a drift alert or meaningful price change and is
          waiting for your approval before prices are applied.
        </div>
      )}

      {data.error && (
        <ErrorBox error={new Error(data.error)} onRetry={() => run.refetch()} />
      )}

      {data.evaluation && (
        <Card title="Model evaluation">
          <EvaluationCards evaluation={data.evaluation} />
        </Card>
      )}

      {data.prices && (
        <Card title="Recommended prices">
          <PriceTable prices={data.prices} />
        </Card>
      )}

      <Card title="Artifacts">
        <ArtifactViewer runId={runId} />
      </Card>

      {remove.isError && <ErrorBox error={remove.error} />}
    </div>
  );
}
