"""ParserDaemonManager: lifecycle management for native parser daemon processes.

Manages starting, stopping, health-checking, and cleanup of parser daemon
subprocesses that communicate over Unix domain sockets.
"""

import asyncio
import logging
import os
import signal
import subprocess
import threading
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
        self._lock = threading.Lock()
        os.makedirs(self._socket_dir, exist_ok=True)

    @staticmethod
    def _default_socket_dir() -> str:
        """Return default directory for parser daemon sockets.

        Returns:
            Path to ~/.claude/streamrag/parsers
        """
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

        # Resolve relative binary paths against project root, but leave
        # bare command names (no path separator) for PATH lookup.
        if not os.path.isabs(cmd[0]) and os.sep in cmd[0]:
            cmd[0] = os.path.join(self._project_root, cmd[0])

        try:
            env = os.environ.copy()
            # Rust parser daemon links dynamically to libclang.  Help the
            # dynamic linker find it on macOS.
            if language == "rust":
                libclang_dirs = [
                    "/opt/homebrew/opt/llvm/lib",
                    "/opt/homebrew/opt/llvm@20/lib",
                    "/Library/Developer/CommandLineTools/usr/lib",
                ]
                extra = ":".join(d for d in libclang_dirs if os.path.isdir(d))
                if extra:
                    existing = env.get("DYLD_LIBRARY_PATH", "")
                    env["DYLD_LIBRARY_PATH"] = f"{extra}:{existing}" if existing else extra

            proc = subprocess.Popen(
                cmd,
                cwd=self._project_root,
                env=env,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                start_new_session=True,
            )
            self._processes[language] = proc

            # Write PID file
            with open(self.pid_path(language), "w", encoding="utf-8") as f:
                f.write(str(proc.pid))

            # Wait for socket to appear (up to 10 seconds)
            for _ in range(100):
                if os.path.exists(sock):
                    return True
                if proc.poll() is not None:
                    logger.warning("Daemon %s exited early with code %d", language, proc.returncode)
                    break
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
            logger.warning("Failed to start daemon for %s: %s", language, exc)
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
            except (OSError, ConnectionError, asyncio.TimeoutError, RuntimeError) as exc:
                logger.debug("Graceful shutdown failed for %s: %s", language, exc)

        # Kill process if we have a reference
        proc = self._processes.pop(language, None)
        if proc and proc.poll() is None:
            proc.terminate()
            try:
                proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
        elif proc is None:
            # No in-memory process reference; try PID file to kill orphaned daemon
            pid_file = self.pid_path(language)
            if os.path.exists(pid_file):
                try:
                    with open(pid_file, "r", encoding="utf-8") as f:
                        old_pid = int(f.read().strip())
                    os.kill(old_pid, signal.SIGTERM)
                except (ValueError, ProcessLookupError, PermissionError):
                    pass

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

        with self._lock:
            sock = self.socket_path(language)
            if os.path.exists(sock):
                try:
                    bridge = NativeParserBridge(sock, timeout=2.0)
                    if _run_async(bridge.ping()):
                        return True
                except Exception as exc:
                    logger.debug("Ping failed for %s: %s", language, exc)
                # Ping failed — clean up before restarting
                self.stop(language)
            return self.start(language)

    def stop_all(self) -> None:
        """Stop all running daemons and shut down the wrapper executor."""
        # Snapshot tracked languages before stop() mutates _processes
        stopped = set(self._processes.keys())
        for lang in list(stopped):
            self.stop(lang)

        # Also stop daemons we discovered but didn't start (orphaned)
        for lang in self.DAEMON_COMMANDS:
            if lang not in stopped:
                try:
                    self.stop(lang)
                except Exception as exc:
                    logger.debug("Failed to stop orphaned %s daemon: %s", lang, exc)

        # Also shut down the wrapper executor
        from streamrag.parsers.wrapper import shutdown_executor

        shutdown_executor()

    def is_running(self, language: str) -> bool:
        """Check if a daemon process is currently running."""
        proc = self._processes.get(language)
        if proc and proc.poll() is None:
            return True
        return False
