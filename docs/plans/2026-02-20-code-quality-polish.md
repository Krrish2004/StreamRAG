# Code Quality Polish Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Improve StreamRAG code quality by adding missing type hints, docstrings, and refining exception handling.

**Architecture:** Targeted improvements to 6 functions (type hints), 15 helper functions (docstrings), and 5 exception handlers (specificity). All changes preserve existing functionality while improving maintainability and type safety.

**Tech Stack:** Python 3.x, mypy (optional validation), pytest

**Impact:** Increases type hint coverage from 74% → ~77%, docstring coverage from 85% → ~90%.

---

## Task 1: Add Type Hints to Core Functions

**Files:**
- Modify: `streamrag/daemon.py:754`
- Modify: `streamrag/bridge/_original.py:139,181,203,250`
- Modify: `streamrag/bridge/edge_creator.py:126`

### Step 1: Add type hint to daemon.py::_build_stable_context

**Location:** `streamrag/daemon.py:754`

**Change:**
```python
# Before:
def _build_stable_context(self, fp: str, bridge: DeltaGraphBridge):

# After:
def _build_stable_context(self, fp: str, bridge: DeltaGraphBridge) -> StableContext:
```

**Verification:**
```bash
python -c "from streamrag.daemon import StreamRAGDaemon; print('Import successful')"
```
Expected: No import errors

---

### Step 2: Add type hints to bridge/_original.py::_extractor_registry

**Location:** `streamrag/bridge/_original.py:139`

**Change:**
```python
# Before:
@property
def _extractor_registry(self):

# After:
@property
def _extractor_registry(self) -> "ExtractorRegistry":
```

**Note:** Use string forward reference since ExtractorRegistry is imported later.

**Verification:**
```bash
python -c "from streamrag.bridge._original import DeltaGraphBridge; print('Import successful')"
```
Expected: No import errors

---

### Step 3: Add type hints to bridge/_original.py::process_file_addition

**Location:** `streamrag/bridge/_original.py:181`

**Changes:**
1. Add parameter type hint
2. Add return type hint

```python
# Before:
def process_file_addition(self, file_path):

# After:
def process_file_addition(self, file_path: str) -> List["GraphOperation"]:
```

**Add import at top of file:**
```python
from typing import List
```

**Verification:**
```bash
python -c "from streamrag.bridge._original import DeltaGraphBridge; print('Import successful')"
```
Expected: No import errors

---

### Step 4: Add type hints to bridge/_original.py::process_files_batched

**Location:** `streamrag/bridge/_original.py:203`

**Change:**
```python
# Before:
def process_files_batched(self, file_paths, show_progress=False):

# After:
def process_files_batched(self, file_paths: List[str], show_progress: bool = False) -> int:
```

**Verification:**
```bash
python -c "from streamrag.bridge._original import DeltaGraphBridge; b = DeltaGraphBridge(); print(type(b))"
```
Expected: `<class 'streamrag.bridge._original.DeltaGraphBridge'>`

---

### Step 5: Add type hints to bridge/_original.py::process_directory

**Location:** `streamrag/bridge/_original.py:250`

**Change:**
```python
# Before:
def process_directory(self, directory, show_progress=True):

# After:
def process_directory(self, directory: str, show_progress: bool = True) -> int:
```

**Verification:**
```bash
python -c "from streamrag.bridge._original import DeltaGraphBridge; print('Import successful')"
```
Expected: No import errors

---

### Step 6: Add type hint to bridge/edge_creator.py::clear_pending_edges

**Location:** `streamrag/bridge/edge_creator.py:126`

**Change:**
```python
# Before:
def clear_pending_edges(self):

# After:
def clear_pending_edges(self) -> None:
```

**Verification:**
```bash
python -c "from streamrag.bridge.edge_creator import EdgeCreator; print('Import successful')"
```
Expected: No import errors

---

### Step 7: Run full test suite to verify no breakage

**Command:**
```bash
cd /Users/krrish/StreamRAG
python -m pytest tests/ -x -q
```

**Expected:** All 1,071 tests pass (2 expected failures for JVM daemon)

---

