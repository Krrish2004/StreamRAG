"""Command line entry point: `streamrag <command>`."""

import argparse
import json
import os
import shutil
import subprocess
import sys
import time
from typing import List, Optional

from streamrag import __version__
from streamrag.daemon_client import ensure_daemon, send_request

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
LAUNCHER = os.path.join(ROOT, "bin", "streamrag")
INDEX_WAIT_SECONDS = 120


def _project(path: Optional[str]) -> str:
    """The project a person means: the one named, or the current folder."""
    return os.path.abspath(path or os.getcwd())


def cmd_mcp(args: argparse.Namespace) -> int:
    """Serve MCP over stdio (what the agents start)."""
    from streamrag.mcp_server import create_mcp_app
    create_mcp_app(_project(args.path or os.environ.get("CLAUDE_PROJECT_DIR"))).run(transport="stdio")
    return 0


def cmd_tui(args: argparse.Namespace) -> int:
    """Open the live dashboard."""
    from streamrag.tui.app import run
    return run(_project(args.path))


def cmd_split(args: argparse.Namespace) -> int:
    """Open the dashboard in a tmux pane beside the agent."""
    path = _project(args.path)
    if not os.environ.get("TMUX") or not shutil.which("tmux"):
        print(f"Not inside tmux. Open a second terminal and run:\n  {LAUNCHER} tui {path}")
        return 1
    subprocess.run(["tmux", "split-window", "-h", "-d", "-l", "45%", "-c", path,
                    LAUNCHER, "tui", path], check=True)
    print("Dashboard opened in a tmux pane on the right.")
    return 0


def _dashboard_data(path: str) -> Optional[dict]:
    """Wait for the index and return the dashboard state."""
    if not ensure_daemon(path):
        return None
    deadline = time.monotonic() + INDEX_WAIT_SECONDS
    while time.monotonic() < deadline:
        reply = send_request(path, {"cmd": "dashboard"}, timeout=20.0)
        if reply and "summary" in reply:
            return reply
        time.sleep(0.1)
    return None


def cmd_status(args: argparse.Namespace) -> int:
    """Print a summary of the graph."""
    path = _project(args.path)
    data = _dashboard_data(path)
    if data is None:
        print("The StreamRAG daemon did not start. Run: streamrag doctor", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps(data["summary"]))
        return 0
    s = data["summary"]
    count = s["counts"]
    print(f"StreamRAG {__version__}: {s['project']}")
    print(f"{count['files']:,} files, {count['symbols']:,} functions and classes, {count['links']:,} links"
          f" ({', '.join(f'{ext} {n}' for ext, n in s['languages'])})")
    print("\nMost depended-on files")
    for f in s["files"][:8]:
        print(f"  {f['dependents']:>4} files  {f['path']}")
    print("\nMost called")
    for h in s["hubs"][:8]:
        print(f"  {h['callers']:>4} callers  {h['name']}  {h['file']}:{h['line']}")
    print(f"\n{len(s['cycles'])} circular dependencies. Live view: {LAUNCHER} tui {path}")
    return 0


def cmd_setup(args: argparse.Namespace) -> int:
    """Register StreamRAG with every agent found on this machine."""
    steps = {
        "claude": [["claude", "plugin", "marketplace", "add", ROOT],
                   ["claude", "plugin", "install", "streamrag@streamrag"]],
        "codex": [["codex", "mcp", "add", "streamrag", "--", LAUNCHER, "mcp"]],
        "antigravity": [["agy", "mcp", "add", "streamrag", "--", LAUNCHER, "mcp"]],
    }
    wanted = [args.agent] if args.agent else list(steps)
    done = 0
    for agent in wanted:
        if not shutil.which(steps[agent][0][0]):
            print(f"- {agent}: not installed, skipped")
            continue
        for command in steps[agent]:
            result = subprocess.run(command, capture_output=True, text=True)
            if result.returncode:
                print(f"✗ {agent}: `{' '.join(command)}` failed: {(result.stderr or result.stdout).strip()}")
                break
        else:
            print(f"✓ {agent}: ready, restart it to load StreamRAG")
            done += 1
    print(f"\nDashboard: {LAUNCHER} tui")
    return 0 if done else 1


def cmd_doctor(args: argparse.Namespace) -> int:
    """Check every part and say how to fix what is missing."""
    from streamrag.tui.scene import find_sculta
    path, failures = _project(args.path), 0

    def report(ok: bool, name: str, detail: str, required: bool = False) -> None:
        nonlocal failures
        failures += required and not ok
        print(f"{'✓' if ok else '✗' if required else '–'} {name}: {detail}")

    report(True, "Python", f"{sys.version.split()[0]} at {sys.executable}")
    try:
        from streamrag.mcp_server import _load_mcp_class
        report(True, "MCP library", _load_mcp_class().__module__, True)
    except ImportError as exc:
        report(False, "MCP library", f"{exc}; start through {LAUNCHER}", True)
    data = _dashboard_data(path)
    report(data is not None, "Index", f"{data['summary']['counts']['files']} files in {path}" if data
           else "daemon did not answer; see ~/.claude/streamrag/daemon_*.log", True)
    report(bool(shutil.which("node")), "TypeScript/JavaScript", "full parser (Node.js)"
           if shutil.which("node") else "basic parsing; install Node.js 18+ for the full parser")
    report(bool(shutil.which("java")), "Java", "full parser (JVM)"
           if shutil.which("java") else "basic parsing; install Java 17+ for the full parser")
    native = os.path.exists(os.path.join(ROOT, "parsers/rust/target/release/streamrag-parser"))
    report(native, "C/C++", "full parser" if native else
           "basic parsing; for the full parser run: cargo build --release in parsers/rust")
    report(bool(find_sculta()), "3D map", "Sculta" if find_sculta() else
           "built-in renderer; optional: npm i -g sculta-3d")
    return 1 if failures else 0


def main(argv: Optional[List[str]] = None) -> int:
    """Parse arguments and run a command. Without one, open the dashboard."""
    parser = argparse.ArgumentParser(prog="streamrag", description="Live code graph for AI coding agents")
    parser.add_argument("--version", action="version", version=__version__)
    commands = parser.add_subparsers(dest="command")
    for name, run in (("tui", cmd_tui), ("status", cmd_status), ("mcp", cmd_mcp),
                      ("split", cmd_split), ("setup", cmd_setup), ("doctor", cmd_doctor)):
        sub = commands.add_parser(name, help=(run.__doc__ or "").splitlines()[0])
        sub.set_defaults(run=run)
        if name == "setup":
            sub.add_argument("agent", nargs="?", choices=("claude", "codex", "antigravity"))
        else:
            sub.add_argument("path", nargs="?", help="project folder (default: current)")
        if name == "status":
            sub.add_argument("--json", action="store_true", help="machine-readable output")
    args = parser.parse_args(argv)
    if args.command is None:
        args = parser.parse_args(["tui"])
    return args.run(args)


if __name__ == "__main__":
    sys.exit(main())
