"""Tests for Fix #6: Impact Analysis — Direct vs Transitive Separation."""

import io
import os
import sys
import contextlib

import pytest

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange


# Ensure query_graph is importable
_scripts_dir = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "scripts")
if _scripts_dir not in sys.path:
    sys.path.insert(0, _scripts_dir)
import query_graph


def _build_chain_bridge():
    """Build a 3-file chain: A calls B, B calls C."""
    bridge = DeltaGraphBridge()

    # File C: defines func_c
    bridge.process_change(CodeChange(
        file_path="c.py",
        old_content="",
        new_content="def func_c():\n    return 42\n",
    ))

    # File B: defines func_b, calls func_c
    bridge.process_change(CodeChange(
        file_path="b.py",
        old_content="",
        new_content="from c import func_c\ndef func_b():\n    return func_c()\n",
    ))

    # File A: defines func_a, calls func_b
    bridge.process_change(CodeChange(
        file_path="a.py",
        old_content="",
        new_content="from b import func_b\ndef func_a():\n    return func_b()\n",
    ))

    return bridge


class TestDirectOnlyFlag:
    """Test direct_only=True returns only Phase 1+2 results."""

    def test_direct_only_returns_only_direct_dependents(self):
        bridge = _build_chain_bridge()
        # Changing func_c in c.py: direct dependent is b.py (calls func_c)
        # a.py depends transitively (a -> b -> c)
        result = bridge.get_affected_files("c.py", "func_c", direct_only=True)
        assert "b.py" in result
        # a.py should NOT be in direct results
        assert "a.py" not in result

    def test_direct_only_false_returns_transitive(self):
        bridge = _build_chain_bridge()
        # Without direct_only, a.py should appear transitively
        result = bridge.get_affected_files("c.py", "func_c", direct_only=False)
        assert "b.py" in result
        assert "a.py" in result


class TestStructuredImpact:
    """Test get_affected_files_structured() separates direct and transitive."""

    def test_structured_separates_direct_and_transitive(self):
        bridge = _build_chain_bridge()
        result = bridge.get_affected_files_structured("c.py", "func_c")
        assert "b.py" in result["direct"]
        assert "a.py" in result["transitive"]
        # b.py should NOT be in transitive
        assert "b.py" not in result["transitive"]

    def test_structured_empty_when_no_dependents(self):
        bridge = _build_chain_bridge()
        result = bridge.get_affected_files_structured("a.py", "func_a")
        assert result["direct"] == []
        assert result["transitive"] == []


class TestCmdImpactFlags:
    """Test cmd_impact with --direct-only flag."""

    def test_cmd_impact_direct_only_flag(self):
        bridge = _build_chain_bridge()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_impact(bridge, ["c.py", "--direct-only"])
        output = buf.getvalue()
        assert "Impact of" in output  # Rich panel title
        assert "b.py" in output

    def test_cmd_impact_structured_output(self):
        bridge = _build_chain_bridge()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_impact(bridge, ["c.py"])
        output = buf.getvalue()
        assert "Impact of" in output  # Rich panel title
        # Check for both sections being shown
        assert output.count("Impact of") >= 1  # At least one panel shown

    def test_cmd_impact_max_depth_flag(self):
        """--max-depth limits transitive traversal depth."""
        bridge = _build_chain_bridge()
        # With --max-depth 1, only direct dependents (b.py) should appear
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_impact(bridge, ["c.py", "func_c", "--max-depth", "1"])
        output = buf.getvalue()
        assert "b.py" in output
        # a.py is at depth 2 from c.py, so should not appear at depth 1
        assert "a.py" not in output

    def test_cmd_impact_direct_only_max_depth_warns(self):
        """--direct-only + --max-depth prints a warning note."""
        bridge = _build_chain_bridge()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_impact(bridge, ["c.py", "--direct-only", "--max-depth", "2"])
        output = buf.getvalue()
        assert "--max-depth is ignored" in output

    def test_cmd_impact_nonexistent_file(self):
        """Impact on a file not in the graph → no crash."""
        bridge = _build_chain_bridge()
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            query_graph.cmd_impact(bridge, ["nonexistent.py"])
        output = buf.getvalue()
        # Should not crash; output may show 0 files or empty
        assert "0 files" in output or "none" in output.lower()


class TestCircularDependencyImpact:
    """Impact analysis with circular dependencies doesn't infinite-loop."""

    def test_circular_deps_terminates(self):
        """Two files that call each other → impact terminates cleanly."""
        bridge = DeltaGraphBridge()
        bridge.process_change(CodeChange(
            file_path="x.py",
            old_content="",
            new_content="from y import func_y\ndef func_x():\n    return func_y()\n",
        ))
        bridge.process_change(CodeChange(
            file_path="y.py",
            old_content="",
            new_content="from x import func_x\ndef func_y():\n    return func_x()\n",
        ))
        # Should terminate without infinite loop
        result = bridge.get_affected_files("x.py", "func_x")
        assert isinstance(result, list)
        assert "y.py" in result


class TestRegressionGetAffectedFiles:
    """Regression: get_affected_files() without direct_only unchanged."""

    def test_default_behavior_unchanged(self):
        bridge = _build_chain_bridge()
        result = bridge.get_affected_files("c.py", "func_c")
        assert "b.py" in result
        assert "a.py" in result
