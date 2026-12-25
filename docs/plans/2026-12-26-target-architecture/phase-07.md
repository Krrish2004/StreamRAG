# Phase 7: Extraction contract (D-29, D-36; `shadow_ast.py` of D-22)

Three packages, built at the same time in one working copy.

| Id | Owns | Needs |
|---|---|---|
| P07-a | `ExtractionResult`, the guard, the registry, every non-Python extractor, the native wrapper | phases 1 to 6 |
| P07-b | The Python extractor as a pure function with the D-36 rules; deletes `extractor.py` and `shadow_ast.py` | step 1 of P07-a |
| P07-c | What the bridge, the daemon and the state file do with a result; integration and the accuracy gate | step 1 of P07-a; P07-b for the gate |

Line numbers are those of commit `9099f922`. Phases 1 to 6 have moved them: search for the function name.
The decision text is D-29, D-36, D-38 (hash) and D-22 (order) in `docs/architecture/decisions.md`; read it before you start.

**Exit gate.** Every extractor returns an `ExtractionResult`, the suite is green, and
`python benchmarks/accuracy/run.py --check --language python` exits 0 against the committed
`benchmarks/results/accuracy.json`. Do not rewrite the baseline in this phase; phase 8 does.

## State this phase starts from

Check each first. A missing one is a report to the coordinator.

- Phase 1: `--write`, `--check`, `--language` of `run.py`; `benchmarks/results/accuracy.json`; `tests/test_contracts.py`.
- Phase 2: `streamrag/v2/` holds `__init__.py`, `debouncer.py`, `semantic_path.py`, `shadow_ast.py`, `versioned_graph.py`.
  `benchmarks/compare_with_without.py` and `scripts/init_graph.py` are gone.
- Phase 3: `streamrag/__init__.py` is a docstring and `__version__`. There is no export left to remove.
- Phase 4: `failed_files` is a ping field and a notice code, fed by a placeholder set where `_apply_content` catches.
- Phase 6: nodes are frozen, sequence fields are tuples, `GraphNode.from_entity(file_path, entity)` exists,
  `GraphNode.typed_calls` exists, `ASTEntity.type_context` is gone, `BUILTINS` and `COMMON_ATTR_METHODS` are in
  `languages/builtins.py`, `languages/table.py` exists.
- Stays until later, do not remove or redesign: old-text comparison, `_file_contents`, `processor.py`, `process_change`,
  `semantic_path.py` (phase 8); one-file `daemon.py`, `debouncer.py`, `versioned_graph.py` (phase 9); the state file layout
  (phase 11); the regex tier, sockets, `ParserDaemonManager`, native and tree-sitter hashes and tags (phase 12).

## Shared interface (P07-a writes it first)

P07-a's first edit, before any test. P07-b and P07-c code against this text and never edit these files. If it is not there
yet, wait; do not make a second copy.

```python
# streamrag/models.py
@dataclass(frozen=True)
class ExtractionResult:
    status: str                              # "ok" | "failed" | "unsupported"
    entities: Tuple[ASTEntity, ...] = ()
    reason: str = ""   # failed: "syntax" | "too_complex" | "timeout" | "parser_error"
                       # unsupported: "extension" | "too_large"; ok: ""
    tier: str = ""     # "ast" | "native" | "tree-sitter" | "regex" (the last until phase 12)
# ASTEntity gains typed_calls: List[str]; from_entity copies it (add both if phase 6 did not)

# streamrag/languages/base.py
class LanguageExtractor(ABC):
    @abstractmethod
    def extract(self, source: str, file_path: str) -> ExtractionResult: ...

# streamrag/languages/registry.py
MAX_SOURCE_BYTES = 1_000_000
EXTRACT_WORKERS = 4
EXTRACT_BUDGET_S = 5
ExtractorRegistry.extract(file_path: str, source: str) -> ExtractionResult   # guarded, never raises; path comes FIRST
ExtractorRegistry.unavailable: Dict[str, str]                                # tier name -> why

# streamrag/languages/python.py  (P07-b)
def extract_python(source: str, file_path: str) -> ExtractionResult: ...     # not guarded
# streamrag/languages/hashing.py (P07-b)
def short_hash(text: str) -> str: ...                                        # 16 hexadecimal characters
```

