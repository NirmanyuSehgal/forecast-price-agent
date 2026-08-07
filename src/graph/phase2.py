from __future__ import annotations

from langgraph.graph import END, StateGraph

from ..agents import data_quality_node, features_node, ingestion_node
from ..state import AgentState


def build_phase2_graph():
    """Linear ingestion -> data_quality -> features pipeline.

    Each node reads/writes the shared ``AgentState`` contract. Designed to be
    composed later into the full supervisor-orchestrated workflow. Uses a
    MemorySaver checkpointer so runs are resumable in dev.
    """
    from langgraph.checkpoint.memory import MemorySaver

    g = StateGraph(AgentState)
    g.add_node("ingestion", ingestion_node)
    g.add_node("data_quality", data_quality_node)
    g.add_node("features", features_node)

    g.set_entry_point("ingestion")
    g.add_edge("ingestion", "data_quality")
    g.add_edge("data_quality", "features")
    g.add_edge("features", END)

    return g.compile(checkpointer=MemorySaver())
