from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from ..utils.logging import get_logger

logger = get_logger("llm")


@dataclass
class SupervisorVerdict:
    """Structured verdict from the LLM supervisor."""

    decision: str  # "publish" | "hold"
    confidence: float  # 0.0 - 1.0
    reasons: list[str]
    risks: list[str]
    degraded: bool = False


class LLMClient:
    """OpenAI-compatible chat completions client using httpx."""

    def __init__(
        self,
        base_url: str,
        api_key: Optional[str] = None,
        model: str = "llama3.2:3b",
        timeout_s: float = 30.0,
        max_tokens: int = 512,
        temperature: float = 0.1,
    ):
        self.base_url = base_url.rstrip("/")
        self.api_key = api_key
        self.model = model
        self.timeout_s = timeout_s
        self.max_tokens = max_tokens
        self.temperature = temperature
        self._client: Optional[httpx.AsyncClient] = None

    async def __aenter__(self) -> "LLMClient":
        self._client = httpx.AsyncClient(timeout=self.timeout_s)
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        if self._client:
            await self._client.aclose()
            self._client = None

    async def review(self, summary: dict[str, Any]) -> SupervisorVerdict:
        """Send the run summary to the LLM and parse the verdict."""
        if self._client is None:
            self._client = httpx.AsyncClient(timeout=self.timeout_s)

        prompt = self._build_prompt(summary)
        messages = [
            {"role": "system", "content": self._system_prompt()},
            {"role": "user", "content": prompt},
        ]

        payload = {
            "model": self.model,
            "messages": messages,
            "max_tokens": self.max_tokens,
            "temperature": self.temperature,
            "response_format": {"type": "json_object"},
        }

        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"

        try:
            resp = await self._client.post(
                f"{self.base_url}/chat/completions",
                headers=headers,
                json=payload,
            )
            resp.raise_for_status()
            data = resp.json()
            content = data["choices"][0]["message"]["content"]
            return self._parse_verdict(content)
        except Exception as exc:  # noqa: BLE001
            logger.error("llm_review_failed", error=str(exc))
            return SupervisorVerdict(
                decision="hold",
                confidence=0.0,
                reasons=[f"LLM call failed: {exc}"],
                risks=["LLM unavailable, falling back to deterministic rules"],
                degraded=True,
            )

    def _parse_verdict(self, content: str) -> SupervisorVerdict:
        """Parse the LLM response into a structured verdict."""
        try:
            data = json.loads(content)
            return SupervisorVerdict(
                decision=data.get("decision", "hold"),
                confidence=float(data.get("confidence", 0.0)),
                reasons=data.get("reasons", []),
                risks=data.get("risks", []),
                degraded=data.get("degraded", False),
            )
        except Exception as exc:  # noqa: BLE001
            logger.error("verdict_parse_failed", error=str(exc), content=content)
            return SupervisorVerdict(
                decision="hold",
                confidence=0.0,
                reasons=[f"Failed to parse verdict: {exc}"],
                risks=["Invalid LLM response format"],
                degraded=True,
            )

    def _system_prompt(self) -> str:
        return (
            "You are a pricing supervisor reviewing an automated pricing run. "
            "Your job is to evaluate whether the recommended prices should be published "
            "or held for human review. You CANNOT override deterministic safety rules "
            "(data quality failures, significant drift, negative profit lift, errors). "
            "You can ONLY add additional holds and provide reasoning. "
            "Respond with a JSON object containing: "
            "{'decision': 'publish'|'hold', 'confidence': 0.0-1.0, "
            "'reasons': [string], 'risks': [string]}."
        )

    def _build_prompt(self, summary: dict[str, Any]) -> str:
        """Build a compact, aggregate-only prompt from the run summary."""
        lines = [
            "Review the following pricing run summary and decide whether to publish or hold.",
            "Only aggregate metrics are provided; no raw customer data is included.",
            "",
            f"Run ID: {summary.get('run_id', 'unknown')}",
            f"Entities: {summary.get('entity_count', 'unknown')}",
            f"Horizon: {summary.get('horizon', 'unknown')} periods",
            f"Data quality passed: {summary.get('quality_passed', 'unknown')}",
            f"Drift severity: {summary.get('drift_severity', 'unknown')}",
            f"Profit lift: {summary.get('profit_lift_pct', 'unknown'):.1f}%",
            f"Forecast SMAPE: {summary.get('forecast_smape', 'unknown'):.1f}%",
            f"Elasticity estimate: {summary.get('elasticity', 'unknown')}",
            f"Has competitor data: {summary.get('has_competitor', False)}",
            f"Constraints: {summary.get('constraints', {})}",
            "",
            "Respond with JSON: {",
            '  "decision": "publish" or "hold",',
            '  "confidence": 0.0-1.0,',
            '  "reasons": ["reason1", "reason2"],',
            '  "risks": ["risk1", "risk2"]',
            "}",
        ]
        return "\n".join(str(v) for v in lines if v is not None)


class NullLLMClient:
    """Deterministic fallback when LLM is disabled."""

    async def review(self, summary: dict[str, Any]) -> SupervisorVerdict:
        return SupervisorVerdict(
            decision="publish",
            confidence=1.0,
            reasons=["LLM disabled; deterministic rules applied"],
            risks=[],
            degraded=False,
        )


async def create_llm_client(
    enabled: bool,
    provider: str,
    base_url: str,
    api_key: Optional[str],
    model: str,
    timeout_s: float,
    max_tokens: int,
    temperature: float,
) -> Any:
    """Factory to create the appropriate LLM client."""
    if not enabled or provider == "none":
        return NullLLMClient()

    if provider == "openai_compatible":
        return LLMClient(
            base_url=base_url,
            api_key=api_key,
            model=model,
            timeout_s=timeout_s,
            max_tokens=512,
            temperature=0.1,
        )

    raise ValueError(f"Unknown LLM provider: {provider}")
