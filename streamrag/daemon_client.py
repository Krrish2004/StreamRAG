"""Synchronous client for the StreamRAG daemon.

Used by hook scripts to send requests to the persistent daemon instead of
loading the graph from disk on every invocation.
"""

import json
import logging
import os
import socket
import subprocess
import sys
import time
from typing import Optional

from streamrag.daemon import get_socket_path, get_pid_path

logger = logging.getLogger(__name__)


def _is_process_alive(pid: int) -> bool:
    """Check if a process with the given PID is running."""
    try:
        os.kill(pid, 0)
        return True
    except (OSError, ProcessLookupError):
        return False


START_WAIT_SECONDS = 15.0  # Loading a large saved graph takes a few seconds


def is_socket_live(sock_path: str, timeout: float = 0.5) -> bool:
    """Check that something is accepting connections on a Unix socket."""
    try:
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(timeout)
            sock.connect(sock_path)
        return True
    except OSError:
        return False


def _is_daemon_alive(project_path: str) -> bool:
    """Check if the daemon is running: only an accepting socket counts.

    Leftover files are the daemon's to clean, under its lock. A client that
    removed them could orphan a daemon that is still starting up.
    """
    return is_socket_live(get_socket_path(project_path))


def _daemon_python() -> str:
    """Prefer the managed environment, which has the optional AST parsers."""
    managed = os.path.expanduser("~/.claude/streamrag/venv/bin/python")
    return managed if os.access(managed, os.X_OK) else sys.executable


def _start_daemon(project_path: str) -> bool:
    """Start the daemon as a detached subprocess and wait for its socket."""
    if os.environ.get("STREAMRAG_DISABLE_DAEMON"):
        return False

    # Run the copy this client belongs to. CLAUDE_PLUGIN_ROOT is not trusted:
    # it can name another plugin when that plugin's hook is the caller.
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    inherited = [p for p in os.environ.get("PYTHONPATH", "").split(os.pathsep) if p and p != root]
    env = {**os.environ, "PYTHONPATH": os.pathsep.join([root, *inherited])}
    log_path = get_socket_path(project_path).removesuffix(".sock") + ".log"

    try:
        with open(log_path, "w", encoding="utf-8") as log:
            process = subprocess.Popen(
                [_daemon_python(), "-m", "streamrag.daemon", "--project-path", project_path],
                cwd=root,
                env=env,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=log,
                stderr=log,
            )
    except Exception as e:
        logger.warning("Failed to start daemon: %s", e)
        return False

    # Wait for socket to appear
    sock_path = get_socket_path(project_path)
    deadline = time.time() + START_WAIT_SECONDS
    while time.time() < deadline:
        exited = process.poll() is not None
        if is_socket_live(sock_path):
            return True
        if exited:  # It failed; one that found another daemon leaves that socket live
            return False
        time.sleep(0.02)
    return False


def ensure_daemon(project_path: str) -> bool:
    """Ensure the daemon is running. Start it if not. Returns True if alive."""
    if _is_daemon_alive(project_path):
        return True

    return _start_daemon(project_path)


def send_request(
    project_path: str,
    request: dict,
    timeout: float = 2.0,
    connect_timeout: float = 0.5,
) -> Optional[dict]:
    """Send a JSON request to the daemon and return the response.

    Returns None if the daemon is unreachable or times out.
    """
    sock_path = get_socket_path(project_path)
    if not os.path.exists(sock_path):
        return None

    try:
        sock = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    except OSError:
        return None

    try:
        sock.settimeout(connect_timeout)
        sock.connect(sock_path)

        # Send request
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
    except (socket.error, socket.timeout, json.JSONDecodeError, ConnectionRefusedError, OSError):
        return None
    finally:
        sock.close()


def start_session(project_path: str, timeout: float = 2.0) -> Optional[dict]:
    """Start an AI session via the daemon. Returns {session_id, base_version} or None."""
    return send_request(project_path, {"cmd": "start_session"}, timeout=timeout)


def complete_session(
    project_path: str,
    session_id: str,
    proposed_changes: Optional[list] = None,
    timeout: float = 2.0,
) -> Optional[dict]:
    """Complete an AI session. Returns {status, drift, can_apply, conflicts} or None."""
    req = {"cmd": "complete_session", "session_id": session_id}
    if proposed_changes:
        req["proposed_changes"] = proposed_changes
    return send_request(project_path, req, timeout=timeout)
