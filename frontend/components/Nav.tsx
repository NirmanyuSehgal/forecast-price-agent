"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";

import { api } from "@/lib/api";
import { Button } from "@/components/ui";

function NavLink({
  href,
  active,
  children,
}: {
  href: string;
  active: boolean;
  children: React.ReactNode;
}) {
  return (
    <Link
      href={href}
      className={`rounded-lg px-3 py-1.5 text-sm font-medium transition-colors ${
        active
          ? "bg-slate-800 text-white"
          : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
      }`}
    >
      {children}
    </Link>
  );
}

export function Nav() {
  const pathname = usePathname();
  const router = useRouter();
  const { data: me } = useQuery({ queryKey: ["me"], queryFn: api.me });

  async function handleLogout() {
    try {
      await api.logout();
    } finally {
      router.push("/login");
      router.refresh();
    }
  }

  return (
    <header className="sticky top-0 z-20 border-b border-slate-800 bg-slate-900/70 backdrop-blur">
      <div className="mx-auto flex w-full max-w-6xl items-center justify-between px-4 py-3">
        <Link href="/dashboard" className="text-sm font-semibold text-slate-100">
          Forecast &amp; Price
        </Link>
        <nav className="flex items-center gap-1">
          <NavLink href="/dashboard" active={pathname === "/dashboard"}>
            Runs
          </NavLink>
          <NavLink href="/settings" active={pathname === "/settings"}>
            Settings
          </NavLink>
          <span className="ml-3 hidden max-w-[220px] truncate text-sm text-slate-500 sm:inline">
            {me?.email ?? ""}
          </span>
          <Button variant="ghost" className="ml-1 px-3 py-1.5" onClick={handleLogout}>
            Log out
          </Button>
        </nav>
      </div>
    </header>
  );
}
