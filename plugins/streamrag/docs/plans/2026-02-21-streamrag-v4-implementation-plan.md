# StreamRAG v4: MCP-First Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace hook-based push model with pull-based MCP tools, reducing token overhead from ~1M to <100K per session while improving accuracy.

**Architecture:** MCP server (stdin/stdout JSON-RPC) communicates with existing StreamRAG daemon via Unix socket. 15 tools exposed. 3 hooks removed, 2 retained (silent graph update + context survival). All query logic reuses existing `DeltaGraphBridge` + `LiquidGraph` methods.

**Tech Stack:** Python 3.10+, `mcp` SDK (FastMCP), existing daemon infrastructure, existing graph engine.

**Design Doc:** `docs/plans/2026-02-21-streamrag-v4-mcp-redesign.md`

---

## Phase 1: LLM-Optimized Formatters

The foundation — every MCP tool uses these formatters to produce concise, token-efficient output.

### Task 1: Create LLM formatter module

**Files:**
- Create: `streamrag/mcp_tools/__init__.py`
- Create: `streamrag/mcp_tools/formatting.py`
- Test: `tests/test_mcp_tools/__init__.py`
- Test: `tests/test_mcp_tools/test_formatting.py`

**Step 1: Write failing tests for LLM formatters**

```python
# tests/test_mcp_tools/__init__.py
# (empty)

# tests/test_mcp_tools/test_formatting.py
"""Tests for LLM-optimized output formatters."""
import pytest
from streamrag.models import GraphNode, GraphEdge
from streamrag.mcp_tools.formatting import (
    fmt_node,
    fmt_edge,
    fmt_callers,
    fmt_callees,
    fmt_file_deps,
    fmt_impact,
    fmt_file_entities,
    fmt_path,
    fmt_dead_code,
    fmt_cycles,
    fmt_architecture,
    fmt_scope,
    truncate_results,
)


def _make_node(name, type_="function", file="src/core.py", line=10):
    return GraphNode(
        id=f"{file}::{name}",
        type=type_,
        name=name,
        file_path=file,
        line_start=line,
        line_end=line + 5,
        properties={},
    )


def _make_edge(src_id, tgt_id, edge_type="calls"):
    return GraphEdge(
        source_id=src_id,
        target_id=tgt_id,
        edge_type=edge_type,
        properties={},
    )


class TestFmtNode:
    def test_basic(self):
        node = _make_node("process", "function", "src/core.py", 42)
        assert fmt_node(node) == "process (fn, src/core.py:42)"

    def test_class(self):
        node = _make_node("AuthManager", "class", "src/auth.py", 10)
        assert fmt_node(node) == "AuthManager (cls, src/auth.py:10)"

    def test_import(self):
        node = _make_node("os", "import", "src/util.py", 1)
        assert fmt_node(node) == "os (imp, src/util.py:1)"

    def test_variable(self):
        node = _make_node("CONFIG", "variable", "src/config.py", 5)
        assert fmt_node(node) == "CONFIG (var, src/config.py:5)"


class TestFmtCallers:
    def test_basic(self):
        target = _make_node("validate", "function", "src/auth.py", 20)
        callers = [
            (_make_node("login", "function", "src/api.py", 50), "calls"),
            (_make_node("register", "function", "src/api.py", 80), "calls"),
        ]
        result = fmt_callers(target, callers)
        assert "validate (fn, src/auth.py:20)" in result
        assert "src/api.py:login:50" in result
        assert "src/api.py:register:80" in result

    def test_empty(self):
        target = _make_node("orphan", "function", "src/util.py", 1)
        result = fmt_callers(target, [])
        assert "no callers" in result.lower()


class TestFmtImpact:
    def test_structured(self):
        result = fmt_impact(
            target="validate",
            target_file="src/auth.py",
            direct=["src/api.py", "src/middleware.py"],
            transitive=["src/main.py", "src/routes.py", "tests/test_auth.py"],
        )
        assert "Direct (2)" in result
        assert "Transitive (3)" in result
        assert "src/api.py" in result

    def test_no_impact(self):
        result = fmt_impact("orphan", "src/util.py", [], [])
        assert "no impact" in result.lower()


class TestTruncate:
    def test_under_limit(self):
        items = ["a", "b", "c"]
        assert truncate_results(items, max_items=5) == items

    def test_over_limit(self):
        items = [f"item_{i}" for i in range(50)]
        result = truncate_results(items, max_items=30)
        assert len(result) == 31  # 30 items + "... and 20 more"
        assert "... and 20 more" in result[-1]
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_mcp_tools/test_formatting.py -x -q`
Expected: FAIL (module not found)

**Step 3: Write LLM formatter implementation**

