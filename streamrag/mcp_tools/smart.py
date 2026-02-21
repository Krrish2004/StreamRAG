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

# Available commands listed in the fallback help message
_HELP_TEXT = (
    "I couldn't understand that question. Try:\n"
    '  "who calls <name>"          - find callers of a function/class\n'
    '  "what does <name> call"     - find callees\n'
    '  "dependencies of <file>"    - file-level forward deps\n'
    '  "what depends on <file>"    - file-level reverse deps\n'
    '  "impact of <file>"          - blast radius analysis\n'
    '  "path from <a> to <b>"      - shortest dependency path\n'
    '  "find dead code"            - unreachable functions\n'
    '  "find cycles"               - circular dependencies\n'
    '  "show <file>"               - file structure\n'
    '  "summary"                   - architecture overview\n'
    '  "search <pattern>"          - find symbols by name\n'
)


def tool_ask_graph(
    server: "StreamRAGMCPServer",
    question: str,
) -> str:
    """Route a natural language question to the right graph tool.

    1. Try ``smart_query.parse_query(question)`` for pattern matching
    2. If no match, fall back to keyword extraction + scope_task
    3. If all else fails, return helpful usage guidance
    """
    try:
        from streamrag.smart_query import parse_query
        parsed = parse_query(question)
    except Exception:
        parsed = None

    if parsed is not None:
        command, args = parsed
        return _dispatch(server, command, args)

    # Fallback: try keyword extraction + scope_task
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
    )
    from streamrag.mcp_tools.analysis import (
        tool_analyze_impact,
        tool_find_cycles,
        tool_find_dead_code,
        tool_find_path,
    )
    from streamrag.mcp_tools.overview import (
        tool_get_architecture,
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
            return tool_find_symbol(server, args[0])

        # Commands that parse_query returns but we handle via existing tools
        if command == "entity" and len(args) >= 1:
            return tool_find_symbol(server, args[0])

        if command == "exports" and len(args) >= 1:
            return tool_get_file_structure(server, args[0])

        if command == "visualize" and len(args) >= 1:
            # Delegate to the visualize_deps tool
            from streamrag.mcp_tools.visualization import tool_visualize_deps
            return tool_visualize_deps(server, args[0])

        if command == "visualize":
            return tool_get_architecture(server)

        # Unrecognized command with args — try scope_task as fallback
        if args:
            return tool_scope_task(server, " ".join(args))

        return _HELP_TEXT

    except Exception as exc:
        logger.debug("ask_graph dispatch error", exc_info=True)
        return f"Error processing query: {exc}"


def _keyword_fallback(
    server: "StreamRAGMCPServer",
    question: str,
) -> str:
    """Try keyword extraction + scope_task as a last resort."""
    from streamrag.mcp_tools.overview import extract_keywords, tool_scope_task

    keywords = extract_keywords(question)
    if keywords:
        task_str = " ".join(keywords)
        result = tool_scope_task(server, task_str)
        # If scope_task found something, return it with context
        if "no relevant files found" not in result:
            return f'Interpreted as scope query for: {task_str}\n\n{result}'

    return _HELP_TEXT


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