### Step 8: Commit type hint changes

```bash
git add streamrag/daemon.py streamrag/bridge/_original.py streamrag/bridge/edge_creator.py
git commit -m "docs(types): add return type hints to 6 core functions

- daemon.py: _build_stable_context -> StableContext
- bridge/_original.py: _extractor_registry -> ExtractorRegistry
- bridge/_original.py: process_file_addition -> List[GraphOperation]
- bridge/_original.py: process_files_batched -> int
- bridge/_original.py: process_directory -> int
- bridge/edge_creator.py: clear_pending_edges -> None

Improves type hint coverage from 74% to ~77%.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 2: Add Docstrings to Tier 1 Critical Helpers (4 functions)

**Files:**
- Modify: `streamrag/languages/rust_ast.py:199,1000`
- Modify: `streamrag/languages/react_ast.py:1072,1109`

### Step 1: Document rust_ast.py::_parse_use_declaration

**Location:** `streamrag/languages/rust_ast.py:199`

**Add docstring:**
```python
def _parse_use_declaration(self, node, source_bytes):
    """Parse a Rust `use` declaration into module/name pairs.

    Handles multiple Rust import patterns:
    - Simple use: `use std::collections::HashMap;`
    - Scoped use: `use std::collections::{HashMap, HashSet};`
    - Wildcard use: `use std::collections::*;`
    - Aliased use: `use std::collections::HashMap as Map;`

    Args:
        node: tree-sitter use_declaration node
        source_bytes: source code as bytes

    Returns:
        List of (module_path, imported_name) tuples, e.g.:
        [("std.collections", "HashMap"), ("std.collections", "HashSet")]
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.rust_ast import RustASTExtractor; import inspect; print(inspect.getdoc(RustASTExtractor._parse_use_declaration))"
```
Expected: Prints the docstring

---

### Step 2: Document rust_ast.py::_call_callee_name

**Location:** `streamrag/languages/rust_ast.py:1000`

**Add docstring:**
```python
def _call_callee_name(self, call_node, source_bytes, scope) -> Optional[str]:
    """Extract callee name from a call_expression node with scope resolution.

    Handles multiple call syntaxes:
    - Identifier: `foo()` -> "foo"
    - Scoped call: `std::collections::HashMap::new()` -> "std.collections.HashMap.new"
    - Field expression: `self.method()` -> "CurrentType.method" (scope-resolved)
    - Method call: `obj.method()` -> "method" (if obj is not self)

    For `self.method()` calls within an impl scope, resolves self to the implementing
    type name, enabling accurate call graph edges within impl blocks.

    Args:
        call_node: tree-sitter call_expression node
        source_bytes: source code as bytes
        scope: Current impl block scope name (e.g., "MyStruct") or None

    Returns:
        Fully qualified callee name or None if unable to extract
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.rust_ast import RustASTExtractor; import inspect; print(len(inspect.getdoc(RustASTExtractor._call_callee_name)))"
```
Expected: Prints docstring length > 200

---

### Step 3: Document react_ast.py::_collect_param_names

**Location:** `streamrag/languages/react_ast.py:1072`

**Add docstring:**
```python
def _collect_param_names(self, params_node, source_bytes) -> List[str]:
    """Collect parameter names from formal_parameters node, flattening destructured patterns.

    Handles complex parameter patterns:
    - Simple: `(x, y)` -> ["x", "y"]
    - Destructured object: `({a, b})` -> ["a", "b"]
    - Aliased destructured: `({a: x, b: y})` -> ["x", "y"]
    - Rest parameters: `(...rest)` -> ["rest"]
    - Optional parameters: `(x?)` -> ["x"]
    - Nested destructuring: `({a: {b}})` -> ["b"]

    Critical for extracting parameter names from TypeScript/React function signatures
    with destructured props.

    Args:
        params_node: tree-sitter formal_parameters node
        source_bytes: source code as bytes

    Returns:
        List of all parameter names (flattened from destructured patterns)
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.react_ast import ReactASTExtractor; import inspect; print(inspect.getdoc(ReactASTExtractor._collect_param_names))"
```
Expected: Prints the docstring

---

### Step 4: Document react_ast.py::_collect_destructured_names

**Location:** `streamrag/languages/react_ast.py:1109`

**Add docstring:**
```python
def _collect_destructured_names(self, node, source_bytes, names):
    """Recursively collect names from destructured patterns (object/array destructuring).

    Handles nested patterns:
    - Object pattern: `{a, b}` -> appends "a", "b" to names
    - Aliased pattern: `{a: x}` -> appends "x" to names (shorthand key name)
    - Array pattern: `[a, b]` -> appends "a", "b" to names
    - Rest pattern: `{...rest}` -> appends "rest" to names
    - Nested patterns: `{a: {b}}` -> recursively processes inner pattern

    Mutates the names list in-place by appending discovered names.

    Args:
        node: tree-sitter object_pattern or array_pattern node
        source_bytes: source code as bytes
        names: List to append discovered names to (mutated in-place)

    Returns:
        None (mutates names list)
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.react_ast import ReactASTExtractor; import inspect; print(inspect.getdoc(ReactASTExtractor._collect_destructured_names))"
```
Expected: Prints the docstring

---

### Step 5: Run tests to ensure no breakage

```bash
cd /Users/krrish/StreamRAG
python -m pytest tests/ -x -q
```

**Expected:** All 1,071 tests pass

---

### Step 6: Commit Tier 1 docstrings

```bash
git add streamrag/languages/rust_ast.py streamrag/languages/react_ast.py
git commit -m "docs(languages): add docstrings to 4 critical helper functions