```python
# streamrag/mcp_tools/__init__.py
"""StreamRAG MCP tools — pull-based graph intelligence for Claude Code."""

# streamrag/mcp_tools/formatting.py
"""LLM-optimized output formatters.

Design principles:
- One entity = one line
- Arrows: -> calls/depends, <- called-by
- Max 30 results per output, truncated with count
- No prose, no Rich markup — plain structured text
- Minimal tokens, maximum signal
"""
from __future__ import annotations

from typing import List, Optional, Tuple

from streamrag.models import GraphNode, GraphEdge


# Type abbreviations for compact output
_TYPE_ABBREV = {
    "function": "fn",
    "class": "cls",
    "method": "fn",
    "import": "imp",
    "variable": "var",
    "constant": "const",
    "interface": "iface",
    "type_alias": "type",
    "enum": "enum",
    "module": "mod",
    "decorator": "dec",
    "property": "prop",
}

DEFAULT_MAX_ITEMS = 30


def fmt_node(node: GraphNode) -> str:
    """Format a node as: name (type, file:line)"""
    abbrev = _TYPE_ABBREV.get(node.type, node.type[:3])
    return f"{node.name} ({abbrev}, {node.file_path}:{node.line_start})"


def fmt_edge(edge: GraphEdge, target_node: GraphNode) -> str:
    """Format an edge target as: file:name:line"""
    return f"{target_node.file_path}:{target_node.name}:{target_node.line_start}"


def fmt_callers(
    target: GraphNode, callers: List[Tuple[GraphNode, str]]
) -> str:
    """Format callers list.

    Output:
      validate (fn, src/auth.py:20) <- src/api.py:login:50, src/api.py:register:80
    """
    if not callers:
        return f"{fmt_node(target)} <- no callers found"
    caller_strs = [fmt_edge(None, c) for c, _ in callers]
    return f"{fmt_node(target)} <- {', '.join(caller_strs)}"


def fmt_callees(
    target: GraphNode, callees: List[Tuple[GraphNode, str]]
) -> str:
    """Format callees list.

    Output:
      process (fn, src/core.py:10) -> src/db.py:save:20, src/log.py:info:5
    """
    if not callees:
        return f"{fmt_node(target)} -> no callees found"
    callee_strs = [fmt_edge(None, c) for c, _ in callees]
    return f"{fmt_node(target)} -> {', '.join(callee_strs)}"


def fmt_file_deps(file_path: str, deps: List[str]) -> str:
    """Format file dependencies."""
    if not deps:
        return f"{file_path} -> no dependencies"
    lines = [f"{file_path} imports:"]
    for dep in deps:
        lines.append(f"  {dep}")
    return "\n".join(lines)


def fmt_file_rdeps(file_path: str, rdeps: List[str], depth: int = 1) -> str:
    """Format reverse file dependencies."""
    if not rdeps:
        return f"{file_path} <- no dependents"
    lines = [f"{file_path} imported by (depth={depth}):"]
    for rdep in rdeps:
        lines.append(f"  {rdep}")
    return "\n".join(lines)


def fmt_impact(
    target: str,
    target_file: str,
    direct: List[str],
    transitive: List[str],
) -> str:
    """Format impact analysis result.

    Output:
      Changing target (target_file):
      Direct (2): file1.py, file2.py
      Transitive (3): file3.py, file4.py, file5.py
      Risk: HIGH|MEDIUM|LOW
    """
    total = len(direct) + len(transitive)
    if total == 0:
        return f"Changing {target} ({target_file}): no impact detected"

    risk = "HIGH" if len(direct) >= 3 else ("MEDIUM" if total >= 3 else "LOW")
    lines = [f"Changing {target} ({target_file}):"]
    if direct:
        lines.append(f"  Direct ({len(direct)}): {', '.join(direct)}")
    if transitive:
        lines.append(
            f"  Transitive ({len(transitive)}): {', '.join(transitive)}"
        )
    lines.append(f"  Risk: {risk}")
    return "\n".join(lines)


def fmt_file_entities(
    file_path: str,
    entities: List[Tuple[GraphNode, List[Tuple[GraphNode, str]], List[Tuple[GraphNode, str]]]],
) -> str:
    """Format all entities in a file with their relationships.

    Each entity: name (type, :line) <- callers | -> callees
    """
    if not entities:
        return f"{file_path}: no entities found"
    lines = [f"{file_path} ({len(entities)} entities):"]
    for node, incoming, outgoing in entities:
        abbrev = _TYPE_ABBREV.get(node.type, node.type[:3])
        parts = [f"  {node.name} ({abbrev}, :{node.line_start})"]
        if incoming:
            caller_names = [f"{c.file_path}:{c.name}" for c, _ in incoming[:5]]
            parts.append(f" <- {', '.join(caller_names)}")
            if len(incoming) > 5:
                parts.append(f" +{len(incoming) - 5} more")
        if outgoing:
            callee_names = [f"{c.file_path}:{c.name}" for c, _ in outgoing[:5]]
            parts.append(f" -> {', '.join(callee_names)}")
            if len(outgoing) > 5:
                parts.append(f" +{len(outgoing) - 5} more")
        lines.append("".join(parts))
    return "\n".join(lines)


def fmt_path(
    source: str, target: str, path_nodes: List[GraphNode]
) -> str:
    """Format shortest path: A -> B -> C -> D"""
    if not path_nodes:
        return f"No path found from {source} to {target}"
    node_strs = [f"{n.name} ({n.file_path}:{n.line_start})" for n in path_nodes]
    return f"Path: {' -> '.join(node_strs)}"


def fmt_dead_code(dead_nodes: List[GraphNode]) -> str:
    """Format dead code list."""
    if not dead_nodes:
        return "No dead code found"
    lines = [f"Dead code ({len(dead_nodes)} entities):"]
    for node in dead_nodes:
        lines.append(f"  {fmt_node(node)}")
    return "\n".join(lines)


def fmt_cycles(cycles: List[List[str]]) -> str:
    """Format circular dependency cycles."""
    if not cycles:
        return "No circular dependencies found"
    lines = [f"Circular dependencies ({len(cycles)} cycles):"]
    for i, cycle in enumerate(cycles, 1):
        lines.append(f"  {i}. {' -> '.join(cycle)} -> {cycle[0]}")
    return "\n".join(lines)


def fmt_architecture(
    total_nodes: int,
    total_edges: int,
    total_files: int,
    top_modules: List[Tuple[str, int]],
    entry_points: List[GraphNode],
    hot_spots: List[Tuple[str, int]],
) -> str:
    """Format architecture summary."""
    lines = [
        f"Architecture: {total_nodes} entities, {total_edges} edges, {total_files} files",
        "",
        "Key modules (by entity count):",
    ]
    for mod, count in top_modules[:10]:
        lines.append(f"  {mod}: {count}")
    if entry_points:
        lines.append("")
        lines.append("Entry points:")
        for ep in entry_points[:10]:
            lines.append(f"  {fmt_node(ep)}")
    if hot_spots:
        lines.append("")
        lines.append("Hot spots (most depended on):")
        for name, count in hot_spots[:10]:
            lines.append(f"  {name}: {count} dependents")
    return "\n".join(lines)


def fmt_scope(
    task: str,
    files: List[Tuple[str, float, str]],
) -> str:
    """Format scope_task result.

    files: List of (file_path, relevance_score, brief_reason)
    """
    if not files:
        return f'Task: "{task}"\nNo relevant files found in graph'
    lines = [f'Task: "{task}"', f"Relevant files ({len(files)}):"]
    for i, (path, score, reason) in enumerate(files, 1):
        lines.append(f"  {i}. {path} — {reason}")
    return "\n".join(lines)


def truncate_results(
    items: List[str], max_items: int = DEFAULT_MAX_ITEMS
) -> List[str]:
    """Truncate a list with '... and N more' suffix."""
    if len(items) <= max_items:
        return items
    remaining = len(items) - max_items
    return items[:max_items] + [f"... and {remaining} more"]
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_mcp_tools/test_formatting.py -x -q`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/mcp_tools/__init__.py streamrag/mcp_tools/formatting.py \
        tests/test_mcp_tools/__init__.py tests/test_mcp_tools/test_formatting.py
git commit -m "feat(mcp): add LLM-optimized output formatters"
```

---

## Phase 2: MCP Server Skeleton

### Task 2: Create MCP server with daemon integration

**Files:**
- Create: `streamrag/mcp_server.py`
- Test: `tests/test_mcp_tools/test_mcp_server.py`

**Step 1: Write failing test for MCP server initialization and daemon connection**

```python
# tests/test_mcp_tools/test_mcp_server.py
"""Tests for MCP server daemon integration layer."""
import pytest
from unittest.mock import MagicMock, patch
from streamrag.mcp_server import StreamRAGMCPServer


class TestStreamRAGMCPServer:
    def test_init(self):
        server = StreamRAGMCPServer(project_path="/tmp/test-project")
        assert server.project_path == "/tmp/test-project"
        assert server._bridge is None  # lazy

    def test_get_bridge_creates_on_demand(self, tmp_path):
        server = StreamRAGMCPServer(project_path=str(tmp_path))
        bridge = server._get_bridge()
        assert bridge is not None
        assert bridge.graph is not None

    def test_daemon_query_with_fallback(self, tmp_path):
        """When daemon unavailable, falls back to direct bridge."""
        server = StreamRAGMCPServer(project_path=str(tmp_path))
        # No daemon running, should fall back gracefully
        result = server._query_daemon({"cmd": "ping"})
        assert result is None  # no daemon = None

    def test_ensure_bridge_caches(self, tmp_path):
        server = StreamRAGMCPServer(project_path=str(tmp_path))
        b1 = server._get_bridge()
        b2 = server._get_bridge()
        assert b1 is b2  # same instance
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_mcp_tools/test_mcp_server.py -x -q`
Expected: FAIL (module not found)

**Step 3: Write MCP server implementation**

```python
# streamrag/mcp_server.py
"""StreamRAG MCP Server — pull-based graph intelligence for Claude Code.

Architecture:
  Claude Code <-> MCP Server (stdin/stdout JSON-RPC) <-> Daemon (Unix socket)

The MCP server is a thin translation layer:
1. Receives JSON-RPC tool calls from Claude Code
2. Routes to daemon for fast in-memory graph queries
3. Falls back to direct bridge loading if daemon unavailable
4. Formats output using LLM-optimized formatters (minimal tokens)

Usage:
  python -m streamrag.mcp_server --project-path /path/to/project
"""
from __future__ import annotations

import logging
import os
import sys
from typing import Optional

from streamrag.bridge import DeltaGraphBridge
from streamrag.daemon_client import send_request, ensure_daemon
from streamrag.graph import LiquidGraph

logger = logging.getLogger(__name__)

# Send all logging to stderr (stdout reserved for MCP JSON-RPC)
logging.basicConfig(
    stream=sys.stderr,
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
)


class StreamRAGMCPServer:
    """Core server that bridges MCP tools to the graph engine.

    Each tool method:
    1. Tries daemon (fast path, ~50ms)
    2. Falls back to direct bridge (slow path, ~500ms first call)
    3. Formats output for LLM consumption
    """

    def __init__(self, project_path: str) -> None:
        self.project_path = os.path.abspath(project_path)
        self._bridge: Optional[DeltaGraphBridge] = None

    def _query_daemon(self, request: dict, timeout: float = 2.0) -> Optional[dict]:
        """Send request to daemon, return response or None on failure."""
        try:
            return send_request(self.project_path, request, timeout=timeout)
        except Exception:
            return None

    def _get_bridge(self) -> DeltaGraphBridge:
        """Get or create a bridge instance (lazy, cached)."""
        if self._bridge is None:
            self._bridge = DeltaGraphBridge(graph=LiquidGraph())
        return self._bridge

    def _ensure_graph_loaded(self) -> DeltaGraphBridge:
        """Ensure the bridge has a loaded graph, loading from disk if needed."""
        bridge = self._get_bridge()
        if bridge.graph.node_count == 0:
            # Try loading from daemon's persisted state
            storage_dir = os.path.expanduser("~/.claude/streamrag")
            import hashlib
            project_hash = hashlib.sha256(
                self.project_path.encode()
            ).hexdigest()[:12]
            pkl_path = os.path.join(storage_dir, f"default_{project_hash}.pkl")
            if os.path.exists(pkl_path):
                try:
                    import pickle
                    with open(pkl_path, "rb") as f:
                        loaded = pickle.load(f)
                    if isinstance(loaded, DeltaGraphBridge):
                        self._bridge = loaded
                    elif isinstance(loaded, LiquidGraph):
                        self._bridge = DeltaGraphBridge(graph=loaded)
                except Exception as e:
                    logger.warning("Failed to load graph from %s: %s", pkl_path, e)
        return self._bridge


