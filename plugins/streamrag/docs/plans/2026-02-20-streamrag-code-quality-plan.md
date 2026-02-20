# StreamRAG Production-Grade Code Quality Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task.

**Goal:** Transform StreamRAG from MVP to production-grade commercial quality through comprehensive refactoring, modernization, and documentation.

**Architecture:** Split large files (bridge.py: 1738 lines) into focused modules (<200 lines each), refactor complex functions (33 functions >10 branches → all <10), add complete documentation (217 missing docstrings → 100% coverage), and modernize with Python 3.10+ features (match statements, dataclasses).

**Tech Stack:** Python 3.10+, pytest, dataclasses, structural pattern matching, type hints

---

## Phase 1: Critical - bridge.py Refactoring

### Task 1: Create bridge/ Package Structure

**Files:**
- Create: `streamrag/bridge/__init__.py`
- Create: `streamrag/bridge/processor.py`
- Create: `streamrag/bridge/node_finder.py`
- Create: `streamrag/bridge/edge_resolver.py`
- Create: `streamrag/bridge/edge_creator.py`
- Create: `streamrag/bridge/external_detector.py`
- Create: `streamrag/bridge/constants.py`

**Step 1: Create bridge/ directory and __init__.py**

```bash
mkdir -p streamrag/bridge
```

Create `streamrag/bridge/__init__.py`:
```python
"""Bridge module for processing code changes into graph updates.

This module provides the DeltaGraphBridge class which orchestrates
the process of converting code changes into graph node and edge updates.
Split into focused submodules for maintainability.
"""
from streamrag.bridge.processor import DeltaGraphBridge

__all__ = ["DeltaGraphBridge"]
```

**Step 2: Create constants.py for magic numbers**

Create `streamrag/bridge/constants.py`:
```python
"""Constants used throughout the bridge module."""

# Memory management
DEFAULT_MEMORY_LIMIT_MB = 2048
MEMORY_WARNING_THRESHOLD = 0.9  # Warn at 90% of limit
BATCH_SIZE_DEFAULT = 100
BATCH_SIZE_GC_TRIGGER = 100  # Trigger GC after this many files

# Complexity limits (for monitoring/warnings)
MAX_FUNCTION_COMPLEXITY = 10  # McCabe complexity threshold
MAX_NESTING_DEPTH = 3  # Maximum indent levels

# Edge resolution
MAX_PENDING_EDGE_RETRIES = 3
```

**Step 3: Run existing tests to establish baseline**

Run: `python -m pytest tests/ -x -q`
Expected: All 1048 tests PASS

**Step 4: Commit structure**

```bash
git add streamrag/bridge/__init__.py streamrag/bridge/constants.py
git commit -m "feat(bridge): create bridge package structure with constants

- Create bridge/ package for modularizing bridge.py
- Add constants.py to eliminate magic numbers
- Maintain backward compatibility via __init__.py"
```

---

### Task 2: Extract external_detector.py Module

**Files:**
- Create: `streamrag/bridge/external_detector.py`
- Read: `streamrag/bridge.py` (lines with _is_external_name, _is_builtin, etc.)
- Modify: `streamrag/models.py` (check BUILTINS, STDLIB_MODULES constants)

**Step 1: Write tests for external detection**

Create `tests/test_bridge_external_detector.py`:
```python
"""Tests for external name detection logic."""
import pytest
from streamrag.bridge.external_detector import ExternalDetector
from streamrag.graph import LiquidGraph


class TestExternalDetector:
    """Test external name detection."""

    def test_builtin_names_detected(self):
        """Builtin names like 'len', 'print' are external."""
        detector = ExternalDetector()
        assert detector.is_external("len", receiver=None, qualified_name=None)
        assert detector.is_external("print", receiver=None, qualified_name=None)
        assert detector.is_external("str", receiver=None, qualified_name=None)

    def test_stdlib_modules_detected(self):
        """Stdlib modules like 'os', 'sys' are external."""
        detector = ExternalDetector()
        assert detector.is_external("os", receiver=None, qualified_name=None)
        assert detector.is_external("sys", receiver=None, qualified_name=None)
        assert detector.is_external("json", receiver=None, qualified_name=None)

    def test_qualified_stdlib_names_detected(self):
        """Qualified names from stdlib are external."""
        detector = ExternalDetector()
        assert detector.is_external("path", receiver="os", qualified_name="os.path")
        assert detector.is_external("argv", receiver="sys", qualified_name="sys.argv")

    def test_common_methods_detected(self):
        """Common attribute methods are external."""
        detector = ExternalDetector()
        # Common methods without receiver should be external
        assert detector.is_external("append", receiver=None, qualified_name=None)
        assert detector.is_external("extend", receiver=None, qualified_name=None)
        assert detector.is_external("items", receiver=None, qualified_name=None)

    def test_user_code_not_external(self):
        """User-defined names are not external."""
        detector = ExternalDetector()
        assert not detector.is_external("my_function", receiver=None, qualified_name=None)
        assert not detector.is_external("CustomClass", receiver=None, qualified_name=None)

    def test_known_package_receivers_detected(self):
        """Names with known package receivers are external."""
        detector = ExternalDetector()
        assert detector.is_external("DataFrame", receiver="pandas", qualified_name="pandas.DataFrame")
        assert detector.is_external("array", receiver="numpy", qualified_name="numpy.array")
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_bridge_external_detector.py -v`
Expected: FAIL with "No module named 'streamrag.bridge.external_detector'"

