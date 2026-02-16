# Native AST Implementation — Session Prompt

Copy everything below this line and paste it as your first message in a new Claude Code session:

---

I need you to implement native AST parsers for StreamRAG. This is a large, multi-phase project. Quality is critical — use subagent-driven development with code reviews to ensure zero bugs at completion.

**Use the `superpowers:subagent-driven-development` skill to execute this.** Dispatch a fresh subagent per task, run two-stage review (spec compliance then code quality) after each task, and run a comprehensive phase-level review after each phase completes.

## Context

StreamRAG is at `/Users/krrish/StreamRAG/`. It's a real-time incremental code graph system for Claude Code (~6,700 LOC Python, 715+ tests). Currently it uses regex-based parsers for TypeScript, JavaScript, C, C++, and Java. Python already uses `ast` (stdlib). React/TSX and Rust have optional tree-sitter extractors.

**We're replacing all regex parsers with native compiler-level AST parsers** — each language parsed by its own compiler, running as a persistent daemon. No tree-sitter. No regex for parsing.

**Read these files first (in order):**
1. `/Users/krrish/StreamRAG/CLAUDE.md` — project rules, deployment steps, testing
2. `/Users/krrish/StreamRAG/docs/plans/2026-02-15-native-ast-design.md` — full architecture design doc
3. `/Users/krrish/StreamRAG/docs/plans/2026-02-15-native-ast-plan.md` — detailed 17-task implementation plan with code samples
4. `/Users/krrish/StreamRAG/streamrag/languages/base.py` — `LanguageExtractor` ABC (interface all extractors implement)
5. `/Users/krrish/StreamRAG/streamrag/models.py` — `ASTEntity` dataclass (what parsers must output)
6. `/Users/krrish/StreamRAG/streamrag/languages/builtins.py` — per-language builtin filter sets (TS, Rust, C, C++, Java)
7. `/Users/krrish/StreamRAG/streamrag/languages/registry.py` — how extractors are registered and fallback works
8. `/Users/krrish/StreamRAG/streamrag/extractor.py` — Python AST extractor (the gold standard to match in quality)
9. `/Users/krrish/StreamRAG/streamrag/daemon.py` — existing daemon pattern (Unix socket server for reference)

## Quality Process — MANDATORY

This project uses **subagent-driven development** with strict quality gates. Follow this process for every task:

### Per-Task Workflow

```
1. Dispatch implementer subagent with full task spec + context
   ↓
2. Implementer writes tests FIRST (TDD), implements, runs tests, self-reviews, commits
   ↓
3. Dispatch spec compliance reviewer subagent
   - Reads actual code (does NOT trust implementer's report)
   - Verifies every requirement was implemented — nothing missing, nothing extra
   - If issues found → implementer fixes → spec reviewer re-reviews
   ↓
4. Dispatch code quality reviewer subagent (superpowers:code-reviewer)
   - Reviews for bugs, edge cases, error handling, naming, test quality
   - If issues found → implementer fixes → quality reviewer re-reviews
   ↓
5. Only after BOTH reviews pass → mark task complete, move to next
```

### Phase-Level Gateway Reviews

After every phase completes (all tasks in that phase pass their individual reviews), run a **phase gateway review** before starting the next phase:

1. **Run the full test suite:** `python -m pytest tests/ -x -q` — all tests must pass
2. **Dispatch a comprehensive code reviewer subagent** that reviews ALL code written in the entire phase:
   - Check cross-task consistency (do the pieces fit together correctly?)
   - Check for integration bugs between tasks
   - Verify the phase's deliverable works end-to-end
   - Check for any technical debt or shortcuts that slipped through individual reviews
3. Fix any issues found before moving to the next phase

### Review Frequency Summary

| Trigger | Review Type | What Gets Reviewed |
|---------|-------------|-------------------|
| After every task | Spec compliance review | Does code match task requirements? |
| After every task | Code quality review | Is code well-built, tested, no bugs? |
| After every phase | Full test suite run | No regressions anywhere? |
| After every phase | Cross-task integration review | Do all phase tasks work together? |
| After all 17 tasks | Final comprehensive review | Entire implementation end-to-end |

### Final Comprehensive Review (After Task 17)

