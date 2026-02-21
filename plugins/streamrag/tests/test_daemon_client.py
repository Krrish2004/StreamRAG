"""Tests for streamrag/daemon_client.py — synchronous daemon client."""

import json
import os
import socket
import tempfile
from unittest import mock

import pytest

from streamrag.daemon_client import (
    _cleanup_stale,
    _is_daemon_alive,
    _is_process_alive,
    _start_daemon,
    complete_session,
    ensure_daemon,
    send_request,
    start_session,
)


# ===================================================================
# _is_process_alive
# ===================================================================

class TestIsProcessAlive:

    def test_alive_process(self):
        """Our own PID should be alive."""
        assert _is_process_alive(os.getpid()) is True

    def test_dead_process(self):
        """A PID whose process no longer exists should return False."""
        with mock.patch("streamrag.daemon_client.os.kill",
                        side_effect=ProcessLookupError("no such process")):
            assert _is_process_alive(99999) is False

    def test_os_error_returns_false(self):
        with mock.patch("streamrag.daemon_client.os.kill",
                        side_effect=OSError("nope")):
            assert _is_process_alive(12345) is False

    def test_process_lookup_error_returns_false(self):
        with mock.patch("streamrag.daemon_client.os.kill",
                        side_effect=ProcessLookupError("no such process")):
            assert _is_process_alive(12345) is False

    def test_valid_signal_zero(self):
        """Verify that signal 0 is used (no actual signal sent)."""
        with mock.patch("streamrag.daemon_client.os.kill") as mk:
            _is_process_alive(42)
            mk.assert_called_once_with(42, 0)


# ===================================================================
# _is_daemon_alive
# ===================================================================

class TestIsDaemonAlive:

    def test_no_pid_file(self, tmp_path):
        """When PID file doesn't exist, daemon is not alive."""
        pid_path = str(tmp_path / "daemon.pid")
        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=pid_path):
            assert _is_daemon_alive("/fake/project") is False

    def test_pid_file_with_running_process(self, tmp_path):
        """PID file pointing to running process -> alive."""
        pid_path = str(tmp_path / "daemon.pid")
        with open(pid_path, "w") as f:
            f.write(str(os.getpid()))

        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=pid_path):
            assert _is_daemon_alive("/fake/project") is True

    def test_pid_file_with_dead_process(self, tmp_path):
        """PID file pointing to dead process -> not alive."""
        pid_path = str(tmp_path / "daemon.pid")
        with open(pid_path, "w") as f:
            f.write("99999")

        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=pid_path):
            with mock.patch("streamrag.daemon_client._is_process_alive",
                            return_value=False):
                assert _is_daemon_alive("/fake/project") is False

    def test_pid_file_with_invalid_content(self, tmp_path):
        """PID file with non-integer content -> not alive."""
        pid_path = str(tmp_path / "daemon.pid")
        with open(pid_path, "w") as f:
            f.write("not_a_number")

        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=pid_path):
            assert _is_daemon_alive("/fake/project") is False

    def test_pid_file_empty(self, tmp_path):
        """Empty PID file -> not alive (ValueError on int())."""
        pid_path = str(tmp_path / "daemon.pid")
        with open(pid_path, "w") as f:
            f.write("")

        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=pid_path):
            assert _is_daemon_alive("/fake/project") is False

    def test_pid_file_read_error(self, tmp_path):
        """IOError reading PID file -> not alive."""
        pid_path = str(tmp_path / "daemon.pid")
        with open(pid_path, "w") as f:
            f.write("123")

        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=pid_path):
            with mock.patch("builtins.open", side_effect=IOError("read error")):
                assert _is_daemon_alive("/fake/project") is False


# ===================================================================
# _cleanup_stale
# ===================================================================

class TestCleanupStale:

    def test_removes_pid_and_socket(self, tmp_path):
        pid_file = tmp_path / "daemon.pid"
        sock_file = tmp_path / "daemon.sock"
        pid_file.write_text("123")
        sock_file.write_text("")

        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=str(pid_file)):
            with mock.patch("streamrag.daemon_client.get_socket_path",
                            return_value=str(sock_file)):
                _cleanup_stale("/fake/project")

        assert not pid_file.exists()
        assert not sock_file.exists()

    def test_handles_missing_files_gracefully(self, tmp_path):
        """No error when files don't exist."""
        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=str(tmp_path / "nope.pid")):
            with mock.patch("streamrag.daemon_client.get_socket_path",
                            return_value=str(tmp_path / "nope.sock")):
                # Should not raise
                _cleanup_stale("/fake/project")

    def test_handles_partial_failure(self, tmp_path):
        """If one unlink fails (OSError), the other still proceeds."""
        pid_file = tmp_path / "daemon.pid"
        sock_file = tmp_path / "daemon.sock"
        pid_file.write_text("123")
        sock_file.write_text("")

        _real_unlink = os.unlink

        def selective_unlink(path):
            if "pid" in str(path):
                raise OSError("permission denied")
            _real_unlink(path)

        with mock.patch("streamrag.daemon_client.get_pid_path",
                        return_value=str(pid_file)):
            with mock.patch("streamrag.daemon_client.get_socket_path",
                            return_value=str(sock_file)):
                with mock.patch("streamrag.daemon_client.os.unlink",
                                side_effect=selective_unlink):
                    _cleanup_stale("/fake/project")

        # pid_file still exists (unlink failed), sock_file removed
        assert pid_file.exists()
        assert not sock_file.exists()