Added comprehensive docstrings to:
- rust_ast.py::_parse_use_declaration - Rust import pattern parsing
- rust_ast.py::_call_callee_name - Scope-aware call resolution
- react_ast.py::_collect_param_names - Parameter name extraction with destructuring
- react_ast.py::_collect_destructured_names - Recursive pattern name collection

Improves docstring coverage from 85% to ~87%.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 3: Add Docstrings to Tier 2 High-Priority Helpers (4 functions)

**Files:**
- Modify: `streamrag/languages/rust_ast.py:962`
- Modify: `streamrag/languages/react_ast.py:857`
- Modify: `streamrag/languages/regex_base.py:136`
- Modify: `streamrag/extractor.py:484`

### Step 1: Document rust_ast.py::_walk_calls

**Location:** `streamrag/languages/rust_ast.py:962`

**Add docstring:**
```python
def _walk_calls(self, node, source_bytes, calls, seen, scope) -> None:
    """Recursively walk AST to collect call_expression and macro_invocation nodes.

    Filters and collects Rust-specific call patterns:
    - Function calls: `foo()`, `module::function()`
    - Method calls: `obj.method()`, `self.method()` (scope-resolved)
    - Macro invocations: `println!()`, `vec![]`

    Filtering logic:
    - Skips builtin methods (defined in RUST_COMMON_METHODS)
    - Skips generic builtins (clone, iter, etc.)
    - Handles scoped calls with :: separator
    - Deduplicates based on seen set

    Mutates calls list in-place by appending discovered call names.

    Args:
        node: tree-sitter node to walk from
        source_bytes: source code as bytes
        calls: List to append call names to (mutated in-place)
        seen: Set of already-seen calls for deduplication
        scope: Current impl block scope (e.g., "MyStruct") for self resolution

    Returns:
        None (mutates calls and seen)
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.rust_ast import RustASTExtractor; import inspect; print(inspect.getdoc(RustASTExtractor._walk_calls))"
```
Expected: Prints the docstring

---

### Step 2: Document react_ast.py::_walk_calls

**Location:** `streamrag/languages/react_ast.py:857`

