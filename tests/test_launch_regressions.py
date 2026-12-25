"""Defects found in review before the 3.0 release, each with the situation that caused it."""

import asyncio
import os
import subprocess
import sys

import pytest

from streamrag import cli
from streamrag.bridge import DeltaGraphBridge
from streamrag.daemon import FILE_WATCH_BATCH_SIZE, StreamRAGDaemon
from streamrag.daemon_client import ensure_daemon, get_pid_path, get_socket_path

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def write(folder, files):
    for name, source in files.items():
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(source)


def symbols(daemon):
    return {n.name for n in daemon.bridge.graph.get_all_nodes()}


def test_client_leaves_a_starting_daemons_files_alone(tmp_path):
    for path in (get_pid_path(str(tmp_path)), get_socket_path(str(tmp_path))):
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as f:
            f.write(str(os.getpid()))
    assert ensure_daemon(str(tmp_path)) is False  # Daemons are disabled in tests
    assert os.path.exists(get_pid_path(str(tmp_path)))
    assert os.path.exists(get_socket_path(str(tmp_path)))


def test_edit_hook_modules_load_without_msgpack():
    code = ("import sys; sys.modules['msgpack'] = None\n"
            "from streamrag.languages.registry import create_default_registry\n"
            "assert create_default_registry().can_handle('a.ts')")
    subprocess.run([sys.executable, "-c", code], cwd=ROOT, check=True)


def test_one_unreadable_file_does_not_stop_indexing(tmp_path):
    write(tmp_path, {"a.py": "def first(): pass\n", "b.py": "x = " + "+".join(["1"] * 60000) + "\n",
                     "c.py": "def last(): pass\n"})
    daemon = StreamRAGDaemon(str(tmp_path))
    daemon._maybe_auto_init()
    assert daemon._initialized
    assert {"first", "last"} <= symbols(daemon)


def test_a_mass_change_is_fully_read_before_answering(tmp_path):
    count = FILE_WATCH_BATCH_SIZE * 3
    write(tmp_path, {f"m{i}.py": f"def old_{i}(): pass\n" for i in range(count)})
    daemon = StreamRAGDaemon(str(tmp_path))
    daemon._maybe_auto_init()
    write(tmp_path, {f"m{i}.py": f"def renamed_{i}(): pass\n" for i in range(count)})
    assert asyncio.run(daemon._catch_up_with_disk()) == 0
    assert {f"renamed_{i}" for i in range(count)} <= symbols(daemon)
    assert not any(name.startswith("old_") for name in symbols(daemon))


def test_buffered_edit_never_replaces_newer_content(tmp_path):
    write(tmp_path, {"a.py": "def newest(): pass\n"})
    daemon = StreamRAGDaemon(str(tmp_path))
    daemon._maybe_auto_init()
    daemon._flush_buffered_change("a.py", {"new_content": "def buffered(): pass\n",
                                           "abs_file_path": str(tmp_path / "a.py")})
    assert "newest" in symbols(daemon) and "buffered" not in symbols(daemon)


def test_every_line_of_a_large_barrel_file_is_followed():
    bridge = DeltaGraphBridge()
    from streamrag.models import GraphNode

    def add(kind, name, file, **properties):
        bridge.graph.add_node(GraphNode(f"{file}:{kind}:{name}", kind, name, file, 1, 1, properties))

    for i in range(100):
        add("function", f"fn{i}", f"part{i}.ts")
        add("import", f"* from ./part{i}", "index.ts", imports=[[f"./part{i}", "*"]], params=["export *"])
    for i in range(100):
        assert bridge._js.export("index.ts", f"fn{i}") is not None, i


def test_source_folders_named_like_build_output(tmp_path):
    write(tmp_path, {"src/bin/tool.py": "def tool(): pass\n", "src/build/x.py": "def x(): pass\n",
                     "node_modules/dep/i.js": "function dep() {}\n"})
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    assert StreamRAGDaemon(str(tmp_path))._discover_files() == ["src/bin/tool.py", "src/build/x.py"]


def test_commands_use_the_current_folder(monkeypatch, tmp_path):
    monkeypatch.setenv("CLAUDE_PROJECT_DIR", "/somewhere/else")
    monkeypatch.chdir(tmp_path)
    assert cli._project(None) == str(tmp_path)


@pytest.mark.parametrize("broken", ["requirements", "packages"])
def test_launcher_rebuilds_a_broken_environment(monkeypatch, tmp_path, broken):
    monkeypatch.syspath_prepend(os.path.join(ROOT, "scripts"))
    import launch
    python = tmp_path / "bin" / "python"
    python.parent.mkdir()
    python.write_text("#!/bin/sh\nexit %d\n" % (broken == "packages"))
    python.chmod(0o755)
    monkeypatch.setattr(launch, "VENV", str(tmp_path))
    monkeypatch.setattr(launch, "VENV_PYTHON", str(python))
    (tmp_path / ".requirements").write_text(launch.fingerprint())
    assert launch.environment_ready() is (broken == "requirements")
    (tmp_path / ".requirements").write_text("older")
    assert launch.environment_ready() is False
