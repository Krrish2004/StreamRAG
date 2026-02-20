"""Performance benchmarks for StreamRAG."""
import pytest
import tracemalloc
from pathlib import Path

from streamrag.bridge import DeltaGraphBridge
from streamrag.graph import LiquidGraph
from streamrag.models import CodeChange

from .fixtures import (
    create_test_codebase,
    create_python_codebase,
    create_rust_codebase,
    cleanup_test_codebase,
    get_file_paths,
    create_python_file,
)


pytestmark = pytest.mark.benchmark


class TestInitPerformance:
    """Benchmarks for initial graph construction."""

    def test_parse_100_files(self, benchmark):
        """Build graph from 100 Python files."""
        tmpdir = create_test_codebase(num_files=100, lines_per_file=100)
        try:
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            with benchmark:
                for file_path in file_paths:
                    content = file_path.read_text()
                    change = CodeChange(
                        file_path=str(file_path),
                        old_content="",
                        new_content=content,
                    )
                    bridge.process_change(change)

            benchmark.assert_faster_than(3.0, "Build graph (100 files)")
            assert len(graph.get_all_nodes()) > 0, "Graph should contain nodes"
        finally:
            cleanup_test_codebase(tmpdir)

    def test_parse_1000_files(self, benchmark):
        """Build graph from 1000 Python files."""
        tmpdir = create_test_codebase(num_files=1000, lines_per_file=100)
        try:
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            with benchmark:
                for file_path in file_paths:
                    content = file_path.read_text()
                    change = CodeChange(
                        file_path=str(file_path),
                        old_content="",
                        new_content=content,
                    )
                    bridge.process_change(change)

            benchmark.assert_faster_than(30.0, "Build graph (1000 files)")
            assert len(graph.get_all_nodes()) > 0, "Graph should contain nodes"
        finally:
            cleanup_test_codebase(tmpdir)

    def test_build_100_rust_files(self, benchmark):
        """Build graph from 100 Rust files."""
        tmpdir = create_rust_codebase(num_files=100, functions_per_file=5)
        try:
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".rs")

            with benchmark:
                for file_path in file_paths:
                    content = file_path.read_text()
                    change = CodeChange(
                        file_path=str(file_path),
                        old_content="",
                        new_content=content,
                    )
                    bridge.process_change(change)

            benchmark.assert_faster_than(3.0, "Build graph (100 Rust files)")
            assert len(graph.get_all_nodes()) > 0, "Graph should contain nodes"
        finally:
            cleanup_test_codebase(tmpdir)


class TestIncrementalUpdatePerformance:
    """Benchmarks for incremental file updates."""

    def test_single_file_update(self, benchmark):
        """Update a single file in an existing graph."""
        tmpdir = create_python_codebase(num_files=100, lines_per_file=100)
        try:
            # Build initial graph
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            for file_path in file_paths:
                content = file_path.read_text()
                change = CodeChange(
                    file_path=str(file_path),
                    old_content="",
                    new_content=content,
                )
                bridge.process_change(change)

            # Modify one file and benchmark the update
            target_file = file_paths[50]
            create_python_file(target_file, "module_50_updated", num_functions=10)
            new_content = target_file.read_text()

            with benchmark:
                old_content = bridge.get_file_content(str(target_file))
                change = CodeChange(
                    file_path=str(target_file),
                    old_content=old_content,
                    new_content=new_content,
                )
                bridge.process_change(change)

            benchmark.assert_faster_than(0.1, "Single file update")
        finally:
            cleanup_test_codebase(tmpdir)

    def test_batch_updates_10_files(self, benchmark):
        """Update 10 files in an existing graph."""
        tmpdir = create_python_codebase(num_files=100, lines_per_file=100)
        try:
            # Build initial graph
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            for file_path in file_paths:
                content = file_path.read_text()
                change = CodeChange(
                    file_path=str(file_path),
                    old_content="",
                    new_content=content,
                )
                bridge.process_change(change)

            # Modify 10 files
            files_to_update = file_paths[40:50]
            for i, file_path in enumerate(files_to_update):
                create_python_file(file_path, f"module_{40+i}_updated", num_functions=10)

            with benchmark:
                for file_path in files_to_update:
                    content = file_path.read_text()
                    old_content = bridge.get_file_content(str(file_path))
                    change = CodeChange(
                        file_path=str(file_path),
                        old_content=old_content,
                        new_content=content,
                    )
                    bridge.process_change(change)

            benchmark.assert_faster_than(1.0, "Batch update (10 files)")
        finally:
            cleanup_test_codebase(tmpdir)


