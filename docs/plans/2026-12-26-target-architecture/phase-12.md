# Phase 12: Languages and the parser (D-38, D-37)

Four packages, built at the same time in one shared working copy. No file belongs to two of them.

| Package | What it owns |
|---|---|
| **P12-a** | The language table, the entity contract, hashing, the registry and guard clock, every consumer of extensions and of the new fields, the conformance harness, base dependencies, deletion of the regex sources |
| **P12-b** | `languages/treesitter.py` (the one shared walker), the Rust, C, C++ and Java extractors, their fixtures |
| **P12-c** | TypeScript and JavaScript on both tiers: the Node parser's source and bundle, `node_ts.py`, `react_ast.py`, `react_tags.py`, `js_modules.py`, their fixtures |
| **P12-d** | `NodeParser` and its health, the daemon side, the `doctor` and `status` lines, deletion of `parsers/rust`, `parsers/java` and the socket code, CI, the accuracy run, documentation |

Order of work, item 12: "D-38, D-37. Before the next phase: the conformance suite passes on every tier, the regex tier and
two native parsers are gone, and the Node parser runs as a child with health states."

**`docs/architecture/decisions.md` wins over this page.** Read D-37 and D-38 whole, and D-28, D-29, D-33, D-36, D-42 for what they
bind. Line numbers here are of version 3.0.0; phases 1 to 11 have moved the code, so find things by name. A file listed under
"tests to edit" that an earlier phase deleted needs nothing.

**Shared copy.** Never use `git stash`, `git checkout`, `git reset` or `git clean`. Every process you start gets its own temporary `HOME`
and state directory. Edit only your own files; if another package's file must change, tell its owner.

**Environment.** tree-sitter is not in the system Python here, and tests then skip. Make a virtual environment outside the repository.
Probed together while planning: tree-sitter 0.27.0, -typescript 0.23.2, -javascript 0.25.0, -rust 0.24.2, -c 0.24.2, -cpp 0.23.4,
-java 0.23.5; Python 3.10 gets tree-sitter 0.26.1. **A skipped test is not a passed test**: run with `--require-native`.

## State relied on (check first; report what is missing)

- Phase 1: `--require-native` in `tests/conftest.py`; `benchmarks/accuracy/run.py --check/--write/--language`; no `pytest.ini`; ruff `E9,F`.
- Phase 4: `notices.py` knows the code `fallback_parser`, without a producer.
- Phase 6: `streamrag/languages/table.py` with the unused-code rules, the test-file patterns and `is_test_file(rel_path)`; `GraphNode` with
  `typed_calls`, `ipc_calls`, `tags`, `params`, `decorators`; `GraphNode.from_entity(file_path, entity)`; `streamrag/analysis.py`.
- Phase 7: `ExtractionResult` (frozen, in `models.py`) with status `ok`, `failed` (`syntax`, `too_complex`, `timeout`, `parser_error`) or
  `unsupported` (`extension`, `too_large`); the guard `registry.extract(file_path, source)` with `EXTRACT_WORKERS = 4`,
  `EXTRACT_BUDGET_S = 5`, `MAX_SOURCE_BYTES = 1_000_000`; `streamrag/languages/python.py` as the whole Python extractor.
- Phase 8: `streamrag/bridge/` is `__init__, constants, js_modules, link, modules, resolve, update`; `resolve_convention` handles `ipc_calls` only.
- Phase 9: `streamrag/daemon/` is `__init__, __main__, ingest, journal, notices, save, server`; `index_project(root, files=None)` in `ingest.py`; one work queue.
- Phase 11: the state file holds `{hash, tier}` per file.

If a name differs in the tree, the tree's name stays unless a decision fixes it.

## Frozen interfaces

Code against this text, not against another package's half-written file. Owners land the signatures first. The whole suite is red
until all four are in; prove your own files, then rerun when the others have landed.

### Entity contract (`languages/base.py`, P12-a)

`LanguageExtractor.extract(source, file_path) -> ExtractionResult`. There is no context argument. Fields of an entity: kind, name,
`line_start`, `line_end`, `signature_hash`, `structure_hash`, `calls`, `typed_calls`, `ipc_calls`, `uses`, `inherits`, `imports`, `type_refs`, `params`, `decorators`, `tags`.

An import entity has the local bound name as `name` and one pair `(module, original)`. Fixed originals: `default`, `*`, `""`. The module is
written as in the source; a Python relative import keeps its dots.

