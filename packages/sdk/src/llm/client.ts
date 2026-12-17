/**
 * BYOK LLM Client - OpenAI-compatible client using httpx/fetch
 */

import { SupervisorVerdict } from '../types';

export interface LLMConfig {
  provider: 'openai' | 'anthropic' | 'google' | 'openai-compatible' | 'none';
  apiKey: string;
  baseUrl?: string;
  model: string;
  timeoutMs?: number;
  maxTokens?: number;
  temperature?: number;
}

export interface LLMClient {
  review(summary: SupervisorSummary): Promise<SupervisorVerdict>;
}

export interface SupervisorSummary {
  runId: string;
  entityCount: number;
  horizon: number;
  qualityPassed: boolean;
  driftSeverity: 'none' | 'moderate' | 'significant';
  profitLiftPct: number;
  forecastSmape: number;
  elasticity: Record<string, number> | 'unknown';
  hasCompetitor: boolean;
  constraints: Record<string, unknown>;
}

export class OpenAICompatibleClient {
  private config: LLMConfig;
  private baseUrl: string;
  private headers: Record<string, string>;

  constructor(config: LLMConfig) {
    this.config = config;
    this.baseUrl = (config.baseUrl || 'https://api.openai.com/v1').replace(/\/$/, '');
    this.headers = {
      'Content-Type': 'application/json',
      'Authorization': `Bearer ${config.apiKey}`
    };
  }

  async review(summary: SupervisorSummary): Promise<SupervisorVerdict> {
    const prompt = this.buildPrompt(summary);
    const messages = [
      { role: 'system', content: this.systemPrompt() },
      { role: 'user', content: prompt }
    ];

    const payload = {
      model: this.config.model,
      messages,
      max_tokens: this.config.maxTokens ?? 512,
      temperature: this.config.temperature ?? 0.1,
      response_format: { type: 'json_object' }
    };

    const controller = new AbortController();
    const timeout = setTimeout(() => controller.abort(), this.config.timeoutMs ?? 30000);

    try {
      const response = await fetch(`${this.baseUrl}/chat/completions`, {
        method: 'POST',
        headers: this.headers,
        body: JSON.stringify(payload),
        signal: controller.signal
      });

      clearTimeout(timeout);

      if (!response.ok) {
        const errorText = await response.text();
        throw new Error(`LLM API error: ${response.status} ${errorText}`);
      }

      const data = await response.json();
      const content = data.choices?.[0]?.message?.content || '{}';
      
      return this.parseVerdict(content);
    } catch (error) {
      if (error instanceof Error && error.name === 'AbortError') {
        throw new Error('LLM request timeout');
      }
      throw error;
    }
  }

  private systemPrompt(): string {
    return `You are a pricing supervisor reviewing an automated pricing run. 
Your job is to evaluate whether the recommended prices should be published or held for human review.

DETERMINISTIC RULES (you CANNOT override these):
- If data quality failed: HOLD
- If significant drift detected: HOLD  
- If profit lift < -5%: HOLD
- If errors occurred: HOLD

YOUR ROLE (advisory only - can only ADD holds, never remove them):
- Review aggregate metrics and identify risks the deterministic rules miss
- Provide human-readable reasoning for your decision
- Assess confidence in the pricing recommendations

Respond with JSON:
{
  "decision": "publish" | "hold",
  "confidence": 0.0-1.0,
  "reasons": ["reason1", "reason2"],
  "risks": ["risk1", "risk2"]
}`;
  }

  private buildPrompt(summary: any): string {
    return `Review this pricing run and decide whether to publish or hold.

RUN SUMMARY:
- Run ID: ${summary.runId}
- Entities: ${summary.entityCount}
- Horizon: ${summary.horizon} periods
- Data Quality Passed: ${summary.qualityPassed}
- Drift Severity: ${summary.driftSeverity}
- Profit Lift: ${summary.profitLiftPct.toFixed(1)}%
- Forecast SMAPE: ${summary.forecastSmape.toFixed(1)}%
- Elasticity: ${JSON.stringify(summary.elasticity)}
- Has Competitor Data: ${summary.hasCompetitor}
- Constraints: ${JSON.stringify(summary.constraints)}

Respond with JSON only.`;
  }

  private parseVerdict(content: string): any {
    try {
      const data = JSON.parse(content);
      return {
        decision: data.decision || 'hold',
        confidence: typeof data.confidence === 'number' ? data.confidence : 0,
        reasons: Array.isArray(data.reasons) ? data.reasons : [],
        risks: Array.isArray(data.risks) ? data.risks : [],
        degraded: data.degraded ?? false
      };
    } catch (error) {
      console.error('Failed to parse LLM verdict:', error, content);
      return {
        decision: 'hold',
        confidence: 0,
        reasons: ['Failed to parse LLM response'],
        risks: ['Invalid LLM response format'],
        degraded: true
      };
    }
  }
}

export class NullLLMClient {
  async review(summary: any) {
    return {
      decision: 'publish',
      confidence: 1.0,
      reasons: ['LLM disabled; deterministic rules applied'],
      risks: [],
      degraded: false
    };
  }
}

export async function createLLMClient(config: {
  enabled: boolean;
  provider: string;
  baseUrl: string;
  model: string;
  apiKey: string;
  timeoutMs: number;
  maxTokens: number;
  temperature: number;
}) {
  if (!config.enabled || config.provider === 'none') {
    return new NullLLMClient();
  }

  if (config.provider === 'openai-compatible') {
    return new OpenAICompatibleClient({
      provider: 'openai-compatible',
      apiKey: config.apiKey,
      baseUrl: config.baseUrl,
      model: config.model,
      timeoutMs: config.timeoutMs,
      maxTokens: config.maxTokens,
      temperature: config.temperature
    });
  }

  throw new Error(`Unknown LLM provider: ${config.provider}`);
}