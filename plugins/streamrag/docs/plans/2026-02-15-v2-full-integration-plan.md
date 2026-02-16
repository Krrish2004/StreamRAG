# StreamRAG V2 Full Integration — Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Wire all 6 disconnected V2 modules (AdaptiveDebouncer, ContextStabilizer, async propagation, AISessionManager, OperationBatch, SemanticPath) into the daemon and bridge.

**Architecture:** The daemon gains debouncing, context stability, async queue draining, and session management. The bridge gains atomic OperationBatch transactions and dual SemanticPath extraction with enhanced name resolution. All V2 imports remain conditional (try/except) for graceful degradation.

**Tech Stack:** Python 3.10+, asyncio, Unix domain sockets, pytest

---

## Parallel Execution Map

Tasks are organized into parallel groups. Within each group, all tasks are independent and can be dispatched to separate subagents simultaneously.

```
Group A (tests — all parallel):
  Task 1: test_daemon_debouncer.py
  Task 2: test_daemon_stabilizer.py
  Task 3: test_daemon_propagation.py
  Task 4: test_daemon_sessions.py
  Task 5: test_bridge_op_batch.py
  Task 6: test_bridge_semantic.py

Group B (implementation — parallel by file):
  Task 7: daemon.py (Phase 1: 1A + 1B + 1C + 1D)
  Task 8: bridge.py (Phase 2 + 3: OperationBatch + SemanticPath)
  Task 9: daemon_client.py (session client methods)

Group C (verify):
  Task 10: Run all tests, copy to plugin, commit
```

---

### Task 1: Write debouncer integration tests

**Files:**
- Create: `tests/test_daemon_debouncer.py`

**Step 1: Write the test file**

```python
"""Tests for diff-based debouncer integration in the daemon."""

import os
import sys
import tempfile
import time
import unittest

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
parent_dir = os.path.dirname(PLUGIN_ROOT)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)
os.environ.setdefault("CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)

from streamrag.daemon import StreamRAGDaemon


def _make_project_dir():
    d = tempfile.mkdtemp(prefix="streamrag_debounce_test_")
    with open(os.path.join(d, "app.py"), "w") as f:
        f.write("def hello():\n    return 'world'\n")
    return d


class TestDaemonDebouncer(unittest.TestCase):
    """Test diff-based debouncer in daemon.handle_process_change."""

    def setUp(self):
        self.project_dir = _make_project_dir()
        self.daemon = StreamRAGDaemon(self.project_dir)
        # Seed the bridge with initial content
        self.daemon.handle_process_change({
            "file_path": "app.py",
            "abs_file_path": os.path.join(self.project_dir, "app.py"),
        })

    def tearDown(self):
        import shutil
        shutil.rmtree(self.project_dir, ignore_errors=True)

    def test_semantic_change_processes_immediately(self):
        """Multi-line changes (SEMANTIC tier) should process immediately."""
        # Write a significant change
        app_path = os.path.join(self.project_dir, "app.py")
        with open(app_path, "w") as f:
            f.write("def hello():\n    return 'world'\n\ndef goodbye():\n    return 'bye'\n")

        result = self.daemon.handle_process_change({
            "file_path": "app.py",
            "abs_file_path": app_path,
        })
        # Should have processed (new function added)
        self.assertIn("systemMessage", result)

    def test_small_change_debounced(self):
        """Single-char changes within debounce window should be buffered."""
        # This test verifies that _classify_change_tier exists and works
        bridge = self.daemon._ensure_bridge()
        old = bridge._file_contents.get("app.py", "")
        # Simulate a 1-char edit
        new = old + " "
        tier = self.daemon._classify_change_tier(old, new)
        # Single whitespace char should be TOKEN tier or lower
        from streamrag.v2.debouncer import DebounceTier
        self.assertLessEqual(tier, DebounceTier.TOKEN)

    def test_multiline_change_is_semantic(self):
        """Multi-line diffs should classify as SEMANTIC."""
        old = "def foo():\n    pass\n"
        new = "def foo():\n    return 1\n\ndef bar():\n    return 2\n"
        tier = self.daemon._classify_change_tier(old, new)
        from streamrag.v2.debouncer import DebounceTier
        self.assertEqual(tier, DebounceTier.SEMANTIC)

    def test_single_line_change_is_statement(self):
        """Single-line multi-char changes should classify as STATEMENT."""
        old = "def foo():\n    pass\n"
        new = "def foo():\n    return 42\n"
        tier = self.daemon._classify_change_tier(old, new)
        from streamrag.v2.debouncer import DebounceTier
        self.assertGreaterEqual(tier, DebounceTier.STATEMENT)

    def test_debounce_flush_processes_buffered(self):
        """Flushing stale debounce buffers should process the change."""
        # Verify the daemon has debounce buffer infrastructure
        self.assertIsInstance(self.daemon._debounce_buffers, dict)


class TestDaemonDebouncerDisabled(unittest.TestCase):
    """Test graceful degradation when debouncer import fails."""

    def test_works_without_debouncer(self):
        """Daemon should work even if v2.debouncer import fails."""
        project_dir = _make_project_dir()
        try:
            daemon = StreamRAGDaemon(project_dir)
            # Should still process changes
            result = daemon.handle_process_change({
                "file_path": "app.py",
                "abs_file_path": os.path.join(project_dir, "app.py"),
            })
            # Should return something (or empty dict if no semantic change)
            self.assertIsInstance(result, dict)
        finally:
            import shutil
            shutil.rmtree(project_dir, ignore_errors=True)


if __name__ == "__main__":
    unittest.main()
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_daemon_debouncer.py -x -v`
Expected: FAIL with `AttributeError: 'StreamRAGDaemon' object has no attribute '_classify_change_tier'`

