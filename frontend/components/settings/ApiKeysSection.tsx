"use client";

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { useState } from "react";

import { Button, Card, EmptyState, ErrorBox, Field, Select, Spinner } from "@/components/ui";
import { api } from "@/lib/api";
import type { Role } from "@/lib/types";

const ROLES: Role[] = ["viewer", "analyst", "approver"];

export function ApiKeysSection() {
  const queryClient = useQueryClient();
  const [role, setRole] = useState<Role>("analyst");
  const [label, setLabel] = useState("");
  const [created, setCreated] = useState<string | null>(null);

  const keys = useQuery({ queryKey: ["api-keys"], queryFn: api.listApiKeys });

  const create = useMutation({
    mutationFn: () => api.createApiKey(role, label || undefined),
    onSuccess: (res) => {
      setCreated(res.api_key);
      setLabel("");
      queryClient.invalidateQueries({ queryKey: ["api-keys"] });
    },
  });

  const revoke = useMutation({
    mutationFn: (keyHash: string) => api.revokeApiKey(keyHash),
    onSuccess: () => queryClient.invalidateQueries({ queryKey: ["api-keys"] }),
  });

  return (
    <Card title="API keys">
      <p className="mb-4 text-sm text-slate-400">
        Programmatic access for your own tooling. Keys inherit a role and are
        shown once at creation.
      </p>

      <form
        className="mb-6 flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          create.mutate();
        }}
      >
        <Field label="Role">
          <Select
            value={role}
            onChange={(e) => setRole(e.target.value as Role)}
          >
            {ROLES.map((r) => (
              <option key={r} value={r}>
                {r}
              </option>
            ))}
          </Select>
        </Field>
        <Field label="Label (optional)">
          <input
            className="w-56 rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-slate-100 placeholder:text-slate-600 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
            placeholder="e.g. nightly-batch"
            value={label}
            onChange={(e) => setLabel(e.target.value)}
          />
        </Field>
        <Button type="submit" loading={create.isPending}>
          Create key
        </Button>
      </form>

      {create.isError && (
        <div className="mb-4">
          <ErrorBox error={create.error} />
        </div>
      )}

      {created && (
        <div className="mb-6 rounded-lg border border-emerald-500/30 bg-emerald-500/10 p-4 text-sm">
          <div className="mb-1 font-medium text-emerald-200">
            New key (copy it now — it won&apos;t be shown again)
          </div>
          <div className="flex items-center gap-2">
            <code className="min-w-0 flex-1 break-all rounded bg-slate-950 px-3 py-2 font-mono text-xs text-emerald-300">
              {created}
            </code>
            <Button
              variant="neutral"
              onClick={() => navigator.clipboard?.writeText(created)}
            >
              Copy
            </Button>
          </div>
        </div>
      )}

      {keys.isLoading ? (
        <div className="flex justify-center py-8">
          <Spinner className="size-5 text-slate-500" />
        </div>
      ) : keys.isError ? (
        <EmptyState>Could not load API keys.</EmptyState>
      ) : (keys.data ?? []).length === 0 ? (
        <EmptyState>No API keys yet.</EmptyState>
      ) : (
        <ul className="divide-y divide-slate-800">
          {(keys.data ?? []).map((k) => (
            <li
              key={k.key_hash}
              className="flex items-center justify-between gap-3 py-3"
            >
              <div className="min-w-0">
                <div className="text-sm text-slate-200">
                  {k.label ?? k.key_hash.slice(0, 12) + "…"}
                </div>
                <div className="text-xs text-slate-500">
                  {k.role} · created {new Date(k.created_at).toLocaleDateString()}
                </div>
              </div>
              <Button
                variant="ghost"
                className="text-rose-300 hover:bg-rose-500/10"
                disabled={revoke.isPending}
                onClick={() => revoke.mutate(k.key_hash)}
              >
                Revoke
              </Button>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
