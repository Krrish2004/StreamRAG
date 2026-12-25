# Python extraction

Python extraction turns the text of one Python file into a list of entities. An entity is one thing the file defines:
a function, a class, a module-level variable, an import, or the calls made by top-level code. The update pipeline
(`streamrag/bridge/_original.py`) turns entities into graph nodes, and name resolution reads the call, import and type
names stored on them, so every answer about Python code depends on this module.

| File | Lines | What it holds |
|---|---|---|
| `streamrag/extractor.py` | 810 | `ASTExtractor`, the hashes, call naming and local type inference |
| `streamrag/languages/python.py` | 56 | `PythonExtractor`, the registry wrapper for `.py` and `.pyi` |
| `streamrag/v2/shadow_ast.py` | 234 | `ShadowAST`, a recovery parser for files with syntax errors |
| `streamrag/v2/semantic_path.py` | 255 | `ScopeAwareExtractor` and `SemanticPath`, a second entity model with scopes |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-python-extraction-dark.webp">
  <img alt="Target design. A Python file passes the registry's guard (1 MB, 5 s, every exception caught) and reaches one pure function, extract(source, ctx). The function returns an ExtractionResult with status, entities, reason and tier. Status ok replaces the file's nodes, even by none. Status failed keeps the last good nodes and lists the file. ShadowAST and SemanticPath are deleted." src="../figures/m-python-extraction-light.webp">
</picture>

The figure shows the target design. None of it is built; today's flow is described under Today.

## Today

Terms used below. The **bridge** is the class in `streamrag/bridge/_original.py` that applies a file change to the
graph. A **scoped name** is a name prefixed by its enclosing definitions, such as `Client.send`.

**1. The registry picks the extractor.** `create_default_registry` registers one `PythonExtractor`
(`streamrag/languages/registry.py:214-217`). It handles `.py` and `.pyi` (`streamrag/languages/python.py:33`) and
holds one `ASTExtractor` instance for its whole life (`streamrag/languages/python.py:15`).

**2. The bridge prepares the call.** `_extract` asks the registry for the extractor
(`streamrag/bridge/_original.py:324`), reads its private `_extractor` attribute with `getattr`, and assigns the
bridge's set of project package names to `local_packages` (`streamrag/bridge/_original.py:326-328`). It then calls
`ext.extract(source, file_path)` (`streamrag/bridge/_original.py:329`). A path with no extractor, or an empty path, is
parsed as Python by the module-level `extract`, which is called without the path
(`streamrag/bridge/_original.py:342-346`).

**3. Parse.** `ASTExtractor.extract` returns an empty list for blank text (`streamrag/extractor.py:179-180`) and for a
`SyntaxError` (`streamrag/extractor.py:182-185`). No other exception is caught. The grammar is that of the running
interpreter: `ast.parse(source)` takes no version argument (`streamrag/extractor.py:183`).

**4. Passes over the whole tree** (`streamrag/extractor.py:195-204`):

- every `import` statement in the file, at any depth (`:195`);
- aliases from `from x import a as b` (`:196-200`);
- names imported from the standard library or from a listed external package (`:236-248`). A module is external when
  it is not a relative import, not in `local_packages`, and is on one of two fixed lists (`:214-222`). A listed
  package that is also a directory of the file's own path is not external (`:219-221`);
- capitalised names imported from external packages (`:250-270`);
- a type for each module-level variable (`:272-298`). An assignment whose value is any call records the called name
  as the type (`:283-293`).

**5. Walk.** `StatementVisitor` descends only into statement lists (`body`, `handlers`, `orelse`, `finalbody`,
`cases`) and never into expressions (`streamrag/extractor.py:136-145`). It emits:

| Entity | Where | Rules |
|---|---|---|
| `function` | `:314-350` | Scoped name (`:300-304`). `params` is `args.args` without `self` and `cls` (`:328`), so positional-only and keyword-only parameters are absent |
| `class` | `:352-394` | `inherits` from `Name`, `Attribute` and subscripted bases, with aliases applied (`:359-369`). Sets the enclosing class, its bases and its attribute types for the methods (`:385-394`, `:396-431`) |
| `variable` | `:433-473` | Outside every function and class only (`:435-436`); an assignment inside a module-level `if` or `try` counts (`:139-145`). All targets of one statement are joined into one name with `", "` (`:450`). Nested tuple, starred and list targets are skipped (`:439-445`). There is no `visit_AnnAssign`, so `x: int = 5` gives no entity. For `__all__`, the listed strings replace `uses` (`:453-460`) |
| `import` | `:475-515` | One entity per alias, at any depth, with an unscoped name. `imports` is `[("", name)]` for `import x` (`:493`) and `[(module, name)]` for `from` (`:514`). A relative module is made absolute from the file's directories (`:224-234`) |
| `module_code` | `:517-541` | One entity named `__module__` with the calls of all top-level statements that are not definitions. Its lines are 1 to 1 (`:533-534`). It exists only when there is at least one call (`:529`) |

**6. Calls.** `_extract_calls` walks one scope without entering nested definitions (`streamrag/extractor.py:732`).
The walk starts at the definition node, so a decorator that is itself a call, such as `@app.route('/x')`, and a call
in a default value are also listed in `calls`. A bare-name call is kept unless it is a builtin that is not an import
alias, an external import, or a local binding of the function or of an enclosing function (`:736-739`; the set is
pushed at `:327`). Local bindings are parameters and assigned names, without names declared `global` (`:118-133`);
names bound by `except ... as`, by a function-local `import`, by a `match` capture and by a nested `def` are not in the
set. A method call goes through
`_attribute_call_targets` (`:744-774`):

- `super().m()` gives `Base.m` for each base that is not external (`:749-752`);
- `self.m()` and `cls.m()` give `Class.m` (`:755-756`);
- a receiver that is an external import gives nothing (`:757-758`);
- a receiver with a known type gives `Type.m`, or nothing when the type is an external import (`:760-765`). The
  type comes from the function's own map, then the module map, then `self.attr` types, then a capitalised constructor call (`:776-788`);
- a generic method name is dropped unless the receiver is capitalised (`:767-771`);
- everything else gives `receiver.m` or bare `m` (`:772-774`).

**7. Type maps use three conflict rules.** Class attributes drop a name with two different types (`:431`). Function
locals keep the last assignment found by the walk (`:706-715`). The module map keeps the last statement (`:286-297`).

**8. Hashes.** `_sha256_short` keeps 12 hexadecimal characters (`streamrag/extractor.py:10-20`). For a function or
function, `signature_hash` covers the name, `args.args` and `_body_digest` (`:639-643`); for a class it covers the
name, the base names and `_body_digest` (`:645-654`). `_body_digest` is the hash of `ast.dump` of the definition, with
the definitions directly in its body replaced by their own digest (`:55-69`). `ast.dump` carries no
line numbers and no comments, so moving code or editing a comment leaves the hash equal. It does carry the docstring,
the decorators, the annotations and the defaults, so a docstring edit changes the hash. `structure_hash` covers
argument names and the type names of the top-level statements, without the definition's name (`:658-672`). For
variables and imports it is one constant per statement type (`:468`, `:479`, `:500`), and for `module_code` it is the
text `module` (`:536`).

**9. `uses`.** Every name read anywhere under the node is listed, with repeats. A class also lists every name read
inside its methods, because `_extract_uses` uses the full walk and enters nested definitions
(`streamrag/extractor.py:790-797`).

**10. A second extraction for scopes.** When the result is not empty, the bridge takes the parsed tree with
`take_tree()` (`streamrag/extractor.py:209-212`) and runs `ScopeAwareExtractor` on it
(`streamrag/bridge/_original.py:333-338`). Any exception is swallowed (`:339-340`). The paths are kept per file in
`_semantic_paths` (`:145`), replaced at each such extraction of the file (`:337`) and removed only when the file is
removed (`:2191`). `ScopeAwareExtractor` emits
functions, parameters, classes, variables at every scope and imports (`streamrag/v2/semantic_path.py:100-230`). The one
production reader calls `resolve_name(name, (), paths)` with an empty scope (`streamrag/bridge/_original.py:1676`),
which finds a module-level name in the same file (`streamrag/v2/semantic_path.py:243-255`).