def create_mcp_app(project_path: str):
    """Create the FastMCP application with all tools registered.

    Returns the FastMCP instance ready to run.
    """
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        logger.error(
            "mcp package not installed. Install with: pip install mcp"
        )
        sys.exit(1)

    mcp = FastMCP(
        "StreamRAG",
        instructions=(
            "StreamRAG provides code graph tools for structural code understanding. "
            "Use these tools for relationship queries (callers, deps, impact) "
            "instead of grep. Use scope_task before starting multi-file tasks."
        ),
    )

    server = StreamRAGMCPServer(project_path=project_path)

    # Tools are registered in streamrag/mcp_tools/ modules
    # and attached to this mcp instance via register_tools()
    from streamrag.mcp_tools import register_all_tools
    register_all_tools(mcp, server)

    return mcp


def main():
    """Entry point: python -m streamrag.mcp_server --project-path PATH"""
    import argparse

    parser = argparse.ArgumentParser(description="StreamRAG MCP Server")
    parser.add_argument(
        "--project-path",
        default=os.getcwd(),
        help="Project root path (default: cwd)",
    )
    args = parser.parse_args()

    app = create_mcp_app(args.project_path)
    app.run(transport="stdio")


if __name__ == "__main__":
    main()
```

**Step 4: Run tests**

Run: `python -m pytest tests/test_mcp_tools/test_mcp_server.py -x -q`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/mcp_server.py tests/test_mcp_tools/test_mcp_server.py
git commit -m "feat(mcp): add MCP server skeleton with daemon integration"
```

---

## Phase 3: Navigation Tools (5 tools)

### Task 3: Implement find_symbol, get_callers, get_callees

**Files:**
- Create: `streamrag/mcp_tools/navigation.py`
- Test: `tests/test_mcp_tools/test_navigation.py`
- Modify: `streamrag/mcp_tools/__init__.py`

**Step 1: Write failing tests**

```python
# tests/test_mcp_tools/test_navigation.py
"""Tests for navigation MCP tools."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import GraphNode, GraphEdge
from streamrag.mcp_tools.navigation import (
    tool_find_symbol,
    tool_get_callers,
    tool_get_callees,
    tool_get_file_deps,
    tool_get_file_rdeps,
)
from streamrag.mcp_server import StreamRAGMCPServer


def _build_test_graph():
    """Build a small test graph with known relationships."""
    g = LiquidGraph()
    # Add nodes
    nodes = [
        GraphNode("src/auth.py::validate", "function", "validate",
                  "src/auth.py", 20, 40, {}),
        GraphNode("src/auth.py::hash_pw", "function", "hash_pw",
                  "src/auth.py", 45, 55, {}),
        GraphNode("src/api.py::login", "function", "login",
                  "src/api.py", 10, 30, {}),
        GraphNode("src/api.py::register", "function", "register",
                  "src/api.py", 35, 60, {}),
        GraphNode("src/main.py::app", "variable", "app",
                  "src/main.py", 1, 1, {}),
    ]
    for n in nodes:
        g.add_node(n)
    # Add edges: login->validate, register->validate, validate->hash_pw
    edges = [
        GraphEdge("src/api.py::login", "src/auth.py::validate", "calls", {}),
        GraphEdge("src/api.py::register", "src/auth.py::validate", "calls", {}),
        GraphEdge("src/auth.py::validate", "src/auth.py::hash_pw", "calls", {}),
    ]
    for e in edges:
        g.add_edge(e)
    return g


def _make_server(graph):
    server = StreamRAGMCPServer.__new__(StreamRAGMCPServer)
    server.project_path = "/tmp/test"
    server._bridge = DeltaGraphBridge(graph=graph)
    return server


class TestFindSymbol:
    def test_exact_match(self):
        server = _make_server(_build_test_graph())
        result = tool_find_symbol(server, name="validate")
        assert "validate" in result
        assert "src/auth.py" in result
        assert "20" in result

    def test_not_found(self):
        server = _make_server(_build_test_graph())
        result = tool_find_symbol(server, name="nonexistent")
        assert "not found" in result.lower()

    def test_multiple_matches(self):
        g = LiquidGraph()
        g.add_node(GraphNode("a.py::foo", "function", "foo", "a.py", 1, 5, {}))
        g.add_node(GraphNode("b.py::foo", "function", "foo", "b.py", 1, 5, {}))
        server = _make_server(g)
        result = tool_find_symbol(server, name="foo")
        assert "a.py" in result
        assert "b.py" in result


class TestGetCallers:
    def test_basic(self):
        server = _make_server(_build_test_graph())
        result = tool_get_callers(server, name="validate")
        assert "login" in result
        assert "register" in result

    def test_no_callers(self):
        server = _make_server(_build_test_graph())
        result = tool_get_callers(server, name="login")
        assert "no callers" in result.lower()


class TestGetCallees:
    def test_basic(self):
        server = _make_server(_build_test_graph())
        result = tool_get_callees(server, name="validate")
        assert "hash_pw" in result

    def test_no_callees(self):
        server = _make_server(_build_test_graph())
        result = tool_get_callees(server, name="hash_pw")
        assert "no callees" in result.lower()


class TestGetFileDeps:
    def test_basic(self):
        server = _make_server(_build_test_graph())
        result = tool_get_file_deps(server, file="src/api.py")
        assert "src/auth.py" in result

    def test_no_deps(self):
        server = _make_server(_build_test_graph())
        result = tool_get_file_deps(server, file="src/auth.py")
        # auth.py calls hash_pw which is in the same file
        assert "no dependencies" in result.lower() or "src/auth.py" not in result


class TestGetFileRdeps:
    def test_basic(self):
        server = _make_server(_build_test_graph())
        result = tool_get_file_rdeps(server, file="src/auth.py")
        assert "src/api.py" in result
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_mcp_tools/test_navigation.py -x -q`
Expected: FAIL

**Step 3: Implement navigation tools**

