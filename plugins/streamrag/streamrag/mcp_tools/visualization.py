"""Dependency visualization MCP tool.

Generates Mermaid or DOT diagrams for file-level or entity-level
dependency graphs, up to a configurable traversal depth.
"""

from __future__ import annotations

import logging
import os
import re
from collections import defaultdict, deque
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
    direction: str = "both",
) -> Tuple[List[str], List[Tuple[str, str, str]]]:
    """BFS from a file to collect connected files and edges.

    Args:
        graph: The code graph.
        start_file: Starting file path.
        max_depth: Maximum BFS depth.
        direction: "forward" (outgoing only), "backward" (incoming only),
                   or "both" (default).

    Returns (nodes, edges) where:
        nodes: list of file paths
        edges: list of (source_file, target_file, edge_type) tuples
    """
    visited: Set[str] = {start_file}
    queue: deque = deque([(start_file, 0)])
    all_files: List[str] = [start_file]
    all_edges: List[Tuple[str, str, str]] = []
    seen_edges: Set[Tuple[str, str, str]] = set()

    while queue:
        if len(all_files) > 50:
            break
        current_file, depth = queue.popleft()
        if depth >= max_depth:
            continue

        file_nodes = graph.get_nodes_by_file(current_file)
        for node in file_nodes:
            # Outgoing edges (deps)
            if direction in ("forward", "both"):
                for edge in graph.get_outgoing_edges(node.id):
                    target = graph.get_node(edge.target_id)
                    if target is not None and target.file_path != current_file:
                        edge_key = (current_file, target.file_path, edge.edge_type)
                        if edge_key not in seen_edges:
                            seen_edges.add(edge_key)
                            all_edges.append(edge_key)
                        if target.file_path not in visited:
                            visited.add(target.file_path)
                            all_files.append(target.file_path)
                            queue.append((target.file_path, depth + 1))

            # Incoming edges (reverse deps)
            if direction in ("backward", "both"):
                for edge in graph.get_incoming_edges(node.id):
                    source = graph.get_node(edge.source_id)
                    if source is not None and source.file_path != current_file:
                        edge_key = (source.file_path, current_file, edge.edge_type)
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
    direction: str = "both",
) -> Tuple[List[Tuple[str, str, str]], List[Tuple[str, str, str]]]:
    """BFS from an entity node to collect connected entities and edges.

    Args:
        graph: The code graph.
        start_node_id: Starting node ID.
        max_depth: Maximum BFS depth.
        direction: "forward" (outgoing only), "backward" (incoming only),
                   or "both" (default).

    Returns (entity_info, edges) where:
        entity_info: list of (name, type, file_path) tuples for each node
        edges: list of (source_name, target_name, edge_type) tuples
    """
    start_node = graph.get_node(start_node_id)
    if start_node is None:
        return [], []

    visited: Set[str] = {start_node_id}
    queue: deque = deque([(start_node_id, 0)])
    node_info: Dict[str, Tuple[str, str, str]] = {
        start_node_id: (start_node.name, start_node.type, start_node.file_path),
    }
    all_edges: List[Tuple[str, str, str]] = []
    seen_edges: Set[Tuple[str, str, str]] = set()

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
        if direction in ("forward", "both"):
            for edge in graph.get_outgoing_edges(current_id):
                target = graph.get_node(edge.target_id)
                if target is not None:
                    edge_key = (current_id, target.id, edge.edge_type)
                    if edge_key not in seen_edges:
                        seen_edges.add(edge_key)
                        all_edges.append((current.name, target.name, edge.edge_type))
                    if target.id not in visited:
                        visited.add(target.id)
                        node_info[target.id] = (target.name, target.type, target.file_path)
                        queue.append((target.id, depth + 1))

        # Incoming edges
        if direction in ("backward", "both"):
            for edge in graph.get_incoming_edges(current_id):
                source = graph.get_node(edge.source_id)
                if source is not None:
                    edge_key = (source.id, current_id, edge.edge_type)
                    if edge_key not in seen_edges:
                        seen_edges.add(edge_key)
                        all_edges.append((source.name, current.name, edge.edge_type))
                    if source.id not in visited:
                        visited.add(source.id)
                        node_info[source.id] = (source.name, source.type, source.file_path)
                        queue.append((source.id, depth + 1))

    entities = list(node_info.values())
    return entities, all_edges


