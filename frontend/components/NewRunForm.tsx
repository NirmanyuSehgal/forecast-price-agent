"use client";

import { useState } from "react";

import { Button, Field, Select } from "@/components/ui";

export const DOMAINS = [{ id: "retail", label: "Retail" }];

export function NewRunForm({
  loading,
  onSubmit,
}: {
  loading: boolean;
  onSubmit: (domain?: string) => void;
}) {
  const [domain, setDomain] = useState<string>(DOMAINS[0]?.id ?? "");

  return (
    <form
      className="flex items-end gap-3"
      onSubmit={(e) => {
        e.preventDefault();
        onSubmit(domain || undefined);
      }}
    >
      <Field label="Domain">
        <Select value={domain} onChange={(e) => setDomain(e.target.value)}>
          {DOMAINS.map((d) => (
            <option key={d.id} value={d.id}>
              {d.label}
            </option>
          ))}
        </Select>
      </Field>
      <Button type="submit" loading={loading}>
        Start run
      </Button>
    </form>
  );
}