There is no `guard.py`, no `ExtractContext`, no `local_packages` and no depth constant.

`languages/__init__` imports `registry`; keep the import of `languages/python.py` inside `create_default_registry`.
While the packages are in flight the tree is inconsistent: run the tests of your own package. P07-c runs everything at the end.

---

## P07-a: contract, guard, registry and non-Python extractors

### Files

- Create: `tests/test_extraction_guard.py`, `tests/extraction.py` (helper).
- Modify: `streamrag/models.py`, `streamrag/languages/base.py`, `streamrag/languages/registry.py`,
  `streamrag/languages/__init__.py`, `streamrag/languages/regex_base.py`, `streamrag/languages/react.py`,
  `streamrag/languages/react_ast.py`, `streamrag/languages/rust_ast.py`, `streamrag/parsers/wrapper.py`,
  `docs/architecture/modules/language-extractors.md`.
- Tests to edit: `tests/test_regex_base.py`, `test_typescript_extractor.py`, `test_javascript_extractor.py`,
  `test_react_extractor.py`, `test_react_ast_extractor.py`, `test_react_ast_accuracy.py`, `test_react_registry_fallback.py`,
  `test_rust_extractor.py`, `test_c_extractor.py`, `test_cpp_extractor.py`, `test_java_extractor.py`,
  `test_native_wrapper.py`, `test_native_wiring.py`, `test_languages.py`.
- `typescript.py`, `javascript.py`, `rust.py`, `c.py`, `cpp.py`, `java.py` define no `extract`. `tests/test_*_native.py` call
  `NativeParserBridge.parse`, which is unchanged. `tests/test_parser_manager.py` patches `wrapper.shutdown_executor`: keep the name.

### Steps

1. Write the shared interface.
2. `tests/test_extraction_guard.py` (red), with stub extractors on an empty `ExtractorRegistry`:
   - a stub that sleeps 10 s gives `failed/timeout` in under 6 s, and a second file extracted while it still sleeps is `ok`;
   - four held slots make a fifth file `failed/timeout`; when the stubs return, the next file is `ok`, and the late results are
     discarded (budget patched to .05 s, stubs held by an `Event`);
   - `RecursionError` and `MemoryError` give `too_complex`; `ValueError` and `RuntimeError` give `parser_error`; each logs one
     warning that holds the path;
   - `x.unknownext` and an empty path give `unsupported/extension`, also for valid Python text;
   - a `.py` source of 1,000,001 bytes gives `unsupported/too_large` and the stub is not called; 600,000 two-byte characters too;
     exactly 1,000,000 bytes passes;
   - a result passes through unchanged, including `ok` with no entities;
   - real registry: a sum of `2 * sys.getrecursionlimit()` terms gives `failed/too_complex`; at limit 5,000 a sum of 3,000 terms is
     `ok` (restore the limit in `finally`). Not green until P07-b is in;
   - a Rust source with an unclosed brace gives `failed/syntax` (needs tree-sitter);
   - every Rust tier made unavailable: `a.rs` gives `failed/parser_error`, not `unsupported/extension`;
   - `ReactTreeExtractor.__init__` patched to raise: `a.tsx` still works through the next tier and `unavailable` names the tier.
3. Guard in `registry.py`, in the order of D-29: extension, size, submit, wait, map, log. The budget counts from submission,
   so waiting for a slot is part of it.
4. Building the registry: wrap each tier with `except Exception as exc`, record in `unavailable`, log a warning, use the next
   tier. An absent optional grammar is recorded without a warning. A known extension with no tier left stays known, so it gives
   `parser_error`. Keep the seven `_create_native_*` names.
5. Convert `RegexExtractor`, `ReactExtractor`, the React and Rust tree-sitter extractors: blank source is `ok` with no entities;
   `ReactExtractor` reads `super().extract(...).entities` and builds a new result.
   Tree-sitter: `root_node.has_error` gives `failed/syntax` with no entities. This is the decision, cost included (D-29 "Stated cost").
6. Rename the classes `ReactASTExtractor` to `ReactTreeExtractor` and `RustASTExtractor` to `RustTreeExtractor`; file names stay.
   D-36's grep for `ASTExtractor` in `streamrag` must be empty, and the old names match it. Tell the phase 12 engineers.