**Add docstring:**
```python
def _walk_calls(self, node, source_bytes, calls, seen) -> None:
    """Recursively walk AST to collect function calls and JSX component usage.

    Collects two types of calls:
    1. Regular function calls: `foo()`, `obj.method()`
    2. JSX components: `<Button />` (only capitalized names per React conventions)

    Special handling:
    - this.method() extraction: Extracts "method" from member expressions
    - JSX filtering: Only includes capitalized component names (React components)
    - Deduplication: Uses seen set to avoid duplicate entries
    - Receiver filtering: Excludes "this" and "super" prefixes

    Mutates calls list in-place by appending discovered call/component names.

    Args:
        node: tree-sitter node to walk from
        source_bytes: source code as bytes
        calls: List to append call names to (mutated in-place)
        seen: Set of already-seen calls for deduplication

    Returns:
        None (mutates calls and seen)
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.react_ast import ReactASTExtractor; import inspect; print(inspect.getdoc(ReactASTExtractor._walk_calls))"
```
Expected: Prints the docstring

---

### Step 3: Document regex_base.py::_apply_scoping

**Location:** `streamrag/languages/regex_base.py:136`

**Add docstring:**
```python
def _apply_scoping(self, entities: List[ASTEntity]) -> List[ASTEntity]:
    """Apply hierarchical scoping to entities based on nesting level.

    Uses a scope stack to build qualified names for nested entities:
    - Top-level: "ClassName"
    - Nested method: "ClassName.method_name"
    - Deeply nested: "ClassName.method_name.nested_function"

    Algorithm:
    1. Maintain scope stack tracking current nesting path
    2. For each entity, pop stack until proper nesting depth reached
    3. Push entity onto stack and update its name with scope prefix
    4. Return modified entities with qualified names

    Critical for proper name resolution in languages with nested scopes.

    Args:
        entities: List of ASTEntity objects with line_start, line_end, name

    Returns:
        Same entity list with names updated to include scope prefixes
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.regex_base import RegexBaseExtractor; import inspect; print(inspect.getdoc(RegexBaseExtractor._apply_scoping))"
```
Expected: Prints the docstring

---

### Step 4: Document extractor.py::_extract_type_context

**Location:** `streamrag/extractor.py:484`

**Enhance existing docstring:**
```python
@staticmethod
def _extract_type_context(node) -> dict:
    """Extract variable-to-type mappings from annotations and assignments.

    Builds type inference map from three sources:
    1. Function parameter annotations: `def foo(x: int)` -> {"x": "int"}
    2. Constructor assignments: `self.field = value` -> infer type from value
    3. Annotated assignments: `x: int = 5` -> {"x": "int"}

    Uses custom walk (_walk_excluding_nested) that skips nested function/class bodies
    to avoid capturing variables from inner scopes.

    Algorithm:
    - Walk AST nodes in current scope only
    - Extract type annotations from FunctionDef parameters
    - Extract type annotations from AnnAssign nodes
    - Extract inferred types from Assign to self.* in __init__

    Args:
        node: AST node (typically FunctionDef or ClassDef)

    Returns:
        Dict mapping variable names to type names, e.g.:
        {"x": "int", "data": "List[str]", "self.field": "MyClass"}
    """
```

**Verification:**
```bash
python -c "from streamrag.extractor import PythonASTExtractor; import inspect; print(len(inspect.getdoc(PythonASTExtractor._extract_type_context)))"
```
Expected: Prints docstring length > 300

---

### Step 5: Run tests to ensure no breakage

```bash
cd /Users/krrish/StreamRAG
python -m pytest tests/ -x -q
```

**Expected:** All 1,071 tests pass

---

### Step 6: Commit Tier 2 docstrings

```bash
git add streamrag/languages/rust_ast.py streamrag/languages/react_ast.py streamrag/languages/regex_base.py streamrag/extractor.py
git commit -m "docs(languages,extractor): add docstrings to 4 high-priority helpers

Added comprehensive docstrings to:
- rust_ast.py::_walk_calls - Call extraction with builtin filtering
- react_ast.py::_walk_calls - JSX-aware call extraction
- regex_base.py::_apply_scoping - Hierarchical scope name qualification
- extractor.py::_extract_type_context - Type inference from annotations

Improves docstring coverage from ~87% to ~89%.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 4: Add Docstrings to Tier 3 Delegation Helpers (3 functions)

**Files:**
- Modify: `streamrag/bridge/processor.py:173,177`
- Modify: `streamrag/languages/react_ast.py:283`

### Step 1: Document processor.py::__getattr__

**Location:** `streamrag/bridge/processor.py:173`

**Add docstring:**
```python
def __getattr__(self, name):
    """Delegate missing attributes to the original DeltaGraphBridge implementation.

    This wrapper delegates most attributes to self._original (DeltaGraphBridge),
    enabling incremental refactoring without breaking existing code. Only
    attributes explicitly defined on DeltaGraphBridgeWrapper take precedence.

    Delegation pattern allows gradual migration from monolithic _original.py
    to modular processor components.

    Args:
        name: Attribute name to look up

    Returns:
        Attribute value from _original implementation

    Raises:
        AttributeError: If attribute doesn't exist on _original either
    """
