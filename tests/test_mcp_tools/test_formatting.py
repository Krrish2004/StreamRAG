"""Tests for LLM-optimized MCP output formatters."""

import pytest

from streamrag.models import GraphNode
from streamrag.mcp_tools.formatting import (
    fmt_node,
    fmt_callers,
    fmt_callees,
    fmt_file_deps,
    fmt_file_rdeps,
    fmt_impact,
    fmt_file_entities,
    fmt_path,
    fmt_dead_code,
    fmt_cycles,
    fmt_architecture,
    fmt_scope,
    truncate_results,
)


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------

def _node(
    name: str = "foo",
    node_type: str = "function",
    file_path: str = "src/main.py",
    line_start: int = 10,
    line_end: int = 20,
    node_id: str = "abc123",
) -> GraphNode:
    return GraphNode(
        id=node_id,
        type=node_type,
        name=name,
        file_path=file_path,
        line_start=line_start,
        line_end=line_end,
    )


# ===================================================================
# fmt_node
# ===================================================================

class TestFmtNode:
    def test_function_type(self):
        node = _node(name="process", node_type="function", file_path="app.py", line_start=5)
        result = fmt_node(node)
        assert result == "process (fn, app.py:5)"

    def test_class_type(self):
        node = _node(name="MyClass", node_type="class", file_path="models.py", line_start=1)
        result = fmt_node(node)
        assert result == "MyClass (cls, models.py:1)"

    def test_method_abbreviated_as_fn(self):
        node = _node(name="do_thing", node_type="method", file_path="a.py", line_start=42)
        assert fmt_node(node) == "do_thing (fn, a.py:42)"

    def test_import_type(self):
        node = _node(name="os", node_type="import", file_path="x.py", line_start=1)
        assert fmt_node(node) == "os (imp, x.py:1)"

    def test_variable_type(self):
        node = _node(name="count", node_type="variable", file_path="x.py", line_start=3)
        assert fmt_node(node) == "count (var, x.py:3)"

    def test_constant_type(self):
        node = _node(name="MAX", node_type="constant", file_path="x.py", line_start=1)
        assert fmt_node(node) == "MAX (const, x.py:1)"

    def test_interface_type(self):
        node = _node(name="IFoo", node_type="interface", file_path="x.ts", line_start=5)
        assert fmt_node(node) == "IFoo (iface, x.ts:5)"

    def test_type_alias_type(self):
        node = _node(name="Config", node_type="type_alias", file_path="x.ts", line_start=2)
        assert fmt_node(node) == "Config (type, x.ts:2)"

    def test_enum_type(self):
        node = _node(name="Color", node_type="enum", file_path="x.rs", line_start=8)
        assert fmt_node(node) == "Color (enum, x.rs:8)"

    def test_module_type(self):
        node = _node(name="utils", node_type="module", file_path="utils.py", line_start=1)
        assert fmt_node(node) == "utils (mod, utils.py:1)"

    def test_decorator_type(self):
        node = _node(name="cache", node_type="decorator", file_path="d.py", line_start=3)
        assert fmt_node(node) == "cache (dec, d.py:3)"

    def test_property_type(self):
        node = _node(name="value", node_type="property", file_path="p.py", line_start=7)
        assert fmt_node(node) == "value (prop, p.py:7)"

    def test_unknown_type_passes_through(self):
        node = _node(name="x", node_type="widget", file_path="w.py", line_start=1)
        assert fmt_node(node) == "x (widget, w.py:1)"


# ===================================================================
# fmt_callers
# ===================================================================