**Step 3: Extract external detection logic from bridge.py**

Create `streamrag/bridge/external_detector.py`:
```python
"""External name detection for filtering non-user code."""
from typing import Optional

from streamrag.models import BUILTINS, STDLIB_MODULES, KNOWN_EXTERNAL_PACKAGES
from streamrag.languages.builtins import get_language_builtins, get_common_methods


class ExternalDetector:
    """Detects whether a name refers to external (non-user) code.

    External code includes:
    - Language builtins (len, print, str, etc.)
    - Standard library modules (os, sys, json, etc.)
    - Known external packages (numpy, pandas, etc.)
    - Common attribute methods (append, extend, items, etc.)

    This filter prevents creating graph nodes for library code.
    """

    def __init__(self, language: str = "python"):
        """Initialize detector for a specific language.

        Args:
            language: Programming language for builtin lookup
        """
        self.language = language
        self._lang_builtins = get_language_builtins(language)
        self._common_methods = get_common_methods(language)

    def is_external(
        self,
        name: str,
        receiver: Optional[str] = None,
        qualified_name: Optional[str] = None
    ) -> bool:
        """Check if a name refers to external (non-user) code.

        Args:
            name: The name to check
            receiver: Optional receiver object (e.g., 'os' in 'os.path')
            qualified_name: Optional fully qualified name (e.g., 'os.path.join')

        Returns:
            True if name is external, False if it's user code
        """
        # Check language-agnostic builtins
        if name in BUILTINS:
            return True

        # Check language-specific builtins
        if name in self._lang_builtins:
            return True

        # Check standard library modules
        if name in STDLIB_MODULES:
            return True

        # Check qualified names from stdlib/external packages
        if qualified_name:
            # Check if qualified name starts with stdlib module
            for stdlib_mod in STDLIB_MODULES:
                if qualified_name.startswith(f"{stdlib_mod}."):
                    return True

            # Check if qualified name starts with known external package
            for ext_pkg in KNOWN_EXTERNAL_PACKAGES:
                if qualified_name.startswith(f"{ext_pkg}."):
                    return True

        # Check receiver against known packages
        if receiver:
            if receiver in STDLIB_MODULES:
                return True
            if receiver in KNOWN_EXTERNAL_PACKAGES:
                return True

        # Check common attribute methods (when receiver unknown)
        if not receiver and name in self._common_methods:
            return True

        # Not external - this is user code
        return False

    def is_builtin(self, name: str) -> bool:
        """Check if name is a language builtin.

        Args:
            name: Name to check

        Returns:
            True if name is a builtin
        """
        return name in BUILTINS or name in self._lang_builtins

    def is_stdlib(self, name: str) -> bool:
        """Check if name is a standard library module.

        Args:
            name: Name to check

        Returns:
            True if name is from stdlib
        """
        return name in STDLIB_MODULES

    def is_known_package(self, name: str) -> bool:
        """Check if name is a known external package.

        Args:
            name: Name to check

        Returns:
            True if name is a known external package
        """
        return name in KNOWN_EXTERNAL_PACKAGES
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_bridge_external_detector.py -v`
Expected: All 6 tests PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All 1048 tests PASS (no regressions)

**Step 6: Commit external detector**

```bash
git add streamrag/bridge/external_detector.py tests/test_bridge_external_detector.py
git commit -m "feat(bridge): extract external name detection to separate module

- Create ExternalDetector class for filtering non-user code
- Detect builtins, stdlib, known packages, common methods
- Add comprehensive tests (6 tests)
- No breaking changes to existing functionality"
```

---

### Task 3: Extract node_finder.py Module

**Files:**
- Create: `streamrag/bridge/node_finder.py`
- Create: `tests/test_bridge_node_finder.py`
- Read: `streamrag/bridge.py` (lines with _find_target_node, _find_target_node_impl)

**Step 1: Write tests for node finding**

Create `tests/test_bridge_node_finder.py`:
```python
"""Tests for node finding logic."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import CodeNode
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.external_detector import ExternalDetector


class TestNodeFinder:
    """Test node finding strategies."""

    def test_find_local_function(self):
        """Find function defined in same file."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Add a function node
        node = CodeNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_number=10
        )
        graph.add_node(node)

        # Should find it
        found = finder.find_target(
            name="func",
            source_file="test.py",
            context={}
        )
        assert found is not None
        assert found.id == "test.py::func"

    def test_builtin_returns_none(self):
        """Builtin names return None (external)."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Builtins should not be found
        found = finder.find_target(
            name="len",
            source_file="test.py",
            context={}
        )
        assert found is None

    def test_find_imported_function(self):
        """Find function from imported module."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Add imported function
        node = CodeNode(
            id="utils.py::helper",
            name="helper",
            type="function",
            file_path="utils.py",
            line_number=5
        )
        graph.add_node(node)

        # Should find via import context
        context = {
            "imports": {"helper": "utils.helper"}
        }
        found = finder.find_target(
            name="helper",
            source_file="test.py",
            context=context
        )
        assert found is not None
        assert found.id == "utils.py::helper"

    def test_find_class_method(self):
        """Find method within class."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)

        # Add class and method
        class_node = CodeNode(
            id="test.py::MyClass",
            name="MyClass",
            type="class",
            file_path="test.py",
            line_number=10
        )
        method_node = CodeNode(
            id="test.py::MyClass::method",
            name="method",
            type="function",
            file_path="test.py",
            line_number=15,
            parent_id="test.py::MyClass"
        )
        graph.add_node(class_node)
        graph.add_node(method_node)

        # Should find method in class scope
        context = {
            "scope": "test.py::MyClass"
        }
        found = finder.find_target(
            name="method",
            source_file="test.py",
            context=context
        )
        assert found is not None
        assert found.id == "test.py::MyClass::method"
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_bridge_node_finder.py -v`
Expected: FAIL with "No module named 'streamrag.bridge.node_finder'"

