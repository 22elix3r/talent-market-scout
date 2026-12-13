"""LangGraph Studio entry point exposing the compiled Talent Market Scout StateGraph."""

from __future__ import annotations

from scout.graph.builder import build_scout_graph

# LangGraph Studio / LangGraph CLI attaches its own durable checkpointer automatically.
graph = build_scout_graph()
