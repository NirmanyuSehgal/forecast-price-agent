/**
 * Utility functions for the Forecast & Price Optimization SDK
 */

export function rollingMean(values: number[], window: number): number[] {
  const result: number[] = [];
  for (let i = 0; i < values.length; i++) {
    const start = Math.max(0, i - window + 1);
    const windowValues = values.slice(start, i + 1);
    const sum = windowValues.reduce((a, b) => a + b, 0);
    result.push(sum / windowValues.length);
  }
  return result;
}

export function rollingStd(values: number[], window: number): number[] {
  const result: number[] = [];
  for (let i = 0; i < values.length; i++) {
    const start = Math.max(0, i - window + 1);
    const windowValues = values.slice(start, i + 1);
    const mean = windowValues.reduce((a, b) => a + b, 0) / windowValues.length;
    const variance = windowValues.reduce((sum, v) => sum + Math.pow(v - mean, 2), 0) / windowValues.length;
    result.push(Math.sqrt(variance));
  }
  return result;
}

export function lag(values: number[], lag: number): number[] {
  const result = new Array(values.length).fill(NaN);
  for (let i = lag; i < values.length; i++) {
    result[i] = values[i - lag];
  }
  return result;
}

export function addLags(data: Record<string, number[]>, lags: number[]): Record<string, number[]> {
  const result: Record<string, number[]> = { ...data };
  for (const [key, values] of Object.entries(data)) {
    if (typeof values[0] === 'number') {
      for (const lag of lags) {
        result[`${key}_lag_${lag}`] = lag(values, lag);
      }
    }
  }
  return result;
}

export function addRollingFeatures(
  data: Record<string, number[]>,
  windows: number[]
): Record<string, number[]> {
  const result: Record<string, number[]> = { ...data };
  for (const [key, values] of Object.entries(data)) {
    if (typeof values[0] === 'number') {
      for (const window of windows) {
        result[`${key}_rolling_mean_${window}`] = rollingMean(values, window);
        result[`${key}_rolling_std_${window}`] = rollingStd(values, window);
      }
    }
  }
  return result;
}

export function addCalendarFeatures(
  timestamps: Date[],
  prefix: string = 'calendar'
): Record<string, number[]> {
  const result: Record<string, number[]> = {};
  
  result[`${prefix}_day_of_week`] = timestamps.map(t => t.getDay());
  result[`${prefix}_day_of_month`] = timestamps.map(t => t.getDate());
  result[`${prefix}_month`] = timestamps.map(t => t.getMonth() + 1);
  result[`${prefix}_quarter`] = timestamps.map(t => Math.floor(t.getMonth() / 3) + 1);
  result[`${prefix}_is_weekend`] = timestamps.map(t => (t.getDay() === 0 || t.getDay() === 6) ? 1 : 0);
  result[`${prefix}_is_month_start`] = timestamps.map(t => t.getDate() <= 5 ? 1 : 0);
  result[`${prefix}_is_month_end`] = timestamps.map(t => {
    const nextMonth = new Date(t);
    nextMonth.setMonth(nextMonth.getMonth() + 1, 1);
    nextMonth.setDate(0);
    return t.getDate() === nextMonth.getDate() ? 1 : 0;
  });
  
  return result;
}

export function standardize(values: number[]): { scaled: number[]; mean: number; std: number } {
  const mean = values.reduce((a, b) => a + b, 0) / values.length;
  const std = Math.sqrt(values.reduce((sum, v) => sum + Math.pow(v - mean, 2), 0) / values.length);
  const scaled = values.map(v => (v - mean) / (std || 1));
  return { scaled, mean, std };
}

export function inverseStandardize(scaled: number[], mean: number, std: number): number[] {
  return scaled.map(v => v * std + mean);
}

export function trainTestSplit<T>(
  data: T[],
  testRatio: number = 0.2
): { train: T[]; test: T[] } {
  const splitIdx = Math.floor(data.length * (1 - testRatio));
  return {
    train: data.slice(0, splitIdx),
    test: data.slice(splitIdx)
  };
}