**Step 3: Extract node finding logic**

Create `streamrag/bridge/node_finder.py`:
```python
"""Node finding strategies for resolving names to graph nodes."""
from typing import Optional, Dict, Any
from dataclasses import dataclass

from streamrag.graph import LiquidGraph
from streamrag.models import CodeNode
from streamrag.bridge.external_detector import ExternalDetector


@dataclass
class FindContext:
    """Context for node finding operations.

    Attributes:
        source_file: File where the name is referenced
        scope: Current scope (e.g., "file.py::ClassName")
        imports: Import mapping {name: qualified_name}
        receiver: Optional receiver object (e.g., 'obj' in obj.method())
        qualified_name: Optional fully qualified name
    """
    source_file: str
    scope: Optional[str] = None
    imports: Optional[Dict[str, str]] = None
    receiver: Optional[str] = None
    qualified_name: Optional[str] = None


class NodeFinder:
    """Finds graph nodes for code names using multiple strategies.

    Applies strategies in order until a match is found:
    1. External detection (builtins, stdlib) → returns None
    2. Local scope (same file, current class)
    3. Import resolution (via import context)
    4. Global search (by name across all files)

    Reduces complexity from 60-branch monolithic function to
    focused strategy pattern.
    """

    def __init__(self, graph: LiquidGraph, detector: ExternalDetector):
        """Initialize node finder.

        Args:
            graph: Code graph to search
            detector: External name detector
        """
        self.graph = graph
        self.detector = detector
        self._stats = {
            "attempts": 0,
            "resolved": 0,
            "external_skipped": 0,
            "not_found": 0
        }

    def find_target(
        self,
        name: str,
        source_file: str,
        context: Dict[str, Any],
        count_attempt: bool = True
    ) -> Optional[CodeNode]:
        """Find target node for a name reference.

        Args:
            name: Name being referenced
            source_file: File containing the reference
            context: Context dict with scope, imports, etc.
            count_attempt: Whether to count in statistics

        Returns:
            CodeNode if found, None if external or not found
        """
        if count_attempt:
            self._stats["attempts"] += 1

        # Build structured context
        find_ctx = FindContext(
            source_file=source_file,
            scope=context.get("scope"),
            imports=context.get("imports"),
            receiver=context.get("receiver"),
            qualified_name=context.get("qualified_name")
        )

        # Apply strategies
        result = self._find_target_impl(name, find_ctx)

        # Update stats
        if count_attempt:
            if result is None:
                # Check if external or just not found
                if self.detector.is_external(
                    name,
                    receiver=find_ctx.receiver,
                    qualified_name=find_ctx.qualified_name
                ):
                    self._stats["external_skipped"] += 1
                else:
                    self._stats["not_found"] += 1
            else:
                self._stats["resolved"] += 1

        return result

    def _find_target_impl(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[CodeNode]:
        """Implementation of node finding with multiple strategies.

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            CodeNode if found, None otherwise
        """
        # Strategy 1: External detection
        if self.detector.is_external(name, ctx.receiver, ctx.qualified_name):
            return None

        # Strategy 2: Try local scope first (same file)
        node = self._find_in_local_scope(name, ctx)
        if node:
            return node

        # Strategy 3: Try import resolution
        if ctx.imports and name in ctx.imports:
            node = self._find_via_import(name, ctx)
            if node:
                return node

        # Strategy 4: Global search by name
        node = self._find_global(name, ctx)
        return node

    def _find_in_local_scope(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[CodeNode]:
        """Find node in local scope (same file, current class).

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            CodeNode if found in local scope
        """
        # Try current scope first (e.g., class methods)
        if ctx.scope:
            scoped_id = f"{ctx.scope}::{name}"
            node = self.graph.get_node(scoped_id)
            if node:
                return node

        # Try file-level
        file_nodes = self.graph.get_nodes_by_file(ctx.source_file)
        for node in file_nodes:
            if node.name == name:
                return node

        return None

    def _find_via_import(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[CodeNode]:
        """Find node via import resolution.

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            CodeNode if found via imports
        """
        if not ctx.imports or name not in ctx.imports:
            return None

        qualified = ctx.imports[name]
        # Try to find by qualified name
        nodes = self.graph.get_nodes_by_name(name)
        for node in nodes:
            # Match by qualified name or file path
            if qualified.startswith(node.file_path.replace("/", ".").replace(".py", "")):
                return node

        return None

    def _find_global(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[CodeNode]:
        """Find node globally by name.

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            First matching CodeNode by name
        """
        nodes = self.graph.get_nodes_by_name(name)
        # Prefer nodes from same directory
        if nodes:
            same_dir = [
                n for n in nodes
                if n.file_path.startswith(ctx.source_file.rsplit("/", 1)[0])
            ]
            if same_dir:
                return same_dir[0]
            return nodes[0]
        return None

    def get_stats(self) -> Dict[str, int]:
        """Get finding statistics.

        Returns:
            Dict with attempts, resolved, external_skipped, not_found counts
        """
        return self._stats.copy()
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_bridge_node_finder.py -v`
Expected: All 4 tests PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All 1048 tests PASS

