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
