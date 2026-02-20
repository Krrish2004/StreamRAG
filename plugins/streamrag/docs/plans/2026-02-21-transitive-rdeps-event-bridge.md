# Transitive rdeps + Tauri Event Bridge Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Fix remaining benchmark failures by adding transitive rdeps (multi-hop reverse dependencies) and cross-language Tauri event bridge (Rust emit ↔ TS listen).

**Architecture:** Reuse existing `get_affected_files_structured()` BFS for transitive rdeps. Add IPC string extraction to Rust AST extractor and a new `TauriEventResolver` convention resolver for event bridging. Both Python and Rust CLI implementations updated.

**Tech Stack:** Python (pytest, tree-sitter), Rust (serde_json, BTreeSet), StreamRAG bridge/graph/extractor framework.

---

### Task 1: Transitive rdeps — Python `cmd_rdeps()` with `--depth` flag

**Files:**
- Modify: `scripts/query_graph.py:241-269` (cmd_rdeps function)
- Modify: `scripts/query_graph.py:4` (usage docstring, add --depth to rdeps line)
- Test: `tests/test_query_script.py`

**Step 1: Write the failing tests**

Add to `tests/test_query_script.py`:

```python
def test_cmd_rdeps_depth_2(capsys):
    """rdeps --depth 2 shows transitive (2-hop) reverse dependencies."""
    bridge = DeltaGraphBridge()
    # Chain: api.py → service.py → models.py (2 hops from models.py)
    bridge.process_change(CodeChange("models.py", "", (
        "class User:\n"
        "    pass\n"
    )))
    bridge.process_change(CodeChange("service.py", "", (
        "from models import User\n\n"
        "def get_user(uid):\n"
        "    return User()\n"
    )))
    bridge.process_change(CodeChange("api.py", "", (
        "from service import get_user\n\n"
        "def handle_request():\n"
        "    get_user(1)\n"
    )))
    cmd_rdeps(bridge, ["models.py", "--depth", "2"])
    captured = capsys.readouterr()
    # api.py depends on service.py which depends on models.py → 2-hop
    assert "service.py" in captured.out  # direct (hop 1)
    assert "api.py" in captured.out      # transitive (hop 2)


def test_cmd_rdeps_depth_1_default(capsys):
    """rdeps without --depth flag keeps default 1-hop behavior."""
    bridge = _make_bridge()
    cmd_rdeps(bridge, ["models.py"])
    captured = capsys.readouterr()
    # service.py imports from models.py (direct)
    assert "service.py" in captured.out
    # api.py imports from service.py, NOT directly from models.py
    # With depth 1, api.py should NOT appear (it's 2 hops away)
    # Note: api.py may appear if it has a direct edge to models.py via import resolution
    assert "Reverse dependencies" in captured.out
```

**Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_query_script.py::test_cmd_rdeps_depth_2 -xvs`
Expected: FAIL — `cmd_rdeps` doesn't accept `--depth` argument

**Step 3: Implement `cmd_rdeps` with `--depth` flag**

Replace `cmd_rdeps` in `scripts/query_graph.py:241-269`:

```python
def cmd_rdeps(bridge, args):
    """Show reverse file dependencies (what files depend on this file?)."""
    if not args:
        print("Usage: query_graph.py rdeps <file> [--depth N]")
        return

    # Parse --depth flag
    depth = 1
    filtered_args = []
    i = 0
    while i < len(args):
        if args[i] == "--depth" and i + 1 < len(args):
            try:
                depth = int(args[i + 1])
            except ValueError:
                depth = 1
            i += 2
        else:
            filtered_args.append(args[i])
            i += 1

    if not filtered_args:
        print("Usage: query_graph.py rdeps <file> [--depth N]")
        return

    file_path = filtered_args[0]
    nodes = bridge.graph.get_nodes_by_file(file_path)
    if not nodes:
        for fp in set(n.file_path for n in bridge.graph._nodes.values()):
            if fp.endswith(file_path) or file_path in fp:
                nodes = bridge.graph.get_nodes_by_file(fp)
                file_path = fp
                break
    if not nodes:
        print(f"No entities found in '{filtered_args[0]}'")
        return

    if depth <= 1:
        # Original 1-hop behavior
        rdeps = set()
        for node in nodes:
            for edge in bridge.graph.get_incoming_edges(node.id):
                source = bridge.graph.get_node(edge.source_id)
                if source and source.file_path != file_path:
                    rdeps.add((source.file_path, edge.edge_type))

        print(f"\nReverse dependencies of {file_path}:")
        if not rdeps:
            print("  (none)")
        for dep_file, edge_type in sorted(rdeps):
            print(f"  <-- {dep_file} ({edge_type})")
    else:
        # Multi-hop using get_affected_files_structured
        all_direct = set()
        all_transitive = set()
        for node in nodes:
            result = bridge.get_affected_files_structured(
                file_path, node.name, max_depth=depth,
            )
            all_direct.update(result.get("direct", []))
            all_transitive.update(result.get("transitive", []))
        # Remove any overlap (direct takes priority)
        all_transitive -= all_direct

        print(f"\nReverse dependencies of {file_path} (depth={depth}):")
        if not all_direct and not all_transitive:
            print("  (none)")
        if all_direct:
            print("  Direct:")
            for dep_file in sorted(all_direct):
                print(f"    <-- {dep_file}")
        if all_transitive:
            print("  Transitive:")
            for dep_file in sorted(all_transitive):
                print(f"    <-- {dep_file}")