| Source | name | pair |
|---|---|---|
| `import d from "m"` | `d` | `("m", "default")` |
| `import { a as b } from "m"` | `b` | `("m", "a")` |
| `import * as n from "m"`, `const n = require("m")` | `n` | `("m", "*")` |
| `const { a: b } = require("m")` | `b` | `("m", "a")` |
| `import "side"` | `side` | `("side", "")` |
| `export { a as b } from "m"` | `b` | `("m", "a")` |
| `export * from "m"` | `* from m`, params `["export *"]` | `("m", "*")` (today's shape, read by `js_modules`) |
| `export default Foo`, `export default function Foo(){}`, `export default class Foo {}`, `module.exports = Foo` | `default` | `("", "Foo")` |
| Rust `use a::b::Orig as Alias` | `Alias` | `("a::b", "Orig")` |
| Rust `use a::b::{self}` | `b` | `("a", "b")` |
| Rust `use m::*` | `m.*` | `("m", "*")` |
| Java `import a.b.C`, `import static a.b.D.e` | `C`, `e` | `("a.b", "C")`, `("a.b.D", "e")` |
| Java `import x.*`; C++ `using namespace std` | `x.*`; `std.*` | `("x", "*")`; `("std", "*")` |
| C++ `using std::vector` | `vector` | `("std", "vector")` |
| C and C++ `#include "a.h"`, `#include <s.h>` | `a.h`, `s.h` | `("a.h", "*")`, `("s.h", "*")` |

The rows after the JavaScript ones are this plan's reading of D-38's general rule. Python keeps the shape of phase 7.

- **Scoping.** Every nested or member entity carries every enclosing declaration's name. A Rust `impl` and an inline `mod` emit no entity and
  scope their contents (`Type.method`, `module.item`). Class fields are `variable` entities `Class.field`.
- **Module code.** One `module_code` entity `__module__`, line 1 to the last line, exactly when code outside every declaration makes a call.
- **Calls.** Only from call nodes in the body. No builtin, library or third-party name is filtered in an extractor (D-33); the resolver does that from
  the table. A written `Type.m` goes in `calls`; a `Type.m` whose receiver type was inferred goes in `typed_calls` and not in `calls` (D-36).
- **IPC.** Family `js` only: `invoke('name')` puts `name` in `ipc_calls` and nowhere else. `on()` and `emit()` mean nothing.
- **Tags**, never resolved as a name. `component`: a function or arrow with a `return` of a JSX element or fragment, or an expression body that is
  one, or a class inheriting `Component`, `PureComponent`, `React.Component` or `React.PureComponent`. `hook`: own name matches `^use[A-Z]`. `hoc`: own name matches
  `^with[A-Z]`. There is no capital-letter rule for components. A `return` inside a nested function belongs to that function.

### Hashes (`streamrag/languages/hashing.py`, P12-a)

`short_hash(text) -> str`: first 16 hexadecimal characters of the SHA-256 of the UTF-8 text. Python hashes `ast.dump` as phase 7 built it.
Tree-sitter and Node hash the leaf tokens in order, each as node kind and text, without comments. `structure_hash` leaves out the
declaration's own name token, by position. Hashes of two tiers are never compared.

### Language table (`streamrag/languages/table.py`, P12-a)

One row per extension. Columns: `extension`, `language` (id), `family`, `tier`, `grammar`, `script_kind`, `strict_syntax`, `ipc`, `builtins`, `builtin_methods`,
test-file patterns, unused-code rules (the last two as phase 6 stored them).

| extensions | language | family | tier | grammar | script_kind | strict | ipc |
|---|---|---|---|---|---|---|---|
| `.py .pyi` | python | python | ast | - | - | yes | no |
| `.ts .mts .cts` | typescript | js | native | typescript | `TS` | yes | yes |
| `.tsx` | tsx | js | native | tsx | `TSX` | yes | yes |
| `.js .mjs .cjs` | javascript | js | native | javascript | `JS` | yes | yes |
| `.jsx` | javascript | js | native | javascript | `JSX` | yes | yes |
| `.rs` | rust | rust | tree-sitter | rust | - | yes | no |
| `.c` | c | c | tree-sitter | c | - | no | no |
| `.cpp .cc .cxx .hpp .hh .hxx .h` | cpp | c | tree-sitter | cpp | - | no | no |
| `.java` | java | java | tree-sitter | java | - | yes | no |

```python
def language_for(path: str) -> Language | None         # any case, except ".C", which is None
def extensions(family: str | None = None) -> tuple[str, ...]
```

`table.py` imports `languages/builtins.py` and the standard library only.

### Registry (`streamrag/languages/registry.py`, P12-a)

```python
build_registry(node_parser: NodeParser | None) -> ExtractorRegistry    # None: the eight extensions use react_ast.py
ExtractorRegistry.can_handle(path) / .extract(file_path, source)       # the guard of D-29
```

The one call in the product is in `daemon/ingest.py`. Tests build their own.

**Guard clock.** The 5 s of a file start when its work starts, except on the Node tier, where they start when the request is written, not while
the thread waits for the parser's lock or for the child to start. `NodeTsExtractor.extract` receives a `restart_clock` callback from the registry (keyword
argument, default a no-op): it is called when the request is written, and again when the extractor turns to the fallback.
`NodeParser` enforces the request's own budget and kills the child; the guard only has to not fire earlier.

### Walker (`streamrag/languages/treesitter.py`, P12-b)

```python
def parse(grammar: str, source: str) -> Tree            # safe from several threads; raises when the grammar is missing
def text(node) -> str
def walk(node) -> Iterator[Node]                        # preorder, iterative
def token_hash(node, skip=None) -> str                  # short_hash over leaves; comments out; `skip` out by byte range
def has_syntax_error(tree) -> bool                      # tree.root_node.has_error
```

### Extractor classes

| Module | Class | Owner |
|---|---|---|
| `languages/rust_ast.py` | `RustASTExtractor()` | P12-b |
| `languages/c_ast.py` | `CExtractor()` | P12-b |
| `languages/cpp_ast.py` | `CppExtractor()` | P12-b |
| `languages/java_ast.py` | `JavaExtractor()` | P12-b |
| `languages/react_ast.py` | `ReactASTExtractor()`, all eight extensions, tier `tree-sitter` | P12-c |
| `languages/node_ts.py` | `NodeTsExtractor(node_parser, fallback)`, tier `native` or the fallback's | P12-c |