Before declaring the project complete, dispatch a final reviewer that:
1. Reads every file created/modified across all phases
2. Verifies the full pipeline works: source → daemon → msgpack → bridge → ASTEntity
3. Runs `python -m pytest tests/ -x -q` one last time
4. Checks that all 10 rules (see bottom) are satisfied
5. Confirms zero TODO/FIXME/HACK comments were left behind
6. Verifies all daemons start, respond to ping, parse correctly, and shut down cleanly

**Do NOT declare the project complete until the final review passes with zero issues.**

## Architecture

3 daemon processes, each a persistent server on a Unix domain socket, speaking **MessagePack** (not JSON):

| Daemon | Runtime | Parser Library | Languages |
|--------|---------|----------------|-----------|
| **Node.js** | Node ≥ 18 | TypeScript compiler API (`ts.createSourceFile`) | `.ts`, `.tsx`, `.js`, `.jsx`, `.mjs`, `.cjs` |
| **Rust binary** | Native | `syn` crate (Rust) + statically-linked `libclang` via `clang-sys` (C/C++) | `.rs`, `.c`, `.cpp`, `.cc`, `.cxx`, `.h`, `.hpp` |
| **JVM** | Java ≥ 17 | JavaParser (`com.github.javaparser`) | `.java` |

**Why these specific parsers:**
- TypeScript compiler API = the same parser VS Code uses, 100% syntax fidelity
- `syn` = the standard Rust parser crate (used by rustfmt, clippy, proc macros)
- `libclang` = the actual Clang compiler frontend, statically linked (~50MB binary), **zero runtime deps** — no Xcode, no LLVM, no libclang-dev needed on user's machine
- JavaParser = mature Java grammar parser, no javac needed

**Two-tier fallback per language:**
```
Native parser daemon (full accuracy) → Regex extractor (baseline, always available)
```

## Protocol

All 3 daemons use the same wire protocol:

- **Transport:** Unix domain sockets at `~/.claude/streamrag/parsers/{language}.sock`
- **Framing:** Length-prefixed msgpack: `[4 bytes big-endian uint32 length][msgpack payload]`
- **PID files:** `~/.claude/streamrag/parsers/{language}.pid`

**Request:**
```python
{"action": "parse", "source": b"<raw source bytes>", "file_path": "src/main.ts"}
{"action": "ping"}
{"action": "shutdown"}
```

**Success response:**
```python
{"ok": True, "entities": [<ASTEntity-compatible dicts>]}
```

**Error response:**
```python
{"ok": False, "error": "SyntaxError at line 42", "entities": []}
```

**Each entity dict must have these exact fields:**
- `entity_type`: `"function"` | `"class"` | `"variable"` | `"import"` | `"module_code"`
- `name`: hierarchically scoped (e.g., `"ClassName.methodName"`, `"Namespace::function"`)
- `line_start`, `line_end`: 1-indexed integers
- `signature_hash`: SHA256[:12] hex of the full entity source text
- `structure_hash`: SHA256[:12] hex of entity text with the name replaced by `"___"`
- `calls`: list of function/method call names (filtered through language builtins from `builtins.py`)
- `inherits`: list of base classes/interfaces/traits
- `type_refs`: list of type annotation references (filtered through type builtins)
- `decorators`: list of decorator/annotation names
- `imports`: list of `[module, name]` pairs
- `params`: list of parameter names

## Directory Structure

```
StreamRAG/
├── streamrag/
│   ├── parsers/              # NEW — Python glue layer
│   │   ├── __init__.py
│   │   ├── protocol.py       # msgpack encode/decode, length-prefixed framing
│   │   ├── bridge.py         # NativeParserBridge: async socket client
│   │   ├── wrapper.py        # NativeExtractor: LanguageExtractor ABC wrapper
│   │   └── manager.py        # ParserDaemonManager: start/stop/health-check
│   └── languages/            # existing
│       ├── registry.py       # MODIFY — wire native extractors in
│       └── ...
├── parsers/                  # NEW — native parser daemon source code
│   ├── typescript/           # Node.js daemon
│   │   ├── package.json
│   │   ├── tsconfig.json
│   │   └── src/
│   │       ├── server.ts     # Unix socket server + msgpack framing
│   │       └── parser.ts     # TS compiler API entity extraction
│   ├── rust/                 # Rust daemon (handles Rust + C + C++)
│   │   ├── Cargo.toml
│   │   └── src/
│   │       ├── main.rs       # Unix socket server + msgpack + routing
│   │       ├── rust_parser.rs # syn-based Rust extraction
│   │       ├── c_parser.rs   # libclang-based C extraction
│   │       └── cpp_parser.rs # libclang-based C++ extraction
│   └── java/                 # JVM daemon
│       ├── pom.xml
│       └── src/main/java/streamrag/
│           ├── Server.java   # Unix socket server + msgpack
│           └── Parser.java   # JavaParser entity extraction
└── tests/
    ├── test_parser_protocol.py    # NEW
    ├── test_parser_bridge.py      # NEW
    ├── test_native_wrapper.py     # NEW
    ├── test_parser_manager.py     # NEW
    ├── test_typescript_native.py  # NEW
    ├── test_rust_native.py        # NEW
    ├── test_c_native.py           # NEW
    ├── test_cpp_native.py         # NEW
    └── test_java_native.py        # NEW
```

