# Tree-sitter and regex extractors

An extractor turns the text of one source file into a list of entities: functions, classes, variables, imports and
module-level code. This module holds the extractors that run inside the Python process for every language except
Python, and the registry that picks an extractor from a file name. The daemon, the bridge (the code that turns file
changes into graph changes) and the edit hook depend on it.

Two kinds of extractor live here. A **regex extractor** finds declarations with regular expressions. A **tree-sitter
extractor** walks a syntax tree built by the tree-sitter parsing library. A **tier** is one of the parsers that can
serve a language; today a language has up to three, tried in order.

| File | Lines | What it holds |
|---|---|---|
| `streamrag/languages/base.py` | 40 | `LanguageExtractor`, the abstract interface |
| `streamrag/languages/registry.py` | 235 | `ExtractorRegistry` and `create_default_registry` |
| `streamrag/languages/regex_base.py` | 480 | Shared regex pipeline: stripping, brace counting, calls, hashes, scoping |
| `streamrag/languages/typescript.py` | 271 | Regex patterns for `.ts` |
| `streamrag/languages/javascript.py` | 57 | TypeScript patterns without interfaces, enums and type aliases |
| `streamrag/languages/react.py` | 226 | TypeScript patterns plus hook, component and props passes for `.tsx`, `.jsx` |
| `streamrag/languages/rust.py` | 293 | Regex patterns for `.rs` |
| `streamrag/languages/c.py` | 187 | Regex patterns for `.c` |
| `streamrag/languages/cpp.py` | 228 | Regex patterns for C++ sources and headers, `.h` included |
| `streamrag/languages/java.py` | 309 | Regex patterns for `.java` |
| `streamrag/languages/react_ast.py` | 1,497 | Tree-sitter extractor for `.tsx`, `.jsx` |
| `streamrag/languages/rust_ast.py` | 1,358 | Tree-sitter extractor for `.rs` |
| `streamrag/languages/builtins.py` | 448 | Per-language sets of builtin names and common method names |
| `streamrag/languages/python.py` | 56 | Wrapper around the Python extractor; described in [Python extraction](python-extraction.md) |

Line counts are from `wc -l` at commit `43eb0841`. In the references below, a bare file name such as `registry.py` is a
file in `streamrag/languages/`, a path such as `daemon.py` or `bridge/_original.py` is relative to `streamrag/`, and
`hooks/`, `scripts/`, `tests/` and `docs/` paths are relative to the repository root.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-language-extractors-dark.webp">
  <img alt="The target design. A source file goes to the language table, which is the only extension list, then through one guard that enforces 1 MB and 5 s and catches every error. The guard hands the file to one of three parsers: Python ast, the Node parser for TypeScript and JavaScript, or tree-sitter for Rust, C, C++ and Java. Tree-sitter is also the fallback for the Node parser. The regex tier, eight files, is deleted." src="../figures/m-language-extractors-light.webp">
</picture>

The figure shows the target design. None of it is built; the section "Today" describes the code as it is.

## Today

### The interface

`LanguageExtractor` declares `can_handle(file_path)` (`base.py:18`), `extract(source, file_path) -> List[ASTEntity]`
(`base.py:23`), `language_id` (`base.py:33`) and `supported_extensions`, which defaults to an empty list
(`base.py:38-40`). The docstring of `extract` states the rule "Must return empty list on empty content or parse
errors. Must not raise exceptions." (`base.py:26-27`).

### Building the registry

1. `create_default_registry` registers the Python extractor first (`registry.py:216-217`).
2. It then walks seven pairs of factories, one pair per language id: react, typescript, javascript, rust, cpp, c, java
   (`registry.py:219-227`). The first factory of a pair builds a `NativeExtractor`, a wrapper that asks a native
   parser process over a socket and holds an in-process extractor as its fallback (`registry.py:103-205`). The second
   factory builds the in-process extractor alone.
3. When the first factory raises `ImportError`, the second is used (`registry.py:229-233`). No other exception is
   caught. In a probe with a Python that has no `msgpack` package, all seven first factories still returned a
   `NativeExtractor`, because `msgpack` is imported only when a request is encoded (`parsers/protocol.py:15`).
