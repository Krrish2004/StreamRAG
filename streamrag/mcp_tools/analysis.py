"""Analysis MCP tools for structural code insights.

These 4 tools provide impact analysis, path finding, dead code detection,
and cycle detection. They operate on the in-memory LiquidGraph and bridge
and produce concise, token-efficient output.
"""

from __future__ import annotations

import logging
from collections import deque
from typing import TYPE_CHECKING, List, Optional, Set

from streamrag.models import GraphNode

from .formatting import (
    fmt_cycles,
    fmt_dead_code,
    fmt_impact,
    fmt_path,
    truncate_results,
)
from .navigation import _resolve_file, _resolve_nodes

if TYPE_CHECKING:
    from streamrag.graph import LiquidGraph
    from streamrag.mcp_server import StreamRAGMCPServer

logger = logging.getLogger("streamrag.mcp_tools.analysis")


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------


def _manual_impact_traversal(
    graph: "LiquidGraph",
    file_path: str,
    max_depth: int,
) -> tuple:
    """Fallback impact analysis via incoming-edge BFS.

    Returns (direct_files, transitive_files) as sorted lists.
    """
    direct: Set[str] = set()
    file_nodes = graph.get_nodes_by_file(file_path)

    for node in file_nodes:
        for edge in graph.get_incoming_edges(node.id):
            source = graph.get_node(edge.source_id)
            if source is not None and source.file_path != file_path:
                direct.add(source.file_path)

    # BFS for transitive
    visited = set(direct) | {file_path}
    transitive: Set[str] = set()
    queue: deque = deque([(f, 1) for f in direct])

    while queue:
        current_file, depth = queue.popleft()
        if depth >= max_depth:
            continue
        current_nodes = graph.get_nodes_by_file(current_file)
        for node in current_nodes:
            for edge in graph.get_incoming_edges(node.id):
                source = graph.get_node(edge.source_id)
                if source is not None and source.file_path not in visited:
                    visited.add(source.file_path)
                    transitive.add(source.file_path)
                    queue.append((source.file_path, depth + 1))

    return sorted(direct), sorted(transitive)


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def tool_analyze_impact(
    server: "StreamRAGMCPServer",
    target: str,
    depth: int = 3,
) -> str:
    """Show the full blast radius of changing a file or entity.

    First tries treating *target* as a file path (exact or suffix match).
    If that fails, resolves as an entity name. Uses the bridge's
    ``get_affected_files_structured`` when available, falling back to
    manual incoming-edge traversal.
    """
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    if depth < 1:
        depth = 1

    # Try as file first
    resolved_file = _resolve_file(server, target)
    if resolved_file is not None:
        target_file = resolved_file
        entity_name = ""
        try:
            result = bridge.get_affected_files_structured(
                target_file, entity_name, max_depth=depth,
            )
            direct = sorted(result.get("direct", []))
            transitive = sorted(result.get("transitive", []))
        except Exception:
            logger.debug(
                "get_affected_files_structured failed, using manual traversal",
                exc_info=True,
            )
            direct, transitive = _manual_impact_traversal(graph, target_file, depth)

        return fmt_impact(target, target_file, direct, transitive)

    # Try as entity name
    nodes = _resolve_nodes(server, target)
    if not nodes:
        return f"Target '{target}' not found in graph (tried as file and entity)"

    # Use the first matching node
    node = nodes[0]
    target_file = node.file_path
    entity_name = node.name

    try:
        result = bridge.get_affected_files_structured(
            target_file, entity_name, max_depth=depth,
        )
        direct = sorted(result.get("direct", []))
        transitive = sorted(result.get("transitive", []))
    except Exception:
        logger.debug(
            "get_affected_files_structured failed, using manual traversal",
            exc_info=True,
        )
        direct, transitive = _manual_impact_traversal(graph, target_file, depth)

    return fmt_impact(target, target_file, direct, transitive)


def tool_find_path(
    server: "StreamRAGMCPServer",
    source: str,
    target: str,
) -> str:
    """Find the shortest dependency path between two entities.

    Resolves both *source* and *target* to nodes, then tries all
    combinations to find the shortest path.
    """
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    source_nodes = _resolve_nodes(server, source)
    if not source_nodes:
        return f"Source '{source}' not found in graph"

    target_nodes = _resolve_nodes(server, target)
    if not target_nodes:
        return f"Target '{target}' not found in graph"

    # Try combinations (capped to avoid O(S*T) explosion on common names),
    # pick shortest path
    best_path: Optional[List[str]] = None
    for src_node in source_nodes[:10]:
        for tgt_node in target_nodes[:10]:
            path_ids = graph.find_path(src_node.id, tgt_node.id)
            if path_ids is not None:
                if best_path is None or len(path_ids) < len(best_path):
                    best_path = path_ids

    if best_path is None:
        return fmt_path(source, target, [])

    # Resolve IDs to nodes
    path_nodes: List[GraphNode] = []
    for node_id in best_path:
        node = graph.get_node(node_id)
        if node is not None:
            path_nodes.append(node)

    return fmt_path(source, target, path_nodes)


def tool_find_dead_code(
    server: "StreamRAGMCPServer",
) -> str:
    """Find unreachable functions and classes.

    Uses the graph's ``find_dead_code()`` method which finds nodes
    with no incoming edges that are not entry points.
    """
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    dead_nodes = graph.find_dead_code()
    if len(dead_nodes) > 50:
        dead_nodes = dead_nodes[:50]
    return fmt_dead_code(dead_nodes)


def tool_find_cycles(
    server: "StreamRAGMCPServer",
) -> str:
    """Find circular file dependencies.

    Uses the graph's ``find_cycles()`` method which performs DFS-based
    cycle detection on file-level dependencies.
    """
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    cycles = graph.find_cycles()
    if len(cycles) > 20:
        cycles = cycles[:20]
    return fmt_cycles(cycles)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(mcp, server: "StreamRAGMCPServer") -> None:
    """Register all 4 analysis tools on the MCP app."""

    @mcp.tool()
    def analyze_impact(target: str, depth: int = 3) -> str:
        """Show the full blast radius of changing a file or entity. Use before any refactor to understand what might break."""
        try:
            return tool_analyze_impact(server, target, depth=depth)
        except Exception as exc:
            return f"Error in analyze_impact: {exc}"

    @mcp.tool()
    def find_path(source: str, target: str) -> str:
        """Find the shortest dependency path between two entities. Use to understand how components connect."""
        try:
            return tool_find_path(server, source, target)
        except Exception as exc:
            return f"Error in find_path: {exc}"

    @mcp.tool()
    def find_dead_code() -> str:
        """Find unreachable functions and classes. Use during cleanup or code review."""
        try:
            return tool_find_dead_code(server)
        except Exception as exc:
            return f"Error in find_dead_code: {exc}"

    @mcp.tool()
    def find_cycles() -> str:
        """Find circular file dependencies. Use during architecture review."""
        try:
            return tool_find_cycles(server)
        except Exception as exc:
            return f"Error in find_cycles: {exc}"