```

Also update the usage docstring at line 14:
```
    query_graph.py rdeps <file> [--depth N] — Reverse file dependencies
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_query_script.py -xvs -k rdeps`
Expected: PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 6: Commit**

```bash
git add scripts/query_graph.py tests/test_query_script.py
git commit -m "feat(rdeps): add --depth flag for transitive reverse dependencies"
```

---

### Task 2: Transitive rdeps — Context injection hook

**Files:**
- Modify: `hooks/scripts/pre_user_prompt.py:284-288` (_execute_command rdeps dispatch)
- Test: `tests/test_hooks.py`

**Step 1: Write the failing test**

Add to `tests/test_hooks.py` (or create a focused test):

```python
def test_rdeps_context_injection_uses_depth_2(capsys, monkeypatch):
    """When pre_user_prompt executes rdeps, it should use --depth 2."""
    # This test verifies the hook passes depth 2 to rdeps command
    from hooks.scripts.pre_user_prompt import _execute_command
    bridge = _make_bridge_with_chain()  # models → service → api (2 hops)

    output = _execute_command(bridge, "rdeps", ["models.py"], budget=2000)
    assert output is not None
    # With depth 2, transitive deps should be included
    assert "api.py" in output or "Transitive" in output
```

Note: If `_execute_command` doesn't directly support depth, the fix is to modify the `_fallback_handle` function to pass `--depth 2` when it runs rdeps via `_execute_command`.

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_hooks.py -xvs -k rdeps_context`
Expected: FAIL — rdeps output only shows 1-hop

**Step 3: Modify `_execute_command` to pass depth for rdeps**

In `hooks/scripts/pre_user_prompt.py`, find `_fallback_handle` (line 269-298). When the classified command is "rdeps", append `--depth 2` to the args:

```python
    result = classify_explore_prompt(user_prompt)
    if result is not None:
        command, args = result
        # Enhance rdeps with depth 2 for transitive coverage
        if command == "rdeps":
            args = list(args) + ["--depth", "2"]
        output = _execute_command(bridge, command, args, budget=budget)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_hooks.py -xvs -k rdeps`
Expected: PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 6: Commit**

```bash
git add hooks/scripts/pre_user_prompt.py tests/test_hooks.py
git commit -m "feat(hooks): pass --depth 2 to rdeps in context injection"
```

---

### Task 3: Transitive rdeps — Rust `cmd_rdeps` with depth parameter

**Files:**
- Modify: `rust/crates/streamrag-query/src/commands.rs:50-67` (QueryCommand enum)
- Modify: `rust/crates/streamrag-query/src/commands.rs:288-323` (cmd_rdeps function)
- Modify: `rust/crates/streamrag-query/src/commands.rs:853-873` (execute dispatch)
- Test: `rust/crates/streamrag-query/src/commands.rs:976` (existing test)

**Step 1: Update QueryCommand enum**

Change `Rdeps(String)` to include optional depth:

```rust
Rdeps(String, Option<u32>),  // file, optional depth
```

**Step 2: Update execute dispatch**

