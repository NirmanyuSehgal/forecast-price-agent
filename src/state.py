from __future__ import annotations

import operator
from typing import Annotated, Any, TypedDict

from langchain_core.messages import BaseMessage


class AgentState(TypedDict, total=False):
    """Shared state contract for the LangGraph multi-agent workflow.

    Accumulator fields use reducers so parallel branches and graph
    re-invocations merge instead of overwriting. Keep this object lean and
    fully serializable (no live DB handles / model instances) for checkpointing.
    """

    run_id: str
    domain: str
    merchant_id: str | None
    store_id: str | None
    config: dict[str, Any]
    connector_config: dict[str, Any]
    domain_config: dict[str, Any]
    start: str | None
    end: str | None
    lags: list[int]
    rolling: list[int]
    horizon: int
    quantiles: list[float]
    covariates: list[str]
    forecast_models: list[str]

    messages: Annotated[list[BaseMessage], operator.add]
    findings: Annotated[list[str], operator.add]
    errors: Annotated[list[str], operator.add]
    error_count: int

    data_refs: dict[str, str]  # run-store keys for large frames (keeps checkpoints serializable)
    raw_data: Any  # convenience pointer (not checkpointed); use run_store
    feature_data: Any  # convenience pointer (not checkpointed); use run_store
    quality_report: dict[str, Any]
    forecast: dict[str, Any]
    forecast_model_name: str
    elasticity: dict[str, Any]
    prices: dict[str, Any]
    simulation: dict[str, Any]
    evaluation: dict[str, Any]
    approval: dict[str, Any]
    approved_prices: dict[str, Any]
    scenario_price: dict[str, Any]
    constraints: dict[str, Any]