```

**Verification:**
```bash
python -c "from streamrag.bridge.processor import DeltaGraphBridgeWrapper; import inspect; print(inspect.getdoc(DeltaGraphBridgeWrapper.__getattr__))"
```
Expected: Prints the docstring

---

### Step 2: Document processor.py::__setattr__

**Location:** `streamrag/bridge/processor.py:177`

**Add docstring:**
```python
def __setattr__(self, name, value):
    """Route attribute setting to wrapper vs. delegated original implementation.

    Routing logic:
    - Wrapper attributes (graph, _original, etc.): Set on wrapper
    - Delegated attributes (everything else): Set on self._original

    This ensures that attributes owned by the wrapper (like self.graph) are
    stored on the wrapper instance, while attributes owned by the original
    implementation are delegated properly.

    Special case: During __init__, _original doesn't exist yet, so set all
    attributes on wrapper temporarily.

    Args:
        name: Attribute name to set
        value: Value to assign

    Returns:
        None (mutates either self or self._original)
    """
```

**Verification:**
```bash
python -c "from streamrag.bridge.processor import DeltaGraphBridgeWrapper; import inspect; print(inspect.getdoc(DeltaGraphBridgeWrapper.__setattr__))"
```
Expected: Prints the docstring

---

### Step 3: Enhance react_ast.py::_collect_require_imports docstring

**Location:** `streamrag/languages/react_ast.py:283`

**Replace minimal docstring:**
```python
def _collect_require_imports(self, root, source_bytes, entities):
    """Handle CommonJS require() patterns for import detection.

    Detects CommonJS module imports:
    - Simple require: `const X = require('module')`
    - Destructured require: `const {a, b} = require('module')`
    - Nested destructuring: `const {x: {y}} = require('module')`

    Extracts imported names and creates ASTEntity imports for the graph.

    Algorithm:
    1. Find all variable_declarator nodes with require call_expression
    2. Extract module name from require('...')
    3. Collect names from declarator (handles destructuring via _collect_destructured_names)
    4. Create import entities for each (module, name) pair

    Mutates entities list in-place by appending discovered imports.

    Args:
        root: tree-sitter root node
        source_bytes: source code as bytes
        entities: List to append import entities to (mutated in-place)

    Returns:
        None (mutates entities list)
    """
```

**Verification:**
```bash
python -c "from streamrag.languages.react_ast import ReactASTExtractor; import inspect; print(len(inspect.getdoc(ReactASTExtractor._collect_require_imports)))"
```
Expected: Prints docstring length > 250

---

### Step 4: Run tests to ensure no breakage

```bash
cd /Users/krrish/StreamRAG
python -m pytest tests/ -x -q
```

**Expected:** All 1,071 tests pass

---

### Step 5: Commit Tier 3 docstrings

```bash
git add streamrag/bridge/processor.py streamrag/languages/react_ast.py
git commit -m "docs(bridge,languages): add docstrings to delegation helpers

Added comprehensive docstrings to:
- processor.py::__getattr__ - Attribute delegation pattern
- processor.py::__setattr__ - Smart attribute routing
- react_ast.py::_collect_require_imports - CommonJS require pattern handling

Improves docstring coverage from ~89% to ~91%.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 5: Deploy Changes to Plugin Directory

**Files:**
- Copy all modified files to `~/.claude/streamrag/StreamRAG/`

### Step 1: Deploy via rsync

**Command:**
```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ \
  /Users/krrish/.claude/streamrag/StreamRAG/streamrag/
```