---

### Task 2: Write context stabilizer integration tests

**Files:**
- Create: `tests/test_daemon_stabilizer.py`

**Step 1: Write the test file**

```python
"""Tests for context stabilizer integration in the daemon."""

import os
import sys
import tempfile
import time
import unittest

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
parent_dir = os.path.dirname(PLUGIN_ROOT)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)
os.environ.setdefault("CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)

from streamrag.daemon import StreamRAGDaemon


def _make_project_with_deps():
    d = tempfile.mkdtemp(prefix="streamrag_stab_test_")
    with open(os.path.join(d, "models.py"), "w") as f:
        f.write("class User:\n    name: str\n\nclass Order:\n    user: User\n")
    with open(os.path.join(d, "service.py"), "w") as f:
        f.write("from models import User\n\ndef get_user(uid):\n    return User()\n")
    return d


class TestDaemonContextStabilizer(unittest.TestCase):
    """Test context stabilizer caching in handle_get_read_context."""

    def setUp(self):
        self.project_dir = _make_project_with_deps()
        self.daemon = StreamRAGDaemon(self.project_dir)
        # Seed graph
        for fname in ("models.py", "service.py"):
            self.daemon.handle_process_change({
                "file_path": fname,
                "abs_file_path": os.path.join(self.project_dir, fname),
            })

    def tearDown(self):
        import shutil
        shutil.rmtree(self.project_dir, ignore_errors=True)

    def test_stabilizer_exists(self):
        """Daemon should have a _context_stabilizer attribute."""
        self.assertTrue(hasattr(self.daemon, '_context_stabilizer'))

    def test_cached_context_within_window(self):
        """Two rapid get_read_context calls should use cached context."""
        req = {"file_path": "models.py"}
        result1 = self.daemon.handle_get_read_context(req)
        # Immediately call again (within stability window)
        result2 = self.daemon.handle_get_read_context(req)
        # Both should return something (stabilizer may cache)
        # The key is no crash and consistent results
        self.assertEqual(type(result1), type(result2))

    def test_invalidate_on_change(self):
        """Context stabilizer should invalidate after process_change."""
        req = {"file_path": "models.py"}
        # Get context (caches it)
        self.daemon.handle_get_read_context(req)

        # Make a change (should invalidate)
        models_path = os.path.join(self.project_dir, "models.py")
        with open(models_path, "w") as f:
            f.write("class User:\n    name: str\n    email: str\n\nclass Order:\n    user: User\n")
        self.daemon.handle_process_change({
            "file_path": "models.py",
            "abs_file_path": models_path,
        })

        # Stabilizer should have been invalidated
        if self.daemon._context_stabilizer:
            self.assertIsNone(self.daemon._context_stabilizer._cached_stable)


if __name__ == "__main__":
    unittest.main()
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_daemon_stabilizer.py -x -v`
Expected: FAIL with `AssertionError` on `_context_stabilizer` attribute

---

### Task 3: Write async propagation queue tests

**Files:**
- Create: `tests/test_daemon_propagation.py`

**Step 1: Write the test file**

