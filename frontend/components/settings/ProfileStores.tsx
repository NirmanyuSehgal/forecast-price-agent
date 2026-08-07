"use client";

import { useQuery } from "@tanstack/react-query";

import { Card, EmptyState, Spinner } from "@/components/ui";
import { api } from "@/lib/api";

function str(value: unknown): string {
  if (value === null || value === undefined || value === "") return "—";
  return String(value);
}

export function ProfileSection() {
  const me = useQuery({ queryKey: ["me"], queryFn: api.me });
  const profile = useQuery({
    queryKey: ["merchant-profile"],
    queryFn: api.merchantProfile,
  });

  if (me.isLoading || profile.isLoading) {
    return (
      <Card title="Profile">
        <div className="flex justify-center py-8">
          <Spinner className="size-5 text-slate-500" />
        </div>
      </Card>
    );
  }

  const rows: Array<[string, string]> = [
    ["Email", str(me.data?.email)],
    ["Role", str(me.data?.role)],
    ["Merchant ID", str(profile.data?.merchant_id)],
    ["Company", str(profile.data?.company_name)],
    ["Plan", str(profile.data?.plan)],
    ["Active", profile.data?.is_active === false ? "No" : "Yes"],
  ];

  return (
    <Card title="Profile">
      <dl className="grid grid-cols-1 gap-x-8 gap-y-3 sm:grid-cols-2">
        {rows.map(([label, value]) => (
          <div key={label}>
            <dt className="text-xs uppercase tracking-wide text-slate-500">
              {label}
            </dt>
            <dd className="mt-0.5 text-sm text-slate-200">{value}</dd>
          </div>
        ))}
      </dl>
    </Card>
  );
}

export function StoresSection() {
  const stores = useQuery({
    queryKey: ["stores"],
    queryFn: api.merchantStores,
  });

  return (
    <Card title="Stores">
      {stores.isLoading ? (
        <div className="flex justify-center py-8">
          <Spinner className="size-5 text-slate-500" />
        </div>
      ) : stores.isError ? (
        <EmptyState>Could not load stores.</EmptyState>
      ) : (stores.data ?? []).length === 0 ? (
        <EmptyState>No connected stores yet.</EmptyState>
      ) : (
        <ul className="divide-y divide-slate-800">
          {(stores.data ?? []).map((s) => (
            <li
              key={s.store_id}
              className="flex items-center justify-between gap-3 py-3"
            >
              <div>
                <div className="text-sm font-medium text-slate-200">
                  {s.name ?? s.store_id}
                </div>
                <div className="text-xs text-slate-500">
                  {s.platform} · {s.store_id}
                </div>
              </div>
              <span
                className={`rounded-full px-2.5 py-0.5 text-xs font-medium ring-1 ${
                  s.is_active
                    ? "bg-emerald-500/15 text-emerald-300 ring-emerald-500/30"
                    : "bg-slate-500/15 text-slate-400 ring-slate-500/30"
                }`}
              >
                {s.is_active ? "Active" : "Inactive"}
              </span>
            </li>
          ))}
        </ul>
      )}
    </Card>
  );
}
