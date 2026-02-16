"""Tests for ParserDaemonManager lifecycle management."""

import asyncio
import os
import signal
import subprocess
import tempfile
from unittest.mock import AsyncMock, MagicMock, patch, PropertyMock

import pytest

from streamrag.parsers.manager import ParserDaemonManager


def _fake_run_async_ok(coro, timeout=10.0):
    """Stub for _run_async that properly closes coroutines to avoid warnings."""
    if hasattr(coro, "close"):
        coro.close()
    return True


@pytest.fixture
def tmp_project(tmp_path):
    """Provide a temporary project root directory."""
    return str(tmp_path / "project")


@pytest.fixture
def tmp_socket_dir(tmp_path):
    """Provide a temporary socket directory instead of ~/.claude/streamrag/parsers."""
    d = str(tmp_path / "sockets")
    os.makedirs(d, exist_ok=True)
    return d


@pytest.fixture
def manager(tmp_project, tmp_socket_dir):
    """Create a ParserDaemonManager with patched socket directory."""
    with patch.object(ParserDaemonManager, "_default_socket_dir", return_value=tmp_socket_dir):
        mgr = ParserDaemonManager(tmp_project)
        mgr._socket_dir = tmp_socket_dir
        yield mgr


# ── Path generation ─────────────────────────────────────────────────────────


def test_socket_path(manager, tmp_socket_dir):
    """socket_path() returns <socket_dir>/<language>.sock."""
    assert manager.socket_path("typescript") == os.path.join(tmp_socket_dir, "typescript.sock")
    assert manager.socket_path("rust") == os.path.join(tmp_socket_dir, "rust.sock")


def test_pid_path(manager, tmp_socket_dir):
    """pid_path() returns <socket_dir>/<language>.pid."""
    assert manager.pid_path("typescript") == os.path.join(tmp_socket_dir, "typescript.pid")
    assert manager.pid_path("java") == os.path.join(tmp_socket_dir, "java.pid")


# ── DAEMON_COMMANDS ─────────────────────────────────────────────────────────


def test_daemon_commands():
    """DAEMON_COMMANDS has entries for typescript, rust, and java."""
    cmds = ParserDaemonManager.DAEMON_COMMANDS
    assert "typescript" in cmds
    assert "rust" in cmds
    assert "java" in cmds
    # Each command should be a non-empty list
    for lang, cmd in cmds.items():
        assert isinstance(cmd, list) and len(cmd) > 0, f"Bad command for {lang}"


# ── socket directory creation ───────────────────────────────────────────────


def test_socket_dir_created_with_custom_dir(tmp_path):
    """Verify that __init__ creates the socket directory when it doesn't exist."""
    sock_dir = str(tmp_path / "nonexistent" / "parsers")
    assert not os.path.exists(sock_dir)
    project = str(tmp_path / "project")
    mgr = ParserDaemonManager(project, socket_dir=sock_dir)
    assert os.path.isdir(sock_dir)


# ── start() ─────────────────────────────────────────────────────────────────


def test_start_unknown_language(manager):
    """start() returns False for a language not in DAEMON_COMMANDS."""
    assert manager.start("cobol") is False
    assert manager.start("") is False


def test_start_cleans_stale_socket(manager, tmp_socket_dir):
    """start() removes a stale socket file before launching."""
    sock = manager.socket_path("typescript")
    # Create a stale socket file
    with open(sock, "w") as f:
        f.write("stale")
    assert os.path.exists(sock)

    # Popen will fail since the binary doesn't exist
    with patch("subprocess.Popen", side_effect=FileNotFoundError("no binary")):
        result = manager.start("typescript")
    assert result is False
    # Stale socket should have been cleaned up before the Popen attempt
    # (it was unlinked, then Popen failed, so it shouldn't be recreated)
    assert not os.path.exists(sock)


def test_start_success(manager, tmp_socket_dir):
    """start() returns True when subprocess starts and socket appears."""
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.pid = 12345
    mock_proc.poll.return_value = None

    sock = manager.socket_path("typescript")

    def create_sock_file(*args, **kwargs):
        """Simulate daemon creating the socket file."""
        with open(sock, "w") as f:
            f.write("")
        return mock_proc

    with patch("subprocess.Popen", side_effect=create_sock_file):
        result = manager.start("typescript")

    assert result is True
    assert manager._processes["typescript"] is mock_proc
    # PID file should exist
    pid_file = manager.pid_path("typescript")
    assert os.path.exists(pid_file)
    with open(pid_file) as f:
        assert f.read() == "12345"


def test_start_timeout_kills_process(manager, tmp_socket_dir):
    """start() kills the process if the socket never appears (timeout)."""
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.pid = 99999
    mock_proc.poll.return_value = None

    with patch("subprocess.Popen", return_value=mock_proc), \
         patch("time.sleep"):  # Skip actual sleeping
        result = manager.start("typescript")

    assert result is False
    mock_proc.kill.assert_called_once()


def test_start_resolves_relative_command(manager):
    """start() resolves relative binary paths against project_root."""
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.pid = 100

    captured_cmd = []

    def capture_popen(cmd, **kwargs):
        captured_cmd.extend(cmd)
        raise FileNotFoundError("expected")

    with patch("subprocess.Popen", side_effect=capture_popen):
        manager.start("rust")

    # The rust command starts with "parsers/rust/..." which is relative
    # It should be joined with project_root
    assert captured_cmd[0].startswith(manager._project_root)


# ── stop() ──────────────────────────────────────────────────────────────────