7. `NativeExtractor.extract`: a native answer is `ok`, tier `native`; no answer returns the fallback's own result, tier included.
   Delete the `except: return []` around the fallback and let the guard name the exception.
8. Convert the tests. `tests/extraction.py`:
   `def entities_of(extractor, source, path=""): r = extractor.extract(source, path); assert r.status == "ok", r; return list(r.entities)`.
   About 190 calls, a mechanical change. The mock fallback in `test_native_wrapper.py` returns an `ExtractionResult`;
   `test_fallback_exception_returns_empty` becomes "the exception propagates and the guard gives `parser_error`".
   `test_languages.py`: drop the `streamrag.extractor` import and `test_python_extractor_extract_matches_original`.
9. `modules/language-extractors.md`: contract, failure table, guard, new class names.

### Traps

- **Thread stack.** Probed here in a 512 KB thread at limit 5,000: 3,000 terms raise `RecursionError`; in a 16 MiB thread they
  pass. macOS gives secondary threads 512 KB. Start the workers under a lock with `threading.stack_size(16 * 1024 * 1024)` and
  restore the old value in `finally`.
- **Exit.** `concurrent.futures` joins its threads when the interpreter exits, so one hung parse would stop the daemon from
  exiting. Use four `daemon=True` threads and a queue. Do not replace abandoned threads: D-29 says they keep their slot.
- A job whose caller has given up while it was still queued must be skipped, not run.
- **`re` holds the GIL.** The regex C extractor needs about 20 s on some 24 KB inputs and the waiting thread does not wake at 5 s.
  Phase 12 deletes that tier. Do not test it here; say so in the module page.
- **Two timeouts.** `_run_async` waits 10 s, more than the budget, so a hung Node parser would never reach its fallback. Lower
  it to 3 s as a named constant with that reason. Phase 12 replaces it.
- `NativeParserBridge.parse` returns `None` for "no parser" and for "the parser refused", so both use the fallback until phase 12.
- Native and tree-sitter hashes keep their length; phase 12 rewrites them. Do not rebuild the Node bundle and do not touch the
  `_sha256_short` copies.
- Tree-sitter is not installed in the system Python here. Use `.venv` in the repository, which has the grammars, and do
  not report skipped tests as passed. Existing React and Rust fixtures may hold broken code that now fails: check each, fix the
  fixture, never the rule.

### Done when

- `python -m pytest -q tests/test_extraction_guard.py tests/test_languages.py tests/test_regex_base.py tests/test_native_wrapper.py tests/test_native_wiring.py tests/test_react_registry_fallback.py tests/test_react_ast_accuracy.py tests/test_react_ast_extractor.py tests/test_react_extractor.py tests/test_rust_extractor.py tests/test_c_extractor.py tests/test_cpp_extractor.py tests/test_java_extractor.py tests/test_javascript_extractor.py tests/test_typescript_extractor.py`
  passes, with the tree-sitter tests run and not skipped.
- `grep -rn "def extract(" streamrag/languages streamrag/parsers | grep "List\[ASTEntity\]"` is empty.
- `grep -rn "ExtractContext\|ReactASTExtractor\|RustASTExtractor" streamrag tests` is empty.

---

## P07-b: the Python extractor

### Files

- Create: `streamrag/languages/hashing.py`, `streamrag/languages/python_scope.py` (tree helpers, bindings, type evidence),
  `tests/test_python_rules.py`.
- Modify: `streamrag/languages/python.py`, `streamrag/v2/semantic_path.py`, `streamrag/v2/__init__.py`, `tests/conftest.py`
  (:20, :29-31, the `extractor` fixture), `tests/test_extractor.py`, `CLAUDE.md` (layout row `streamrag/extractor.py`),
  `docs/architecture/modules/python-extraction.md`, `docs/architecture/modules/v2-engine.md`.
- Delete: `streamrag/extractor.py`, `streamrag/v2/shadow_ast.py`, `tests/test_shadow_integration.py`, `tests/v2/test_shadow_ast.py`.
- If phase 2 made `tests/test_params_extraction.py` or changed `tests/v2/`, use what is there; the cases of `TestParamsExtraction`
  must survive on `extract_python`.

### Steps

