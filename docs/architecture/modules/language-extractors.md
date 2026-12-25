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

Line counts are from `wc -l` at commit `43eb0841`. Every file reference is a path from the repository root.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-language-extractors-dark.webp">
  <img alt="The target design. A source file goes to the language table, which is the only extension list, then through one guard that enforces 1 MB and 5 s and catches every error. The guard hands the file to one of three parsers: Python ast, the Node parser for TypeScript and JavaScript, or tree-sitter for Rust, C, C++ and Java. Tree-sitter is also the fallback for the Node parser. The regex tier, eight files, is deleted." src="../figures/m-language-extractors-light.webp">
</picture>

The figure shows the target design. None of it is built; the section "Today" describes the code as it is.

## Today

### The interface

`LanguageExtractor` declares `can_handle(file_path)` (`streamrag/languages/base.py:18`), `extract(source, file_path) -> List[ASTEntity]`
(`streamrag/languages/base.py:23`), `language_id` (`streamrag/languages/base.py:33`) and `supported_extensions`, which defaults to an empty list
(`streamrag/languages/base.py:38-40`). The docstring of `extract` states the rule "Must return empty list on empty content or parse
errors. Must not raise exceptions." (`streamrag/languages/base.py:26-27`).

### Building the registry

1. `create_default_registry` registers the Python extractor first (`streamrag/languages/registry.py:216-217`).
2. It then walks seven pairs of factories, one pair per language id: react, typescript, javascript, rust, cpp, c, java
   (`streamrag/languages/registry.py:219-227`). The first factory of a pair builds a `NativeExtractor`, a wrapper that asks a native
   parser process over a socket and holds an in-process extractor as its fallback (`streamrag/languages/registry.py:103-205`). The second
   factory builds the in-process extractor alone.
3. When the first factory raises `ImportError`, the second is used (`streamrag/languages/registry.py:229-233`). No other exception is
   caught. In a probe with a Python that has no `msgpack` package, all seven first factories still returned a
   `NativeExtractor`, because `msgpack` is imported only when a request is encoded (`streamrag/parsers/protocol.py:15`).
4. The in-process extractor for React and for Rust is the tree-sitter class when `_is_available()` is true, and the
   regex class otherwise (`streamrag/languages/registry.py:70-97`). `_is_available()` tries to import `tree_sitter` and the grammar
   (`streamrag/languages/react_ast.py:41-48`, `streamrag/languages/rust_ast.py:33-40`). TypeScript, JavaScript, C, C++ and Java have a regex class only
   (`streamrag/languages/registry.py:129,144,174,189,204`).
5. Socket paths are built from `_SOCKET_DIR`, which is `~/.claude/streamrag/parsers` expanded once at import
   (`streamrag/languages/registry.py:100`).
6. `register` appends the extractor and writes each of its extensions into a dictionary; a later extractor with the
   same extension replaces the earlier one (`streamrag/languages/registry.py:26-30`).

### Picking an extractor

`get_extractor` splits the extension with `os.path.splitext`, looks it up in the dictionary, and otherwise asks each
extractor's `can_handle` in order (`streamrag/languages/registry.py:39-47`). The lookup is case-sensitive. A probe run against this code
returned: `a.h` to cpp, `a.d.ts` to typescript, `a.jsx` to react, and no extractor for `a.mts`, `a.cts`, `A.C` and
`a.TS`.

### The regex pipeline

`RegexExtractor.extract` (`streamrag/languages/regex_base.py:306-331`) does this:

1. Returns `[]` for empty or blank text (`streamrag/languages/regex_base.py:312-313`).
2. Replaces comments and string contents with spaces and keeps newlines, so line numbers stay the same
   (`streamrag/languages/regex_base.py:75-95`).
3. Runs every import pattern over the original text. Each `(module, name)` pair becomes one import entity whose
   `signature_hash` is the first 12 hexadecimal characters of `sha256("import:module:name")` and whose
   `structure_hash` is a constant (`streamrag/languages/regex_base.py:333-354`).
4. Runs every declaration pattern over the stripped text (`streamrag/languages/regex_base.py:364-366`). A match whose name is in the
   shared keyword list `_RESERVED_KEYWORDS` is dropped, for every language (`streamrag/languages/regex_base.py:20-44,370-371`).
5. Finds the end of a declaration by counting braces from the declaration line onward (`streamrag/languages/regex_base.py:99-128,382`).
   Two cases use the end of the match instead: a `module_code` match that ends in `;`, which skips the count
   (`streamrag/languages/regex_base.py:378-379`), and a `variable` whose count ended on the declaration line (`streamrag/languages/regex_base.py:385-388`).
6. Collects calls from the stripped text between the declaration line and the end line with the pattern
   `name(.name)?(`, minus the language's builtin and common-method sets (`streamrag/languages/regex_base.py:133,142-168,391-396`).
7. Adds string arguments of `invoke`, `emit`, `emit_*`, `dispatch`, `listen`, `on` and `once` as call targets, read
   from the original text, for every language (`streamrag/languages/regex_base.py:138-140,170-184,399-400`). Probe: Java
   `void m() { emit("x"); }` lists `x` as a call.
8. Adds JSX component names, type references and base types through hooks that subclasses override, and decorator
   names from the lines above the declaration (`streamrag/languages/regex_base.py:257-270,403-413`).
9. Hashes the original lines of the declaration, comments and whitespace included. `structure_hash` replaces the
   first textual occurrence of the name before hashing (`streamrag/languages/regex_base.py:188-195,416-418`).
10. Removes duplicates by `(name, line_start)`, keeping the shorter span and, for equal spans, the kind earlier in
    the order class, `module_code`, variable, function (`streamrag/languages/regex_base.py:433-449`).
11. Applies scoping: entities are sorted by line; a `class`, or a `module_code` that spans several lines, becomes a
    scope, and every later non-import entity inside its line range is renamed `Scope.name`
    (`streamrag/languages/regex_base.py:221-243`). Functions are never scopes.

