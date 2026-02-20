"""Navigation MCP tools for structural code queries.

These 5 tools replace grep for definition lookup, caller/callee analysis,
and file dependency queries. They operate on the in-memory LiquidGraph
and produce concise, token-efficient output.
"""

from __future__ import annotations

import logging
from collections import deque
from typing import TYPE_CHECKING, List, Optional, Tuple

from streamrag.models import GraphNode

from .formatting import (
    fmt_callers,
    fmt_callees,
    fmt_file_deps,
    fmt_file_rdeps,
    fmt_node,
    truncate_results,
)

if TYPE_CHECKING:
    from streamrag.graph import LiquidGraph
    from streamrag.mcp_server import StreamRAGMCPServer

logger = logging.getLogger("streamrag.mcp_tools.navigation")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _resolve_nodes(
    server: "StreamRAGMCPServer",
    name: str,
    type_filter: Optional[str] = None,
) -> List[GraphNode]:
    """Resolve a symbol name to graph nodes.

    Strategy:
    1. Exact match via ``get_nodes_by_name``
    2. Partial match via ``query(name=name)`` (which also does exact,
       so this is a fallback for potential future substring support)

    If *type_filter* is given, only nodes of that type are returned.
    """
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    # Exact match first
    nodes = graph.get_nodes_by_name(name)

    if not nodes:
        # Try query (same index, but keeps the door open for extensions)
        nodes = graph.query(name=name)

    if type_filter:
        nodes = [n for n in nodes if n.type == type_filter]

    return nodes


def _resolve_file(
    server: "StreamRAGMCPServer",
    file_path: str,
) -> Optional[str]:
    """Resolve a file path, supporting suffix matching.

    Users may say ``"auth.py"`` instead of ``"src/auth/validate.py"``.
    We try:
    1. Exact match in the graph's file index
    2. Suffix match (``file_path`` ends the stored path)

    Returns the canonical file path from the graph, or None.
    """
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    # Exact match
    if file_path in graph._nodes_by_file:
        return file_path

    # Suffix match: find all files that end with the given path
    # Normalise separators
    suffix = file_path.replace("\\", "/")
    if not suffix.startswith("/"):
        suffix_with_sep = "/" + suffix
    else:
        suffix_with_sep = suffix

    matches: List[str] = []
    for stored_path in graph._nodes_by_file:
        normalised = stored_path.replace("\\", "/")
        if normalised == suffix or normalised.endswith(suffix_with_sep):
            matches.append(stored_path)

    if len(matches) == 1:
        return matches[0]
    if len(matches) > 1:
        # Pick shortest (most specific) match
        return min(matches, key=len)

    return None


def _get_callers_for_node(
    server: "StreamRAGMCPServer",
    node: GraphNode,
) -> List[Tuple[GraphNode, str]]:
    """Get all callers of a node (incoming edges -> source nodes)."""
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    callers: List[Tuple[GraphNode, str]] = []
    for edge in graph.get_incoming_edges(node.id):
        source = graph.get_node(edge.source_id)
        if source is not None:
            callers.append((source, edge.edge_type))
    return callers


def _get_callees_for_node(
    server: "StreamRAGMCPServer",
    node: GraphNode,
) -> List[Tuple[GraphNode, str]]:
    """Get all callees of a node (outgoing edges -> target nodes)."""
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    callees: List[Tuple[GraphNode, str]] = []
    for edge in graph.get_outgoing_edges(node.id):
        target = graph.get_node(edge.target_id)
        if target is not None:
            callees.append((target, edge.edge_type))
    return callees


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def tool_find_symbol(
    server: "StreamRAGMCPServer",
    name: str,
    type: Optional[str] = None,
) -> str:
    """Find where a function/class/variable is defined.

    Returns one line per match using ``fmt_node()``, or a not-found message.
    """
    nodes = _resolve_nodes(server, name, type_filter=type)

    if not nodes:
        return f"Symbol '{name}' not found in graph"

    lines = [fmt_node(n) for n in nodes]
    lines = truncate_results(lines)
    return "\n".join(lines)


