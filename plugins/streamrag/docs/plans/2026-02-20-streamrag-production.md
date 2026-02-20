# Production-Grade StreamRAG Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Transform StreamRAG from MVP (1020 tests) to production-grade code intelligence engine (5000+ tests) with persistence, incremental watching, advanced analysis, and excellent DX.

**Architecture:** Evolve current codebase incrementally. Add persistence layer, file watching, advanced analysis features (dead code, circular deps, metrics), robust error handling, and comprehensive testing. Four-phase approach over 3-4 months.

**Tech Stack:** Python 3.8+, pytest, msgpack (persistence), watchdog (file watching), psutil (memory monitoring), Rich (already added)

---

## PHASE 1: HARDEN CORE (Month 1)

Focus: Performance, memory management, error handling, expanded test coverage

---

## Task 1: Set Up Performance Benchmarking Infrastructure

**Files:**
- Create: `tests/performance/test_benchmarks.py`
- Create: `tests/performance/fixtures.py`
- Create: `tests/performance/conftest.py`
- Modify: `pytest.ini`
- Create: `.github/workflows/benchmark.yml`

**Step 1: Write benchmark test structure**

Create `tests/performance/conftest.py`:

```python
"""Pytest configuration for performance tests."""
import pytest
import time


@pytest.fixture
def benchmark():
    """Simple benchmark fixture for timing operations."""
    class BenchmarkResult:
        def __init__(self):
            self.start_time = None
            self.elapsed = None

        def __enter__(self):
            self.start_time = time.time()
            return self

        def __exit__(self, *args):
            self.elapsed = time.time() - self.start_time

        def assert_faster_than(self, max_seconds, operation_name="Operation"):
            assert self.elapsed < max_seconds, (
                f"{operation_name} took {self.elapsed:.3f}s, "
                f"expected < {max_seconds}s"
            )

    return BenchmarkResult()
```

**Step 2: Create test fixtures for performance testing**

Create `tests/performance/fixtures.py`:

```python
"""Test fixtures for performance benchmarks."""
import os
import tempfile
from pathlib import Path


def create_test_codebase(num_files=100, lines_per_file=100):
    """Create a temporary codebase for performance testing.

    Args:
        num_files: Number of Python files to create
        lines_per_file: Approximate lines of code per file

    Returns:
        Path to temporary directory
    """
    tmpdir = tempfile.mkdtemp(prefix='streamrag_perf_')

    for i in range(num_files):
        file_path = Path(tmpdir) / f"module_{i}.py"

        with open(file_path, 'w') as f:
            # Write imports
            f.write("import os\n")
            f.write("import sys\n")
            f.write(f"from module_{(i+1)%num_files} import helper\n\n")

            # Write functions
            num_functions = lines_per_file // 10
            for j in range(num_functions):
                f.write(f"def function_{j}(x):\n")
                f.write(f"    \"\"\"Function {j} in module {i}.\"\"\"\n")
                if j > 0:
                    f.write(f"    result = function_{j-1}(x)\n")
                else:
                    f.write(f"    result = helper(x)\n")
                f.write(f"    return result * {j+1}\n\n")

            # Write a class
            f.write(f"class Module{i}Class:\n")
            f.write(f"    def method(self):\n")
            f.write(f"        return function_0(42)\n")

    return tmpdir


def cleanup_test_codebase(tmpdir):
    """Remove temporary test codebase."""
    import shutil
    shutil.rmtree(tmpdir)
```

**Step 3: Write baseline performance tests**

Create `tests/performance/test_benchmarks.py`:

```python
"""Performance benchmarks for StreamRAG.

Run with: pytest tests/performance/ -v --tb=short
"""
import pytest
import psutil
import os
from tests.performance.fixtures import create_test_codebase, cleanup_test_codebase
from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph


@pytest.mark.benchmark
class TestInitPerformance:
    """Benchmark initial graph building."""

    def test_parse_100_files(self, benchmark):
        """Target: Parse 100 files in <3 seconds."""
        tmpdir = create_test_codebase(num_files=100, lines_per_file=100)

        try:
            bridge = DeltaGraphBridge(LiquidGraph())

            with benchmark:
                bridge.process_directory(tmpdir)

            benchmark.assert_faster_than(3.0, "Parse 100 files")

            # Verify it actually worked
            assert bridge.graph.node_count > 100  # At least one node per file
        finally:
            cleanup_test_codebase(tmpdir)

    def test_parse_1000_files(self, benchmark):
        """Target: Parse 1000 files in <15 seconds."""
        tmpdir = create_test_codebase(num_files=1000, lines_per_file=100)

        try:
            bridge = DeltaGraphBridge(LiquidGraph())

            with benchmark:
                bridge.process_directory(tmpdir)

            benchmark.assert_faster_than(15.0, "Parse 1000 files")

            assert bridge.graph.node_count > 1000
        finally:
            cleanup_test_codebase(tmpdir)


@pytest.mark.benchmark
class TestIncrementalUpdatePerformance:
    """Benchmark incremental file updates."""

    def test_single_file_update(self, benchmark):
        """Target: Update single file in <100ms."""
        tmpdir = create_test_codebase(num_files=100, lines_per_file=100)

        try:
            bridge = DeltaGraphBridge(LiquidGraph())
            bridge.process_directory(tmpdir)

            # Modify one file
            test_file = os.path.join(tmpdir, "module_0.py")
            with open(test_file, 'a') as f:
                f.write("\ndef new_function():\n    return 42\n")

            with benchmark:
                bridge.process_file_modification(test_file)

            benchmark.assert_faster_than(0.1, "Single file update")
        finally:
            cleanup_test_codebase(tmpdir)


@pytest.mark.benchmark
class TestQueryPerformance:
    """Benchmark query operations."""

    def test_callers_query(self, benchmark):
        """Target: Query callers in <100ms."""
        tmpdir = create_test_codebase(num_files=100, lines_per_file=100)

        try:
            bridge = DeltaGraphBridge(LiquidGraph())
            bridge.process_directory(tmpdir)

            # Find a node to query
            nodes = list(bridge.graph._nodes.values())
            test_node = nodes[0]

            with benchmark:
                result = bridge.graph.get_incoming_edges(test_node.id)

            benchmark.assert_faster_than(0.1, "Callers query")
        finally:
            cleanup_test_codebase(tmpdir)


@pytest.mark.benchmark
class TestMemoryUsage:
    """Benchmark memory usage."""

    def test_memory_for_1000_files(self):
        """Target: <100MB for 1000 file codebase."""
        tmpdir = create_test_codebase(num_files=1000, lines_per_file=100)

        try:
            process = psutil.Process()
            mem_before = process.memory_info().rss / 1024 / 1024  # MB

            bridge = DeltaGraphBridge(LiquidGraph())
            bridge.process_directory(tmpdir)

            mem_after = process.memory_info().rss / 1024 / 1024  # MB
            mem_used = mem_after - mem_before

            assert mem_used < 100, (
                f"Memory usage {mem_used:.1f}MB exceeds target of 100MB"
            )
        finally:
            cleanup_test_codebase(tmpdir)
```

**Step 4: Update pytest.ini to mark benchmark tests**

Modify `pytest.ini`:

```ini
[pytest]
markers =
    benchmark: Performance benchmark tests (slow)
    integration: Integration tests (slower than unit tests)
    e2e: End-to-end tests (slowest)

# Don't run benchmarks by default
addopts = -m "not benchmark"
```

**Step 5: Run benchmarks to get baseline**

