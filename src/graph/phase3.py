from __future__ import annotations

from langgraph.graph import END, StateGraph

from ..agents import data_quality_node, features_node, forecasting_node, ingestion_node
from ..state import AgentState


def build_phase3_graph():
    """Ingestion -> DataQuality -> Features -> Forecasting pipeline.

    Each node reads/writes the shared ``AgentState``. Uses a MemorySaver
    checkpointer so runs are resumable in dev. The forecasting node backtests
    candidate models (Chronos-2, LightGBM), selects the best by SMAPE, and
    produces a probabilistic forecast stored in the run store.
    """
    from langgraph.checkpoint.memory import MemorySaver

    g = StateGraph(AgentState)
    g.add_node("ingestion", ingestion_node)
    g.add_node("data_quality", data_quality_node)
    g.add_node("features", features_node)
    g.add_node("forecasting", forecasting_node)

    g.set_entry_point("ingestion")
    g.add_edge("ingestion", "data_quality")
    g.add_edge("data_quality", "features")
    g.add_edge("features", "forecasting")
    g.add_edge("forecasting", END)

    return g.compile(checkpointer=MemorySaver())