**11. How the bridge uses the result.** `is_semantic_change` extracts the old text and the new text
(`streamrag/bridge/_original.py:373-374`). When the new text is not blank, gives no entity, and the old text gave
some, it reports "no change" (`:380-382`). Otherwise it compares the sets of `(name, signature_hash)` (`:384-386`).
`compute_delta` keys entities by `(name, entity_type)`, so the last of two equal keys wins (`:409-414`), and detects a
rename from equal type, overlapping lines and equal `structure_hash` (`:426-440`). Nine entity fields are copied to
the node (`:543-553`, `:844-851`); `type_context` is not among them.

**12. `ShadowAST`.** `_extract` calls it only when asked with `shadow_fallback=True`, the result is empty, and the
text is not blank (`streamrag/bridge/_original.py:330-331`, `:344-345`). Only `compute_delta` asks (`:400-404`).
`process_change` reaches `compute_delta` (`:495`) by two routes (`:479-482`). On the first, `is_semantic_change`
returned true, which it does not do for a non-blank new text with no entities (`:380-386`). On the second, the old
text is unknown and `_forgotten_entities` returned nodes, which it does not do for a non-blank new text with no
entities (`:806-808`). So no text that reaches `_extract` with `shadow_fallback=True` meets the three conditions, and
`process_change` never runs `ShadowAST`. A probe written for this page (valid, blank, docstring-only and broken saves,
with and without a known old text) counted no call to `ShadowAST.parse`. `ShadowAST.parse` halves the file by line
number until a part parses (`streamrag/v2/shadow_ast.py:67-108`) and reads single broken lines with three regular expressions (`:29-31`,
`:110-169`). `IncrementalShadowAST` (`:172-234`) is imported only by `streamrag/v2/__init__.py:8`.

## Contracts

What other code relies on today.

- **Call.** `LanguageExtractor.extract(source, file_path) -> List[ASTEntity]` (`streamrag/languages/base.py:23`). An
  empty list means blank, broken, or free of definitions; the caller cannot tell which
  (`streamrag/extractor.py:179-185`). The base class says an extractor "must not raise exceptions"
  (`streamrag/languages/base.py:26-27`); `ASTExtractor` catches `SyntaxError` only (`streamrag/extractor.py:184`).
- **Entity fields** read by the bridge: `entity_type`, `name`, `line_start`, `line_end`, `signature_hash`,
  `structure_hash`, `calls`, `uses`, `inherits`, `imports`, `type_refs`, `params`, `decorators`
  (`streamrag/models.py:9-25`; `streamrag/bridge/_original.py:536-553`). The bridge writes `old_name`
  (`streamrag/bridge/_original.py:436`).
- **Name formats.** Methods are `Class.method` and nested functions `outer.inner` (`streamrag/extractor.py:300-304`).
  Calls are bare `name`, `Type.method` or `receiver.method` (`streamrag/extractor.py:744-774`). Imports are
  `(dotted module, name)` with `""` as the module for `import x` (`streamrag/extractor.py:493`, `:514`). The
  `__all__` variable carries the exported names in `uses`, read at `streamrag/bridge/_original.py:2207-2209`.
- **Uniqueness.** `(name, entity_type)` is treated as unique per file by `compute_delta`
  (`streamrag/bridge/_original.py:409-414`) and by the node id, a hash of file, type and name (`:61-64`).
- **Hash meaning.** Equal `signature_hash` means "this entity did not change" (`streamrag/bridge/_original.py:384-386`,
  `:452`). Equal `structure_hash` with overlapping lines means "renamed" (`:430-434`).
- **Private surface used from outside.** `ASTExtractor.local_packages` and `take_tree()`
  (`streamrag/bridge/_original.py:326-328`, `:338`). `StatementVisitor` and `_body_digest` are imported by
  `streamrag/v2/semantic_path.py:8`.
- **Public exports.** `ASTExtractor` and `extract` (`streamrag/__init__.py:7`); `ShadowAST`, `IncrementalShadowAST`,
  `SemanticPath` and `ScopeAwareExtractor` (`streamrag/v2/__init__.py:8-9`).
- **Path form.** `file_path` is project-relative: `_absolute_module` builds the module name from every directory in it
  (`streamrag/extractor.py:229-234`).
- **Limits.** This module has none. The daemon skips files over 1,000,000 bytes (`streamrag/daemon.py:76`, `:526`) and
  raises the recursion limit to 5,000 (`streamrag/daemon.py:117`, `:1944`).