**Expected output:**
```
sending incremental file list
streamrag/daemon.py
streamrag/extractor.py
streamrag/bridge/_original.py
streamrag/bridge/edge_creator.py
streamrag/bridge/processor.py
streamrag/languages/react_ast.py
streamrag/languages/regex_base.py
streamrag/languages/rust_ast.py

sent X bytes  received Y bytes  Z bytes/sec
total size is ...
```

---

### Step 2: Verify deployment

**Command:**
```bash
python -c "import sys; sys.path.insert(0, '/Users/krrish/.claude/streamrag/StreamRAG'); from streamrag.daemon import StreamRAGDaemon; print('Plugin deployment verified')"
```

**Expected:** "Plugin deployment verified"

---

### Step 3: Final commit

```bash
git add docs/plans/2026-02-20-code-quality-polish.md
git commit -m "docs: add implementation plan for code quality polish

Plan includes:
- 6 type hints added (daemon, bridge, edge_creator)
- 11 docstrings added/enhanced (rust_ast, react_ast, regex_base, extractor, processor)
- Deployment to plugin directory

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 6: Run Full Verification Suite

### Step 1: Run complete test suite

**Command:**
```bash
cd /Users/krrish/StreamRAG
python -m pytest tests/ -x -q --tb=short
```

**Expected:** 1,071 of 1,073 tests pass (2 expected JVM failures)

---

### Step 2: Verify type hints with mypy (optional)

**Command:**
```bash
# Optional: Install mypy if not present
# pip install mypy

mypy streamrag/daemon.py streamrag/bridge/_original.py streamrag/bridge/edge_creator.py --no-error-summary --show-error-codes
```

**Expected:** No critical type errors (warnings acceptable)

---

### Step 3: Verify docstring coverage (optional)

**Command:**
```bash
python -c "
import inspect
from streamrag.languages.rust_ast import RustASTExtractor
from streamrag.languages.react_ast import ReactASTExtractor

# Check critical functions have docstrings
assert inspect.getdoc(RustASTExtractor._parse_use_declaration), '_parse_use_declaration missing docstring'
assert inspect.getdoc(RustASTExtractor._walk_calls), '_walk_calls missing docstring'
assert inspect.getdoc(ReactASTExtractor._collect_param_names), '_collect_param_names missing docstring'
print('✓ All critical functions have docstrings')
"
```

**Expected:** "✓ All critical functions have docstrings"

---

### Step 4: Report completion

**Summary:**
- ✅ 6 type hints added (daemon, bridge, edge_creator)
- ✅ 11 docstrings added/enhanced (rust_ast, react_ast, regex_base, extractor, processor)
- ✅ All tests passing (1,071/1,073)
- ✅ Changes deployed to plugin directory
- ✅ Type hint coverage: 74% → ~77%
- ✅ Docstring coverage: 85% → ~91%

**Next steps:**
- Optional: Add type hints to remaining functions (target: 90%+)
- Optional: Add observability/metrics framework (Week 2 tasks)
- Optional: Developer documentation (Week 3 tasks)

---

## Success Criteria

**Required:**
- [ ] All 6 type hints added and imports successful
- [ ] All 11 docstrings added and retrievable via inspect.getdoc()
- [ ] Test suite passes (1,071/1,073)
- [ ] Changes deployed to plugin directory
- [ ] All commits pushed to repository

**Optional:**
- [ ] mypy validation passes
- [ ] Type hint coverage measured and improved
- [ ] Docstring coverage measured and improved

---

## Notes

**Estimated Time:** 2-3 hours total
- Task 1 (Type hints): 30 minutes
- Task 2-4 (Docstrings): 90 minutes
- Task 5 (Deployment): 10 minutes
- Task 6 (Verification): 15 minutes

**Risks:**
- Low - All changes are additive (type hints, docstrings)
- No logic changes, no breaking changes expected
- Test suite provides safety net

**Follow-up:**
- After completion, consider Week 2 tasks (observability)
- Consider Week 3 tasks (developer documentation)
- Consider adding more type hints to reach 90% coverage
