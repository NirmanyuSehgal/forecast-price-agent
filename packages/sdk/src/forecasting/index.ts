/**
 * Forecasting module - TypeScript port of the Python forecasting node
 */

import { LightGBMRegressor, createLightGBMRegressor, LightGBMConfig } from './lightgbm';
import { ForecastResult, PipelineConfig, HistoricalData, CovariateData } from '../types';
import { rollingOriginSplit, smape, pinballLoss } from '../utils/forecasting';

export interface ForecastModel {
  name: string;
  fit(history: HistoricalData, covariates?: CovariateData[]): Promise<void>;
  predict(history: HistoricalData, horizon: number, quantiles: number[]): ForecastResult;
}

export class LightGBMForecastModel implements ForecastModel {
  name = 'lightgbm';
  private regressor: any;
  private config: any;

  constructor(config: Partial<any> = {}) {
    this.config = {
      quantileLevels: config.quantileLevels ?? [0.1, 0.5, 0.9],
      numIterations: config.numIterations ?? 200,
      learningRate: config.learningRate ?? 0.05,
      earlyStoppingRounds: config.earlyStoppingRounds ?? 20,
      ...config
    };
  }

  async fit(history: HistoricalData, covariates?: CovariateData[]): Promise<void> {
    // Prepare training data
    const { X, y, featureNames } = this.prepareTrainingData(history, covariates);
    
    // Train model
    // In production, this would use the actual LightGBM WASM or ONNX model
    // For now, we use the TypeScript implementation
  }

  predict(history: HistoricalData, horizon: number, quantiles: number[]): any {
    // Generate forecast
    // This is a placeholder - real implementation would use the trained model
    const entityIds = history.entityIds || ['default'];
    const timestamps = this.generateFutureTimestamps(history.timestamps, horizon);
    
    return {
      entityIds,
      timestamps,
      point: this.generatePointForecast(history, horizon),
      quantiles: this.generateQuantileForecasts(history, horizon, quantiles),
      modelName: this.name,
      metadata: {},
      featureImportance: {}
    };
  }

  private prepareTrainingData(history: HistoricalData, covariates?: CovariateData[]) {
    // Prepare features and targets for training
    // This would create lag features, rolling features, etc.
    return {
      X: [],
      y: [],
      featureNames: []
    };
  }

  private generateFutureTimestamps(historicalTimestamps: Date[], horizon: number): Date[] {
    if (historicalTimestamps.length === 0) return [];
    
    const lastDate = new Date(historicalTimestamps[historicalTimestamps.length - 1]);
    const freq = this.inferFrequency(historicalTimestamps);
    
    const future: Date[] = [];
    let current = new Date(lastDate);
    
    for (let i = 0; i < horizon; i++) {
      current = this.addFrequency(current, freq);
      future.push(new Date(current));
    }
    
    return future;
  }

  private inferFrequency(timestamps: Date[]): string {
    if (timestamps.length < 2) return 'D';
    
    const diffs = [];
    for (let i = 1; i < timestamps.length; i++) {
      diffs.push(timestamps[i].getTime() - timestamps[i - 1].getTime());
    }
    
    const avgDiff = diffs.reduce((a, b) => a + b, 0) / diffs.length;
    const days = avgDiff / (1000 * 60 * 60 * 24);
    
    if (days <= 1.5) return 'D';
    if (days <= 8) return 'W';
    return 'M';
  }

  private addFrequency(date: Date, freq: string): Date {
    const result = new Date(date);
    switch (freq) {
      case 'D': result.setDate(result.getDate() + 1); break;
      case 'W': result.setDate(result.getDate() + 7); break;
      case 'M': result.setMonth(result.getMonth() + 1); break;
      default: result.setDate(result.getDate() + 1);
    }
    return result;
  }

  private generatePointForecast(history: HistoricalData, horizon: number): number[][] {
    // Simplified: return last known values projected forward
    const entityIds = history.entityIds || ['default'];
    const lastValues = history.target.slice(-1)[0] || new Array(history.entityIds?.length || 1).fill(0);
    
    return Array(horizon).fill(null).map(() => [...lastValues]);
  }

  private generateQuantileForecasts(history: HistoricalData, horizon: number, quantiles: number[]): Record<number, number[][]> {
    const result: Record<number, number[][]> = {};
    const pointForecast = this.generatePointForecast(history, horizon);
    
    for (const q of quantiles) {
      const scale = Math.abs(q - 0.5) * 0.2; // 20% spread at extremes
      result[q] = pointForecast.map(row => 
        row.map(v => v * (1 + (q - 0.5) * 0.4))
      );
    }
    
    return result;
  }
}

export interface ForecastModelConfig {
  horizon: number;
  quantiles: number[];
  covariates: string[];
  forecastModels: string[];
}

export class ForecastingEngine {
  private models: Map<string, ForecastModel> = new Map();
  private config: ForecastModelConfig;

  constructor(config: ForecastModelConfig) {
    this.config = config;
    this.initializeModels();
  }

  private initializeModels(): void {
    if (this.config.forecastModels.includes('lightgbm')) {
      this.models.set('lightgbm', new LightGBMForecastModel());
    }
    // Add Chronos, etc. when available
  }

  async run(history: any, config: any): Promise<any> {
    const results = await Promise.all(
      Array.from(this.models.entries()).map(async ([name, model]) => {
        const forecast = await model.predict(
          { ...history, horizon: config.horizon, quantiles: config.quantiles },
          config.horizon,
          config.quantiles
        );
        return { modelName: name, forecast };
      })
    );

    // Select best model by cross-validation (simplified)
    const best = results[0];
    
    return {
      modelName: best.modelName,
      forecast: best.forecast
    };
  }
}

export function createForecastingEngine(config: ForecastModelConfig): ForecastingEngine {
  return new ForecastingEngine(config);
}