```rust
QueryCommand::Rdeps(file, depth) => cmd_rdeps(graph, bridge, file, *depth),
```

**Step 3: Update cmd_rdeps to accept bridge + depth**

```rust
fn cmd_rdeps(
    graph: &LiquidGraph,
    bridge: &DeltaGraphBridge,
    file_arg: &str,
    depth: Option<u32>,
) -> QueryResult {
    let file_path = match resolve_file_path(graph, file_arg) {
        Some(fp) => fp,
        None => {
            return QueryResult {
                command: "rdeps".to_string(),
                data: json!({"error": format!("No entities found in '{}'", file_arg)}),
            }
        }
    };

    let max_depth = depth.unwrap_or(1);

    if max_depth <= 1 {
        // Original 1-hop behavior
        let nodes = graph.get_nodes_by_file(&file_path);
        let mut rdeps: BTreeSet<(String, String)> = BTreeSet::new();
        for node in &nodes {
            for edge in graph.get_incoming_edges(&node.id) {
                if let Some(source) = graph.get_node(&edge.source_id) {
                    if source.file_path != file_path {
                        rdeps.insert((
                            source.file_path.clone(),
                            edge.edge_type.as_str().to_string(),
                        ));
                    }
                }
            }
        }
        let rdep_list: Vec<serde_json::Value> = rdeps
            .iter()
            .map(|(f, et)| json!({"file": f, "edge_type": et}))
            .collect();
        QueryResult {
            command: "rdeps".to_string(),
            data: json!({"file": file_path, "reverse_dependencies": rdep_list}),
        }
    } else {
        // Multi-hop using bridge.get_affected_files()
        let nodes = graph.get_nodes_by_file(&file_path);
        let mut all_affected: BTreeSet<String> = BTreeSet::new();
        for node in &nodes {
            let affected = bridge.get_affected_files(&file_path, &node.name, max_depth);
            all_affected.extend(affected);
        }
        let affected_list: Vec<&str> = all_affected.iter().map(|s| s.as_str()).collect();
        QueryResult {
            command: "rdeps".to_string(),
            data: json!({
                "file": file_path,
                "depth": max_depth,
                "reverse_dependencies": affected_list,
            }),
        }
    }
}
```

**Step 4: Update existing test**

Update line 976:
```rust
let result = execute(&QueryCommand::Rdeps("src/lib.py".to_string(), None), &g, &b);
```

**Step 5: Add test for depth > 1**

```rust
#[test]
fn test_rdeps_depth_2() {
    let (g, b) = build_test_graph();
    let result = execute(&QueryCommand::Rdeps("src/lib.py".to_string(), Some(2)), &g, &b);
    assert_eq!(result.command, "rdeps");
    let rdeps = &result.data["reverse_dependencies"];
    assert!(rdeps.is_array());
}
```

**Step 6: Update any parsers that construct `Rdeps` variant**

Search for all `QueryCommand::Rdeps(` constructions and update them to include the second parameter. Check `main.rs` or any daemon dispatch code.

**Step 7: Build and test**

Run: `cd rust && cargo build && cargo test`
Expected: Compiles and tests pass

**Step 8: Commit**

```bash
git add rust/crates/streamrag-query/src/commands.rs
git commit -m "feat(rust): add depth parameter to rdeps command"
```

---

### Task 4: Rust AST extractor — IPC string literal extraction for emit/emit_all/emit_to

**Files:**
- Modify: `streamrag/languages/rust_ast.py:977-1026` (_walk_calls method)
- Test: `tests/test_rust_extractor.py` (or appropriate test file)

**Step 1: Write the failing test**

Find existing Rust extractor test file:

```python
def test_rust_emit_string_extraction():
    """Rust emit_all("event_name", ...) extracts event_name as call target."""
    from streamrag.languages.rust_ast import RustASTExtractor

    extractor = RustASTExtractor()
    source = '''
    fn handle_shortcut(app: AppHandle) {
        app.emit_all("escape_pressed", Payload { key: "Escape" });
        window.emit("audio_started", ());
        self.emit_to("main", "config_changed", data);
    }
    '''
    entities = extractor.extract(source, "shortcuts.rs")
    fn_entity = next(e for e in entities if e.name == "handle_shortcut")
    assert "escape_pressed" in fn_entity.calls
    assert "audio_started" in fn_entity.calls
    assert "config_changed" in fn_entity.calls
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/ -xvs -k rust_emit_string`
Expected: FAIL — emit string args not extracted