# ===================================================================
# ensure_daemon
# ===================================================================

class TestEnsureDaemon:

    def test_already_alive(self):
        """If daemon is already alive, return True without starting."""
        with mock.patch("streamrag.daemon_client._is_daemon_alive",
                        return_value=True):
            with mock.patch("streamrag.daemon_client._start_daemon") as mk_start:
                result = ensure_daemon("/fake/project")

        assert result is True
        mk_start.assert_not_called()

    def test_dead_daemon_triggers_cleanup_and_start(self):
        """Dead daemon -> cleanup -> start."""
        with mock.patch("streamrag.daemon_client._is_daemon_alive",
                        return_value=False):
            with mock.patch("streamrag.daemon_client._cleanup_stale") as mk_clean:
                with mock.patch("streamrag.daemon_client._start_daemon",
                                return_value=True) as mk_start:
                    result = ensure_daemon("/fake/project")

        assert result is True
        mk_clean.assert_called_once_with("/fake/project")
        mk_start.assert_called_once_with("/fake/project")

    def test_start_fails(self):
        with mock.patch("streamrag.daemon_client._is_daemon_alive",
                        return_value=False):
            with mock.patch("streamrag.daemon_client._cleanup_stale"):
                with mock.patch("streamrag.daemon_client._start_daemon",
                                return_value=False):
                    result = ensure_daemon("/fake/project")

        assert result is False


# ===================================================================
# _start_daemon
# ===================================================================

class TestStartDaemon:

    def test_popen_failure_returns_false(self):
        """If subprocess.Popen raises, return False."""
        with mock.patch("streamrag.daemon_client.subprocess.Popen",
                        side_effect=RuntimeError("no such binary")):
            with mock.patch("streamrag.daemon_client.get_socket_path",
                            return_value="/tmp/fake.sock"):
                result = _start_daemon("/fake/project")
        assert result is False

    def test_socket_appears_returns_true(self, tmp_path):
        """Daemon that creates its socket within the wait period -> True."""
        sock_path = str(tmp_path / "daemon.sock")

        def fake_popen(*args, **kwargs):
            # Simulate daemon creating socket file
            with open(sock_path, "w") as f:
                f.write("")
            return mock.MagicMock()

        with mock.patch("streamrag.daemon_client.subprocess.Popen",
                        side_effect=fake_popen):
            with mock.patch("streamrag.daemon_client.get_socket_path",
                            return_value=sock_path):
                result = _start_daemon("/fake/project")

        assert result is True

    def test_socket_never_appears_returns_false(self, tmp_path):
        """Daemon that never creates socket -> False after timeout."""
        sock_path = str(tmp_path / "nonexistent.sock")

        with mock.patch("streamrag.daemon_client.subprocess.Popen",
                        return_value=mock.MagicMock()):
            with mock.patch("streamrag.daemon_client.get_socket_path",
                            return_value=sock_path):
                # Patch time to fast-forward past the deadline
                original_time = __import__("time").time
                call_count = [0]

                def fast_time():
                    call_count[0] += 1
                    # First call sets deadline, subsequent calls exceed it
                    return original_time() + (call_count[0] * 5)

                with mock.patch("streamrag.daemon_client.time.time",
                                side_effect=fast_time):
                    result = _start_daemon("/fake/project")

        assert result is False


# ===================================================================
# send_request
# ===================================================================

