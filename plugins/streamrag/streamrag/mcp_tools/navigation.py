"""Navigation MCP tools for structural code queries.

These 5 tools replace grep for definition lookup, caller/callee analysis,
and file dependency queries. They operate on the in-memory LiquidGraph
and produce concise, token-efficient output.
"""

from __future__ import annotations

import logging
import re
from collections import deque
from typing import TYPE_CHECKING, List, Optional, Tuple

from streamrag.models import GraphNode

from .formatting import (
    _DEFINITION_TYPES,
    fmt_callers,
    fmt_callees,
    fmt_file_deps,
    fmt_file_rdeps,
    fmt_node,
    fmt_search_results,
    fmt_snippet,
    truncate_results,
)
from .snippets import read_snippet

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
    2. Suffix match: ``name`` matches ``Parent.name``
    3. Regex fallback via ``query_regex``

    If *type_filter* is given, only nodes of that type are returned.
    """
    import re

    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    # 1. Exact match first
    nodes = graph.get_nodes_by_name(name)

    if not nodes:
        # 2. Suffix match: "foo" matches "Bar.foo", "Baz.Bar.foo"
        suffix = f".{name}"
        nodes = [n for n in graph._nodes.values() if n.name.endswith(suffix)]

    if not nodes:
        # 3. Regex fallback
        try:
            nodes = graph.query_regex(name)
        except re.error:
            pass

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

    Prioritizes definitions (fn, cls, method, etc.) over imports.
    When definitions exist, imports are compressed to a count line.
    Deduplicates by (name, file_path, type).
    """
    nodes = _resolve_nodes(server, name, type_filter=type)

    if not nodes:
        return f"Symbol '{name}' not found in graph"

    # Deduplicate by (name, file_path, type)
    seen: set = set()
    unique: List[GraphNode] = []
    for n in nodes:
        key = (n.name, n.file_path, n.type)
        if key not in seen:
            seen.add(key)
            unique.append(n)

    # Partition into definitions and imports
    definitions = [n for n in unique if n.type in _DEFINITION_TYPES]
    imports = [n for n in unique if n.type not in _DEFINITION_TYPES]

    project_path = getattr(server, "project_path", "")

    if definitions:
        entries: List[str] = []
        for n in definitions:
            entry = fmt_node(n)
            snippet = read_snippet(project_path, n)
            snippet_text = fmt_snippet(snippet)
            if snippet_text:
                entry += "\n" + snippet_text
            entries.append(entry)
        entries = truncate_results(entries)
        if imports:
            entries.append(f"+ {len(imports)} imports")
        return "\n".join(entries)

    # Only imports found — show them but truncated
    lines = [fmt_node(n) for n in imports]
    lines = truncate_results(lines)
    return "\n".join(lines)


def tool_search(
    server: "StreamRAGMCPServer",
    pattern: str,
) -> str:
    """Search for a pattern in code using native grep.

    Uses ripgrep/grep to search file contents directly.
    Falls back to graph entity name search if native search
    returns no results.
    """
    project_path = getattr(server, "project_path", "")

    # Try native content search first
    if project_path:
        from .native import native_code_search
        result = native_code_search(project_path, pattern)
        if "\n" in result:  # has file matches (0-match result is single line)
            return result

    # Fallback: graph entity name search
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    try:
        matches = graph.query_regex(pattern)
    except re.error:
        pattern_lower = pattern.lower()
        matches = [n for n in graph.get_all_nodes() if pattern_lower in n.name.lower()]

    if not matches:
        return (
            f"No matches for '{pattern}' in code or graph.\n"
            "Tip: Try a different pattern or broader search term."
        )

    return fmt_search_results(pattern, matches)


