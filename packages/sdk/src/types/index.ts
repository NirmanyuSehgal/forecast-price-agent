/**
 * Core type definitions for the Forecast & Price Optimization SDK
 */

export interface EntityId {
  id: string;
  name?: string;
}

export interface TimeSeriesPoint {
  timestamp: Date;
  value: number;
  entityId: string;
}

export interface CovariateData {
  price: number;
  promotion?: number;
  temperature?: number;
  competitorPrice?: number;
  [key: string]: number | undefined;
}

export interface HistoricalData {
  entityId: string;
  timestamps: Date[];
  target: number[];
  covariates: CovariateData[];
}

export interface ForecastQuantiles {
  [quantile: number]: number[][];
}

export interface ForecastResult {
  entityIds: string[];
  timestamps: Date[];
  point: number[][];
  quantiles: ForecastQuantiles;
  modelName: string;
  metadata: Record<string, unknown>;
  featureImportance: Record<string, number>;
}

export interface ElasticityResult {
  entityIds: string[];
  elasticity: Record<string, number>;
  promoUplift: Record<string, number>;
  basePrice: Record<string, number>;
  rSquared: Record<string, number>;
  crossElasticity?: Record<string, number>;
  compBasePrice?: Record<string, number>;
  method: 'ols' | 'dml';
  metadata: Record<string, unknown>;
}

export interface PriceOptimizationConstraints {
  costPctOfPrice?: number;
  priceMinPctOfBase?: number;
  priceMaxPctOfBase?: number;
  maxAbsChangePctPerPeriod?: number;
  marginFloor?: number;
}

export interface PriceResult {
  entityIds: string[];
  timestamps: string[];
  recommendedPrice: Record<string, number[]>;
  expectedProfit: Record<string, number[]>;
  baselineProfit: Record<string, number[]>;
  totalProfitLiftPct: number;
  metadata: Record<string, unknown>;
}

export interface SimulationResult {
  scenarioName: string;
  recommendedPrice: Record<string, number[]>;
  expectedProfit: Record<string, number[]>;
  baselineProfit: Record<string, number[]>;
  profitLiftPct: number;
}

export interface EvaluationResult {
  forecastSmape?: number;
  forecastRmse?: number;
  forecastMae?: number;
  forecastPinball?: number;
  pricingLiftPct: number;
  baselineMae?: number;
  driftFlag: boolean;
  driftSeverity: 'none' | 'moderate' | 'significant';
  psiTarget: number;
  psiPrice: number;
  psiPromo: number;
  ksPValue: number;
  nWindows: number;
}

export interface PipelineConfig {
  horizon: number;
  quantiles: number[];
  covariates: string[];
  forecastModels: string[];
  constraints: PriceOptimizationConstraints;
  domain: string;
  randomSeed: number;
}

export interface RunState {
  runId: string;
  domain: string;
  merchantId?: string;
  storeId?: string;
  config: Record<string, unknown>;
  connectorConfig: Record<string, unknown>;
  domainConfig: Record<string, unknown>;
  start: string;
  end: string;
  lags: number[];
  rolling: number[];
  horizon: number;
  quantiles: number[];
  covariates: string[];
  forecastModels: string[];
  messages: unknown[];
  findings: string[];
  errors: string[];
  errorCount: number;
  dataRefs: Record<string, string>;
  rawData?: unknown;
  featureData?: unknown;
  qualityReport?: Record<string, unknown>;
  forecast?: ForecastResult;
  forecastModelName?: string;
  elasticity?: ElasticityResult;
  prices?: PriceResult;
  simulation?: SimulationResult;
  evaluation?: EvaluationResult;
  approval?: Record<string, unknown>;
  approvedPrices?: Record<string, unknown>;
  scenarioPrice?: Record<string, unknown>;
}