4. The in-process extractor for React and for Rust is the tree-sitter class when `_is_available()` is true, and the
   regex class otherwise (`registry.py:70-97`). `_is_available()` tries to import `tree_sitter` and the grammar
   (`react_ast.py:41-48`, `rust_ast.py:33-40`). TypeScript, JavaScript, C, C++ and Java have a regex class only
   (`registry.py:129,144,174,189,204`).
5. Socket paths are built from `_SOCKET_DIR`, which is `~/.claude/streamrag/parsers` expanded once at import
   (`registry.py:100`).
6. `register` appends the extractor and writes each of its extensions into a dictionary; a later extractor with the
   same extension replaces the earlier one (`registry.py:26-30`).

### Picking an extractor

`get_extractor` splits the extension with `os.path.splitext`, looks it up in the dictionary, and otherwise asks each
extractor's `can_handle` in order (`registry.py:39-47`). The lookup is case-sensitive. A probe run against this code
returned: `a.h` to cpp, `a.d.ts` to typescript, `a.jsx` to react, and no extractor for `a.mts`, `a.cts`, `A.C` and
`a.TS`.

### The regex pipeline

`RegexExtractor.extract` (`regex_base.py:306-331`) does this:

1. Returns `[]` for empty or blank text (`regex_base.py:312-313`).
2. Replaces comments and string contents with spaces and keeps newlines, so line numbers stay the same
   (`regex_base.py:75-95`).
3. Runs every import pattern over the original text. Each `(module, name)` pair becomes one import entity whose
   `signature_hash` is the first 12 hexadecimal characters of `sha256("import:module:name")` and whose
   `structure_hash` is a constant (`regex_base.py:333-354`).
4. Runs every declaration pattern over the stripped text (`regex_base.py:364-366`). A match whose name is in the
   shared keyword list `_RESERVED_KEYWORDS` is dropped, for every language (`regex_base.py:20-44,370-371`).
5. Finds the end of a declaration by counting braces from the declaration line onward (`regex_base.py:99-128,382`).
   Two cases use the end of the match instead: a `module_code` match that ends in `;`, which skips the count
   (`regex_base.py:378-379`), and a `variable` whose count ended on the declaration line (`regex_base.py:385-388`).
6. Collects calls from the stripped text between the declaration line and the end line with the pattern
   `name(.name)?(`, minus the language's builtin and common-method sets (`regex_base.py:133,142-168,391-396`).
7. Adds string arguments of `invoke`, `emit`, `emit_*`, `dispatch`, `listen`, `on` and `once` as call targets, read
   from the original text, for every language (`regex_base.py:138-140,170-184,399-400`). Probe: Java
   `void m() { emit("x"); }` lists `x` as a call.
8. Adds JSX component names, type references and base types through hooks that subclasses override, and decorator
   names from the lines above the declaration (`regex_base.py:257-270,403-413`).
9. Hashes the original lines of the declaration, comments and whitespace included. `structure_hash` replaces the
   first textual occurrence of the name before hashing (`regex_base.py:188-195,416-418`).
10. Removes duplicates by `(name, line_start)`, keeping the shorter span and, for equal spans, the kind earlier in
    the order class, `module_code`, variable, function (`regex_base.py:433-449`).
11. Applies scoping: entities are sorted by line; a `class`, or a `module_code` that spans several lines, becomes a
    scope, and every later non-import entity inside its line range is renamed `Scope.name`
    (`regex_base.py:221-243`). Functions are never scopes.

Subclasses supply the patterns. TypeScript declares function, arrow function, method, class, interface, enum and type
alias patterns (`typescript.py:44-110`) and four import patterns (`typescript.py:114-129`). JavaScript reuses them
without interfaces, enums, type aliases and type references (`javascript.py:45-57`). React adds patterns for
`memo`, `forwardRef`, `lazy`, `createContext` and higher-order components (`react.py:94-107`), runs the TypeScript
extraction and then three passes that tag hooks, tag components and attach a props type (`react.py:145-162`). Rust
declares `fn`, struct, enum, trait, `impl`, type alias, `const` or `static`, `mod` and `macro_rules!` patterns
(`rust.py:76-129,143-149`). C, C++ and Java declare their own (`c.py:78-125`, `cpp.py:76-153`, `java.py:77-146`).

### The tree-sitter pipeline

"Probe" in this section marks behaviour reproduced for this page in a Python with tree-sitter 0.27.0 and the
TypeScript and Rust grammars installed.

