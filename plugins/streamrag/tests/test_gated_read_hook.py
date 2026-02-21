"""Tests for gated injection in pre_read_context.py fallback path.

These tests use DeltaGraphBridge to build real graphs and verify that
the InjectionGate correctly decides to inject (hub) or silence (leaf).
"""

from __future__ import annotations

from streamrag.bridge import DeltaGraphBridge
from streamrag.gating.injection_gate import InjectionGate
from streamrag.agent.context_builder import format_hub_context
from streamrag.models import CodeChange


def _build_hub_bridge():
    """Build a bridge where core.py is a hub: 3 callers from different files.

    core.py defines `process` which is called by handler.py, cli.py, and api.py.
    This gives core.py a high cross-file connectivity score (>= HUB_THRESHOLD).
    """
    bridge = DeltaGraphBridge()

    # core.py — the hub file
    bridge.process_change(CodeChange(
        file_path="core.py",
        old_content="",
        new_content=(
            "def process(data):\n"
            "    return data\n"
        ),
    ))

    # handler.py — calls process
    bridge.process_change(CodeChange(
        file_path="handler.py",
        old_content="",
        new_content=(
            "from core import process\n\n"
            "def handle():\n"
            "    return process({})\n"
        ),
    ))

    # cli.py — calls process
    bridge.process_change(CodeChange(
        file_path="cli.py",
        old_content="",
        new_content=(
            "from core import process\n\n"
            "def main():\n"
            "    process([])\n"
        ),
    ))

    # api.py — calls process
    bridge.process_change(CodeChange(
        file_path="api.py",
        old_content="",
        new_content=(
            "from core import process\n\n"
            "def endpoint():\n"
            "    return process(None)\n"
        ),
    ))

    return bridge


def _build_leaf_bridge():
    """Build a bridge where leaf.py is isolated: no cross-file callers."""
    bridge = DeltaGraphBridge()
    bridge.process_change(CodeChange(
        file_path="leaf.py",
        old_content="",
        new_content=(
            "def helper():\n"
            "    return 42\n"
        ),
    ))
    return bridge


def test_hub_file_gets_context():
    """core.py with 3 callers from different files should get hub injection."""
    bridge = _build_hub_bridge()
    gate = InjectionGate(bridge.graph)

    decision = gate.should_inject_on_read("core.py")

    assert decision.should_inject is True
    assert decision.format_type == "hub"
    assert decision.budget > 0

    # format_hub_context should return non-empty context mentioning "process"
    context = format_hub_context(bridge, "core.py", budget=decision.budget)
    assert len(context) > 0
    assert "process" in context


def test_leaf_file_gets_no_context():
    """leaf.py with no callers should get silence (no injection)."""
    bridge = _build_leaf_bridge()
    gate = InjectionGate(bridge.graph)

    decision = gate.should_inject_on_read("leaf.py")

    assert decision.should_inject is False
    assert decision.format_type == "silence"
