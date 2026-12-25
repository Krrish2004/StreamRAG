"""The shipped path: client -> MCP server -> daemon -> graph, over real processes."""

import asyncio
import os
import signal
import subprocess
import sys
import time

import pytest

pytest.importorskip("mcp")
from mcp import ClientSession, StdioServerParameters  # noqa: E402
from mcp.client.stdio import stdio_client  # noqa: E402

from streamrag.daemon import get_pid_path  # noqa: E402

pytestmark = pytest.mark.integration
ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


@pytest.fixture
def project(tmp_path):
    root = tmp_path / "proj"
    root.mkdir()
    (root / "lib.py").write_text("def work():\n    return 1\n")
    (root / "ignored.py").write_text("def secret_thing():\n    pass\n")
    (root / ".gitignore").write_text("ignored.py\n")
    for i in range(250):  # More than the old silent 200-file limit
        (root / f"mod_{i:03}.py").write_text(
            f"from lib import work\n\ndef use_{i:03}():\n    return work()\n")
    subprocess.run(["git", "init", "-q", str(root)], check=True)
    yield root
    try:
        with open(get_pid_path(str(root))) as f:
            os.kill(int(f.read()), signal.SIGTERM)
    except (OSError, ValueError):
        pass


def converse(project, script):
    async def go():
        env = {k: v for k, v in os.environ.items() if k != "STREAMRAG_DISABLE_DAEMON"}
        params = StdioServerParameters(
            command=sys.executable, args=["-m", "streamrag.mcp_server"],
            env={**env, "PYTHONPATH": ROOT}, cwd=str(project))
        async with stdio_client(params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()

                async def call(tool, **arguments):
                    result = await session.call_tool(tool, arguments)
                    return result.content[0].text
                await script(session, call)
    asyncio.run(asyncio.wait_for(go(), 60))


def test_first_query_sees_whole_project_and_edits_are_live(project):
    async def script(session, call):
        assert len((await session.list_tools()).tools) >= 15

        # Cold start: the very first answer must already be complete
        impact = await call("get_file_rdeps", file="lib.py")
        assert "250" in impact or "220 more" in impact, impact
        assert "not found" in await call("find_symbol", name="secret_thing")

        # An edit made by any tool is picked up without a hook or restart
        (project / "mod_249.py").write_text(
            "# moved\n\ndef brand_new():\n    from lib import work\n    return work()\n")
        found = await call("find_symbol", name="brand_new")
        assert "mod_249.py:3" in found, found
        assert "not found" in await call("find_symbol", name="use_249")

    converse(project, script)


def test_server_recovers_when_daemon_dies(project):
    async def script(session, call):
        assert "lib.py:1" in await call("find_symbol", name="work")
        with open(get_pid_path(str(project))) as f:
            os.kill(int(f.read()), signal.SIGKILL)
        await asyncio.sleep(0.2)
        (project / "lib.py").write_text("\n\ndef work():\n    return 1\n")
        await asyncio.sleep(10)  # Restart attempts are rate limited
        assert "lib.py:3" in await call("find_symbol", name="work")

    converse(project, script)


def test_immediate_restart_leaves_one_reachable_daemon(project, real_daemon, monkeypatch):
    """The old daemon must not delete the files of the one replacing it."""
    from streamrag.daemon_client import ensure_daemon, send_request

    path = str(project)
    assert ensure_daemon(path)
    for _ in range(3):
        with open(get_pid_path(path)) as f:
            os.kill(int(f.read()), signal.SIGTERM)
        ensure_daemon(path)
        time.sleep(0.6)
        assert ensure_daemon(path)
        assert send_request(path, {"cmd": "ping"})["alive"]