class TestFmtCallers:
    def test_no_callers(self):
        target = _node(name="handle", file_path="srv.py", line_start=10)
        result = fmt_callers(target, [])
        assert result == "handle (fn, srv.py:10) <- (none)"

    def test_single_caller(self):
        target = _node(name="handle", file_path="srv.py", line_start=10)
        caller = _node(name="main", file_path="app.py", line_start=50)
        result = fmt_callers(target, [(caller, "calls")])
        assert result == "handle (fn, srv.py:10) <- app.py:main:50"

    def test_multiple_callers(self):
        target = _node(name="handle", file_path="srv.py", line_start=10)
        c1 = _node(name="main", file_path="app.py", line_start=50, node_id="c1")
        c2 = _node(name="run", file_path="cli.py", line_start=5, node_id="c2")
        result = fmt_callers(target, [(c1, "calls"), (c2, "calls")])
        assert "<-" in result
        assert "app.py:main:50" in result
        assert "cli.py:run:5" in result
        # Small count stays inline
        assert "\n" not in result

    def test_many_callers_multiline(self):
        target = _node(name="util", file_path="lib.py", line_start=1)
        callers = [
            (_node(name=f"fn{i}", file_path=f"f{i}.py", line_start=i, node_id=f"id{i}"), "calls")
            for i in range(10)
        ]
        result = fmt_callers(target, callers)
        # Multi-line format for >5 callers
        assert "\n" in result
        assert "10 callers:" in result
        assert "  f0.py:fn0:0" in result

    def test_dedup_callers(self):
        target = _node(name="handle", file_path="srv.py", line_start=10)
        c1 = _node(name="main", file_path="app.py", line_start=50, node_id="dup")
        c2 = _node(name="main", file_path="app.py", line_start=50, node_id="dup")
        result = fmt_callers(target, [(c1, "calls"), (c2, "imports")])
        # Duplicates removed — only one "main"
        assert result.count("app.py:main:50") == 1


# ===================================================================
# fmt_callees
# ===================================================================

class TestFmtCallees:
    def test_no_callees(self):
        target = _node(name="init", file_path="a.py", line_start=1)
        result = fmt_callees(target, [])
        assert result == "init (fn, a.py:1) -> (none)"

    def test_single_callee(self):
        target = _node(name="init", file_path="a.py", line_start=1)
        callee = _node(name="setup", file_path="b.py", line_start=20)
        result = fmt_callees(target, [(callee, "calls")])
        assert result == "init (fn, a.py:1) -> b.py:setup:20"

    def test_multiple_callees(self):
        target = _node(name="init", file_path="a.py", line_start=1)
        c1 = _node(name="setup", file_path="b.py", line_start=20, node_id="c1")
        c2 = _node(name="validate", file_path="c.py", line_start=30, node_id="c2")
        result = fmt_callees(target, [(c1, "calls"), (c2, "calls")])
        assert "->" in result
        assert "b.py:setup:20" in result
        assert "c.py:validate:30" in result
        # Small count stays inline
        assert "\n" not in result

    def test_many_callees_multiline(self):
        target = _node(name="main", file_path="app.py", line_start=1)
        callees = [
            (_node(name=f"fn{i}", file_path=f"f{i}.py", line_start=i, node_id=f"id{i}"), "calls")
            for i in range(8)
        ]
        result = fmt_callees(target, callees)
        assert "\n" in result
        assert "8 callees:" in result

    def test_dedup_callees(self):
        target = _node(name="init", file_path="a.py", line_start=1)
        c1 = _node(name="setup", file_path="b.py", line_start=20, node_id="dup")
        c2 = _node(name="setup", file_path="b.py", line_start=20, node_id="dup")
        result = fmt_callees(target, [(c1, "calls"), (c2, "imports")])
        assert result.count("b.py:setup:20") == 1


# ===================================================================
# fmt_file_deps
# ===================================================================

class TestFmtFileDeps:
    def test_no_deps(self):
        result = fmt_file_deps("main.py", [])
        assert result == "main.py imports: (none)"

    def test_single_dep(self):
        result = fmt_file_deps("main.py", ["utils.py"])
        assert "main.py imports:" in result
        assert "  utils.py" in result

    def test_multiple_deps(self):
        result = fmt_file_deps("main.py", ["utils.py", "config.py", "db.py"])
        lines = result.split("\n")
        assert lines[0] == "main.py imports:"
        assert lines[1] == "  utils.py"
        assert lines[2] == "  config.py"
        assert lines[3] == "  db.py"


# ===================================================================
# fmt_file_rdeps
# ===================================================================

class TestFmtFileRdeps:
    def test_no_rdeps(self):
        result = fmt_file_rdeps("utils.py", [], depth=2)
        assert result == "utils.py imported-by (depth=2): (none)"

    def test_with_rdeps(self):
        result = fmt_file_rdeps("utils.py", ["main.py", "cli.py"], depth=1)
        lines = result.split("\n")
        assert lines[0] == "utils.py imported-by (depth=1):"
        assert "  main.py" in lines
        assert "  cli.py" in lines

    def test_depth_in_header(self):
        result = fmt_file_rdeps("x.py", ["y.py"], depth=5)
        assert "depth=5" in result


# ===================================================================
# fmt_impact
# ===================================================================