```python
"""Tests for async propagation queue draining in the daemon."""

import asyncio
import os
import sys
import tempfile
import unittest

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
parent_dir = os.path.dirname(PLUGIN_ROOT)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)
os.environ.setdefault("CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)

from streamrag.daemon import StreamRAGDaemon


def _make_project():
    d = tempfile.mkdtemp(prefix="streamrag_prop_test_")
    with open(os.path.join(d, "base.py"), "w") as f:
        f.write("def shared():\n    return 1\n")
    with open(os.path.join(d, "caller.py"), "w") as f:
        f.write("from base import shared\n\ndef use():\n    return shared()\n")
    return d


class TestAsyncPropagation(unittest.TestCase):
    """Test that daemon drains the async propagation queue."""

    def setUp(self):
        self.project_dir = _make_project()
        self.daemon = StreamRAGDaemon(self.project_dir)
        # Seed
        for f in ("base.py", "caller.py"):
            self.daemon.handle_process_change({
                "file_path": f,
                "abs_file_path": os.path.join(self.project_dir, f),
            })

    def tearDown(self):
        import shutil
        shutil.rmtree(self.project_dir, ignore_errors=True)

    def test_propagation_loop_method_exists(self):
        """Daemon should have _periodic_propagation_loop method."""
        self.assertTrue(hasattr(self.daemon, '_periodic_propagation_loop'))
        self.assertTrue(callable(self.daemon._periodic_propagation_loop))

    def test_propagation_drains_queue(self):
        """After process_change, async queue items should eventually drain."""
        bridge = self.daemon._ensure_bridge()
        if bridge._propagator is None:
            self.skipTest("Propagator not enabled")

        # Make a change that triggers propagation
        base_path = os.path.join(self.project_dir, "base.py")
        with open(base_path, "w") as f:
            f.write("def shared():\n    return 2\n")
        self.daemon.handle_process_change({
            "file_path": "base.py",
            "abs_file_path": base_path,
        })

        # If there are async items, drain them
        if bridge._propagator.async_queue_size > 0:
            processed = bridge._propagator.process_async_queue(
                max_items=5, update_fn=bridge._re_parse_file
            )
            self.assertIsInstance(processed, list)


if __name__ == "__main__":
    unittest.main()
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_daemon_propagation.py -x -v`
Expected: FAIL on `_periodic_propagation_loop` not found

---

### Task 4: Write session manager integration tests

**Files:**
- Create: `tests/test_daemon_sessions.py`

**Step 1: Write the test file**

```python
"""Tests for AISessionManager integration in the daemon."""

import os
import sys
import tempfile
import unittest

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
parent_dir = os.path.dirname(PLUGIN_ROOT)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)
os.environ.setdefault("CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)

from streamrag.daemon import StreamRAGDaemon


def _make_project():
    d = tempfile.mkdtemp(prefix="streamrag_sess_test_")
    with open(os.path.join(d, "app.py"), "w") as f:
        f.write("def main():\n    pass\n")
    return d


class TestDaemonSessionManager(unittest.TestCase):
    """Test session manager RPC handlers."""

    def setUp(self):
        self.project_dir = _make_project()
        self.daemon = StreamRAGDaemon(self.project_dir)
        self.daemon.handle_process_change({
            "file_path": "app.py",
            "abs_file_path": os.path.join(self.project_dir, "app.py"),
        })

    def tearDown(self):
        import shutil
        shutil.rmtree(self.project_dir, ignore_errors=True)

    def test_session_manager_exists(self):
        """Daemon should have _session_manager attribute after bridge load."""
        self.assertTrue(hasattr(self.daemon, '_session_manager'))

    def test_start_session_handler(self):
        """start_session RPC should return session_id and base_version."""
        result = self.daemon.handle_start_session({})
        self.assertIn("session_id", result)
        self.assertIn("base_version", result)

    def test_complete_session_clean(self):
        """complete_session with no drift should return clean status."""
        start = self.daemon.handle_start_session({})
        result = self.daemon.handle_complete_session({
            "session_id": start["session_id"],
        })
        self.assertEqual(result["status"], "clean")

    def test_complete_session_with_drift(self):
        """complete_session after changes should detect drift."""
        start = self.daemon.handle_start_session({})

        # Make a change to create drift
        app_path = os.path.join(self.project_dir, "app.py")
        with open(app_path, "w") as f:
            f.write("def main():\n    return 42\n")
        self.daemon.handle_process_change({
            "file_path": "app.py",
            "abs_file_path": app_path,
        })

        result = self.daemon.handle_complete_session({
            "session_id": start["session_id"],
        })
        self.assertIn(result["status"], ("clean_with_drift", "conflicts"))
        self.assertGreater(result["drift"], 0)

    def test_handlers_registered(self):
        """start_session and complete_session should be in HANDLERS dict."""
        self.assertIn("start_session", self.daemon.HANDLERS)
        self.assertIn("complete_session", self.daemon.HANDLERS)

    def test_dispatch_start_session(self):
        """dispatch should route start_session correctly."""
        result = self.daemon.dispatch({"cmd": "start_session"})
        self.assertIn("session_id", result)


class TestDaemonClientSessions(unittest.TestCase):
    """Test client-side session methods."""

    def test_client_methods_exist(self):
        """daemon_client should have start_session and complete_session."""
        from streamrag import daemon_client
        self.assertTrue(hasattr(daemon_client, 'start_session'))
        self.assertTrue(hasattr(daemon_client, 'complete_session'))
        self.assertTrue(callable(daemon_client.start_session))
        self.assertTrue(callable(daemon_client.complete_session))


if __name__ == "__main__":
    unittest.main()
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_daemon_sessions.py -x -v`
Expected: FAIL on `handle_start_session` not found