class TestQueryPerformance:
    """Benchmarks for graph query operations."""

    def test_callers_query(self, benchmark):
        """Query callers of a function in a large graph."""
        tmpdir = create_test_codebase(num_files=200, lines_per_file=100)
        try:
            # Build graph
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            for file_path in file_paths:
                content = file_path.read_text()
                change = CodeChange(
                    file_path=str(file_path),
                    old_content="",
                    new_content=content,
                )
                bridge.process_change(change)

            # Find a function node to query
            target_node = None
            for node in graph.get_all_nodes():
                if node.type == "function":
                    target_node = node.id
                    break

            assert target_node is not None, "Should find at least one function"

            with benchmark:
                # Get incoming edges to find callers
                callers = graph.get_incoming_edges(target_node)

            benchmark.assert_faster_than(0.1, "Find callers query")
        finally:
            cleanup_test_codebase(tmpdir)

    def test_find_callees_query(self, benchmark):
        """Query callees of a function in a large graph."""
        tmpdir = create_test_codebase(num_files=200, lines_per_file=100)
        try:
            # Build graph
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            for file_path in file_paths:
                content = file_path.read_text()
                change = CodeChange(
                    file_path=str(file_path),
                    old_content="",
                    new_content=content,
                )
                bridge.process_change(change)

            # Find a function node to query
            target_node = None
            for node in graph.get_all_nodes():
                if node.type == "function":
                    target_node = node.id
                    break

            assert target_node is not None, "Should find at least one function"

            with benchmark:
                # Get outgoing edges to find callees
                callees = graph.get_outgoing_edges(target_node)

            benchmark.assert_faster_than(0.1, "Find callees query")
        finally:
            cleanup_test_codebase(tmpdir)

    def test_nodes_by_type_query(self, benchmark):
        """Query all nodes of a specific type."""
        tmpdir = create_test_codebase(num_files=200, lines_per_file=100)
        try:
            # Build graph
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            for file_path in file_paths:
                content = file_path.read_text()
                change = CodeChange(
                    file_path=str(file_path),
                    old_content="",
                    new_content=content,
                )
                bridge.process_change(change)

            with benchmark:
                all_nodes = graph.get_all_nodes()
                functions = [node for node in all_nodes if node.type == "function"]

            benchmark.assert_faster_than(0.1, "Get nodes by type")
            assert len(functions) > 0, "Should find function nodes"
        finally:
            cleanup_test_codebase(tmpdir)


class TestMemoryUsage:
    """Benchmarks for memory consumption."""

    def test_memory_for_1000_files(self, benchmark):
        """Measure memory usage for 1000 file graph."""
        tmpdir = create_test_codebase(num_files=1000, lines_per_file=100)
        try:
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            # Start memory tracking
            tracemalloc.start()
            try:
                with benchmark:
                    for file_path in file_paths:
                        content = file_path.read_text()
                        change = CodeChange(
                            file_path=str(file_path),
                            old_content="",
                            new_content=content,
                        )
                        bridge.process_change(change)

                # Get memory usage
                current, peak = tracemalloc.get_traced_memory()

                # Convert to MB
                peak_mb = peak / (1024 * 1024)

                # Assert memory usage is reasonable (< 100MB for 1000 files)
                assert peak_mb < 100, (
                    f"Memory usage too high: {peak_mb:.2f}MB, expected < 100MB"
                )

                print(f"\nMemory usage: {peak_mb:.2f}MB")
            finally:
                tracemalloc.stop()
        finally:
            cleanup_test_codebase(tmpdir)

    def test_memory_incremental_updates(self, benchmark):
        """Ensure memory doesn't grow with incremental updates."""
        tmpdir = create_test_codebase(num_files=100, lines_per_file=100)
        try:
            # Build initial graph
            graph = LiquidGraph()
            bridge = DeltaGraphBridge(graph)
            file_paths = get_file_paths(tmpdir, ".py")

            for file_path in file_paths:
                content = file_path.read_text()
                change = CodeChange(
                    file_path=str(file_path),
                    old_content="",
                    new_content=content,
                )
                bridge.process_change(change)

            # Track memory for 100 updates to the same file
            tracemalloc.start()
            try:
                initial_snapshot = tracemalloc.take_snapshot()

                target_file = file_paths[50]
                with benchmark:
                    for i in range(100):
                        create_python_file(target_file, f"module_50_v{i}", num_functions=5)
                        content = target_file.read_text()
                        old_content = bridge.get_file_content(str(target_file))
                        change = CodeChange(
                            file_path=str(target_file),
                            old_content=old_content,
                            new_content=content,
                        )
                        bridge.process_change(change)

                final_snapshot = tracemalloc.take_snapshot()

                # Compare memory growth
                stats = final_snapshot.compare_to(initial_snapshot, "lineno")
                total_diff = sum(stat.size_diff for stat in stats)
                total_diff_mb = total_diff / (1024 * 1024)

                # Memory should not grow significantly (< 10MB for 100 updates)
                assert total_diff_mb < 10, (
                    f"Memory grew by {total_diff_mb:.2f}MB, expected < 10MB"
                )

                print(f"\nMemory growth: {total_diff_mb:.2f}MB")
            finally:
                tracemalloc.stop()
        finally:
            cleanup_test_codebase(tmpdir)