## Failure behaviour

In the two tables below, `extractor.py` is `streamrag/extractor.py`, `_original.py` is
`streamrag/bridge/_original.py`, `daemon.py` is `streamrag/daemon.py`, `python.py` is `streamrag/languages/python.py`
and `semantic_path.py` is `streamrag/v2/semantic_path.py`.

| Situation | Today | Target design |
|---|---|---|
| Blank file | Empty list (`extractor.py:179-180`); the bridge compares hashes and removes the file's nodes (`_original.py:381-386`) | Status `ok` with no entities; the file's nodes are removed (D-29) |
| Syntax error in a file that parsed before | Empty list (`extractor.py:182-185`); the bridge reports "no change" and the old nodes stay (`_original.py:380-382`). No answer says so. The broken text is stored as the previous version (`_original.py:484`), so a function deleted in the next valid save stays in the graph | Status `failed`, reason `syntax`. Last good nodes stay, the hash does not advance, and the file is listed in ping `failed_files` and in a `failed_files` notice (D-29) |
| Syntax error in a file that never parsed | Empty list; no node; nothing is reported. `ShadowAST` is not reached (`_original.py:380-386`, `:482`) | The file contributes nothing and is listed in `failed_files` (D-29) |
| File parses but defines nothing (docstring only, comment only, `pass`) | Empty list; treated as a failed parse, so the old nodes stay (`_original.py:380-382`, `:807-808`) | Status `ok` with no entities; the file's nodes are removed (D-29) |
| Expression too deep for `ast.dump` | `RecursionError` leaves `extract` from `ast.dump` (`extractor.py:68`, `:451`); `extractor.py:182-185` catches `SyntaxError` only. In a probe written for this page on Python 3.15.3, a 3,000-term sum raised at the interpreter's default recursion limit of 1,000, passed at the daemon's limit of 5,000 (`daemon.py:117`, `:1944`), and a 6,000-term sum raised at 5,000. On the indexing path the daemon catches the error, logs it and stores the new hash (`daemon.py:542-545`) | Status `failed`, reason `too_complex`; nothing is raised (D-29) |
| Any other exception in extraction | Leaves `extract` and the bridge. The indexing path stops it in the daemon (`daemon.py:542-545`). The hook path calls `process_change` with no handler around the call (`daemon.py:835`, `:915-924`) | The registry guard catches every exception, returns `failed` and logs a warning with the path (D-29) |
| File over 1 MB | No check here; the daemon does not read it (`daemon.py:526`) | The registry guard enforces `MAX_SOURCE_BYTES = 1 MB` and the daemon's own check is removed (D-29). `get_file_structure` answers "not indexed" with the reason "over 1 MB" (D-14) |
| Extraction is slow | No time limit | Status `failed`, reason `timeout`, after a budget of 5 s per file (design constant, D-29) |
| Syntax newer than the daemon's interpreter | Same as a syntax error (`extractor.py:183-185`) | Status `failed`, reason `syntax`; the file is listed (D-36, D-29) |
| Unknown extension, or no path | Parsed as Python (`_original.py:342-346`) | Status `unsupported`; nothing is parsed as Python (D-29) |
| The same name and kind defined twice in one file | Two entities; the bridge keeps the last and loses the first one's calls (`_original.py:409-414`) | One node; the last definition gives span and hashes, `calls`, `uses` and `type_refs` are unioned, and `definitions` lists every line range (D-28) |
| The scope extraction raises | Swallowed without a log line (`_original.py:339-340`) | The scope extraction is deleted (D-31) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| "Parsed but empty" and "failed to parse" give the same result, so a module reduced to a docstring keeps its old functions in the graph | `extractor.py:179-185`; `_original.py:380-382`, `:807-808` | High | D-29 |
| `ShadowAST` is not reached by `process_change`; the `shadow:` tag it writes has no reader | `_original.py:330-331`, `:356-358`, `:380-386`, `:482` | High | D-29 |
| Only `SyntaxError` is caught; an expression deeper than the recursion limit allows raises `RecursionError` through the bridge | `extractor.py:68`, `:182-185`, `:451`; `daemon.py:117`, `:542` | Medium | D-29 |
| No size, depth or time limit in the module; the 1 MB limit lives only in the daemon | `daemon.py:76`, `:526` | Medium | D-29 |
| An unknown extension is parsed as Python | `_original.py:342-346` | Low | D-29 |
| A second entity model is computed for every Python extraction, for old and new text, kept without bound, not saved, and read only for a same-file module-level lookup | `_original.py:333-340`, `:373-374`, `:1670-1685`, `:2191`; `semantic_path.py:243-255` | Medium | D-31 |
| Every edit extracts the old text and the new text | `_original.py:373-374`, `:806` | Medium | D-28 |
| `a, b = 1, 2` gives one variable named `a, b`; nested and starred targets are dropped; `x: int = 5` gives no entity; class attributes give none | `extractor.py:435-436`, `:439-445`, `:450` | Medium | D-36 |
| Any call names a type: `logger = logging.getLogger(__name__)` makes `logger.info()` a call to `getLogger.info` | `extractor.py:101-102`, `:283-293` | Medium | D-36 |
| Three conflict rules for inferred types | `extractor.py:286-297`, `:431`, `:706-715` | Medium | D-36 |
| A call to a nested function is named `g` while its entity is `f.g` | `extractor.py:300-304`, `:734-739` | Medium | D-36 |
| Names bound by `except ... as`, a function-local import or a `match` capture are not locals, so a call to one is emitted as a bare-name call unless the import is external | `extractor.py:118-133`, `:736-739` | Medium | D-36 |
| The same `(name, kind)` twice in a file: the last wins and the earlier definition's calls are lost | `_original.py:409-414` | Medium | D-28 |
| A star import is named `*`, so two star imports in one file collide; a function-local import shares the unscoped name of a module-level one | `extractor.py:502-506` | Medium | D-28 |
| A decorator that is a call is listed in `calls` and in `decorators` | `extractor.py:343`, `:732` | Low | D-36 |
| A docstring edit changes `signature_hash` and counts as a semantic change | `extractor.py:55-69`, `:636-643` | Low | D-36 |
| String annotations give no `type_refs`, although `_annotation_type` parses them | `extractor.py:82-86`, `:559-584` | Low | D-36 |
| `type_context` is filled for every function and read by nothing; its docstring describes behaviour that does not exist | `extractor.py:341`, `:674-698`; `_original.py:543-553` | Low | D-34, D-36 |
| `uses` holds repeats | `extractor.py:790-797` | Low | D-36 |
| The bridge sets `local_packages` through a private attribute and calls `take_tree()`; one mutable `ASTExtractor` is shared and is not re-entrant | `_original.py:326-328`, `:338`; `python.py:15`; `extractor.py:187-204` | Low | D-36 |
| Two hash helpers with different default lengths (12 and 16) | `extractor.py:10`; `semantic_path.py:13` | Low | D-36 |
| What is external is decided from two fixed lists | `extractor.py:7`, `:214-222` | Low | D-33 |
| `_TYPE_BUILTINS` is one more hand-kept builtin list | `extractor.py:544-551` | Low | D-38 |
| `structure_hash` is a constant for variables and imports, so any two of them with overlapping lines match as a rename | `extractor.py:468`, `:479`, `:500`; `_original.py:430-434` | Low | D-24 |
| The grammar is the daemon's interpreter; a file with newer syntax contributes nothing and nothing says so | `extractor.py:183-185`; `pyproject.toml:9` | Low | D-36, D-29 |
| `.pyi` and `.py` of one module both give nodes with no stated preference | `python.py:33` | Low | D-36 |