1. `tests/test_python_rules.py`, one test per rule (red):
   - **Variables.** `a, (b, *c) = x` gives `a`, `b`, `c`; `d = e = 5` gives both; `x: int = 5` gives `x` with type_refs `int`;
     `class A` with `x = 1`, `y: int`, `z: Foo = 2` gives `A.x`, `A.y`, `A.z` with their type_refs; a nested class gives `A.B.z`;
     function locals and `self.x = 1` give nothing.
   - **Hash.** Editing a docstring (module, class, method, function, function under `if`), a comment or the layout keeps every
     `signature_hash`; editing a default, decorator, annotation, keyword-only default or a top-level call's argument changes one.
     Editing a method changes the method and, through its hash, the class. Two functions that differ in name only have equal
     `structure_hash`. Length 16.
   - **Calls.** `len(x)` gives `len`; a call to a parameter or an assigned name gives nothing; `def format` plus `format(1)` gives
     `format` in `__module__`; `json.dumps(x)` is emitted.
   - **Module code.** No top-level call, no `__module__`; with one, it spans line 1 to the last line.
   - **Params.** `def f(p, /, a, *args, k=1, **kw)` gives all five in order; `self` and `cls` are left out of methods only.
   - **Types.** `logger = logging.getLogger(__name__)`; `logger.info()` gives no `getLogger.info`. `x: Foo` with `x.m()` gives `Foo.m`
     in `typed_calls` and nothing in `calls`; the same for `x = Foo()`, `x = Foo.from_env()`, module variables and `self.a`;
     `Foo.m()` as written stays in `calls`. `def f(x: Foo): x = Bar(); x.go()` gives neither type, in all three scopes. A local
     with no evidence hides the module-level type of that name. `def f(a: "Foo", b: "List[Bar]")` has type_refs `Foo`, `List`, `Bar`;
     `Literal["Foo"]` does not add `Foo`.
   - **Scope.** A nested `g` called in `f`, or in a sibling nested function, emits `f.g`; a parameter `g` hides it. `except E as send`,
     `match` captures, `case [*rest]` and `case {**rest}` are locals. A class whose method reads `helper` has no `helper` in `uses`;
     `uses` has no duplicates; `__all__` keeps its names in `uses`.
   - **Decorators.** `@app.route("/x")` is in `decorators` and in no `calls`; `@retry(policy())` puts `policy` in the enclosing
     function, class or `__module__`, and nothing in the decorated entity.
   - **Imports.** `from .b import c` gives `(".b", "c")` and `from .. import d` gives `("..", "d")` for any file path.
   - **Status.** `def f(:` and a null byte are `failed/syntax`; blank text, a comment and a docstring are `ok` with no entities;
     tier is `ast`. `RecursionError` leaves `extract_python`: the guard names it.
   - Two threads on two files, 50 rounds, equal serial runs.
2. `hashing.py`: `short_hash` as in D-38, `surrogatepass` for lone surrogates. Phase 12 makes the other extractors use it.
3. Move the code to `languages/python.py` and `python_scope.py`, each under 800 lines. State lives in a private visitor built once
   per call. `PythonExtractor.extract` is `return extract_python(source, file_path)`.
4. Implement the rules; rewrite `tests/test_extractor.py` on `extract_python`. Its tests that assert filtered builtins or filtered
   type_refs (`:290`, `:304`), or a typed call in `calls`, assert the opposite of D-36: change them.
5. `semantic_path.py` lives until phase 8 and imports `StatementVisitor` and `_body_digest` from the deleted module: copy
   those two and their helper into it privately. `v2/__init__.py` drops the `ShadowAST` names.
6. Update the module pages to the code as built.

### How to do it, and traps

- **Docstrings.** Remove them in one pass over the fresh tree before hashing, `ast.Pass()` when a body becomes empty. Read
  spans first. A module of only a docstring gives nothing.
- **Nested hash.** "Replaced by their own hash" applies at any depth, so a definition under `if` counts too.
- **No filter at all.** `_stdlib_names`, `_external_type_names`, `_TYPE_BUILTINS`, `STDLIB_MODULES`, `KNOWN_EXTERNAL_PACKAGES` and
  the import-alias rewriting have no place here. Names are emitted as written: `from m import helper as h; h()` gives `h`. P07-c
  handles the consequences in the bridge. The two lists themselves leave with D-33 in phase 8.
