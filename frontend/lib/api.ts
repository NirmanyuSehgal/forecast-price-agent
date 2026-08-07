import type {
  ApiKeyRow,
  ArtifactResponse,
  MerchantProfile,
  RegisterResponse,
  ResendResponse,
  Role,
  Run,
  RunDetail,
  SchedulerStatus,
  SessionInfo,
  ShopifyConfig,
  Store,
} from "@/lib/types";

export class ApiError extends Error {
  readonly status: number;
  readonly code?: string;

  constructor(message: string, status: number, code?: string) {
    super(message);
    this.name = "ApiError";
    this.status = status;
    this.code = code;
  }
}

async function request<T>(path: string, options: RequestInit = {}): Promise<T> {
  const res = await fetch(`/api/${path.replace(/^\//, "")}`, {
    cache: "no-store",
    ...options,
    headers: {
      "content-type": "application/json",
      accept: "application/json",
      ...options.headers,
    },
  });

  if (!res.ok) {
    let code: string | undefined;
    let message: string | undefined;
    try {
      const body = (await res.json()) as {
        error?: { code?: string; message?: string };
      };
      code = body?.error?.code;
      message = body?.error?.message;
    } catch {
      // non-JSON error body
    }
    throw new ApiError(
      message ?? `Request failed with status ${res.status}`,
      res.status,
      code,
    );
  }

  if (res.status === 204) {
    return undefined as T;
  }
  return (await res.json()) as T;
}

function buildQuery(params: Record<string, string | number | undefined>): string {
  const search = new URLSearchParams();
  for (const [key, value] of Object.entries(params)) {
    if (value !== undefined && value !== "") search.set(key, String(value));
  }
  const qs = search.toString();
  return qs ? `?${qs}` : "";
}

export const api = {
  // --- sessions / auth ---
  login(email: string, password: string) {
    return request<SessionInfo>("/auth/login", {
      method: "POST",
      body: JSON.stringify({ email, password }),
    });
  },
  register(name: string, email: string, password: string) {
    return request<RegisterResponse>("/auth/register", {
      method: "POST",
      body: JSON.stringify({ email, password, name }),
    });
  },
  verify(token: string) {
    return request<SessionInfo>("/auth/verify", {
      method: "POST",
      body: JSON.stringify({ token }),
    });
  },
  resend(email: string) {
    return request<ResendResponse>("/auth/resend", {
      method: "POST",
      body: JSON.stringify({ email }),
    });
  },
  googleToken(idToken: string) {
    return request<SessionInfo>("/auth/google/token", {
      method: "POST",
      body: JSON.stringify({ id_token: idToken }),
    });
  },
  logout() {
    return request<{ status: string }>("/auth/logout", { method: "POST" });
  },
  me() {
    return request<SessionInfo>("/auth/me");
  },

  // --- merchant profile / stores ---
  merchantProfile() {
    return request<MerchantProfile>("/merchants/me");
  },
  merchantStores() {
    return request<Store[]>("/merchants/me/stores");
  },

  // --- runs ---
  listRuns() {
    return request<Run[]>("/runs");
  },
  createRun(domain?: string) {
    return request<RunDetail>(`/runs${buildQuery({ domain })}`, {
      method: "POST",
      body: JSON.stringify({}),
    });
  },
  getRun(runId: string) {
    return request<RunDetail>(`/runs/${encodeURIComponent(runId)}`);
  },
  approveRun(runId: string, approved: boolean, reason?: string) {
    return request<Record<string, unknown>>(`/runs/${encodeURIComponent(runId)}/approve`, {
      method: "POST",
      body: JSON.stringify({ approved, reviewer: "web", reason }),
    });
  },
  deleteRun(runId: string) {
    return request<{ status: string; run_id: string }>(
      `/runs/${encodeURIComponent(runId)}`,
      { method: "DELETE" },
    );
  },
  getArtifact(runId: string, key: string) {
    return request<ArtifactResponse>(
      `/runs/${encodeURIComponent(runId)}/artifacts/${encodeURIComponent(key)}`,
    );
  },

  // --- scheduler ---
  schedulerStatus() {
    return request<SchedulerStatus>("/scheduler/status");
  },

  // --- shopify ---
  shopifyConfig() {
    return request<ShopifyConfig>("/auth/shopify/config");
  },
  shopifyInstall(shop: string) {
    return request<{ redirect_url: string; state: string }>("/auth/shopify/install", {
      method: "POST",
      body: JSON.stringify({ shop }),
    });
  },

  // --- per-merchant API keys ---
  listApiKeys() {
    return request<ApiKeyRow[]>("/auth/api-keys");
  },
  createApiKey(role: Role, label?: string) {
    return request<{ api_key: string; key_hash: string; role: Role; label?: string }>(
      "/auth/api-keys",
      { method: "POST", body: JSON.stringify({ role, label }) },
    );
  },
  revokeApiKey(keyHash: string) {
    return request<{ status: string }>(`/auth/api-keys/${encodeURIComponent(keyHash)}`, {
      method: "DELETE",
    });
  },
};
