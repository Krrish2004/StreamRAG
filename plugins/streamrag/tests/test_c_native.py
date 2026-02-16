"""Integration tests for the native C parser (via the Rust daemon).

These tests start the Rust parser daemon (streamrag-parser), send parse
requests for .c files via the NativeParserBridge, and verify extracted entities.
The daemon uses libclang for C parsing.
"""

import asyncio
import os
import subprocess
import tempfile
import time

import pytest

from streamrag.parsers.bridge import NativeParserBridge

# Path to the Rust daemon binary
_DAEMON_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "parsers", "rust", "target", "release", "streamrag-parser",
)
_SKIP = not os.path.exists(_DAEMON_PATH)

pytestmark = pytest.mark.skipif(_SKIP, reason="Rust parser daemon not built")


@pytest.fixture(scope="module")
def daemon():
    """Start the Rust parser daemon for the test module."""
    with tempfile.TemporaryDirectory() as tmpdir:
        sock_path = os.path.join(tmpdir, "c.sock")
        env = {
            "DYLD_LIBRARY_PATH": "/Library/Developer/CommandLineTools/usr/lib",
            "PATH": os.environ.get("PATH", ""),
        }
        proc = subprocess.Popen(
            [_DAEMON_PATH, "--socket", sock_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            env=env,
        )
        # Wait for socket to appear
        for _ in range(50):
            if os.path.exists(sock_path):
                break
            time.sleep(0.1)
        else:
            proc.kill()
            pytest.skip("Rust daemon failed to start")

        yield sock_path

        # Cleanup
        proc.terminate()
        try:
            proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            proc.kill()


@pytest.fixture
def bridge(daemon):
    """Create a bridge to the running daemon."""
    return NativeParserBridge(daemon, timeout=5.0)


# ---------------------------------------------------------------------------
# 1. Ping connectivity
# ---------------------------------------------------------------------------


def test_ping(bridge):
    result = asyncio.run(bridge.ping())
    assert result is True


# ---------------------------------------------------------------------------
# 2. Simple function: params, line numbers
# ---------------------------------------------------------------------------


def test_simple_function(bridge):
    source = b"""int add(int a, int b) {
    return a + b;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "add")
    assert func["entity_type"] == "function"
    assert "a" in func["params"]
    assert "b" in func["params"]
    assert func["line_start"] == 1


# ---------------------------------------------------------------------------
# 3. Function with calls: call extraction
# ---------------------------------------------------------------------------


def test_function_with_calls(bridge):
    source = b"""
int custom_func(int x);

int compute(int a, int b) {
    int result = custom_func(a + b);
    printf("%d", result);
    return result;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    compute = next(e for e in entities if e["name"] == "compute")
    # custom_func should be extracted as a call
    assert "custom_func" in compute["calls"]
    # printf is a C builtin and should be filtered out
    assert "printf" not in compute["calls"]


# ---------------------------------------------------------------------------
# 4. Struct: entity_type="class"
# ---------------------------------------------------------------------------


def test_struct(bridge):
    source = b"""
struct Point {
    double x;
    double y;
};
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    point = next(e for e in entities if e["name"] == "Point")
    assert point["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 5. Enum: entity_type="class"
# ---------------------------------------------------------------------------


def test_enum(bridge):
    source = b"""
enum Color {
    RED,
    GREEN,
    BLUE
};
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    color = next(e for e in entities if e["name"] == "Color")
    assert color["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 6. Union: entity_type="class"
# ---------------------------------------------------------------------------


def test_union(bridge):
    source = b"""
union Data {
    int i;
    float f;
    char c;
};
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    data = next(e for e in entities if e["name"] == "Data")
    assert data["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 7. Typedef: entity_type="variable"
# ---------------------------------------------------------------------------


def test_typedef(bridge):
    source = b"typedef unsigned long ulong;"
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    typedef = next(e for e in entities if e["name"] == "ulong")
    assert typedef["entity_type"] == "variable"


# ---------------------------------------------------------------------------
# 8. #include directives: import tuples
# ---------------------------------------------------------------------------


def test_includes(bridge):
    source = b"""
#include <stdio.h>
#include <stdlib.h>
#include "myheader.h"
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    imports = [e for e in entities if e["entity_type"] == "import"]
    assert len(imports) >= 3

    # Each import entity should have imports with [header, ""] tuples
    for imp in imports:
        assert len(imp["imports"]) >= 1
        imp_tuple = imp["imports"][0]
        assert len(imp_tuple) == 2


# ---------------------------------------------------------------------------
# 9. #define macros: function-like vs object-like
# ---------------------------------------------------------------------------


def test_define_macros(bridge):
    source = b"""
#define MAX_SIZE 100
#define SQUARE(x) ((x) * (x))
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None

    max_size = next(e for e in entities if e["name"] == "MAX_SIZE")
    assert max_size["entity_type"] == "variable"

    square = next(e for e in entities if e["name"] == "SQUARE")
    assert square["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 10. Builtin filtering (printf, malloc filtered from calls)
# ---------------------------------------------------------------------------


def test_builtin_filtering(bridge):
    source = b"""
void process_data(int x);

void work(int n) {
    int* p = malloc(sizeof(int) * n);
    process_data(n);
    printf("%d", n);
    free(p);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    work = next(e for e in entities if e["name"] == "work")
    # process_data is user-defined, should appear in calls
    assert "process_data" in work["calls"]
    # printf, malloc, free are builtins, should be filtered
    assert "printf" not in work["calls"]
    assert "malloc" not in work["calls"]
    assert "free" not in work["calls"]


# ---------------------------------------------------------------------------
# 11. Hashes
# ---------------------------------------------------------------------------


def test_hashes(bridge):
    source = b"""
int foo(int x) {
    return x * 2;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "foo")
    assert len(func["signature_hash"]) == 12
    assert len(func["structure_hash"]) == 12
    # Both should be hex strings
    int(func["signature_hash"], 16)
    int(func["structure_hash"], 16)


# ---------------------------------------------------------------------------
# 12. Empty source
# ---------------------------------------------------------------------------


def test_empty_source(bridge):
    entities = asyncio.run(bridge.parse(b"", "test.c"))
    assert entities is not None
    assert entities == []


# ---------------------------------------------------------------------------
# 13. All entity fields present
# ---------------------------------------------------------------------------


def test_entity_fields_complete(bridge):
    source = b"""
int helper(int x);

int compute(int a, int b) {
    return helper(a + b);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.c"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "compute")

    # All required fields must exist
    assert "entity_type" in func
    assert "name" in func
    assert "line_start" in func
    assert "line_end" in func
    assert "signature_hash" in func
    assert "structure_hash" in func
    assert "calls" in func
    assert "inherits" in func
    assert "type_refs" in func
    assert "decorators" in func
    assert "imports" in func
    assert "params" in func