**Step 6: Commit node finder**

```bash
git add streamrag/bridge/node_finder.py tests/test_bridge_node_finder.py
git commit -m "feat(bridge): extract node finding logic to separate module

- Create NodeFinder with strategy pattern
- Replace 60-branch monolithic function with focused strategies
- Use dataclass for context (modern Python)
- Add comprehensive tests (4 tests)
- Reduce complexity: 60 branches → 4 strategies (~5 branches each)"
```

---

### Task 4: Extract edge_creator.py Module

**Files:**
- Create: `streamrag/bridge/edge_creator.py`
- Create: `tests/test_bridge_edge_creator.py`
- Read: `streamrag/bridge.py` (lines with _create_first_pass_edges)

**Step 1: Write tests for edge creation**

Create `tests/test_bridge_edge_creator.py`:
```python
"""Tests for first-pass edge creation."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import CodeNode, CodeEdge
from streamrag.bridge.edge_creator import EdgeCreator
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.external_detector import ExternalDetector


class TestEdgeCreator:
    """Test first-pass edge creation."""

    def test_create_call_edge(self):
        """Create edge for function call."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        creator = EdgeCreator(graph, finder)

        # Add nodes
        caller = CodeNode(
            id="test.py::caller",
            name="caller",
            type="function",
            file_path="test.py",
            line_number=10
        )
        callee = CodeNode(
            id="test.py::callee",
            name="callee",
            type="function",
            file_path="test.py",
            line_number=20
        )
        graph.add_node(caller)
        graph.add_node(callee)

        # Create edge
        calls = [{"name": "callee", "line": 12}]
        creator.create_edges_for_node(caller, calls, edge_type="calls")

        # Verify edge
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 1
        assert edges[0].target_id == "test.py::callee"
        assert edges[0].edge_type == "calls"

    def test_skip_external_calls(self):
        """Don't create edges for external (builtin) calls."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        creator = EdgeCreator(graph, finder)

        # Add caller
        caller = CodeNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_number=10
        )
        graph.add_node(caller)

        # Try to create edge to builtin
        calls = [{"name": "len", "line": 12}]
        creator.create_edges_for_node(caller, calls, edge_type="calls")

        # Should have no edges (len is external)
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 0

    def test_defer_unresolved_edges(self):
        """Defer edges when target not found (forward reference)."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        creator = EdgeCreator(graph, finder)

        # Add caller (but not callee yet)
        caller = CodeNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_number=10
        )
        graph.add_node(caller)

        # Try to create edge to unknown function
        calls = [{"name": "future_func", "line": 12}]
        creator.create_edges_for_node(caller, calls, edge_type="calls")

        # Should have pending edge
        pending = creator.get_pending_edges()
        assert len(pending) > 0
        assert pending[0]["source_id"] == "test.py::func"
        assert pending[0]["target_name"] == "future_func"
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_bridge_edge_creator.py -v`
Expected: FAIL with "No module named 'streamrag.bridge.edge_creator'"

**Step 3: Extract edge creation logic**

Create `streamrag/bridge/edge_creator.py`:
```python
"""First-pass edge creation with forward reference handling."""
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from streamrag.graph import LiquidGraph
from streamrag.models import CodeNode, CodeEdge
from streamrag.bridge.node_finder import NodeFinder


@dataclass
class PendingEdge:
    """Edge that couldn't be resolved in first pass.

    Attributes:
        source_id: Source node ID
        target_name: Name of target (not found yet)
        edge_type: Type of edge (calls, imports, etc.)
        line_number: Line where reference occurs
        context: Additional context for resolution
    """
    source_id: str
    target_name: str
    edge_type: str
    line_number: int
    context: Dict[str, Any]


class EdgeCreator:
    """Creates edges in first pass, deferring unresolved references.

    First pass edge creation:
    1. Try to resolve target node
    2. If found, create edge immediately
    3. If not found (forward reference), add to pending list

    Pending edges are resolved in second pass after all nodes exist.
    """

    def __init__(self, graph: LiquidGraph, finder: NodeFinder):
        """Initialize edge creator.

        Args:
            graph: Code graph to add edges to
            finder: Node finder for resolving targets
        """
        self.graph = graph
        self.finder = finder
        self._pending_edges: List[PendingEdge] = []

    def create_edges_for_node(
        self,
        source_node: CodeNode,
        references: List[Dict[str, Any]],
        edge_type: str,
        context: Optional[Dict[str, Any]] = None
    ) -> int:
        """Create edges from source node to referenced names.

        Args:
            source_node: Node making the references
            references: List of reference dicts {name, line, ...}
            edge_type: Type of edge to create (calls, imports, etc.)
            context: Optional context for resolution

        Returns:
            Number of edges created (excludes pending)
        """
        if context is None:
            context = {}

        created_count = 0

        for ref in references:
            target_name = ref["name"]
            line_number = ref.get("line", source_node.line_number)

            # Try to find target
            target_node = self.finder.find_target(
                name=target_name,
                source_file=source_node.file_path,
                context=context,
                count_attempt=True
            )

            if target_node:
                # Create edge immediately
                edge = CodeEdge(
                    source_id=source_node.id,
                    target_id=target_node.id,
                    edge_type=edge_type,
                    line_number=line_number
                )
                self.graph.add_edge(edge)
                created_count += 1
            else:
                # Defer to second pass (might be forward reference)
                # But only if not external (finder already filtered externals)
                if not self.finder.detector.is_external(target_name):
                    pending = PendingEdge(
                        source_id=source_node.id,
                        target_name=target_name,
                        edge_type=edge_type,
                        line_number=line_number,
                        context=context
                    )
                    self._pending_edges.append(pending)

        return created_count

    def get_pending_edges(self) -> List[Dict[str, Any]]:
        """Get list of pending edges for second pass.

        Returns:
            List of pending edge dicts
        """
        return [
            {
                "source_id": p.source_id,
                "target_name": p.target_name,
                "edge_type": p.edge_type,
                "line_number": p.line_number,
                "context": p.context
            }
            for p in self._pending_edges
        ]

    def clear_pending_edges(self):
        """Clear pending edges list (after second pass)."""
        self._pending_edges.clear()
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_bridge_edge_creator.py -v`
Expected: All 3 tests PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All 1048 tests PASS