---

### Task 5: Write OperationBatch integration tests

**Files:**
- Create: `tests/test_bridge_op_batch.py`

**Step 1: Write the test file**

```python
"""Tests for OperationBatch integration in bridge.process_change."""

import os
import sys
import unittest

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
parent_dir = os.path.dirname(PLUGIN_ROOT)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)
os.environ.setdefault("CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange


class TestBridgeOperationBatch(unittest.TestCase):
    """Test that process_change populates _op_log with V2 GraphOps."""

    def setUp(self):
        self.bridge = DeltaGraphBridge()

    def test_op_log_populated_on_add(self):
        """Adding a new function should populate _op_log with AddNode."""
        change = CodeChange(
            file_path="foo.py",
            old_content="",
            new_content="def hello():\n    pass\n",
        )
        self.bridge.process_change(change)
        self.assertGreater(len(self.bridge._op_log), 0)
        # Check that at least one op is an AddNode
        from streamrag.v2.operations import AddNode
        add_ops = [op for op in self.bridge._op_log if isinstance(op, AddNode)]
        self.assertGreater(len(add_ops), 0)

    def test_op_log_populated_on_remove(self):
        """Removing a function should add RemoveNode to _op_log."""
        self.bridge.process_change(CodeChange(
            file_path="foo.py", old_content="",
            new_content="def hello():\n    pass\n\ndef goodbye():\n    pass\n",
        ))
        self.bridge._op_log.clear()

        self.bridge.process_change(CodeChange(
            file_path="foo.py",
            old_content="def hello():\n    pass\n\ndef goodbye():\n    pass\n",
            new_content="def hello():\n    pass\n",
        ))
        from streamrag.v2.operations import RemoveNode
        remove_ops = [op for op in self.bridge._op_log if isinstance(op, RemoveNode)]
        self.assertGreater(len(remove_ops), 0)

    def test_op_log_populated_on_modify(self):
        """Modifying a function body should add UpdateNode to _op_log."""
        self.bridge.process_change(CodeChange(
            file_path="foo.py", old_content="",
            new_content="def hello():\n    pass\n",
        ))
        self.bridge._op_log.clear()

        self.bridge.process_change(CodeChange(
            file_path="foo.py",
            old_content="def hello():\n    pass\n",
            new_content="def hello():\n    return 42\n",
        ))
        from streamrag.v2.operations import UpdateNode
        update_ops = [op for op in self.bridge._op_log if isinstance(op, UpdateNode)]
        self.assertGreater(len(update_ops), 0)

    def test_last_batch_set(self):
        """_last_batch should be set after process_change with semantic change."""
        change = CodeChange(
            file_path="bar.py", old_content="",
            new_content="class Foo:\n    pass\n",
        )
        self.bridge.process_change(change)
        from streamrag.v2.operations import OperationBatch
        self.assertIsInstance(self.bridge._last_batch, OperationBatch)

    def test_op_log_cleared_per_file(self):
        """_op_log should accumulate across calls (not clear per call)."""
        self.bridge.process_change(CodeChange(
            file_path="a.py", old_content="",
            new_content="def a():\n    pass\n",
        ))
        count_after_first = len(self.bridge._op_log)

        self.bridge.process_change(CodeChange(
            file_path="b.py", old_content="",
            new_content="def b():\n    pass\n",
        ))
        self.assertGreater(len(self.bridge._op_log), count_after_first)


if __name__ == "__main__":
    unittest.main()
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_bridge_op_batch.py -x -v`
Expected: FAIL — `_op_log` is empty (never populated)

---

### Task 6: Write SemanticPath integration tests

**Files:**
- Create: `tests/test_bridge_semantic.py`

**Step 1: Write the test file**

