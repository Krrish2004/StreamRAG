"""Integration tests for the native Java parser daemon.

These tests start the Java parser daemon (parser.jar), send parse
requests for .java files via the NativeParserBridge, and verify extracted entities.
"""

import asyncio
import os
import subprocess
import tempfile
import time

import pytest

from streamrag.parsers.bridge import NativeParserBridge

# Path to the Java parser jar
_JAR_PATH = os.path.join(
    os.path.dirname(os.path.dirname(__file__)),
    "parsers", "java", "target", "parser.jar",
)
_JAVA_HOME = os.environ.get("JAVA_HOME", "/opt/homebrew/Cellar/openjdk/25.0.2/libexec/openjdk.jdk/Contents/Home")
_JAVA_BIN = os.path.join(_JAVA_HOME, "bin", "java")
_SKIP = not os.path.exists(_JAR_PATH) or not os.path.exists(_JAVA_BIN)

pytestmark = pytest.mark.skipif(_SKIP, reason="Java parser daemon not built or JRE not found")


@pytest.fixture(scope="module")
def daemon():
    """Start the Java parser daemon for the test module."""
    with tempfile.TemporaryDirectory() as tmpdir:
        sock_path = os.path.join(tmpdir, "java.sock")
        proc = subprocess.Popen(
            [_JAVA_BIN, "-jar", _JAR_PATH, "--socket", sock_path],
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
            pytest.skip("Java daemon failed to start")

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
# 2. Simple method: params, line numbers, scoped name
# ---------------------------------------------------------------------------


def test_simple_method(bridge):
    source = b"""
public class Greeter {
    public String greet(String name) {
        return "Hello " + name;
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "Greeter.java"))
    assert entities is not None
    func = next(
        (e for e in entities if e["entity_type"] == "function" and "greet" in e["name"]),
        None,
    )
    assert func is not None
    assert func["name"] == "Greeter.greet"
    assert func["params"] == ["name"]
    assert func["line_start"] >= 3


# ---------------------------------------------------------------------------
# 3. Class with extends: entity_type="class", inherits
# ---------------------------------------------------------------------------


def test_class_with_extends(bridge):
    source = b"""
public class Dog extends Animal implements Runnable {
    public void bark() {}
}
"""
    entities = asyncio.run(bridge.parse(source, "Dog.java"))
    assert entities is not None
    dog = next(e for e in entities if e["name"] == "Dog")
    assert dog["entity_type"] == "class"
    assert "Animal" in dog["inherits"]
    # Runnable is a builtin -> filtered from inherits
    assert "Runnable" not in dog["inherits"]


# ---------------------------------------------------------------------------
# 4. Enum: entity_type="class"
# ---------------------------------------------------------------------------


def test_enum(bridge):
    source = b"""
public enum Color {
    RED, GREEN, BLUE
}
"""
    entities = asyncio.run(bridge.parse(source, "Color.java"))
    assert entities is not None
    color = next(e for e in entities if e["name"] == "Color")
    assert color["entity_type"] == "class"


# ---------------------------------------------------------------------------
# 5. Interface: entity_type="class"
# ---------------------------------------------------------------------------


def test_interface(bridge):
    source = b"""
public interface Drawable {
    void draw();
    void resize(double factor);
}
"""
    entities = asyncio.run(bridge.parse(source, "Drawable.java"))
    assert entities is not None
    drawable = next(e for e in entities if e["name"] == "Drawable")
    assert drawable["entity_type"] == "class"
    # Methods should be extracted
    draw = next(
        (e for e in entities if e["name"] == "Drawable.draw"), None
    )
    assert draw is not None
    assert draw["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 6. Constructor: scoped name "ClassName.ClassName"
# ---------------------------------------------------------------------------


def test_constructor(bridge):
    source = b"""
public class Calculator {
    private double value;

    public Calculator(double value) {
        this.value = value;
    }

    public double add(double other) {
        return this.value + other;
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "Calculator.java"))
    assert entities is not None

    # Constructor should be scoped as Calculator.Calculator
    ctor = next(
        (e for e in entities if e["name"] == "Calculator.Calculator"), None
    )
    assert ctor is not None
    assert ctor["entity_type"] == "function"
    assert "value" in ctor["params"]

    # Method should be scoped as Calculator.add
    add_fn = next(
        (e for e in entities if e["name"] == "Calculator.add"), None
    )
    assert add_fn is not None
    assert add_fn["entity_type"] == "function"
    assert "other" in add_fn["params"]


# ---------------------------------------------------------------------------
# 7. Import statements: [module, name] tuples
# ---------------------------------------------------------------------------


def test_imports(bridge):
    source = b"""
import java.util.List;
import com.example.service.UserService;
"""
    entities = asyncio.run(bridge.parse(source, "Test.java"))
    assert entities is not None
    imports = [e for e in entities if e["entity_type"] == "import"]
    assert len(imports) >= 2

    list_import = next(
        (e for e in imports if e["name"] == "List"), None
    )
    assert list_import is not None
    assert len(list_import["imports"]) >= 1
    imp_tuple = list_import["imports"][0]
    assert len(imp_tuple) == 2
    assert "java.util" in imp_tuple[0]

    user_import = next(
        (e for e in imports if e["name"] == "UserService"), None
    )
    assert user_import is not None
    imp_tuple = user_import["imports"][0]
    assert imp_tuple[0] == "com.example.service"
    assert imp_tuple[1] == "UserService"


# ---------------------------------------------------------------------------
# 8. Wildcard import
# ---------------------------------------------------------------------------


def test_wildcard_import(bridge):
    source = b"import java.util.*;"
    entities = asyncio.run(bridge.parse(source, "Test.java"))
    assert entities is not None
    imports = [e for e in entities if e["entity_type"] == "import"]
    assert len(imports) >= 1
    imp = imports[0]
    assert imp["name"] == "*"
    assert imp["imports"][0][0] == "java.util"


# ---------------------------------------------------------------------------
# 9. Call extraction with builtin filtering
# ---------------------------------------------------------------------------


def test_calls_filtered(bridge):
    source = b"""
public class Processor {
    public void process() {
        UserService service = new UserService();
        String result = service.findById("123");
        System.out.println(result);
        customHelper(result);
    }

    private void customHelper(String s) {}
}
"""
    entities = asyncio.run(bridge.parse(source, "Processor.java"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "Processor.process")
    # customHelper should be in calls (not a builtin)
    assert "customHelper" in func["calls"]
    # UserService constructor should be in calls
    assert "UserService" in func["calls"]
    # println is a common method -> filtered out
    assert "println" not in func["calls"]


# ---------------------------------------------------------------------------
# 10. Type refs in method signatures
# ---------------------------------------------------------------------------


def test_type_refs(bridge):
    source = b"""
public class Factory {
    public UserModel createUser(AppConfig config) {
        return new UserModel();
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "Factory.java"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "Factory.createUser")
    assert "AppConfig" in func["type_refs"]
    assert "UserModel" in func["type_refs"]


# ---------------------------------------------------------------------------
# 11. Decorators (annotations)
# ---------------------------------------------------------------------------


def test_decorators(bridge):
    source = b"""
@Service
public class UserController {
    @Inject
    private UserService service;

    @RequestMapping("/users")
    public void getUsers() {}
}
"""
    entities = asyncio.run(bridge.parse(source, "UserController.java"))
    assert entities is not None

    cls = next(e for e in entities if e["name"] == "UserController")
    assert "Service" in cls["decorators"]

    method = next(e for e in entities if e["name"] == "UserController.getUsers")
    assert "RequestMapping" in method["decorators"]


# ---------------------------------------------------------------------------
# 12. Hashes: 12-char hex, signature_hash != structure_hash
# ---------------------------------------------------------------------------


def test_hashes(bridge):
    source = b"""
public class Foo {
    public void bar() {
        int x = 42;
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "Foo.java"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "Foo.bar")
    assert len(func["signature_hash"]) == 12
    assert len(func["structure_hash"]) == 12
    # Both should be hex strings
    int(func["signature_hash"], 16)
    int(func["structure_hash"], 16)
    # Should have different sig vs structure hashes
    assert func["signature_hash"] != func["structure_hash"]


# ---------------------------------------------------------------------------
# 13. Record: entity_type="class"
# ---------------------------------------------------------------------------


def test_record(bridge):
    source = b"""
public record Point(double x, double y) {
    public double distance() {
        return Math.sqrt(x * x + y * y);
    }
}
"""
    entities = asyncio.run(bridge.parse(source, "Point.java"))
    assert entities is not None
    point = next(e for e in entities if e["name"] == "Point")
    assert point["entity_type"] == "class"
    # Compact constructor method
    dist = next(
        (e for e in entities if e["name"] == "Point.distance"), None
    )
    assert dist is not None
    assert dist["entity_type"] == "function"


# ---------------------------------------------------------------------------
# 14. Empty source
# ---------------------------------------------------------------------------


def test_empty_source(bridge):
    entities = asyncio.run(bridge.parse(b"", "Test.java"))
    assert entities is not None
    assert entities == []


# ---------------------------------------------------------------------------
# 15. Invalid syntax
# ---------------------------------------------------------------------------


def test_invalid_syntax(bridge):
    source = b"public class { this is not valid @@@ }"
    entities = asyncio.run(bridge.parse(source, "Bad.java"))
    # Java daemon returns ok: false for invalid syntax -> bridge returns None
    assert entities is None


# ---------------------------------------------------------------------------
# 16. All entity fields present
# ---------------------------------------------------------------------------


def test_entity_fields_complete(bridge):
    source = b"""
public class Example {
    public String process(int x) {
        helper(x);
        return String.valueOf(x);
    }

    private void helper(int n) {}
}
"""
    entities = asyncio.run(bridge.parse(source, "Example.java"))
    assert entities is not None
    func = next(e for e in entities if e["name"] == "Example.process")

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


# ---------------------------------------------------------------------------
# 17. Annotation declaration: entity_type="class"
# ---------------------------------------------------------------------------


def test_annotation_declaration(bridge):
    source = b"""
public @interface MyAnnotation {
    String value();
}
"""
    entities = asyncio.run(bridge.parse(source, "MyAnnotation.java"))
    assert entities is not None
    ann = next(e for e in entities if e["name"] == "MyAnnotation")
    assert ann["entity_type"] == "class"