## Tasks — Implement In Order

**IMPORTANT: The authoritative implementation plan is at `/Users/krrish/StreamRAG/docs/plans/2026-02-15-native-ast-plan.md`.** It contains the full 17-task breakdown with complete code samples, test code, exact file paths, and step-by-step instructions. **You MUST follow that plan exactly** — the task descriptions below are condensed summaries for reference only. When implementing, always read the corresponding task from the plan file for the full spec, code, and test code.

For each task: implementer subagent (with full task text from plan file) → spec review → code quality review → commit. After each phase: full test suite + cross-task integration review.

---

### Phase 1: Python Glue Layer (Tasks 1–4)

**Task 1: Protocol module** (`streamrag/parsers/protocol.py`)
- `encode_request(action, source, file_path)` → msgpack bytes
- `decode_response(data)` → dict
- `frame_message(payload)` → length-prefixed bytes
- `unframe_message(data)` → payload bytes
- Install: `pip install msgpack --break-system-packages`
- Tests: `tests/test_parser_protocol.py`

**Task 2: NativeParserBridge** (`streamrag/parsers/bridge.py`)
- Async socket client connecting to parser daemons
- `ping()` → bool, `parse(source, file_path)` → list of dicts or None
- Graceful failure: returns None on connection error (never crashes)
- Uses length-prefixed msgpack framing from protocol.py
- Tests: `tests/test_parser_bridge.py` — test with mock socket server

**Task 3: NativeExtractor wrapper** (`streamrag/parsers/wrapper.py`)
- Implements `LanguageExtractor` ABC
- `extract(source, file_path)` → tries bridge.parse(), converts dicts to `ASTEntity` objects
- Falls back to provided regex extractor on daemon failure
- `can_handle(file_path)` → checks file extensions
- Tests: `tests/test_native_wrapper.py` — test fallback behavior, dict→ASTEntity conversion

**Task 4: ParserDaemonManager** (`streamrag/parsers/manager.py`)
- `start(language)` → spawn daemon subprocess
- `stop(language)` → shutdown command, cleanup socket/pid
- `ensure_running(language)` → start if needed, health check if running
- `stop_all()` → shut down everything
- Daemon commands:
  - `node parsers/typescript/dist/server.js --socket <path>`
  - `parsers/rust/target/release/streamrag-parser --socket <path>`
  - `java -jar parsers/java/target/parser.jar --socket <path>`
- Tests: `tests/test_parser_manager.py`

**Phase 1 gateway:**
- Run `python -m pytest tests/ -x -q` — verify zero regressions against existing 715 tests
- Dispatch cross-task integration reviewer: verify protocol.py, bridge.py, wrapper.py, and manager.py all fit together correctly
- Verify: bridge uses protocol correctly, wrapper handles bridge failures, manager lifecycle is clean

---

### Phase 2: TypeScript/JavaScript Parser (Tasks 5–7)

**Task 5: Node.js project + server** (`parsers/typescript/`)
- `package.json` with `typescript` ^5.4 and `@msgpack/msgpack` ^3.0
- `src/server.ts`: Unix socket server (`net.createServer`), length-prefixed msgpack framing
- CLI: `--socket <path>` argument
- Handle `parse`, `ping`, `shutdown` actions
- Tests: Unit test that server starts, responds to ping, shuts down cleanly

