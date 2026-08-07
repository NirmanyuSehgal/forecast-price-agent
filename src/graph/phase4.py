from __future__ import annotations

from langgraph.graph import END, StateGraph

from ..agents import (
    data_quality_node,
    elasticity_node,
    features_node,
    forecasting_node,
    ingestion_node,
    optimizer_node,
)
from ..state import AgentState


def build_phase4_graph():
    """Full ingestion -> quality -> features -> forecast -> elasticity -> optimize.

    The elasticity node reads raw history (needs price/promo); the optimizer
    consumes the forecast + elasticity to produce constrained profit-maximizing
    prices. Uses a MemorySaver checkpointer (swap for PostgresSaver in prod).
    """
    from langgraph.checkpoint.memory import MemorySaver

    g = StateGraph(AgentState)
    g.add_node("ingestion", ingestion_node)
    g.add_node("data_quality", data_quality_node)
    g.add_node("features", features_node)
    g.add_node("forecasting", forecasting_node)
    g.add_node("elasticity", elasticity_node)
    g.add_node("optimizer", optimizer_node)

    g.set_entry_point("ingestion")
    g.add_edge("ingestion", "data_quality")
    g.add_edge("data_quality", "features")
    g.add_edge("features", "forecasting")
    g.add_edge("forecasting", "elasticity")
    g.add_edge("elasticity", "optimizer")
    g.add_edge("optimizer", END)

    return g.compile(checkpointer=MemorySaver())
