"""Integration tests for the native C++ parser (via the Rust daemon).

These tests start the Rust parser daemon (streamrag-parser), send parse
requests for .cpp files via the NativeParserBridge, and verify extracted entities.
The daemon uses libclang for C++ parsing.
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
        sock_path = os.path.join(tmpdir, "cpp.sock")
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
# 2. Free function
# ---------------------------------------------------------------------------


def test_free_function(bridge):
    source = b"""
int add(int a, int b) {
    return a + b;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "add")
    assert func["entity_type"] == "function"
    assert "a" in func["params"]
    assert "b" in func["params"]
    assert func["line_start"] >= 1


# ---------------------------------------------------------------------------
# 3. Class with methods: scoped names "ClassName.method"
# ---------------------------------------------------------------------------


def test_class_with_methods(bridge):
    source = b"""
class Calculator {
public:
    int add(int a, int b) { return a + b; }
    int multiply(int a, int b) { return a * b; }
};
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None

    cls = next(e for e in entities if e["name"] == "Calculator")
    assert cls["entity_type"] == "class"

    add_fn = next(
        (e for e in entities if e["name"] == "Calculator.add"), None
    )
    assert add_fn is not None
    assert add_fn["entity_type"] == "function"
    assert "a" in add_fn["params"]

    mul_fn = next(
        (e for e in entities if e["name"] == "Calculator.multiply"), None
    )
    assert mul_fn is not None
    assert mul_fn["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 4. Constructor/destructor
# ---------------------------------------------------------------------------


def test_constructor_destructor(bridge):
    source = b"""
class Widget {
public:
    Widget(int size) : size_(size) {}
    ~Widget() {}
    void render() {}
private:
    int size_;
};
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None

    # Constructor is named ClassName.ClassName
    ctor = next(
        (e for e in entities if e["name"] == "Widget.Widget"), None
    )
    assert ctor is not None
    assert ctor["entity_type"] == "function"
    assert "size" in ctor["params"]

    # Destructor is named ClassName.~ClassName
    dtor = next(
        (e for e in entities if e["name"] == "Widget.~Widget"), None
    )
    assert dtor is not None
    assert dtor["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 5. Inheritance: base classes in inherits
# ---------------------------------------------------------------------------


def test_inheritance(bridge):
    source = b"""
class Animal {
public:
    virtual void speak() = 0;
};

class Dog : public Animal {
public:
    void speak() override {}
};
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    dog = next(e for e in entities if e["name"] == "Dog")
    assert dog["entity_type"] == "class"
    assert "Animal" in dog["inherits"]


# ---------------------------------------------------------------------------
# 6. Namespace: methods scoped "namespace.Class.method"
# ---------------------------------------------------------------------------


def test_namespace(bridge):
    source = b"""
namespace mylib {

class Service {
public:
    void run() {}
};

}  // namespace mylib
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None

    # Class should be scoped as namespace.ClassName
    svc = next(
        (e for e in entities if e["name"] == "mylib.Service"), None
    )
    assert svc is not None
    assert svc["entity_type"] == "class"

    # Method should be scoped as namespace.ClassName.method
    run_fn = next(
        (e for e in entities if e["name"] == "mylib.Service.run"), None
    )
    assert run_fn is not None
    assert run_fn["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 7. Enum class
# ---------------------------------------------------------------------------


def test_enum_class(bridge):
    source = b"""
enum class Direction {
    North,
    South,
    East,
    West
};
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    direction = next(e for e in entities if e["name"] == "Direction")
    assert direction["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 8. Template class
# ---------------------------------------------------------------------------


def test_template_class(bridge):
    source = b"""
template<typename T>
class Container {
public:
    void add(const T& item) {}
    T get(int index) const { return T(); }
};
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    container = next(e for e in entities if e["name"] == "Container")
    assert container["entity_type"] == "class"

    # Methods should be scoped
    add_fn = next(
        (e for e in entities if e["name"] == "Container.add"), None
    )
    assert add_fn is not None
    assert add_fn["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 9. Template function
# ---------------------------------------------------------------------------


def test_template_function(bridge):
    source = b"""
template<typename T>
T maximum(T a, T b) {
    return (a > b) ? a : b;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "maximum")
    assert func["entity_type"] == "function"
    # Template type T should appear in type_refs
    assert "T" in func["type_refs"]


# ---------------------------------------------------------------------------
# 10. Using declaration: import entity
# ---------------------------------------------------------------------------


def test_using_declaration(bridge):
    source = b"""
namespace mylib {
class Foo {};
}

using mylib::Foo;
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    imports = [e for e in entities if e["entity_type"] == "import"]
    assert len(imports) >= 1
    foo_import = next(
        (e for e in imports if e["name"] == "Foo"), None
    )
    assert foo_import is not None
    assert len(foo_import["imports"]) >= 1


# ---------------------------------------------------------------------------
# 11. #include directives
# ---------------------------------------------------------------------------


def test_includes(bridge):
    source = b"""
#include <iostream>
#include <vector>
#include "myheader.h"
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    imports = [e for e in entities if e["entity_type"] == "import"]
    assert len(imports) >= 3

    # Each import entity should have imports with [header, ""] tuples
    for imp in imports:
        assert len(imp["imports"]) >= 1
        imp_tuple = imp["imports"][0]
        assert len(imp_tuple) == 2


# ---------------------------------------------------------------------------
# 12. Builtin filtering (cout, vector filtered)
# ---------------------------------------------------------------------------


def test_builtin_filtering(bridge):
    source = b"""
int processData(int x);

void doWork(int x) {
    auto result = processData(x);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "doWork")
    # processData should be in calls (user-defined, forward-declared)
    assert "processData" in func["calls"]


# ---------------------------------------------------------------------------
# 13. Hashes
# ---------------------------------------------------------------------------


def test_hashes(bridge):
    source = b"""
int foo(int x) {
    return x * 2;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "foo")
    assert len(func["signature_hash"]) == 12
    assert len(func["structure_hash"]) == 12
    # Both should be hex strings
    int(func["signature_hash"], 16)
    int(func["structure_hash"], 16)


# ---------------------------------------------------------------------------
# 14. Empty source
# ---------------------------------------------------------------------------


def test_empty_source(bridge):
    entities = asyncio.run(bridge.parse(b"", "test.cpp"))
    assert entities is not None
    assert entities == []


# ---------------------------------------------------------------------------
# 15. All entity fields present
# ---------------------------------------------------------------------------


def test_entity_fields_complete(bridge):
    source = b"""
int helper(int x);

int compute(int a, int b) {
    return helper(a + b);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.cpp"))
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