```python
# streamrag/mcp_tools/navigation.py
"""Navigation MCP tools — find definitions, callers, callees, deps."""
from __future__ import annotations

from typing import List, Optional, Tuple

from streamrag.mcp_tools.formatting import (
    fmt_node, fmt_callers, fmt_callees, fmt_file_deps, fmt_file_rdeps,
    truncate_results,
)
from streamrag.models import GraphNode

if __import__("typing").TYPE_CHECKING:
    from streamrag.mcp_server import StreamRAGMCPServer


def _resolve_nodes(server: "StreamRAGMCPServer", name: str,
                   type_filter: Optional[str] = None) -> List[GraphNode]:
    """Resolve a name to graph nodes. Tries exact then regex."""
    bridge = server._ensure_graph_loaded()
    nodes = bridge.graph.get_nodes_by_name(name)
    if not nodes:
        # Try suffix/partial match
        nodes = bridge.graph.query(name=name)
    if type_filter:
        nodes = [n for n in nodes if n.type == type_filter]
    return nodes


def _get_callers_for_node(server: "StreamRAGMCPServer",
                          node: GraphNode) -> List[Tuple[GraphNode, str]]:
    """Get all callers of a node with edge types."""
    bridge = server._ensure_graph_loaded()
    edges = bridge.graph.get_incoming_edges(node.id)
    result = []
    for edge in edges:
        source = bridge.graph.get_node(edge.source_id)
        if source:
            result.append((source, edge.edge_type))
    return result


def _get_callees_for_node(server: "StreamRAGMCPServer",
                          node: GraphNode) -> List[Tuple[GraphNode, str]]:
    """Get all callees of a node with edge types."""
    bridge = server._ensure_graph_loaded()
    edges = bridge.graph.get_outgoing_edges(node.id)
    result = []
    for edge in edges:
        target = bridge.graph.get_node(edge.target_id)
        if target:
            result.append((target, edge.edge_type))
    return result


def tool_find_symbol(server: "StreamRAGMCPServer", name: str,
                     type: Optional[str] = None) -> str:
    """Find where a function/class/variable is defined."""
    nodes = _resolve_nodes(server, name, type_filter=type)
    if not nodes:
        return f"Symbol '{name}' not found in graph"
    lines = []
    for node in nodes[:20]:
        lines.append(fmt_node(node))
    return "\n".join(lines)


def tool_get_callers(server: "StreamRAGMCPServer", name: str,
                     depth: int = 1) -> str:
    """Find everything that calls or imports a given function/class."""
    nodes = _resolve_nodes(server, name)
    if not nodes:
        return f"Symbol '{name}' not found in graph"
    results = []
    for node in nodes:
        callers = _get_callers_for_node(server, node)
        results.append(fmt_callers(node, callers))
    return "\n".join(results)


def tool_get_callees(server: "StreamRAGMCPServer", name: str) -> str:
    """Find everything a given function/class calls or imports."""
    nodes = _resolve_nodes(server, name)
    if not nodes:
        return f"Symbol '{name}' not found in graph"
    results = []
    for node in nodes:
        callees = _get_callees_for_node(server, node)
        results.append(fmt_callees(node, callees))
    return "\n".join(results)


def tool_get_file_deps(server: "StreamRAGMCPServer", file: str) -> str:
    """Find what files a given file imports/depends on."""
    bridge = server._ensure_graph_loaded()
    nodes = bridge.graph.get_nodes_by_file(file)
    if not nodes:
        # Try suffix match
        all_files = {n.file_path for n in bridge.graph.get_all_nodes()}
        matches = [f for f in all_files if f.endswith(file)]
        if matches:
            file = matches[0]
            nodes = bridge.graph.get_nodes_by_file(file)
    if not nodes:
        return f"File '{file}' not found in graph"

    dep_files = set()
    for node in nodes:
        for edge in bridge.graph.get_outgoing_edges(node.id):
            target = bridge.graph.get_node(edge.target_id)
            if target and target.file_path != file:
                dep_files.add(target.file_path)

    return fmt_file_deps(file, sorted(dep_files))


def tool_get_file_rdeps(server: "StreamRAGMCPServer", file: str,
                        depth: int = 1) -> str:
    """Find what files depend on/import this file."""
    bridge = server._ensure_graph_loaded()
    nodes = bridge.graph.get_nodes_by_file(file)
    if not nodes:
        all_files = {n.file_path for n in bridge.graph.get_all_nodes()}
        matches = [f for f in all_files if f.endswith(file)]
        if matches:
            file = matches[0]
            nodes = bridge.graph.get_nodes_by_file(file)
    if not nodes:
        return f"File '{file}' not found in graph"

    rdep_files = set()
    for node in nodes:
        for edge in bridge.graph.get_incoming_edges(node.id):
            source = bridge.graph.get_node(edge.source_id)
            if source and source.file_path != file:
                rdep_files.add(source.file_path)

    # Transitive rdeps if depth > 1
    if depth > 1:
        visited = set(rdep_files)
        frontier = set(rdep_files)
        for _ in range(depth - 1):
            next_frontier = set()
            for rdep in frontier:
                rdep_nodes = bridge.graph.get_nodes_by_file(rdep)
                for rn in rdep_nodes:
                    for edge in bridge.graph.get_incoming_edges(rn.id):
                        source = bridge.graph.get_node(edge.source_id)
                        if source and source.file_path != file and source.file_path not in visited:
                            next_frontier.add(source.file_path)
                            visited.add(source.file_path)
            frontier = next_frontier
        rdep_files = visited

    return fmt_file_rdeps(file, sorted(rdep_files), depth)
```

**Step 4: Update `__init__.py` with tool registration**

```python
# streamrag/mcp_tools/__init__.py
"""StreamRAG MCP tools — pull-based graph intelligence for Claude Code."""
from __future__ import annotations
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from streamrag.mcp_server import StreamRAGMCPServer


def register_all_tools(mcp, server: "StreamRAGMCPServer") -> None:
    """Register all MCP tools on the FastMCP instance."""
    _register_navigation_tools(mcp, server)
    # More registrations added in later tasks:
    # _register_analysis_tools(mcp, server)
    # _register_overview_tools(mcp, server)
    # _register_smart_tools(mcp, server)
    # _register_tracking_tools(mcp, server)
    # _register_visualization_tools(mcp, server)


def _register_navigation_tools(mcp, server: "StreamRAGMCPServer") -> None:
    """Register navigation tools: find_symbol, callers, callees, deps, rdeps."""
    from streamrag.mcp_tools.navigation import (
        tool_find_symbol, tool_get_callers, tool_get_callees,
        tool_get_file_deps, tool_get_file_rdeps,
    )

    @mcp.tool()
    def find_symbol(name: str, type: str = "") -> str:
        """Find where a function/class/variable is defined. Use instead of Grep when looking for a definition."""
        return tool_find_symbol(server, name, type=type or None)

    @mcp.tool()
    def get_callers(name: str, depth: int = 1) -> str:
        """Find all callers/importers of a function or class. Use before refactoring to understand who depends on it."""
        return tool_get_callers(server, name, depth=depth)

    @mcp.tool()
    def get_callees(name: str) -> str:
        """Find everything a function/class calls or imports. Use to understand what a function depends on."""
        return tool_get_callees(server, name)

    @mcp.tool()
    def get_file_deps(file: str) -> str:
        """Find what files a given file imports. Use to understand a file's dependencies."""
        return tool_get_file_deps(server, file)

    @mcp.tool()
    def get_file_rdeps(file: str, depth: int = 1) -> str:
        """Find what files import/depend on this file. Use to understand a file's dependents before changing it."""
        return tool_get_file_rdeps(server, file, depth=depth)
```

**Step 5: Run tests**

Run: `python -m pytest tests/test_mcp_tools/test_navigation.py -x -q`
Expected: PASS

**Step 6: Commit**

```bash
git add streamrag/mcp_tools/navigation.py streamrag/mcp_tools/__init__.py \
        tests/test_mcp_tools/test_navigation.py
git commit -m "feat(mcp): add navigation tools — find_symbol, callers, callees, deps, rdeps"
```

---

## Phase 4: Analysis Tools (4 tools)

### Task 4: Implement analyze_impact, find_path, find_dead_code, find_cycles

**Files:**
- Create: `streamrag/mcp_tools/analysis.py`
- Test: `tests/test_mcp_tools/test_analysis.py`
- Modify: `streamrag/mcp_tools/__init__.py`

**Step 1: Write failing tests**

```python
# tests/test_mcp_tools/test_analysis.py
"""Tests for analysis MCP tools."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import GraphNode, GraphEdge
from streamrag.mcp_tools.analysis import (
    tool_analyze_impact,
    tool_find_path,
    tool_find_dead_code,
    tool_find_cycles,
)
from streamrag.mcp_server import StreamRAGMCPServer


def _build_chain_graph():
    """Build: main -> api -> auth -> db (chain for path/impact testing)."""
    g = LiquidGraph()
    nodes = [
        GraphNode("src/main.py::main", "function", "main", "src/main.py", 1, 10, {}),
        GraphNode("src/api.py::handler", "function", "handler", "src/api.py", 1, 10, {}),
        GraphNode("src/auth.py::validate", "function", "validate", "src/auth.py", 1, 10, {}),
        GraphNode("src/db.py::query", "function", "query", "src/db.py", 1, 10, {}),
        GraphNode("src/orphan.py::unused", "function", "unused", "src/orphan.py", 1, 10, {}),
    ]
    for n in nodes:
        g.add_node(n)
    edges = [
        GraphEdge("src/main.py::main", "src/api.py::handler", "calls", {}),
        GraphEdge("src/api.py::handler", "src/auth.py::validate", "calls", {}),
        GraphEdge("src/auth.py::validate", "src/db.py::query", "calls", {}),
    ]
    for e in edges:
        g.add_edge(e)
    return g


def _make_server(graph):
    server = StreamRAGMCPServer.__new__(StreamRAGMCPServer)
    server.project_path = "/tmp/test"
    server._bridge = DeltaGraphBridge(graph=graph)
    return server


class TestAnalyzeImpact:
    def test_basic(self):
        server = _make_server(_build_chain_graph())
        result = tool_analyze_impact(server, target="src/auth.py")
        # auth.py is called by api.py, which is called by main.py
        assert "src/api.py" in result

    def test_no_impact(self):
        server = _make_server(_build_chain_graph())
        result = tool_analyze_impact(server, target="src/orphan.py")
        assert "no impact" in result.lower()


class TestFindPath:
    def test_basic(self):
        server = _make_server(_build_chain_graph())
        result = tool_find_path(server, source="main", target="query")
        assert "main" in result
        assert "query" in result

    def test_no_path(self):
        server = _make_server(_build_chain_graph())
        result = tool_find_path(server, source="unused", target="main")
        assert "no path" in result.lower()


class TestFindDeadCode:
    def test_finds_orphan(self):
        server = _make_server(_build_chain_graph())
        result = tool_find_dead_code(server)
        assert "unused" in result

    def test_empty_graph(self):
        server = _make_server(LiquidGraph())
        result = tool_find_dead_code(server)
        assert "no dead code" in result.lower()


class TestFindCycles:
    def test_finds_cycle(self):
        g = LiquidGraph()
        g.add_node(GraphNode("a.py::a", "function", "a", "a.py", 1, 5, {}))
        g.add_node(GraphNode("b.py::b", "function", "b", "b.py", 1, 5, {}))
        g.add_edge(GraphEdge("a.py::a", "b.py::b", "calls", {}))
        g.add_edge(GraphEdge("b.py::b", "a.py::a", "calls", {}))
        server = _make_server(g)
        result = tool_find_cycles(server)
        assert "a.py" in result or "b.py" in result

    def test_no_cycles(self):
        server = _make_server(_build_chain_graph())
        result = tool_find_cycles(server)
        assert "no circular" in result.lower()
```

