"""Tests for streamrag.gating.injection_gate."""

from __future__ import annotations

import hashlib
from unittest.mock import patch

from streamrag.gating.injection_gate import GateDecision, InjectionGate
from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode


# ── helpers ──────────────────────────────────────────────────────────────

def _node_id(file_path: str, entity_type: str, name: str) -> str:
    """Mirror the real node-ID scheme."""
    return hashlib.sha256(f"{file_path}:{entity_type}:{name}".encode()).hexdigest()[:16]


def _make_node(file_path: str, name: str, entity_type: str = "function") -> GraphNode:
    nid = _node_id(file_path, entity_type, name)
    return GraphNode(
        id=nid,
        type=entity_type,
        name=name,
        file_path=file_path,
        line_start=1,
        line_end=10,
    )


def _make_edge(src: GraphNode, tgt: GraphNode, edge_type: str = "calls") -> GraphEdge:
    return GraphEdge(source_id=src.id, target_id=tgt.id, edge_type=edge_type)


def _make_hub_graph() -> LiquidGraph:
    """core.py::process with 3 incoming from handler/cli/api + 2 outgoing to util/db.

    Also: util.py::validate has 1 incoming from core.py + 1 incoming from api.py
    so that util.py scores in the mini range (between 1.0 and 3.0).
    """
    g = LiquidGraph()

    process = _make_node("core.py", "process")
    handler = _make_node("handler.py", "handle")
    cli = _make_node("cli.py", "main")
    api = _make_node("api.py", "endpoint")
    validate = _make_node("util.py", "validate")
    save = _make_node("db.py", "save")

    for n in (process, handler, cli, api, validate, save):
        g.add_node(n)

    # 3 incoming edges from different files -> core.py
    g.add_edge(_make_edge(handler, process))
    g.add_edge(_make_edge(cli, process))
    g.add_edge(_make_edge(api, process))

    # 2 outgoing edges from core.py to different files
    g.add_edge(_make_edge(process, validate))
    g.add_edge(_make_edge(process, save))

    # Extra edge: api.py -> util.py (gives util.py 2 callers from 2 files)
    g.add_edge(_make_edge(api, validate))

    return g


def _make_leaf_graph() -> LiquidGraph:
    """leaf.py::helper with 0 cross-file edges."""
    g = LiquidGraph()
    helper = _make_node("leaf.py", "helper")
    g.add_node(helper)
    return g


# ── tests ────────────────────────────────────────────────────────────────

def test_hub_file_gets_full_injection():
    g = _make_hub_graph()
    gate = InjectionGate(g)
    decision = gate.should_inject_on_read("core.py")

    assert decision.should_inject is True
    assert decision.format_type == "hub"
    assert decision.budget >= 800


def test_leaf_file_gets_silence():
    g = _make_leaf_graph()
    gate = InjectionGate(g)
    decision = gate.should_inject_on_read("leaf.py")

    assert decision.should_inject is False
    assert decision.format_type == "silence"


def test_mid_tier_file_gets_mini():
    """util.py has 1 incoming edge from core.py → score should land in mini range."""
    g = _make_hub_graph()
    gate = InjectionGate(g)
    decision = gate.should_inject_on_read("util.py")

    assert decision.should_inject is True
    assert decision.format_type == "mini"
    assert decision.budget <= 400


def test_unknown_file_gets_silence():
    g = _make_hub_graph()
    gate = InjectionGate(g)
    decision = gate.should_inject_on_read("nonexistent.py")

    assert decision.should_inject is False


def test_dependency_query():
    g = _make_hub_graph()
    gate = InjectionGate(g)

    # Patch out embedding to force regex fallback
    with patch.object(gate, "_classify_by_embedding", return_value=None):
        decision = gate.classify_query("what calls process?")

    assert decision.query_type == "dependency"
    assert decision.format_type == "impact"


def test_architecture_query():
    g = _make_hub_graph()
    gate = InjectionGate(g)

    with patch.object(gate, "_classify_by_embedding", return_value=None):
        decision = gate.classify_query("list all persistence mechanisms")

    assert decision.query_type == "architectural"
    assert decision.format_type == "cluster"


def test_simple_query_gets_silence():
    g = _make_hub_graph()
    gate = InjectionGate(g)

    with patch.object(gate, "_classify_by_embedding", return_value=None):
        decision = gate.classify_query("fix the bug in auth.ts line 42")

    assert decision.query_type == "simple"
    assert decision.format_type == "silence"