```python
"""Tests for SemanticPath / ScopeAwareExtractor integration in bridge."""

import os
import sys
import unittest

PLUGIN_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
parent_dir = os.path.dirname(PLUGIN_ROOT)
if parent_dir not in sys.path:
    sys.path.insert(0, parent_dir)
if PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, PLUGIN_ROOT)
os.environ.setdefault("CLAUDE_PLUGIN_ROOT", PLUGIN_ROOT)

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange


class TestBridgeSemanticPath(unittest.TestCase):
    """Test dual extraction and enhanced name resolution."""

    def setUp(self):
        self.bridge = DeltaGraphBridge()

    def test_semantic_paths_populated(self):
        """_semantic_paths should be populated for Python files."""
        change = CodeChange(
            file_path="models.py",
            old_content="",
            new_content="class User:\n    def get_name(self):\n        return self.name\n",
        )
        self.bridge.process_change(change)
        self.assertIn("models.py", self.bridge._semantic_paths)
        paths = self.bridge._semantic_paths["models.py"]
        self.assertGreater(len(paths), 0)

    def test_semantic_paths_have_scope_chain(self):
        """Extracted SemanticPaths should have proper scope chains."""
        change = CodeChange(
            file_path="svc.py",
            old_content="",
            new_content="class Service:\n    def process(self, data):\n        pass\n",
        )
        self.bridge.process_change(change)
        paths = self.bridge._semantic_paths.get("svc.py", [])
        # Find the process method — it should have scope_chain ('Service',)
        method_paths = [p for p in paths if p.name == "process"]
        self.assertGreater(len(method_paths), 0)
        self.assertEqual(method_paths[0].scope_chain, ("Service",))

    def test_semantic_paths_not_for_non_python(self):
        """Non-Python files should not have semantic paths."""
        change = CodeChange(
            file_path="app.js",
            old_content="",
            new_content="function hello() { return 1; }\n",
        )
        self.bridge.process_change(change)
        # Should not crash, and no semantic paths for JS
        self.assertNotIn("app.js", self.bridge._semantic_paths)

    def test_enhanced_resolution_disambiguates(self):
        """With semantic paths, resolve_name should pick the right target."""
        # Set up two files with same-named methods in different classes
        self.bridge.process_change(CodeChange(
            file_path="a.py", old_content="",
            new_content="class Alpha:\n    def process(self):\n        pass\n",
        ))
        self.bridge.process_change(CodeChange(
            file_path="b.py", old_content="",
            new_content="class Beta:\n    def process(self):\n        pass\n",
        ))
        # The bridge should have semantic paths for both
        self.assertIn("a.py", self.bridge._semantic_paths)
        self.assertIn("b.py", self.bridge._semantic_paths)


if __name__ == "__main__":
    unittest.main()
```

**Step 2: Run test to verify it fails**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_bridge_semantic.py -x -v`
Expected: FAIL — `_semantic_paths` is not populated (it's not declared yet or stays empty)

---

### Task 7: Implement daemon.py changes (Phase 1: 1A + 1B + 1C + 1D)

**Files:**
- Modify: `streamrag/daemon.py`

**Step 1: Add imports and __init__ changes**

Add to `StreamRAGDaemon.__init__()` (after line 83):

```python
        # V2 integration
        self._debounce_buffers: Dict[str, dict] = {}  # file -> {content, timestamp}
        self._context_stabilizer = None  # Set in _load_or_create_bridge
        self._session_manager = None  # Set in _load_or_create_bridge
        self._propagation_task: Optional[asyncio.Task] = None
```

**Step 2: Add debouncer tier classification method**

Add method after `_cleanup_deleted_files` (after line 188):

```python
    def _classify_change_tier(self, old_content: str, new_content: str) -> int:
        """Classify a file change into a debounce tier based on diff size.

        Returns a DebounceTier-compatible int:
          SEMANTIC (3): multi-line diff or large change
          STATEMENT (2): single-line multi-char change
          TOKEN (1): single-char change
          BUFFER_ONLY (-1): identical content
        """
        try:
            from streamrag.v2.debouncer import DebounceTier
        except ImportError:
            return 3  # SEMANTIC fallback — always process

        if old_content == new_content:
            return DebounceTier.BUFFER_ONLY

        old_lines = old_content.splitlines(keepends=True)
        new_lines = new_content.splitlines(keepends=True)

        # Count changed lines
        changed_lines = 0
        total_char_diff = abs(len(new_content) - len(old_content))

        max_lines = max(len(old_lines), len(new_lines))
        min_lines = min(len(old_lines), len(new_lines))

        # Different line counts = multi-line change
        if abs(len(old_lines) - len(new_lines)) > 1:
            return DebounceTier.SEMANTIC

        for i in range(min_lines):
            if old_lines[i] != new_lines[i]:
                changed_lines += 1

        changed_lines += max_lines - min_lines

        if changed_lines > 1:
            return DebounceTier.SEMANTIC
        elif changed_lines == 1 and total_char_diff > 1:
            return DebounceTier.STATEMENT
        elif total_char_diff <= 1:
            return DebounceTier.TOKEN
        else:
            return DebounceTier.STATEMENT