**Step 2: Run test, verify failure**

Run: `python -m pytest tests/test_mcp_tools/test_analysis.py -x -q`

**Step 3: Implement analysis tools**

```python
# streamrag/mcp_tools/analysis.py
"""Analysis MCP tools — impact, path, dead code, cycles."""
from __future__ import annotations

from typing import Optional, TYPE_CHECKING

from streamrag.mcp_tools.formatting import (
    fmt_impact, fmt_path, fmt_dead_code, fmt_cycles, truncate_results,
)
from streamrag.mcp_tools.navigation import _resolve_nodes

if TYPE_CHECKING:
    from streamrag.mcp_server import StreamRAGMCPServer


def tool_analyze_impact(server: "StreamRAGMCPServer", target: str,
                        depth: int = 3) -> str:
    """Show the full blast radius of changing a file or entity."""
    bridge = server._ensure_graph_loaded()

    # Check if target is a file path
    all_files = {n.file_path for n in bridge.graph.get_all_nodes()}
    target_file = None
    entity_name = None

    # Try as file path first
    for f in all_files:
        if f == target or f.endswith(target):
            target_file = f
            break

    if target_file:
        # File-level impact
        try:
            structured = bridge.get_affected_files_structured(
                target_file, "", max_depth=depth
            )
            return fmt_impact(
                target=target_file,
                target_file=target_file,
                direct=structured.get("direct", []),
                transitive=structured.get("transitive", []),
            )
        except Exception:
            pass

    # Try as entity name
    nodes = _resolve_nodes(server, target)
    if not nodes:
        return f"Target '{target}' not found in graph"

    node = nodes[0]
    try:
        structured = bridge.get_affected_files_structured(
            node.file_path, node.name, max_depth=depth
        )
        return fmt_impact(
            target=node.name,
            target_file=node.file_path,
            direct=structured.get("direct", []),
            transitive=structured.get("transitive", []),
        )
    except Exception:
        # Fallback: manual traversal
        rdep_files = set()
        for edge in bridge.graph.get_incoming_edges(node.id):
            source = bridge.graph.get_node(edge.source_id)
            if source and source.file_path != node.file_path:
                rdep_files.add(source.file_path)
        return fmt_impact(node.name, node.file_path, sorted(rdep_files), [])


def tool_find_path(server: "StreamRAGMCPServer", source: str,
                   target: str) -> str:
    """Find the shortest dependency path between two entities."""
    bridge = server._ensure_graph_loaded()
    src_nodes = _resolve_nodes(server, source)
    tgt_nodes = _resolve_nodes(server, target)

    if not src_nodes:
        return f"Source '{source}' not found in graph"
    if not tgt_nodes:
        return f"Target '{target}' not found in graph"

    # Try all combinations of source/target
    for src in src_nodes:
        for tgt in tgt_nodes:
            path_ids = bridge.graph.find_path(src.id, tgt.id)
            if path_ids:
                path_nodes = []
                for nid in path_ids:
                    node = bridge.graph.get_node(nid)
                    if node:
                        path_nodes.append(node)
                return fmt_path(source, target, path_nodes)

    return f"No path found from {source} to {target}"


def tool_find_dead_code(server: "StreamRAGMCPServer") -> str:
    """Find unreachable functions and classes."""
    bridge = server._ensure_graph_loaded()
    dead = bridge.graph.find_dead_code()
    return fmt_dead_code(dead)


def tool_find_cycles(server: "StreamRAGMCPServer") -> str:
    """Find circular file dependencies."""
    bridge = server._ensure_graph_loaded()
    cycles = bridge.graph.find_cycles()
    return fmt_cycles(cycles)
```

**Step 4: Update `__init__.py`** — add `_register_analysis_tools`

**Step 5: Run tests**

Run: `python -m pytest tests/test_mcp_tools/test_analysis.py -x -q`

**Step 6: Commit**

```bash
git add streamrag/mcp_tools/analysis.py tests/test_mcp_tools/test_analysis.py \
        streamrag/mcp_tools/__init__.py
git commit -m "feat(mcp): add analysis tools — impact, path, dead_code, cycles"
```

---

## Phase 5: Overview Tools (3 tools — including scope_task)

### Task 5: Implement get_file_structure, get_architecture, scope_task

**Files:**
- Create: `streamrag/mcp_tools/overview.py`
- Test: `tests/test_mcp_tools/test_overview.py`
- Modify: `streamrag/mcp_tools/__init__.py`

**Step 1: Write failing tests (focus on scope_task — the killer feature)**

```python
# tests/test_mcp_tools/test_overview.py
"""Tests for overview MCP tools, especially scope_task."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import GraphNode, GraphEdge
from streamrag.mcp_tools.overview import (
    tool_get_file_structure,
    tool_get_architecture,
    tool_scope_task,
)
from streamrag.mcp_server import StreamRAGMCPServer


def _build_app_graph():
    """Build a realistic small app graph."""
    g = LiquidGraph()
    nodes = [
        GraphNode("src/auth/validate.py::validate_token", "function",
                  "validate_token", "src/auth/validate.py", 10, 30, {}),
        GraphNode("src/auth/validate.py::hash_password", "function",
                  "hash_password", "src/auth/validate.py", 35, 50, {}),
        GraphNode("src/auth/middleware.py::auth_guard", "function",
                  "auth_guard", "src/auth/middleware.py", 5, 20, {}),
        GraphNode("src/api/login.py::login_handler", "function",
                  "login_handler", "src/api/login.py", 10, 40, {}),
        GraphNode("src/api/register.py::register_handler", "function",
                  "register_handler", "src/api/register.py", 10, 40, {}),
        GraphNode("src/db/users.py::get_user", "function",
                  "get_user", "src/db/users.py", 5, 15, {}),
        GraphNode("src/db/users.py::create_user", "function",
                  "create_user", "src/db/users.py", 20, 35, {}),
        GraphNode("tests/test_auth.py::test_validate", "function",
                  "test_validate", "tests/test_auth.py", 5, 20, {}),
    ]
    for n in nodes:
        g.add_node(n)
    edges = [
        GraphEdge("src/auth/middleware.py::auth_guard",
                  "src/auth/validate.py::validate_token", "calls", {}),
        GraphEdge("src/api/login.py::login_handler",
                  "src/auth/validate.py::validate_token", "calls", {}),
        GraphEdge("src/api/login.py::login_handler",
                  "src/db/users.py::get_user", "calls", {}),
        GraphEdge("src/api/register.py::register_handler",
                  "src/auth/validate.py::hash_password", "calls", {}),
        GraphEdge("src/api/register.py::register_handler",
                  "src/db/users.py::create_user", "calls", {}),
        GraphEdge("tests/test_auth.py::test_validate",
                  "src/auth/validate.py::validate_token", "calls", {}),
    ]
    for e in edges:
        g.add_edge(e)
    return g


def _make_server(graph):
    server = StreamRAGMCPServer.__new__(StreamRAGMCPServer)
    server.project_path = "/tmp/test"
    server._bridge = DeltaGraphBridge(graph=graph)
    return server


class TestScopeTask:
    def test_login_bug(self):
        server = _make_server(_build_app_graph())
        result = tool_scope_task(server, task="fix the login validation bug")
        # Should find login-related files
        assert "login" in result.lower()
        assert "validate" in result.lower()

    def test_register_feature(self):
        server = _make_server(_build_app_graph())
        result = tool_scope_task(server, task="add email validation to registration")
        assert "register" in result.lower()

    def test_database_change(self):
        server = _make_server(_build_app_graph())
        result = tool_scope_task(server, task="change user database schema")
        assert "users.py" in result

    def test_max_files_respected(self):
        server = _make_server(_build_app_graph())
        result = tool_scope_task(server, task="refactor everything", max_files=3)
        # Count numbered lines
        numbered = [l for l in result.split("\n") if l.strip().startswith(("1.", "2.", "3.", "4."))]
        assert len(numbered) <= 3

    def test_empty_graph(self):
        server = _make_server(LiquidGraph())
        result = tool_scope_task(server, task="fix login")
        assert "no relevant files" in result.lower()


class TestGetFileStructure:
    def test_basic(self):
        server = _make_server(_build_app_graph())
        result = tool_get_file_structure(server, file="src/auth/validate.py")
        assert "validate_token" in result
        assert "hash_password" in result

    def test_shows_relationships(self):
        server = _make_server(_build_app_graph())
        result = tool_get_file_structure(server, file="src/auth/validate.py")
        # Should show callers
        assert "login_handler" in result or "auth_guard" in result


class TestGetArchitecture:
    def test_basic(self):
        server = _make_server(_build_app_graph())
        result = tool_get_architecture(server)
        assert "entities" in result.lower()
        assert "edges" in result.lower()
```

