#!/usr/bin/env python3
"""Start StreamRAG with its dependencies, installing them on first use.

Plugins are copied, not pip-installed, so the interpreter that launches us
usually lacks the `mcp` package. This script uses only the standard library:
it finds an interpreter that has what we need, or builds a private virtual
environment in ~/.claude/streamrag/venv, then hands over to streamrag.cli.

stdout belongs to the MCP protocol; everything here reports on stderr.
"""

import fcntl
import hashlib
import os
import shutil
import subprocess
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
STATE = os.path.expanduser("~/.claude/streamrag")
VENV = os.path.join(STATE, "venv")
VENV_PYTHON = os.path.join(VENV, "bin", "python")
REQUIREMENTS = (
    "mcp>=1.2,<3",
    "rich>=13",
    "psutil>=5.9",
    "msgpack>=1.0",
    "tree-sitter>=0.22,<1.0",
    "tree-sitter-typescript>=0.23,<1.0",
    "tree-sitter-rust>=0.23,<1.0",
)
INSTALL = "--install-dependencies"
MIN_PYTHON = (3, 10)  # Required by the mcp package


def log(message: str) -> None:
    print(f"[streamrag] {message}", file=sys.stderr, flush=True)


def fingerprint() -> str:
    return hashlib.sha256("\n".join(REQUIREMENTS).encode()).hexdigest()


def environment_ready() -> bool:
    try:
        with open(os.path.join(VENV, ".requirements"), encoding="utf-8") as f:
            if f.read() != fingerprint():
                return False
        # Upgrading the system Python leaves an environment that starts but has no packages
        return subprocess.run([VENV_PYTHON, "-c", "import msgpack, rich"],
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return False


def run(command: list) -> None:
    subprocess.run(command, check=True, stdout=sys.stderr, stderr=sys.stderr)


def build_environment() -> None:
    """Create the private environment. Safe against concurrent launches."""
    os.makedirs(STATE, exist_ok=True)
    with open(VENV + ".lock", "w", encoding="utf-8") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        if environment_ready():
            return  # Another launch built it while we waited
        log("first run: installing dependencies (one time, usually under a minute)")
        uv = shutil.which("uv")
        if uv:
            run([uv, "venv", "--quiet", "--clear", "--python", sys.executable, VENV])
            run([uv, "pip", "install", "--quiet", "--python", VENV_PYTHON, *REQUIREMENTS])
        else:
            run([sys.executable, "-m", "venv", "--clear", VENV])
            run([VENV_PYTHON, "-m", "pip", "install", "--quiet",
                 "--disable-pip-version-check", *REQUIREMENTS])
        with open(os.path.join(VENV, ".requirements"), "w", encoding="utf-8") as f:
            f.write(fingerprint())
        log("dependencies installed")


def install() -> None:
    """Build the environment in a process of its own.

    An agent that gives up waiting kills this one; the installation still
    finishes, so the next start succeeds.
    """
    subprocess.run([sys.executable, os.path.abspath(__file__), INSTALL], check=True,
                   stdin=subprocess.DEVNULL, stdout=sys.stderr, start_new_session=True)


def main() -> int:
    if sys.version_info < MIN_PYTHON:
        log(f"Python {MIN_PYTHON[0]}.{MIN_PYTHON[1]}+ is required; "
            f"this is {sys.version.split()[0]} ({sys.executable})")
        return 1
    if sys.argv[1:] == [INSTALL]:
        build_environment()
        return 0
    if not environment_ready():
        try:
            install()
        except (OSError, subprocess.CalledProcessError) as exc:
            log(f"could not install dependencies: {exc}")
            log("check your network connection; on Debian/Ubuntu without uv, "
                "`sudo apt install python3-venv` may be needed. Then restart.")
            return 1
    env = dict(os.environ)
    env["PYTHONPATH"] = os.pathsep.join(
        [ROOT] + [p for p in env.get("PYTHONPATH", "").split(os.pathsep) if p and "$" not in p])
    os.execve(VENV_PYTHON, [VENV_PYTHON, "-m", "streamrag.cli", *sys.argv[1:]], env)
    return 0


if __name__ == "__main__":
    sys.exit(main())
