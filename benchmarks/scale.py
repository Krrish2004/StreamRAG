"""Speed on a real project, measured through the daemon exactly as an agent uses it.

    python benchmarks/scale.py <project> <symbol called in it> <file in it>

Works on a copy, with its own home folder, so your graphs and files are not touched.
"""

import os
import shutil
import statistics
import sys
import tempfile
import time
from typing import Callable, Tuple

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, ROOT)


def timed(action: Callable) -> Tuple[float, object]:
    started = time.perf_counter()
    result = action()
    return time.perf_counter() - started, result


def main(project: str, symbol: str, file: str) -> None:
    work = tempfile.mkdtemp(prefix="srag-")
    os.environ["HOME"] = work
    from streamrag.daemon_client import ensure_daemon, send_request
    copy = os.path.join(work, "project")
    shutil.copytree(project, copy, ignore=shutil.ignore_patterns(".git", "node_modules"))

    def wait() -> dict:
        ensure_daemon(copy)
        while True:
            reply = send_request(copy, {"cmd": "ping"}, timeout=60)
            if reply and not reply["indexing"]:
                return reply
            time.sleep(0.02)

    def ask(tool: str, name: str) -> str:
        return send_request(copy, {"cmd": "call_tool", "tool": tool, "arguments": {"name": name}},
                            timeout=60)["result"]

    try:
        seconds, state = timed(wait)
        print(f"first index: {seconds:.1f} s, {state['total']} files, {state['edges']} links")
        ask("get_callers", symbol)
        asked = [timed(lambda: ask("get_callers", symbol))[0] for _ in range(30)]
        print(f"question: median {statistics.median(asked) * 1000:.0f} ms, max {max(asked) * 1000:.0f} ms")
        path, edits = os.path.join(copy, file), []
        for i in range(10):
            with open(path, "a", encoding="utf-8") as f:
                f.write(f"\n\ndef benchmark_added_{i}():\n    return {symbol}\n")
            seconds, answer = timed(lambda: ask("find_symbol", f"benchmark_added_{i}"))
            if file not in answer:
                sys.exit(f"stale answer after edit {i}: {answer}")
            edits.append(seconds)
        print(f"edit then answer: median {statistics.median(edits) * 1000:.0f} ms, max {max(edits) * 1000:.0f} ms")
        send_request(copy, {"cmd": "shutdown"})
        time.sleep(1)
        print(f"restart: {timed(wait)[0]:.1f} s")
    finally:
        send_request(copy, {"cmd": "shutdown"})
        shutil.rmtree(work, ignore_errors=True)


if __name__ == "__main__":
    main(*sys.argv[1:4])
