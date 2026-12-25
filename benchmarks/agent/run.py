"""Does StreamRAG make an agent better or cheaper? Three ways to search, same questions, headless Claude Code.

    python benchmarks/accuracy/run.py                    # first: downloads projects and reference answers
    python benchmarks/agent/run.py --tasks 8 --out results.json

    grep    Claude Code as it comes
    tools   StreamRAG's plugin and MCP tools, as installed
    define  `#define grep streamrag`: no new tools, grep itself answers from the graph

Questions are drawn at random with a fixed seed from the projects never used for tuning: "which functions call
X?". Half the names are defined more than once in the project. Answers are scored against jedi. Uses your
Claude account; every run is capped.
"""

import argparse
import json
import os
import random
import re
import shutil
import subprocess
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from typing import Dict, List, NamedTuple, Set

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
CACHE = os.path.join(ROOT, "benchmarks", "accuracy", ".cache")
PROJECTS = ("requests", "jinja2", "typer", "aiohttp", "werkzeug")
ARMS = ("grep", "tools", "define")
QUESTION = """In this Python project, find every function or method that directly calls `{name}`, the one defined in \
`{file}`. Calls to other definitions that share the name do not count, and neither does {name} calling itself. \
Do not change any files. Finish with only a JSON array of strings, one per caller, written as \
"path/from/project/root.py:Class.method" (or "path.py:function"; use "path.py:<module>" for module-level code)."""


class Task(NamedTuple):
    project: str
    file: str
    name: str
    common: bool
    expected: Set[str]


