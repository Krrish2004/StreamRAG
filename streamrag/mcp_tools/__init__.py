"""StreamRAG MCP tool registration.

This package contains all MCP tool definitions for the StreamRAG server.
Tools are registered via ``register_all_tools()`` which is called by
``create_mcp_app()`` in ``streamrag.mcp_server``.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from mcp.server.fastmcp import FastMCP
    from streamrag.mcp_server import StreamRAGMCPServer

logger = logging.getLogger("streamrag.mcp_tools")


def register_all_tools(mcp: "FastMCP", server: "StreamRAGMCPServer") -> None:
    """Register all StreamRAG MCP tools on the given FastMCP app.

    This is the single entry point called by ``create_mcp_app()``.
    Individual tool modules will be imported and registered here as
    they are implemented.

    Args:
        mcp: The FastMCP application instance.
        server: The StreamRAGMCPServer providing graph access.
    """
    # Navigation tools (find_symbol, get_callers, get_callees, get_file_deps, get_file_rdeps)
    from streamrag.mcp_tools.navigation import register as register_navigation

    register_navigation(mcp, server)
    logger.debug("register_all_tools: navigation tools registered")

    # Analysis tools (analyze_impact, find_path, find_dead_code, find_cycles)
    from streamrag.mcp_tools.analysis import register as register_analysis

    register_analysis(mcp, server)
    logger.debug("register_all_tools: analysis tools registered")

    # Overview tools (get_file_structure, get_architecture, scope_task)
    from streamrag.mcp_tools.overview import register as register_overview

    register_overview(mcp, server)
    logger.debug("register_all_tools: overview tools registered")

    # Smart tools (ask_graph)
    from streamrag.mcp_tools.smart import register as register_smart

    register_smart(mcp, server)
    logger.debug("register_all_tools: smart tools registered")

    # Tracking tools (session_changes)
    from streamrag.mcp_tools.tracking import register as register_tracking

    register_tracking(mcp, server)
    logger.debug("register_all_tools: tracking tools registered")

    # Visualization tools (visualize_deps)
    from streamrag.mcp_tools.visualization import register as register_visualization

    register_visualization(mcp, server)
    logger.debug("register_all_tools: visualization tools registered")