def test_stop_nonexistent(manager):
    """stop() doesn't crash when stopping a non-running daemon."""
    # Should complete without raising
    manager.stop("typescript")
    manager.stop("nonexistent_language")


def test_stop_terminates_process(manager, tmp_socket_dir):
    """stop() terminates a tracked process and cleans up files."""
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.poll.return_value = None  # Process is running
    mock_proc.wait.return_value = 0
    manager._processes["typescript"] = mock_proc

    # Create socket and PID files
    sock = manager.socket_path("typescript")
    pid = manager.pid_path("typescript")
    with open(sock, "w") as f:
        f.write("")
    with open(pid, "w") as f:
        f.write("12345")

    with patch("streamrag.parsers.manager.NativeParserBridge") as MockBridge:
        mock_bridge = MagicMock()
        mock_bridge.shutdown = AsyncMock(return_value=True)
        MockBridge.return_value = mock_bridge
        with patch("streamrag.parsers.wrapper._run_async", side_effect=_fake_run_async_ok):
            manager.stop("typescript")

    mock_proc.terminate.assert_called_once()
    assert "typescript" not in manager._processes
    assert not os.path.exists(sock)
    assert not os.path.exists(pid)


def test_stop_kills_on_timeout(manager, tmp_socket_dir):
    """stop() force-kills if terminate doesn't work within timeout."""
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.poll.return_value = None
    mock_proc.wait.side_effect = subprocess.TimeoutExpired(cmd="test", timeout=5)
    manager._processes["typescript"] = mock_proc

    with patch("streamrag.parsers.manager.NativeParserBridge") as MockBridge, \
         patch("streamrag.parsers.wrapper._run_async", side_effect=_fake_run_async_ok):
        mock_bridge = MagicMock()
        mock_bridge.shutdown = AsyncMock()
        MockBridge.return_value = mock_bridge
        manager.stop("typescript")

    mock_proc.terminate.assert_called_once()
    mock_proc.kill.assert_called_once()


# ── stop_all() ──────────────────────────────────────────────────────────────


def test_stop_all_empty(manager):
    """stop_all() doesn't crash with no running daemons."""
    with patch("streamrag.parsers.wrapper.shutdown_executor") as mock_shutdown:
        manager.stop_all()
    mock_shutdown.assert_called_once()


def test_stop_all_stops_each_language(manager, tmp_socket_dir):
    """stop_all() stops every tracked daemon and calls shutdown_executor."""
    for lang in ("typescript", "rust"):
        mock_proc = MagicMock(spec=subprocess.Popen)
        mock_proc.poll.return_value = None
        mock_proc.wait.return_value = 0
        manager._processes[lang] = mock_proc

    with patch("streamrag.parsers.wrapper.shutdown_executor") as mock_shutdown, \
         patch("streamrag.parsers.manager.NativeParserBridge"):
        manager.stop_all()

    assert len(manager._processes) == 0
    mock_shutdown.assert_called_once()


# ── is_running() ────────────────────────────────────────────────────────────


def test_is_running_not_started(manager):
    """is_running() returns False when nothing started."""
    assert manager.is_running("typescript") is False
    assert manager.is_running("rust") is False
    assert manager.is_running("nonexistent") is False


def test_is_running_true(manager):
    """is_running() returns True when process is still alive."""
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.poll.return_value = None  # Still running
    manager._processes["rust"] = mock_proc
    assert manager.is_running("rust") is True


def test_is_running_false_after_exit(manager):
    """is_running() returns False when process has exited."""
    mock_proc = MagicMock(spec=subprocess.Popen)
    mock_proc.poll.return_value = 1  # Exited
    manager._processes["rust"] = mock_proc
    assert manager.is_running("rust") is False


# ── ensure_running() ────────────────────────────────────────────────────────


def test_ensure_running_starts_when_not_running(manager):
    """ensure_running() calls start() if daemon isn't running."""
    with patch.object(manager, "start", return_value=True) as mock_start:
        result = manager.ensure_running("typescript")
    assert result is True
    mock_start.assert_called_once_with("typescript")


def test_ensure_running_pings_existing(manager, tmp_socket_dir):
    """ensure_running() pings a daemon whose socket exists and returns True on success."""
    sock = manager.socket_path("typescript")
    with open(sock, "w") as f:
        f.write("")

    with patch("streamrag.parsers.manager.NativeParserBridge") as MockBridge:
        MockBridge.return_value = MagicMock()
        with patch("streamrag.parsers.wrapper._run_async", side_effect=_fake_run_async_ok) as mock_run:
            result = manager.ensure_running("typescript")

    assert result is True
    mock_run.assert_called_once()


def test_ensure_running_restarts_on_failed_ping(manager, tmp_socket_dir):
    """ensure_running() starts daemon if ping fails."""
    sock = manager.socket_path("typescript")
    with open(sock, "w") as f:
        f.write("")

    def _fake_run_async_fail(coro, timeout=10.0):
        if hasattr(coro, "close"):
            coro.close()
        raise OSError("dead")

    with patch("streamrag.parsers.wrapper._run_async", side_effect=_fake_run_async_fail), \
         patch("streamrag.parsers.manager.NativeParserBridge") as MockBridge:
        mock_bridge = MagicMock()
        mock_bridge.ping = AsyncMock(side_effect=OSError("dead"))
        mock_bridge.shutdown = AsyncMock()
        MockBridge.return_value = mock_bridge
        with patch.object(manager, "start", return_value=True) as mock_start:
            result = manager.ensure_running("typescript")

    assert result is True
    mock_start.assert_called_once_with("typescript")