def tool_get_callers(
    server: "StreamRAGMCPServer",
    name: str,
    depth: int = 1,
) -> str:
    """Find everything that calls/imports a function/class.

    For depth > 1, performs BFS to find transitive callers.
    """
    nodes = _resolve_nodes(server, name)

    if not nodes:
        return f"Symbol '{name}' not found in graph"

    if depth < 1:
        depth = 1

    results: List[str] = []
    for node in nodes:
        if depth == 1:
            callers = _get_callers_for_node(server, node)
            results.append(fmt_callers(node, callers))
        else:
            # BFS for multi-level callers
            bridge = server._ensure_graph_loaded()
            graph = bridge.graph

            all_callers: List[Tuple[GraphNode, str]] = []
            visited = {node.id}
            queue: deque = deque()

            # Seed with direct callers
            for edge in graph.get_incoming_edges(node.id):
                source = graph.get_node(edge.source_id)
                if source is not None and source.id not in visited:
                    visited.add(source.id)
                    all_callers.append((source, edge.edge_type))
                    queue.append((source, 1))

            # BFS deeper levels
            while queue:
                current_node, current_depth = queue.popleft()
                if current_depth >= depth:
                    continue
                for edge in graph.get_incoming_edges(current_node.id):
                    source = graph.get_node(edge.source_id)
                    if source is not None and source.id not in visited:
                        visited.add(source.id)
                        all_callers.append((source, edge.edge_type))
                        queue.append((source, current_depth + 1))

            results.append(fmt_callers(node, all_callers))

    return "\n".join(truncate_results(results))


def tool_get_callees(
    server: "StreamRAGMCPServer",
    name: str,
) -> str:
    """Find everything a function/class calls or imports."""
    nodes = _resolve_nodes(server, name)

    if not nodes:
        return f"Symbol '{name}' not found in graph"

    results: List[str] = []
    for node in nodes:
        callees = _get_callees_for_node(server, node)
        results.append(fmt_callees(node, callees))

    return "\n".join(truncate_results(results))


def tool_get_file_deps(
    server: "StreamRAGMCPServer",
    file: str,
) -> str:
    """Find what files this file imports/depends on."""
    resolved = _resolve_file(server, file)

    if resolved is None:
        return f"File '{file}' not found in graph"

    bridge = server._ensure_graph_loaded()
    graph = bridge.graph

    # Get all nodes in the file and collect unique target file paths
    file_nodes = graph.get_nodes_by_file(resolved)
    dep_files: set = set()

    for node in file_nodes:
        for edge in graph.get_outgoing_edges(node.id):
            target = graph.get_node(edge.target_id)
            if target is not None and target.file_path != resolved:
                dep_files.add(target.file_path)

    return fmt_file_deps(resolved, sorted(dep_files))


def tool_get_file_rdeps(
    server: "StreamRAGMCPServer",
    file: str,
    depth: int = 1,
) -> str:
    """Find what files depend on/import this file."""
    resolved = _resolve_file(server, file)

    if resolved is None:
        return f"File '{file}' not found in graph"

    if depth < 1:
        depth = 1

    bridge = server._ensure_graph_loaded()
    graph = bridge.graph

    if depth == 1:
        # Direct reverse deps
        file_nodes = graph.get_nodes_by_file(resolved)
        rdep_files: set = set()

        for node in file_nodes:
            for edge in graph.get_incoming_edges(node.id):
                source = graph.get_node(edge.source_id)
                if source is not None and source.file_path != resolved:
                    rdep_files.add(source.file_path)

        return fmt_file_rdeps(resolved, sorted(rdep_files), depth)
    else:
        # BFS for transitive reverse deps
        visited_files = {resolved}
        all_rdeps: List[str] = []
        queue: deque = deque([(resolved, 0)])

        while queue:
            current_file, current_depth = queue.popleft()
            if current_depth >= depth:
                continue

            # Get all nodes in the current file
            current_nodes = graph.get_nodes_by_file(current_file)
            for node in current_nodes:
                for edge in graph.get_incoming_edges(node.id):
                    source = graph.get_node(edge.source_id)
                    if (
                        source is not None
                        and source.file_path not in visited_files
                    ):
                        visited_files.add(source.file_path)
                        all_rdeps.append(source.file_path)
                        queue.append((source.file_path, current_depth + 1))

        return fmt_file_rdeps(resolved, sorted(all_rdeps), depth)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(mcp, server: "StreamRAGMCPServer") -> None:
    """Register all 5 navigation tools on the MCP app."""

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