def tasks(count: int, seed: int, min_matches: int) -> List[Task]:
    pools: Dict[bool, List[Task]] = {True: [], False: []}
    for project in PROJECTS:
        with open(os.path.join(CACHE, project + ".json"), encoding="utf-8") as f:
            calls = json.load(f)["calls"]
        callers: Dict[tuple, Set[str]] = {}
        for file, name, by_file, by in calls:
            if (file, name) != (by_file, by) and "__" not in name:
                callers.setdefault((file, name), set()).add(f"{by_file}:{by}")
        source = ""
        for file in {c[0] for c in calls}:
            with open(os.path.join(CACHE, project, project, file), encoding="utf-8") as f:
                source += f.read()
        defined = Counter(re.findall(r"def (\w+)", source))
        written = Counter(re.findall(r"\w+", source))
        for (file, name), expected in sorted(callers.items()):
            last = name.split(".")[-1]
            if 3 <= len(expected) <= 25 and defined[last] and written[last] >= min_matches:  # Functions only
                common = defined[last] > 1
                pools[common].append(Task(project, file, name, common, expected))
    pick = random.Random(seed)
    if min_matches:  # Names this frequent are nearly always common ones
        return pick.sample(pools[True] + pools[False], count)
    return pick.sample(pools[True], count - count // 2) + pick.sample(pools[False], count // 2)


def flags(arm: str) -> List[str]:
    launch = os.path.join(ROOT, "scripts", "launch.py")
    if arm == "tools":
        servers = {"mcpServers": {"streamrag": {"command": "python3", "args": [launch, "mcp"]}}}
        return ["--plugin-dir", ROOT, "--mcp-config", json.dumps(servers)]
    if arm == "define":
        hook = f'python3 "{os.path.join(ROOT, "hooks", "scripts", "define_grep.py")}"'
        return ["--settings", json.dumps({"hooks": {"PreToolUse": [
            {"matcher": "Bash", "hooks": [{"type": "command", "command": hook, "timeout": 10}]}]}})]
    return []


def score(answer: str, expected: Set[str]) -> Dict[str, float]:
    found: Set[str] = set()
    for block in reversed(re.findall(r"\[[^\[\]]*\]", answer)):
        try:
            found = {str(item).removeprefix("./") for item in json.loads(block)}
            break
        except ValueError:
            continue
    right = len(found & expected)
    return {"precision": right / len(found) if found else 0.0, "recall": right / len(expected),
            "f1": 2 * right / (len(found) + len(expected)), "found": sorted(found)}


def run(task: Task, arm: str, work: str, model: str, cap: float) -> dict:
    env = {k: v for k, v in os.environ.items() if k not in ("CLAUDE_PROJECT_DIR", "CLAUDE_PLUGIN_ROOT")}
    command = ["claude", "-p", QUESTION.format(name=task.name, file=task.file), "--model", model,
               "--strict-mcp-config", "--setting-sources", "", "--permission-mode", "bypassPermissions",
               "--disallowedTools", "Write", "Edit", "NotebookEdit", "Task", "WebSearch", "WebFetch",
               "--no-session-persistence", "--max-budget-usd", str(cap),
               "--output-format", "stream-json", "--verbose", *flags(arm)]
    started = time.time()
    done = subprocess.run(command, cwd=os.path.join(work, task.project), env=env, capture_output=True, text=True,
                          stdin=subprocess.DEVNULL, timeout=900)
    events = [json.loads(line) for line in done.stdout.splitlines() if line.startswith("{")]
    result = next((e for e in events if e.get("type") == "result"), {})
    used = [c for e in events if e.get("type") == "assistant" for c in e["message"]["content"]
            if c.get("type") == "tool_use"]
    usage = result.get("usage", {})
    return {"project": task.project, "name": task.name, "common": task.common, "arm": arm,
            "expected": sorted(task.expected), **score(result.get("result") or "", task.expected),
            "cost": result.get("total_cost_usd", 0.0), "turns": result.get("num_turns", 0),
            "tokens": sum(usage.get(k, 0) for k in ("input_tokens", "cache_creation_input_tokens",
                                                    "cache_read_input_tokens", "output_tokens")),
            "seconds": round(time.time() - started, 1), "ended": result.get("subtype", done.stderr[-300:]),
            "calls": [f"{c['name']}: {json.dumps(c['input'])[:300]}" for c in used],
            "grouped": done.stdout.count("[StreamRAG] All ")}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--tasks", type=int, default=8)
    parser.add_argument("--repeat", type=int, default=1)
    parser.add_argument("--seed", type=int, default=2026)
    parser.add_argument("--min-matches", type=int, default=0, help="only names that appear this often")
    parser.add_argument("--model", default="sonnet")
    parser.add_argument("--cap", type=float, default=0.6, help="dollars per run")
    parser.add_argument("--jobs", type=int, default=4)
    parser.add_argument("--work", required=True, help="empty folder for copies of the projects")
    parser.add_argument("--out", required=True)
    parser.add_argument("--list", action="store_true", help="show the questions and stop")
    args = parser.parse_args()
    chosen = tasks(args.tasks, args.seed, args.min_matches)
    if args.list:
        for t in chosen:
            print(t.project, t.file, t.name, "common" if t.common else "unique", len(t.expected))
        return
    for project in PROJECTS:
        target = os.path.join(args.work, project)
        if not os.path.exists(target):  # Its root is the package, as in the reference answers
            shutil.copytree(os.path.join(CACHE, project, project), target,
                            ignore=shutil.ignore_patterns("__pycache__"))
            subprocess.run(["git", "init", "-q", target], check=True)
    # Shuffled: whichever arm goes first pays for writing the prompt cache
    jobs = [(t, arm) for _ in range(args.repeat) for t in chosen for arm in ARMS]
    random.Random(args.seed).shuffle(jobs)
    with ThreadPoolExecutor(args.jobs) as pool:
        rows = list(pool.map(lambda job: run(*job, args.work, args.model, args.cap), jobs))
    with open(args.out, "w", encoding="utf-8") as f:
        json.dump({"model": args.model, "seed": args.seed, "runs": rows}, f, indent=1)
    for arm in ARMS:
        mine = [r for r in rows if r["arm"] == arm]
        mean = {k: sum(r[k] for r in mine) / len(mine) for k in ("precision", "recall", "f1", "cost", "turns",
                                                                 "tokens", "seconds")}
        print(f"{arm:7} P {mean['precision']:.2f} R {mean['recall']:.2f} F1 {mean['f1']:.2f}   "
              f"${mean['cost']:.3f}   {mean['tokens'] / 1000:.0f}k tokens   {mean['turns']:.1f} turns   "
              f"{mean['seconds']:.0f} s")


if __name__ == "__main__":
    sys.exit(main())
