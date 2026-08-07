"use client";

import { useEffect } from "react";
import { useRouter } from "next/navigation";

import { api } from "@/lib/api";

export default function LogoutPage() {
  const router = useRouter();

  useEffect(() => {
    api.logout().finally(() => {
      router.replace("/login");
      router.refresh();
    });
  }, [router]);

  return (
    <main className="flex flex-1 items-center justify-center py-20 text-sm text-slate-500">
      Logging out…
    </main>
  );
}