class TestFmtImpact:
    def test_low_risk(self):
        result = fmt_impact("foo", "a.py", ["bar"], [])
        assert "risk=LOW" in result
        assert "direct (1): bar" in result
        assert "transitive (0): (none)" in result

    def test_medium_risk_via_total(self):
        # 2 direct + 1 transitive = 3 total -> MEDIUM
        result = fmt_impact("foo", "a.py", ["bar", "baz"], ["qux"])
        assert "risk=MEDIUM" in result

    def test_high_risk(self):
        # 3+ direct -> HIGH
        result = fmt_impact("foo", "a.py", ["a", "b", "c"], ["d"])
        assert "risk=HIGH" in result
        assert "direct (3): a, b, c" in result
        assert "transitive (1): d" in result

    def test_no_deps(self):
        result = fmt_impact("foo", "a.py", [], [])
        assert "risk=LOW" in result
        assert "direct (0): (none)" in result
        assert "transitive (0): (none)" in result

    def test_header_format(self):
        result = fmt_impact("process", "srv.py", ["x"], [])
        assert result.startswith("IMPACT process (srv.py)")

    def test_medium_risk_boundary(self):
        # 1 direct + 2 transitive = 3 total -> MEDIUM
        result = fmt_impact("f", "a.py", ["x"], ["y", "z"])
        assert "risk=MEDIUM" in result

    def test_high_overrides_medium(self):
        # 3 direct + 1 transitive = 4 total, but 3 direct -> HIGH
        result = fmt_impact("f", "a.py", ["a", "b", "c"], ["d"])
        assert "risk=HIGH" in result


# ===================================================================
# fmt_file_entities
# ===================================================================

class TestFmtFileEntities:
    def test_empty_file(self):
        result = fmt_file_entities("empty.py", [])
        assert result == "empty.py: (empty)"

    def test_single_entity_no_relations(self):
        node = _node(name="main", file_path="app.py", line_start=1)
        result = fmt_file_entities("app.py", [(node, [], [])])
        assert "app.py (1 entities):" in result
        assert "main (fn, L1)" in result

    def test_entity_with_callers_and_callees(self):
        node = _node(name="process", file_path="srv.py", line_start=10)
        caller = _node(name="handle", file_path="api.py", line_start=5)
        callee = _node(name="save", file_path="db.py", line_start=20)
        result = fmt_file_entities(
            "srv.py",
            [(node, [(caller, "calls")], [(callee, "calls")])],
        )
        assert "<- handle" in result
        assert "-> save" in result

    def test_multiple_entities(self):
        n1 = _node(name="foo", file_path="x.py", line_start=1)
        n2 = _node(name="bar", node_type="class", file_path="x.py", line_start=10)
        result = fmt_file_entities("x.py", [(n1, [], []), (n2, [], [])])
        assert "x.py (2 entities):" in result
        assert "foo (fn, L1)" in result
        assert "bar (cls, L10)" in result


# ===================================================================
# fmt_path
# ===================================================================

class TestFmtPath:
    def test_no_path(self):
        result = fmt_path("A", "B", [])
        assert result == "path A -> B: no path found"

    def test_single_hop(self):
        n1 = _node(name="A", file_path="a.py", line_start=1)
        n2 = _node(name="B", file_path="b.py", line_start=5)
        result = fmt_path("A", "B", [n1, n2])
        assert "1 hops" in result
        assert "1. A (fn, a.py:1)" in result
        assert "-[calls]->" in result
        assert "2. B (fn, b.py:5)" in result

    def test_multi_hop(self):
        n1 = _node(name="A", file_path="a.py", line_start=1)
        n2 = _node(name="B", file_path="b.py", line_start=5)
        n3 = _node(name="C", file_path="c.py", line_start=10)
        result = fmt_path("A", "C", [n1, n2, n3])
        assert "2 hops" in result
        assert "1. A (fn, a.py:1)" in result
        assert "2. B (fn, b.py:5)" in result
        assert "3. C (fn, c.py:10)" in result

    def test_same_node(self):
        n1 = _node(name="A", file_path="a.py", line_start=1)
        result = fmt_path("A", "A", [n1])
        assert "0 hops" in result


# ===================================================================
# fmt_dead_code
# ===================================================================

