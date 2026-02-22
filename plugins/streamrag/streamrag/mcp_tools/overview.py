"""Overview MCP tools for high-level codebase understanding.

Three tools:
1. get_file_structure — all entities in a file with their relationships
2. get_architecture — high-level modules, entry points, hot spots
3. scope_task — THE KILLER FEATURE: given a task description, return relevant files
"""

from __future__ import annotations

import logging
import os
import re
from collections import defaultdict
from typing import TYPE_CHECKING, Dict, List, Optional, Set, Tuple

from streamrag.models import GraphNode

from .formatting import (
    _DEFINITION_TYPES,
    fmt_architecture,
    fmt_exports,
    fmt_file_entities,
    fmt_scope,
)
from .navigation import (
    _get_callers_for_node,
    _get_callees_for_node,
    _resolve_file,
)

if TYPE_CHECKING:
    from streamrag.graph import LiquidGraph
    from streamrag.mcp_server import StreamRAGMCPServer

logger = logging.getLogger("streamrag.mcp_tools.overview")


# ---------------------------------------------------------------------------
# Stop words for keyword extraction
# ---------------------------------------------------------------------------

_STOP_WORDS: Set[str] = {
    # Common English
    "a", "an", "the", "is", "are", "was", "were", "be", "been", "being",
    "have", "has", "had", "do", "does", "did", "will", "would", "shall",
    "should", "may", "might", "must", "can", "could",
    "i", "you", "he", "she", "it", "we", "they", "me", "him", "her", "us",
    "them", "my", "your", "his", "its", "our", "their",
    "this", "that", "these", "those", "what", "which", "who", "whom",
    "in", "on", "at", "to", "for", "of", "with", "by", "from", "up",
    "about", "into", "through", "during", "before", "after", "above",
    "below", "between", "out", "off", "over", "under", "again", "further",
    "then", "once", "here", "there", "when", "where", "why", "how", "all",
    "each", "every", "both", "few", "more", "most", "other", "some", "such",
    "no", "nor", "not", "only", "own", "same", "so", "than", "too", "very",
    "and", "but", "or", "if", "as",
    # Common task verbs (not useful for code matching)
    "fix", "add", "implement", "update", "change", "modify", "refactor",
    "remove", "delete", "create", "make", "move", "rename", "improve",
    "handle", "support", "need", "want", "like", "use", "using", "new",
    "bug", "issue", "feature", "error", "problem", "todo",
}

# Minimum keyword length to be considered
_MIN_KEYWORD_LEN = 2


# ---------------------------------------------------------------------------
# Keyword extraction
# ---------------------------------------------------------------------------


def _split_camel_case(word: str) -> List[str]:
    """Split a camelCase or PascalCase word into parts.

    Examples:
        'loginHandler' -> ['login', 'handler']
        'HTTPSConnection' -> ['https', 'connection']
        'getUser' -> ['get', 'user']
        'XMLParser' -> ['xml', 'parser']
    """
    # Insert boundary between lower->upper, upper->upper+lower
    parts = re.sub(r"([a-z])([A-Z])", r"\1_\2", word)
    parts = re.sub(r"([A-Z]+)([A-Z][a-z])", r"\1_\2", parts)
    return [p.lower() for p in parts.split("_") if p]


def _split_snake_case(word: str) -> List[str]:
    """Split a snake_case word into parts.

    Example: 'validate_token' -> ['validate', 'token']
    """
    return [p.lower() for p in word.split("_") if p]


def extract_keywords(task: str) -> List[str]:
    """Extract meaningful keywords from a task description.

    1. Split on non-alphanumeric characters
    2. Split camelCase and snake_case into parts
    3. Remove stop words
    4. Deduplicate while preserving order
    """
    # Split on non-alphanumeric (keep underscores for snake_case detection)
    raw_tokens = re.split(r"[^a-zA-Z0-9_]+", task)

    parts: List[str] = []
    for token in raw_tokens:
        if not token:
            continue
        # If it contains underscores, split snake_case
        if "_" in token:
            parts.extend(_split_snake_case(token))
        else:
            # Try camelCase split
            camel_parts = _split_camel_case(token)
            if len(camel_parts) > 1:
                parts.extend(camel_parts)
            else:
                parts.append(token.lower())

    # Deduplicate, remove stop words, enforce minimum length
    seen: Set[str] = set()
    keywords: List[str] = []
    for part in parts:
        if (
            part not in seen
            and part not in _STOP_WORDS
            and len(part) >= _MIN_KEYWORD_LEN
        ):
            seen.add(part)
            keywords.append(part)

    return keywords