## Target design

Nothing in this section is built.

**Files.**

- `streamrag/v2/shadow_ast.py` and `streamrag/v2/semantic_path.py` are deleted with the whole `streamrag/v2/` package
  and their tests (D-22, D-29, D-31).
- `streamrag/extractor.py` and `streamrag/languages/python.py` are on no deletion list in `decisions.md`, and no
  decision renames them. Python stays on the standard `ast` module, with no second tier (D-37).
- The contract every extractor meets is written in `streamrag/languages/base.py` and held by one conformance suite
  (D-38). The `.py` and `.pyi` extensions are rows of `streamrag/languages/table.py` (a new file), the only extension
  list (D-38).

**Terms.** `reconcile(path, text)` is the bridge's one call for a file change in the target, and a `ChangeSet` is
the record it returns (terms of `decisions.md`). `ping` is the daemon's status answer.

**Public surface.**

- One pure function `extract(source, ctx) -> ExtractionResult`, where `ctx = ExtractContext(file_path,
  local_packages)` (D-36).
- `ExtractionResult(status, entities, reason, tier)`. `status` is `ok`, `failed` or `unsupported`. `failed` carries
  reason `syntax`, `too_complex`, `timeout` or `parser_error` (D-29). `tier` for Python is `ast` (terms of
  `decisions.md`; D-37).