class TestFmtDeadCode:
    def test_no_dead_code(self):
        result = fmt_dead_code([])
        assert result == "dead code (0): none found"

    def test_single_dead_node(self):
        node = _node(name="unused_fn", file_path="old.py", line_start=5)
        result = fmt_dead_code([node])
        assert "dead code (1):" in result
        assert "  unused_fn (fn, old.py:5)" in result

    def test_multiple_dead_nodes(self):
        nodes = [
            _node(name="a", file_path="x.py", line_start=1),
            _node(name="B", node_type="class", file_path="y.py", line_start=10),
        ]
        result = fmt_dead_code(nodes)
        assert "dead code (2):" in result
        lines = result.split("\n")
        assert len(lines) == 3  # header + 2 nodes
        assert "a (fn, x.py:1)" in lines[1]
        assert "B (cls, y.py:10)" in lines[2]


# ===================================================================
# fmt_cycles
# ===================================================================

class TestFmtCycles:
    def test_no_cycles(self):
        result = fmt_cycles([])
        assert result == "cycles (0): none found"

    def test_single_cycle(self):
        result = fmt_cycles([["a.py", "b.py", "a.py"]])
        assert "cycles (1):" in result
        assert "  a.py -> b.py -> a.py" in result

    def test_multiple_cycles(self):
        cycles = [
            ["a.py", "b.py", "a.py"],
            ["x.py", "y.py", "z.py", "x.py"],
        ]
        result = fmt_cycles(cycles)
        assert "cycles (2):" in result
        lines = result.split("\n")
        assert len(lines) == 3
        assert "a.py -> b.py -> a.py" in lines[1]
        assert "x.py -> y.py -> z.py -> x.py" in lines[2]


# ===================================================================
# fmt_architecture
# ===================================================================

class TestFmtArchitecture:
    def test_basic(self):
        result = fmt_architecture(
            total_nodes=100,
            total_edges=200,
            total_files=10,
            top_modules=[("core", 50), ("utils", 30)],
            entry_points=["main", "cli"],
            hot_spots=[("process", 15), ("handle", 12)],
        )
        assert "architecture: 100 nodes, 200 edges, 10 files" in result
        assert "top modules: core (50), utils (30)" in result
        assert "entry points: main, cli" in result
        assert "hot spots: process (15 refs), handle (12 refs)" in result

    def test_empty_fields(self):
        result = fmt_architecture(
            total_nodes=0,
            total_edges=0,
            total_files=0,
            top_modules=[],
            entry_points=[],
            hot_spots=[],
        )
        assert "0 nodes, 0 edges, 0 files" in result
        assert "top modules: (none)" in result
        assert "entry points: (none)" in result
        assert "hot spots: (none)" in result

    def test_partial_data(self):
        result = fmt_architecture(
            total_nodes=5,
            total_edges=3,
            total_files=2,
            top_modules=[("api", 5)],
            entry_points=[],
            hot_spots=[("foo", 3)],
        )
        assert "top modules: api (5)" in result
        assert "entry points: (none)" in result
        assert "hot spots: foo (3 refs)" in result


# ===================================================================
# fmt_scope
# ===================================================================

class TestFmtScope:
    def test_no_files(self):
        result = fmt_scope("add auth", [])
        assert result == 'scope "add auth": no relevant files found'

    def test_single_file(self):
        result = fmt_scope("fix bug", [("auth.py", 0.9, "contains login logic")])
        assert 'scope "fix bug" (1 files):' in result
        assert "  auth.py (0.9) contains login logic" in result

    def test_multiple_files(self):
        files = [
            ("auth.py", 0.95, "auth logic"),
            ("db.py", 0.7, "user storage"),
            ("routes.py", 0.5, "login endpoint"),
        ]
        result = fmt_scope("add SSO", files)
        assert '(3 files):' in result
        lines = result.split("\n")
        assert len(lines) == 4  # header + 3 files
        assert "auth.py (0.9)" in lines[1] or "auth.py (1.0)" in lines[1]

    def test_score_formatting(self):
        result = fmt_scope("task", [("a.py", 1.0, "reason")])
        assert "a.py (1.0)" in result


# ===================================================================
# truncate_results
# ===================================================================

