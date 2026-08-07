"use client";

import { useMutation, useQuery } from "@tanstack/react-query";
import { useSearchParams } from "next/navigation";
import { useState } from "react";

import { Button, Card, ErrorBox, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";

export function ShopifySection() {
  const params = useSearchParams();
  const connectedShop = params.get("shop");
  const connected = params.get("connected") === "1";

  const [shop, setShop] = useState("");
  const config = useQuery({
    queryKey: ["shopify-config"],
    queryFn: api.shopifyConfig,
  });

  const connect = useMutation({
    mutationFn: (domain: string) => api.shopifyInstall(domain),
    onSuccess: (res) => {
      window.location.href = res.redirect_url;
    },
  });

  return (
    <Card title="Shopify">
      {connected && connectedShop && (
        <div className="mb-4 rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
          Connected {connectedShop}. Your store can now be used for runs.
        </div>
      )}

      <p className="mb-4 text-sm text-slate-400">
        Connect a Shopify store to pull products, orders, and inventory into
        forecasting runs. You&apos;ll be taken to Shopify to authorize the app.
        {config.data?.scopes && (
          <span className="mt-1 block text-xs text-slate-500">
            Scopes: {config.data.scopes}
          </span>
        )}
      </p>

      <form
        className="flex flex-wrap items-end gap-3"
        onSubmit={(e) => {
          e.preventDefault();
          if (shop.trim()) connect.mutate(shop.trim());
        }}
      >
        <Field label="Store domain">
          <Input
            placeholder="your-store.myshopify.com"
            value={shop}
            onChange={(e) => setShop(e.target.value)}
            className="w-72"
          />
        </Field>
        <Button type="submit" loading={connect.isPending}>
          Connect store
        </Button>
      </form>

      {connect.isError && <div className="mt-4"><ErrorBox error={connect.error} /></div>}
    </Card>
  );
}