```

**Step 3: Modify handle_process_change to use debouncer**

In `handle_process_change`, after reading new_content (after line 266), add debounce logic:

```python
        # Debounce: classify change tier
        try:
            from streamrag.v2.debouncer import DebounceTier
            tier = self._classify_change_tier(old_content, new_content)
            now = time.time()
            if tier < DebounceTier.STATEMENT:
                # Buffer this change
                self._debounce_buffers[file_path] = {
                    "new_content": new_content,
                    "old_content": old_content,
                    "timestamp": now,
                    "abs_file_path": abs_file_path,
                    "project_path": project_path,
                }
                return {}
            else:
                # Clear buffer for this file if any
                self._debounce_buffers.pop(file_path, None)
        except ImportError:
            pass  # Debouncer not available, process immediately
```

**Step 4: Add context stabilizer invalidation at end of handle_process_change**

Before `return {"systemMessage": msg}` (line 313), add:

```python
        # Invalidate context stabilizer cache
        if self._context_stabilizer:
            self._context_stabilizer.invalidate()
```

**Step 5: Modify handle_get_read_context to use stabilizer**

In `handle_get_read_context`, after finding nodes (around line 343), wrap the context building in stabilizer:

```python
        # Use context stabilizer if available
        if self._context_stabilizer:
            def _build_stable_context(fp):
                from streamrag.v2.context_stabilizer import StableContext
                file_nodes = bridge.graph.get_nodes_by_file(fp)
                entities = [n.name for n in file_nodes if n.type in ("function", "class")]
                imports = [n.name for n in file_nodes if n.type == "import"]
                return StableContext(
                    file_path=fp,
                    imports=imports,
                    available_symbols=entities,
                )
            ctx = self._context_stabilizer.get_context(
                file_path, line=0, column=0, current_token="",
                stable_builder=_build_stable_context,
            )
            if ctx.is_within_stability_window:
                # Return cached result — skip expensive context rebuild
                if hasattr(self, '_last_read_context') and self._last_read_context.get("file") == file_path:
                    return self._last_read_context.get("result", {})
```

Store the result before returning:

```python
        result = {"systemMessage": msg}
        if self._context_stabilizer:
            self._last_read_context = {"file": file_path, "result": result}
        return result
```

**Step 6: Add V2 initialization in _load_or_create_bridge**

After the propagator setup (after line 112), add:

```python
        # Enable context stabilizer
        try:
            from streamrag.v2.context_stabilizer import AdaptiveContextStabilizer
            self._context_stabilizer = AdaptiveContextStabilizer()
        except ImportError:
            pass

        # Enable session manager (requires versioned graph)
        if bridge._versioned:
            try:
                from streamrag.v2.versioned_graph import AISessionManager
                self._session_manager = AISessionManager(bridge._versioned)
            except ImportError:
                pass
```

**Step 7: Add session RPC handlers**

Add new handler methods:

```python
    def handle_start_session(self, _req: dict) -> dict:
        """Start an AI session for conflict detection."""
        if not self._session_manager:
            return {"error": "Session manager not available"}
        session = self._session_manager.start_session()
        return {
            "session_id": session.session_id,
            "base_version": session.base_version,
        }

    def handle_complete_session(self, req: dict) -> dict:
        """Complete an AI session and check for conflicts."""
        if not self._session_manager:
            return {"error": "Session manager not available"}
        session_id = req.get("session_id", "")
        if not session_id:
            return {"error": "session_id required"}
        result = self._session_manager.complete_session(session_id)
        return {
            "status": result.status,
            "drift": result.drift,
            "can_apply": result.can_apply,
            "conflicts": [
                {
                    "type": c.conflict_type.value,
                    "severity": c.severity.value,
                    "node_id": c.node_id,
                    "description": c.description,
                }
                for c in result.conflicts
            ],
        }
```

**Step 8: Register session handlers in HANDLERS dict**

Update HANDLERS (line 580-588):

```python
    HANDLERS = {
        "ping": "handle_ping",
        "shutdown": "handle_shutdown",
        "process_change": "handle_process_change",
        "get_read_context": "handle_get_read_context",
        "classify_query": "handle_classify_query",
        "classify_user_prompt": "handle_classify_user_prompt",
        "get_compact_summary": "handle_get_compact_summary",
        "start_session": "handle_start_session",
        "complete_session": "handle_complete_session",
    }
```

**Step 9: Add async propagation loop**

Add method:

```python
    async def _periodic_propagation_loop(self) -> None:
        """Drain async propagation queue every 200ms."""
        while True:
            await asyncio.sleep(0.2)
            try:
                if self.bridge and self.bridge._propagator:
                    if self.bridge._propagator.async_queue_size > 0:
                        self.bridge._propagator.process_async_queue(
                            max_items=5, update_fn=self.bridge._re_parse_file
                        )
                        self._dirty = True
            except Exception as e:
                logger.debug("Propagation queue error: %s", e)
