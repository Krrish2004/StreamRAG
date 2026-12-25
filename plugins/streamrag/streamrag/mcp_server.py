"""StreamRAG MCP Server: bridges Claude Code to the StreamRAG graph engine.

Uses the existing daemon for fast queries and falls back to direct graph
loading from persisted state files when the daemon is unavailable.

IMPORTANT: Never print to stdout — it is reserved for the MCP JSON-RPC
protocol. All logging goes to stderr.
"""

import argparse
import hashlib
import json
import logging
import os
import socket
import sys
import threading
from typing import Optional

# Configure logging to stderr only (stdout is for JSON-RPC)
logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(name)s] %(levelname)s: %(message)s",
    stream=sys.stderr,
)
logger = logging.getLogger("streamrag.mcp_server")


class StreamRAGMCPServer:
    """Core server class managing daemon communication and graph access.

    The server tries the daemon first for speed, falling back to loading
    the graph directly from the persisted state file on disk.
    """

    def __init__(self, project_path: str) -> None:
        self.project_path: str = os.path.abspath(project_path)
        self._bridge = None  # Lazy-initialized DeltaGraphBridge
        self._session_changes: list = []  # Populated by file change processing

    def _get_socket_path(self) -> str:
        """Get the Unix domain socket path for the project's daemon."""
        state_dir = os.path.expanduser("~/.claude/streamrag")
        project_hash = hashlib.sha256(
            self.project_path.encode()
        ).hexdigest()[:12]
        return os.path.join(state_dir, f"daemon_{project_hash}.sock")

    def _get_state_path(self) -> str:
        """Get the persisted graph state file path for this project."""
        state_dir = os.path.expanduser("~/.claude/streamrag")
        project_hash = hashlib.sha256(
            self.project_path.encode()
        ).hexdigest()[:12]
        return os.path.join(state_dir, f"graph_{project_hash}.json")

    def _query_daemon(
        self, request: dict, timeout: float = 2.0
    ) -> Optional[dict]:
        """Send a request to the daemon via Unix socket.

        Returns the parsed JSON response, or None if the daemon is
        unreachable, times out, or returns invalid data.
        """
        sock_path = self._get_socket_path()
        if not os.path.exists(sock_path):
            return None

        try:
            sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        except OSError:
            return None

        try:
            sock.settimeout(0.5)  # connect timeout
            sock.connect(sock_path)

            # Send newline-delimited JSON
            data = json.dumps(request).encode() + b"\n"
            sock.sendall(data)

            # Read response
            sock.settimeout(timeout)
            buf = b""
            while b"\n" not in buf:
                chunk = sock.recv(65536)
                if not chunk:
                    break
                buf += chunk

            if not buf:
                return None

            line = buf.split(b"\n", 1)[0]
            return json.loads(line.decode("utf-8"))
        except (
            socket.error,
            socket.timeout,
            json.JSONDecodeError,
            ConnectionRefusedError,
            OSError,
        ):
            return None
        finally:
            sock.close()

    def _get_bridge(self):
        """Lazy-create and cache a DeltaGraphBridge instance.

        Returns the cached bridge if already created. Otherwise creates
        a new empty bridge. Does NOT load graph data — use
        _ensure_graph_loaded() for that.
        """
        if self._bridge is None:
            from streamrag.bridge import DeltaGraphBridge

            self._bridge = DeltaGraphBridge()
        return self._bridge

    def _ensure_graph_loaded(self):
        """Return the current graph, preferring the daemon's live snapshot.

        A persisted snapshot is only a fallback; the daemon can have edits
        that have not reached disk yet. Track revision numbers so unchanged
        graphs do not cross the socket or get deserialized repeatedly.
        """
        if not getattr(self, "_daemon_start_attempted", False):
            self._daemon_start_attempted = True
            try:
                from streamrag.daemon_client import ensure_daemon
                ensure_daemon(self.project_path)
            except Exception as exc:
                logger.debug("Daemon auto-start unavailable: %s", exc)

        ping = self._query_daemon({"cmd": "ping"}, timeout=3.0)
        if ping and ping.get("alive") and "revision" in ping:
            revision = (ping.get("instance"), ping["revision"])
            if self._bridge is not None and getattr(self, "_live_revision", None) == revision:
                return self._bridge
            snapshot = self._query_daemon({"cmd": "get_graph_snapshot"}, timeout=15.0)
            if snapshot and "graph" in snapshot:
                try:
                    from streamrag.storage.memory import deserialize_graph
                    self._bridge = deserialize_graph(snapshot["graph"])
                    self._live_revision = (ping.get("instance"), snapshot["revision"])
                    return self._bridge
                except (ValueError, KeyError, TypeError) as exc:
                    logger.warning("Invalid daemon graph snapshot: %s", exc)

        # The daemon may have restarted or disappeared. Do not serve an
        # unverified in-memory snapshot indefinitely.
        self._live_revision = None
        state_path = self._get_state_path()
        try:
            stat = os.stat(state_path)
        except OSError:
            return self._get_bridge()

        file_stamp = (stat.st_mtime_ns, stat.st_size)
        if self._bridge is not None and getattr(self, "_file_stamp", None) == file_stamp:
            return self._bridge
        try:
            from streamrag.storage.memory import load_project_state
            loaded = load_project_state(self.project_path)
            if loaded is not None:
                self._bridge = loaded
                self._file_stamp = file_stamp
        except Exception as exc:
            logger.warning("Failed to load graph state: %s", exc, exc_info=True)
        return self._get_bridge()