Importing them must work without tree-sitter and without msgpack.

### Node parser (`streamrag/parsers/node.py`, P12-d)

```python
class Reply(NamedTuple):
    status: str            # "ok" | "syntax" | "error" | "timeout" | "not_running"
    entities: list[dict]   # when ok
    reason: str = ""

class NodeParser:
    def __init__(self, command: Sequence[str] | None = None, on_running: Callable[[], None] | None = None) -> None
    def start(self) -> None                                     # returns at once; the start runs in a thread
    def parse(self, source: str, file_path: str, script_kind: str, on_sent=None) -> Reply    # blocking, any worker thread
    def state(self) -> str        # "not_started" | "running" | "restarting" | "fallback(<reason>)"
    def close(self) -> None
```

| Reply | Result of `NodeTsExtractor` | Counts as a parser failure |
|---|---|---|
| `ok` | `ok`, tier `native` | no, resets the count |
| `syntax` | `failed/syntax`; the fallback is not asked | no, resets the count |
| `error` (the server answered an exception, or the reply cannot be decoded) | `failed/parser_error` | only when it cannot be decoded |
| `timeout` | `failed/timeout`; the fallback is not asked | no |
| `not_running` (start failure, child exit, wait, off) | the fallback's result, tier `tree-sitter` | start failure and exit do |

### Wire (P12-c writes the Node side, P12-d the Python side)

Frames stay `[4 bytes big-endian length][msgpack]`, over stdin and stdout.

- First frame, sent unasked: `{hello: {protocol: 1, typescript: "<ts.version>"}}`. `PARSER_PROTOCOL = 1` is in `parsers/protocol.py`. There is no build id.
- Request: `{id, action: "parse", source, file_path, script_kind}`. No other action exists.
- Reply: `{id, ok: true, entities}`, `{id, ok: false, kind: "syntax", error}` or `{id, ok: false, kind: "error", error}`.
- The process exits with 0 when stdin ends. Only frames go to stdout; diagnostics go to stderr.
- An entity dict holds the contract's fields, with `entity_type` for the kind, `tags`, `typed_calls` and `ipc_calls` included.

---

## P12-a: Table, contract, registry, consumers, conformance harness (D-38, D-37)

**Files.**
- Modify: `streamrag/languages/table.py`, `base.py`, `registry.py`, `builtins.py`, `python.py`, `__init__.py`; `streamrag/models.py`; `streamrag/graph.py`;
  `streamrag/analysis.py`; `streamrag/bridge/update.py`, `link.py`, `resolve.py`, `modules.py`; `streamrag/mcp_tools/navigation.py`, `overview.py`,
  `visualization.py` (only a remaining extension literal); `pyproject.toml`; `scripts/launch.py`;
  `docs/architecture/modules/language-extractors.md`, `name-resolution.md`, `graph-model.md`, `python-extraction.md`.
- Create: `streamrag/languages/hashing.py` (if phase 7 did not), `tests/conformance/__init__.py`, `tests/conformance/python/fixture.py`,
  `tests/conformance/python/expected.json`, `tests/test_conformance.py`, `tests/test_language_table.py`, `tests/test_unread_parameters.py`.
- Delete, LAST: `streamrag/languages/{regex_base,typescript,javascript,react,rust,c,cpp,java}.py`, `tests/test_regex_base.py`.
- Tests to edit: `tests/test_languages.py`, `test_extraction_guard.py`, `test_extractor.py`, `test_models.py`, `test_dead_code_v3.py`, `test_analysis.py`, `test_resolver.py`,
  `test_module_index.py`, `test_multilang_integration.py`, `test_graph.py`, `test_graph_store.py`, `test_bridge.py`, `test_bridge_reconcile.py`, `test_bridge_link.py`,
  `test_incremental_equals_bulk.py`, `test_resolution_probes.py`. Another test that breaks through your change and is in no other list is yours.

**Tests first.**

1. `test_language_table.py`: registry lookups succeed for `a.mts`, `a.cts`, `a.mjs`, `a.cjs`, `A.TS`; `a.C` gives `unsupported`; `a.h` is language `cpp`, family `c`; no
   extension is in two rows; `ipc` is true for family `js` only; `can_handle` agrees with `language_for` on every row.
2. Same file: the extension-literal grep of "Done when" as a test, and a test that `build_registry(` occurs in `streamrag`, `hooks` and `scripts` only as its
   definition and one call in `streamrag/daemon/`.
3. `test_unread_parameters.py`: walk `streamrag/languages/*_ast.py` and `treesitter.py` with `ast`; fail on a parameter other than `self` that its function never reads.
4. `test_conformance.py`: one folder per language, `python typescript tsx javascript rust c cpp java`, each with `fixture.<ext>` and a hand-written `expected.json`:
   `{"entities": [...], "reformatted": "<same code with comments added and whitespace changed>", "rename": {"from": "...", "to": "...", "entity": "..."}}`.
   For every tier of the language: status `ok`, the tier the result names is the one asked for (a dead Node parser must not pass as a fallback), and equality with
   `entities` in kind, name, `line_start`, `line_end`, `calls`, `inherits`, `imports`, `type_refs`, `params`, `decorators`, `tags`. Then: every `signature_hash` is
   equal for `reformatted`; the renamed entity keeps its `structure_hash`; every hash matches `^[0-9a-f]{16}$`. Python also: a docstring edit keeps every `signature_hash`.
   Fail, do not skip, when a language folder is missing. `params` compare in order, the other name lists sorted.
   Test ids are `[<language>-<tier>]`, for example `[c-tree-sitter]`: the `-k` filters of b and c rely on it (a bare `c` or `java` matches too much).
   Tiers: `ast`; `native` through `build_registry(NodeParser())`, closed at the end; `tree-sitter` through `build_registry(None)`.