class TestSendRequest:

    def test_no_socket_returns_none(self, tmp_path):
        """When socket doesn't exist, return None immediately."""
        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=str(tmp_path / "nope.sock")):
            result = send_request("/fake/project", {"cmd": "ping"})
        assert result is None

    def test_successful_request(self, tmp_path):
        """Mock a full request/response cycle."""
        sock_path = str(tmp_path / "daemon.sock")
        # Create the socket file so the exists check passes
        with open(sock_path, "w") as f:
            f.write("")

        response_data = {"status": "ok", "data": [1, 2, 3]}
        response_bytes = json.dumps(response_data).encode() + b"\n"

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.recv.return_value = response_bytes

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result == response_data
        mock_sock.connect.assert_called_once_with(sock_path)
        mock_sock.close.assert_called_once()

    def test_connection_refused(self, tmp_path):
        """ConnectionRefusedError -> None."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.connect.side_effect = ConnectionRefusedError()

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result is None
        mock_sock.close.assert_called_once()

    def test_timeout_on_recv(self, tmp_path):
        """socket.timeout during recv -> None."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.recv.side_effect = socket.timeout("timed out")

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result is None
        mock_sock.close.assert_called_once()

    def test_empty_response_returns_none(self, tmp_path):
        """Connection closes with no data -> None."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.recv.return_value = b""

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result is None

    def test_malformed_json_response(self, tmp_path):
        """Response that isn't valid JSON -> None."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.recv.return_value = b"not json at all\n"

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result is None

    def test_socket_error_returns_none(self, tmp_path):
        """General socket.error -> None."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.connect.side_effect = socket.error("broken pipe")

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result is None
        mock_sock.close.assert_called_once()

    def test_os_error_on_socket_creation_returns_none(self, tmp_path):
        """socket.socket() OSError -> None."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            side_effect=OSError("cannot create socket")):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result is None

    def test_request_serialized_correctly(self, tmp_path):
        """Verify the request is serialized as newline-terminated JSON."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.recv.return_value = b'{"ok": true}\n'

        request_payload = {"cmd": "process", "file": "test.py"}

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                send_request("/fake/project", request_payload)

        # Verify sendall was called with proper JSON + newline
        sent_data = mock_sock.sendall.call_args[0][0]
        assert sent_data.endswith(b"\n")
        parsed = json.loads(sent_data.decode("utf-8").strip())
        assert parsed == request_payload

    def test_timeouts_set_correctly(self, tmp_path):
        """Verify connect_timeout and read timeout are set."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        mock_sock.recv.return_value = b'{"ok": true}\n'

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                send_request("/fake/project", {"cmd": "x"},
                             timeout=5.0, connect_timeout=1.0)

        # settimeout is called twice: once for connect, once for read
        calls = mock_sock.settimeout.call_args_list
        assert calls[0] == mock.call(1.0)   # connect_timeout
        assert calls[1] == mock.call(5.0)   # read timeout

    def test_multi_chunk_response(self, tmp_path):
        """Response arriving in multiple recv chunks."""
        sock_path = str(tmp_path / "daemon.sock")
        with open(sock_path, "w") as f:
            f.write("")

        mock_sock = mock.MagicMock(spec=socket.socket)
        # Simulate response arriving in two chunks
        mock_sock.recv.side_effect = [b'{"status":', b' "ok"}\n']

        with mock.patch("streamrag.daemon_client.get_socket_path",
                        return_value=sock_path):
            with mock.patch("streamrag.daemon_client.socket.socket",
                            return_value=mock_sock):
                result = send_request("/fake/project", {"cmd": "test"})

        assert result == {"status": "ok"}


# ===================================================================
# start_session / complete_session (convenience wrappers)
# ===================================================================

class TestConvenienceWrappers:

    def test_start_session_sends_correct_command(self):
        with mock.patch("streamrag.daemon_client.send_request",
                        return_value={"session_id": "s1"}) as mk:
            result = start_session("/proj")

        mk.assert_called_once_with("/proj", {"cmd": "start_session"}, timeout=2.0)
        assert result == {"session_id": "s1"}

    def test_start_session_returns_none_on_failure(self):
        with mock.patch("streamrag.daemon_client.send_request",
                        return_value=None):
            assert start_session("/proj") is None

    def test_complete_session_basic(self):
        with mock.patch("streamrag.daemon_client.send_request",
                        return_value={"status": "ok"}) as mk:
            result = complete_session("/proj", "sess1")

        mk.assert_called_once_with(
            "/proj",
            {"cmd": "complete_session", "session_id": "sess1"},
            timeout=2.0,
        )
        assert result == {"status": "ok"}

    def test_complete_session_with_proposed_changes(self):
        changes = [{"file": "a.py", "action": "modify"}]
        with mock.patch("streamrag.daemon_client.send_request",
                        return_value={"status": "ok"}) as mk:
            complete_session("/proj", "sess1", proposed_changes=changes)

        expected_req = {
            "cmd": "complete_session",
            "session_id": "sess1",
            "proposed_changes": changes,
        }
        mk.assert_called_once_with("/proj", expected_req, timeout=2.0)

    def test_complete_session_no_proposed_changes(self):
        """When proposed_changes is None, key should not be in request."""
        with mock.patch("streamrag.daemon_client.send_request") as mk:
            complete_session("/proj", "sess1", proposed_changes=None)

        req = mk.call_args[0][1]
        assert "proposed_changes" not in req

    def test_start_session_custom_timeout(self):
        with mock.patch("streamrag.daemon_client.send_request") as mk:
            start_session("/proj", timeout=10.0)

        mk.assert_called_once_with("/proj", {"cmd": "start_session"}, timeout=10.0)