# ---------------------------------------------------------------------------
# Entity scoring
# ---------------------------------------------------------------------------


def _get_name_parts(name: str) -> List[str]:
    """Get all parts of a name (camelCase + snake_case split)."""
    parts: List[str] = []
    if "_" in name:
        parts.extend(_split_snake_case(name))
    camel_parts = _split_camel_case(name)
    if len(camel_parts) > 1:
        parts.extend(camel_parts)
    # Always include the full name lowered
    parts.append(name.lower())
    # Deduplicate
    seen: Set[str] = set()
    unique: List[str] = []
    for p in parts:
        if p not in seen:
            seen.add(p)
            unique.append(p)
    return unique


def _fuzzy_stem_match(a: str, b: str, min_shared: int = 4) -> bool:
    """Check if two words share a common prefix of at least min_shared chars.

    This handles stemming-like cases where words share the same root:
    - 'registration' ~ 'register' (share 'regist', 6 chars)
    - 'validation' ~ 'validate' (share 'valid', 5 chars)
    - 'authentication' ~ 'auth' (share 'auth', 4 chars)

    Both words must be at least min_shared characters long.
    """
    if len(a) < min_shared or len(b) < min_shared:
        return False
    # Find length of common prefix
    shared = 0
    for ca, cb in zip(a, b):
        if ca != cb:
            break
        shared += 1
    return shared >= min_shared


def _score_entity(
    node: GraphNode,
    keywords: List[str],
) -> Tuple[float, List[str]]:
    """Score an entity against keywords.

    Returns (score, list of matching keywords).

    Scoring rules per keyword:
    - Exact name match: 1.0
    - Name contains keyword: 0.6
    - Keyword matches a camelCase/snake_case part of name: 0.5
    - Keyword prefix-matches a name part (stemming): 0.4
    - Keyword in file path: 0.3

    Scores accumulate across keywords.
    """
    if not keywords:
        return 0.0, []

    name_lower = node.name.lower()
    name_parts = _get_name_parts(node.name)
    file_lower = node.file_path.lower()

    total_score = 0.0
    matched_keywords: List[str] = []

    for kw in keywords:
        kw_score = 0.0

        if name_lower == kw:
            kw_score = max(kw_score, 1.0)
        elif kw in name_lower:
            kw_score = max(kw_score, 0.6)

        if kw in name_parts:
            kw_score = max(kw_score, 0.5)
        elif any(_fuzzy_stem_match(kw, part) for part in name_parts):
            kw_score = max(kw_score, 0.4)

        if kw in file_lower:
            kw_score = max(kw_score, 0.3)

        if kw_score > 0:
            total_score += kw_score
            matched_keywords.append(kw)

    return total_score, matched_keywords


# ---------------------------------------------------------------------------
# Tool implementations
# ---------------------------------------------------------------------------


def tool_get_file_structure(
    server: "StreamRAGMCPServer",
    file: str,
) -> str:
    """Get all entities in a file with their relationships.

    Uses native file reading for actual source signatures, enriched
    with graph relationship data (callers/callees) when available.
    """
    project_path = getattr(server, "project_path", "")

    # Resolve file path
    resolved = _resolve_file(server, file)
    actual_path = resolved or file

    # Try native file structure first
    if project_path:
        abs_path = os.path.join(project_path, actual_path)
        abs_path = os.path.realpath(abs_path)
        if not abs_path.startswith(os.path.realpath(project_path)):
            return f"Error: path escapes project directory"
        if os.path.isfile(abs_path):
            from .native import native_file_structure
            native_result = native_file_structure(abs_path)

            # Append graph relationships if available
            if resolved is not None:
                bridge = server._ensure_graph_loaded()
                graph: LiquidGraph = bridge.graph
                file_nodes = graph.get_nodes_by_file(resolved)
                if file_nodes:
                    total_incoming = 0
                    total_outgoing = 0
                    for node in file_nodes:
                        total_incoming += len(graph.get_incoming_edges(node.id))
                        total_outgoing += len(graph.get_outgoing_edges(node.id))
                    if total_incoming or total_outgoing:
                        native_result += f"\n\n  graph: {total_incoming} incoming, {total_outgoing} outgoing edges"

            return native_result

    # Fallback: graph-only (original implementation)
    if resolved is None:
        return f"File '{file}' not found"

    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    file_nodes = graph.get_nodes_by_file(resolved)
    file_nodes.sort(key=lambda n: n.line_start)

    entities = []
    for node in file_nodes:
        callers = _get_callers_for_node(server, node)
        callees = _get_callees_for_node(server, node)
        entities.append((node, callers, callees))

    return fmt_file_entities(resolved, entities)


