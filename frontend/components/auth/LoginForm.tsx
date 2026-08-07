"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useState } from "react";

import { GoogleButton } from "@/components/auth/GoogleButton";
import { Button, ErrorBox, Field, Input } from "@/components/ui";
import { ApiError, api } from "@/lib/api";

export function LoginForm() {
  const router = useRouter();
  const params = useSearchParams();
  const next = params.get("next") ?? "/dashboard";

  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [googleError, setGoogleError] = useState<string | null>(null);

  const login = useMutation({
    mutationFn: () => api.login(email, password),
    onSuccess: () => {
      router.push(next);
      router.refresh();
    },
    onError: (error) => {
      if (error instanceof ApiError && error.code === "EMAIL_NOT_VERIFIED") {
        router.push(`/verify-email?email=${encodeURIComponent(email)}`);
      }
    },
  });

  return (
    <div className="w-full max-w-sm space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">Log in</h1>
        <p className="mt-1 text-sm text-slate-500">
          Continue to your forecasting dashboard.
        </p>
      </div>

      {login.isError && (
        <ErrorBox
          error={login.error}
          onRetry={login.error instanceof ApiError && login.error.code === "EMAIL_NOT_VERIFIED" ? undefined : () => login.reset()}
        />
      )}

      {googleError && (
        <ErrorBox error={new Error(googleError)} onRetry={() => setGoogleError(null)} />
      )}

      {process.env.NEXT_PUBLIC_GOOGLE_CLIENT_ID ? (
        <>
          <GoogleButton
            onSuccess={() => {
              router.push(next);
              router.refresh();
            }}
            onError={(error) =>
              setGoogleError(error instanceof Error ? error.message : String(error))
            }
          />
          <div className="flex items-center gap-3 text-xs uppercase tracking-wide text-slate-600">
            <span className="h-px flex-1 bg-slate-800" />
            or
            <span className="h-px flex-1 bg-slate-800" />
          </div>
        </>
      ) : null}

      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          login.mutate();
        }}
      >
        <Field label="Email">
          <Input
            type="email"
            autoComplete="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </Field>
        <Field label="Password">
          <Input
            type="password"
            autoComplete="current-password"
            required
            value={password}
            onChange={(e) => setPassword(e.target.value)}
          />
        </Field>
        <Button type="submit" className="w-full" loading={login.isPending}>
          Log in
        </Button>
      </form>

      <p className="text-center text-sm text-slate-500">
        New here?{" "}
        <Link href="/register" className="text-emerald-400 hover:underline">
          Create an account
        </Link>
      </p>
    </div>
  );
}
