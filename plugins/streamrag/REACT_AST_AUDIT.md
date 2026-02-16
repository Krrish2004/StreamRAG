# React AST Extractor Bug Audit

Audit of `streamrag/languages/react_ast.py` — the tree-sitter based `ReactASTExtractor`.

## Summary

| # | Bug | Severity | Parity? | File:Line |
|---|-----|----------|---------|-----------|
| 1 | Generator functions silently dropped | High | Regression | react_ast.py:195 |
| 2 | Nested function declarations missed | High | Regression | react_ast.py:224-254 |
| 3 | Abstract class methods not extracted | High | Regression | react_ast.py:204 |
| 4 | `this.method()` calls filtered as builtin | High | Regression | react_ast.py:541-561 |
| 5 | Chained member expressions lose qualification | Medium | Regression | react_ast.py:573-599 |
| 6 | Dead code: duplicate elif in `_extract_class` | Low | N/A | react_ast.py:420-424 |
| 7 | `require()` imports not handled | Medium | Regression | react_ast.py:110-135 |

---

## Bug 1: Generator functions silently dropped

**Location:** `_walk()` at line 195

**Problem:** `function*` declarations are parsed by tree-sitter as `generator_function_declaration`, but `_walk()` only dispatches on `function_declaration`. Generators fall through to the `else` branch which recurses into children but never extracts the entity.

**Reproduction:**
```typescript
function* generateItems() {
  yield createItem();
}
```
AST: 0 entities. Regex: `[("generateItems", "function")]`.

**Fix:** Add `generator_function_declaration` to the same dispatch branch as `function_declaration`.

---

## Bug 2: Nested function declarations missed

**Location:** `_extract_function()` at lines 224-254

**Problem:** After extracting a `function_declaration`, the code does NOT recurse into the function body to find nested declarations. Unlike the regex extractor which scans the full text and finds all declarations at all nesting levels, the AST extractor only walks the top-level program children (and export_statement children).

**Reproduction:**
```typescript
function outer() {
  function inner() {
    return nested();
  }
  return inner();
}
```
AST: `[("outer", "function")]`. Regex: `[("outer", "function"), ("inner", "function")]` with `inner` scoped via `_apply_scoping`.

**Fix:** After extracting the function entity, walk into its `statement_block` child to find nested declarations (passing updated scope).

---

## Bug 3: Abstract class methods not extracted

**Location:** `_walk()` at line 204

**Problem:** `abstract_class_declaration` is routed to `_extract_interface()`, which creates the class entity but does NOT walk the `class_body` for methods. Abstract classes can have concrete methods that should be extracted.

**Reproduction:**
```typescript
abstract class BaseService {
  abstract process(): void;
  log(msg: string) { output(msg); }
}
```
AST: `[("BaseService", "class")]` — `log` method missing. Regex: includes `BaseService.log`.

**Fix:** Route `abstract_class_declaration` to `_extract_class()` instead of `_extract_interface()`, or add class body walking to `_extract_interface()` for abstract classes.

---

## Bug 4: `this.method()` calls filtered as builtin

**Location:** `_walk_calls()` at lines 541-561

**Problem:** When a call like `this.baz()` is parsed, `_call_callee_name` correctly returns `"this.baz"`. But in `_walk_calls`, the receiver `"this"` is in `_COMBINED_BUILTINS`, so the call is silently dropped. The regex extractor extracts these as bare method names (e.g., `"baz"` or `"bar"`).

**Reproduction:**
```typescript
class Foo {
  bar() { return this.baz(); }
  baz() { return 42; }
}
```
AST `Foo.bar` calls: `[]`. Regex `Foo.bar` calls: `["bar"]` (from unqualified pattern).

**Fix:** In `_walk_calls`, when the receiver is `"this"`, resolve to `ClassName.method` using the current scope (like the Python extractor does for `self`), or at minimum emit the bare method name.

---

## Bug 5: Chained member expressions lose qualification

**Location:** `_call_callee_name()` at lines 573-599

**Problem:** For `service.api.fetchData()`, the outer member_expression's children are `[member_expression("service.api"), ".", property_identifier("fetchData")]`. The code looks for an `identifier` direct child as `obj_node`, but finds a `member_expression` instead — so `obj_node` stays `None` and only `"fetchData"` is returned. The regex extractor would return `"api.fetchData"`.

**Reproduction:**
```typescript
function process() { return service.api.fetchData(); }
```
AST calls: `["fetchData"]`. Regex calls: `["api.fetchData"]`.

**Fix:** When the first child of a member_expression is itself a member_expression, extract the innermost property_identifier as the "object" qualifier.

---

## Bug 6: Dead code — duplicate elif in `_extract_class`

**Location:** `_extract_class()` at lines 420-424

**Problem:**
```python
if child.type in ("method_definition", "public_field_definition"):
    self._extract_method(...)
elif child.type == "method_definition":  # <-- dead code, already matched above
    self._extract_method(...)
```
The `elif` branch is unreachable.

**Fix:** Remove the dead `elif` branch.

---

## Bug 7: `require()` imports not handled

**Location:** `_collect_imports()` at lines 110-135

**Problem:** The import collection only looks at `import_statement` nodes. CommonJS `require()` calls like `const fs = require('fs')` are parsed as `lexical_declaration > variable_declarator > call_expression`, not `import_statement`. The regex extractor has a `_REQUIRE` pattern that handles this.

**Reproduction:**
```typescript
const fs = require('fs');
const { readFile } = require('fs');
```
AST: 0 import entities. Regex: `[("fs", "import"), ("readFile", "import")]`.

**Fix:** Add a require detection pass that checks `lexical_declaration`/`variable_declaration` for `require()` call patterns, or handle it in `_extract_variable_declaration` before checking for arrow functions.