- There is no shared mutable `ASTExtractor`, no `take_tree` and no write to a private attribute (D-36).
- `ASTEntity.type_context` is deleted (D-34).

**State.** The module owns none. The bridge owns `local_packages` and passes it in `ctx` (D-36). The parsed tree does
not leave the function (D-36). The daemon owns the one registry and injects it into the bridge (D-37).

**Limits.** One guard, applied by the registry to every tier, runs extraction in the worker pool, enforces
`MAX_SOURCE_BYTES = 1 MB` (existing value) and a budget of 5 s per file (design constant), catches every exception
including `RecursionError`, `MemoryError` and `ValueError`, and logs a warning with the path (D-29). Extraction runs
off the daemon's event loop and never touches the graph (D-10).

**What each status does** (D-29).

- `ok` with entities: the bridge compares them with the nodes the graph holds for the file, by `(kind, name)`,
  `signature_hash` and `structure_hash`. Only the new text is parsed (D-28).
- `ok` with no entities: the file's nodes are removed.
- `failed`: the last good nodes stay, the hash does not advance, and the file is listed in ping `failed_files` and in
  a `failed_files` notice on answers. A file that never parsed contributes nothing and is listed the same way.
- `unsupported`: nothing, and the text is never parsed as Python.

**Which constructs become nodes** (D-36).

- One variable node per bound name at module level, including annotated assignments and nested tuple and starred
  targets.
- Class-level attributes as `Class.attr`.
- Function locals are not nodes.
- One node per `(file, kind, name)`. For a pair defined more than once, the last definition supplies span and hashes,
  `calls`, `uses` and `type_refs` are unioned, and a `definitions` property lists every line range (D-28).
- Imports are de-duplicated per file by bound name, and a star import is named `<module>.*` (D-28).
- An import entity's `name` is the local bound name and `imports` is `[(module, original exported name)]`, with the
  fixed values `default`, `*` and `""` (D-38).
- One `module_code` entity per file for top-level calls (D-38).

**Names and types** (D-36).

- Type evidence comes from one helper for module, function and attribute scope: annotations, capitalised callees and
  `Cls.from_*` classmethods name a type. Conflicting evidence drops the type.
- A call to a function defined in an enclosing scope emits the scoped name `f.g`.
- Names bound by `except ... as`, by a function-local import and by a `match` capture are locals.
- Decorators appear only in `decorators`, never in `calls`.
- String annotations feed `type_refs`.
- `uses` is de-duplicated per entity.
- `.pyi` files are indexed, and the resolver prefers the `.py` definition when both exist.
- The grammar is that of the daemon's interpreter (3.10 or later). A file it cannot parse is `failed/syntax`.
- An import whose module maps to no project file is external. `KNOWN_EXTERNAL_PACKAGES` and `STDLIB_MODULES` are
  deleted (D-33).

**Hashes and change.**

- A semantic change is every AST difference except docstrings (D-36).
- `signature_hash` and `structure_hash` are computed from the syntax tree's token stream without comments or
  whitespace, and `structure_hash` leaves out the declaration's name (D-38).
- One hash helper of 16 hexadecimal characters is shared by every extractor (D-36).
- Rename detection applies to functions and classes only, and needs exactly one candidate with an equal
  `structure_hash` in the same parent scope (D-24).
- Node names change, so the state format number is raised and each project is indexed once more (D-36, D-39).

**What takes over the deleted jobs.**

- `ShadowAST`, `IncrementalShadowAST`, the `shadow:` tag and `shadow_fallback` are deleted. The rule for a broken file
  is "keep the last good nodes and say so" (D-29).
- `ScopeAwareExtractor` and `SemanticPath` are deleted. A same-file module-level definition wins over an imported one
  of the same name, decided from the graph's by-file index, with `via = same-file` (D-31, D-33).
