"""TypeScript and JavaScript imports must lead to the exact definition."""

import os
import shutil
import subprocess
import time

import pytest

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "parsers/typescript/dist/server.js")

pytestmark = pytest.mark.skipif(not shutil.which("node"), reason="needs Node.js")


@pytest.fixture(scope="module", autouse=True)
def parser_daemon():
    """Run the shipped parser bundle, as the StreamRAG daemon does."""
    folder = os.path.expanduser("~/.claude/streamrag/parsers")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, "typescript.sock")
    process = subprocess.Popen(["node", SERVER, "--socket", path],
                               stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 15
    while not os.path.exists(path) and time.monotonic() < deadline:
        time.sleep(0.02)
    yield
    process.terminate()
    process.wait(timeout=5)
    if os.path.exists(path):
        os.unlink(path)


def callers(files, target_file, name):
    """(file, name) of everything calling a definition."""
    bridge = DeltaGraphBridge()
    for path, source in files.items():
        bridge.process_change(CodeChange(path, "", source))
    bridge.resolve_all_edges()
    graph = bridge.graph
    return {
        (graph.get_node(e.source_id).file_path, graph.get_node(e.source_id).name)
        for n in graph.get_nodes_by_name(name) if n.file_path == target_file and n.type != "import"
        for e in graph.get_incoming_edges(n.id) if e.edge_type == "calls"}


def test_same_name_in_two_modules_follows_the_import():
    files = {
        "a/node.ts": "export function parse() {}\n",
        "b/node.ts": "export function parse() {}\n",
        "b/use.ts": "import { parse } from '../a/node.js'\nexport function run() { parse() }\n",
    }
    assert callers(files, "a/node.ts", "parse") == {("b/use.ts", "run")}
    assert callers(files, "b/node.ts", "parse") == set()


def test_reexports_aliases_and_namespaces():
    files = {
        "lib/core.ts": "export const make = () => 1\nexport default function () {}\n",
        "lib/index.ts": "export * from './core'\nexport { make as build } from './core'\n",
        "one.ts": "import { make } from './lib'\nexport function one() { make() }\n",
        "two.ts": "import { build as b } from './lib/index.js'\nexport function two() { b() }\n",
        "three.ts": "import * as util from './lib'\nexport function three() { util.make() }\n",
        "four.ts": "import anything from './lib/core'\nexport function four() { anything() }\n",
    }
    assert callers(files, "lib/core.ts", "make") == {("one.ts", "one"), ("two.ts", "two"), ("three.ts", "three")}
    assert callers(files, "lib/core.ts", "default") == {("four.ts", "four")}


def test_methods_are_found_through_this_types_and_inheritance():
    files = {
        "base.ts": "export class Base { get(key: string) {} }\n",
        "store.ts": "import { Base } from './base'\nexport class Store extends Base {\n"
                    "  load() { this.get('a') }\n  again() { super.get('b') }\n}\n",
        "use.ts": "import { Store } from './store'\nclass View {\n  constructor(private store: Store) {}\n"
                  "  draw() { this.store.get('c') }\n}\n"
                  "export function main() { const s = new Store(); s.get('d') }\n",
    }
    assert callers(files, "base.ts", "Base.get") == {
        ("store.ts", "Store.load"), ("store.ts", "Store.again"), ("use.ts", "View.draw"), ("use.ts", "main")}
    assert callers(files, "store.ts", "Store") == {("use.ts", "main")}


def test_parameters_and_globals_are_not_project_functions():
    files = {
        "a.ts": "export function update() {}\n",
        "b.ts": "import x from 'react'\nexport function run(update: () => void) { update() }\n"
                "export function other() { missing() }\n",
        "c.ts": "export function missing() {}\n",
    }
    assert callers(files, "a.ts", "update") == set()
    assert callers(files, "c.ts", "missing") == set()


def test_script_level_calls_are_recorded():
    files = {"main.ts": "function start() {}\nstart()\n"}
    assert callers(files, "main.ts", "start") == {("main.ts", "__module__")}