**Step 2: Run test, verify failure**

Run: `python -m pytest tests/test_mcp_tools/test_overview.py -x -q`

**Step 3: Implement overview tools (especially scope_task)**

```python
# streamrag/mcp_tools/overview.py
"""Overview MCP tools — file structure, architecture, scope_task.

scope_task is the killer feature: given a task description, returns the
set of relevant files and their relationships.
"""
from __future__ import annotations

import re
from collections import defaultdict
from typing import List, Optional, Set, Tuple, TYPE_CHECKING

from streamrag.mcp_tools.formatting import (
    fmt_file_entities, fmt_architecture, fmt_scope, truncate_results,
)
from streamrag.mcp_tools.navigation import (
    _get_callers_for_node, _get_callees_for_node,
)

if TYPE_CHECKING:
    from streamrag.mcp_server import StreamRAGMCPServer


def tool_get_file_structure(server: "StreamRAGMCPServer", file: str) -> str:
    """Get all entities in a file with their inbound/outbound relationships."""
    bridge = server._ensure_graph_loaded()

    # Resolve file path (exact or suffix match)
    nodes = bridge.graph.get_nodes_by_file(file)
    if not nodes:
        all_files = {n.file_path for n in bridge.graph.get_all_nodes()}
        matches = [f for f in all_files if f.endswith(file)]
        if matches:
            file = matches[0]
            nodes = bridge.graph.get_nodes_by_file(file)
    if not nodes:
        return f"File '{file}' not found in graph"

    entities = []
    for node in sorted(nodes, key=lambda n: n.line_start):
        incoming = _get_callers_for_node(server, node)
        outgoing = _get_callees_for_node(server, node)
        entities.append((node, incoming, outgoing))

    return fmt_file_entities(file, entities)


def tool_get_architecture(server: "StreamRAGMCPServer") -> str:
    """Get high-level architecture: modules, entry points, hot spots."""
    bridge = server._ensure_graph_loaded()
    all_nodes = bridge.graph.get_all_nodes()

    if not all_nodes:
        return "Graph is empty. Edit a file to trigger initial scan."

    # Count entities per directory (module)
    module_counts = defaultdict(int)
    for node in all_nodes:
        parts = node.file_path.split("/")
        if len(parts) > 1:
            module = "/".join(parts[:-1])
        else:
            module = "."
        module_counts[module] += 1

    # Find entry points (nodes with no incoming edges)
    entry_points = []
    for node in all_nodes:
        if node.type in ("function", "class"):
            incoming = bridge.graph.get_incoming_edges(node.id)
            if not incoming:
                outgoing = bridge.graph.get_outgoing_edges(node.id)
                if outgoing:  # Has outgoing but no incoming = entry point
                    entry_points.append(node)

    # Find hot spots (most depended-on entities)
    incoming_counts = defaultdict(int)
    for node in all_nodes:
        edges = bridge.graph.get_incoming_edges(node.id)
        if edges:
            incoming_counts[node.name] = len(edges)
    hot_spots = sorted(incoming_counts.items(), key=lambda x: -x[1])

    total_edges = sum(
        len(bridge.graph.get_outgoing_edges(n.id)) for n in all_nodes
    )
    total_files = len({n.file_path for n in all_nodes})
    top_modules = sorted(module_counts.items(), key=lambda x: -x[1])

    return fmt_architecture(
        total_nodes=len(all_nodes),
        total_edges=total_edges,
        total_files=total_files,
        top_modules=top_modules,
        entry_points=entry_points[:10],
        hot_spots=hot_spots[:10],
    )


def tool_scope_task(server: "StreamRAGMCPServer", task: str,
                    max_files: int = 10) -> str:
    """Given a task description, return the set of relevant files.

    Algorithm:
    1. Extract keywords from task (split, stem, normalize)
    2. Score each entity/file by keyword relevance
    3. Expand top matches via dependency edges
    4. Rank and return top N files with reasons
    """
    bridge = server._ensure_graph_loaded()
    all_nodes = bridge.graph.get_all_nodes()

    if not all_nodes:
        return f'Task: "{task}"\nNo relevant files found in graph'

    # Step 1: Extract keywords
    keywords = _extract_keywords(task)
    if not keywords:
        return f'Task: "{task}"\nCould not extract keywords from task description'

    # Step 2: Score entities
    file_scores: dict[str, float] = defaultdict(float)
    file_reasons: dict[str, list] = defaultdict(list)

    for node in all_nodes:
        score = _score_entity(node, keywords)
        if score > 0:
            file_scores[node.file_path] += score
            file_reasons[node.file_path].append(
                (score, node.name, node.type)
            )

    # Step 3: Expand via deps (files connected to top matches get a boost)
    if file_scores:
        top_files = sorted(file_scores, key=file_scores.get, reverse=True)[:5]
        for f in top_files:
            f_nodes = bridge.graph.get_nodes_by_file(f)
            for node in f_nodes:
                # Boost callers
                for edge in bridge.graph.get_incoming_edges(node.id):
                    source = bridge.graph.get_node(edge.source_id)
                    if source and source.file_path != f:
                        boost = file_scores[f] * 0.3
                        if source.file_path not in file_scores:
                            file_reasons[source.file_path].append(
                                (boost, f"calls {node.name}", "dependency")
                            )
                        file_scores[source.file_path] += boost
                # Boost callees
                for edge in bridge.graph.get_outgoing_edges(node.id):
                    target = bridge.graph.get_node(edge.target_id)
                    if target and target.file_path != f:
                        boost = file_scores[f] * 0.2
                        if target.file_path not in file_scores:
                            file_reasons[target.file_path].append(
                                (boost, f"used by {node.name}", "dependency")
                            )
                        file_scores[target.file_path] += boost

    # Step 4: Rank and format
    ranked = sorted(file_scores.items(), key=lambda x: -x[1])[:max_files]
    if not ranked:
        return f'Task: "{task}"\nNo relevant files found in graph'

    files = []
    for path, score in ranked:
        reasons = file_reasons.get(path, [])
        reasons.sort(key=lambda x: -x[0])
        top_reasons = reasons[:3]
        reason_strs = []
        for _, name, type_ in top_reasons:
            reason_strs.append(name)
        brief = ", ".join(reason_strs) if reason_strs else "related"
        files.append((path, score, brief))

    return fmt_scope(task, files)


def _extract_keywords(task: str) -> List[str]:
    """Extract meaningful keywords from a task description."""
    # Remove common filler words
    stop_words = {
        "the", "a", "an", "is", "are", "was", "were", "be", "been", "being",
        "have", "has", "had", "do", "does", "did", "will", "would", "could",
        "should", "may", "might", "can", "shall", "to", "of", "in", "for",
        "on", "with", "at", "by", "from", "as", "into", "through", "during",
        "before", "after", "above", "below", "between", "out", "up", "down",
        "and", "but", "or", "nor", "not", "so", "yet", "both", "either",
        "neither", "each", "every", "all", "any", "few", "more", "most",
        "other", "some", "such", "no", "only", "same", "than", "too", "very",
        "just", "about", "also", "then", "that", "this", "these", "those",
        "it", "its", "i", "me", "my", "we", "our", "you", "your", "they",
        "their", "what", "which", "who", "whom", "when", "where", "why", "how",
        "if", "because", "while", "although", "though", "even", "still",
        "fix", "add", "update", "change", "modify", "implement", "create",
        "remove", "delete", "refactor", "improve", "make", "need", "want",
        "bug", "issue", "feature", "task", "work", "code", "file",
    }

    # Split on non-alphanumeric, lowercase
    words = re.findall(r'[a-zA-Z_][a-zA-Z0-9_]*', task.lower())

    # Split camelCase and snake_case
    expanded = []
    for word in words:
        # camelCase split
        parts = re.findall(r'[a-z]+|[A-Z][a-z]*|[A-Z]+(?=[A-Z]|$)', word)
        if len(parts) > 1:
            expanded.extend(p.lower() for p in parts)
        # snake_case split
        if "_" in word:
            expanded.extend(p.lower() for p in word.split("_") if p)
        expanded.append(word.lower())

    # Deduplicate, remove stop words, keep meaningful ones
    seen = set()
    result = []
    for w in expanded:
        if w not in stop_words and w not in seen and len(w) > 1:
            seen.add(w)
            result.append(w)
    return result


def _score_entity(node, keywords: List[str]) -> float:
    """Score how relevant an entity is to the keywords."""
    score = 0.0
    name_lower = node.name.lower()
    file_lower = node.file_path.lower()

    for kw in keywords:
        # Exact name match
        if name_lower == kw:
            score += 1.0
        # Name contains keyword
        elif kw in name_lower:
            score += 0.6
        # Keyword in file path
        elif kw in file_lower:
            score += 0.3
        # Partial match (keyword is substring of name parts)
        else:
            name_parts = re.findall(r'[a-z]+|[A-Z][a-z]*', node.name)
            for part in name_parts:
                if kw == part.lower():
                    score += 0.5
                    break

    return score
```