**Task 6: TS/JS entity extraction** (`parsers/typescript/src/parser.ts`)
- Use `ts.createSourceFile(fileName, source, ScriptTarget.Latest, true, scriptKind)`
- ScriptKind: `.ts` → TS, `.tsx` → TSX, `.js/.mjs/.cjs` → JS, `.jsx` → JSX
- Walk AST with `ts.forEachChild(node, visitor)`
- Extract:
  - Functions: `FunctionDeclaration`, `ArrowFunction`, `MethodDeclaration`, `FunctionExpression`, `GetAccessor`, `SetAccessor`
  - Classes: `ClassDeclaration`, `InterfaceDeclaration`, `EnumDeclaration`, `TypeAliasDeclaration`
  - Imports: `ImportDeclaration` (named, default, namespace), CommonJS `require()` calls
  - Calls: `CallExpression` nodes → extract callee name
  - Type refs: `TypeReference` identifiers from type annotations
  - Decorators: `Decorator` nodes on classes/methods
  - Inheritance: `HeritageClause` (extends/implements)
  - Params: `Parameter` nodes from function signatures
- Hierarchical scoping: methods inside classes → `ClassName.methodName`
- SHA256[:12] hashes for signature_hash and structure_hash
- Embed `TS_BUILTINS`, `TS_COMMON_METHODS`, `TS_TYPE_BUILTINS` from builtins.py as TypeScript sets
- Build: `cd parsers/typescript && npm install && npm run build`
- Tests: `parsers/typescript/test/` — unit tests covering every entity type with real TS/JS code samples

**Task 7: TS/JS integration test** (`tests/test_typescript_native.py`)
- Start daemon, parse TS/JS source via bridge, verify ASTEntity output
- Test all entity types: functions, classes, interfaces, enums, imports, arrow functions, methods
- Test edge cases: nested classes, decorators, generics, JSX
- Compare output quality vs regex extractor on same input
- Test error handling: malformed source, empty source, very large files

**Phase 2 gateway:**
- Run `python -m pytest tests/ -x -q`
- Dispatch cross-task reviewer: verify end-to-end pipeline (TS source → daemon → msgpack → bridge → ASTEntity)
- Manually test: start daemon, send parse request, verify entities match expected output
- Verify: daemon starts/stops cleanly, handles concurrent connections, doesn't leak sockets

---

### Phase 3: Rust/C/C++ Parser (Tasks 8–11)

**Task 8: Rust project + server** (`parsers/rust/`)
- `Cargo.toml` with `syn` 2 (full+visit), `clang-sys` 1 (clang_16_0+static), `rmp-serde` 1, `sha2` 0.10, `tokio` 1 (full)
- `src/main.rs`: Tokio async Unix socket server, routes by file extension
- Single binary serves Rust + C + C++
- Tests: Verify server starts, responds to ping, routes correctly by extension

**Task 9: Rust extraction with `syn`** (`parsers/rust/src/rust_parser.rs`)
- `syn::parse_file(source)` for full AST
- Functions: `ItemFn`, `ImplItemFn`, `TraitItemFn`
- Classes: `ItemStruct`, `ItemEnum`, `ItemTrait`, `ItemImpl` (entity_type="class")
- Variables: `ItemConst`, `ItemStatic`, `ItemType`
- Imports: `ItemUse` (parse use trees recursively)
- Modules: `ItemMod`, Macros: `ItemMacro`
- Calls: `ExprCall`, `ExprMethodCall`, macro invocations
- Decorators: `#[attribute]` items
- Inheritance: trait bounds, `impl Trait for Type`
- Scope methods under their impl/trait block
- Filter through `RUST_BUILTINS`, `RUST_COMMON_METHODS`
- Tests: Rust unit tests with real Rust code samples, covering all entity types

**Task 10: C/C++ extraction with libclang** (`parsers/rust/src/c_parser.rs`, `cpp_parser.rs`)
- Use `clang-sys` FFI to libclang (statically linked — no Xcode/LLVM required at runtime)
- Create translation unit from source string, walk cursor tree
- C: `FunctionDecl`, `StructDecl`, `EnumDecl`, `UnionDecl`, `TypedefDecl`, `MacroDefinition`, `InclusionDirective`
- C++: adds `ClassDecl`, `ClassTemplate`, `CXXMethod`, `Constructor`, `Destructor`, `Namespace`, `UsingDeclaration`, `CXXBaseSpecifier` (inheritance)
- Hierarchical scoping: class methods, namespace members
- Filter through `C_BUILTINS`/`CPP_BUILTINS` and common methods
- Build: `cd parsers/rust && cargo build --release`
- Tests: Rust unit tests with real C and C++ code samples

