"""Call resolution on the import and typing patterns real projects use."""

import json
import random

import pytest

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange
from streamrag.storage.memory import deserialize_graph, serialize_graph


def build(files, bulk=False):
    bridge = DeltaGraphBridge()
    bridge._bulk_loading = bulk
    for path, source in files.items():
        bridge.process_change(CodeChange(path, "", source))
    bridge._bulk_loading = False
    bridge.resolve_all_edges()
    return bridge


def edit(bridge, path, new):
    bridge.process_change(CodeChange(path, bridge._file_contents.get(path, ""), new))


def callers(bridge, name, file_path=None):
    graph = bridge.graph
    return {
        graph.get_node(edge.source_id).name
        for node in graph.get_nodes_by_name(name)
        if node.type in ("function", "class") and file_path in (None, node.file_path)
        for edge in graph.get_incoming_edges(node.id) if edge.edge_type == "calls"
    }


def test_relative_import_of_module_named_like_stdlib():
    bridge = build({
        "pkg/__init__.py": "",
        "pkg/types.py": "class Url:\n    pass\n",
        "pkg/client.py": "from .types import Url\n\ndef send():\n    return Url()\n",
    })
    assert callers(bridge, "Url") == {"send"}


def test_project_may_itself_be_a_well_known_package():
    bridge = build({
        "httpx/_client.py": "class Client:\n    def go(self):\n        pass\n",
        "httpx/_api.py": "from httpx._client import Client\n\ndef get():\n    Client().go()\n",
        "tests/test_api.py": "from httpx._client import Client\n\ndef test_it():\n    Client()\n",
    })
    assert callers(bridge, "Client") == {"get", "test_it"}
    assert callers(bridge, "Client.go") == {"get"}


def test_constructor_links_to_class_not_to_import_line():
    bridge = build({
        "text.py": "class Text:\n    pass\n",
        "view.py": "def render():\n    from text import Text\n    return Text()\n",
    })
    assert callers(bridge, "Text") == {"render"}


def test_super_and_inherited_methods():
    bridge = build({
        "base.py": "class Base:\n    def __init__(self):\n        pass\n    def save(self):\n        pass\n",
        "child.py": (
            "from base import Base\n\nclass Child(Base):\n"
            "    def __init__(self):\n        super().__init__()\n"
            "    def commit(self):\n        self.save()\n"),
    })
    assert callers(bridge, "Base.__init__") == {"Child.__init__"}
    assert callers(bridge, "Base.save") == {"Child.commit"}


@pytest.mark.parametrize("annotation", ["Store", "'Store'", "Optional[Store]", "Store | None"])
def test_instance_attribute_types(annotation):
    bridge = build({
        "store.py": "class Store:\n    def get(self):\n        pass\n",
        "svc.py": (
            "from typing import Optional\nfrom store import Store\n\nclass Service:\n"
            f"    def __init__(self, store: {annotation}):\n        self.store = store\n"
            "    def read(self):\n        return self.store.get()\n"),
    })
    assert callers(bridge, "Store.get") == {"Service.read"}


def test_import_alias():
    bridge = build({
        "a.py": "def work():\n    pass\n",
        "b.py": "from a import work as do_it\n\ndef run_all():\n    do_it()\n",
    })
    assert callers(bridge, "work") == {"run_all"}


def test_calling_a_parameter_is_not_a_project_call():
    bridge = build({
        "ws.py": "class WebSocket:\n    def dispatch_all(self):\n        pass\n\ndef handler():\n    pass\n",
        "app.py": "def app(handler):\n    def inner():\n        handler()\n    handler()\n",
    })
    assert callers(bridge, "handler") == set()


def test_module_level_calls_outside_bare_expressions():
    bridge = build({
        "cfg.py": "def load():\n    pass\n",
        "main.py": "from cfg import load\n\nif True:\n    CONFIG = load()\n",
    })
    assert callers(bridge, "load") == {"__module__"}


# -- staying correct across edits -------------------------------------------

SOURCE = "def helper():\n    return 1\n\ndef target():\n    return helper()\n"


def line_of(bridge, name):
    return bridge.graph.get_nodes_by_name(name)[0].line_start


def test_line_numbers_follow_edits_above():
    bridge = build({"a.py": SOURCE})
    edit(bridge, "a.py", "# one\n# two\n" + SOURCE)
    assert (line_of(bridge, "helper"), line_of(bridge, "target")) == (3, 6)
    edit(bridge, "a.py", SOURCE.replace("return 1", "x = 1\n    return x"))
    assert line_of(bridge, "target") == 5


def test_deleted_function_leaves_graph_after_cache_eviction():
    bridge = build({"a.py": SOURCE})
    bridge._file_contents.clear()
    edit(bridge, "a.py", "def helper():\n    return 1\n")
    assert not bridge.graph.get_nodes_by_name("target")
    assert bridge.graph.get_nodes_by_name("helper")


def test_callers_relinked_when_function_returns():
    lib = "def work():\n    pass\n"
    bridge = build({"lib.py": lib, "use.py": "from lib import work\n\ndef go():\n    work()\n"})
    edit(bridge, "lib.py", "X = 1\n")
    assert callers(bridge, "work") == set()
    edit(bridge, "lib.py", lib)
    assert callers(bridge, "work") == {"go"}


def test_caller_indexed_before_target():
    bridge = DeltaGraphBridge()
    edit(bridge, "use.py", "from lib import work\n\ndef go():\n    work()\n")
    edit(bridge, "lib.py", "def work():\n    pass\n")
    assert callers(bridge, "work") == {"go"}


def call_edges(bridge):
    graph = bridge.graph
    def key(node_id):
        node = graph.get_node(node_id)
        return node.file_path, node.name
    return {(key(e.source_id), key(e.target_id))
            for e in graph.get_all_edges() if e.edge_type == "calls"}


@pytest.mark.parametrize("seed", range(12))
def test_random_edits_match_a_fresh_index(seed):
    """After any edit sequence the graph equals one built from scratch."""
    rng = random.Random(seed)

    def module(i):
        other = rng.randrange(6)
        body = [f"from m{other} import f{other}_{rng.randrange(4)}, C{other}"]
        for j in rng.sample(range(4), rng.randrange(1, 5)):
            body.append(f"def f{i}_{j}():\n    f{other}_{rng.randrange(4)}()\n    C{other}().run_it()")
        if rng.random() < 0.8:
            body.append(f"class C{i}:\n    def run_it(self):\n        self.other()\n    def other(self):\n        pass")
        rng.shuffle(body)
        return "\n\n".join(body) + "\n"

    files = {f"m{i}.py": module(i) for i in range(6)}
    bridge = build(files, bulk=True)
    for _ in range(15):
        i = rng.randrange(6)
        files[f"m{i}.py"] = module(i)
        if rng.random() < 0.3:
            bridge._file_contents.clear()  # as if evicted
        if rng.random() < 0.2:  # daemon restart
            bridge = deserialize_graph(json.loads(json.dumps(serialize_graph(bridge))))
        edit(bridge, f"m{i}.py", files[f"m{i}.py"])
    fresh = build(files)
    assert call_edges(bridge) == call_edges(fresh)
    lines = lambda b: {(n.file_path, n.type, n.name): n.line_start for n in b.graph.get_all_nodes()}
    assert lines(bridge) == lines(fresh)
