from __future__ import annotations

from langgraph.graph import END, StateGraph

from ..agents import (
    data_quality_node,
    elasticity_node,
    evaluation_node,
    features_node,
    forecasting_node,
    ingestion_node,
    optimizer_node,
    publish_node,
    simulation_node,
    supervisor_node,
    supervisor_should_publish,
)
from ..state import AgentState


def build_phase5_graph(checkpointer=None, hitl: bool = True):
    """Full agentic pipeline with supervisor gate + human-in-the-loop publish.

    Flow:
      ingestion -> data_quality -> features -> forecasting -> elasticity
      -> optimizer -> simulation -> evaluation
      -> (supervisor) -> publish  [interrupt_before='publish' for HITL]

    The supervisor is a deterministic state machine (no LLM): it routes to
    `publish` only when there are no fatal errors and the policy is not worse
    than baseline. `hitl=True` pauses before `publish` so a human can approve
    or reject; resume via graph.update_state + invoke(None, config).
    """
    from langgraph.checkpoint.memory import MemorySaver

    cp = checkpointer or MemorySaver()
    g = StateGraph(AgentState)
    g.add_node("ingestion", ingestion_node)
    g.add_node("data_quality", data_quality_node)
    g.add_node("features", features_node)
    g.add_node("forecasting", forecasting_node)
    g.add_node("elasticity", elasticity_node)
    g.add_node("optimizer", optimizer_node)
    g.add_node("simulation", simulation_node)
    g.add_node("evaluation", evaluation_node)
    g.add_node("supervisor", supervisor_node)
    g.add_node("publish", publish_node)

    g.set_entry_point("ingestion")
    g.add_edge("ingestion", "data_quality")
    g.add_edge("data_quality", "features")
    g.add_edge("features", "forecasting")
    g.add_edge("forecasting", "elasticity")
    g.add_edge("elasticity", "optimizer")
    g.add_edge("optimizer", "simulation")
    g.add_edge("simulation", "evaluation")
    g.add_edge("evaluation", "supervisor")

    g.add_conditional_edges(
        "supervisor",
        supervisor_should_publish,
        {"publish": "publish", "skip_publish": END},
    )
    g.add_edge("publish", END)

    if hitl:
        return g.compile(checkpointer=cp, interrupt_before=["publish"])
    return g.compile(checkpointer=cp)
