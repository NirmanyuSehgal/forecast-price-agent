/**
 * Forecast & Price Optimization SDK
 * Main entry point - exports all public APIs
 */

// Types
export * from './types';

// Forecasting
export { 
  LightGBMRegressor, 
  LightGBMForecastModel, 
  ForecastingEngine,
  createForecastingEngine,
  ForecastModelConfig,
  ForecastResult 
} from './forecasting';

// Elasticity
export {
  LinearDMLEstimator,
  LinearDML,
  OLSElasticityEstimator,
  createElasticityEstimator,
  ElasticityResult
} from './elasticity';

// Optimizer
export {
  PriceOptimizer,
  ConstrainedOptimizer,
  createPriceOptimizer,
  PriceOptimizerConfig,
  OptimizationResult
} from './optimizer';

// Simulation
export {
  ScenarioSimulator,
  ScenarioSimulatorExtended,
  createScenarioSimulator,
  createScenarioSimulatorExtended,
  SimulationResult
} from './simulation';

// Evaluation
export {
  ModelEvaluator,
  createModelEvaluator,
  EvaluationConfig,
  EvaluationResult,
  BacktestResult
} from './evaluation';

// LLM Client
export {
  LLMClient,
  OpenAICompatibleClient,
  NullLLMClient,
  SupervisorVerdict,
  SupervisorSummary,
  LLMConfig,
  createLLMClient,
  buildSupervisorSummary,
  reviewWithLLM
} from './llm';

// Dashboard helpers
export {
  listRuns,
  getRun,
  getRunSummary,
  getArtifact,
  getForecastDf,
  getFeatureDf,
  getPricesDf,
  getEvaluationDict,
  getConnectorHealth,
  formatStatus,
  formatDuration,
  getSchedulerStatus
} from './utils/dashboard_helpers';

// Main SDK class
import { ForecastingEngine, ForecastModelConfig } from './forecasting';
import { LinearDML, createElasticityEstimator, ElasticityResult } from './elasticity';
import { PriceOptimizer, PriceOptimizerConfig } from './optimizer';
import { ScenarioSimulator } from './simulation';
import { ModelEvaluator, EvaluationConfig } from './evaluation';
import { createLLMClient, LLMConfig, SupervisorVerdict } from './llm';
import { PipelineConfig, ForecastResult, PriceResult, ElasticityResult, SimulationResult, EvaluationResult } from './types';

export interface SDKConfig {
  forecasting?: ForecastModelConfig;
  elasticity?: any;
  optimizer?: PriceOptimizerConfig;
  evaluation?: any;
  llm?: {
    enabled: boolean;
    provider: string;
    baseUrl: string;
    model: string;
    apiKey: string;
    timeoutMs?: number;
    maxTokens?: number;
    temperature?: number;
  };
}

export class ForecastPriceSDK {
  private forecasting: any;
  private elasticity: any;
  private optimizer: any;
  private evaluator: any;
  private llmClient: any;

  constructor(config: SDKConfig = {}) {
    // Initialize forecasting engine
    if (config.forecasting) {
      this.forecasting = new (require('./forecasting').ForecastingEngine)(config.forecasting);
    }

    // Initialize elasticity estimator
    if (config.elasticity) {
      this.elasticity = require('./elasticity').createElasticityEstimator(config.elasticity);
    }

    // Initialize optimizer
    if (config.optimizer) {
      this.optimizer = new (require('./optimizer').PriceOptimizer)(config.optimizer);
    }

    // Initialize evaluator
    if (config.evaluation) {
      this.evaluator = new (require('./evaluation').ModelEvaluator)(config.evaluation);
    }

    // Initialize LLM client
    if (config.llm) {
      this.llmClient = require('./llm').createLLMClient({
        enabled: config.llm.enabled,
        provider: config.llm.provider,
        baseUrl: config.llm.baseUrl,
        model: config.llm.model,
        apiKey: config.llm.apiKey,
        timeoutMs: config.llm.timeoutMs,
        maxTokens: config.llm.maxTokens,
        temperature: config.llm.temperature
      });
    }
  }

  async runPipeline(input: {
    history: any;
    domain: string;
    merchantId?: string;
    storeId?: string;
  }): Promise<{
    forecast: any;
    elasticity: ElasticityResult;
    prices: any;
    simulation: any;
    evaluation: any;
    supervisorReview?: any;
  }> {
    // This would orchestrate the full pipeline
    // For now, return placeholder
    return {
      forecast: null,
      elasticity: {} as any,
      prices: null,
      simulation: null,
      evaluation: null
    };
  }

  // Expose individual components for advanced usage
  getForecastingEngine() { return this.forecasting; }
  getElasticityEstimator() { return this.elasticity; }
  getPriceOptimizer() { return this.optimizer; }
  getEvaluator() { return this.evaluator; }
  getLLMClient() { return this.llmClient; }
}

export function createSDK(config: SDKConfig = {}): ForecastPriceSDK {
  return new ForecastPriceSDK(config);
}

// React hooks
export * from './react';

// Version
export const VERSION = '0.1.0';
export const SDK_NAME = '@forecast-price/sdk';