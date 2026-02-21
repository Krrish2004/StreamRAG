"""Dependency visualization MCP tool.

Generates Mermaid or DOT diagrams for file-level or entity-level
dependency graphs, up to a configurable traversal depth.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from typing import TYPE_CHECKING, Dict, List, Set, Tuple

if TYPE_CHECKING:
    from streamrag.graph import LiquidGraph
    from streamrag.mcp_server import StreamRAGMCPServer

logger = logging.getLogger("streamrag.mcp_tools.visualization")


def _sanitize_mermaid_id(name: str) -> str:
    """Sanitize a name for use as a Mermaid node ID.

    Replaces dots, slashes, hyphens, and other non-alphanumeric chars
    with underscores.
    """
    return re.sub(r"[^a-zA-Z0-9_]", "_", name)


def _short_label(name: str) -> str:
    """Get a short display label from a file path or entity name.

    For file paths: return just the filename (e.g., "auth.py" from "src/auth.py").
    For entity names: return as-is.
    """
    if "/" in name or "\\" in name:
        return name.rsplit("/", 1)[-1].rsplit("\\", 1)[-1]
    return name


def _bfs_file_deps(
    graph: "LiquidGraph",
    start_file: str,
    max_depth: int,
) -> Tuple[List[str], List[Tuple[str, str]]]:
    """BFS from a file to collect connected files and edges.

    Returns (nodes, edges) where:
        nodes: list of file paths
        edges: list of (source_file, target_file) tuples
    """
    visited: Set[str] = {start_file}
    queue: deque = deque([(start_file, 0)])
    all_files: List[str] = [start_file]
    all_edges: List[Tuple[str, str]] = []
    seen_edges: Set[Tuple[str, str]] = set()

    while queue:
        if len(all_files) > 50:
            break
        current_file, depth = queue.popleft()
        if depth >= max_depth:
            continue

        file_nodes = graph.get_nodes_by_file(current_file)
        for node in file_nodes:
            # Outgoing edges (deps)
            for edge in graph.get_outgoing_edges(node.id):
                target = graph.get_node(edge.target_id)
                if target is not None and target.file_path != current_file:
                    edge_key = (current_file, target.file_path)
                    if edge_key not in seen_edges:
                        seen_edges.add(edge_key)
                        all_edges.append(edge_key)
                    if target.file_path not in visited:
                        visited.add(target.file_path)
                        all_files.append(target.file_path)
                        queue.append((target.file_path, depth + 1))

            # Incoming edges (reverse deps)
            for edge in graph.get_incoming_edges(node.id):
                source = graph.get_node(edge.source_id)
                if source is not None and source.file_path != current_file:
                    edge_key = (source.file_path, current_file)
                    if edge_key not in seen_edges:
                        seen_edges.add(edge_key)
                        all_edges.append(edge_key)
                    if source.file_path not in visited:
                        visited.add(source.file_path)
                        all_files.append(source.file_path)
                        queue.append((source.file_path, depth + 1))

    return all_files, all_edges


def _bfs_entity_deps(
    graph: "LiquidGraph",
    start_node_id: str,
    max_depth: int,
) -> Tuple[List[str], List[Tuple[str, str]]]:
    """BFS from an entity node to collect connected entities and edges.

    Returns (node_names, edges) where:
        node_names: list of "name (file)" strings for display
        edges: list of (source_name, target_name) tuples
    """
    start_node = graph.get_node(start_node_id)
    if start_node is None:
        return [], []

    visited: Set[str] = {start_node_id}
    queue: deque = deque([(start_node_id, 0)])
    node_labels: Dict[str, str] = {start_node_id: start_node.name}
    all_edges: List[Tuple[str, str]] = []
    seen_edges: Set[Tuple[str, str]] = set()

    while queue:
        if len(visited) > 50:
            break
        current_id, depth = queue.popleft()
        if depth >= max_depth:
            continue

        current = graph.get_node(current_id)
        if current is None:
            continue

        # Outgoing edges
        for edge in graph.get_outgoing_edges(current_id):
            target = graph.get_node(edge.target_id)
            if target is not None:
                edge_key = (current_id, target.id)
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    all_edges.append((current.name, target.name))
                if target.id not in visited:
                    visited.add(target.id)
                    node_labels[target.id] = target.name
                    queue.append((target.id, depth + 1))

        # Incoming edges
        for edge in graph.get_incoming_edges(current_id):
            source = graph.get_node(edge.source_id)
            if source is not None:
                edge_key = (source.id, current_id)
                if edge_key not in seen_edges:
                    seen_edges.add(edge_key)
                    all_edges.append((source.name, current.name))
                if source.id not in visited:
                    visited.add(source.id)
                    node_labels[source.id] = source.name
                    queue.append((source.id, depth + 1))

    node_names = list(node_labels.values())
    return node_names, all_edges


def _render_mermaid(
    nodes: List[str],
    edges: List[Tuple[str, str]],
    is_file_graph: bool,
) -> str:
    """Render nodes and edges as a Mermaid flowchart."""
    lines = ["flowchart LR"]

    # Node declarations with labels
    for node in nodes:
        node_id = _sanitize_mermaid_id(node)
        label = _short_label(node) if is_file_graph else node
        lines.append(f'  {node_id}["{label}"]')

    # Edge declarations
    for source, target in edges:
        src_id = _sanitize_mermaid_id(source)
        tgt_id = _sanitize_mermaid_id(target)
        lines.append(f"  {src_id} --> {tgt_id}")

    return "\n".join(lines)


def _render_dot(
    nodes: List[str],
    edges: List[Tuple[str, str]],
    is_file_graph: bool,
) -> str:
    """Render nodes and edges as a DOT digraph."""
    lines = ["digraph deps {", "  rankdir=LR;"]

    # Node declarations (optional but good for explicit labeling)
    for node in nodes:
        label = _short_label(node) if is_file_graph else node
        lines.append(f'  "{node}" [label="{label}"];')

    # Edge declarations
    for source, target in edges:
        lines.append(f'  "{source}" -> "{target}";')

    lines.append("}")
    return "\n".join(lines)


def tool_visualize_deps(
    server: "StreamRAGMCPServer",
    target: str,
    format: str = "mermaid",
    depth: int = 2,
) -> str:
    """Generate a dependency diagram for a file or entity.

    Args:
        server: The MCP server instance.
        target: File path (suffix match) or entity name.
        format: "mermaid" or "dot".
        depth: BFS traversal depth (1-10, default 2).

    Returns:
        A Mermaid flowchart or DOT digraph string.
    """
    from streamrag.mcp_tools.navigation import _resolve_file, _resolve_nodes

    # Clamp depth
    depth = max(1, min(depth, 10))

    # Normalize format
    fmt = format.lower().strip()
    if fmt not in ("mermaid", "dot"):
        fmt = "mermaid"

    bridge = server._ensure_graph_loaded()
    graph = bridge.graph

    # Try as file first
    resolved_file = _resolve_file(server, target)
    if resolved_file is not None:
        nodes, edges = _bfs_file_deps(graph, resolved_file, depth)
        if not edges:
            return f"No dependencies found for file '{target}'"
        if fmt == "dot":
            return _render_dot(nodes, edges, is_file_graph=True)
        return _render_mermaid(nodes, edges, is_file_graph=True)

    # Try as entity name
    entity_nodes = _resolve_nodes(server, target)
    if not entity_nodes:
        return f"Target '{target}' not found in graph (tried as file and entity)"

    # Use the first matching node
    node = entity_nodes[0]
    node_names, edges = _bfs_entity_deps(graph, node.id, depth)
    if not edges:
        return f"No dependencies found for entity '{target}'"
    if fmt == "dot":
        return _render_dot(node_names, edges, is_file_graph=False)
    return _render_mermaid(node_names, edges, is_file_graph=False)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(mcp, server: "StreamRAGMCPServer") -> None:
    """Register the visualize_deps tool on the MCP app."""

    @mcp.tool()
    def visualize_deps(
        target: str,
        format: str = "mermaid",
        depth: int = 2,
    ) -> str:
        """Generate a Mermaid or DOT dependency diagram. Use for PR descriptions, docs, or understanding architecture."""
        try:
            return tool_visualize_deps(server, target, format=format, depth=depth)
        except Exception as exc:
            return f"Error in visualize_deps: {exc}"