class TestTruncateResults:
    def test_under_limit(self):
        items = ["a", "b", "c"]
        result = truncate_results(items, max_items=5)
        assert result == ["a", "b", "c"]

    def test_at_limit(self):
        items = ["a", "b", "c"]
        result = truncate_results(items, max_items=3)
        assert result == ["a", "b", "c"]

    def test_over_limit(self):
        items = [f"item{i}" for i in range(35)]
        result = truncate_results(items, max_items=30)
        assert len(result) == 31  # 30 items + "... and 5 more"
        assert result[-1] == "... and 5 more"
        assert result[0] == "item0"
        assert result[29] == "item29"

    def test_default_max(self):
        items = [f"x{i}" for i in range(50)]
        result = truncate_results(items)
        assert len(result) == 31
        assert result[-1] == "... and 20 more"

    def test_empty_list(self):
        result = truncate_results([])
        assert result == []

    def test_returns_copy(self):
        items = ["a", "b"]
        result = truncate_results(items)
        result.append("c")
        assert len(items) == 2  # original unchanged

    def test_just_one_over(self):
        items = [f"x{i}" for i in range(31)]
        result = truncate_results(items, max_items=30)
        assert len(result) == 31
        assert result[-1] == "... and 1 more"


# ===================================================================
# Dead code truncation
# ===================================================================

class TestDeadCodeTruncation:
    def test_truncates_at_30(self):
        nodes = [
            _node(name=f"fn{i}", file_path=f"f{i}.py", line_start=i, node_id=f"id{i}")
            for i in range(50)
        ]
        result = fmt_dead_code(nodes)
        assert "dead code (50):" in result
        assert "... and 20 more" in result
        # Header + 30 items + overflow = 32 lines
        lines = result.split("\n")
        assert len(lines) == 32


# ===================================================================
# Cycles truncation
# ===================================================================

class TestCyclesTruncation:
    def test_truncates_at_20(self):
        cycles = [[f"a{i}.py", f"b{i}.py", f"a{i}.py"] for i in range(30)]
        result = fmt_cycles(cycles)
        assert "cycles (30):" in result
        assert "... and 10 more" in result


# ===================================================================
# Impact truncation
# ===================================================================

class TestImpactTruncation:
    def test_direct_truncates_at_20(self):
        direct = [f"file{i}.py" for i in range(25)]
        result = fmt_impact("target", "t.py", direct, [])
        assert "direct (25):" in result
        assert "... and 5 more" in result

    def test_transitive_truncates_at_20(self):
        trans = [f"file{i}.py" for i in range(30)]
        result = fmt_impact("target", "t.py", ["a.py"], trans)
        assert "transitive (30):" in result
        assert "... and 10 more" in result


# ===================================================================
# File entities truncation and dedup
# ===================================================================

class TestFileEntitiesTruncation:
    def test_entity_callers_dedup(self):
        node = _node(name="foo", file_path="a.py", line_start=1, node_id="n1")
        # Same caller name from different edges
        c1 = _node(name="bar", file_path="b.py", line_start=5, node_id="c1")
        c2 = _node(name="bar", file_path="c.py", line_start=10, node_id="c2")
        result = fmt_file_entities("a.py", [(node, [(c1, "calls"), (c2, "calls")], [])])
        # "bar" should appear only once (deduped by name)
        line = result.split("\n")[1]
        assert line.count("bar") == 1

    def test_entity_callers_cap_at_8(self):
        node = _node(name="foo", file_path="a.py", line_start=1, node_id="n1")
        callers = [
            (_node(name=f"caller{i}", file_path=f"f{i}.py", line_start=i, node_id=f"c{i}"), "calls")
            for i in range(12)
        ]
        result = fmt_file_entities("a.py", [(node, callers, [])])
        assert "+4" in result  # 12 - 8 = 4 overflow

    def test_entities_truncate_at_50(self):
        entities = [
            (_node(name=f"fn{i}", file_path="big.py", line_start=i, node_id=f"id{i}"), [], [])
            for i in range(60)
        ]
        result = fmt_file_entities("big.py", entities)
        assert "60 entities" in result
        assert "... and 10 more entities" in result


def test_callers_come_before_import_lines():
    """Regression: import lines used to fill the list and hide real callers."""
    def node(i, kind, path):
        return GraphNode(id=f"{kind}{i}{path}", type=kind, name=f"{kind}_{i}", file_path=path,
                         line_start=i, line_end=i, properties={})
    imports = [(node(i, "import", f"f{i}.py"), "imports") for i in range(40)]
    calls = [(node(i, "function", f"f{i}.py"), "calls") for i in range(28)]
    text = fmt_callers(node(1, "function", "lib.py"), imports + calls)
    assert "<- 28 callers:" in text
    assert text.count("function_") == 29  # 28 callers and the header
    assert "not called in 12 more files" in text
