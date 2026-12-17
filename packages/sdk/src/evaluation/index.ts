/**
 * Evaluation module for model assessment and drift detection
 */

import { EvaluationResult, HistoricalData } from '../types';
import { smape, rmse, mae, pinballLoss, psi, ksTest } from '../utils/forecasting';

export interface EvaluationConfig {
  horizon: number;
  quantiles: number[];
  nWindows?: number;
  driftThresholds?: {
    psiModerate: number;
    psiSignificant: number;
    ksPValueThreshold: number;
  };
}

export interface BacktestResult {
  modelName: string;
  smape: number;
  rmse: number;
  mae: number;
  pinball: Record<number, number>;
  nWindows: number;
}

export class ModelEvaluator {
  private config: EvaluationConfig;

  constructor(config: EvaluationConfig) {
    this.config = {
      nWindows: config.nWindows ?? 2,
      driftThresholds: {
        psiModerate: 0.1,
        psiSignificant: 0.2,
        ksPValueThreshold: 0.05,
        ...config.driftThresholds
      },
      ...config
    };
  }

  evaluate(
    actual: number[][],
    predicted: number[][],
    quantiles: Record<number, number[][]>,
    quantileLevels: number[]
  ): EvaluationResult {
    // Flatten for evaluation
    const actualFlat = actual.flat();
    const predictedFlat = predicted.flat();
    
    // Point forecast metrics
    const smapeVal = this.computeSMAPE(actual, predicted);
    const rmseVal = this.computeRMSE(actual, predicted);
    const maeVal = this.computeMAE(actual, predicted);
    
    // Quantile metrics
    const pinball: Record<number, number> = {};
    for (const q of this.config.quantiles) {
      if (quantiles[q]) {
        const actualFlat = actual.flat();
        const predFlat = quantiles[q].flat();
        pinball[q] = this.computePinballLoss(actualFlat, predFlat, q);
      }
    }
    
    return {
      forecastSmape: smapeVal,
      forecastRmse: this.computeRMSEFlat(actual.flat(), predicted.flat()),
      forecastMae: this.computeMAEFlat(actual.flat(), predicted.flat()),
      forecastPinball: pinballLoss(actual.flat(), predicted.flat(), 0.5),
      pricingLiftPct: 0,
      baselineMae: undefined,
      driftFlag: false,
      driftSeverity: 'none',
      psiTarget: 0,
      psiPrice: 0,
      psiPromo: 0,
      ksPValue: 1,
      nWindows: this.config.nWindows ?? 2
    };
  }

  detectDrift(
    reference: number[],
    current: number[],
    featureName: string
  ): { flag: boolean; severity: 'none' | 'moderate' | 'significant'; psi: number; ksPValue: number } {
    const psiVal = this.computePSI(reference, current);
    const ksResult = this.ksTest(reference, current);
    
    let severity: 'none' | 'moderate' | 'significant' = 'none';
    if (psiVal > 0.2) severity = 'significant';
    else if (psiVal > 0.1) severity = 'moderate';
    
    return {
      flag: psiVal > 0.1 || ksResult.pValue < 0.05,
      severity,
      psi: psiVal,
      ksPValue: ksResult.pValue
    };
  }

  private computeSMAPE(actual: number[][], predicted: number[][]): number {
    let sum = 0;
    let count = 0;
    
    for (let i = 0; i < actual.length; i++) {
      for (let j = 0; j < actual[i].length; j++) {
        const a = actual[i][j];
        const p = predicted[i][j];
        const denom = Math.abs(a) + Math.abs(p);
        if (denom > 0) {
          sum += Math.abs(a - p) / denom;
          count++;
        }
      }
    }
    
    return count > 0 ? (200 * sum) / count : 0;
  }

  private computeRMSE(actual: number[][], predicted: number[][]): number {
    let sumSq = 0;
    let count = 0;
    
    for (let i = 0; i < actual.length; i++) {
      for (let j = 0; j < actual[i].length; j++) {
        const diff = actual[i][j] - predicted[i][j];
        sumSq += diff * diff;
        count++;
      }
    }
    
    return count > 0 ? Math.sqrt(sumSq / count) : 0;
  }

  private computeRMSEFlat(actual: number[], predicted: number[]): number {
    let sumSq = 0;
    for (let i = 0; i < actual.length; i++) {
      const diff = actual[i] - predicted[i];
      sumSq += diff * diff;
    }
    return actual.length > 0 ? Math.sqrt(sumSq / actual.length) : 0;
  }

  private computeMAEFlat(actual: number[], predicted: number[]): number {
    let sum = 0;
    for (let i = 0; i < actual.length; i++) {
      sum += Math.abs(actual[i] - predicted[i]);
    }
    return actual.length > 0 ? sum / actual.length : 0;
  }

  private computeMAE(actual: number[][], predicted: number[][]): number {
    let sum = 0;
    let count = 0;
    
    for (let i = 0; i < actual.length; i++) {
      for (let j = 0; j < actual[i].length; j++) {
        sum += Math.abs(actual[i][j] - predicted[i][j]);
        count++;
      }
    }
    
    return count > 0 ? sum / count : 0;
  }

  private computePinballLoss(actual: number[], predicted: number[], quantile: number): number {
    let sum = 0;
    for (let i = 0; i < actual.length; i++) {
      const diff = actual[i] - predicted[i];
      sum += diff > 0 ? quantile * diff : (quantile - 1) * diff;
    }
    return actual.length > 0 ? sum / actual.length : 0;
  }

  private computePSI(reference: number[], actual: number[], bins: number = 10): number {
    const min = Math.min(...reference, ...actual);
    const max = Math.max(...reference, ...actual);
    const binWidth = (max - min) / bins;
    
    const refHist = new Array(bins).fill(0);
    const actHist = new Array(bins).fill(0);
    
    for (const v of reference) {
      const bin = Math.min(Math.floor((v - min) / binWidth), bins - 1);
      refHist[bin]++;
    }
    
    for (const v of actual) {
      const bin = Math.min(Math.floor((v - min) / binWidth), bins - 1);
      actHist[bin]++;
    }
    
    const refTotal = reference.length;
    const actTotal = actual.length;
    
    let psi = 0;
    for (let i = 0; i < bins; i++) {
      const e = refHist[i] / refTotal;
      const a = actHist[i] / actTotal;
      
      if (e > 0 && a > 0) {
        psi += (a - e) * Math.log(a / e);
      }
    }
    
    return psi;
  }

  private ksTest(sample1: number[], sample2: number[]): { statistic: number; pValue: number } {
    const sorted1 = [...sample1].sort((a, b) => a - b);
    const sorted2 = [...sample2].sort((a, b) => a - b);
    
    let i = 0, j = 0;
    let maxDiff = 0;
    
    while (i < sorted1.length && j < sorted2.length) {
      if (sorted1[i] < sorted2[j]) {
        i++;
      } else {
        j++;
      }
      const cdf1 = i / sorted1.length;
      const cdf2 = j / sorted2.length;
      maxDiff = Math.max(maxDiff, Math.abs(cdf1 - cdf2));
    }
    
    const n1 = sorted1.length;
    const n2 = sorted2.length;
    const en = Math.sqrt((n1 * n2) / (n1 + n2));
    
    const z = maxDiff * en;
    const pValue = 2 * Math.exp(-2 * z * z);
    
    return { statistic: maxDiff, pValue: Math.min(1, Math.max(0, pValue)) };
  }
}

export function createModelEvaluator(config: EvaluationConfig) {
  return new ModelEvaluator(config);
}