5. Graph level: `emit("x")` in Java creates no reference; `invoke('save')` in TypeScript links to a Rust `#[tauri::command] fn save` as `calls` with `via = convention`,
   whichever file arrives first; a plain `save()` does not; a function called `hook` gets no `decorated_by` link from a tag.
6. Three `impl Foo` blocks give one class node `Foo`; `mod a { fn f() {} }` gives one function `a.f` and nothing for `a`; a call to `f` in `a.c` links to `f` in `a.h`.

**Steps.**

1. First: `table.py`, `hashing.py`, the contract text in the `LanguageExtractor` docstring, the signature of `build_registry`, the harness. b and c need them.
2. `builtins.py` stays the data file. Move the type names out of `rust_ast.py:62-93` and `java.py:255-291` into it if a row needs them.
3. `registry.py`: one lookup through `language_for`; import extractor modules inside the function. Delete the seven `_create_native_*` factories with their
   `except ImportError`, the `_create_*_extractor` functions and `_SOCKET_DIR`. A tier that cannot be built gives `failed/parser_error`, not `unsupported`. Add the guard clock.
4. Delete the extension copies: `models.SUPPORTED_EXTENSIONS`, `_LANG_BUILTINS`, the lists in extractor classes. (`JS_EXTENSIONS` is P12-c's, `_PARSER_EXTENSIONS` P12-d's.)
   Rewrite the literals in `graph.py`, `analysis.py`, `mcp_tools/`. "The same language" in `resolve.py` and `modules.py` is the family.
5. `link.py` and `resolve.py`: check that `ipc_calls` goes to `resolve_convention` only and `calls` never does. The referrer index of `graph.py` must cover
   `ipc_calls`, or a Rust file added later is never linked. Tags are not referrers.
6. `analysis.py` reads `tags` for the component exemption. Remove `component` from entry decorators in `table.py` if it is there.
7. `update.py`: an unchanged text with a given new extraction is applied and its tier stored; P12-d needs this. Such a change lists added and removed names only (D-28).
8. `pyproject.toml` and `REQUIREMENTS` (`scripts/launch.py:23-31`): `msgpack`, `tree-sitter` and the grammars `-typescript`, `-javascript`, `-rust`, `-c`, `-cpp`, `-java`
   are base dependencies, the same specifiers in both. Leave the `ast` and `parsers` extras as empty lists: CI installs them until phase 13, which also does the lock.
9. When b's and c's fixtures pass, delete the regex sources.
10. The four module pages describe what is built.

**Traps.**
- `models` -> `languages.table` -> `languages/__init__` -> `registry` -> `base` -> `models` is a cycle. Test `python -c "import streamrag.models"` and
  `python -c "import streamrag.languages"` in fresh processes. Nothing imports a grammar at module level.
- `tests/conformance/python/fixture.py` is linted by ruff `F`: use every import in it, or add a per-file ignore in `pyproject.toml`.
- `tests/conformance/` JSON holds source text; escape newlines and keep it hand-written. Never generate `expected.json` from a tier's output.
- The version does not change in this phase, so state files of earlier runs still load. Delete old development state when testing.

**Done when.**
- `ls streamrag/languages/{regex_base,typescript,javascript,react,rust,c,cpp,java}.py` fails for every path.
- `python -m pytest tests/test_conformance.py tests/test_language_table.py tests/test_unread_parameters.py tests/test_languages.py tests/test_incremental_equals_bulk.py tests/test_resolution_probes.py -q --require-native` passes with no skip.
- `grep -rnE "[\"']\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|mts|cts|rs|c|cc|cpp|cxx|h|hh|hpp|hxx|java)[\"']" streamrag --include=*.py | grep -v "^streamrag/languages/table.py:"` prints nothing (77 lines in 21 files at 3.0.0).
- `grep -rn "SUPPORTED_EXTENSIONS\|_LANG_BUILTINS\|_SOCKET_DIR\|create_default_registry" streamrag tests hooks scripts benchmarks` prints nothing.
- `grep -rn "build_registry(" streamrag hooks scripts` shows the definition and one call in `streamrag/daemon/`.

---

## P12-b: Rust, C, C++ and Java on tree-sitter (D-37, D-38)