Each tree-sitter extractor builds one parser in `__init__` (`react_ast.py:117`, `rust_ast.py:132`) and holds a lock
around the parse call only (`react_ast.py:142-143`, `rust_ast.py:151-152`). The React parser uses the TSX grammar
(`react_ast.py:59-62`).

`ReactASTExtractor.extract` returns `[]` for blank text, parses, collects imports, collects `require()` calls, walks
declarations recursively, and then runs the same three React passes as the regex class
(`react_ast.py:138-163`). Nested names are joined with dots (`react_ast.py:1470-1483`). A function declaration is
walked for nested declarations (`react_ast.py:471-472`). Probe: `function outer() { doThing(1); if (x) { other(2); } }`
gives one function, `outer`, with calls `doThing` and `other`; text that does not parse (`function ( {{{`) gives `[]`
and no exception.

`RustASTExtractor.extract` returns `[]` for blank text, parses, collects `use` declarations that are direct children
of the root (`rust_ast.py:181-183`), and walks declarations (`rust_ast.py:147-163`). An `impl` block becomes a `class`
entity named after its target type, and its methods are scoped under that type (`rust_ast.py:735-752`). A `mod` item
becomes a `module_code` entity (`rust_ast.py:899-900`). Probe: `impl Foo { fn new() -> Foo { Foo {} } }` gives
`Foo.new`, and the lifetime function that the regex class drops (see Problems) gives `pick` with the call `helper`.

Neither `extract` method contains a `try` block (`react_ast.py:122-163`, `rust_ast.py:137-163`), and neither does
`RegexExtractor.extract` (`regex_base.py:306-331`).

### Who calls it

- The daemon builds one registry in its constructor (`daemon.py:256`), passes it to the bridge it creates
  (`daemon.py:312-314`), and uses `registry.can_handle` to list files (`daemon.py:456,465`) and to accept a change from
  the hook (`daemon.py:814`). A different command uses the tuple `SUPPORTED_EXTENSIONS` for the same question
  (`daemon.py:989`).
- The bridge builds its own registry when none was passed in (`bridge/_original.py:173-182`), calls
  `get_extractor(file_path)` and then `ext.extract(source, file_path)` (`bridge/_original.py:324-329`). Before the
  call it reads the private attribute `_extractor` to detect the Python extractor and writes `local_packages` on it
  (`bridge/_original.py:326-328`). When no extractor matches, the bridge parses the file as Python
  (`bridge/_original.py:342-343`).
- The edit hook builds a registry on every run and, on any exception, falls back to `SUPPORTED_EXTENSIONS`
  (`hooks/scripts/on_file_change.py:159-165`).
- `NativeExtractor.extract` returns the native result when the parser process answers, and otherwise calls the
  fallback inside a `try` that logs at debug level and returns `[]` (`parsers/wrapper.py:135-159`). The 10 s timeout
  applies to the native call only (`parsers/wrapper.py:52-58,137`).

## Contracts

What other modules rely on today:

- **`create_default_registry() -> ExtractorRegistry`** (`registry.py:208`), re-exported by the package
  (`languages/__init__.py:4-6`). Called by the daemon, the bridge, the hook and `scripts/init_graph.py:26`.
- **`ExtractorRegistry.can_handle(path) -> bool`** and **`get_extractor(path) -> LanguageExtractor | None`**
  (`registry.py:32-47,58-67`). `None` means "no extractor", and the bridge then parses the file as Python
  (`bridge/_original.py:342-343`).
- **`extract(source, file_path) -> List[ASTEntity]`** (`base.py:23`). The stated rule is an empty list for empty
  content or a parse error and no exception (`base.py:26-27`). The bridge reads an empty list for a non-blank file
  that had entities before as "the parse failed" and keeps the old nodes (`bridge/_original.py:380-382`).
- **Entity fields** used downstream: `entity_type`, `name`, `line_start`, `line_end`, `signature_hash`,
  `structure_hash`, `calls`, `inherits`, `type_refs`, `decorators`, `imports`, and `params`, which the tree-sitter
  extractors set and the regex extractors never set (`regex_base.py:345-353,420-431`, `react_ast.py:457-468`,
  `rust_ast.py:530-540`).
