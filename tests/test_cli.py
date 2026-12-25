"""The commands people and agents run."""

import json
import os
import subprocess

import pytest

from streamrag import __version__, cli

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
DATA = {"summary": {
    "project": "demo", "counts": {"files": 1, "symbols": 2, "links": 1}, "languages": [["py", 1]],
    "files": [{"path": "a.py", "dependents": 3}], "cycles": [],
    "hubs": [{"name": "go", "callers": 4, "file": "a.py", "line": 7}]}}


def test_status(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_dashboard_data", lambda path: DATA)
    assert cli.main(["status"]) == 0
    assert "4 callers  go  a.py:7" in capsys.readouterr().out
    assert cli.main(["status", "--json"]) == 0
    assert json.loads(capsys.readouterr().out)["project"] == "demo"


def test_status_reports_a_dead_daemon(monkeypatch, capsys):
    monkeypatch.setattr(cli, "_dashboard_data", lambda path: None)
    assert cli.main(["status"]) == 1
    assert "doctor" in capsys.readouterr().err


def test_setup_runs_each_agents_own_command(monkeypatch, capsys):
    ran = []
    monkeypatch.setattr(cli.shutil, "which", lambda name: name if name == "codex" else None)
    monkeypatch.setattr(cli.subprocess, "run", lambda command, **_: ran.append(command) or
                        subprocess.CompletedProcess(command, 0, "", ""))
    assert cli.main(["setup"]) == 0
    assert ran == [["codex", "mcp", "add", "streamrag", "--", cli.LAUNCHER, "mcp"]]
    assert "claude: not installed" in capsys.readouterr().out


def test_setup_finds_antigravity_by_its_command(monkeypatch, capsys):
    ran = []
    monkeypatch.setattr(cli.shutil, "which", lambda name: name if name == "agy" else None)
    monkeypatch.setattr(cli.subprocess, "run", lambda command, **_: ran.append(command)
                        or cli.subprocess.CompletedProcess(command, 0, "", ""))
    assert cli.main(["setup", "antigravity"]) == 0
    assert ran == [["agy", "mcp", "add", "streamrag", "--", cli.LAUNCHER, "mcp"]]
    assert "antigravity: ready" in capsys.readouterr().out


def test_split_outside_tmux_says_what_to_run(monkeypatch, capsys):
    monkeypatch.delenv("TMUX", raising=False)
    assert cli.main(["split", "/work"]) == 1
    assert "tui /work" in capsys.readouterr().out


def test_versions_and_plugin_paths_agree():
    with open(os.path.join(ROOT, ".claude-plugin/plugin.json")) as f:
        assert json.load(f)["version"] == __version__
    with open(os.path.join(ROOT, ".claude-plugin/marketplace.json")) as f:
        plugin = json.load(f)["plugins"][0]
    assert plugin["version"] == __version__
    assert os.path.exists(os.path.join(ROOT, plugin["source"], ".claude-plugin/plugin.json"))
    with open(os.path.join(ROOT, "pyproject.toml")) as f:
        assert f'version = "{__version__}"' in f.read()


@pytest.mark.skipif(os.name != "posix", reason="shell launcher")
def test_shipped_files_exist():
    for path in ("bin/streamrag", "install.sh", "scripts/launch.py"):
        assert os.access(os.path.join(ROOT, path), os.X_OK), path
    assert os.path.exists(os.path.join(ROOT, "parsers/typescript/dist/server.js"))
    assert os.path.exists(os.path.join(ROOT, "parsers/java/target/parser.jar"))