export function rollingOriginSplit<T>(
  data: T[],
  horizon: number,
  nWindows: number
): Array<{ train: T[]; test: T[] }> {
  const splits: Array<{ train: T[]; test: T[] }> = [];
  const minTrainSize = Math.floor(data.length * 0.3);
  
  for (let i = 0; i < nWindows; i++) {
    const testEnd = data.length - i * horizon;
    const testStart = testEnd - horizon;
    const trainEnd = testStart;
    const trainStart = Math.max(0, trainEnd - minTrainSize - i * horizon);
    
    if (testStart <= trainEnd && trainEnd > 0) {
      splits.push({
        train: data.slice(trainStart, trainEnd),
        test: data.slice(testStart, testEnd)
      });
    }
  }
  
  return splits.reverse();
}

export function smape(actual: number[], predicted: number[]): number {
  if (actual.length !== predicted.length) {
    throw new Error('Arrays must have same length');
  }
  
  let sum = 0;
  let count = 0;
  
  for (let i = 0; i < actual.length; i++) {
    const a = actual[i];
    const p = predicted[i];
    const denom = Math.abs(a) + Math.abs(p);
    if (denom > 0) {
      sum += Math.abs(a - p) / denom;
      count++;
    }
  }
  
  return count > 0 ? (200 * sum) / count : 0;
}

export function rmse(actual: number[], predicted: number[]): number {
  if (actual.length !== predicted.length) {
    throw new Error('Arrays must have same length');
  }
  
  const sumSq = actual.reduce((sum, a, i) => sum + Math.pow(a - predicted[i], 2), 0);
  return Math.sqrt(sumSq / actual.length);
}

export function mae(actual: number[], predicted: number[]): number {
  if (actual.length !== predicted.length) {
    throw new Error('Arrays must have same length');
  }
  
  return actual.reduce((sum, a, i) => sum + Math.abs(a - predicted[i]), 0) / actual.length;
}

export function pinballLoss(actual: number[], predicted: number[], quantile: number): number {
  if (actual.length !== predicted.length) {
    throw new Error('Arrays must have same length');
  }
  
  let sum = 0;
  for (let i = 0; i < actual.length; i++) {
    const diff = actual[i] - predicted[i];
    sum += diff > 0 ? quantile * diff : (quantile - 1) * diff;
  }
  return sum / actual.length;
}

export function pinballLossMultiple(
  actual: number[],
  predicted: Record<number, number[]>,
  quantiles: number[]
): Record<number, number> {
  const result: Record<number, number> = {};
  for (const q of quantiles) {
    if (predicted[q]) {
      result[q] = pinballLoss(
        actual,
        predicted[q],
        q
      );
    }
  }
  return result;
}

export function psi(
  expected: number[],
  actual: number[],
  bins: number = 10
): number {
  const min = Math.min(...expected, ...actual);
  const max = Math.max(...expected, ...actual);
  const binWidth = (max - min) / bins;
  
  const expectedHist = new Array(bins).fill(0);
  const actualHist = new Array(bins).fill(0);
  
  for (const v of expected) {
    const bin = Math.min(Math.floor((v - min) / binWidth), bins - 1);
    expectedHist[bin]++;
  }
  
  for (const v of actual) {
    const bin = Math.min(Math.floor((v - min) / binWidth), bins - 1);
    actualHist[bin]++;
  }
  
  const expectedTotal = expected.length;
  const actualTotal = actual.length;
  
  let psi = 0;
  for (let i = 0; i < bins; i++) {
    const e = expectedHist[i] / expectedTotal;
    const a = actualHist[i] / actualTotal;
    
    if (e > 0 && a > 0) {
      psi += (a - e) * Math.log(a / e);
    }
  }
  
  return psi;
}

export function ksTest(sample1: number[], sample2: number[]): { statistic: number; pValue: number } {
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
  
  // Approximate p-value
  const z = maxDiff * en;
  const pValue = 2 * Math.exp(-2 * z * z); // Approximation
  
  return { statistic: maxDiff, pValue: Math.min(1, Math.max(0, pValue)) };
}