**Step 3: Implement IPC extraction in `_walk_calls`**

In `streamrag/languages/rust_ast.py`, add a constant and a helper method, then modify `_walk_calls`.

Add constant near top of file (near other IPC-related constants):
```python
_RUST_EMIT_METHODS = {"emit", "emit_all", "emit_to"}
```

Add helper method to the class (after `_walk_calls`):
```python
def _extract_rust_ipc_string(
    self, call_node, source_bytes: bytes, calls: List[str], seen: set,
) -> None:
    """Extract first string argument from Rust emit/emit_all/emit_to calls."""
    # Find the arguments node
    for child in call_node.children:
        if child.type == "arguments":
            for arg in child.children:
                if arg.type == "string_literal":
                    raw = self._node_text(arg, source_bytes).strip('"')
                    if raw and re.match(r'^[A-Za-z_]\w*$', raw) and raw not in seen:
                        seen.add(raw)
                        calls.append(raw)
                    return  # Only first string argument
            return
```

Modify `_walk_calls` at line 1006-1015 to check for emit methods after extracting the callee name:

```python
        if node.type == "call_expression":
            name = self._call_callee_name(node, source_bytes, scope)
            if name:
                bare = name.split(".")[-1] if "." in name else name
                bare = bare.split("::")[-1] if "::" in bare else bare
                # Check if this is an emit method → extract string arg
                if bare in _RUST_EMIT_METHODS:
                    self._extract_rust_ipc_string(node, source_bytes, calls, seen)
                is_builtin = bare in _COMBINED_BUILTINS or name in _COMBINED_BUILTINS
                is_common = bare in _COMBINED_COMMON
                if not is_builtin and not is_common and name not in seen:
                    seen.add(name)
                    calls.append(name)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/ -xvs -k rust_emit_string`
Expected: PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 6: Commit**

```bash
git add streamrag/languages/rust_ast.py tests/
git commit -m "feat(rust-extractor): extract IPC string args from emit/emit_all/emit_to"
```

---

### Task 5: TauriEventResolver — Convention resolver for Rust emit ↔ TS listen

**Files:**
- Modify: `streamrag/convention_resolvers.py` (add TauriEventResolver class)
- Modify: `streamrag/convention_resolvers.py:290-295` (register in default registry)
- Test: `tests/test_convention_resolvers.py`

**Step 1: Write the failing tests**

Add to `tests/test_convention_resolvers.py`:

```python
from streamrag.convention_resolvers import TauriEventResolver


class TestTauriEventResolver:
    """TauriEventResolver: Rust emit("event") ↔ TS listen("event")."""

    def test_rust_emit_to_ts_listener(self):
        """Rust function emitting event → match TS function that listens."""
        resolver = TauriEventResolver()
        nodes = {
            # Rust function that emits "escape_pressed"
            "rs1": _make_node("rs1", "handle_shortcut", "src-tauri/shortcuts.rs",
                               properties={"calls": ["emit_all", "escape_pressed"]}),
            # TS function that listens for "escape_pressed"
            "ts1": _make_node("ts1", "useEventListeners", "src/hooks/useEventListeners.ts",
                               properties={"calls": ["listen", "escape_pressed"]}),
        }
        nodes_by_name = {
            "handle_shortcut": {"rs1"},
            "useEventListeners": {"ts1"},
        }

        # Resolving "escape_pressed" from Rust source → should find TS listener
        match = resolver.resolve(
            "src-tauri/shortcuts.rs", "escape_pressed", nodes, nodes_by_name,
        )
        assert match is not None
        assert match.target_name == "useEventListeners"
        assert match.target_file == "src/hooks/useEventListeners.ts"
        assert match.convention == "tauri_event"
        assert match.confidence == "low"

    def test_ts_emit_to_rust_listener(self):
        """TS function emitting event → match Rust function that listens."""
        resolver = TauriEventResolver()
        nodes = {
            "ts1": _make_node("ts1", "sendConfig", "src/settings.tsx",
                               properties={"calls": ["emit", "config_update"]}),
            "rs1": _make_node("rs1", "on_config", "src-tauri/config.rs",
                               properties={"calls": ["listen", "config_update"]}),
        }
        nodes_by_name = {
            "sendConfig": {"ts1"},
            "on_config": {"rs1"},
        }

        match = resolver.resolve(
            "src/settings.tsx", "config_update", nodes, nodes_by_name,
        )
        assert match is not None
        assert match.target_name == "on_config"
        assert match.target_file == "src-tauri/config.rs"

    def test_no_match_when_no_listener(self):
        """No cross-language listener → no match."""
        resolver = TauriEventResolver()
        nodes = {
            "rs1": _make_node("rs1", "emitter", "src-tauri/lib.rs",
                               properties={"calls": ["emit_all", "some_event"]}),
        }
        nodes_by_name = {"emitter": {"rs1"}}

        match = resolver.resolve(
            "src-tauri/lib.rs", "some_event", nodes, nodes_by_name,
        )
        assert match is None

    def test_no_match_when_same_language(self):
        """Both emitter and listener in same language → no match (not cross-language)."""
        resolver = TauriEventResolver()
        nodes = {
            "ts1": _make_node("ts1", "emitter", "src/a.ts",
                               properties={"calls": ["emit", "my_event"]}),
            "ts2": _make_node("ts2", "listener", "src/b.ts",
                               properties={"calls": ["listen", "my_event"]}),
        }
        nodes_by_name = {"emitter": {"ts1"}, "listener": {"ts2"}}

        # From TS source, looking for TS target → same language, no match
        match = resolver.resolve("src/a.ts", "my_event", nodes, nodes_by_name)
        assert match is None

    def test_can_resolve_only_for_unresolved_names(self):
        """can_resolve returns True only when name has no function definition."""
        resolver = TauriEventResolver()
        # Name exists as function → should not activate
        nodes_by_name = {"escape_pressed": {"fn1"}}
        nodes = {"fn1": _make_node("fn1", "escape_pressed", "lib.rs")}
        assert not resolver.can_resolve("app.tsx", "escape_pressed", nodes, nodes_by_name)

        # Name has no definition → should activate
        assert resolver.can_resolve("app.tsx", "escape_pressed", {}, {})
```

**Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_convention_resolvers.py::TestTauriEventResolver -xvs`
Expected: FAIL — TauriEventResolver doesn't exist

**Step 3: Implement TauriEventResolver**

Add to `streamrag/convention_resolvers.py` before `BarrelReExportResolver`:

```python
class TauriEventResolver(ConventionResolver):
    """Match Rust emit("event") → TS listen("event") and vice versa.

    Handles Tauri event system patterns where both sides reference an event
    name string that doesn't correspond to a function definition. Scans
    entities' calls lists in the opposite language to find matching event names.
    """

    _TS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
    _RUST_EXTENSIONS = (".rs",)

    def name(self) -> str:
        return "tauri_event"

    def can_resolve(self, source_file, called_name, graph_nodes, nodes_by_name):
        """Activate when called_name has no function/class definition in graph."""
        node_ids = nodes_by_name.get(called_name, set())
        for nid in node_ids:
            node = graph_nodes.get(nid)
            if node and node.type in ("function", "class"):
                return False  # Has a real definition, let normal resolution handle it
        # Only for Rust or TS/JS sources
        is_rust = any(source_file.endswith(ext) for ext in self._RUST_EXTENSIONS)
        is_ts = any(source_file.endswith(ext) for ext in self._TS_EXTENSIONS)
        return is_rust or is_ts

    def resolve(self, source_file, called_name, graph_nodes, nodes_by_name):
        """Find cross-language function whose calls list contains called_name."""
        is_rust_source = any(source_file.endswith(ext) for ext in self._RUST_EXTENSIONS)

        # Determine target language extensions
        if is_rust_source:
            target_exts = self._TS_EXTENSIONS
        else:
            target_exts = self._RUST_EXTENSIONS

        # Scan all nodes in target language for matching calls
        for node in graph_nodes.values():
            if node.type not in ("function", "class"):
                continue
            if not any(node.file_path.endswith(ext) for ext in target_exts):
                continue
            calls = node.properties.get("calls", [])
            if called_name in calls:
                return ConventionMatch(
                    source_name=called_name,
                    target_name=node.name,
                    target_file=node.file_path,
                    confidence="low",
                    convention="tauri_event",
                )

        return None