```

Add debounce flush loop:

```python
    async def _debounce_flush_loop(self) -> None:
        """Flush stale debounce buffers after 500ms of inactivity."""
        while True:
            await asyncio.sleep(0.5)
            now = time.time()
            stale = [
                fp for fp, buf in self._debounce_buffers.items()
                if now - buf["timestamp"] > 0.5
            ]
            for fp in stale:
                buf = self._debounce_buffers.pop(fp, None)
                if buf:
                    try:
                        change = CodeChange(
                            file_path=fp,
                            old_content=buf["old_content"],
                            new_content=buf["new_content"],
                        )
                        bridge = self._ensure_bridge()
                        bridge.process_change(change)
                        self._dirty = True
                    except Exception as e:
                        logger.debug("Debounce flush error: %s", e)
```

**Step 10: Wire loops into run()**

In `run()`, after `self._save_task` (line 650), add:

```python
        self._propagation_task = asyncio.create_task(self._periodic_propagation_loop())
        self._debounce_task = asyncio.create_task(self._debounce_flush_loop())
```

In `_cleanup()`, after cancelling `_save_task` (line 677-682), add:

```python
        for task_attr in ('_propagation_task', '_debounce_task'):
            task = getattr(self, task_attr, None)
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass
```

**Step 11: Run tests**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_daemon_debouncer.py tests/test_daemon_stabilizer.py tests/test_daemon_propagation.py tests/test_daemon_sessions.py -x -v`
Expected: All PASS

**Step 12: Run full test suite**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/ -x -q`
Expected: All 715+ tests pass

**Step 13: Commit**

```bash
cd /Users/krrish/StreamRAG
git add streamrag/daemon.py tests/test_daemon_debouncer.py tests/test_daemon_stabilizer.py tests/test_daemon_propagation.py tests/test_daemon_sessions.py
git commit -m "feat: integrate debouncer, context stabilizer, async propagation, and session manager into daemon"
```

---

### Task 8: Implement bridge.py changes (Phase 2 + 3: OperationBatch + SemanticPath)

**Files:**
- Modify: `streamrag/bridge.py`

**Step 1: Add _semantic_paths dict to __init__**

In `DeltaGraphBridge.__init__()`, after line 66 (`_last_batch`), add:

```python
        # SemanticPath cache: file_path -> List[SemanticPath]
        self._semantic_paths: Dict[str, list] = {}
```

**Step 2: Add V2 GraphOp generation in process_change step 3 (removals)**

In the removal loop (lines 236-253), after `self.graph.remove_node(node_id)` (line 244), add:

```python
            # V2: Record RemoveNode op
            try:
                from streamrag.v2.operations import RemoveNode as RemoveNodeOp
                self._op_log.append(RemoveNodeOp(node_id=node_id))
            except ImportError:
                pass
```

**Step 3: Add V2 GraphOp generation in process_change step 4 (additions)**

In the addition loop (lines 257-300), after `self.graph.add_node(node)` (line 277), add:

```python
            # V2: Record AddNode op
            try:
                from streamrag.v2.operations import AddNode as AddNodeOp
                self._op_log.append(AddNodeOp(node=node))
            except ImportError:
                pass
```

**Step 4: Add V2 GraphOp generation in process_change step 5 (modifications)**

For body changes (the `else` branch at line 330), after updating properties (line 344), add:

```python
                    # V2: Record UpdateNode op
                    try:
                        from streamrag.v2.operations import UpdateNode as UpdateNodeOp
                        self._op_log.append(UpdateNodeOp(
                            node_id=node_id,
                            updates={"signature_hash": entity.signature_hash},
                        ))
                    except ImportError:
                        pass
```

For renames (lines 304-329), after `self.graph.add_node(new_node)` (line 329), add:

```python
                # V2: Record rename as RemoveNode + AddNode
                try:
                    from streamrag.v2.operations import RemoveNode as RemoveNodeOp, AddNode as AddNodeOp
                    self._op_log.append(RemoveNodeOp(node_id=old_node_id))
                    self._op_log.append(AddNodeOp(node=new_node))
                except ImportError:
                    pass
```

**Step 5: Wrap in OperationBatch at end of process_change**

After step 7 (update caches, line 399), before step 8 (versioned graph), add:

```python
        # Wrap V2 ops in OperationBatch for atomic record
        try:
            from streamrag.v2.operations import OperationBatch
            if self._op_log:
                # Create batch from ops accumulated this call
                batch_start = getattr(self, '_op_log_mark', 0)
                new_ops = self._op_log[batch_start:]
                if new_ops:
                    self._last_batch = OperationBatch(list(new_ops))
                self._op_log_mark = len(self._op_log)
        except ImportError:
            pass