- **Readings of points D-36 does not state**, to be written in the module page: `self.m()`, `cls.m()` and `super().m()` keep today's
  form in `calls`; `a().b()` keeps today's bare method name.
- **Function-local imports.** They hide an outer or nested name. `from m import helper; helper()` inside a function still emits `helper`,
  because the file has the import entity and the link has import evidence. Dropping it loses correct links wherever
  an import sits inside a function to break a cycle.
- **Unknown evidence is not a conflict**: `x: Foo = load()` keeps `Foo`. "Capitalised" ignores leading underscores. Module scope walks
  statements under `if` and `try` too.
- `ExceptHandler.name`, `MatchAs.name`, `MatchStar.name` and `MatchMapping.rest` are strings, not `Name` nodes. `nonlocal` and `global`
  names are not locals. Methods do not see names of their class body.
- `ast.parse` raises `ValueError` for a null byte on 3.10: map it to `syntax`. Do not catch it anywhere else.
- Parsing a string annotation may raise `SyntaxError` or `ValueError`: ignore that annotation.
- `X = 1; X = 2` still yields two entities; merging is D-28, phase 8.

### Done when

- `python -m pytest -q tests/test_python_rules.py tests/test_extractor.py` passes.
- `ls streamrag/extractor.py streamrag/v2/shadow_ast.py` fails for both; `python -c "import streamrag.v2.semantic_path"` works.
- `grep -rn "streamrag.extractor" streamrag tests benchmarks scripts hooks --include=*.py` is empty.
- `wc -l streamrag/languages/python.py streamrag/languages/python_scope.py`: each under 800.

---

## P07-c: bridge, daemon, state file, integration

### Files

- Create: `tests/test_failed_parse.py`.
- Modify: `streamrag/bridge/_original.py`, `streamrag/bridge/processor.py`, `streamrag/graph.py` (only if the referrer index does not
  cover `typed_calls`), `streamrag/daemon.py`, `streamrag/storage/memory.py`, `docs/architecture/README.md` (limits table, parsing
  row of the file table), `docs/architecture/modules/update-pipeline.md`, `docs/architecture/modules/daemon.md`.
- Tests: `tests/test_bridge.py`, `test_bridge_semantic.py`, `test_daemon.py`, `test_file_watcher.py`, `test_graph_accuracy.py`,
  `test_storage.py`, `test_storage_memory.py`, `test_contracts.py`, `test_multilang_integration.py`.
- You are the integrator: a test outside all three lists that breaks on new names or nodes is yours. Report the file.

### Steps

1. `tests/test_failed_parse.py` (red):
   - a module with two functions changed to a docstring, a comment, blank text or `pass` has no nodes;
   - changed to a syntax error it keeps its nodes, `failed_files()` is `{"a.py": "syntax"}`, no operations; the next valid save clears it;
   - (f, g), then broken, then (f) leaves no `g`;
   - a file that never parsed has no nodes, is listed, and leaves the list on `remove_file`;
   - the same broken bytes twice are extracted once (count the calls); a restarted daemon tries once more;
   - 1,000,001 bytes: the file's nodes go, it is not in `failed_files()`; unknown extension: the same, and never parsed as Python;
   - daemon: after a failed save the stored hash is that of the last good text, the revision did not move, ping lists the file and
     `get_callers` carries the `failed_files` notice;
   - a Rust file with an unclosed brace keeps its nodes (tree-sitter);
   - a docstring-only edit returns no operations and still moves the line spans; a default-value edit returns some
     (phase 8 repeats this on `ChangeSet`);
   - linking: relative import, aliased import, `len()` unlinked, `x.append()` unlinked, `x: Foo; x.m()` linked to `Foo.m`, type_refs
     `int` and `Optional` unlinked;
   - a state file with `format_version` 3 is not used.
2. **Bridge, results.** In `process_change` extract the new text first, once, through `registry.extract(path, text)`, and pass the
   entities down:
   - `failed`: record reason and the attempt's hash (memory only), return `[]` before touching the graph, `_file_contents`
     or `_tracked_files`;
   - `unsupported`: remove the file's nodes, clear the entry, let the hash be stored;
   - `ok`: clear the entry and go on; no entities means the nodes go.
   Add `failed_files()` as a method and make "is this content current" true for the failed hash. An old text that is not `ok`
   counts as unknown: compare with the graph's own nodes. Delete `_shadow_extract`, `shadow_fallback`, the write to
   `python_extractor.local_packages`, `take_tree`, `note_local_package`, `_local_packages`, the fallback to Python for unknown
   paths, and the rules that read "no entities" as a syntax error.