def _render_mermaid(
    nodes: List[str],
    edges: List[Tuple[str, str, str]],
    is_file_graph: bool,
    target_node: str = "",
) -> str:
    """Render nodes and edges as a Mermaid flowchart.

    Args:
        nodes: List of node names (file paths or entity names).
        edges: List of (source, target, edge_type) tuples.
        is_file_graph: Whether this is a file-level graph (affects labels/grouping).
        target_node: If set, highlight this node with stadium shape and red stroke.
    """
    lines = ["flowchart LR"]

    # Determine subgraph grouping for file graphs
    dir_groups: Dict[str, List[str]] = defaultdict(list)
    if is_file_graph:
        for node in nodes:
            dir_name = os.path.dirname(node)
            dir_groups[dir_name].append(node)

    # Check if we need subgraphs (at least one directory with >1 file)
    use_subgraphs = is_file_graph and any(
        len(files) > 1 for files in dir_groups.values()
    )

    # Node declarations with labels
    if use_subgraphs:
        # Nodes inside subgraphs
        grouped_nodes: Set[str] = set()
        for dir_name, dir_files in sorted(dir_groups.items()):
            if len(dir_files) > 1:
                dir_id = _sanitize_mermaid_id(dir_name) if dir_name else "root"
                dir_label = (dir_name + "/") if dir_name else "./"
                lines.append(f'  subgraph {dir_id}["{dir_label}"]')
                for node in dir_files:
                    node_id = _sanitize_mermaid_id(node)
                    label = _short_label(node)
                    if node == target_node:
                        lines.append(f'    {node_id}[["{label}"]]')
                    else:
                        lines.append(f'    {node_id}["{label}"]')
                    grouped_nodes.add(node)
                lines.append("  end")
        # Ungrouped nodes (directories with only 1 file)
        for node in nodes:
            if node not in grouped_nodes:
                node_id = _sanitize_mermaid_id(node)
                label = _short_label(node)
                if node == target_node:
                    lines.append(f'  {node_id}[["{label}"]]')
                else:
                    lines.append(f'  {node_id}["{label}"]')
    else:
        for node in nodes:
            node_id = _sanitize_mermaid_id(node)
            label = _short_label(node) if is_file_graph else node
            if node == target_node:
                lines.append(f'  {node_id}[["{label}"]]')
            else:
                lines.append(f'  {node_id}["{label}"]')

    # Combine multiple edge types between the same pair
    pair_types: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for source, target, edge_type in edges:
        pair_key = (source, target)
        if edge_type not in pair_types[pair_key]:
            pair_types[pair_key].append(edge_type)

    # Edge declarations with labels
    for (source, target), etypes in pair_types.items():
        src_id = _sanitize_mermaid_id(source)
        tgt_id = _sanitize_mermaid_id(target)
        combined_label = ",".join(etypes)
        lines.append(f"  {src_id} -->|{combined_label}| {tgt_id}")

    # Target highlighting style
    if target_node:
        target_id = _sanitize_mermaid_id(target_node)
        lines.append(f"  style {target_id} stroke:#f66,stroke-width:3px")

    return "\n".join(lines)


def _render_dot(
    nodes: List[str],
    edges: List[Tuple[str, str, str]],
    is_file_graph: bool,
    target_node: str = "",
) -> str:
    """Render nodes and edges as a DOT digraph.

    Args:
        nodes: List of node names (file paths or entity names).
        edges: List of (source, target, edge_type) tuples.
        is_file_graph: Whether this is a file-level graph (affects labels/grouping).
        target_node: If set, highlight this node with bold/red style.
    """
    lines = [
        "digraph deps {",
        "  rankdir=LR;",
        '  node [shape=box, fontname="Helvetica"];',
    ]

    # Determine subgraph grouping for file graphs
    dir_groups: Dict[str, List[str]] = defaultdict(list)
    if is_file_graph:
        for node in nodes:
            dir_name = os.path.dirname(node)
            dir_groups[dir_name].append(node)

    use_subgraphs = is_file_graph and any(
        len(files) > 1 for files in dir_groups.values()
    )

    if use_subgraphs:
        grouped_nodes: Set[str] = set()
        cluster_idx = 0
        for dir_name, dir_files in sorted(dir_groups.items()):
            if len(dir_files) > 1:
                dir_label = (dir_name + "/") if dir_name else "./"
                lines.append(f"  subgraph cluster_{cluster_idx} {{")
                lines.append(f'    label="{dir_label}";')
                for node in dir_files:
                    label = _short_label(node)
                    if node == target_node:
                        lines.append(f'    "{node}" [label="{label}", style=bold, color=red];')
                    else:
                        lines.append(f'    "{node}" [label="{label}"];')
                    grouped_nodes.add(node)
                lines.append("  }")
                cluster_idx += 1
        # Ungrouped nodes
        for node in nodes:
            if node not in grouped_nodes:
                label = _short_label(node)
                if node == target_node:
                    lines.append(f'  "{node}" [label="{label}", style=bold, color=red];')
                else:
                    lines.append(f'  "{node}" [label="{label}"];')
    else:
        for node in nodes:
            label = _short_label(node) if is_file_graph else node
            if node == target_node:
                lines.append(f'  "{node}" [label="{label}", style=bold, color=red];')
            else:
                lines.append(f'  "{node}" [label="{label}"];')

    # Combine multiple edge types between the same pair
    pair_types: Dict[Tuple[str, str], List[str]] = defaultdict(list)
    for source, target, edge_type in edges:
        pair_key = (source, target)
        if edge_type not in pair_types[pair_key]:
            pair_types[pair_key].append(edge_type)

    # Edge declarations with labels
    for (source, target), etypes in pair_types.items():
        combined_label = ",".join(etypes)
        lines.append(f'  "{source}" -> "{target}" [label="{combined_label}"];')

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
        A Mermaid flowchart or DOT digraph string with a stats summary line.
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
            diagram = _render_dot(nodes, edges, is_file_graph=True, target_node=resolved_file)
        else:
            diagram = _render_mermaid(nodes, edges, is_file_graph=True, target_node=resolved_file)
        stats = f"{len(nodes)} files, {len(edges)} edges, depth={depth}"
        return f"{diagram}\n{stats}"

    # Try as entity name
    entity_nodes = _resolve_nodes(server, target)
    if not entity_nodes:
        return f"Target '{target}' not found in graph (tried as file and entity)"

    # Use the first matching node
    node = entity_nodes[0]
    entities, edges = _bfs_entity_deps(graph, node.id, depth)
    if not edges:
        return f"No dependencies found for entity '{target}'"
    # Extract just the names for the renderer
    entity_names = [info[0] for info in entities]
    if fmt == "dot":
        diagram = _render_dot(entity_names, edges, is_file_graph=False, target_node=node.name)
    else:
        diagram = _render_mermaid(entity_names, edges, is_file_graph=False, target_node=node.name)
    stats = f"{len(entities)} entities, {len(edges)} edges, depth={depth}"
    return f"{diagram}\n{stats}"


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