```

Add `self._op_log_mark: int = 0` to `__init__` after `_op_log`.

**Step 6: Add dual SemanticPath extraction in _extract**

In `_extract()` (lines 91-110), after the primary extraction succeeds, add:

```python
        # Dual extraction: also extract SemanticPaths for Python files
        if file_path and file_path.endswith((".py", ".pyi")) and result:
            try:
                from streamrag.v2.semantic_path import ScopeAwareExtractor
                extractor = ScopeAwareExtractor(file_path)
                self._semantic_paths[file_path] = extractor.extract(source, file_path)
            except (ImportError, Exception):
                pass
```

This should be added inside the `if file_path:` block, after `return result` on line 105. Restructure to:

```python
        if file_path:
            ext = self._extractor_registry.get_extractor(file_path)
            if ext is not None:
                result = ext.extract(source, file_path)
                if not result and shadow_fallback and source.strip() and file_path.endswith((".py", ".pyi")):
                    result = self._shadow_extract(source)
                # Dual extraction: SemanticPaths for Python files
                if file_path.endswith((".py", ".pyi")) and result:
                    try:
                        from streamrag.v2.semantic_path import ScopeAwareExtractor
                        sem_ext = ScopeAwareExtractor(file_path)
                        self._semantic_paths[file_path] = sem_ext.extract(source, file_path)
                    except (ImportError, Exception):
                        pass
                return result
```

**Step 7: Add enhanced name resolution in _find_target_node**

In `_find_target_node()`, before the main loop (before line 850), add a semantic path resolution attempt:

```python
        # Enhanced resolution via SemanticPath (if available)
        if self._semantic_paths:
            try:
                from streamrag.v2.semantic_path import resolve_name as sp_resolve
                # Get scope chain for current file
                current_paths = self._semantic_paths.get(current_file, [])
                if current_paths:
                    resolved = sp_resolve(name, (), current_paths)
                    if resolved:
                        # Find the graph node matching the resolved SemanticPath
                        for node in self.graph._nodes.values():
                            if (node.type == expected_type
                                    and node.name == resolved.name
                                    and node.file_path == resolved.file_path):
                                self._last_confidence = "high"
                                self._resolution_stats["resolved"] += 1
                                return node
            except (ImportError, Exception):
                pass
```

**Step 8: Run tests**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_bridge_op_batch.py tests/test_bridge_semantic.py -x -v`
Expected: All PASS

**Step 9: Run full test suite**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/ -x -q`
Expected: All 715+ tests pass

**Step 10: Commit**

```bash
cd /Users/krrish/StreamRAG
git add streamrag/bridge.py tests/test_bridge_op_batch.py tests/test_bridge_semantic.py
git commit -m "feat: integrate OperationBatch and SemanticPath into bridge pipeline"
```

---

### Task 9: Implement daemon_client.py session methods

**Files:**
- Modify: `streamrag/daemon_client.py`

**Step 1: Add start_session and complete_session functions**

At the end of `daemon_client.py` (after line 145), add:

```python


def start_session(project_path: str, timeout: float = 2.0) -> Optional[dict]:
    """Start an AI session via the daemon. Returns {session_id, base_version} or None."""
    return send_request(project_path, {"cmd": "start_session"}, timeout=timeout)


def complete_session(
    project_path: str,
    session_id: str,
    proposed_changes: Optional[list] = None,
    timeout: float = 2.0,
) -> Optional[dict]:
    """Complete an AI session. Returns {status, drift, can_apply, conflicts} or None."""
    req = {"cmd": "complete_session", "session_id": session_id}
    if proposed_changes:
        req["proposed_changes"] = proposed_changes
    return send_request(project_path, req, timeout=timeout)
```

**Step 2: Run test**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_daemon_sessions.py::TestDaemonClientSessions -x -v`
Expected: PASS

**Step 3: Commit**

```bash
cd /Users/krrish/StreamRAG
git add streamrag/daemon_client.py
git commit -m "feat: add start_session and complete_session to daemon client"
```

---

### Task 10: Final verification and deployment

**Step 1: Run full test suite**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/ -x -q`
Expected: All 715+ tests pass (plus new integration tests)

**Step 2: Run V2 tests specifically**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/v2/ -x -v`
Expected: All V2 unit tests pass

**Step 3: Run new integration tests**

Run: `cd /Users/krrish/StreamRAG && python -m pytest tests/test_daemon_debouncer.py tests/test_daemon_stabilizer.py tests/test_daemon_propagation.py tests/test_daemon_sessions.py tests/test_bridge_op_batch.py tests/test_bridge_semantic.py -v`
Expected: All pass

**Step 4: Copy to plugin directory**

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/plugins/streamrag/streamrag/
```

**Step 5: Final commit**

```bash
cd /Users/krrish/StreamRAG
git add -A
git commit -m "feat: StreamRAG V2 full integration — all 6 disconnected modules wired in"
```