- **Names are dotted** for members: `Class.method` (`regex_base.py:230-232`, `react_ast.py:1481-1482`).
- **Every name in `decorators` is resolved** into a `decorated_by` link by the bridge
  (`bridge/_original.py:1022-1031`). The React passes write the role tags `hook`, `component` and `hoc` into that
  list (`react.py:172-173,187-188,193-194,199-200`).
- **Hashes are 12 hexadecimal characters of SHA-256** over raw declaration text (`regex_base.py:47-57,416-418`,
  `react_ast.py:26-36,462-463`, `rust_ast.py:18-28,535-536`). The bridge compares `(name, signature_hash)` pairs to
  decide whether a save changed anything (`bridge/_original.py:384-386`).
- **The bridge depends on a private attribute**: `_extractor` on the Python wrapper (`python.py:15`,
  `bridge/_original.py:326`).
- **Thread use**: the tree-sitter extractors lock the parse call (`react_ast.py:142-143`, `rust_ast.py:151-152`). The
  regex extractors hold no state between calls (`regex_base.py:306-331`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| Blank file | `[]` (`regex_base.py:312-313`, `react_ast.py:138-139`, `rust_ast.py:147-148`) | Status `ok` with no entities; the file's nodes are removed (D-29) |
| An extractor raises | Nothing in `extract` catches it (`regex_base.py:306-331`, `react_ast.py:122-163`, `rust_ast.py:137-163`). Behind `NativeExtractor`, which wrapped all seven non-Python extractors in the probe of the default registry, the error is logged at debug level and `[]` is returned (`parsers/wrapper.py:151-159`), which the bridge reads as an empty file or a failed parse (`bridge/_original.py:380-382`) | The one guard catches every exception, `RecursionError`, `MemoryError` and `ValueError` included, logs at warning with the path and returns `failed` with reason `parser_error` or `too_complex`. The file keeps its last good nodes and is listed in `failed_files` (D-29) |
| Input that makes a pattern slow | No time limit in `streamrag/languages/`; the fallback call in the wrapper has none either (`parsers/wrapper.py:151-152`). [decisions.md](../decisions.md) records 22 s for 24 KB of C (D-37, "Why"). A probe for this page took 20.5 s in `CExtractor.extract` on 24,001 bytes of C, the word `word` repeated 4,800 times | The regex tier is deleted (D-37). Extraction has a 5 s budget per file, a design constant, and returns `failed` with reason `timeout` (D-29) |
| File over 1 MB | No size check in `streamrag/languages/`. The daemon skips the file before reading it (`daemon.py:76,526`); other callers of the bridge have no check | The guard enforces `MAX_SOURCE_BYTES = 1 MB`, an existing value, for every caller; the daemon's own check is removed (D-29) |
| Unknown extension | `get_extractor` returns `None` (`registry.py:47`) and the bridge parses the text as Python (`bridge/_original.py:342-343`) | Status `unsupported`; nothing is produced and the file is never parsed as Python (D-29) |
| `a.mts`, `a.cts`, `a.TS` | No extractor (probe; `registry.py:39-47`), although `js_modules.py:16` lists `.mts` and `.cts` | `.mts` and `.cts` are TypeScript; extensions match without regard to case, except `.C`, which is unsupported (D-38) |
| tree-sitter is not installed | React and Rust silently use the regex class (`registry.py:75-82,90-97`) | tree-sitter and the grammars are base dependencies (D-03). There is no regex class (D-37) |
| Building a parser raises something other than `ImportError` | Not caught (`registry.py:75-80,229-233`); it leaves `create_default_registry`, which the daemon calls in its constructor (`daemon.py:256`) | Building the registry catches the exception and records the tier as unavailable (D-29) |
| The native parser does not answer | The in-process fallback runs, with no record of which tier produced the nodes (`parsers/wrapper.py:138-152`) | The Node parser is restarted after 1 s, 5 s and 30 s (design constants); after 3 failures in a row TypeScript and JavaScript use tree-sitter, ping reports `fallback(reason)`, answers carry a `fallback_parser` notice, and the tier is stored per file (D-37) |

## Problems

"Probe" marks behaviour reproduced by running the extractor on the quoted input for this page.

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A call statement inside a function body becomes a function entity. `function outer() { doThing(1); if (x) { other(2); } }` gives three functions: `outer`, `doThing`, `other` (probe) | `typescript.py:88-93`; reused by `javascript.py:51` and `react.py` | High: invented nodes | D-37 |
| C++ `return compute(1);` becomes a function `compute` (probe) | `cpp.py:76-85` | High: invented nodes | D-37 |
| Every Rust `fn new` is dropped, because `new` is in the keyword list shared by all languages. The same list drops `default`, `delete`, `type`, `match`, `move` and `self` as names (probe) | `regex_base.py:22,25,29,42-43,370-371` | High: missing nodes | D-37, D-38 |
| A Rust function with a lifetime yields nothing: `fn pick<'a>(x: &'a str, y: &'a str) -> &'a str { helper(x) }` returns `[]`, because `'a ... 'a` is read as a character literal (probe) | `rust.py:50` | High: missing nodes | D-37 |
| A declaration with no body takes the span of the next block. `struct Marker;` on line 1 followed by a `fn main() { run(); }` that ends on line 5 gives class `Marker` on lines 1 to 5 with calls `main` and `run`, and a function named `Marker.main`. `type Id = string;` followed by a function gives a variable `Id` that spans the function and lists its calls (probes) | `rust.py:82-85`, `typescript.py:82-86`, `regex_base.py:382-388` | High: wrong spans, calls and names | D-37 |
| Every regex entity lists itself as a call, because the text searched for calls starts at the declaration line (probe: `outer` calls `outer`) | `regex_base.py:391-396` | Medium: false self-links | D-37, D-38 |
| TypeScript regex imports miss common forms. Of `import React, { useState } from 'react'`, `import type { Foo } from './foo'`, `import './side'` and `import { A as B } from './a'`, only the last gives an entity (probe) | `typescript.py:114-129` | High: missing import links | D-37 |
| Alias imports have different shapes per extractor (probes). Regex TypeScript and regex Rust store the alias and lose the original name: `import { A as B } from './a'` gives `('./a', 'B')`, and `use a::b as Alias;` gives `('a', 'Alias')`. The React tree-sitter extractor stores `name = B`, `imports = [('./a', 'A')]`; for a default import `import React from 'react'` it stores `('react', 'React')`. The Rust tree-sitter extractor stores `('a::b', 'Alias')` for the same `use` at top level, the full original path, and `('c', 'E')` for `use c::{d as E};`, the alias without the original name | `typescript.py:170-172`; `rust.py:228-231,244-246`; `react_ast.py:193-201`; `rust_ast.py:236-240,303-306` | High: the resolver cannot follow an alias the same way on every tier | D-38 |
| Both Rust extractors emit a `class` entity per `impl` block with the name of the struct. Three `impl Foo` blocks give three more `class Foo` entities; a node id is a hash of file, kind and name, so they collide (probe on both) | `rust.py:101-106,145-146`; `rust_ast.py:735-744`; `docs/architecture/README.md:89` | High: one node overwritten by another | D-38 |
| React role tags are stored in `decorators`, and the bridge resolves every decorator as a name. A project function called `hook` or `component` gets `decorated_by` links from every hook or component | `react.py:172-173,199-200`; `react_ast.py:1339-1340,1379-1380`; `bridge/_original.py:1022-1031` | Medium: false links | D-38 |
| The component test is wrong both ways. `function Load(): Promise<void> { return fetchAll<Item>(); }` is tagged `component`; `function Box() { return <div/>; }` is not (probe on both extractors) | `react.py:176,196-200`; same code at `react_ast.py:1343,1376-1380` | Medium | D-38 |
| Hashes cover comments and whitespace, so a comment edit is a signature change (probe: adding a comment line inside a function body changes `signature_hash` in the React tree-sitter extractor). `structure_hash` blanks the first textual occurrence of the name, which is the wrong token when the name occurs earlier in the text | `regex_base.py:188-195,416-418`; `react_ast.py:462-463`; `rust_ast.py:535-536`; contradicts `docs/architecture/README.md:59` | Medium: needless relinking, missed renames | D-38 |
| No extractor enforces "must not raise", and a caught failure is indistinguishable from an empty file | `base.py:26-27`; `regex_base.py:306-331`; `react_ast.py:122-163`; `rust_ast.py:137-163`; `parsers/wrapper.py:151-159` | High: stale or lost nodes | D-29 |
| Regex time is unbounded. [decisions.md](../decisions.md) records 22 s for 24 KB of C, and the probe in "Failure behaviour" took 20.5 s; doubling the input from 12 KB to 24 KB multiplied the time by four. The return-type part of the C, C++ and Java function patterns repeats across whitespace and newlines | `c.py:78-83`; `cpp.py:76-85`; `java.py:115-122`; `parsers/wrapper.py:151-152` | High: one file stalls indexing | D-29, D-37 |
| The extension list exists in several places that disagree: the registry factories, each extractor class, `SUPPORTED_EXTENSIONS` (commented "Single source of truth"), the daemon's parser map, `js_modules`, and the tool layer. `.mts` and `.cts` are in one list and rejected by the registry. The daemon uses two different gates | `registry.py:112,127,142,157,172,187,202`; `models.py:304-310`; `daemon.py:121-125,814,989`; `bridge/js_modules.py:16`; `mcp_tools/native.py:36-43,114` | Medium: files accepted in one place and refused in another | D-38 |
| The `ImportError` branch of the registry did not run in a Python without `msgpack` (probe), and any other error while building a tree-sitter parser is not caught | `registry.py:75-80,90-95,229-233`; `parsers/protocol.py:15`; `daemon.py:256` | Medium: a broken grammar stops the daemon from starting | D-29, D-37 |
| Which fallback a user gets depends on the install route: tree-sitter is an optional extra in `pyproject.toml` and always installed by the launcher | `pyproject.toml:34`; `scripts/launch.py:28-30`; `registry.py:77,92` | Medium: results differ per machine | D-03, D-37 |
| Four places build a registry: the daemon, which shares its own with its bridge; any bridge created without one; the hook on every edit; and the `init_graph` script | `daemon.py:256,312-314`; `bridge/_original.py:179-181`; `hooks/scripts/on_file_change.py:159`; `scripts/init_graph.py:26` | Low | D-37, D-23 |
| The bridge reads and writes a private attribute of the Python extractor | `bridge/_original.py:326-328`; `python.py:15` | Low | D-36 |
| Code is duplicated: the hash helper three times; the three React passes twice; the string-argument call rule in four forms | `regex_base.py:47`, `react_ast.py:26`, `rust_ast.py:18`; `react.py:164-226`, `react_ast.py:1321-1380`; `regex_base.py:138-140`, `parsers/wrapper.py:23-25`, `react_ast.py:882`, `rust_ast.py:59` | Low | D-36, D-38 |
| Two patterns in the shared base have no user | `regex_base.py:132,247` | Low | D-37 |
| The tree-sitter React extractor emits every class field as a `function` entity (probe: `count = 0;` in class `A` gives function `A.count`) | `react_ast.py:702-703,736-746` | Medium: wrong node kind | D-38 |
| Nested functions are named differently per tier: the regex pipeline never makes a function a scope, the tree-sitter React extractor names the inner function `outer.inner` (probe: regex TypeScript gives `inner` for the same text) | `regex_base.py:236-239`; `react_ast.py:471-472` | Medium | D-38 |
| No extractor in this module emits `module_code` for top-level statements, so top-level calls are lost (probe: `setup();` above a function gives no entity in regex TypeScript and in the React tree-sitter extractor). The only `module_code` entities are Rust `mod` items | `rust.py:148`; `rust_ast.py:899-900`; `typescript.py:106-110`; `javascript.py:50-53`; `c.py:121-125`; `cpp.py:148-153`; `java.py:141-146` | Medium: missing call links | D-38 |
| Four tests name `RustASTExtractor`, all about `emit` strings and all skipped without tree-sitter; the React tree-sitter tests are skipped the same way | `tests/test_rust_extractor.py:332-395`; `tests/test_react_ast_extractor.py:14`; `tests/test_react_ast_accuracy.py:18` | Medium | D-38, D-42 |

## Target design

Nothing in this section is built.

**Tiers.** Each language has one parser, and one language family has one fallback (D-37):

| Language | Parser | Fallback |
|---|---|---|
| Python | The standard `ast` module (D-37) | None |
| TypeScript, JavaScript, TSX, JSX, MTS, CTS | The Node parser, a child process of the daemon; it belongs to the native-parsers module (D-37) | Tree-sitter, `react_ast.py` widened to every TypeScript and JavaScript extension, used only when the Node parser is unavailable (D-37) |
| Rust | Tree-sitter, `rust_ast.py` (D-37) | None |
| C, C++, Java | New tree-sitter extractors on one shared walker with a node table per language (D-37) | None |

Every tier is allowed to omit and never to invent (D-37).

**Files.**

- `streamrag/languages/base.py` holds the written entity contract (D-38).
- `streamrag/languages/table.py`, a new file, is the only extension list. Each row carries extension, language id, grammar, native parser,
  IPC flag, keyword set and builtin set (D-38). The registry, the daemon's file gate and `js_modules` derive from it
  (D-38). The language tables now in `models.py` move to `streamrag/languages/` (D-35), and the per-language rules for
  unused code are data in this table (D-35).
- The registry applies one guard to every tier (D-29).
- `react_ast.py`, `rust_ast.py` and the new C, C++ and Java extractors stay or are added (D-37).

**Public surface.**

- Every extractor returns `ExtractionResult(status, entities, reason, tier)`. `status` is `ok`, `failed` or
  `unsupported`. `failed` carries reason `syntax`, `too_complex`, `timeout` or `parser_error` (D-29).
- The daemon owns one registry and injects it into the bridge; no other code builds one (D-37).
- The edit hook imports only `streamrag.paths` and `streamrag.ipc`, so it builds no registry (D-23).

**The entity contract** (D-38), held by one conformance suite that runs one fixture per language through every tier
that language has:

- Import entity: `name` is the local bound name and `imports = [(module, original exported name)]`, with the fixed
  values `default`, `*` and `""` for an import made for its side effects.
- Scoping: every nested or member entity is named under every enclosing declaration (`outer.inner`, `Type.method`).
- A Rust `impl` block emits no entity. It scopes its methods as `Type.method`, and `impl Trait for Type` adds `Trait`
  to the type's `inherits`.
- React roles `hook`, `component` and `hoc` live in a new `tags` field that is never resolved as a name. They are
  computed from syntax by one shared helper; a component is a function whose body returns a JSX node.
- Class fields are variables.
- `signature_hash` and `structure_hash` are computed from the syntax tree's token stream without comments or
  whitespace. `structure_hash` leaves out the declaration's name token by position.
- Every language emits one `module_code` entity per file for top-level calls.
- Calls come from call nodes in the body only, so a declaration lists itself only when it is recursive. Keywords are
  never calls.
- The string-argument rule is a flag per language in the table, on for TypeScript and JavaScript only and only for
  `invoke('name')`. Matching of `on()` and `emit()` is deleted. These references stay `calls` links with
  `via = convention`.

The hash helper is one function of 16 hexadecimal characters shared by every extractor (D-36).

**Extension rules** (D-38). Extensions match without regard to case, except `.C`, which is unsupported. `.mts` and
`.cts` are TypeScript. `.h` is always parsed with the C++ grammar, which is today's mapping.

**State this module owns.** The language table, which is constant data (D-38), and the parser objects inside the
tree-sitter extractors. The registry records a tier as unavailable when building it raised (D-29). The tier that
produced a file's nodes is stored per file (D-37) and saved in the state file as `{hash, tier}` (D-39); this module
does not hold it.

**Limits**, all enforced by the one guard (D-29):

- `MAX_SOURCE_BYTES = 1 MB`, an existing value. The daemon's own check is removed.
- 5 s per file, a design constant.
- Extraction runs in the worker pool and never touches the graph (D-29, D-10).
- Every exception is caught, `RecursionError`, `MemoryError` and `ValueError` included, and logged at warning with
  the path.

**What the result means to the caller** (D-29). `ok` with no entities removes the file's nodes. `failed` keeps the
last good nodes, does not advance the hash, and lists the file in ping `failed_files` and in a `failed_files` notice
on answers. A file that never parsed contributes nothing and is listed the same way. `unsupported` yields nothing and
is never parsed as Python.

**Deleted.**

- The whole regex tier: `regex_base.py`, `typescript.py`, `javascript.py`, `react.py`, `rust.py`, `c.py`, `cpp.py`,
  `java.py`. They are deleted in the change in which the tree-sitter extractors pass the conformance suite (D-37).
- The shared keyword list (D-38).
- `SUPPORTED_EXTENSIONS` and the six other copies of the extension list (D-38).
- The registry's `ImportError` branch; msgpack is a base dependency (D-37).
- The `ast` and `parsers` extras as separate extras; tree-sitter and the grammars for TypeScript, JavaScript, Rust, C,
  C++ and Java are base dependencies (D-03).
- The bridge's write to the private `_extractor` attribute; the Python extractor is a pure function that receives
  `local_packages` in its context argument (D-36).
- The fixed lists that decide what is external; builtin name sets stay per language, and a same-file definition or an
  explicit import of the name wins over a builtin (D-33).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| language-extractors-A1 | Number of tiers | One parser per language, plus tree-sitter as the only fallback, for TypeScript and JavaScript only; the regex tier is deleted | D-37 |
| language-extractors-A2 | What a fallback guarantees | The same entity contract as the main parser: it is allowed to omit and never to invent, and answers that touch fallback-parsed files carry a `fallback_parser` notice | D-37 |
| language-extractors-A3 | Shape of an import entity | `name` is the local bound name and `imports = [(module, original exported name)]`, with the fixed values `default`, `*` and `""` | D-38 |
| language-extractors-A4 | Nested names and `impl` blocks | Every nested or member entity is named under every enclosing declaration, and a Rust `impl` block emits no entity and only scopes its methods as `Type.method` | D-38 |
| language-extractors-A5 | Where React roles live | In a new `tags` field that is never resolved as a name, computed from syntax by one shared helper | D-38 |
| language-extractors-A6 | Owner of the extension list | `streamrag/languages/table.py`, a new file, is the only list; the registry, the daemon's file gate and `js_modules` derive from it | D-38 |
| language-extractors-A7 | Extractor failure or hang | One guard in the registry catches every exception, enforces 1 MB and 5 s per file, and returns `ExtractionResult` with status `failed` and a reason | D-29 |
| language-extractors-A8 | Meaning of the hashes | Both hashes are computed from the syntax tree's token stream without comments or whitespace, and `structure_hash` leaves out the name token by position | D-38 |
| language-extractors-A9 | Owner of the registry | The daemon owns one registry and injects it into the bridge; no other code builds one | D-37 |
| language-extractors-A10 | Top-level code, self-references, keywords | Every language emits one `module_code` entity per file for top-level calls, calls come from call nodes in the body only, and the shared keyword list is deleted | D-38 |

## How to check

From D-29:

- [ ] A module changed to a docstring only, a comment only, or `pass` loses all its nodes.
- [ ] A module changed to a syntax error keeps its nodes, has status `failed`, adds a `failed_files` notice to
      `get_callers`, and the next valid save reconciles.
- [ ] A 3,000-term sum returns `failed/too_complex` without raising.
- [ ] A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s.
- [ ] `x.unknownext` returns `unsupported`.

From D-37:

- [ ] `ls streamrag/languages/regex_base.py streamrag/languages/typescript.py streamrag/languages/javascript.py streamrag/languages/react.py streamrag/languages/rust.py streamrag/languages/c.py streamrag/languages/cpp.py streamrag/languages/java.py`
      fails for every path.
- [ ] `function outer(){ doThing(1); }` gives exactly one function on both TypeScript tiers.
- [ ] `impl Foo { fn new() -> Foo {..} }` gives `Foo.new`.
- [ ] The 24 KB C input returns inside the 5 s guard.
- [ ] Killing the Node child three times leaves ping `parsers.typescript` at `fallback(...)` with TypeScript files
      still indexed.

From D-38:

- [ ] The conformance suite asserts, per language fixture, identical entity names, import pairs, tags and scoping
      across tiers.
- [ ] In the same suite, adding a comment leaves every `signature_hash` unchanged.
- [ ] A grep for extension literals in `streamrag/**/*.py` matches only `languages/table.py`, the new table.
- [ ] Registry lookups succeed for `a.mts`, `a.cts` and `A.TS`.
- [ ] Three `impl Foo` blocks give exactly one class node `Foo`.
- [ ] `emit("x")` in a Java fixture creates no reference.

From D-03, D-36 and D-42, the parts that touch this module:

- [ ] A test regenerates `requirements.lock`, a new file, from `pyproject.toml` and fails on a difference (D-03).
      `pyproject.toml` lists tree-sitter and the grammars for TypeScript, JavaScript, Rust, C, C++ and Java as base
      dependencies.
- [ ] `grep -rn "take_tree\|type_context" streamrag` is empty (D-36).
- [ ] The CI run on `main` shows no skipped test under `STREAMRAG_REQUIRE_NATIVE=1` (D-42).
