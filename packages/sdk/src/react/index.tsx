/**
 * React hooks for the Forecast & Price Optimization SDK
 */

import React, { useState, useEffect, useCallback, useContext, createContext } from 'react';
import type { 
  ForecastResult, 
  ElasticityResult, 
  PriceResult, 
  SimulationResult, 
  EvaluationResult,
  SupervisorVerdict,
  PipelineConfig 
} from '../types';

export interface UseForecastOptions {
  horizon?: number;
  quantiles?: number[];
  domain?: string;
  autoRun?: boolean;
}

export interface UseForecastReturn {
  forecast: any | null;
  loading: boolean;
  error: Error | null;
  runForecast: (history: any) => Promise<void>;
}

export function useForecast(sdk: any, options: UseForecastOptions = {}): UseForecastReturn {
  const [forecast, setForecast] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const runForecast = useCallback(async (history: any) => {
    setLoading(true);
    setError(null);
    
    try {
      // This would call the SDK's forecasting engine
      // For now, return mock data
      const result = {
        entityIds: ['E001'],
        timestamps: [],
        point: [[10, 11, 12]],
        quantiles: { 0.1: [[9, 10, 11]], 0.5: [[10, 11, 12]], 0.9: [[11, 12, 13]] },
        modelName: 'lightgbm',
        metadata: {}
      };
      
      setForecast(result);
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoading(false);
    }
  }, []);

  return { forecast, loading, error, runForecast };
}

export interface UsePricingOptions {
  constraints?: any;
  autoRun?: boolean;
}

export interface UsePricingReturn {
  prices: any | null;
  loading: boolean;
  error: Error | null;
  optimize: (forecast: any, elasticity: any, basePrice: any) => Promise<void>;
}

export function usePricing(sdk: any, options: UsePricingOptions = {}): UsePricingReturn {
  const [prices, setPrices] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const optimize = useCallback(async (forecast: any, elasticity: any, basePrice: any) => {
    setLoading(true);
    setError(null);
    
    try {
      // This would call the SDK's optimizer
      const result = {
        entityIds: ['E001'],
        timestamps: [],
        recommendedPrice: { E001: [11.2, 11.3, 11.4] },
        expectedProfit: { E001: [100, 110, 120] },
        baselineProfit: { E001: [90, 95, 100] },
        totalProfitLiftPct: 12.5,
        metadata: {}
      };
      
      setPrices(result);
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoading(false);
    }
  }, []);

  return { prices, loading, error, optimize };
}

export interface UseSupervisorOptions {
  enabled?: boolean;
  provider?: string;
  baseUrl?: string;
  model?: string;
  apiKey?: string;
}

export interface UseSupervisorReturn {
  verdict: any | null;
  loading: boolean;
  error: Error | null;
  review: (summary: any) => Promise<void>;
}

export function useSupervisor(sdk: any, options: UseSupervisorOptions = {}): UseSupervisorReturn {
  const [verdict, setVerdict] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const review = useCallback(async (summary: any) => {
    setLoading(true);
    setError(null);
    
    try {
      // This would call the LLM client
      const result = {
        decision: 'publish',
        confidence: 0.8,
        reasons: ['Profit lift positive', 'Drift moderate'],
        risks: ['Competitor data limited'],
        degraded: false
      };
      
      setVerdict(result);
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoading(false);
    }
  }, []);

  return { verdict, loading, error, review };
}

export interface UsePipelineOptions {
  domain?: string;
  merchantId?: string;
  storeId?: string;
  autoRun?: boolean;
}

export interface UsePipelineReturn {
  run: any | null;
  loading: boolean;
  error: Error | null;
  runPipeline: (input: { domain: string; merchantId?: string; storeId?: string }) => Promise<void>;
  approveRun: (runId: string, approved: boolean, reviewer: string, reason?: string) => Promise<void>;
}

export function usePipeline(sdk: any, options: UsePipelineOptions = {}): UsePipelineReturn {
  const [run, setRun] = useState<any>(null);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const runPipeline = useCallback(async (input: { domain: string; merchantId?: string; storeId?: string }) => {
    setLoading(true);
    setError(null);
    
    try {
      // This would call the SDK's pipeline
      const result = {
        runId: 'run_' + Date.now(),
        status: 'awaiting_approval',
        startedAt: new Date().toISOString()
      };
      
      setRun(result);
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoading(false);
    }
  }, []);

  const approveRun = useCallback(async (runId: string, approved: boolean, reviewer: string, reason?: string) => {
    setLoading(true);
    setError(null);
    
    try {
      // This would call the SDK's approve function
      const result = { approved: true, appliedAt: new Date().toISOString() };
      return result;
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoading(false);
    }
  }, []);

  return { run, loading, error, runPipeline, approveRun };
}

// Main SDK provider hook
export interface SDKProviderProps {
  children: React.ReactNode;
  config: any;
}

export interface SDKContextValue {
  sdk: any;
  loading: boolean;
  error: Error | null;
}

import { createContext, useContext, ReactNode } from 'react';

const SDKContext = createContext<SDKContextValue | null>(null);

export function SDKProvider({ children, config }: SDKProviderProps) {
  const [sdk, setSdk] = useState<any>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<Error | null>(null);

  useEffect(() => {
    let mounted = true;
    
    async function initSDK() {
      try {
        // Dynamic import for code splitting
        const { createSDK } = await import('@forecast-price/sdk');
        const sdk = createSDK(config);
        
        if (mounted) {
          setSdk(sdk);
          setLoading(false);
        }
      } catch (err) {
        if (mounted) {
          setError(err as Error);
          setLoading(false);
        }
      }
    }
    
    initSDK();
    
    return () => { mounted = false; };
  }, [config]);

  if (loading) {
    return <div>Loading SDK...</div>;
  }
  
  if (error) {
    return <div>Error loading SDK: {error.message}</div>;
  }

  return (
    <SDKContext.Provider value={{ sdk, loading, error }}>
      {children}
    </SDKContext.Provider>
  );
}

export function useSDK() {
  const context = useContext(SDKContext);
  if (!context) {
    throw new Error('useSDK must be used within SDKProvider');
  }
  return context;
}

export function useRunHistory(merchantId?: string) {
  const [runs, setRuns] = useState<any[]>([]);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<Error | null>(null);

  const fetchRuns = useCallback(async () => {
    setLoading(true);
    try {
      // Fetch runs from API
      setRuns([]);
    } catch (err) {
      setError(err as Error);
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    fetchRuns();
  }, [fetchRuns, merchantId]);

  return { runs, loading, error, refetch: fetchRuns };
}