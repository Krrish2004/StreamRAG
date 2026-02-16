"""Integration tests for the native TypeScript parser daemon.

These tests start the actual Node.js TypeScript parser daemon, send parse
requests via the NativeParserBridge, and verify the extracted entities.
"""

import asyncio
import os
import subprocess
import tempfile
import time

import pytest

from streamrag.parsers.bridge import NativeParserBridge

# Skip all tests if Node.js is not available or daemon not built
_DAEMON_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "parsers", "typescript", "dist", "server.js",
)
_SKIP = not os.path.exists(_DAEMON_PATH)

pytestmark = pytest.mark.skipif(_SKIP, reason="TypeScript daemon not built")


@pytest.fixture(scope="module")
def daemon():
    """Start the TypeScript parser daemon for the test module."""
    with tempfile.TemporaryDirectory() as tmpdir:
        sock_path = os.path.join(tmpdir, "ts.sock")
        proc = subprocess.Popen(
            ["node", _DAEMON_PATH, "--socket", sock_path],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        # Wait for socket to appear
        for _ in range(50):
            if os.path.exists(sock_path):
                break
            time.sleep(0.1)
        else:
            proc.kill()
            pytest.skip("Daemon failed to start")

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
# 1. Basic connectivity
# ---------------------------------------------------------------------------


def test_ping(bridge):
    result = asyncio.run(bridge.ping())
    assert result is True


# ---------------------------------------------------------------------------
# 2. Function extraction
# ---------------------------------------------------------------------------


def test_function_declaration(bridge):
    source = b"function greet(name: string): string { return 'hello ' + name; }"
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    assert entities is not None
    assert len(entities) >= 1
    func = next(e for e in entities if e["entity_type"] == "function")
    assert func["name"] == "greet"
    assert func["params"] == ["name"]
    assert func["line_start"] == 1


# ---------------------------------------------------------------------------
# 3. Class with methods
# ---------------------------------------------------------------------------


def test_class_with_methods(bridge):
    source = b"""
class UserService {
    private db: Database;

    constructor(db: Database) {
        this.db = db;
    }

    async getUser(id: string): Promise<User> {
        return this.db.findById(id);
    }

    deleteUser(id: string): void {
        this.db.remove(id);
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    assert entities is not None

    # Should have class entity
    cls = next(
        e for e in entities
        if e["entity_type"] == "class" and e["name"] == "UserService"
    )
    assert cls is not None

    # Methods should be scoped as ClassName.methodName
    get_user = next(
        (e for e in entities if e["name"] == "UserService.getUser"), None
    )
    assert get_user is not None
    assert get_user["entity_type"] == "function"
    assert "id" in get_user["params"]

    # deleteUser method
    delete_user = next(
        (e for e in entities if e["name"] == "UserService.deleteUser"), None
    )
    assert delete_user is not None
    assert delete_user["entity_type"] == "function"

    # constructor
    ctor = next(
        (e for e in entities if e["name"] == "UserService.constructor"), None
    )
    assert ctor is not None
    assert "db" in ctor["params"]


# ---------------------------------------------------------------------------
# 4. Interface extraction
# ---------------------------------------------------------------------------


def test_interface(bridge):
    source = b"""
interface Config {
    host: string;
    port: number;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    assert entities is not None
    iface = next(e for e in entities if e["name"] == "Config")
    # Interfaces map to entity_type "class"
    assert iface["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 5. Import extraction
# ---------------------------------------------------------------------------


def test_imports(bridge):
    source = b"""
import { useState, useEffect } from 'react';
import React from 'react';
import * as fs from 'fs';
"""
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    assert entities is not None
    imports = [e for e in entities if e["entity_type"] == "import"]
    # Named imports {useState, useEffect} -> 2 entities
    # Default import React -> 1 entity
    # Namespace import * as fs -> 1 entity
    # Total: 4 import entities
    assert len(imports) >= 4


# ---------------------------------------------------------------------------
# 6. Enum extraction
# ---------------------------------------------------------------------------


def test_enum(bridge):
    source = b"enum Color { Red, Green, Blue }"
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    assert entities is not None
    enum = next(e for e in entities if e["name"] == "Color")
    # Enums map to entity_type "class"
    assert enum["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 7. Arrow functions
# ---------------------------------------------------------------------------


def test_arrow_function(bridge):
    source = b"const add = (a: number, b: number): number => a + b;"
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    assert entities is not None
    func = next((e for e in entities if e["name"] == "add"), None)
    assert func is not None
    assert func["entity_type"] == "function"
    assert "a" in func["params"]
    assert "b" in func["params"]


# ---------------------------------------------------------------------------
# 8. Inheritance
# ---------------------------------------------------------------------------


def test_inheritance(bridge):
    source = b"""
class Animal { }
class Dog extends Animal implements Serializable {
    bark() {}
}
"""
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    dog = next(e for e in entities if e["name"] == "Dog")
    assert "Animal" in dog["inherits"]
    assert "Serializable" in dog["inherits"]


# ---------------------------------------------------------------------------
# 9. Decorators
# ---------------------------------------------------------------------------


def test_decorators(bridge):
    source = b"""
function Component(config: any) { return (target: any) => target; }

@Component({ selector: 'app-root' })
class AppComponent {
}
"""
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    app = next(e for e in entities if e["name"] == "AppComponent")
    assert "Component" in app["decorators"]


# ---------------------------------------------------------------------------
# 10. Call extraction with builtin filtering
# ---------------------------------------------------------------------------


def test_calls_filtered(bridge):
    source = b"""
function processData(items: string[]) {
    const filtered = items.filter(x => x.length > 0);
    const result = transformData(filtered);
    console.log(result);
    return result;
}
"""
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    func = next(e for e in entities if e["name"] == "processData")
    # "transformData" should be in calls (not a builtin)
    assert "transformData" in func["calls"]
    # "filter" is in TS_COMMON_METHODS -> filtered out
    assert "filter" not in func["calls"]
    # "console" is in TS_BUILTINS -> "console.log" is filtered out
    assert "console.log" not in func["calls"]


# ---------------------------------------------------------------------------
# 11. Type refs extraction
# ---------------------------------------------------------------------------


def test_type_refs(bridge):
    source = b"""
function createUser(name: string, config: AppConfig): UserModel {
    return new UserModel(name, config);
}
"""
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    func = next(e for e in entities if e["name"] == "createUser")
    assert "AppConfig" in func["type_refs"]
    assert "UserModel" in func["type_refs"]
    # "string" is a type builtin -> filtered out
    assert "string" not in func["type_refs"]


# ---------------------------------------------------------------------------
# 12. JavaScript file
# ---------------------------------------------------------------------------


def test_javascript_file(bridge):
    source = b"""
function hello(name) {
    return 'Hello, ' + name;
}

class Greeter {
    greet(name) {
        return hello(name);
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "test.js"))
    assert entities is not None
    assert any(e["name"] == "hello" for e in entities)
    assert any(e["name"] == "Greeter" for e in entities)
    assert any(e["name"] == "Greeter.greet" for e in entities)


# ---------------------------------------------------------------------------
# 13. Hashes
# ---------------------------------------------------------------------------


def test_hashes_present(bridge):
    source = b"function foo() { return 42; }"
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    func = next(e for e in entities if e["name"] == "foo")
    assert len(func["signature_hash"]) == 12
    assert len(func["structure_hash"]) == 12
    assert func["signature_hash"] != func["structure_hash"]


# ---------------------------------------------------------------------------
# 14. Error handling
# ---------------------------------------------------------------------------


def test_empty_source(bridge):
    entities = asyncio.run(bridge.parse(b"", "test.ts"))
    assert entities is not None
    assert entities == []


def test_malformed_source(bridge):
    source = b"function { this is not valid syntax @@@ }"
    entities = asyncio.run(bridge.parse(source, "test.ts"))
    # Should not crash -- may return empty or partial entities
    assert entities is not None


# ---------------------------------------------------------------------------
# 15. Verify all entity fields
# ---------------------------------------------------------------------------


def test_entity_fields_complete(bridge):
    source = b"function foo(x: number): string { return bar(x); }"
    entities = asyncio.run(bridge.parse(source, "test.ts"))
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
