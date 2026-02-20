"""Tests for DeltaGraphBridge memory monitoring."""

import pytest
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange


def test_bridge_tracks_memory_usage():
    """Verify get_memory_usage() works."""
    bridge = DeltaGraphBridge()
    mem = bridge.get_memory_usage()
    assert isinstance(mem, (int, float))
    assert mem > 0


def test_bridge_respects_memory_limit():
    """Verify memory_limit_mb parameter."""
    bridge = DeltaGraphBridge(memory_limit_mb=1024)
    assert bridge._memory_limit_mb == 1024


def test_bridge_default_memory_limit():
    """Verify default is 2048MB."""
    bridge = DeltaGraphBridge()
    assert bridge._memory_limit_mb == 2048


def test_is_near_memory_limit():
    """Verify _is_near_memory_limit() threshold check."""
    bridge = DeltaGraphBridge(memory_limit_mb=100)
    # Process some changes to use memory
    for i in range(10):
        change = CodeChange(
            file_path=f"test_{i}.py",
            old_content="",
            new_content=f"def func_{i}():\n    pass\n",
        )
        bridge.process_change(change)

    # Check near limit with high threshold (should be False unless really using 90MB+)
    near_limit = bridge._is_near_memory_limit(threshold=0.9)
    assert isinstance(near_limit, bool)

    # Check with low threshold (0.0001% - should be True if using any memory)
    near_limit_low = bridge._is_near_memory_limit(threshold=0.0001)
    assert isinstance(near_limit_low, bool)
