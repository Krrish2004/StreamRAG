"""ParserDaemonManager: lifecycle management for native parser daemon processes.

Manages starting, stopping, health-checking, and cleanup of parser daemon
subprocesses that communicate over Unix domain sockets.
"""

import logging
import os
import subprocess
import time
from typing import Dict, Optional

from streamrag.parsers.bridge import NativeParserBridge

logger = logging.getLogger(__name__)


class ParserDaemonManager:
    """Manages lifecycle of native parser daemon processes."""

    # Daemon commands per language.
    # Each command list is extended with the socket path at launch time.
    DAEMON_COMMANDS: Dict[str, list] = {
        "typescript": ["node", "parsers/typescript/dist/server.js", "--socket"],
        "rust": ["parsers/rust/target/release/streamrag-parser", "--socket"],
        "java": ["java", "-jar", "parsers/java/target/parser.jar", "--socket"],
    }

    def __init__(self, project_root: str, socket_dir: Optional[str] = None) -> None:
        """Initialize manager.

        Args:
            project_root: Path to StreamRAG project root (where parsers/ dir lives).
            socket_dir: Override for socket/PID directory. Defaults to
                ``~/.claude/streamrag/parsers``.
        """
        self._project_root = project_root
        self._processes: Dict[str, subprocess.Popen] = {}
        self._socket_dir = socket_dir or self._default_socket_dir()
        os.makedirs(self._socket_dir, exist_ok=True)

    @staticmethod
    def _default_socket_dir() -> str:
        return os.path.expanduser("~/.claude/streamrag/parsers")

    # -- Path helpers ----------------------------------------------------------

    def socket_path(self, language: str) -> str:
        """Get socket path for a language daemon."""
        return os.path.join(self._socket_dir, f"{language}.sock")

    def pid_path(self, language: str) -> str:
        """Get PID file path for a language daemon."""
        return os.path.join(self._socket_dir, f"{language}.pid")

    # -- Lifecycle -------------------------------------------------------------

    def start(self, language: str) -> bool:
        """Start a parser daemon.

        Returns True if the daemon was started successfully and its socket
        appeared within the timeout window.
        """
        if language not in self.DAEMON_COMMANDS:
            return False

        sock = self.socket_path(language)

        # Clean up stale socket
        if os.path.exists(sock):
            os.unlink(sock)

        # Build command with socket path appended
        cmd = list(self.DAEMON_COMMANDS[language]) + [sock]

        # Resolve relative binary paths against project root
        if not os.path.isabs(cmd[0]):
            cmd[0] = os.path.join(self._project_root, cmd[0])

        try:
            proc = subprocess.Popen(
                cmd,
                cwd=self._project_root,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._processes[language] = proc

            # Write PID file
            with open(self.pid_path(language), "w") as f:
                f.write(str(proc.pid))

            # Wait for socket to appear (up to 10 seconds)
            for _ in range(100):
                if os.path.exists(sock):
                    return True
                time.sleep(0.1)

            # Timeout — kill process and clean up
            logger.warning(
                "Daemon %s did not create socket within timeout, killing pid %d",
                language,
                proc.pid,
            )
            proc.kill()
            proc.wait()
            self._processes.pop(language, None)
            try:
                os.unlink(self.pid_path(language))
            except OSError:
                pass
            return False
        except Exception as exc:
            logger.debug("Failed to start daemon for %s: %s", language, exc)
            return False

    def stop(self, language: str) -> None:
        """Stop a parser daemon.

        Attempts a graceful shutdown via the socket, then terminates the
        process, and finally cleans up socket/PID files.
        """
        from streamrag.parsers.wrapper import _run_async

        # Try graceful shutdown via bridge
        sock = self.socket_path(language)
        if os.path.exists(sock):
            try:
                bridge = NativeParserBridge(sock, timeout=2.0)
                _run_async(bridge.shutdown())
            except Exception:
                logger.debug("Graceful shutdown failed for %s", language)

        # Kill process if we have a reference
        proc = self._processes.pop(language, None)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()

        # Clean up files
        for path in (self.socket_path(language), self.pid_path(language)):
            try:
                os.unlink(path)
            except OSError:
                pass

    def ensure_running(self, language: str) -> bool:
        """Ensure a daemon is running.

        If a socket already exists, pings the daemon. If the ping succeeds
        returns True; otherwise cleans up and (re-)starts the daemon.
        """
        from streamrag.parsers.wrapper import _run_async

        sock = self.socket_path(language)
        if os.path.exists(sock):
            try:
                bridge = NativeParserBridge(sock, timeout=2.0)
                if _run_async(bridge.ping()):
                    return True
            except Exception:
                pass
            # Ping failed — clean up before restarting
            self.stop(language)
        return self.start(language)

    def stop_all(self) -> None:
        """Stop all running daemons and shut down the wrapper executor."""
        for lang in list(self._processes.keys()):
            self.stop(lang)

        # Also shut down the wrapper executor
        from streamrag.parsers.wrapper import shutdown_executor

        shutdown_executor()

    def is_running(self, language: str) -> bool:
        """Check if a daemon process is currently running."""
        proc = self._processes.get(language)
        if proc and proc.poll() is None:
            return True
        return False
