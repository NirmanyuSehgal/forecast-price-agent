/**
 * Simulation module for scenario comparison
 */

import { SimulationResult, PriceResult } from '../types';

export interface SimulationConfig {
  baseline: Record<string, any>;
  scenario: Record<string, any>;
}

export class ScenarioSimulator {
  compare(baseline: any, scenario: any): any {
    return {
      baseline: baseline,
      scenario: scenario,
      difference: this.computeDifference(baseline, scenario)
    };
  }

  private computeDifference(baseline: any, scenario: any): any {
    const diff: Record<string, any> = {};
    
    for (const key of Object.keys(baseline)) {
      if (typeof baseline[key] === 'number' && typeof scenario[key] === 'number') {
        diff[key] = scenario[key] - baseline[key];
      }
    }
    
    return diff;
  }
}

export interface SimulationResultExtended extends SimulationResult {
  scenarios: {
    baseline: any;
    optimized: any;
  };
  comparison: Record<string, number>;
}

export class ScenarioSimulatorExtended {
  compare(
    baseline: { prices: number[]; profit: number },
    optimized: { prices: number[]; profit: number }
  ): SimulationResultExtended {
    const priceDiff = optimized.prices.map((p, i) => p - (baseline.prices[i] || 0));
    const profitDiff = optimized.profit - baseline.profit;
    const pctChange = baseline.profit !== 0 ? (optimized.profit - baseline.profit) / baseline.profit * 100 : 0;
    
    return {
      scenarios: { baseline, optimized },
      comparison: {
        avg_price_change: baseline.prices.reduce((a, b) => a + b, 0) / baseline.prices.length,
        profit_lift: profitDiff,
        profit_lift_pct: pctChange
      }
    };
  }
}

export function createScenarioSimulator(): ScenarioSimulator {
  return new ScenarioSimulator();
}

export function createScenarioSimulatorExtended(): ScenarioSimulatorExtended {
  return new ScenarioSimulatorExtended();
}