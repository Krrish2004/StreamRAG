"""Smart MCP tool: ask_graph — natural language query router.

Translates free-form questions into the appropriate graph tool calls
using ``smart_query.parse_query()`` for pattern matching and falls back
to keyword extraction + scope_task when no pattern matches.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from streamrag.mcp_server import StreamRAGMCPServer

logger = logging.getLogger("streamrag.mcp_tools.smart")


def _build_help_text(server: "StreamRAGMCPServer") -> str:
    """Build help text with examples from the actual graph."""
    lines = [
        "I couldn't understand that question. Try:",
        '  "who calls <name>"          \u2192 find callers of a function/class',
        '  "what does <name> call"     \u2192 find callees',
        '  "dependencies of <file>"    \u2192 file-level forward deps',
        '  "what depends on <file>"    \u2192 file-level reverse deps',
        '  "impact of <file>"          \u2192 blast radius analysis',
        '  "path from <a> to <b>"      \u2192 shortest dependency path',
        '  "find dead code"            \u2192 unreachable functions',
        '  "find cycles"               \u2192 circular dependencies',
        '  "structure of <file>"       \u2192 file entities and relationships',
        '  "summary"                   \u2192 architecture overview',
        '  "where is <name> defined"   \u2192 find symbol definition',
        '  "visualize <file>"          \u2192 dependency diagram',
    ]

    try:
        bridge = server._ensure_graph_loaded()
        graph = bridge.graph
        sample_names = []
        sample_files = []
        for node in graph.get_all_nodes()[:100]:
            if node.type in ("function", "class") and node.name not in sample_names:
                sample_names.append(node.name)
            if node.file_path not in sample_files:
                sample_files.append(node.file_path)
            if len(sample_names) >= 3 and len(sample_files) >= 2:
                break
        if sample_names or sample_files:
            lines.append("")
            lines.append("Examples from your codebase:")
            if sample_names:
                lines.append(f'  "who calls {sample_names[0]}"')
            if len(sample_names) >= 2:
                lines.append(f'  "path from {sample_names[0]} to {sample_names[1]}"')
            if sample_files:
                lines.append(f'  "impact of {sample_files[0]}"')
    except Exception:
        pass

    return "\n".join(lines)


def tool_ask_graph(
    server: "StreamRAGMCPServer",
    question: str,
) -> str:
    """Route a natural language question to the right graph tool."""
    if not question or not question.strip():
        return _build_help_text(server)

    try:
        from streamrag.smart_query import parse_query
        parsed = parse_query(question)
    except Exception as e:
        logger.debug("parse_query failed: %s", e)
        parsed = None

    if parsed is not None:
        command, args = parsed
        return _dispatch(server, command, args)

    return _keyword_fallback(server, question)


def _dispatch(
    server: "StreamRAGMCPServer",
    command: str,
    args: list,
) -> str:
    """Dispatch a parsed command to the corresponding tool function."""
    from streamrag.mcp_tools.navigation import (
        tool_find_symbol,
        tool_get_callers,
        tool_get_callees,
        tool_get_file_deps,
        tool_get_file_rdeps,
        tool_search,
    )
    from streamrag.mcp_tools.analysis import (
        tool_analyze_impact,
        tool_find_cycles,
        tool_find_dead_code,
        tool_find_path,
    )
    from streamrag.mcp_tools.overview import (
        tool_get_architecture,
        tool_get_exports,
        tool_get_file_structure,
        tool_scope_task,
    )

    try:
        if command == "callers" and len(args) >= 1:
            return tool_get_callers(server, args[0])

        if command == "callees" and len(args) >= 1:
            return tool_get_callees(server, args[0])

        if command == "deps" and len(args) >= 1:
            return tool_get_file_deps(server, args[0])

        if command == "rdeps" and len(args) >= 1:
            return tool_get_file_rdeps(server, args[0])

        if command == "impact" and len(args) >= 1:
            return tool_analyze_impact(server, args[0])

        if command == "impact_direct" and len(args) >= 1:
            return tool_analyze_impact(server, args[0], depth=1)

        if command == "path" and len(args) >= 2:
            return tool_find_path(server, args[0], args[1])

        if command == "dead":
            return tool_find_dead_code(server)

        if command == "cycles":
            return tool_find_cycles(server)

        if command == "file" and len(args) >= 1:
            return tool_get_file_structure(server, args[0])

        if command == "summary":
            return tool_get_architecture(server)

        if command == "search" and len(args) >= 1:
            return tool_search(server, args[0])

        # Commands that parse_query returns but we handle via existing tools
        if command == "entity" and len(args) >= 1:
            return tool_find_symbol(server, args[0])

        if command == "exports" and len(args) >= 1:
            return tool_get_exports(server, args[0])

        if command == "visualize" and len(args) >= 1:
            # Delegate to the visualize_deps tool
            from streamrag.mcp_tools.visualization import tool_visualize_deps
            return tool_visualize_deps(server, args[0])

        if command == "visualize":
            return tool_get_architecture(server)

        # Unrecognized command with args — try scope_task as fallback
        if args:
            return tool_scope_task(server, " ".join(args))

        return _build_help_text(server)

    except Exception as exc:
        logger.debug("ask_graph dispatch error", exc_info=True)
        return f"Error processing query: {exc}"


def _keyword_fallback(
    server: "StreamRAGMCPServer",
    question: str,
) -> str:
    """Try code-token extraction + entity search + scope_task as fallback."""
    from streamrag.mcp_tools.overview import extract_keywords, tool_scope_task
    from streamrag.mcp_tools.navigation import tool_search
    from streamrag.smart_query import _extract_code_tokens

    # 1. Try code-like tokens first (preserves camelCase, qualified names)
    code_tokens = _extract_code_tokens(question)
    for token in code_tokens[:3]:
        result = tool_search(server, token)
        if "No entities matching" not in result and "No matches for" not in result:
            return f'Interpreted as search for: {token}\n\n{result}'

    # 2. Try keyword extraction (splits camelCase/snake_case into parts)
    keywords = extract_keywords(question)
    for kw in keywords:
        if len(kw) >= 3 and kw not in code_tokens:
            result = tool_search(server, kw)
            if "No entities matching" not in result and "No matches for" not in result:
                return f'Interpreted as search for: {kw}\n\n{result}'

    # 3. Fall back to scope_task for file-level matching
    if keywords:
        task_str = " ".join(keywords)
        result = tool_scope_task(server, task_str)
        if "no relevant files found" not in result:
            return f'Interpreted as scope query for: {task_str}\n\n{result}'

    return _build_help_text(server)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(mcp, server: "StreamRAGMCPServer") -> None:
    """Register the ask_graph tool on the MCP app."""

    @mcp.tool()
    def ask_graph(question: str) -> str:
        """Ask a natural language question about code structure. Use when unsure which graph tool to call."""
        try:
            return tool_ask_graph(server, question)
        except Exception as exc:
            return f"Error in ask_graph: {exc}"
