"""Session change tracking MCP tool.

Tracks what files changed during the current session and provides
a concise summary for PR descriptions or impact review.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any, Dict, List

if TYPE_CHECKING:
    from streamrag.mcp_server import StreamRAGMCPServer

logger = logging.getLogger("streamrag.mcp_tools.tracking")


def _get_session_changes(server: "StreamRAGMCPServer") -> List[Dict[str, Any]]:
    """Retrieve session changes from the server.

    Tries the daemon first (it tracks all file changes processed this session),
    then falls back to the local attribute.

    Each entry is a dict with:
        file: str — relative file path
        ops: int — number of operations (fns added/removed/modified)
        type: "added" | "modified" | "deleted"

    Returns an empty list if no changes have been tracked.
    """
    # Try daemon for live session data
    daemon_result = server._query_daemon({"cmd": "get_session_changes"})
    if daemon_result and isinstance(daemon_result.get("changes"), list):
        return daemon_result["changes"]

    return getattr(server, "_session_changes", [])


def _format_change(change: Dict[str, Any]) -> str:
    """Format a single change entry for display."""
    file_path = change.get("file", "unknown")
    change_type = change.get("type", "modified")
    ops = change.get("ops", 0)

    type_label = change_type.capitalize()

    if ops > 0:
        return f"  {type_label}: {file_path} ({ops} ops)"
    else:
        return f"  {type_label}: {file_path}"


def tool_session_changes(server: "StreamRAGMCPServer") -> str:
    """Show what files changed this session.

    Returns a formatted summary of all file changes tracked
    during the current server session.
    """
    changes = _get_session_changes(server)

    if not changes:
        return "No changes tracked this session"

    lines = [f"Session changes ({len(changes)} files):"]
    for change in changes:
        lines.append(_format_change(change))

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Registration
# ---------------------------------------------------------------------------


def register(mcp, server: "StreamRAGMCPServer") -> None:
    """Register the session_changes tool on the MCP app."""

    @mcp.tool()
    def session_changes() -> str:
        """Show what files changed this session with entity-level diffs. Use for PR summaries or impact review."""
        try:
            return tool_session_changes(server)
        except Exception as exc:
            return f"Error in session_changes: {exc}"