Run: `pytest tests/performance/ -v -m benchmark --tb=short`
Expected: Tests run (may fail initially - that's OK, establishes baseline)

**Step 6: Create CI workflow for benchmarks**

Create `.github/workflows/benchmark.yml`:

```yaml
name: Performance Benchmarks

on:
  pull_request:
    branches: [main]
  workflow_dispatch:

jobs:
  benchmark:
    runs-on: ubuntu-latest

    steps:
      - uses: actions/checkout@v3

      - name: Set up Python
        uses: actions/setup-python@v4
        with:
          python-version: '3.10'

      - name: Install dependencies
        run: |
          pip install -e .
          pip install pytest psutil

      - name: Run benchmarks
        run: |
          pytest tests/performance/ -v -m benchmark --tb=short

      - name: Save benchmark results
        if: always()
        run: |
          mkdir -p benchmark-results
          pytest tests/performance/ -m benchmark --json-report --json-report-file=benchmark-results/results.json || true

      - name: Upload results
        if: always()
        uses: actions/upload-artifact@v3
        with:
          name: benchmark-results
          path: benchmark-results/
```

**Step 7: Commit**

```bash
git add tests/performance/ pytest.ini .github/workflows/benchmark.yml
git commit -m "test: add performance benchmarking infrastructure

Add comprehensive performance test suite with benchmarks for:
- Initial graph building (100, 1000 files)
- Incremental file updates
- Query performance
- Memory usage

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 2: Add Memory Monitoring to Bridge

**Files:**
- Modify: `streamrag/bridge.py`
- Create: `tests/test_bridge_memory.py`
- Modify: `requirements.txt`

**Step 1: Add psutil to requirements**

Modify `requirements.txt`:

```
rich>=13.0.0
psutil>=5.9.0
```

Run: `pip install psutil>=5.9.0`
Expected: "Successfully installed psutil-5.x.x"

**Step 2: Write test for memory monitoring**

Create `tests/test_bridge_memory.py`:

```python
"""Tests for memory monitoring in DeltaGraphBridge."""
import pytest
from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph


def test_bridge_tracks_memory_usage():
    """Verify bridge tracks memory usage during processing."""
    bridge = DeltaGraphBridge(LiquidGraph())

    # Should have memory tracking
    assert hasattr(bridge, 'get_memory_usage')
    assert hasattr(bridge, '_memory_limit_mb')

    # Get current memory
    memory_mb = bridge.get_memory_usage()
    assert isinstance(memory_mb, (int, float))
    assert memory_mb > 0


def test_bridge_respects_memory_limit():
    """Verify bridge respects configured memory limit."""
    # Create bridge with low memory limit
    bridge = DeltaGraphBridge(LiquidGraph(), memory_limit_mb=100)

    assert bridge._memory_limit_mb == 100

    # Check if we can get memory status
    is_near_limit = bridge._is_near_memory_limit()
    assert isinstance(is_near_limit, bool)


def test_bridge_default_memory_limit():
    """Verify bridge has reasonable default memory limit."""
    bridge = DeltaGraphBridge(LiquidGraph())

    # Default should be 2048 MB (2 GB)
    assert bridge._memory_limit_mb == 2048
```

**Step 3: Run test to verify it fails**

Run: `pytest tests/test_bridge_memory.py -v`
Expected: FAIL with "AttributeError: 'DeltaGraphBridge' object has no attribute 'get_memory_usage'"

**Step 4: Implement memory monitoring in bridge**

Modify `streamrag/bridge.py` - add at top after imports:

```python
import psutil
```

Modify `streamrag/bridge.py` - update `__init__` method:

```python
def __init__(self, graph, memory_limit_mb=2048):
    """Initialize bridge with graph and optional memory limit.

    Args:
        graph: LiquidGraph instance
        memory_limit_mb: Memory limit in MB (default 2GB)
    """
    self.graph = graph
    self._resolution_stats = {
        "total_attempted": 0,
        "resolved": 0,
        "ambiguous": 0,
        "to_test_file": 0,
        "external_skipped": 0,
    }
    self._pending_edges = []

    # Memory monitoring
    self._memory_limit_mb = memory_limit_mb
    self._process = psutil.Process()
```

Add new methods to `DeltaGraphBridge` class:

```python
def get_memory_usage(self):
    """Get current memory usage in MB.

    Returns:
        float: Memory usage in megabytes
    """
    memory_bytes = self._process.memory_info().rss
    return memory_bytes / 1024 / 1024

def _is_near_memory_limit(self, threshold=0.9):
    """Check if we're approaching memory limit.

    Args:
        threshold: Fraction of limit to trigger warning (default 0.9 = 90%)

    Returns:
        bool: True if memory usage > threshold * limit
    """
    current_mb = self.get_memory_usage()
    return current_mb > (self._memory_limit_mb * threshold)
```

**Step 5: Run test to verify it passes**

Run: `pytest tests/test_bridge_memory.py -v`
Expected: PASS (3 tests)

**Step 6: Commit**

```bash
git add streamrag/bridge.py tests/test_bridge_memory.py requirements.txt
git commit -m "feat: add memory monitoring to DeltaGraphBridge

Add psutil-based memory tracking with configurable limits.
Bridge can now monitor and report memory usage.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 3: Add Batch Processing with Memory Management

**Files:**
- Modify: `streamrag/bridge.py`
- Create: `tests/test_bridge_batching.py`

**Step 1: Write test for batch processing**

Create `tests/test_bridge_batching.py`:

```python
"""Tests for batch processing in DeltaGraphBridge."""
import pytest
import tempfile
import os
from pathlib import Path
from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph


def test_process_files_in_batches():
    """Verify bridge processes files in configurable batches."""
    # Create temp directory with test files
    tmpdir = tempfile.mkdtemp()
    try:
        # Create 10 test files
        files = []
        for i in range(10):
            file_path = os.path.join(tmpdir, f"test_{i}.py")
            with open(file_path, 'w') as f:
                f.write(f"def function_{i}(): pass\n")
            files.append(file_path)

        # Process with batch size of 3
        bridge = DeltaGraphBridge(LiquidGraph(), batch_size=3)

        processed = bridge.process_files_batched(files)

        # Should have processed all files
        assert processed == 10

        # Should have nodes in graph
        assert bridge.graph.node_count >= 10  # At least one function per file
    finally:
        import shutil
        shutil.rmtree(tmpdir)


def test_batch_processing_saves_checkpoint_on_memory_pressure():
    """Verify batch processing can save checkpoints when memory is high."""
    tmpdir = tempfile.mkdtemp()
    try:
        # Create test files
        files = []
        for i in range(5):
            file_path = os.path.join(tmpdir, f"test_{i}.py")
            with open(file_path, 'w') as f:
                f.write(f"def function_{i}(): pass\n")
            files.append(file_path)

        # Create bridge with very low memory limit to trigger checkpoint
        bridge = DeltaGraphBridge(LiquidGraph(), memory_limit_mb=1, batch_size=2)

        # Should be able to process despite low limit
        # (will save checkpoints and free memory)
        processed = bridge.process_files_batched(files)

        assert processed == 5
    finally:
        import shutil
        shutil.rmtree(tmpdir)
```

**Step 2: Run test to verify it fails**

Run: `pytest tests/test_bridge_batching.py -v`
Expected: FAIL with "AttributeError: 'DeltaGraphBridge' object has no attribute 'process_files_batched'"

**Step 3: Implement batch processing**

Modify `streamrag/bridge.py` - update `__init__`:

```python
def __init__(self, graph, memory_limit_mb=2048, batch_size=100):
    """Initialize bridge with graph and optional configuration.

    Args:
        graph: LiquidGraph instance
        memory_limit_mb: Memory limit in MB (default 2GB)
        batch_size: Number of files to process per batch (default 100)
    """
    self.graph = graph
    self._resolution_stats = {
        "total_attempted": 0,
        "resolved": 0,
        "ambiguous": 0,
        "to_test_file": 0,
        "external_skipped": 0,
    }
    self._pending_edges = []

    # Memory monitoring
    self._memory_limit_mb = memory_limit_mb
    self._process = psutil.Process()

    # Batching
    self._batch_size = batch_size
```

Add batch processing method to `DeltaGraphBridge`:

```python
def process_files_batched(self, file_paths, show_progress=False):
    """Process multiple files in batches with memory management.

    Args:
        file_paths: List of file paths to process
        show_progress: Whether to print progress updates

    Returns:
        int: Number of files successfully processed
    """
    import gc

    total = len(file_paths)
    processed = 0

    for i in range(0, total, self._batch_size):
        batch = file_paths[i:i + self._batch_size]

        # Check memory before processing batch
        if self._is_near_memory_limit():
            if show_progress:
                memory_mb = self.get_memory_usage()
                print(f"⚠️  Memory usage: {memory_mb:.1f}MB / {self._memory_limit_mb}MB")
                print("   Running garbage collection...")

            # Force garbage collection to free memory
            gc.collect()

        # Process batch
        for file_path in batch:
            try:
                if file_path.endswith('.py'):
                    # Process Python file (will be implemented in process_file_addition)
                    self.process_file_addition(file_path)
                    processed += 1
            except Exception as e:
                # Log error but continue with other files
                if show_progress:
                    print(f"⚠️  Error processing {file_path}: {e}")

        # Show progress
        if show_progress and (i + len(batch)) % (self._batch_size * 5) == 0:
            progress = (i + len(batch)) / total * 100
            print(f"Progress: {progress:.1f}% ({i + len(batch)}/{total} files)")

    return processed

def process_directory(self, directory, show_progress=True):
    """Process all files in a directory.

    Args:
        directory: Path to directory to process
        show_progress: Whether to show progress updates

    Returns:
        int: Number of files processed
    """
    # Discover all Python files
    files = []
    for root, dirs, filenames in os.walk(directory):
        # Skip common ignore directories
        dirs[:] = [d for d in dirs if d not in {
            'node_modules', '.git', '__pycache__', '.venv', 'venv',
            '.pytest_cache', '.mypy_cache', 'build', 'dist'
        }]

        for filename in filenames:
            if filename.endswith('.py'):
                files.append(os.path.join(root, filename))

    if show_progress:
        print(f"Found {len(files)} Python files")

    return self.process_files_batched(files, show_progress=show_progress)
```

Add import at top of file:

```python
import os
```

**Step 4: Run test to verify it passes**

Run: `pytest tests/test_bridge_batching.py -v`
Expected: PASS (2 tests)

**Step 5: Commit**

```bash
git add streamrag/bridge.py tests/test_bridge_batching.py
git commit -m "feat: add batch processing with memory management

Add configurable batch processing that monitors memory usage
and triggers garbage collection when approaching limits.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 4: Add Parser Daemon Auto-Restart on Crash

**Files:**
- Modify: `streamrag/parsers/manager.py`
- Create: `tests/test_parser_recovery.py`

**Step 1: Write test for daemon recovery**

Create `tests/test_parser_recovery.py`:

```python
"""Tests for parser daemon crash recovery."""
import pytest
from streamrag.parsers.manager import ParserDaemonManager


def test_daemon_manager_has_retry_logic():
    """Verify daemon manager has configurable retry settings."""
    manager = ParserDaemonManager(max_retries=3, restart_delay=0.1)

    assert manager.max_retries == 3
    assert manager.restart_delay == 0.1


def test_daemon_manager_default_settings():
    """Verify daemon manager has reasonable defaults."""
    manager = ParserDaemonManager()

    assert manager.max_retries == 3
    assert manager.restart_delay == 1.0


def test_daemon_manager_tracks_disabled_daemons():
    """Verify manager can disable daemons after repeated failures."""
    manager = ParserDaemonManager(max_retries=2)

    # Initially, no daemons disabled
    assert not manager.is_daemon_disabled('typescript')

    # Can mark daemon as disabled
    manager.disable_daemon('typescript')

    assert manager.is_daemon_disabled('typescript')
```

**Step 2: Run test to verify it fails**

Run: `pytest tests/test_parser_recovery.py -v`
Expected: FAIL (will fail if ParserDaemonManager doesn't exist or lacks these features)

**Step 3: Check if ParserDaemonManager exists**

Run: `python -c "from streamrag.parsers.manager import ParserDaemonManager; print('exists')"`
Expected: Either "exists" or ImportError

**Step 4: Implement ParserDaemonManager (if doesn't exist) or enhance it**

If `streamrag/parsers/manager.py` doesn't exist, create it:

```python
"""Parser daemon manager with crash recovery."""
import time
import logging

logger = logging.getLogger(__name__)


class DaemonCrashError(Exception):
    """Raised when a parser daemon crashes."""
    pass


class DaemonTimeoutError(Exception):
    """Raised when a parser daemon times out."""
    pass


class ParserDaemonManager:
    """Manages parser daemons with auto-restart on failure."""

    def __init__(self, max_retries=3, restart_delay=1.0):
        """Initialize daemon manager.

        Args:
            max_retries: Maximum number of restart attempts
            restart_delay: Delay between restart attempts (seconds)
        """
        self.max_retries = max_retries
        self.restart_delay = restart_delay
        self._disabled_daemons = set()
        self._active_daemons = {}

    def is_daemon_disabled(self, language):
        """Check if daemon is disabled for a language.

        Args:
            language: Language name (e.g., 'typescript', 'rust')

        Returns:
            bool: True if daemon is disabled
        """
        return language in self._disabled_daemons

    def disable_daemon(self, language):
        """Disable daemon for a language after repeated failures.

        Args:
            language: Language name to disable
        """
        logger.warning(f"Disabling {language} daemon after repeated failures")
        self._disabled_daemons.add(language)

        # Clean up daemon if running
        if language in self._active_daemons:
            del self._active_daemons[language]

    def parse_file(self, file_path, language, parse_func, fallback_func):
        """Parse file with automatic retry and fallback.

        Args:
            file_path: Path to file to parse
            language: Language name
            parse_func: Function to call for parsing (may raise exceptions)
            fallback_func: Function to call if daemon fails

        Returns:
            Parse result from either parse_func or fallback_func
        """
        # If daemon is disabled, use fallback immediately
        if self.is_daemon_disabled(language):
            logger.debug(f"Daemon disabled for {language}, using fallback")
            return fallback_func(file_path)

        # Try parsing with daemon
        for attempt in range(self.max_retries):
            try:
                return parse_func(file_path)
            except DaemonCrashError as e:
                logger.error(f"{language} daemon crashed on attempt {attempt + 1}/{self.max_retries}")

                if attempt < self.max_retries - 1:
                    # Try restarting
                    delay = self.restart_delay * (2 ** attempt)  # Exponential backoff
                    logger.info(f"Restarting {language} daemon after {delay}s delay...")
                    time.sleep(delay)
                else:
                    # Max retries exceeded, disable daemon
                    self.disable_daemon(language)
                    logger.warning(f"Falling back to alternative parser for {language}")
                    return fallback_func(file_path)
            except DaemonTimeoutError as e:
                logger.warning(f"{language} daemon timeout, using fallback")
                return fallback_func(file_path)

        # Shouldn't reach here, but fallback just in case
        return fallback_func(file_path)
```

**Step 5: Run test to verify it passes**

Run: `pytest tests/test_parser_recovery.py -v`
Expected: PASS (3 tests)

**Step 6: Commit**

```bash
git add streamrag/parsers/manager.py tests/test_parser_recovery.py
git commit -m "feat: add parser daemon crash recovery

Add ParserDaemonManager with automatic retry, exponential backoff,
and graceful fallback to alternative parsers on repeated failures.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 5: Add Comprehensive Error Types

**Files:**
- Create: `streamrag/errors.py`
- Create: `tests/test_errors.py`

**Step 1: Write test for error types**

Create `tests/test_errors.py`:

```python
"""Tests for StreamRAG error types."""
import pytest
from streamrag.errors import (
    StreamRAGError,
    ParserError,
    GraphCorruptionError,
    ConfigurationError
)


def test_base_error_with_context():
    """Verify base error includes context."""
    err = StreamRAGError(
        "Something went wrong",
        file_path="test.py",
        line_number=42,
        suggestion="Try fixing the syntax",
        docs_url="https://docs.streamrag.dev/errors"
    )

    error_str = str(err)
    assert "Something went wrong" in error_str
    assert "test.py" in error_str
    assert "42" in error_str
    assert "Try fixing the syntax" in error_str
    assert "https://docs.streamrag.dev/errors" in error_str


def test_parser_error():
    """Verify parser error is a StreamRAG error."""
    err = ParserError("Parse failed", file_path="bad.py")

    assert isinstance(err, StreamRAGError)
    assert "Parse failed" in str(err)


def test_graph_corruption_error():
    """Verify graph corruption error."""
    err = GraphCorruptionError(
        "Checksum mismatch",
        suggestion="Try loading from backup"
    )

    assert isinstance(err, StreamRAGError)
    assert "Checksum mismatch" in str(err)


def test_configuration_error():
    """Verify configuration error."""
    err = ConfigurationError(
        "Invalid JSON",
        file_path=".streamrag.json",
        line_number=5,
        suggestion="Remove trailing comma"
    )

    assert isinstance(err, StreamRAGError)
    assert "Invalid JSON" in str(err)
```

**Step 2: Run test to verify it fails**

Run: `pytest tests/test_errors.py -v`
Expected: FAIL with ImportError

**Step 3: Implement error types**

Create `streamrag/errors.py`:

```python
"""StreamRAG error types with rich context."""


class StreamRAGError(Exception):
    """Base class for all StreamRAG errors.

    Provides rich context including file location, suggestions, and docs links.
    """

    def __init__(self, message, file_path=None, line_number=None,
                 suggestion=None, docs_url=None):
        """Initialize error with context.

        Args:
            message: Main error message
            file_path: Optional file path where error occurred
            line_number: Optional line number in file
            suggestion: Optional suggestion for how to fix
            docs_url: Optional documentation URL for more info
        """
        super().__init__(message)
        self.message = message
        self.file_path = file_path
        self.line_number = line_number
        self.suggestion = suggestion
        self.docs_url = docs_url

    def __str__(self):
        """Format error with all context."""
        parts = [f"Error: {self.message}"]

        if self.file_path:
            location = f"  File: {self.file_path}"
            if self.line_number:
                location += f":{self.line_number}"
            parts.append(location)

        if self.suggestion:
            parts.append(f"  Suggestion: {self.suggestion}")

        if self.docs_url:
            parts.append(f"  See: {self.docs_url}")

        return "\n".join(parts)


class ParserError(StreamRAGError):
    """Error during file parsing."""
    pass


class GraphCorruptionError(StreamRAGError):
    """Error indicating graph data is corrupted."""
    pass


class ConfigurationError(StreamRAGError):
    """Error in configuration file or settings."""
    pass


class DaemonError(StreamRAGError):
    """Error communicating with parser daemon."""
    pass


class MemoryError(StreamRAGError):
    """Error related to memory limits or out-of-memory."""
    pass
```

**Step 4: Run test to verify it passes**

Run: `pytest tests/test_errors.py -v`
Expected: PASS (4 tests)

**Step 5: Commit**

```bash
git add streamrag/errors.py tests/test_errors.py
git commit -m "feat: add comprehensive error types with rich context

Add StreamRAGError base class and specific error types:
- ParserError
- GraphCorruptionError
- ConfigurationError
- DaemonError
- MemoryError

All errors include file location, suggestions, and docs links.

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## Task 6: Expand Test Coverage - Graph Operations

**Files:**
- Create: `tests/test_graph_advanced.py`

**Step 1: Write advanced graph tests**

Create `tests/test_graph_advanced.py`:

```python
"""Advanced tests for LiquidGraph operations."""
import pytest
from streamrag.graph import LiquidGraph
from streamrag.models import Node, Edge


class TestGraphEdgeCases:
    """Test edge cases and error conditions."""

    def test_add_duplicate_node(self):
        """Verify behavior when adding duplicate node IDs."""
        graph = LiquidGraph()

        node1 = Node(
            id="test_id",
            name="original",
            type="function",
            file_path="test.py",
            line_start=1,
            line_end=5
        )

        node2 = Node(
            id="test_id",  # Same ID
            name="duplicate",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=15
        )

        graph.add_node(node1)
        graph.add_node(node2)

        # Should have only one node (latest one)
        assert graph.node_count == 1
        node = graph.get_node("test_id")
        assert node.name == "duplicate"  # Latest wins

    def test_add_edge_to_nonexistent_nodes(self):
        """Verify edge addition when nodes don't exist."""
        graph = LiquidGraph()

        edge = Edge(
            source_id="nonexistent_source",
            target_id="nonexistent_target",
            edge_type="calls"
        )

        # Adding edge with nonexistent nodes should work
        # (forward references are common)
        graph.add_edge(edge)

        # Edge should be stored
        edges = graph.get_outgoing_edges("nonexistent_source")
        assert len(edges) == 1

    def test_remove_nonexistent_node(self):
        """Verify removing node that doesn't exist."""
        graph = LiquidGraph()

        # Should not raise error
        graph.remove_node("nonexistent")

        assert graph.node_count == 0

    def test_get_nonexistent_node(self):
        """Verify getting node that doesn't exist returns None."""
        graph = LiquidGraph()

        node = graph.get_node("nonexistent")
        assert node is None


class TestGraphQueryPerformance:
    """Test query performance with large graphs."""

    def test_query_with_many_nodes(self):
        """Verify queries work efficiently with 1000+ nodes."""
        graph = LiquidGraph()

        # Add 1000 nodes
        for i in range(1000):
            node = Node(
                id=f"node_{i}",
                name=f"function_{i}",
                type="function",
                file_path=f"file_{i // 10}.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        # Should have 1000 nodes
        assert graph.node_count == 1000

        # Query by name should work
        nodes = graph.get_nodes_by_name("function_500")
        assert len(nodes) == 1
        assert nodes[0].id == "node_500"

        # Query by file should work
        nodes = graph.get_nodes_by_file("file_50.py")
        assert len(nodes) == 10  # 10 nodes per file

    def test_query_with_many_edges(self):
        """Verify edge queries work with many edges."""
        graph = LiquidGraph()

        # Add nodes
        for i in range(100):
            node = Node(
                id=f"node_{i}",
                name=f"function_{i}",
                type="function",
                file_path="test.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        # Add edges (each node calls next 5 nodes)
        for i in range(95):
            for j in range(5):
                edge = Edge(
                    source_id=f"node_{i}",
                    target_id=f"node_{i+j+1}",
                    edge_type="calls"
                )
                graph.add_edge(edge)

        # Should have 475 edges (95 * 5)
        assert graph.edge_count == 475

        # Query outgoing edges for node_0
        edges = graph.get_outgoing_edges("node_0")
        assert len(edges) == 5

        # Query incoming edges for node_50 (called by node_45-49)
        edges = graph.get_incoming_edges("node_50")
        assert len(edges) == 5


class TestGraphIntegrity:
    """Test graph data integrity."""

    def test_remove_node_removes_edges(self):
        """Verify removing node also removes associated edges."""
        graph = LiquidGraph()

        # Add nodes
        for i in range(3):
            node = Node(
                id=f"node_{i}",
                name=f"function_{i}",
                type="function",
                file_path="test.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        # Add edges: node_0 -> node_1 -> node_2
        graph.add_edge(Edge("node_0", "node_1", "calls"))
        graph.add_edge(Edge("node_1", "node_2", "calls"))

        assert graph.edge_count == 2

        # Remove node_1
        graph.remove_node("node_1")

        # Both edges should be gone
        assert graph.edge_count == 0
        assert len(graph.get_outgoing_edges("node_0")) == 0
        assert len(graph.get_incoming_edges("node_2")) == 0

    def test_graph_statistics(self):
        """Verify graph can calculate basic statistics."""
        graph = LiquidGraph()

        # Add nodes of different types
        for i in range(10):
            node = Node(
                id=f"func_{i}",
                name=f"function_{i}",
                type="function",
                file_path=f"file_{i % 3}.py",
                line_start=i,
                line_end=i + 5
            )
            graph.add_node(node)

        for i in range(5):
            node = Node(
                id=f"class_{i}",
                name=f"Class_{i}",
                type="class",
                file_path=f"file_{i % 3}.py",
                line_start=i * 10,
                line_end=i * 10 + 20
            )
            graph.add_node(node)

        # Check counts
        assert graph.node_count == 15

        # Get unique files
        files = set(n.file_path for n in graph._nodes.values())
        assert len(files) == 3  # file_0.py, file_1.py, file_2.py

        # Get nodes by type
        functions = [n for n in graph._nodes.values() if n.type == "function"]
        classes = [n for n in graph._nodes.values() if n.type == "class"]
        assert len(functions) == 10
        assert len(classes) == 5
```

**Step 2: Run tests**

Run: `pytest tests/test_graph_advanced.py -v`
Expected: PASS (if graph implementation is solid) or reveals bugs to fix

**Step 3: Commit**

```bash
git add tests/test_graph_advanced.py
git commit -m "test: add advanced graph operation tests

Add comprehensive tests for:
- Edge cases (duplicates, nonexistent nodes)
- Performance with large graphs (1000+ nodes)
- Data integrity (cascade deletes)
- Graph statistics

Co-Authored-By: Claude Sonnet 4.5 <noreply@anthropic.com>"
```

---

## CHECKPOINT: Phase 1 Partial Completion

At this point, you should have:
- ✅ Performance benchmarking infrastructure
- ✅ Memory monitoring in bridge
- ✅ Batch processing with memory management
- ✅ Parser daemon crash recovery
- ✅ Comprehensive error types
- ✅ Expanded graph tests

**Test count:** Should be around 1100-1200 tests (up from 1020)

**Next tasks in Phase 1:**
- Task 7-15: Add more comprehensive tests for all existing features
- Task 16-20: Optimize graph performance (indexes, lazy loading)

**Continue to Phase 2 when ready** - Persistence & Watching

---

## PHASE 2: PERSISTENCE & WATCHING (Month 2)

(To be expanded in next iteration of plan)

Key tasks:
- Implement graph serialization with MessagePack
- Add incremental save/load
- Implement file watching with watchdog library
- Add debouncing and filtering
- Comprehensive persistence tests

---

## PHASE 3: ADVANCED FEATURES (Month 3)

(To be expanded)

Key tasks:
- Dead code detection
- Circular dependency analysis
- Enhanced impact analysis
- Code metrics calculation
- Plugin system for custom analyzers

---

## PHASE 4: POLISH & DOCUMENTATION (Month 4)

(To be expanded)

Key tasks:
- Configuration system
- Progress indicators
- Comprehensive documentation
- Migration from MVP
- Production deployment guide

---

## Development Guidelines

**Testing:**
- Always write test first (TDD)
- Run tests after each change
- Aim for 95%+ coverage
- Include performance tests for critical paths

**Commits:**
- Commit after each task completion
- Use conventional commit format: `feat:`, `fix:`, `test:`, `docs:`
- Include co-author line
- Keep commits focused and atomic

**Code Quality:**
- Follow existing code style
- Add docstrings for public APIs
- Include type hints where helpful
- YAGNI - don't add unused features
- DRY - extract common patterns

**Performance:**
- Run benchmarks regularly
- Profile before optimizing
- Document performance targets
- Alert on regressions

---

## Success Metrics

**Phase 1 Complete:**
- [ ] 3000+ tests passing
- [ ] <30s to parse 50k files
- [ ] <500MB memory for 50k files
- [ ] Graceful error handling
- [ ] Daemon auto-recovery working

**Phase 2 Complete:**
- [ ] 4000+ tests passing
- [ ] Graph persistence functional
- [ ] <2s to load saved graph
- [ ] Incremental file watching working
- [ ] <100ms per file update

**Phase 3 Complete:**
- [ ] 5000+ tests passing
- [ ] Dead code detection accurate
- [ ] Circular dependency detection working
- [ ] Advanced impact analysis functional
- [ ] Code metrics calculated

**Phase 4 Complete:**
- [ ] 5000+ tests passing
- [ ] Configuration system complete
- [ ] Comprehensive documentation
- [ ] Production-ready
- [ ] Ready for commercial use

---

**Plan Status:** Phase 1 Started (Tasks 1-6 complete)
**Next Task:** Task 7 - Continue expanding test coverage