- The second parse of the old text in `is_semantic_change`, `_file_contents` and `_forgotten_entities` are deleted;
  the previous version of a file is the set of nodes the graph holds for it (D-28).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| python-extraction-A1 | What does an empty result mean? | The result carries a status, and `ok` with no entities means the file defines nothing and its nodes are removed. | D-29 |
| python-extraction-A2 | Is `ShadowAST` finished or removed? | It is removed with `IncrementalShadowAST`, the `shadow:` tag and `shadow_fallback`; a failed file keeps its last good nodes. | D-29 |
| python-extraction-A3 | Is `SemanticPath` a second model or deleted? | It is deleted with `ScopeAwareExtractor`; the same-file rule reads the graph's by-file index. | D-31 |
| python-extraction-A4 | Who owns the parsed tree, the extractor's state and the local packages? | The extractor is a pure function with no state, the tree stays inside it, and the bridge owns `local_packages` and passes it in `ExtractContext`. | D-36 |
| python-extraction-A5 | Which assignments become variables? | Each bound name at module level, including annotated, nested tuple and starred targets, plus class-level attributes as `Class.attr`; function locals do not. | D-36 |
| python-extraction-A6 | What happens to the same name and kind twice in a file? | One node: the last definition gives span and hashes, the reference lists are unioned, and `definitions` lists every line range. | D-28 |
| python-extraction-A7 | What counts as a semantic change? | Every AST difference except docstrings. | D-36 |
| python-extraction-A8 | What is type evidence, and what happens on a conflict? | Annotations, capitalised callees and `Cls.from_*` classmethods name a type through one helper, and conflicting evidence drops the type. | D-36 |
| python-extraction-A9 | Where are size, depth and time limits enforced? | In one registry guard for every tier: 1 MB (existing value), 5 s per file (design constant), and every exception caught and returned as `failed`. | D-29 |
| python-extraction-A10 | What are the small naming and scope rules? | Nested calls emit `f.g`; `except ... as`, local imports and `match` captures are locals; decorators stay out of `calls`; `.pyi` is indexed with `.py` preferred; one 16-character hash helper; `uses` de-duplicated; string annotations feed `type_refs`. | D-36 |

## How to check

These are the "Done when" checks of the decisions that touch this module. The tests they name are targets; they do
not exist today. The shell commands run from the repository root.

From D-29:

- A module changed to a docstring only, a comment only, or `pass` loses all its nodes.
- A module changed to a syntax error keeps its nodes, has status `failed`, and adds a `failed_files` notice to
  `get_callers`; the next valid save reconciles.
- A 3,000-term sum returns `failed/too_complex` without raising.
- A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s.
- `x.unknownext` returns `unsupported`.

From D-36, one unit test per rule:

- `a, (b, *c) = ...` gives `a`, `b`, `c`.
- `x: int = 5` gives `x`.
- A class attribute gives `Class.attr`.
- A docstring-only edit gives an empty `ChangeSet`, and a default-value edit does not.
- The `getLogger` case emits no `getLogger.info`.
- A nested call emits `f.g`.
- `@app.route` is absent from `calls`.
- Two threads extracting two files give the same entities as serial runs.
- `grep -rn "take_tree\|type_context" streamrag` prints nothing.
- `python benchmarks/accuracy/run.py --check` passes on the Python projects. The `--check` flag is new: today the
  script reads project names only (`benchmarks/accuracy/run.py:153`).

From D-28:

- (f, g), then a broken save, then (f) leaves no `g`.
- A parse counter shows one parse per `reconcile`.
- `if x: def f(): a()` with `else: def f(): b()` gives one node `f` whose calls contain `a` and `b` and whose
  `definitions` has two ranges.
- `grep -rn "old_content\|_file_contents" streamrag` prints nothing.

From D-22 and D-31:

- `ls streamrag/v2` fails.
- The property test of D-31 passes: after random edit, rename, remove and break-then-fix sequences, the sorted
  `(source, target, type, via)` links equal a fresh bulk build.

From D-24 and D-38:

- A variable rename gives no rename record.
- The conformance suite passes for the Python fixture, and adding a comment leaves every `signature_hash` unchanged.
