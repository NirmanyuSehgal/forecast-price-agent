"use client";

import { useMutation } from "@tanstack/react-query";
import Link from "next/link";
import { useRouter, useSearchParams } from "next/navigation";
import { useEffect, useRef, useState } from "react";

import { Button, ErrorBox, Field, Input } from "@/components/ui";
import { api } from "@/lib/api";

export function VerifyEmailForm() {
  const router = useRouter();
  const params = useSearchParams();
  const token = params.get("token");
  const [email, setEmail] = useState(params.get("email") ?? "");
  const [sent, setSent] = useState(params.get("sent") === "1");
  const verifiedRef = useRef(false);

  const verify = useMutation({
    mutationFn: (t: string) => api.verify(t),
    onSuccess: () => {
      verifiedRef.current = true;
      router.push("/dashboard");
      router.refresh();
    },
  });

  useEffect(() => {
    if (token && !verifiedRef.current) {
      verifiedRef.current = true;
      verify.mutate(token);
    }
  }, [token, verify]);

  const resend = useMutation({
    mutationFn: () => api.resend(email),
    onSuccess: () => setSent(true),
  });

  return (
    <div className="w-full max-w-sm space-y-6">
      <div>
        <h1 className="text-2xl font-semibold text-slate-100">Verify your email</h1>
        <p className="mt-1 text-sm text-slate-500">
          We emailed you a magic link. Click it — or paste the token below — to
          activate your account.
        </p>
      </div>

      {verify.isPending && (
        <p className="text-sm text-slate-400">Verifying…</p>
      )}
      {verify.isError && (
        <ErrorBox error={verify.error} onRetry={() => verify.reset()} />
      )}
      {resend.isError && <ErrorBox error={resend.error} />}
      {sent && (
        <div className="rounded-lg border border-emerald-500/30 bg-emerald-500/10 px-4 py-3 text-sm text-emerald-200">
          If an account exists for that email, a verification link is on its way.
        </div>
      )}

      <form
        className="space-y-4"
        onSubmit={(e) => {
          e.preventDefault();
          resend.mutate();
        }}
      >
        <Field label="Email">
          <Input
            type="email"
            required
            value={email}
            onChange={(e) => setEmail(e.target.value)}
          />
        </Field>
        <Button
          type="submit"
          className="w-full"
          variant="neutral"
          loading={resend.isPending}
        >
          Resend verification email
        </Button>
      </form>

      <p className="text-center text-sm text-slate-500">
        <Link href="/login" className="text-emerald-400 hover:underline">
          Back to log in
        </Link>
      </p>
    </div>
  );
}