Subclasses supply the patterns. TypeScript declares function, arrow function, method, class, interface, enum and type
alias patterns (`streamrag/languages/typescript.py:44-110`) and four import patterns (`streamrag/languages/typescript.py:114-129`). JavaScript reuses them
without interfaces, enums, type aliases and type references (`streamrag/languages/javascript.py:45-57`). React adds patterns for
`memo`, `forwardRef`, `lazy`, `createContext` and higher-order components (`streamrag/languages/react.py:94-107`), runs the TypeScript
extraction and then three passes that tag hooks, tag components and attach a props type (`streamrag/languages/react.py:145-162`). Rust
declares `fn`, struct, enum, trait, `impl`, type alias, `const` or `static`, `mod` and `macro_rules!` patterns
(`streamrag/languages/rust.py:76-129,143-149`). C, C++ and Java declare their own (`streamrag/languages/c.py:78-125`, `streamrag/languages/cpp.py:76-153`, `streamrag/languages/java.py:77-146`).

### The tree-sitter pipeline

"Probe" in this section marks behaviour reproduced for this page in a Python with tree-sitter 0.27.0 and the
TypeScript and Rust grammars installed.

Each tree-sitter extractor builds one parser in `__init__` (`streamrag/languages/react_ast.py:117`, `streamrag/languages/rust_ast.py:132`) and holds a lock
around the parse call only (`streamrag/languages/react_ast.py:142-143`, `streamrag/languages/rust_ast.py:151-152`). The React parser uses the TSX grammar
(`streamrag/languages/react_ast.py:59-62`).

`ReactASTExtractor.extract` returns `[]` for blank text, parses, collects imports, collects `require()` calls, walks
declarations recursively, and then runs the same three React passes as the regex class
(`streamrag/languages/react_ast.py:138-163`). Nested names are joined with dots (`streamrag/languages/react_ast.py:1470-1483`). A function declaration is
walked for nested declarations (`streamrag/languages/react_ast.py:471-472`). Probe: `function outer() { doThing(1); if (x) { other(2); } }`
gives one function, `outer`, with calls `doThing` and `other`; text that does not parse (`function ( {{{`) gives `[]`
and no exception.

`RustASTExtractor.extract` returns `[]` for blank text, parses, collects `use` declarations that are direct children
of the root (`streamrag/languages/rust_ast.py:181-183`), and walks declarations (`streamrag/languages/rust_ast.py:147-163`). An `impl` block becomes a `class`
entity named after its target type, and its methods are scoped under that type (`streamrag/languages/rust_ast.py:735-752`). A `mod` item
becomes a `module_code` entity (`streamrag/languages/rust_ast.py:899-900`). Probe: `impl Foo { fn new() -> Foo { Foo {} } }` gives
`Foo.new`, and the lifetime function that the regex class drops (see Problems) gives `pick` with the call `helper`.

Neither `extract` method contains a `try` block (`streamrag/languages/react_ast.py:122-163`, `streamrag/languages/rust_ast.py:137-163`), and neither does
`RegexExtractor.extract` (`streamrag/languages/regex_base.py:306-331`).

### Who calls it

- The daemon builds one registry in its constructor (`streamrag/daemon.py:256`), passes it to the bridge it creates
  (`streamrag/daemon.py:312-314`), and uses `registry.can_handle` to list files (`streamrag/daemon.py:456,465`) and to accept a change from
  the hook (`streamrag/daemon.py:814`). A different command uses the tuple `SUPPORTED_EXTENSIONS` for the same question
  (`streamrag/daemon.py:989`).
- The bridge builds its own registry when none was passed in (`streamrag/bridge/_original.py:173-182`), calls
  `get_extractor(file_path)` and then `ext.extract(source, file_path)` (`streamrag/bridge/_original.py:324-329`). Before the
  call it reads the private attribute `_extractor` to detect the Python extractor and writes `local_packages` on it
  (`streamrag/bridge/_original.py:326-328`). When no extractor matches, the bridge parses the file as Python
  (`streamrag/bridge/_original.py:342-343`).
- The edit hook builds a registry on every run and, on any exception, falls back to `SUPPORTED_EXTENSIONS`
  (`hooks/scripts/on_file_change.py:159-165`).
- `NativeExtractor.extract` returns the native result when the parser process answers, and otherwise calls the
  fallback inside a `try` that logs at debug level and returns `[]` (`streamrag/parsers/wrapper.py:135-159`). The 10 s timeout
  applies to the native call only (`streamrag/parsers/wrapper.py:52-58,137`).

## Contracts

What other modules rely on today:

- **`create_default_registry() -> ExtractorRegistry`** (`streamrag/languages/registry.py:208`), re-exported by the package
  (`streamrag/languages/__init__.py:4-6`). Called by the daemon, the bridge, the hook and `scripts/init_graph.py:26`.
- **`ExtractorRegistry.can_handle(path) -> bool`** and **`get_extractor(path) -> LanguageExtractor | None`**
  (`streamrag/languages/registry.py:32-47,58-67`). `None` means "no extractor", and the bridge then parses the file as Python
  (`streamrag/bridge/_original.py:342-343`).
- **`extract(source, file_path) -> List[ASTEntity]`** (`streamrag/languages/base.py:23`). The stated rule is an empty list for empty
  content or a parse error and no exception (`streamrag/languages/base.py:26-27`). The bridge reads an empty list for a non-blank file
  that had entities before as "the parse failed" and keeps the old nodes (`streamrag/bridge/_original.py:380-382`).
- **Entity fields** used downstream: `entity_type`, `name`, `line_start`, `line_end`, `signature_hash`,
  `structure_hash`, `calls`, `inherits`, `type_refs`, `decorators`, `imports`, and `params`, which the tree-sitter
  extractors set and the regex extractors never set (`streamrag/languages/regex_base.py:345-353,420-431`, `streamrag/languages/react_ast.py:457-468`,
  `streamrag/languages/rust_ast.py:530-540`).