def tool_get_exports(
    server: "StreamRAGMCPServer",
    file: str,
) -> str:
    """Get exported definitions from a file.

    Uses native file reading to show actual export signatures.
    Falls back to graph-only when file can't be read.
    """
    project_path = getattr(server, "project_path", "")
    resolved = _resolve_file(server, file)
    actual_path = resolved or file

    # Try native exports first
    if project_path:
        abs_path = os.path.join(project_path, actual_path)
        abs_path = os.path.realpath(abs_path)
        if not abs_path.startswith(os.path.realpath(project_path)):
            return f"Error: path escapes project directory"
        if os.path.isfile(abs_path):
            from .native import native_file_exports
            return native_file_exports(abs_path)

    # Fallback: graph-only
    if resolved is None:
        return f"File '{file}' not found"

    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph
    file_nodes = graph.get_nodes_by_file(resolved)
    exports = [n for n in file_nodes if n.type in _DEFINITION_TYPES and n.type != "module_code"]
    exports.sort(key=lambda n: n.line_start)
    return fmt_exports(resolved, exports)


def tool_get_architecture(server: "StreamRAGMCPServer") -> str:
    """High-level architecture: modules, entry points, semantics.

    Uses native file system scanning for semantic understanding,
    enriched with graph stats when available.
    """
    project_path = getattr(server, "project_path", "")

    # Collect graph stats if available
    graph_stats = None
    try:
        bridge = server._ensure_graph_loaded()
        graph: LiquidGraph = bridge.graph
        all_nodes = graph.get_all_nodes()
        if all_nodes:
            graph_stats = {
                "nodes": len(all_nodes),
                "edges": graph.edge_count,
                "files": len(graph._nodes_by_file),
            }
    except Exception:
        pass

    # Use native architecture if project path available
    if project_path:
        from .native import native_architecture
        return native_architecture(project_path, graph_stats=graph_stats)

    # Fallback: graph-only stats (original implementation)
    if graph_stats is None:
        return fmt_architecture(
            total_nodes=0, total_edges=0, total_files=0,
            top_modules=[], entry_points=[], hot_spots=[],
        )

    # Compute top modules, entry points, hot spots from graph
    all_nodes = graph.get_all_nodes()
    module_counts: Dict[str, int] = defaultdict(int)
    entry_point_set: set = set()
    hot_spot_max: Dict[str, int] = {}

    for node in all_nodes:
        directory = os.path.dirname(node.file_path) or "."
        module_counts[directory] += 1
        incoming = graph.get_incoming_edges(node.id)
        outgoing = graph.get_outgoing_edges(node.id)
        if not incoming and outgoing:
            entry_point_set.add(node.name)
        incoming_count = len(incoming)
        if incoming_count > 0:
            if node.name not in hot_spot_max or incoming_count > hot_spot_max[node.name]:
                hot_spot_max[node.name] = incoming_count

    top_modules = sorted(module_counts.items(), key=lambda x: x[1], reverse=True)[:5]
    entry_points = sorted(entry_point_set)[:10]
    hot_spots = sorted(hot_spot_max.items(), key=lambda x: x[1], reverse=True)[:5]

    return fmt_architecture(
        total_nodes=graph_stats["nodes"],
        total_edges=graph_stats["edges"],
        total_files=graph_stats["files"],
        top_modules=top_modules,
        entry_points=entry_points,
        hot_spots=hot_spots,
    )


