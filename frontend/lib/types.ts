export type Role = "admin" | "analyst" | "approver" | "viewer";

export type RunStatus = "running" | "awaiting_approval" | "completed" | "failed";

export interface Run {
  run_id: string;
  merchant_id?: string | null;
  store_id?: string | null;
  domain: string;
  status: RunStatus;
  started_at: string;
  completed_at?: string | null;
  paused_before?: string | null;
  error_count?: number;
}

export interface Evaluation {
  forecast_smape?: number;
  forecast_rmse?: number;
  forecast_mae?: number;
  forecast_pinball?: number;
  pricing_lift_pct?: number;
  baseline_mae?: number;
  drift_flag?: boolean;
  drift_severity?: string;
  psi_target?: number;
  psi_price?: number;
  psi_promo?: number;
  ks_pvalue?: number;
  n_windows?: number;
  [key: string]: unknown;
}

export interface PricesSummary {
  entity_ids: string[];
  timestamps: string[];
  recommended_price: Record<string, number[]>;
  expected_profit: Record<string, number[]>;
  baseline_profit: Record<string, number[]>;
  total_profit_lift_pct: number;
}

export interface RunDetail extends Run {
  prices?: PricesSummary;
  evaluation?: Evaluation;
  approved_prices?: Record<string, unknown> | null;
  error?: string | null;
}

export interface ArtifactResponse {
  run_id: string;
  key: string;
  rows: number;
  columns: string[];
  data: Record<string, unknown>[];
}

export interface SessionInfo {
  merchant_id: string | null;
  role: Role;
  platform: boolean;
  email?: string;
  name?: string;
  status?: string;
  email_verified?: boolean;
}

export interface Store {
  store_id: string;
  merchant_id: string;
  platform: string;
  name: string | null;
  is_active: number | boolean;
  connected_at: string | null;
}

export interface MerchantProfile {
  merchant_id: string;
  name?: string | null;
  email: string;
  status?: string;
  email_verified?: boolean;
  stores: Store[];
  [key: string]: unknown;
}

export interface ApiKeyRow {
  key_hash: string;
  role: Role;
  label: string | null;
  created_at: string;
  revoked_at?: string | null;
}

export interface ShopifyConfig {
  client_id: string;
  scopes: string;
  callback_url: string;
}

export interface SchedulerStatus {
  enabled: boolean;
  running?: boolean;
  next_run?: string | null;
  cron?: string;
  [key: string]: unknown;
}

export interface RegisterResponse {
  merchant_id: string;
  email: string;
  email_verified: boolean;
  message?: string;
}

export interface ResendResponse {
  message: string;
  sent: boolean;
}

export interface AuthErrorDetail {
  code?: string;
  message?: string;
}