**Task 11: Rust/C/C++ integration tests** (`tests/test_rust_native.py`, `test_c_native.py`, `test_cpp_native.py`)
- Start Rust daemon, parse source via bridge for each language
- Verify entities for all supported types
- Test edge cases: templates (C++), macros (C), generics (Rust), nested types
- Compare quality vs existing regex/tree-sitter extractors

**Phase 3 gateway:**
- Run `python -m pytest tests/ -x -q`
- Run `cd parsers/rust && cargo test` — verify all Rust-side tests pass
- Dispatch cross-task reviewer: verify single binary handles all 3 languages correctly
- Verify: libclang is actually statically linked (no runtime dep on system libclang)
- Check binary size is reasonable (~50MB expected)

---

### Phase 4: Java Parser (Tasks 12–14)

**Task 12: Maven project + server** (`parsers/java/`)
- `pom.xml` with `javaparser-core` 3.26.x and `msgpack-core` 0.9.x
- `Server.java`: Unix socket server using `java.net.UnixDomainSocketAddress` (Java 16+)
- Same length-prefixed msgpack protocol
- Tests: Verify server starts, responds to ping, shuts down cleanly

**Task 13: Java entity extraction** (`parsers/java/src/main/java/streamrag/Parser.java`)
- `StaticJavaParser.parse(source)` → walk AST with visitor
- Classes: `ClassOrInterfaceDeclaration`, `EnumDeclaration`, `RecordDeclaration`, `AnnotationDeclaration`
- Functions: `MethodDeclaration`, `ConstructorDeclaration` (scoped under class)
- Imports: `ImportDeclaration`
- Calls: `MethodCallExpr`
- Type refs: `ClassOrInterfaceType` in extends/implements
- Decorators: `AnnotationExpr`
- Filter through `JAVA_BUILTINS`, `JAVA_COMMON_METHODS`
- Build: `cd parsers/java && mvn package` → fat JAR
- Tests: JUnit tests with real Java code (classes, interfaces, enums, records, annotations, generics)

**Task 14: Java integration test** (`tests/test_java_native.py`)
- Start JVM daemon, parse Java source via bridge
- Verify all entity types
- Test edge cases: inner classes, anonymous classes, records, sealed classes
- Compare quality vs regex extractor

**Phase 4 gateway:**
- Run `python -m pytest tests/ -x -q`
- Run `cd parsers/java && mvn test` — verify all Java-side tests pass
- Dispatch cross-task reviewer: verify end-to-end Java pipeline
- Verify: JAR is a fat JAR (all deps included), starts without extra classpath

---

### Phase 5: Wire Everything Together (Tasks 15–17)

**Task 15: Update registry** (`streamrag/languages/registry.py`)
- Add factory functions: `_create_native_typescript_extractor()`, `_create_native_javascript_extractor()`, `_create_native_rust_extractor()`, `_create_native_c_extractor()`, `_create_native_cpp_extractor()`, `_create_native_java_extractor()`
- Each creates `NativeExtractor` with bridge + regex fallback
- Update `create_default_registry()` to prefer native extractors
- Tests: Verify registry creates native extractors, falls back correctly when daemon unavailable

**Task 16: Update daemon** (`streamrag/daemon.py`)
- Add `ParserDaemonManager` to daemon lifecycle
- On start: launch parser daemons for detected languages
- On stop: shut down all parser daemons
- Tests: Verify daemon start triggers parser manager, shutdown cleans up

**Task 17: Full regression + deploy**
- Run `python -m pytest tests/ -x -q` — all 715+ tests must pass
- Copy to plugin directory: `rsync -av --exclude='__pycache__' --exclude='.git' /Users/krrish/StreamRAG/streamrag/ ~/.claude/streamrag/StreamRAG/streamrag/`
- Update CLAUDE.md extractor hierarchy table
- Verify no TODO/FIXME/HACK comments left behind

**Phase 5 gateway:**
- Run `python -m pytest tests/ -x -q` — final full suite
- Dispatch cross-task reviewer: verify registry wiring, daemon integration, and fallback behavior all work together

