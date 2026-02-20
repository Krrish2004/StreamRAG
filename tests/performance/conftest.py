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