**Step 4: Update `__init__.py`** — add `_register_overview_tools`

**Step 5: Run tests**

Run: `python -m pytest tests/test_mcp_tools/test_overview.py -x -q`

**Step 6: Commit**

```bash
git add streamrag/mcp_tools/overview.py tests/test_mcp_tools/test_overview.py \
        streamrag/mcp_tools/__init__.py
git commit -m "feat(mcp): add overview tools — file_structure, architecture, scope_task"
```

---

## Phase 6: Smart Tools (3 tools)

### Task 6: Implement ask_graph, session_changes, visualize_deps

**Files:**
- Create: `streamrag/mcp_tools/smart.py`
- Create: `streamrag/mcp_tools/tracking.py`
- Create: `streamrag/mcp_tools/visualization.py`
- Test: `tests/test_mcp_tools/test_smart.py`
- Test: `tests/test_mcp_tools/test_tracking.py`
- Test: `tests/test_mcp_tools/test_visualization.py`
- Modify: `streamrag/mcp_tools/__init__.py`

**Step 1: Write tests for ask_graph**

```python
# tests/test_mcp_tools/test_smart.py
"""Tests for ask_graph NL query tool."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import GraphNode, GraphEdge
from streamrag.mcp_tools.smart import tool_ask_graph
from streamrag.mcp_server import StreamRAGMCPServer


def _build_test_graph():
    g = LiquidGraph()
    g.add_node(GraphNode("a.py::foo", "function", "foo", "a.py", 1, 5, {}))
    g.add_node(GraphNode("b.py::bar", "function", "bar", "b.py", 1, 5, {}))
    g.add_edge(GraphEdge("b.py::bar", "a.py::foo", "calls", {}))
    return g


def _make_server(graph):
    server = StreamRAGMCPServer.__new__(StreamRAGMCPServer)
    server.project_path = "/tmp/test"
    server._bridge = DeltaGraphBridge(graph=graph)
    return server


class TestAskGraph:
    def test_who_calls(self):
        server = _make_server(_build_test_graph())
        result = tool_ask_graph(server, question="who calls foo?")
        assert "bar" in result

    def test_what_does_call(self):
        server = _make_server(_build_test_graph())
        result = tool_ask_graph(server, question="what does bar call?")
        assert "foo" in result

    def test_unrecognized_falls_back(self):
        server = _make_server(_build_test_graph())
        result = tool_ask_graph(server, question="is the code good?")
        # Should return something helpful, not crash
        assert isinstance(result, str)
```

**Step 2: Write tests for session_changes**

```python
# tests/test_mcp_tools/test_tracking.py
"""Tests for session change tracking tool."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import GraphNode
from streamrag.mcp_tools.tracking import tool_session_changes
from streamrag.mcp_server import StreamRAGMCPServer


def _make_server(graph=None):
    server = StreamRAGMCPServer.__new__(StreamRAGMCPServer)
    server.project_path = "/tmp/test"
    server._bridge = DeltaGraphBridge(graph=graph or LiquidGraph())
    server._session_changes = []
    return server


class TestSessionChanges:
    def test_no_changes(self):
        server = _make_server()
        result = tool_session_changes(server)
        assert "no changes" in result.lower()

    def test_tracks_changes(self):
        server = _make_server()
        server._session_changes = [
            {"file": "src/auth.py", "ops": 3, "type": "modified"},
            {"file": "src/new.py", "ops": 5, "type": "added"},
        ]
        result = tool_session_changes(server)
        assert "auth.py" in result
        assert "new.py" in result
```

**Step 3: Write tests for visualize_deps**

```python
# tests/test_mcp_tools/test_visualization.py
"""Tests for dependency visualization tool."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import GraphNode, GraphEdge
from streamrag.mcp_tools.visualization import tool_visualize_deps
from streamrag.mcp_server import StreamRAGMCPServer


def _build_test_graph():
    g = LiquidGraph()
    g.add_node(GraphNode("a.py::a", "function", "a", "a.py", 1, 5, {}))
    g.add_node(GraphNode("b.py::b", "function", "b", "b.py", 1, 5, {}))
    g.add_node(GraphNode("c.py::c", "function", "c", "c.py", 1, 5, {}))
    g.add_edge(GraphEdge("a.py::a", "b.py::b", "calls", {}))
    g.add_edge(GraphEdge("b.py::b", "c.py::c", "calls", {}))
    return g


def _make_server(graph):
    server = StreamRAGMCPServer.__new__(StreamRAGMCPServer)
    server.project_path = "/tmp/test"
    server._bridge = DeltaGraphBridge(graph=graph)
    return server


class TestVisualizeDeps:
    def test_mermaid_output(self):
        server = _make_server(_build_test_graph())
        result = tool_visualize_deps(server, target="a.py", format="mermaid")
        assert "graph" in result.lower() or "flowchart" in result.lower()
        assert "a.py" in result
        assert "b.py" in result

    def test_dot_output(self):
        server = _make_server(_build_test_graph())
        result = tool_visualize_deps(server, target="a.py", format="dot")
        assert "digraph" in result

    def test_not_found(self):
        server = _make_server(_build_test_graph())
        result = tool_visualize_deps(server, target="nonexistent.py")
        assert "not found" in result.lower()
```

**Step 4: Implement all three modules**

Implementation for `smart.py`:
- Uses existing `smart_query.parse_query()` to translate NL → command
- Routes to appropriate tool function
- Falls back to search + architecture if unrecognized

Implementation for `tracking.py`:
- Tracks file changes via `_session_changes` list on server
- Formats as diff summary

Implementation for `visualization.py`:
- Reuses existing `cmd_visualize` logic from `query_graph.py`
- Outputs raw Mermaid/DOT code blocks

**Step 5: Update `__init__.py`** — add remaining registration functions

**Step 6: Run all tests**

Run: `python -m pytest tests/test_mcp_tools/ -x -q`
Expected: ALL PASS

**Step 7: Commit**