- **Names are dotted** for members: `Class.method` (`streamrag/languages/regex_base.py:230-232`, `streamrag/languages/react_ast.py:1481-1482`).
- **Every name in `decorators` is resolved** into a `decorated_by` link by the bridge
  (`streamrag/bridge/_original.py:1022-1031`). The React passes write the role tags `hook`, `component` and `hoc` into that
  list (`streamrag/languages/react.py:172-173,187-188,193-194,199-200`).
- **Hashes are 12 hexadecimal characters of SHA-256** over raw declaration text (`streamrag/languages/regex_base.py:47-57,416-418`,
  `streamrag/languages/react_ast.py:26-36,462-463`, `streamrag/languages/rust_ast.py:18-28,535-536`). The bridge compares `(name, signature_hash)` pairs to
  decide whether a save changed anything (`streamrag/bridge/_original.py:384-386`).
- **The bridge depends on a private attribute**: `_extractor` on the Python wrapper (`streamrag/languages/python.py:15`,
  `streamrag/bridge/_original.py:326`).
- **Thread use**: the tree-sitter extractors lock the parse call (`streamrag/languages/react_ast.py:142-143`, `streamrag/languages/rust_ast.py:151-152`). The
  regex extractors hold no state between calls (`streamrag/languages/regex_base.py:306-331`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| Blank file | `[]` (`streamrag/languages/regex_base.py:312-313`, `streamrag/languages/react_ast.py:138-139`, `streamrag/languages/rust_ast.py:147-148`) | Status `ok` with no entities; the file's nodes are removed (D-29) |
| An extractor raises | Nothing in `extract` catches it (`streamrag/languages/regex_base.py:306-331`, `streamrag/languages/react_ast.py:122-163`, `streamrag/languages/rust_ast.py:137-163`). Behind `NativeExtractor`, which wrapped all seven non-Python extractors in the probe of the default registry, the error is logged at debug level and `[]` is returned (`streamrag/parsers/wrapper.py:151-159`), which the bridge reads as an empty file or a failed parse (`streamrag/bridge/_original.py:380-382`) | `registry.extract` never raises. `RecursionError` and `MemoryError` give `failed/too_complex`; every other exception gives `failed/parser_error`. Each failure is logged at warning with the path. The file keeps its last good nodes and is listed in `failed_files` (D-29) |
| Input that makes a pattern slow | No time limit in `streamrag/languages/`; the fallback call in the wrapper has none either (`streamrag/parsers/wrapper.py:151-152`). A probe for this page took 20.5 s in `CExtractor.extract` on `("word " * 4801)[:24001]`, 24,001 bytes; [decisions.md](../decisions.md) records 18.2 s for the same input in a second run (D-37, "Why") | The regex tier is deleted (D-37). The guard waits at most `EXTRACT_BUDGET_S = 5` seconds, a design constant, and returns `failed/timeout`. The late result is discarded (D-29) |
| File over 1 MB | No size check in `streamrag/languages/`. The daemon skips the file before reading it (`streamrag/daemon.py:76,526`); other callers of the bridge have no check | Discovery compares the `os.stat` size with `MAX_SOURCE_BYTES = 1_000_000` bytes, an existing value under a new name, and never reads an oversized file (D-19). The guard applies the same constant for every other caller and returns `unsupported/too_large`; `apply` removes the nodes the file had (D-29) |
| Unknown extension | `get_extractor` returns `None` (`streamrag/languages/registry.py:47`) and the bridge parses the text as Python (`streamrag/bridge/_original.py:342-343`) | `unsupported/extension`; `apply` removes any nodes the file has, and the file is never parsed as Python (D-29) |
| `a.mts`, `a.cts`, `a.TS` | No extractor (probe; `streamrag/languages/registry.py:39-47`), although `streamrag/bridge/js_modules.py:16` lists `.mts` and `.cts` | `.mts` and `.cts` are TypeScript, `.mjs` and `.cjs` are JavaScript; extensions match without regard to case, except `.C`, which is unsupported (D-38) |
| tree-sitter is not installed | React and Rust silently use the regex class (`streamrag/languages/registry.py:75-82,90-97`) | tree-sitter and the grammars are base dependencies (D-03). There is no regex class (D-37). A file whose language has no available tier gets `failed/parser_error` (D-29) |
| Building a parser raises something other than `ImportError` | Not caught (`streamrag/languages/registry.py:75-80,229-233`); it leaves `create_default_registry`, which the daemon calls in its constructor (`streamrag/daemon.py:256`) | Building the registry catches the exception and records the tier as unavailable. A file of that language gets `failed/parser_error` and is listed in `failed_files` (D-29) |
| The native parser does not answer | The in-process fallback runs, with no record of which tier produced the nodes (`streamrag/parsers/wrapper.py:138-152`) | A request not answered within the 5 s budget gives that file `failed/timeout`; `NodeParser` kills the child and starts a new one for the next request, and the timeout does not count as a failure. A failure is a start failure, a child that exits, or a reply that cannot be decoded. After the first failure in a row the next start waits 1 s, after the second 5 s (design constants), and the third switches the parser off for the daemon's life. While the parser waits or is off, the eight TypeScript and JavaScript extensions use tree-sitter and their files are stored with tier `tree-sitter`. Ping reports `parsers.typescript` as `restarting` or `fallback(<reason>)`, the daemon stays `ready`, and answers that touch such a file carry a `fallback_parser` notice (D-37, D-08) |
| Text with a syntax error | No extractor in this module checks the tree for error nodes: `grep -rn "has_error" streamrag/languages` prints nothing. Probe: `function ( {{{` gives `[]` from the React tree-sitter extractor, which the bridge reads as an empty file or a failed parse (`streamrag/bridge/_original.py:380-382`) | A tree whose root has an error gives `failed/syntax` for TypeScript, JavaScript, Rust and Java, and the file keeps its last good nodes. In C and C++ the walker skips every top-level declaration whose subtree holds an error node and returns `ok` with the rest (D-29, D-37) |

## Problems

"Probe" marks behaviour reproduced by running the extractor on the quoted input for this page.

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A call statement inside a function body becomes a function entity. `function outer() { doThing(1); if (x) { other(2); } }` gives three functions: `outer`, `doThing`, `other` (probe) | `streamrag/languages/typescript.py:88-93`; reused by `streamrag/languages/javascript.py:51` and `streamrag/languages/react.py` | High: invented nodes | D-37 |
| C++ `return compute(1);` becomes a function `compute` (probe) | `streamrag/languages/cpp.py:76-85` | High: invented nodes | D-37 |
| Every Rust `fn new` is dropped, because `new` is in the keyword list shared by all languages. The same list drops `default`, `delete`, `type`, `match`, `move` and `self` as names (probe) | `streamrag/languages/regex_base.py:22,25,29,42-43,370-371` | High: missing nodes | D-37, D-38 |
| A Rust function with a lifetime yields nothing: `fn pick<'a>(x: &'a str, y: &'a str) -> &'a str { helper(x) }` returns `[]`, because `'a ... 'a` is read as a character literal (probe) | `streamrag/languages/rust.py:50` | High: missing nodes | D-37 |
| A declaration with no body takes the span of the next block. `struct Marker;` on line 1 followed by a `fn main() { run(); }` that ends on line 5 gives class `Marker` on lines 1 to 5 with calls `main` and `run`, and a function named `Marker.main`. `type Id = string;` followed by a function gives a variable `Id` that spans the function and lists its calls (probes) | `streamrag/languages/rust.py:82-85`, `streamrag/languages/typescript.py:82-86`, `streamrag/languages/regex_base.py:382-388` | High: wrong spans, calls and names | D-37 |
| Every regex entity lists itself as a call, because the text searched for calls starts at the declaration line (probe: `outer` calls `outer`) | `streamrag/languages/regex_base.py:391-396` | Medium: false self-links | D-37, D-38 |
| TypeScript regex imports miss common forms. Of `import React, { useState } from 'react'`, `import type { Foo } from './foo'`, `import './side'` and `import { A as B } from './a'`, only the last gives an entity (probe) | `streamrag/languages/typescript.py:114-129` | High: missing import links | D-37 |
| Alias imports have different shapes per extractor (probes). Regex TypeScript and regex Rust store the alias and lose the original name: `import { A as B } from './a'` gives `('./a', 'B')`, and `use a::b as Alias;` gives `('a', 'Alias')`. The React tree-sitter extractor stores `name = B`, `imports = [('./a', 'A')]`; for a default import `import React from 'react'` it stores `('react', 'React')`. The Rust tree-sitter extractor stores `('a::b', 'Alias')` for the same `use` at top level, the full original path, and `('c', 'E')` for `use c::{d as E};`, the alias without the original name | `streamrag/languages/typescript.py:170-172`; `streamrag/languages/rust.py:228-231,244-246`; `streamrag/languages/react_ast.py:193-201`; `streamrag/languages/rust_ast.py:236-240,303-306` | High: the resolver cannot follow an alias the same way on every tier | D-38 |
| Both Rust extractors emit a `class` entity per `impl` block with the name of the struct. Three `impl Foo` blocks give three more `class Foo` entities; a node id is a hash of file, kind and name, so they collide (probe on both) | `streamrag/languages/rust.py:101-106,145-146`; `streamrag/languages/rust_ast.py:735-744`; `streamrag/bridge/_original.py:61-64`; `docs/architecture/README.md`, "The graph" | High: one node overwritten by another | D-38 |
| React role tags are stored in `decorators`, and the bridge resolves every decorator as a name. A project function called `hook` or `component` gets `decorated_by` links from every hook or component. Probe: a `.tsx` file with `function hook()`, `function useThing()` and `function useOther()`, sent through `DeltaGraphBridge.process_change` with the regex React extractor, gives `decorated_by` links from `useThing` and from `useOther` to `hook` | `streamrag/languages/react.py:172-173,199-200`; `streamrag/languages/react_ast.py:1339-1340,1379-1380`; `streamrag/bridge/_original.py:1022-1031` | Medium: false links | D-38 |
| The component test is wrong both ways. `function Load(): Promise<void> { return fetchAll<Item>(); }` is tagged `component`; `function Box() { return <div/>; }` is not (probe on both extractors) | `streamrag/languages/react.py:176,196-200`; same code at `streamrag/languages/react_ast.py:1343,1376-1380` | Medium | D-38 |
| Hashes cover comments and whitespace, so a comment edit is a signature change (probe: adding a comment line inside a function body changes `signature_hash` in the React tree-sitter extractor). `structure_hash` blanks the first textual occurrence of the name, which is the wrong token when the name occurs earlier in the text | `streamrag/languages/regex_base.py:188-195,416-418`; `streamrag/languages/react_ast.py:462-463`; `streamrag/languages/rust_ast.py:535-536`; stated in step 2 of `docs/architecture/README.md`, "What happens when a file changes" | Medium: needless relinking, missed renames | D-38 |
| No extractor enforces "must not raise", and a caught failure is indistinguishable from an empty file | `streamrag/languages/base.py:26-27`; `streamrag/languages/regex_base.py:306-331`; `streamrag/languages/react_ast.py:122-163`; `streamrag/languages/rust_ast.py:137-163`; `streamrag/parsers/wrapper.py:151-159` | High: stale or lost nodes | D-29 |
| Regex time is unbounded. The probe in "Failure behaviour" took 20.5 s on 24,001 bytes of C, and [decisions.md](../decisions.md) records 18.2 s for the same input (D-37); doubling the input from 12 KB to 24 KB multiplied the time by four. The return-type part of the C, C++ and Java function patterns repeats across whitespace and newlines | `streamrag/languages/c.py:78-83`; `streamrag/languages/cpp.py:76-85`; `streamrag/languages/java.py:115-122`; `streamrag/parsers/wrapper.py:151-152` | High: one file stalls indexing | D-29, D-37 |
| The extension list exists in several places that disagree: the registry factories, each extractor class, `SUPPORTED_EXTENSIONS` (commented "Single source of truth"), the daemon's parser map, `js_modules`, and the tool layer. `.mts` and `.cts` are in one list and rejected by the registry. The daemon uses two different gates | `streamrag/languages/registry.py:112,127,142,157,172,187,202`; `streamrag/models.py:304-310`; `streamrag/daemon.py:121-125,814,989`; `streamrag/bridge/js_modules.py:16`; `streamrag/mcp_tools/native.py:36-43,114` | Medium: files accepted in one place and refused in another | D-38 |
| The `ImportError` branch of the registry did not run in a Python without `msgpack` (probe), and any other error while building a tree-sitter parser is not caught | `streamrag/languages/registry.py:75-80,90-95,229-233`; `streamrag/parsers/protocol.py:15`; `streamrag/daemon.py:256` | Medium: a broken grammar stops the daemon from starting | D-29, D-37 |
| Which fallback a user gets depends on the install route: tree-sitter is an optional extra in `pyproject.toml` and always installed by the launcher | `pyproject.toml:34`; `scripts/launch.py:28-30`; `streamrag/languages/registry.py:77,92` | Medium: results differ per machine | D-03, D-37 |
| Four places build a registry: the daemon, which shares its own with its bridge; any bridge created without one; the hook on every edit; and the `init_graph` script | `streamrag/daemon.py:256,312-314`; `streamrag/bridge/_original.py:179-181`; `hooks/scripts/on_file_change.py:159`; `scripts/init_graph.py:26` | Low | D-37, D-23 |
| The bridge reads and writes a private attribute of the Python extractor | `streamrag/bridge/_original.py:326-328`; `streamrag/languages/python.py:15` | Low | D-36 |
| Code is duplicated: the hash helper three times; the three React passes twice; the string-argument call rule in four forms | `streamrag/languages/regex_base.py:47`, `streamrag/languages/react_ast.py:26`, `streamrag/languages/rust_ast.py:18`; `streamrag/languages/react.py:164-226`, `streamrag/languages/react_ast.py:1321-1380`; `streamrag/languages/regex_base.py:138-140`, `streamrag/parsers/wrapper.py:23-25`, `streamrag/languages/react_ast.py:882`, `streamrag/languages/rust_ast.py:59` | Low | D-37, D-38 |
| Two patterns in the shared base have no user | `streamrag/languages/regex_base.py:132,247` | Low | D-37 |
| The tree-sitter React extractor emits every class field as a `function` entity (probe: `count = 0;` in class `A` gives function `A.count`) | `streamrag/languages/react_ast.py:702-703,736-746` | Medium: wrong node kind | D-38 |
| Nested functions are named differently per tier: the regex pipeline never makes a function a scope, the tree-sitter React extractor names the inner function `outer.inner` (probe: regex TypeScript gives `inner` for the same text) | `streamrag/languages/regex_base.py:236-239`; `streamrag/languages/react_ast.py:471-472` | Medium | D-38 |
| No extractor in this module emits `module_code` for top-level statements, so top-level calls are lost (probe: `setup();` above a function gives no entity in regex TypeScript and in the React tree-sitter extractor). The only `module_code` entities are Rust `mod` items | `streamrag/languages/rust.py:148`; `streamrag/languages/rust_ast.py:899-900`; `streamrag/languages/typescript.py:106-110`; `streamrag/languages/javascript.py:50-53`; `streamrag/languages/c.py:121-125`; `streamrag/languages/cpp.py:148-153`; `streamrag/languages/java.py:141-146` | Medium: missing call links | D-38 |
| Four tests name `RustASTExtractor`, all about `emit` strings and all skipped without tree-sitter; the React tree-sitter tests are skipped the same way | `tests/test_rust_extractor.py:332-395`; `tests/test_react_ast_extractor.py:14`; `tests/test_react_ast_accuracy.py:18` | Medium | D-38, D-42 |
| The Rust tree-sitter extractor names `self.x()` after the outermost scope, `scope[0]`, not after the type of the enclosing `impl`. Found by reading; not run | `streamrag/languages/rust_ast.py:1133-1136` | Medium: wrong call target inside a `mod` | D-37 |
| The Rust tree-sitter extractor collects `use` declarations only from direct children of the root, so a `use` inside an inline `mod` gives no import entity. Found by reading; not run | `streamrag/languages/rust_ast.py:181-183` | Medium: missing import links | D-37 |
| The Rust tree-sitter extractor clears the pending attributes on every node that is not a declaration, so an attribute separated from its declaration by such a node is lost. Found by reading; not run | `streamrag/languages/rust_ast.py:465-469` | Low: missing `decorators` | D-37 |
| No extractor checks its tree for error nodes, so a broken save is parsed into whatever the damaged tree gives. `grep -rn "has_error" streamrag/languages` prints nothing | `streamrag/languages/react_ast.py:138-163`; `streamrag/languages/rust_ast.py:147-163` | High: good nodes replaced by partial ones | D-29, D-37 |
| No expected output exists for any language in this module: `ls tests/conformance` fails. Rust, C, C++ and Java have one tier each in the target, so a comparison between tiers asserts nothing for them | `tests/test_rust_extractor.py:332-395`; `tests/test_react_ast_extractor.py:14` | Medium: unmeasured extractors | D-38 |
| `params` differs per tier: the tree-sitter extractors fill it and the regex extractors never set it | `streamrag/languages/regex_base.py:420-431`; `streamrag/languages/react_ast.py:457-468`; `streamrag/languages/rust_ast.py:530-540` | Medium: entities differ per tier | D-38 |
| The React tree-sitter extractor reads decorators for a function and passes none to a method entity | `streamrag/languages/react_ast.py:455,736-746` | Medium: missing `decorated_by` links | D-38 |
| `.h` is always given to the C++ extractor, so the headers of a C project have language id `cpp` (probe: `a.h` to cpp) | `streamrag/languages/registry.py:172`; `streamrag/languages/cpp.py:29` | Low: accepted; the mapping stays and C and C++ become one family `c`, so a call in a `.c` file reaches a declaration in a `.h` file | D-38 |
| `streamrag/languages/react_ast.py` passes parameters that the receiving function never reads: `declarator_node` and `lines` in `_extract_arrow_function` and `_extract_call_wrapper`, `lines` in `_extract_method`, `_extract_interface`, `_extract_enum` and `_extract_type_alias` (checked with the `ast` module: no `Name` node with that id in the function) | `streamrag/languages/react_ast.py:536,581,705,750,788,824` | Low | D-37 |

## Target design

Nothing in this section is built. The result type and the guard land in phase 7 of the order of work (D-29, D-36). The
table, the contract, the new extractors and the deletion of the regex tier land in phase 12 (D-38, D-37).

**Tiers.** Each language has one parser, and one language family has one fallback (D-37). The tier names are `ast`,
`native` and `tree-sitter` (D-38).

| Language | Parser | Tier | Fallback |
|---|---|---|---|
| Python | The standard `ast` module, `streamrag/languages/python.py` (D-36) | `ast` | None |
| `.ts`, `.tsx`, `.mts`, `.cts`, `.js`, `.jsx`, `.mjs`, `.cjs` | The Node parser, a child process of the daemon owned by `NodeParser` in `streamrag/parsers/node.py`; it belongs to the native-parsers module (D-37) | `native` | Tree-sitter, `streamrag/languages/react_ast.py`, used only when the Node parser is not running. It parses `.ts`, `.mts` and `.cts` with the TypeScript grammar, `.tsx` with the TSX grammar and `.js`, `.jsx`, `.mjs` and `.cjs` with the JavaScript grammar (D-37) |
| Rust | Tree-sitter, `streamrag/languages/rust_ast.py` (D-37) | `tree-sitter` | None |
| C, C++, Java | New tree-sitter extractors `streamrag/languages/c_ast.py`, `cpp_ast.py` and `java_ast.py` (D-37) | `tree-sitter` | None |

Every tier is allowed to omit and never to invent (D-37).

**Files.**

- `streamrag/languages/base.py` holds the written entity contract:
  `LanguageExtractor.extract(source, file_path) -> ExtractionResult` (D-38).
- `streamrag/languages/table.py`, a new file, is the only extension list. Its columns are extension, language id,
  family, tier, tree-sitter grammar, Node script kind, strict-syntax flag, IPC flag, builtin set, builtin-method set,
  test-file patterns and unused-code rules (D-38). The families are `python`, `js`, `rust`, `c` (C and C++ together)
  and `java` (D-38). The registry, the daemon's file gate, `js_modules`, the bridge's per-extension builtin lookup and
  the Node parser's script kind derive from it (D-38). The file also holds the public `is_test_file(rel_path)` (D-35).
- `streamrag/languages/builtins.py` stays as the data file for the name sets of the table (D-37). `BUILTINS` and
  `COMMON_ATTR_METHODS` move into it from `streamrag/models.py` as the Python rows (D-35).
- `streamrag/languages/registry.py` has `build_registry(node_parser)` (D-37) and the guard `registry.extract` (D-29).
- `streamrag/languages/node_ts.py`, a new file, is the extractor for the eight TypeScript and JavaScript extensions.
  It asks `NodeParser` and uses `react_ast.py` when `NodeParser` is not running (D-37).
- `streamrag/languages/treesitter.py`, a new file, is the one shared walker. `c_ast.py`, `cpp_ast.py` and
  `java_ast.py` each hold a node table for it (D-37).
- `streamrag/languages/react_tags.py`, a new file, computes the React tags for the tree-sitter tier (D-38).
- `streamrag/languages/hashing.py`, a new file, holds `short_hash(text)` (D-38).
- `streamrag/languages/rust_ast.py` stays with three fixes (D-37): `self.x()` names the type of the nearest enclosing
  `impl`; a `use` declaration is collected at module level and inside every inline `mod`, and a `use` inside a
  function body is a local; attributes attach to the next declaration across comments.
- `streamrag/languages/react_ast.py` stays. Parameters that it passes through and never reads are removed in the
  change that widens it to the eight extensions (D-37).

**Public surface.**

- `registry.extract(file_path, source) -> ExtractionResult` is the only way an extractor is called. It is
  synchronous, safe in any thread and never raises (D-29).
- `ExtractionResult(status, entities, reason, tier)` is a frozen dataclass in `streamrag/models.py` (D-29).

  | Status | Reasons |
  |---|---|
  | `ok` | Empty |
  | `failed` | `syntax`, `too_complex`, `timeout`, `parser_error` |
  | `unsupported` | `extension`, `too_large` |

- `build_registry(node_parser)` is the one function that builds a registry. The daemon builds one registry and
  injects it into the bridge. The one call is in `daemon/ingest.py`, shared by the daemon's start and by
  `index_project`. No other code under `streamrag/`, `hooks/` or `scripts/` builds one; tests build their own (D-37).
- The edit hook imports only `streamrag.paths` and `streamrag.ipc`, so it builds no registry (D-23).

**The entity contract** (D-38). One conformance suite, `tests/conformance/`, holds it: per language one fixture and
one hand-written `expected.json`, run through every tier that language has.

- Import entity: `name` is the local bound name and `imports = [(module, original exported name)]`, with the fixed
  values `default`, `*` and `""` for an import made for its side effects. The module is written as in the source.
- Scoping: every nested or member entity is named under every enclosing declaration (`outer.inner`, `Type.method`).
- A Rust `impl` block and a Rust inline `mod` block emit no entity. They scope their contents as `Type.method` and
  `module.item`, and `impl Trait for Type` adds `Trait` to the type's `inherits`.
- Module code: every language emits one `module_code` entity named `__module__` when code outside every declaration
  makes at least one call. It spans line 1 to the file's last line. A file with no such call has none.
- Calls come from call nodes in the body only, so a declaration lists itself only when it is recursive. Keywords are
  not call nodes.
- An entity carries `typed_calls`, the `Type.m` calls whose receiver type the extractor inferred (D-36), and
  `ipc_calls`.
- React roles live in a new `tags` field that is never resolved as a name. `component` is a function or arrow function
  with a `return` of a JSX element or fragment, or an expression body that is one, or a class that inherits
  `Component`, `PureComponent`, `React.Component` or `React.PureComponent`. `hook` is a function whose own name
  matches `^use[A-Z]`. `hoc` is a function whose own name matches `^with[A-Z]`. The rule is implemented in
  `streamrag/languages/react_tags.py` and in the Node parser, and the conformance suite holds the two equal.
- Class fields are variables.
- Hashes: `short_hash(text)` returns the first 16 hexadecimal characters of the SHA-256 of the UTF-8 text. On the
  tree-sitter tier and in the Node parser the text is the leaf tokens of the declaration in order, each as node kind
  and text, without comment tokens. `structure_hash` is the same with the name token left out by position. Comments
  and whitespace never change a hash. Hashes of two tiers are not compared with each other.
- The string-literal IPC rule is a flag per language in the table, on for the `js` family only and only for
  `invoke('name')`. Matching of `on()` and `emit()` is deleted. The names go in `ipc_calls` and nowhere else, and
  their links are `calls` links with `via = convention` (D-33).
- Extractors apply no builtin, standard-library or third-party list. They emit every call and import as written, and
  the resolver decides (D-33).

**Extension rules** (D-38). Extensions match without regard to case, except `.C`, which is unsupported. `.mts` and
`.cts` are TypeScript; `.mjs` and `.cjs` are JavaScript. `.h` is always parsed with the C++ grammar, which is today's
mapping, so a C project's headers have language id `cpp` and family `c`.

**Syntax errors** (D-29, D-37). A tree-sitter tree whose root has an error gives `failed/syntax` for TypeScript,
JavaScript, Rust and Java. C and C++ are the exception: the walker skips every top-level declaration whose subtree
holds an error node and returns `ok` with the rest. The strict-syntax flag is a column of the table.

**State this module owns.** The language table, which is constant data (D-38); the parser objects inside the
tree-sitter extractors; the registry's record of a tier that is unavailable because building it raised (D-29); and the
guard's thread pool (D-29). The tier that produced a file's nodes is stored per file by the bridge (D-37) and saved in
the state file as `{hash, tier}` (D-39); this module does not hold it.

**Limits**, all in `streamrag/languages/registry.py` and all enforced by the guard (D-29):

| Constant | Value | Kind |
|---|---|---|
| `MAX_SOURCE_BYTES` | 1,000,000 bytes | Existing value, today named `MAX_FILE_BYTES` (`streamrag/daemon.py:76`) |
| `EXTRACT_WORKERS` | 4 threads | Design constant |
| `EXTRACT_BUDGET_S` | 5 seconds | Design constant |

- The guard looks up the extension, checks the size, submits the tier's `extract` to its own pool, waits at most the
  budget, maps every exception to a reason and logs each failure at warning with the path.
- The budget counts from submission for the `ast` and tree-sitter tiers. On the Node tier it counts from the moment
  the request is written (D-37).
- A Python thread cannot be stopped. After `failed/timeout` the guard discards the late result, and the abandoned
  thread keeps one pool slot until its parser returns. While all four slots are held, later files get
  `failed/timeout` and are tried again on their next change or at restart.
- Discovery compares the `os.stat` size with `MAX_SOURCE_BYTES` before any read (D-19). The guard's check covers
  every other caller.
- There is no separate depth limit. `RecursionError` is `too_complex`.
- Extraction runs in the worker pool and never touches the graph: the pool runs `bridge.extract` and the loop runs
  `bridge.apply` (D-10).

**What the result means to the caller** (D-29).

- `ok` with no entities removes the file's nodes.
- `failed` keeps the last good nodes and does not advance the hash. The bridge lists the file and its reason in
  `failed_files()`, which ping reports as `failed_files` and answers report as a `failed_files` notice. The bridge
  keeps the hash of the failed attempt in memory, so the same bytes are not parsed twice. A file that never parsed
  contributes nothing and is listed the same way.
- `unsupported` removes any nodes the file has, records the hash, is not listed in `failed_files` and is never parsed
  as Python.
- Hashes are compared only when the file's stored tier equals the tier of the new result. On a tier change the
  `ChangeSet` lists added and removed names only (D-28, D-37).

**Deleted.**

- The whole regex tier: `streamrag/languages/regex_base.py`, `typescript.py`, `javascript.py`, `react.py`, `rust.py`,
  `c.py`, `cpp.py` and `java.py`. They are deleted in the change in which the tree-sitter extractors pass the
  conformance suite (D-37).
- The shared keyword list, with the regex tier (D-38).
- `SUPPORTED_EXTENSIONS`, the literal lists of the seven native factories and of each extractor class, the daemon's
  `_PARSER_EXTENSIONS`, `JS_EXTENSIONS`, `_LANG_BUILTINS` and the two lists in `streamrag/mcp_tools/native.py` (D-38).
- The seven native factories of the registry and their `except ImportError` branch; msgpack is a base dependency
  (D-37, D-03).
- The `ast` and `parsers` extras; they are merged into base, so tree-sitter and the grammars for TypeScript,
  JavaScript, Rust, C, C++ and Java are base dependencies (D-03).
- The bridge's write to the private `_extractor` attribute, `local_packages` and `ExtractContext`; the Python
  extractor is the pure function `extract_python(source, file_path)` (D-36).
- `KNOWN_EXTERNAL_PACKAGES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`, `STDLIB_MODULES` and
  `NODE_STDLIB_MODULES` (D-33).
- The three copies of the hash helper; `short_hash` replaces them (D-38).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| language-extractors-A1 | Number of tiers | One parser per language, plus tree-sitter as the only fallback, for TypeScript and JavaScript only; the regex tier is deleted | D-37 |
| language-extractors-A2 | What a fallback guarantees | The same entity contract as the main parser: it is allowed to omit and never to invent. Answers that touch a TypeScript or JavaScript file stored with tier `tree-sitter` carry a `fallback_parser` notice | D-37 |
| language-extractors-A3 | Shape of an import entity | `name` is the local bound name and `imports = [(module, original exported name)]`, with the fixed values `default`, `*` and `""` | D-38 |
| language-extractors-A4 | Nested names and `impl` blocks | Every nested or member entity is named under every enclosing declaration. A Rust `impl` block and a Rust inline `mod` block emit no entity and scope their contents as `Type.method` and `module.item` | D-38 |
| language-extractors-A5 | Where React roles live | In a new `tags` field that is never resolved as a name, computed from syntax in `streamrag/languages/react_tags.py` and in the Node parser, held equal by the conformance suite | D-38 |
| language-extractors-A6 | Owner of the extension list | `streamrag/languages/table.py`, a new file, is the only list; the registry, the daemon's file gate, `js_modules`, the bridge's builtin lookup and the Node parser's script kind derive from it | D-38 |
| language-extractors-A7 | Extractor failure or hang | One guard, `registry.extract`, never raises, enforces `MAX_SOURCE_BYTES` and `EXTRACT_BUDGET_S = 5` seconds per file, and returns `ExtractionResult` with a status and a reason | D-29 |
| language-extractors-A8 | Meaning of the hashes | 16 hexadecimal characters from `short_hash` over the declaration's leaf tokens without comments; `structure_hash` leaves out the name token by position; hashes of two tiers are not compared | D-38 |
| language-extractors-A9 | Owner of the registry | The daemon builds one registry with `build_registry(node_parser)` in `daemon/ingest.py` and injects it into the bridge; no other code builds one | D-37 |
| language-extractors-A10 | Top-level code, self-references, keywords | Every language emits one `module_code` entity named `__module__` when top-level code makes at least one call; calls come from call nodes in the body only; the shared keyword list is deleted | D-38 |

## How to check

From D-29:

- [ ] A module changed to a docstring only, a comment only, or `pass` loses all its nodes.
- [ ] A module changed to a syntax error keeps its nodes, has status `failed` and reason `syntax`, adds a
      `failed_files` notice to `get_callers`, and the next valid save reconciles and clears the entry.
- [ ] A sum of `2 * sys.getrecursionlimit()` terms returns `failed/too_complex` without raising, and at limit 5,000 a
      sum of 3,000 terms returns `ok`.
- [ ] A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s, and a second file extracted while the
      stub still sleeps returns `ok`.
- [ ] A stub that raises `ValueError` returns `failed/parser_error`.
- [ ] `x.unknownext` returns `unsupported/extension`.
- [ ] A `.py` source of 1,000,001 bytes returns `unsupported/too_large`, and `apply` removes the nodes the file had.
- [ ] A Rust fixture with an unclosed brace returns `failed/syntax` and keeps its nodes.
- [ ] With the Rust tier made unavailable, a `.rs` file returns `failed/parser_error`.
- [ ] `grep -rn "MAX_FILE_BYTES\|ShadowAST\|shadow_fallback" streamrag` is empty.

From D-37:

- [ ] `ls` fails for each of `streamrag/languages/regex_base.py`, `typescript.py`, `javascript.py`, `react.py`,
      `rust.py`, `c.py`, `cpp.py` and `java.py` in that directory.
- [ ] `function outer(){ doThing(1); }` gives exactly one function on both TypeScript tiers.
- [ ] `impl Foo { fn new() -> Foo {..} }` gives `Foo.new`.
- [ ] In a Rust fixture, `self.x()` inside `impl B` inside `mod a` emits `a.B.x`, a `use` inside an inline `mod` gives
      an import entity, and an attribute followed by a comment and a function is in that function's `decorators`.
- [ ] `("word " * 4801)[:24001]` as `a.c` returns inside the 5 s guard.
- [ ] `const x = ;` in a `.ts` file gives `failed/syntax` on the Node tier and on the tree-sitter tier, and the file's
      earlier nodes stay.
- [ ] A C file with one unreadable macro call and two functions gives status `ok` and both functions.
- [ ] Killing the Node child three times in a row leaves `parsers.typescript` at `fallback(crashed)`, state `ready`,
      and TypeScript files still indexed with tier `tree-sitter`.
- [ ] A lint test finds no parameter that its function never reads in `streamrag/languages/*_ast.py` and
      `treesitter.py`, apart from `self`.
- [ ] `grep -rn "build_registry(" streamrag hooks scripts` shows the definition and one call in `streamrag/daemon/`.

From D-38:

- [ ] `tests/conformance/` has a fixture and an `expected.json` for `python`, `typescript`, `tsx`, `javascript`,
      `rust`, `c`, `cpp` and `java`.
- [ ] For each, every tier of that language returns entities equal to `expected.json` in kind, name, `line_start`,
      `line_end`, `calls`, `inherits`, `imports`, `type_refs`, `params`, `decorators` and `tags`.
- [ ] On every tier, adding a comment and reformatting whitespace leave every `signature_hash` unchanged, renaming
      one declaration leaves its `structure_hash` unchanged, and every hash has 16 hexadecimal characters.
- [ ] `grep -rnE "[\"']\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|mts|cts|rs|c|cc|cpp|cxx|h|hh|hpp|hxx|java)[\"']" streamrag --include=*.py | grep -v "^streamrag/languages/table.py:"`
      is empty.
- [ ] Registry lookups succeed for `a.mts`, `a.cts`, `a.mjs`, `a.cjs` and `A.TS`, and `a.C` returns `unsupported`.
- [ ] Three `impl Foo` blocks give exactly one class node `Foo`, and `mod a { fn f() {} }` gives one function `a.f`
      and no entity for `a`.
- [ ] A call to `f` in `a.c` links to the one definition of `f` in `a.h`.
- [ ] A `.tsx` fixture function named `useThing` has tag `hook` and a function that returns `<div/>` has tag
      `component` on both tiers.
- [ ] `emit("x")` in a Java fixture creates no reference.

From D-03, D-36 and D-42, the parts that touch this module:

- [ ] A test regenerates the lock from `pyproject.toml` and fails on a difference (D-03). `pyproject.toml` lists
      tree-sitter and the grammars for TypeScript, JavaScript, Rust, C, C++ and Java as base dependencies.
- [ ] `grep -rn "take_tree\|type_context\|local_packages\|ExtractContext\|ASTExtractor" streamrag` is empty (D-36).
- [ ] The CI run on `main` shows no skipped test under `--require-native` (D-42).