def tool_get_callers(
    server: "StreamRAGMCPServer",
    name: str,
    depth: int = 1,
) -> str:
    """Find everything that calls/imports a function/class.

    Prioritizes definition nodes over imports. Filters out nodes with
    no callers when other nodes have callers. For depth > 1, performs
    BFS to find transitive callers.
    """
    nodes = _resolve_nodes(server, name)

    if not nodes:
        return f"Symbol '{name}' not found in graph"

    if depth < 1:
        depth = 1
    depth = min(depth, 10)

    # Prioritize definitions over imports for caller queries
    definitions = [n for n in nodes if n.type in _DEFINITION_TYPES]
    if definitions:
        nodes = definitions

    project_path = getattr(server, "project_path", "")

    results: List[str] = []
    for node in nodes:
        if depth == 1:
            callers = _get_callers_for_node(server, node)
            entry = fmt_callers(node, callers)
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

            entry = fmt_callers(node, all_callers)

        # Append source snippet for the target entity
        snippet = read_snippet(project_path, node)
        snippet_text = fmt_snippet(snippet)
        if snippet_text:
            entry += "\n" + snippet_text
        results.append(entry)

    # Filter out "<- (none)" results when other results have callers
    with_callers = [r for r in results if "<- (none)" not in r]
    if with_callers:
        results = with_callers

    return "\n".join(truncate_results(results))


def tool_get_callees(
    server: "StreamRAGMCPServer",
    name: str,
) -> str:
    """Find everything a function/class calls or imports.

    Prioritizes definition nodes over imports. Filters out nodes with
    no callees when other nodes have callees.
    """
    nodes = _resolve_nodes(server, name)

    if not nodes:
        return f"Symbol '{name}' not found in graph"

    # Prioritize definitions over imports
    definitions = [n for n in nodes if n.type in _DEFINITION_TYPES]
    if definitions:
        nodes = definitions

    project_path = getattr(server, "project_path", "")

    results: List[str] = []
    for node in nodes:
        callees = _get_callees_for_node(server, node)
        entry = fmt_callees(node, callees)
        # Append source snippet for the target entity
        snippet = read_snippet(project_path, node)
        snippet_text = fmt_snippet(snippet)
        if snippet_text:
            entry += "\n" + snippet_text
        results.append(entry)

    # Filter out "-> (none)" results when other results have callees
    with_callees = [r for r in results if "-> (none)" not in r]
    if with_callees:
        results = with_callees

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

    sorted_deps = sorted(dep_files)
    if len(sorted_deps) > 30:
        truncated = sorted_deps[:30]
        return fmt_file_deps(resolved, truncated) + f"\n... and {len(sorted_deps) - 30} more"
    return fmt_file_deps(resolved, sorted_deps)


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
    depth = min(depth, 10)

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

        sorted_deps = sorted(rdep_files)
        if len(sorted_deps) > 30:
            truncated = sorted_deps[:30]
            return fmt_file_rdeps(resolved, truncated, depth) + f"\n... and {len(sorted_deps) - 30} more"
        return fmt_file_rdeps(resolved, sorted_deps, depth)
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

        sorted_deps = sorted(all_rdeps)
        if len(sorted_deps) > 30:
            truncated = sorted_deps[:30]
            return fmt_file_rdeps(resolved, truncated, depth) + f"\n... and {len(sorted_deps) - 30} more"
        return fmt_file_rdeps(resolved, sorted_deps, depth)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(mcp, server: "StreamRAGMCPServer") -> None:
    """Register all 5 navigation tools on the MCP app."""

    @mcp.tool()
    def find_symbol(name: str, type: str = "") -> str:
        """Find where a function/class/variable is defined. Use instead of Grep when looking for a definition."""
        try:
            return tool_find_symbol(server, name, type=type or None)
        except Exception as exc:
            return f"Error in find_symbol: {exc}"

    @mcp.tool()
    def get_callers(name: str, depth: int = 1) -> str:
        """Find all callers/importers of a function or class. Use before refactoring to understand who depends on it."""
        try:
            return tool_get_callers(server, name, depth=depth)
        except Exception as exc:
            return f"Error in get_callers: {exc}"

    @mcp.tool()
    def get_callees(name: str) -> str:
        """Find everything a function/class calls or imports. Use to understand what a function depends on."""
        try:
            return tool_get_callees(server, name)
        except Exception as exc:
            return f"Error in get_callees: {exc}"

    @mcp.tool()
    def get_file_deps(file: str) -> str:
        """Find what files a given file imports. Use to understand a file's dependencies."""
        try:
            return tool_get_file_deps(server, file)
        except Exception as exc:
            return f"Error in get_file_deps: {exc}"

    @mcp.tool()
    def get_file_rdeps(file: str, depth: int = 1) -> str:
        """Find what files import/depend on this file. Use to understand a file's dependents before changing it."""
        try:
            return tool_get_file_rdeps(server, file, depth=depth)
        except Exception as exc:
            return f"Error in get_file_rdeps: {exc}"