---

### Final Comprehensive Review

**After all 17 tasks and all 5 phase gateways pass**, dispatch a final comprehensive code reviewer that:

1. **Reads every file** created or modified across all 5 phases
2. **Verifies the full pipeline end-to-end** for each language:
   - TypeScript source → Node.js daemon → msgpack → bridge → ASTEntity ✓
   - JavaScript source → Node.js daemon → msgpack → bridge → ASTEntity ✓
   - Rust source → Rust daemon → msgpack → bridge → ASTEntity ✓
   - C source → Rust daemon → msgpack → bridge → ASTEntity ✓
   - C++ source → Rust daemon → msgpack → bridge → ASTEntity ✓
   - Java source → JVM daemon → msgpack → bridge → ASTEntity ✓
3. **Checks cross-cutting concerns:**
   - All entity dicts have exactly the required fields (no missing, no extra)
   - All hashes computed identically across daemons (SHA256[:12])
   - All builtin filters applied correctly per language
   - Hierarchical scoping consistent across all daemons
   - Error responses follow the same format everywhere
   - Socket cleanup happens on all shutdown paths
4. **Runs `python -m pytest tests/ -x -q`** one final time
5. **Checks all 10 rules** (see below) are satisfied
6. **Confirms zero** TODO/FIXME/HACK comments
7. **Verifies** each daemon: starts, responds to ping, parses correctly, shuts down cleanly

**The project is complete ONLY when this final review passes with zero issues.**

## Rules

1. **Work from `/Users/krrish/StreamRAG/` only**
2. **After modifying `streamrag/` files, copy to `~/.claude/streamrag/StreamRAG/streamrag/`** (see CLAUDE.md)
3. **Run `python -m pytest tests/ -x -q` after each task** to check for regressions
4. **Commit after each task** with descriptive messages
5. **All extractors must produce `ASTEntity` objects** matching the existing schema exactly
6. **Each native parser must embed its own builtin filter sets** (copy from builtins.py into each daemon's language)
7. **No tree-sitter anywhere** — only native compiler-level parsers
8. **No regex for parsing** — regex only acceptable for hash computation and trivial string ops
9. **libclang must be statically linked** — users must not need Xcode, LLVM, or libclang-dev installed
10. **Graceful degradation** — if a daemon is unavailable, fall back to regex extractor silently

## Implementer Instructions

When dispatching implementer subagents, you MUST:

1. **Read the full task text from the plan file** (`docs/plans/2026-02-15-native-ast-plan.md`) and paste it into the subagent prompt — do NOT make the subagent read the file, do NOT use the condensed summary above
2. **Include scene-setting context** — what phase this is in, what was built in prior tasks, what this task enables

Each implementer subagent must:

1. **Write tests FIRST** (TDD) — write the failing test, verify it fails, then implement
2. **Read existing code patterns** before writing new code — match the project's style
3. **Self-review** before reporting back — check completeness, quality, edge cases
4. **Run tests locally** before committing — both new tests and `python -m pytest tests/ -x -q`
5. **Report clearly** — what was implemented, files changed, test results, concerns
6. **Ask questions** if anything is unclear — better to clarify than guess wrong

## Reviewer Instructions

When dispatching reviewer subagents:

**Spec compliance reviewers must:**
- Read the actual code, do NOT trust the implementer's report
- Compare implementation to requirements line by line
- Flag missing requirements AND unneeded extra work
- Provide file:line references for every issue

**Code quality reviewers must:**
- Check for bugs, edge cases, race conditions, resource leaks
- Verify error handling is complete (what happens when things fail?)
- Check that tests actually test behavior (not just mock behavior)
- Verify naming is clear and matches existing codebase conventions
- Flag any code that looks fragile or hard to maintain











Task 12: Java Parser - Maven Project + Server
  ◻ Task 13: Java Entity Extraction                                                                                                                                                                                  
  ◻ Task 14: Java Integration Test                                                   
  ◻ Phase 4 Gateway Review                     
  ◻ Task 15: Update Registry with Native Extractors                                                                                                                                                                  
  ◻ Task 16: Update StreamRAGDaemon Integration 
  ◻ Task 17: Full Regression + Deploy                                                                                                                                                                                
  ◻ Phase 5 Gateway + Final Comprehensive Review  