def _start_parser_daemons(plugin_root: str) -> None:
    """Start native parser daemons in a background thread.

    Daemons are started with ``start_new_session=True`` so they persist
    independently of the MCP server process.  On subsequent startups
    ``ensure_running`` simply pings the existing daemon and returns
    immediately.
    """

    def _start() -> None:
        try:
            from streamrag.parsers.manager import ParserDaemonManager

            manager = ParserDaemonManager(project_root=plugin_root)
            for lang in ("typescript", "rust", "java"):
                try:
                    ok = manager.ensure_running(lang)
                    logger.info(
                        "Parser daemon %s: %s",
                        lang,
                        "running" if ok else "failed to start",
                    )
                except Exception as exc:
                    logger.info("Parser daemon %s not available: %s", lang, exc)
        except Exception as exc:
            logger.info("Parser daemons unavailable: %s", exc)

    thread = threading.Thread(
        target=_start, daemon=True, name="parser-daemon-starter"
    )
    thread.start()


def create_mcp_app(project_path: str):
    """Create and configure the FastMCP application.

    Args:
        project_path: Absolute path to the project root.

    Returns:
        A FastMCP app instance ready to run.

    Raises:
        ImportError: If the ``mcp`` package is not installed.
    """
    try:
        from mcp.server.fastmcp import FastMCP
    except ImportError:
        logger.error(
            "The 'mcp' package is not installed. "
            "Install it with: pip install mcp"
        )
        raise

    mcp = FastMCP(
        "StreamRAG",
        instructions=(
            "StreamRAG provides code graph tools for structural code understanding. "
            "Use these tools for relationship queries (callers, deps, impact) instead of grep. "
            "Use scope_task before starting multi-file tasks."
        ),
    )

    server = StreamRAGMCPServer(project_path)

    # Start native parser daemons in background (non-blocking)
    plugin_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    _start_parser_daemons(plugin_root)

    # Register all MCP tools
    from streamrag.mcp_tools import register_all_tools

    register_all_tools(mcp, server)

    return mcp


def main() -> None:
    """Entry point for running the MCP server via stdio transport.

    Usage::

        python -m streamrag.mcp_server --project-path /path/to/project
    """
    parser = argparse.ArgumentParser(
        description="StreamRAG MCP Server",
    )
    parser.add_argument(
        "--project-path",
        default=os.getcwd(),
        help="Path to the project root (default: current directory)",
    )
    args = parser.parse_args()

    logger.info("Starting StreamRAG MCP server for: %s", args.project_path)

    app = create_mcp_app(args.project_path)
    app.run(transport="stdio")


if __name__ == "__main__":
    main()
