"""How often does StreamRAG name the right callers? Compared with a real type checker, and with grep.

    pip install -e . jedi && (cd parsers/typescript && npm ci)
    python benchmarks/accuracy/run.py            # everything
    python benchmarks/accuracy/run.py requests   # one project

Packages are pinned and downloaded to benchmarks/accuracy/.cache.
"""

import json
import os
import re
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ProcessPoolExecutor
from typing import Dict, List, NamedTuple, Set, Tuple

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(HERE))
CACHE = os.path.join(HERE, ".cache")
sys.path.insert(0, ROOT)

Call = Tuple[Tuple[str, str], Tuple[str, str]]  # (definition, caller), each (file, name)


class Project(NamedTuple):
    name: str
    language: str
    source: str  # PyPI requirement, or repository
    version: str  # Commit for repositories
    folder: str
    tuned: bool  # Looked at while improving the resolver


PROJECTS = [
    Project("requests", "python", "requests", "2.34.2", "requests", False),
    Project("jinja2", "python", "jinja2", "3.1.6", "jinja2", False),
    Project("typer", "python", "typer", "0.29.5", "typer", False),
    Project("aiohttp", "python", "aiohttp", "3.14.5", "aiohttp", False),
    Project("werkzeug", "python", "werkzeug", "3.1.9", "werkzeug", False),
    Project("ky", "typescript", "sindresorhus/ky", "1feef4d0774c3704a5bf1e36f3c9f4e10367b72a", "source", False),
    Project("query-core", "typescript", "TanStack/query", "40991b1632e48d50b43c0016fdf4253bd78bc62e",
            "packages/query-core/src", False),
    Project("pinia", "typescript", "vuejs/pinia", "963a3cf4ec8b32ab792c4434b909b0d3afa35a43",
            "packages/pinia/src", False),
    Project("hono", "typescript", "honojs/hono", "4e045df87f25992af6ec0be559f1e372ca10a382", "src", True),
    Project("zod", "typescript", "colinhacks/zod", "43ef1883df72bf73116cd49c5f9e5be057a6ced1",
            "packages/zod/src", True),
]


def fetch(p: Project) -> str:
    """Download a project once. Returns its source folder."""
    target = os.path.join(CACHE, p.name)
    if not os.path.isdir(os.path.join(target, p.folder)):
        if p.language == "python":
            subprocess.run([sys.executable, "-m", "pip", "install", "-q", "--no-deps", "--target", target,
                            f"{p.source}=={p.version}"], check=True)
        else:
            os.makedirs(target, exist_ok=True)
            for command in (["init", "-q"], ["fetch", "-q", "--depth", "1", f"https://github.com/{p.source}",
                                             p.version], ["checkout", "-q", "FETCH_HEAD"]):
                subprocess.run(["git", "-C", target, *command], check=True)
    return os.path.join(target, p.folder)


def truth(p: Project, folder: str) -> dict:
    """The reference tool's answer, cached."""
    out = os.path.join(CACHE, p.name + ".json")
    if not os.path.exists(out):
        tool = [sys.executable, "truth_python.py"] if p.language == "python" else ["node", "truth_typescript.js"]
        subprocess.run([tool[0], os.path.join(HERE, tool[1]), folder, out], check=True)
    with open(out) as f:
        return json.load(f)


def build(files: List[str], folder: str):
    from streamrag.bridge import DeltaGraphBridge
    from streamrag.models import CodeChange
    bridge = DeltaGraphBridge()
    for file in files:
        with open(os.path.join(folder, file), encoding="utf-8") as f:
            bridge.process_change(CodeChange(file, "", f.read()))
    bridge.resolve_all_edges()
    return bridge.graph


def streamrag_calls(p: Project, graph) -> Set[Call]:
    """Call edges, with names written the way the reference writes them."""
    top_level = {(n.file_path, n.name) for n in graph.get_all_nodes() if n.type != "class"}

    def caller(node) -> str:
        if node.type in ("module_code", "import") or (p.language == "python" and node.type == "variable"):
            return "<module>"
        parts = node.name.split(".")
        if p.language == "python":
            return node.name
        if parts == ["default"]:
            return "<module>"
        if parts[-1] == "constructor" or (node.file_path, parts[0]) in top_level:
            return parts[0]
        return parts[min(1, len(parts) - 1)]

    return {((n.file_path, n.name if p.language == "python" else n.name.split(".")[-1]),
             (graph.get_node(e.source_id).file_path, caller(graph.get_node(e.source_id))))
            for n in graph.get_all_nodes() if n.type in ("function", "class")
            for e in graph.get_incoming_edges(n.id) if e.edge_type == "calls"}


def grep_calls(files: List[str], folder: str, wanted: Set[Tuple[str, str]]) -> Set[Call]:
    """Every `name(` in the project, generously credited to its exact enclosing function."""
    import ast
    from truth_python import enclosing, scopes
    hits: Dict[str, Set[Tuple[str, str]]] = {}
    for file in files:
        with open(os.path.join(folder, file), encoding="utf-8") as f:
            source = f.read()
        around = scopes(ast.parse(source))
        for number, line in enumerate(source.splitlines(), 1):
            for match in re.finditer(r"(?<!def )(?<!class )\b(\w+)\s*\(", line):
                hits.setdefault(match[1], set()).add((file, enclosing(around, number)))
    return {(d, c) for d in wanted for c in hits.get(d[1].split(".")[-1], ())}


def score(found: Set[Call], expected: Set[Call]) -> Tuple[float, float, float]:
    """Precision, recall, F1 over the definitions the reference saw called."""
    known = {d for d, _ in expected}
    found = {c for c in found if c[0] in known and c[0] != c[1]}
    right = len(found & expected)
    precision, recall = right / max(1, len(found)), right / max(1, len(expected))
    return precision, recall, 2 * precision * recall / max(1e-9, precision + recall)


def measure(p: Project) -> str:
    folder = fetch(p)
    reference = truth(p, folder)
    expected = {((a, b), (c, d)) for a, b, c, d in reference["calls"] if (a, b) != (c, d)}
    started = time.perf_counter()
    graph = build(reference["files"], folder)
    seconds = time.perf_counter() - started
    ours = score(streamrag_calls(p, graph), expected)
    row = f"{p.name:11}{'tuned' if p.tuned else 'held out':10}{len(expected):6} calls  {seconds:5.1f} s   " \
          f"StreamRAG P {ours[0]:.2f} R {ours[1]:.2f} F1 {ours[2]:.2f}"
    if p.language == "python":
        grep = score(grep_calls(reference["files"], folder, {d for d, _ in expected}), expected)
        row += f"   grep P {grep[0]:.2f} R {grep[1]:.2f} F1 {grep[2]:.2f}"
    return row


def main() -> None:
    chosen = [p for p in PROJECTS if len(sys.argv) < 2 or p.name in sys.argv[1:]]
    parsers = None
    if any(p.language == "typescript" for p in chosen):
        os.environ["HOME"] = tempfile.mkdtemp(prefix="srag-")  # Leave the user's own parser alone
        from streamrag.parsers.manager import ParserDaemonManager
        parsers = ParserDaemonManager(project_root=ROOT)
        if not parsers.start("typescript"):
            sys.exit("The TypeScript parser did not start. Is Node.js 18+ installed?")
    try:
        with ProcessPoolExecutor(max_workers=4) as pool:
            for row in pool.map(measure, chosen):
                print(row, flush=True)
    finally:
        if parsers:
            parsers.stop("typescript")


if __name__ == "__main__":
    main()