def tool_scope_task(
    server: "StreamRAGMCPServer",
    task: str,
    max_files: int = 10,
) -> str:
    """Given a task description, return the set of relevant files with reasons.

    Algorithm:
    1. Extract keywords from task description
    2. Score every entity against keywords
    3. Accumulate scores per file
    4. Expand via dependency edges (boost connected files)
    5. Rank and return top N files
    """
    max_files = max(1, min(max_files, 50))

    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    all_nodes = graph.get_all_nodes()
    if not all_nodes:
        return fmt_scope(task, [])

    # 1. Extract keywords
    keywords = extract_keywords(task)
    if not keywords:
        return fmt_scope(task, [])

    # 2. Score every entity and accumulate per file
    # file_path -> total_score
    file_scores: Dict[str, float] = defaultdict(float)
    # file_path -> {entity_name: score} (for top matching entities)
    file_entities: Dict[str, Dict[str, float]] = defaultdict(dict)

    for node in all_nodes:
        score, matched_kws = _score_entity(node, keywords)
        if score > 0:
            file_scores[node.file_path] += score
            file_entities[node.file_path][node.name] = max(
                file_entities[node.file_path].get(node.name, 0.0),
                score,
            )

    if not file_scores:
        return fmt_scope(task, [])

    # 3. Expand via dependency edges
    # Take top 5 scored files
    top_files = sorted(
        file_scores.items(), key=lambda x: x[1], reverse=True
    )[:5]

    # Track which files were already scored (to prevent runaway boosting)
    already_scored: Set[str] = set(file_scores.keys())

    for file_path, file_score in top_files:
        # Get all nodes in this file
        file_nodes = graph.get_nodes_by_file(file_path)
        for node in file_nodes:
            # Boost callers by 0.3x the file's score
            for edge in graph.get_incoming_edges(node.id):
                source = graph.get_node(edge.source_id)
                if source is not None and source.file_path not in already_scored:
                    boost = file_score * 0.3
                    file_scores[source.file_path] += boost
                    # Add a reason for the boost
                    if source.name not in file_entities[source.file_path]:
                        file_entities[source.file_path][source.name] = boost

            # Boost callees by 0.2x the file's score
            for edge in graph.get_outgoing_edges(node.id):
                target = graph.get_node(edge.target_id)
                if target is not None and target.file_path not in already_scored:
                    boost = file_score * 0.2
                    file_scores[target.file_path] += boost
                    if target.name not in file_entities[target.file_path]:
                        file_entities[target.file_path][target.name] = boost

    # 4. Rank and return top N files
    ranked = sorted(
        file_scores.items(), key=lambda x: x[1], reverse=True
    )[:max_files]

    # Build output: (file_path, score, reason)
    result_files: List[Tuple[str, float, str]] = []
    for file_path, score in ranked:
        # Get top 3 matching entity names as reason
        entity_scores = file_entities.get(file_path, {})
        top_entities = sorted(
            entity_scores.items(), key=lambda x: x[1], reverse=True
        )[:3]
        reason = ", ".join(name for name, _ in top_entities)
        result_files.append((file_path, score, reason))

    return fmt_scope(task, result_files)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(mcp, server: "StreamRAGMCPServer") -> None:
    """Register all 3 overview tools on the MCP app."""

    @mcp.tool()
    def get_file_structure(file: str) -> str:
        """Get all entities in a file with their relationships. Use to understand a file's structure before editing."""
        try:
            return tool_get_file_structure(server, file)
        except Exception as exc:
            return f"Error in get_file_structure: {exc}"

    @mcp.tool()
    def get_architecture() -> str:
        """Get high-level architecture: modules, entry points, hot spots. Use at session start or for big-picture understanding."""
        try:
            return tool_get_architecture(server)
        except Exception as exc:
            return f"Error in get_architecture: {exc}"

    @mcp.tool()
    def get_exports(file: str) -> str:
        """Get exported symbols from a file."""
        try:
            return tool_get_exports(server, file)
        except Exception as exc:
            return f"Error in get_exports: {exc}"

    @mcp.tool()
    def scope_task(task: str, max_files: int = 10) -> str:
        """RECOMMENDED before starting any multi-file task. Given a task description, returns the set of relevant files and their relationships. Saves exploration time."""
        try:
            return tool_scope_task(server, task, max_files=max_files)
        except Exception as exc:
            return f"Error in scope_task: {exc}"