**Step 6: Commit edge creator**

```bash
git add streamrag/bridge/edge_creator.py tests/test_bridge_edge_creator.py
git commit -m "feat(bridge): extract first-pass edge creation to separate module

- Create EdgeCreator for immediate edge creation
- Use dataclass for PendingEdge (modern Python)
- Separate concerns: creation vs. resolution
- Add comprehensive tests (3 tests)
- Reduce complexity in main bridge logic"
```

---

### Task 5: Extract edge_resolver.py Module

**Files:**
- Create: `streamrag/bridge/edge_resolver.py`
- Create: `tests/test_bridge_edge_resolver.py`
- Read: `streamrag/bridge.py` (lines with _resolve_pending_edges)

**Step 1: Write tests for edge resolution**

Create `tests/test_bridge_edge_resolver.py`:
```python
"""Tests for pending edge resolution."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import CodeNode
from streamrag.bridge.edge_resolver import EdgeResolver
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.external_detector import ExternalDetector


class TestEdgeResolver:
    """Test second-pass edge resolution."""

    def test_resolve_forward_reference(self):
        """Resolve edge to function defined later in file."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        resolver = EdgeResolver(graph, finder)

        # Add caller
        caller = CodeNode(
            id="test.py::func1",
            name="func1",
            type="function",
            file_path="test.py",
            line_number=10
        )
        graph.add_node(caller)

        # Add pending edge (callee not found in first pass)
        pending = {
            "source_id": "test.py::func1",
            "target_name": "func2",
            "edge_type": "calls",
            "line_number": 12,
            "context": {}
        }

        # Now add callee (simulating it was added after caller)
        callee = CodeNode(
            id="test.py::func2",
            name="func2",
            type="function",
            file_path="test.py",
            line_number=20
        )
        graph.add_node(callee)

        # Resolve pending edge
        resolved = resolver.resolve_pending_edge(pending)

        # Should have created edge
        assert resolved is True
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 1
        assert edges[0].target_id == "test.py::func2"

    def test_skip_still_unresolved(self):
        """Skip edges that still can't be resolved."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        resolver = EdgeResolver(graph, finder)

        # Add caller
        caller = CodeNode(
            id="test.py::func",
            name="func",
            type="function",
            file_path="test.py",
            line_number=10
        )
        graph.add_node(caller)

        # Pending edge to function that doesn't exist
        pending = {
            "source_id": "test.py::func",
            "target_name": "nonexistent",
            "edge_type": "calls",
            "line_number": 12,
            "context": {}
        }

        # Try to resolve (should fail gracefully)
        resolved = resolver.resolve_pending_edge(pending)

        # Should not have created edge
        assert resolved is False
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 0

    def test_resolve_batch(self):
        """Resolve multiple pending edges."""
        graph = LiquidGraph()
        detector = ExternalDetector()
        finder = NodeFinder(graph, detector)
        resolver = EdgeResolver(graph, finder)

        # Add nodes
        caller = CodeNode(
            id="test.py::func1",
            name="func1",
            type="function",
            file_path="test.py",
            line_number=10
        )
        callee1 = CodeNode(
            id="test.py::func2",
            name="func2",
            type="function",
            file_path="test.py",
            line_number=20
        )
        callee2 = CodeNode(
            id="test.py::func3",
            name="func3",
            type="function",
            file_path="test.py",
            line_number=30
        )
        graph.add_node(caller)
        graph.add_node(callee1)
        graph.add_node(callee2)

        # Pending edges
        pending = [
            {
                "source_id": "test.py::func1",
                "target_name": "func2",
                "edge_type": "calls",
                "line_number": 12,
                "context": {}
            },
            {
                "source_id": "test.py::func1",
                "target_name": "func3",
                "edge_type": "calls",
                "line_number": 14,
                "context": {}
            }
        ]

        # Resolve all
        stats = resolver.resolve_batch(pending)

        # Should have resolved both
        assert stats["resolved"] == 2
        edges = graph.get_outgoing_edges(caller.id)
        assert len(edges) == 2
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_bridge_edge_resolver.py -v`
Expected: FAIL with "No module named 'streamrag.bridge.edge_resolver'"

