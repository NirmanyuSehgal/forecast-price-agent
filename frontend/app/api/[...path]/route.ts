import { cookies } from "next/headers";
import type { NextRequest } from "next/server";
import { NextResponse } from "next/server";

import {
  SESSION_COOKIE,
  clearSessionCookieOptions,
  isLogoutRoute,
  isTokenRoute,
  sessionCookieOptions,
} from "@/lib/auth";

export const dynamic = "force-dynamic";

const API_BASE = process.env.API_BASE ?? "http://localhost:8000";

async function proxyToApi(request: NextRequest, segments: string[]): Promise<Response> {
  const targetPath = segments.join("/");
  const url = new URL(request.url);
  const target = `${API_BASE}/${targetPath}${url.search}`;

  const cookieStore = await cookies();
  const token = cookieStore.get(SESSION_COOKIE)?.value;

  const headers = new Headers();
  const contentType = request.headers.get("content-type");
  if (contentType) headers.set("content-type", contentType);
  headers.set("accept", "application/json");
  if (token) headers.set("authorization", `Bearer ${token}`);

  const method = request.method.toUpperCase();
  let body: BodyInit | undefined;
  if (method !== "GET" && method !== "HEAD") {
    body = await request.arrayBuffer();
  }

  let upstream: Response;
  try {
    upstream = await fetch(target, { method, headers, body, cache: "no-store" });
  } catch {
    return NextResponse.json(
      {
        error: {
          code: "UPSTREAM_UNAVAILABLE",
          message: `API unreachable at ${API_BASE}`,
        },
      },
      { status: 502 },
    );
  }

  const data = Buffer.from(await upstream.arrayBuffer());
  const response = new NextResponse(data, { status: upstream.status });
  const upstreamContentType = upstream.headers.get("content-type");
  response.headers.set("content-type", upstreamContentType ?? "application/json");

  if (isLogoutRoute(targetPath)) {
    response.cookies.set(SESSION_COOKIE, "", clearSessionCookieOptions());
    return response;
  }

  if (isTokenRoute(targetPath) && upstream.status === 200) {
    try {
      const json = JSON.parse(data.toString("utf-8")) as { token?: unknown };
      if (typeof json?.token === "string" && json.token) {
        response.cookies.set(
          SESSION_COOKIE,
          json.token,
          sessionCookieOptions(process.env.NODE_ENV === "production"),
        );
      }
    } catch {
      // Response was not JSON; nothing to attach to the session.
    }
  }

  return response;
}

type RouteContext = { params: Promise<{ path: string[] }> };

export async function GET(request: NextRequest, ctx: RouteContext) {
  return proxyToApi(request, (await ctx.params).path ?? []);
}

export async function POST(request: NextRequest, ctx: RouteContext) {
  return proxyToApi(request, (await ctx.params).path ?? []);
}

export async function PUT(request: NextRequest, ctx: RouteContext) {
  return proxyToApi(request, (await ctx.params).path ?? []);
}

export async function PATCH(request: NextRequest, ctx: RouteContext) {
  return proxyToApi(request, (await ctx.params).path ?? []);
}

export async function DELETE(request: NextRequest, ctx: RouteContext) {
  return proxyToApi(request, (await ctx.params).path ?? []);
}

export async function OPTIONS(request: NextRequest, ctx: RouteContext) {
  return proxyToApi(request, (await ctx.params).path ?? []);
}