**Files.**
- Modify: `streamrag/languages/rust_ast.py` (1,358 lines; the project's limit is 800, so split off `rust_calls.py`).
- Create: `streamrag/languages/treesitter.py`, `c_ast.py`, `cpp_ast.py`, `java_ast.py`, `rust_calls.py`;
  `tests/conformance/rust/{fixture.rs,expected.json}`, `c/{fixture.c,expected.json}`, `cpp/{fixture.cpp,expected.json}`, `java/{fixture.java,expected.json}`;
  `tests/test_treesitter.py`, `test_rust_ast.py`, `test_c_ast.py`, `test_cpp_ast.py`, `test_java_ast.py`.
- Delete: `tests/test_rust_extractor.py`, `test_c_extractor.py`, `test_cpp_extractor.py`, `test_java_extractor.py`, `test_rust_native.py`, `test_c_native.py`,
  `test_cpp_native.py`, `test_java_native.py`. Port their still-true assertions first.
- Not yours: the regex sources (P12-a), `parsers/` (P12-d).

**Tests first.**

- `test_treesitter.py`: `token_hash` is equal after adding line, block and trailing comments and after re-indenting, and differs after changing a literal; `skip` removes only
  that token (function `e` in `export function e`); 5,000 nested parentheses do not raise; two threads on one grammar give the serial result.
- Rust: `impl Foo { fn new() -> Foo {..} }` gives `Foo.new`; three `impl` blocks and the struct give one class; `impl Trait for Foo` adds `Trait` to `inherits`;
  `self.x()` in `impl B` in `mod a` emits `a.B.x` (today `scope[0]`, 1133-1136); `use` in an inline `mod` gives an import entity and a `use` in a function body gives none (181-183);
  an attribute, then a comment, then a function: the attribute is in `decorators` (465-469); `mod a` gives no entity; `foo::<u8>(1)` calls `foo`; nested `{sub::{Z, W}}`; no `emit` strings.
- C: `("word " * 4801)[:24001]` as `a.c` returns inside the 5 s guard; one unreadable macro call and two functions give `ok` with both functions; `#define MAX 10` before
  `int f(void) {` leaves `f` its own first line; `else if (` is no call; `static int *f(int x)` is `f`; `typedef struct {..} T` gives class `T`; a prototype in a header.
- C++: `int n::A::z() {}` is `n.A.z`; a method in the class body is `A.m`; `return compute(1);` and `delete make(2);` define nothing; bases in `inherits`.
- Java: constructor `A.A`, inner class `A.In`, interface method `I.q`, field `A.f` as variable with its initialiser's calls, annotations in `decorators`, enum and record as class.
- Rust and Java: any root error gives `failed/syntax`.

**Steps.**

1. Land `treesitter.py` first; P12-c needs it. One parser object per grammar and thread (`threading.local`). `tree_sitter_typescript` has `language_typescript` and
   `language_tsx`; the other grammars have `language`.
2. The shared walker is driven by a node table per language: node type -> (entity kind, name field, body field, opens a scope), call, import and comment node types. Add a hook only
   where a table cannot say it: the C declarator chain, Rust `impl`. Use `child_by_field_name`, not child order.
3. Rust on the same walker where it fits; keep the parts that work (`use` parsing, type references, parameters). Delete `_COMBINED_BUILTINS`, `_COMBINED_COMMON`,
   `_TYPE_BUILTINS`, `_RUST_EMIT_METHODS` and every filter on them.
4. Prototypes: D-38's check needs `f` in `a.h` to be a target, "the one definition of `f` in `a.h`". Use an inline function with a body in that check. A prototype without a body
   emits no entity in C and C++, or the definition elsewhere gets a second candidate. Trait signatures and interface methods are members and stay.
5. `self`-typed calls: `self.x()` names a type the extractor knows from the enclosing `impl`. D-37 says it "emits `a.B.x`"; put it in `typed_calls` under D-36's rule, as Python does.
6. Syntax flag from the table. Strict: root error gives `failed/syntax`. Not strict (C, C++): skip each top-level declaration whose subtree holds an error node and
   return `ok` with the rest, even when nothing is left. Measured while planning: 0 of 38 Rust and 0 of 2 Java files here have an error node; most C headers under `/usr/include` do.
7. `module_code`: C and C++ file-scope initialisers that call; Rust top-level macro calls. A constant or static keeps its own calls.

**Traps.**
- Offsets are UTF-8 bytes: slice bytes, never the `str`. Lone surrogates: `surrogatepass` in, `errors="replace"` out.
- Comment nodes are `comment` (C, C++), `line_comment` and `block_comment` (Rust, Java). In C, `preproc_arg` is one raw token that includes a trailing comment: strip it before hashing.
- `structure_hash` skips the declaration's own name token, not every token with that text.
- `impl Trait for Type` with `Type` in another file has nowhere to put `Trait`: leave it out.
- An `extern "C" {}` or `namespace {}` block is one top-level declaration: apply the skip rule to its members, or one macro hides the whole header. Tell P12-a, who writes `language-extractors.md`.
- C++ `A()` in a class body is a `declaration` with a `function_declarator`.
- No recursion over the tree: a `RecursionError` becomes `too_complex` and loses the file.

**Done when.**
- `python -m pytest tests/test_treesitter.py tests/test_rust_ast.py tests/test_c_ast.py tests/test_cpp_ast.py tests/test_java_ast.py -q --require-native` passes with no skip.
- `python -m pytest tests/test_conformance.py -k "[rust- or [c- or [cpp- or [java-" -q --require-native` passes with no skip.
- `wc -l streamrag/languages/{treesitter,rust_ast,rust_calls,c_ast,cpp_ast,java_ast}.py` shows no file over 800.
- `grep -n "BUILTINS\|COMMON_METHODS\|_EMIT_" streamrag/languages/{treesitter,rust_ast,rust_calls,c_ast,cpp_ast,java_ast}.py` prints nothing.

---

## P12-c: TypeScript and JavaScript on both tiers (D-37, D-38)

**Files.**
- Modify: `parsers/typescript/src/parser.ts`, `receivers.ts`, `server.ts`; `parsers/typescript/dist/server.js` (built); `streamrag/languages/react_ast.py`; `streamrag/bridge/js_modules.py`.
- Create: `streamrag/languages/node_ts.py`, `react_tags.py`, `react_calls.py` (split of `react_ast.py`, 1,497 lines);
  `tests/conformance/typescript/{fixture.ts,expected.json}`, `tsx/{fixture.tsx,expected.json}`, `javascript/{fixture.js,expected.json}`; `tests/test_node_ts.py`.
- Delete: `tests/test_typescript_extractor.py`, `test_javascript_extractor.py`, `test_react_extractor.py`, `test_react_registry_fallback.py`, `test_typescript_native.py`. Port the still-true cases.
- Tests to edit: `tests/test_react_ast_extractor.py`, `test_react_ast_accuracy.py`, `test_js_modules.py`.

`package.json` and its build command stay as they are. There is no `build.json`, no build script and no build id.

**Tests first.** No test starts `node` itself (D-42): go through `build_registry(NodeParser())` or `index_project`.

- `test_node_ts.py`, with a stub object in place of `NodeParser`: one test per row of the reply table above; the `script_kind` passed is the table's; `restart_clock` is called when the
  request is sent and when the fallback starts; a malformed import pair is dropped, not raised.
- Both tiers: `function outer(){ doThing(1); }` gives exactly one function; `const x = ;` in a `.ts` file gives `failed/syntax`; every JavaScript row of the import table; `console.log()` and
  `arr.map()` are in `calls` as written; `invoke('save')` gives `ipc_calls == ["save"]` and no `save` or `invoke` in `calls`; class field `x = f()` gives variable `A.x` with call `f` and
  the class does not list `f`; `#p` and static fields too; anonymous default function and class are named `default`.
- Tags on both tiers: `useThing` is `hook`; `withAuth` is `hoc`; a function returning `<div/>` is `component`, in lower case too; a fragment and an arrow with a JSX body count;
  `function Load(): Promise<void> { return fetchAll<Item>(); }` is not one; JSX returned only by a nested callback does not count.
- `test_js_modules.py`: default import through `export default function`; a default import of a module with no default gives no link. Replace the socket fixture (18-34).

**Steps.**

1. `parser.ts` is the reference for behaviour the contract leaves open, because it is the tier with measured accuracy: change `react_ast.py` to match it. Nested entities come from function
   declarations inside named function declarations, not from inside methods or arrows (`calledFunction` depends on this).
2. `parser.ts`: delete `TS_BUILTINS`, `TS_COMMON_METHODS`, `TS_TYPE_BUILTINS` (32-95), `isBuiltinCall` and every use; delete `getScriptKind` and take the kind from the request; 16-character
   token hashes for `sha256Short`; the import pairs (`extractImports`: today a default import carries its local name, a side effect `*`, `require` its name, and a destructured rename loses the
   original); `default` entities in `extractReExports`; class fields as variables; `extractModuleCode` spanning line 1 to the last line and covering every top-level call; tags; `ipc_calls`.
3. A name from `receiverType` goes in `typed_calls` (`getCalleeName`). A receiver that is not inferred stays as written in `calls`. `react_ast.py` must infer what the fixtures use: at least
   `this.m()`, `super.m()` and `new X().m()`. What it cannot infer it omits from `typed_calls` and writes as in the source.
4. Syntax errors: `(sourceFile as any).parseDiagnostics.length > 0` gives `kind: "syntax"`. Checked while planning on 3,515 JavaScript and TypeScript files of the benchmark projects: none has one.
5. `server.ts`: the hello frame first, then frames from `process.stdin` to `process.stdout`, `id` echoed, exit 0 on `end`. Delete `ping`, `shutdown`, `--socket` and the PID file. Collect chunks
   in a list and join once per frame: `Buffer.concat` per chunk (line 77) is quadratic. Catch per request, so one bad file does not end the process.
6. `react_ast.py`: grammar from the table; delete `_is_available`, `_create_tsx_parser`, the regex post-passes (from 1321), the IPC list and the builtin filters; use `treesitter.py`. Remove the
   parameters never read: `declarator_node` and `lines` in `_extract_arrow_function` and `_extract_call_wrapper`, `lines` in `_extract_method`, `_extract_interface`, `_extract_enum`,
   `_extract_type_alias` (536, 581, 705, 750, 788, 824). A root error gives `failed/syntax`.
7. `react_tags.py` is the Python half of the tag rule; the Node half is in `parser.ts`. The fixtures hold them equal.
8. `js_modules.py`: extensions from the table, `JS_EXTENSIONS` deleted; original `default` means a default import and `""` a side effect, so shape guesses go. The filter in
   `_follow` for `original == "*"` keeps working for `require` and `import * as`.
9. Build with `npm ci && npm run typecheck && npm run build` and leave `dist/server.js` built.

**Traps.**
- `node.getChildren()` returns JSDoc nodes first: skip `ts.isJSDoc`. `getChildren` recursion on deep files: walk iteratively.
- The JavaScript grammar differs from the TypeScript ones: `class_heritage` holds the base directly; fields are `field_definition` with `property`, not `public_field_definition` with `name`;
  parameters are not wrapped in `required_parameter`; an anonymous default class is `class`.
- `namespace N {}` is an `expression_statement` holding an `internal_module` in tree-sitter.
- 15 of 2,639 valid `.ts` files of the benchmark projects have a tree-sitter error node, zod's `schemas.ts` among them. On the fallback they are `failed/syntax`, as D-37 says.
- With field variables the caller of a call in a field is `A.x`, where `truth_typescript.js` says `A`. P12-d adapts `run.py`; tell them if your names differ.
- Removing the filters makes entities larger. If a same-file definition is called `map` or `get`, the resolver's rule 1 now sees it; that is intended (D-33).

**Done when.**
- `cd parsers/typescript && npm ci && npm run typecheck && npm run build` succeeds, and a second build leaves `sha256sum dist/server.js` unchanged.
- `python -m pytest tests/test_node_ts.py tests/test_js_modules.py tests/test_react_ast_extractor.py tests/test_react_ast_accuracy.py -q --require-native` and `python -m pytest tests/test_conformance.py -k "[typescript- or [tsx- or [javascript-" -q --require-native` pass with no skip.
- `grep -n "getScriptKind\|'ping'\|'shutdown'\|substring(0, 12)\|TS_BUILTINS" parsers/typescript/src/*.ts` prints nothing.
- `grep -n "BUILTINS\|COMMON_METHODS" streamrag/languages/{node_ts,react_ast,react_calls,react_tags}.py` prints nothing, and none of the four is over 800 lines.

---

## P12-d: The Node child, its health, the daemon, and the removals (D-37)

**Files.**
- Modify: `streamrag/parsers/protocol.py`; `streamrag/daemon/ingest.py`, `server.py`, `notices.py`; `streamrag/cli.py`; `benchmarks/accuracy/run.py`; `benchmarks/results/accuracy.json`;
  `.github/workflows/correctness.yml`; `.gitignore`; `README.md`; `SETUP.md`; `CLAUDE.md`; `CHANGELOG.md`; `docs/architecture/README.md`;
  `docs/architecture/modules/native-parsers.md`, `daemon.md`, `update-pipeline.md`.
- Create: `streamrag/parsers/node.py`, `tests/test_node_parser.py`, `tests/test_parser_health.py`.
- Delete: `parsers/rust/`, `parsers/java/` (its untracked `target/` output too), `streamrag/parsers/bridge.py`, `manager.py`, `wrapper.py`; `tests/test_native_wiring.py`,
  `test_native_wrapper.py`, `test_parser_bridge.py`, `test_parser_cache.py`, `test_parser_manager.py`.
- Tests to edit: `tests/conftest.py`, `test_parser_protocol.py`, `test_cli.py`, `test_contracts.py`, `test_daemon.py`, `test_ingest.py`, `test_file_watcher.py`, `test_auto_init.py`,
  `test_end_to_end.py`, `test_launch_regressions.py`.

**Tests first.** `test_node_parser.py` uses a stub child: a small Python script that speaks the frames, given as `command`. Clock and waits are injected.

1. Four threads parse four files through one `NodeParser`: each gets the reply with its own `id`, from one child.
2. First frame with `protocol: 2` gives `fallback(protocol_mismatch)`; no first frame within the (injected) 10 s is a start failure; no `node` on PATH gives `fallback(node_missing)` at once.
3. A child that never answers one request: that file gives `timeout`, the next request has a new child pid, the failure count is unchanged.
4. Failures: wait 1 s after the first in a row, 5 s after the second, off for good after the third; one parsed file resets the count; during a wait `state()` is `restarting` and `parse`
   returns `not_running` at once.
5. Killing an idle child is noticed without a request and leads back to `running`, and `on_running` is called each time.
6. Two requests queued behind a slow one: the second's budget starts when it is written.
7. Lines on the child's stderr appear in the daemon log with the prefix `parser:`; a child that writes a lot to stderr does not block.
8. `close()` ends the child and later calls are `not_running`; killing the parent process with SIGKILL ends the child.

`test_parser_health.py` (marker `integration`, the `real_daemon` fixture and a real `node`):

9. Ping is `not_started` for a Python-only project and `running` after a `.ts` file is ingested; no `*.sock` or `*.pid` under a `parsers` path of the state directory.
10. Three kills in a row, with no edit between them, leave `fallback(crashed)`, daemon state `ready`; a `.ts` file edited then is indexed with tier `tree-sitter`, and an answer that touches it
    carries `fallback_parser`.
11. One kill, an edit during the wait, then waiting: `running` is back, every file stored as `tree-sitter` with one of the eight extensions is `native`, and the journal has no entry for a
    file whose names did not change.
12. `const x = ;` in a `.ts` file: `failed/syntax`, the earlier nodes stay.
13. `node` removed from PATH: `fallback(node_missing)`, and `status --json` returns a summary.
14. A second daemon on another project has its own child. Daemon exit leaves no child (list children with psutil before the stop).

**Steps.**

1. `node.py`: one class. One lock around a request and its reply; `subprocess.Popen` with three pipes. Read stdout with a deadline, not with a blocking `read(n)`. A reader thread copies stderr
   to the logger. A timeout kills the child and the next request starts a new one with no wait. Constants together at the top: start 10 s, waits `(1, 5)`, off at 3.
2. Restarts are driven by a timer, not by the next request, and end of file on stdout is noticed while idle. Otherwise tests 5, 10 and 11 cannot pass.
3. While the first start runs, `state()` is `not_started` and requests wait for it: do not send the first index to the fallback because Node needs a few hundred milliseconds. This wait does not
   count in the 5 s, so it is bounded by the 10 s start limit. In a restart wait, requests use the fallback.
4. `ingest.py`: builds the `NodeParser` and makes the one call of `build_registry`, shared by the daemon's start and `index_project`, which closes its parser on exit. The file gate is
   `registry.can_handle`. The parser is started off the loop at the first ingested file with one of the eight extensions, or when loaded state holds one. Delete `_parser_manager`, `_parsers_tried`,
   `_start_parsers_for`, `_stop_parsers_if_unused`, `_PARSER_EXTENSIONS` wherever phase 9 left them.
5. `on_running` is called on a parser thread: hand it to the loop (`call_soon_threadsafe`), then queue every file whose stored tier is `tree-sitter` and whose table tier is `native`. These must
   skip the "hash unchanged" shortcut.
6. `server.py`: ping `parsers: {typescript: <state()>}`; `close()` in every shutdown path before the instance lock is released. The daemon state stays `ready`: there is no degraded reason for the
   parser. `notices.py`: `fallback_parser` when an answer touches a file whose stored tier is `tree-sitter` and whose table tier is `native`.
7. `cli.py`: `doctor` drops the Java and the C/C++ lines (107-142) and both `doctor` and `status` show the value from ping. Keep it small: phase 13 rewrites both. The dashboard is phase 14,
   which reads the same ping field.
8. `protocol.py`: framing plus `PARSER_PROTOCOL = 1`. msgpack stays imported inside functions, so `import streamrag` needs only the standard library.
9. Removals: both parser folders, the `/parsers/rust/target/` rule of `.gitignore`, the jar assertion at `tests/test_cli.py:74`. `git rm -r` leaves untracked files in `parsers/java/target`: remove
   the folder after checking with `git status --ignored parsers/java` that only build output is left.
10. CI: `npm ci`, typecheck, build and `git diff --exit-code dist` stay; no Rust or Java toolchain; the suite runs with `--require-native`. `conftest.py`: that option also covers the test
    files of this phase.
11. `run.py`: it already uses `index_project`. In `caller()` a variable `A.x` whose `A` is a class counts as `A`; remove what is left of the manager. When a, b and c are in, run it
    against the committed baseline. A changed baseline is a reviewed change of `accuracy.json` in the same change (D-41): report the cause of each difference and do not lower it silently.
12. Documentation as built: the parser part of `docs/architecture/README.md`, `CLAUDE.md`'s extractor and parser tables, "Building the parsers" in SETUP.md (26-34: only the TypeScript line stays),
    README lines about parsing, a changelog entry. Do not edit `paper/`. Figures are phase 17.

**Traps.**
- Reparsing after a restart resets the failure count. In test 10 make no edit between the kills and have no file with tier `tree-sitter`, or the count never reaches three.
- A child started by the daemon's other subprocess calls must not inherit the pipe ends, or the parser never sees the end of stdin. Do not pass `close_fds=False`.
- `wait()` after `kill()`, or the leftover-child test sees zombies.
- A guard thread that was given up may still hold the lock: the request's own deadline must release it.
- On macOS a daemon started by an app may have no `node` on PATH; log the PATH that was searched.
- `parsers/typescript/dist/server.js` is found relative to the package, not to the working directory.
- `tests/test_contracts.py`: remove the expected-failure mark of `fallback_parser`.
- `benchmarks/results/` is in `.gitignore`: check with `git ls-files benchmarks/results` that phase 1 tracked `accuracy.json`.

**Done when.**
- `ls parsers/rust parsers/java streamrag/parsers/bridge.py streamrag/parsers/manager.py streamrag/parsers/wrapper.py` fails for every path; `grep -n "parser.jar" tests/test_cli.py` prints nothing.
- `python -m pytest tests/test_node_parser.py tests/test_parser_health.py tests/test_parser_protocol.py tests/test_cli.py tests/test_contracts.py -q --require-native` passes with no skip.
- `grep -rnE "ParserDaemonManager|NativeParserBridge|NativeExtractor|typescript\.sock|_PARSER_EXTENSIONS|parser_off" streamrag tests benchmarks hooks scripts` prints nothing.
- `find "$STATE" -path "*parsers*" \( -name "*.sock" -o -name "*.pid" \)` prints nothing after indexing a TypeScript fixture, with `STATE` the state directory of the test's temporary home.
- `python benchmarks/accuracy/run.py --check` exits 0.

## After all four

The last to finish runs `python -m pytest tests/ -q --require-native`, `ruff check --select E9,F streamrag hooks scripts tests benchmarks` and the accuracy check, and changes nothing outside
their own files without telling the owner.

## Readings of the decisions made here (tell the reviewer)

- `self.x()` in Rust goes in `typed_calls` (D-36's rule); D-37 only says "emits".
- An undecodable reply is `failed/parser_error` for that file (D-29) and also counts as a parser failure (D-37).
- "A syntax error resets the failure count": the parser answered, so the file counts as handled. D-37 says "one parsed file".
- `state()` during the first start is `not_started`; D-37 has no value for "starting".
- C and C++ prototypes emit no entity; the skip rule is applied inside `extern "C"` and `namespace` blocks.