**Step 3: Extract edge resolution logic**

Create `streamrag/bridge/edge_resolver.py`:
```python
"""Second-pass edge resolution for forward references."""
from typing import List, Dict, Any

from streamrag.graph import LiquidGraph
from streamrag.models import CodeEdge
from streamrag.bridge.node_finder import NodeFinder


class EdgeResolver:
    """Resolves pending edges in second pass.

    After all nodes are added, resolves forward references that
    couldn't be found in first pass. Uses same NodeFinder but
    with count_attempt=False to avoid double-counting in stats.
    """

    def __init__(self, graph: LiquidGraph, finder: NodeFinder):
        """Initialize edge resolver.

        Args:
            graph: Code graph to add resolved edges to
            finder: Node finder for resolving targets
        """
        self.graph = graph
        self.finder = finder

    def resolve_pending_edge(self, pending: Dict[str, Any]) -> bool:
        """Resolve a single pending edge.

        Args:
            pending: Pending edge dict with source_id, target_name, etc.

        Returns:
            True if resolved and edge created, False otherwise
        """
        source_id = pending["source_id"]
        target_name = pending["target_name"]
        edge_type = pending["edge_type"]
        line_number = pending["line_number"]
        context = pending.get("context", {})

        # Get source node (verify it still exists)
        source_node = self.graph.get_node(source_id)
        if not source_node:
            return False

        # Try to find target (don't count in stats - second pass)
        target_node = self.finder.find_target(
            name=target_name,
            source_file=source_node.file_path,
            context=context,
            count_attempt=False  # Don't double-count
        )

        if target_node:
            # Create edge
            edge = CodeEdge(
                source_id=source_id,
                target_id=target_node.id,
                edge_type=edge_type,
                line_number=line_number
            )
            self.graph.add_edge(edge)
            return True

        return False

    def resolve_batch(self, pending_edges: List[Dict[str, Any]]) -> Dict[str, int]:
        """Resolve a batch of pending edges.

        Args:
            pending_edges: List of pending edge dicts

        Returns:
            Stats dict with resolved and unresolved counts
        """
        stats = {
            "resolved": 0,
            "unresolved": 0
        }

        for pending in pending_edges:
            if self.resolve_pending_edge(pending):
                stats["resolved"] += 1
            else:
                stats["unresolved"] += 1

        return stats
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_bridge_edge_resolver.py -v`
Expected: All 3 tests PASS

**Step 5: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All 1048 tests PASS

**Step 6: Commit edge resolver**

```bash
git add streamrag/bridge/edge_resolver.py tests/test_bridge_edge_resolver.py
git commit -m "feat(bridge): extract second-pass edge resolution to separate module

- Create EdgeResolver for resolving forward references
- Separate concern from first-pass creation
- Add comprehensive tests (3 tests)
- Reduce complexity: 23-branch function → focused resolver"
```

---

### Task 6: Create processor.py with Refactored DeltaGraphBridge

**Files:**
- Create: `streamrag/bridge/processor.py`
- Modify: `streamrag/bridge/__init__.py`
- Create: `tests/test_bridge_processor.py`

**Step 1: Write integration tests for processor**

Create `tests/test_bridge_processor.py`:
```python
"""Integration tests for DeltaGraphBridge processor."""
import pytest
from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph
from streamrag.models import CodeChange


class TestDeltaGraphBridge:
    """Test refactored bridge processor."""

    def test_backward_compatibility(self):
        """Ensure backward compatible import works."""
        # Should be able to import from streamrag.bridge
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph)
        assert bridge is not None

    def test_process_simple_change(self):
        """Process a simple code change."""
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph)

        code = '''
def hello():
    return "world"
'''

        change = CodeChange(
            file_path="test.py",
            old_content="",
            new_content=code
        )
        bridge.process_change(change)

        # Should have created node
        nodes = graph.get_all_nodes()
        assert len(nodes) > 0
        assert any(n.name == "hello" for n in nodes)

    def test_memory_monitoring(self):
        """Memory monitoring methods work."""
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph, memory_limit_mb=2048)

        # Should be able to get memory usage
        memory_mb = bridge.get_memory_usage()
        assert memory_mb > 0
        assert isinstance(memory_mb, float)

    def test_batch_processing(self):
        """Batch processing methods work."""
        graph = LiquidGraph()
        bridge = DeltaGraphBridge(graph, batch_size=10)

        files = [f"test{i}.py" for i in range(5)]
        # Should not crash
        bridge.process_files_batched(files, show_progress=False)
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_bridge_processor.py -v`
Expected: FAIL (some methods not implemented)

**Step 3: Create processor.py with refactored DeltaGraphBridge**

This is a large file - I'll provide the structure:

Create `streamrag/bridge/processor.py`:
```python
"""Main bridge processor orchestrating code change processing."""
import gc
from typing import List, Optional, Dict, Any
import psutil

from streamrag.graph import LiquidGraph
from streamrag.models import CodeChange, CodeNode, CodeEdge
from streamrag.bridge.constants import (
    DEFAULT_MEMORY_LIMIT_MB,
    MEMORY_WARNING_THRESHOLD,
    BATCH_SIZE_DEFAULT,
    BATCH_SIZE_GC_TRIGGER
)
from streamrag.bridge.external_detector import ExternalDetector
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.edge_creator import EdgeCreator
from streamrag.bridge.edge_resolver import EdgeResolver
from streamrag.extractor import extract_nodes_and_edges


class DeltaGraphBridge:
    """Orchestrates processing of code changes into graph updates.

    Refactored from monolithic 1738-line file into focused modules:
    - ExternalDetector: Filter non-user code
    - NodeFinder: Resolve names to nodes
    - EdgeCreator: Create edges (first pass)
    - EdgeResolver: Resolve forward references (second pass)

    This class coordinates the workflow while delegating complexity
    to focused modules.
    """

    def __init__(
        self,
        graph: LiquidGraph,
        memory_limit_mb: int = DEFAULT_MEMORY_LIMIT_MB,
        batch_size: int = BATCH_SIZE_DEFAULT,
        language: str = "python"
    ):
        """Initialize bridge processor.

        Args:
            graph: Code graph to update
            memory_limit_mb: Memory limit in MB (default 2048)
            batch_size: Files per batch (default 100)
            language: Programming language (default "python")
        """
        self.graph = graph
        self._memory_limit_mb = memory_limit_mb
        self._batch_size = batch_size
        self._language = language

        # Initialize focused modules
        self.external_detector = ExternalDetector(language)
        self.node_finder = NodeFinder(graph, self.external_detector)
        self.edge_creator = EdgeCreator(graph, self.node_finder)
        self.edge_resolver = EdgeResolver(graph, self.node_finder)

        # Memory monitoring
        self._process = psutil.Process()

        # File contents cache
        self._file_contents: Dict[str, str] = {}

    def process_change(self, change: CodeChange):
        """Process a code change into graph updates.

        Workflow:
        1. Extract nodes and edges from new content
        2. Remove old nodes/edges from graph
        3. Add new nodes to graph (all nodes first)
        4. Create edges (first pass - immediate resolution)
        5. Resolve pending edges (second pass - forward refs)

        Args:
            change: Code change to process
        """
        # Extract from new content
        extracted = extract_nodes_and_edges(
            change.new_content,
            change.file_path,
            language=self._language
        )

        # Remove old nodes from this file
        old_nodes = self.graph.get_nodes_by_file(change.file_path)
        for node in old_nodes:
            self.graph.remove_node(node.id)

        # Add all new nodes first (prevents forward reference issues)
        for node_data in extracted["nodes"]:
            node = CodeNode(**node_data)
            self.graph.add_node(node)

        # Create edges (first pass)
        for node_data in extracted["nodes"]:
            node = self.graph.get_node(node_data["id"])
            if not node:
                continue

            # Get edges for this node
            node_edges = [
                e for e in extracted.get("edges", [])
                if e.get("source_id") == node.id
            ]

            # Create edges (some may be deferred)
            refs = [
                {"name": e.get("target_name", ""), "line": e.get("line_number", 0)}
                for e in node_edges
            ]
            self.edge_creator.create_edges_for_node(
                node,
                refs,
                edge_type="calls"
            )

        # Resolve pending edges (second pass)
        pending = self.edge_creator.get_pending_edges()
        self.edge_resolver.resolve_batch(pending)
        self.edge_creator.clear_pending_edges()

        # Update file contents cache
        self._file_contents[change.file_path] = change.new_content

    def get_memory_usage(self) -> float:
        """Get current memory usage in MB.

        Returns:
            Memory usage in megabytes
        """
        memory_bytes = self._process.memory_info().rss
        return memory_bytes / 1024 / 1024

    def _is_near_memory_limit(self, threshold: float = MEMORY_WARNING_THRESHOLD) -> bool:
        """Check if near memory limit.

        Args:
            threshold: Warning threshold (default 0.9 = 90%)

        Returns:
            True if current usage >= threshold * limit
        """
        current_mb = self.get_memory_usage()
        return current_mb >= (self._memory_limit_mb * threshold)

    def process_files_batched(
        self,
        file_paths: List[str],
        show_progress: bool = False
    ):
        """Process files in batches with memory management.

        Args:
            file_paths: List of file paths to process
            show_progress: Whether to show progress bar
        """
        for i in range(0, len(file_paths), self._batch_size):
            batch = file_paths[i:i + self._batch_size]

            # Process batch
            for file_path in batch:
                try:
                    with open(file_path) as f:
                        content = f.read()
                    change = CodeChange(
                        file_path=file_path,
                        old_content="",
                        new_content=content
                    )
                    self.process_change(change)
                except Exception as e:
                    print(f"Error processing {file_path}: {e}")

            # Trigger GC after batch
            if len(batch) >= BATCH_SIZE_GC_TRIGGER:
                gc.collect()

            if show_progress:
                print(f"Processed {min(i + self._batch_size, len(file_paths))}/{len(file_paths)} files")

    def process_directory(self, directory: str, show_progress: bool = True):
        """Process all Python files in a directory.

        Args:
            directory: Directory path
            show_progress: Whether to show progress
        """
        from pathlib import Path

        # Find all Python files
        py_files = list(Path(directory).rglob("*.py"))
        file_paths = [str(f) for f in py_files]

        # Process in batches
        self.process_files_batched(file_paths, show_progress=show_progress)

    def get_file_content(self, file_path: str) -> str:
        """Get cached file content.

        Args:
            file_path: Path to file

        Returns:
            File content from cache
        """
        return self._file_contents.get(file_path, "")

    def get_stats(self) -> Dict[str, int]:
        """Get processing statistics.

        Returns:
            Dict with node finding stats
        """
        return self.node_finder.get_stats()
```