3. **Bridge, semantic paths until phase 8.** If phase 2 left them, call `ScopeAwareExtractor(path).extract(source, path)` for `ok` Python
   results. It parses outside the guard: catch `RecursionError` and `MemoryError` there and store no paths. Remove the
   `except (ImportError, Exception): pass`, which would hide a broken import.
4. **Bridge, interim linking.** The extractor no longer filters or rewrites names, and the resolver of D-32 and D-33 comes in phase
   8. Keep these small, in one marked block ("replaced in phase 8"):
   - leading dots of a Python module are resolved against the importing file's directory, in `_find_import_target`,
     `_expand_star_import` and `_resolve_receiver_to_file`; JavaScript keeps its own path;
   - a name bound by an import of this file maps to the imported name (aliases), for calls, bases, decorators, type_refs, typed receivers;
   - a name whose first segment is bound by an import of an external module gets no link. `_is_external_module` still needs
     the project's own top-level names: derive them from the tracked Python files (first folder after an optional `src`, `lib`,
     `python`), relative imports never being external;
   - builtins, and `COMMON_ATTR_METHODS` on an untyped, non-capitalised receiver, get no link unless the file defines or imports the name;
   - `typed_calls` is linked as `calls` in the first pass, the pending pass, relinking and the dependency index.
5. **Daemon.** Replace `MAX_FILE_BYTES` by `registry.MAX_SOURCE_BYTES`, compared with the `os.stat` size before reading; an oversized
   file that has nodes loses them through `remove_file`. Advance the hash and the revision only when the file did not fail. An
   exception in `_apply_content` must not store the hash either. Drop the `note_local_package` pre-pass. Feed ping and notice from
   `bridge.failed_files()` in the shape of phase 4, and drop the placeholder set.
6. **Storage.** `CURRENT_FORMAT_VERSION = 4`; every other number, and a missing one, is refused. Remove the `note_local_package` call.
7. **Contracts and docs.** Remove the D-29 expected-failure mark; update the limits rows for a broken file and a file over 1 MB.
8. **Gate.** Whole suite, then accuracy, alone on the machine. When a project drops, compare its links with a run of the starting
   commit in a scratch worktree (remove it afterwards) and find the rule. Never edit the baseline. Report the table.

### Traps

- `_file_contents` keeps the last *good* text.
- Line numbers in the state are of the last good version; that is intended.
- The watcher must not retry a failed file every tick: its time stamp still advances.
- A file that never parsed is not in `_tracked_files`, so nothing calls `remove_file` when it disappears: drop entries whose path is
  not in the new listing.
- `bridge/processor.py` forwards unknown attributes; check that `failed_files()` and the current-content check pass through it.
- `test_bridge.py:129-130` calls `is_semantic_change` with no path, now `unsupported`: pass `"x.py"`. `test_bridge.py:481`, `test_storage.py`
  (missing version accepted) and the version 1 cases of `test_storage_memory.py` assert the opposite of the new rule: replace them.
- `.py` before `.pyi` is D-32, phase 8. Do not add it here.
- Extraction still blocks the event loop for up to 5 s; phase 9 moves it.
- The tier is not stored yet. The key `format: 4` of D-39 is phase 11; this phase uses `format_version`.

### Done when

- `python -m pytest -q tests/test_failed_parse.py tests/test_bridge.py tests/test_daemon.py tests/test_file_watcher.py tests/test_graph_accuracy.py tests/test_storage.py tests/test_storage_memory.py tests/test_contracts.py` passes.
- `grep -rn --include=*.py "MAX_FILE_BYTES\|ShadowAST\|shadow_fallback" streamrag` is empty.
- `grep -rn --include=*.py "take_tree\|type_context\|local_packages\|ExtractContext\|ASTExtractor" streamrag` is empty.
- With all three in: `python -m pytest tests/ -q` is green and `python benchmarks/accuracy/run.py --check --language python` exits 0.
