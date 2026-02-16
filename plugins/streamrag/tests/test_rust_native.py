"""Integration tests for the native Rust parser daemon.

These tests start the actual Rust parser daemon (streamrag-parser), send parse
requests for .rs files via the NativeParserBridge, and verify the extracted entities.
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
        sock_path = os.path.join(tmpdir, "rust.sock")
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
    source = b"fn greet(name: &str) -> String { format!(\"Hello, {}\", name) }"
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    assert len(entities) >= 1
    func = next(e for e in entities if e["entity_type"] == "function")
    assert func["name"] == "greet"
    assert func["params"] == ["name"]
    assert func["line_start"] == 1


# ---------------------------------------------------------------------------
# 3. Struct with derive: entity_type="class", decorators
# ---------------------------------------------------------------------------


def test_struct_with_derive(bridge):
    source = b"""
#[derive(Debug, Clone, PartialEq)]
struct Point {
    x: f64,
    y: f64,
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    point = next(e for e in entities if e["name"] == "Point")
    assert point["entity_type"] == "class"
    assert len(point["decorators"]) >= 1
    # Derive decorators should contain "Debug" references
    derive_str = point["decorators"][0]
    assert "Debug" in derive_str


# ---------------------------------------------------------------------------
# 4. Enum: entity_type="class"
# ---------------------------------------------------------------------------


def test_enum(bridge):
    source = b"""
enum Color {
    Red,
    Green,
    Blue,
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    color = next(e for e in entities if e["name"] == "Color")
    assert color["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 5. Trait with supertraits: inherits
# ---------------------------------------------------------------------------


def test_trait(bridge):
    source = b"""
trait Drawable {
    fn draw(&self);
    fn resize(&self, factor: f64);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    trait_entity = next(e for e in entities if e["name"] == "Drawable")
    assert trait_entity["entity_type"] == "class"
    # Methods should be extracted
    draw = next((e for e in entities if e["name"] == "Drawable.draw"), None)
    assert draw is not None
    assert draw["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 6. Impl block with methods: scoped names "TypeName.method"
# ---------------------------------------------------------------------------


def test_impl_block(bridge):
    source = b"""
struct Calculator {
    value: f64,
}

impl Calculator {
    fn new(value: f64) -> Self {
        Calculator { value }
    }

    fn add(&self, other: f64) -> f64 {
        self.value + other
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None

    # Impl block emits a class entity for Calculator
    impl_cls = [
        e for e in entities
        if e["entity_type"] == "class" and e["name"] == "Calculator"
    ]
    assert len(impl_cls) >= 1

    # Methods should be scoped as Calculator.method
    new_fn = next(
        (e for e in entities if e["name"] == "Calculator.new"), None
    )
    assert new_fn is not None
    assert new_fn["entity_type"] == "function"
    assert "value" in new_fn["params"]

    add_fn = next(
        (e for e in entities if e["name"] == "Calculator.add"), None
    )
    assert add_fn is not None
    assert add_fn["entity_type"] == "function"
    assert "other" in add_fn["params"]


# ---------------------------------------------------------------------------
# 7. Use imports: [module, name] tuples
# ---------------------------------------------------------------------------


def test_use_imports(bridge):
    source = b"""
use std::collections::HashMap;
use std::io::{Read, Write};
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    imports = [e for e in entities if e["entity_type"] == "import"]
    assert len(imports) >= 1

    # Check that imports have the [module, name] tuple format
    hashmap_import = next(
        (e for e in imports if e["name"] == "HashMap"), None
    )
    assert hashmap_import is not None
    assert len(hashmap_import["imports"]) >= 1
    # Each import should be a list with module and name parts
    imp_tuple = hashmap_import["imports"][0]
    assert len(imp_tuple) == 2
    assert "std" in imp_tuple[0] or "collections" in imp_tuple[0]


# ---------------------------------------------------------------------------
# 8. Const/static variables
# ---------------------------------------------------------------------------


def test_const_static(bridge):
    source = b"""
const MAX_SIZE: usize = 100;
static COUNTER: i32 = 0;
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    variables = [e for e in entities if e["entity_type"] == "variable"]
    assert len(variables) >= 2

    max_size = next(
        (e for e in variables if e["name"] == "MAX_SIZE"), None
    )
    assert max_size is not None

    counter = next(
        (e for e in variables if e["name"] == "COUNTER"), None
    )
    assert counter is not None


# ---------------------------------------------------------------------------
# 9. Call extraction with builtin filtering
# ---------------------------------------------------------------------------


def test_calls_filtered(bridge):
    source = b"""
fn process() {
    let v = vec![1, 2, 3];
    let result = custom_func(42);
    println!("{}", result);
    let s = format!("{}", result);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "process")
    # custom_func should be in calls (not a builtin)
    assert "custom_func" in func["calls"]
    # println! and format! are builtins -> filtered out
    assert "println" not in func["calls"]
    assert "format" not in func["calls"]


# ---------------------------------------------------------------------------
# 10. Type refs in signatures
# ---------------------------------------------------------------------------


def test_type_refs(bridge):
    source = b"""
fn create_user(name: &str, config: AppConfig) -> UserModel {
    UserModel::new(name, config)
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "create_user")
    assert "AppConfig" in func["type_refs"]
    assert "UserModel" in func["type_refs"]


# ---------------------------------------------------------------------------
# 11. Hashes: 12-char hex, signature_hash != structure_hash
# ---------------------------------------------------------------------------


def test_hashes(bridge):
    source = b"""
fn foo() {
    let x = 42;
    bar(x);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "foo")
    assert len(func["signature_hash"]) == 12
    assert len(func["structure_hash"]) == 12
    # Both should be hex strings
    int(func["signature_hash"], 16)
    int(func["structure_hash"], 16)
    # A function with a body should have different sig vs structure hashes
    assert func["signature_hash"] != func["structure_hash"]


# ---------------------------------------------------------------------------
# 12. Empty source
# ---------------------------------------------------------------------------


def test_empty_source(bridge):
    entities = asyncio.run(bridge.parse(b"", "test.rs"))
    assert entities is not None
    assert entities == []


# ---------------------------------------------------------------------------
# 13. Invalid syntax (should return ok: false)
# ---------------------------------------------------------------------------


def test_invalid_syntax(bridge):
    source = b"fn { this is not valid @@@ }"
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    # Rust daemon returns ok: false for invalid syntax -> bridge returns None
    assert entities is None


# ---------------------------------------------------------------------------
# 14. All entity fields present
# ---------------------------------------------------------------------------


def test_entity_fields_complete(bridge):
    source = b"""
fn foo(x: i32) -> String {
    bar(x);
    String::new()
}
"""
    entities = asyncio.run(bridge.parse(source, "test.rs"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "foo")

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