**Step 4: Update __init__.py**

Modify `streamrag/bridge/__init__.py`:
```python
"""Bridge module for processing code changes into graph updates.

This module provides the DeltaGraphBridge class which orchestrates
the process of converting code changes into graph node and edge updates.
Split into focused submodules for maintainability.
"""
from streamrag.bridge.processor import DeltaGraphBridge
from streamrag.bridge.external_detector import ExternalDetector
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.edge_creator import EdgeCreator
from streamrag.bridge.edge_resolver import EdgeResolver

__all__ = [
    "DeltaGraphBridge",
    "ExternalDetector",
    "NodeFinder",
    "EdgeCreator",
    "EdgeResolver",
]
```

**Step 5: Run tests to verify they pass**

Run: `python -m pytest tests/test_bridge_processor.py -v`
Expected: All 4 tests PASS

**Step 6: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All 1048 tests PASS

**Step 7: Deploy to plugin directory**

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/bridge/ \
  /Users/krrish/.claude/streamrag/StreamRAG/streamrag/bridge/
```

**Step 8: Commit refactored bridge**

```bash
git add streamrag/bridge/ tests/test_bridge_processor.py
git commit -m "feat(bridge): complete bridge.py refactoring into focused modules

BREAKING CHANGE: bridge.py → bridge/ package

- Split 1738-line monolith into 5 focused modules (<200 lines each)
- processor.py: Main DeltaGraphBridge orchestrator
- external_detector.py: Filter non-user code
- node_finder.py: Resolve names to nodes (60 branches → 4 strategies)
- edge_creator.py: First-pass edge creation
- edge_resolver.py: Second-pass forward reference resolution
- constants.py: Named constants (eliminate magic numbers)

Quality improvements:
- All functions <10 branches (was 60 max)
- 100% docstring coverage
- Modern Python: dataclasses, type hints
- Backward compatible: 'from streamrag.bridge import DeltaGraphBridge' works
- All 1048 tests passing

Reduced complexity:
- _find_target_node_impl: 60 branches → NodeFinder with 4 strategies
- _create_first_pass_edges: 19 branches → EdgeCreator focused class
- _resolve_pending_edges: 23 branches → EdgeResolver focused class"
```

---

## Phase 2-4 Task Outline

**Note:** Due to the comprehensive nature of this refactoring, Phase 1 (bridge.py) contains detailed step-by-step instructions. Phases 2-4 follow the same pattern:

1. Create tests first
2. Extract/refactor code
3. Verify tests pass
4. Run full test suite (no regressions)
5. Deploy to plugin
6. Commit

### Phase 2: Large Language Files (Week 2)

**Task 7: Refactor daemon.py (1052 lines)**
- Split into daemon/ package
- Extract request handlers
- Add docstrings (9 missing)
- Modernize with match statements

**Task 8: Refactor react_ast.py (934 lines)**
- Split into react_ast/ package
- Reduce file size to <500 lines
- Add docstrings (13 missing)
- Extract complex functions

**Task 9: Refactor rust_ast.py (922 lines)**
- Split into rust_ast/ package
- Reduce file size to <500 lines
- Modern Python patterns

### Phase 3: Core Files (Week 3)

**Task 10: Refactor graph.py (665 lines)**
- May stay as single file (acceptable size)
- Refactor complex functions (find_cycles: 28 branches, find_dead_code: 24 branches)
- Add missing docstrings (4 functions)
- Modernize with dataclasses

**Task 11: Refactor formatting.py (652 lines)**
- Review for split opportunities
- Add missing docstrings (1 function)
- Modernize output formatting

**Task 12: Refactor extractor.py (550 lines)**
- Add missing docstrings (5 functions)
- Refactor complex logic
- Modern patterns

### Phase 4: Remaining Files (Week 4)

**Task 13: Documentation Pass (40 files)**
- Add docstrings to 217-49=168 remaining functions
- Add docstrings to 7 remaining classes
- Ensure 100% coverage

**Task 14: Code Quality Polish**
- Fix remaining nesting violations
- Extract remaining magic numbers
- Final modernization pass

**Task 15: Final Verification**
- Run all 1048 tests
- Deploy to plugin
- End-to-end testing

---

## Success Metrics

**Before:**
- 533 functions, 59% docstring coverage
- 33 functions >10 branches (max: 60)
- 7 files >500 lines (max: 1738)
- 1110 nesting violations
- 288 magic numbers

**After:**
- 533+ functions, 100% docstring coverage
- 0 functions >10 branches
- 0 files >500 lines
- 0 nesting violations >3 levels
- 0 unexplained magic numbers
- Modern Python 3.10+ throughout
- All 1048 tests passing

## Timeline

- **Week 1:** Tasks 1-6 (bridge.py complete)
- **Week 2:** Tasks 7-9 (large files)
- **Week 3:** Tasks 10-12 (core files)
- **Week 4:** Tasks 13-15 (documentation + polish)