```bash
git add streamrag/mcp_tools/smart.py streamrag/mcp_tools/tracking.py \
        streamrag/mcp_tools/visualization.py \
        tests/test_mcp_tools/test_smart.py tests/test_mcp_tools/test_tracking.py \
        tests/test_mcp_tools/test_visualization.py \
        streamrag/mcp_tools/__init__.py
git commit -m "feat(mcp): add smart tools — ask_graph, session_changes, visualize_deps"
```

---

## Phase 7: Hook Cleanup + Plugin Configuration

### Task 7: Update hooks.json — remove 3 hooks, make on-file-change silent

**Files:**
- Modify: `hooks/hooks.json`
- Modify: `hooks/scripts/on_file_change.py` (make silent by default)
- Test: Manual — verify hooks load correctly

**Step 1: Backup current hooks.json**

```bash
cp hooks/hooks.json hooks/hooks.json.v3.bak
```

**Step 2: Update hooks.json to remove PreToolUse and UserPromptSubmit hooks**

New `hooks.json` should contain ONLY:
- PostToolUse (Edit/Write/MultiEdit) → `on-file-change` (silent)
- Stop → `pre-compact`

Remove:
- PreToolUse (Read) → `pre-read-context`
- PreToolUse (Task/Grep) → `pre-explore-redirect`
- UserPromptSubmit → `pre-user-prompt`

**Step 3: Modify `on_file_change.py`** to return `{}` (empty) by default. Only return content for BREAKING changes (removed entities that have callers).

**Step 4: Verify existing tests still pass**

Run: `python -m pytest tests/ -x -q`

**Step 5: Commit**

```bash
git add hooks/hooks.json hooks/scripts/on_file_change.py
git commit -m "refactor(hooks): remove push-based injection hooks, keep silent graph update + context survival"
```

---

### Task 8: Add MCP server configuration

**Files:**
- Create or modify: `.mcp.json` (in plugin root)
- Modify: `.claude-plugin/plugin.json` (if MCP declared there)

**Step 1: Create `.mcp.json` in plugin root**

```json
{
  "streamrag": {
    "command": "python",
    "args": ["-m", "streamrag.mcp_server", "--project-path", "${PROJECT_PATH}"],
    "env": {
      "PYTHONPATH": "${CLAUDE_PLUGIN_ROOT}"
    }
  }
}
```

**Step 2: Add system prompt via plugin configuration**

The system prompt should be added via the MCP server's `instructions` parameter (already done in `create_mcp_app()`).

**Step 3: Install mcp dependency**

```bash
pip install mcp
```

**Step 4: Test MCP server starts**

```bash
echo '{"jsonrpc": "2.0", "method": "initialize", "params": {"capabilities": {}}, "id": 1}' | \
  python -m streamrag.mcp_server --project-path /Users/krrish/StreamRAG
```

Expected: JSON-RPC response with tool list

**Step 5: Commit**

```bash
git add .mcp.json
git commit -m "feat(mcp): add MCP server configuration for Claude Code"
```

---

## Phase 8: Integration Testing

### Task 9: End-to-end integration tests

**Files:**
- Create: `tests/test_mcp_tools/test_integration.py`

**Step 1: Write integration tests that process real code through the full pipeline**

```python
# tests/test_mcp_tools/test_integration.py
"""Integration tests — process real code, query via MCP tools."""
import pytest
import textwrap
from streamrag.mcp_server import StreamRAGMCPServer
from streamrag.mcp_tools.navigation import (
    tool_find_symbol, tool_get_callers, tool_get_callees,
    tool_get_file_deps, tool_get_file_rdeps,
)
from streamrag.mcp_tools.analysis import (
    tool_analyze_impact, tool_find_path,
)
from streamrag.mcp_tools.overview import tool_scope_task, tool_get_architecture
from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph
from streamrag.models import CodeChange


@pytest.fixture
def server_with_code(tmp_path):
    """Create a server with real Python code processed through the bridge."""
    bridge = DeltaGraphBridge(graph=LiquidGraph())

    # Write and process real Python files
    auth_code = textwrap.dedent('''
        import hashlib

        def validate_token(token: str) -> bool:
            return len(token) > 10

        def hash_password(password: str) -> str:
            return hashlib.sha256(password.encode()).hexdigest()

        class AuthManager:
            def __init__(self):
                self.tokens = {}

            def login(self, user, password):
                hashed = hash_password(password)
                return validate_token(hashed)
    ''').strip()

    api_code = textwrap.dedent('''
        from auth import validate_token, AuthManager

        def login_endpoint(request):
            token = request.get("token")
            if validate_token(token):
                return {"status": "ok"}
            return {"status": "unauthorized"}

        def get_manager():
            return AuthManager()
    ''').strip()

    (tmp_path / "auth.py").write_text(auth_code)
    (tmp_path / "api.py").write_text(api_code)

    bridge.process_change(CodeChange("auth.py", "", auth_code))
    bridge.process_change(CodeChange("api.py", "", api_code))

    server = StreamRAGMCPServer.__new__(StreamRAGMCPServer)
    server.project_path = str(tmp_path)
    server._bridge = bridge
    return server


class TestIntegrationNavigation:
    def test_find_symbol(self, server_with_code):
        result = tool_find_symbol(server_with_code, name="validate_token")
        assert "auth.py" in result
        assert "fn" in result

    def test_callers_cross_file(self, server_with_code):
        result = tool_get_callers(server_with_code, name="validate_token")
        assert "login_endpoint" in result or "api.py" in result

    def test_file_deps(self, server_with_code):
        result = tool_get_file_deps(server_with_code, file="api.py")
        assert "auth.py" in result

    def test_file_rdeps(self, server_with_code):
        result = tool_get_file_rdeps(server_with_code, file="auth.py")
        assert "api.py" in result


class TestIntegrationAnalysis:
    def test_impact(self, server_with_code):
        result = tool_analyze_impact(server_with_code, target="auth.py")
        assert "api.py" in result


class TestIntegrationOverview:
    def test_scope_task(self, server_with_code):
        result = tool_scope_task(
            server_with_code, task="fix token validation logic"
        )
        assert "auth.py" in result

    def test_architecture(self, server_with_code):
        result = tool_get_architecture(server_with_code)
        assert "entities" in result.lower()
```

**Step 2: Run integration tests**

Run: `python -m pytest tests/test_mcp_tools/test_integration.py -x -v`

**Step 3: Run full test suite (ensure nothing broken)**

Run: `python -m pytest tests/ -x -q`
Expected: ALL tests pass (existing + new)

**Step 4: Commit**

```bash
git add tests/test_mcp_tools/test_integration.py
git commit -m "test(mcp): add integration tests for MCP tools pipeline"
```

---

## Phase 9: Deploy + Benchmark

### Task 10: Deploy to plugin directory and run benchmarks

**Step 1: Deploy**

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/
cp /Users/krrish/StreamRAG/hooks/hooks.json /Users/krrish/.claude/streamrag/StreamRAG/hooks/hooks.json
cp /Users/krrish/StreamRAG/.mcp.json /Users/krrish/.claude/streamrag/StreamRAG/.mcp.json
```

**Step 2: Verify MCP server starts from plugin directory**

```bash
CLAUDE_PLUGIN_ROOT=/Users/krrish/.claude/streamrag/StreamRAG \
  python -m streamrag.mcp_server --project-path /Users/krrish/StreamRAG
```

**Step 3: Run benchmarks**

```bash
cd /Users/krrish/StreamRAG/benchmarks
python real_claude_benchmark.py
```

**Step 4: Compare v3 vs v4 results**

Target improvements:
- Accuracy: 89% → >95%
- Tokens: 1.79M → <600K
- Cost: $9.61 → <$6.00
- Time: 1307s → <1000s

**Step 5: Final commit**

```bash
git add -A
git commit -m "feat(v4): StreamRAG v4 — MCP-first graph-augmented exploration"
```

---

## Summary

| Phase | Tasks | Key Deliverable |
|-------|-------|-----------------|
| 1 | Task 1 | LLM-optimized formatters |
| 2 | Task 2 | MCP server skeleton + daemon integration |
| 3 | Task 3 | Navigation tools (5) |
| 4 | Task 4 | Analysis tools (4) |
| 5 | Task 5 | Overview tools (3) incl. scope_task |
| 6 | Task 6 | Smart tools (3) |
| 7 | Tasks 7-8 | Hook cleanup + MCP config |
| 8 | Task 9 | Integration tests |
| 9 | Task 10 | Deploy + benchmark |

**Total: 10 tasks, ~15 new files, TDD throughout.**