```

Update `create_default_convention_registry()`:

```python
def create_default_convention_registry() -> ConventionResolverRegistry:
    """Create the default convention resolver registry with all built-in resolvers."""
    registry = ConventionResolverRegistry()
    registry.register(TauriCommandResolver())
    registry.register(TauriEventResolver())
    registry.register(BarrelReExportResolver())
    return registry
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_convention_resolvers.py -xvs`
Expected: PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 6: Commit**

```bash
git add streamrag/convention_resolvers.py tests/test_convention_resolvers.py
git commit -m "feat(resolvers): add TauriEventResolver for cross-language event bridging"
```

---

### Task 6: Integration test — End-to-end cross-language event edge creation

**Files:**
- Test: `tests/test_convention_resolvers.py`

**Step 1: Write integration test**

```python
class TestTauriEventIntegration:
    """End-to-end: Rust emit + TS listen creates cross-language edge."""

    def test_rust_emit_ts_listen_creates_edge(self):
        """process_change for Rust emit + TS listen → edge exists."""
        bridge = DeltaGraphBridge()

        # Add Rust file with emit_all
        bridge.process_change(CodeChange(
            file_path="src-tauri/shortcuts.rs",
            old_content="",
            new_content=(
                '#[command]\n'
                'fn register_escape_shortcut(app: AppHandle) {\n'
                '    app.emit_all("escape_pressed", ());\n'
                '}\n'
            ),
        ))

        # Add TS file with listen
        bridge.process_change(CodeChange(
            file_path="src/hooks/useEventListeners.ts",
            old_content="",
            new_content=(
                'export function useEventListeners() {\n'
                '    listen("escape_pressed", (event) => {\n'
                '        handleEscape(event);\n'
                '    });\n'
                '}\n'
            ),
        ))

        # Check that an edge connects the two files
        rs_nodes = bridge.graph.get_nodes_by_file("src-tauri/shortcuts.rs")
        ts_nodes = bridge.graph.get_nodes_by_file("src/hooks/useEventListeners.ts")
        assert len(rs_nodes) >= 1
        assert len(ts_nodes) >= 1

        # Check for cross-file edge in either direction
        has_cross_edge = False
        for node in rs_nodes:
            for edge in bridge.graph.get_outgoing_edges(node.id):
                target = bridge.graph.get_node(edge.target_id)
                if target and target.file_path.endswith("useEventListeners.ts"):
                    has_cross_edge = True
        for node in ts_nodes:
            for edge in bridge.graph.get_outgoing_edges(node.id):
                target = bridge.graph.get_node(edge.target_id)
                if target and target.file_path.endswith("shortcuts.rs"):
                    has_cross_edge = True

        assert has_cross_edge, (
            "Expected cross-language edge between Rust emit and TS listen"
        )
```

**Step 2: Run test**

Run: `python -m pytest tests/test_convention_resolvers.py::TestTauriEventIntegration -xvs`
Expected: PASS (if Tasks 4+5 are done correctly)

If FAIL: debug which side (Rust extraction or resolver) isn't working.

**Step 3: Commit**

```bash
git add tests/test_convention_resolvers.py
git commit -m "test: add integration test for cross-language Tauri event edges"
```

---

### Task 7: Deploy to plugin directory and run full test suite

**Files:**
- No new files — deployment step

**Step 1: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 2: Deploy to plugin directory**

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/
cp /Users/krrish/StreamRAG/scripts/query_graph.py /Users/krrish/.claude/streamrag/StreamRAG/scripts/query_graph.py
cp /Users/krrish/StreamRAG/hooks/scripts/pre_user_prompt.py /Users/krrish/.claude/streamrag/StreamRAG/hooks/scripts/pre_user_prompt.py
```

**Step 3: Final commit**

```bash
git add -A
git commit -m "feat: transitive rdeps + Tauri event bridge

Adds --depth flag to rdeps for multi-hop reverse dependencies.
Adds TauriEventResolver for cross-language Rust emit ↔ TS listen edges.
Adds IPC string extraction to Rust AST extractor.
Fixes benchmark tests 01 (processAudio) and 05 (shortcuts)."
```
