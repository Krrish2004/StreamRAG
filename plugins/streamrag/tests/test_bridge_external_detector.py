"""Tests for external name detection logic."""
import pytest
from streamrag.bridge.external_detector import ExternalDetector


class TestExternalDetector:
    """Test external name detection."""

    def test_builtin_names_detected(self):
        """Builtin names like 'len', 'print' are external."""
        detector = ExternalDetector()
        assert detector.is_external("len", receiver=None, qualified_name=None, current_file="test.py")
        assert detector.is_external("print", receiver=None, qualified_name=None, current_file="test.py")
        assert detector.is_external("str", receiver=None, qualified_name=None, current_file="test.py")

    def test_stdlib_modules_detected(self):
        """Stdlib modules like 'os', 'sys' are external."""
        detector = ExternalDetector()
        assert detector.is_external("os", receiver=None, qualified_name=None, current_file="test.py")
        assert detector.is_external("sys", receiver=None, qualified_name=None, current_file="test.py")
        assert detector.is_external("json", receiver=None, qualified_name=None, current_file="test.py")

    def test_qualified_stdlib_names_detected(self):
        """Qualified names from stdlib are external."""
        detector = ExternalDetector()
        assert detector.is_external("path", receiver="os", qualified_name="os.path", current_file="test.py")
        assert detector.is_external("argv", receiver="sys", qualified_name="sys.argv", current_file="test.py")

    def test_common_methods_detected(self):
        """Common attribute methods are external."""
        detector = ExternalDetector()
        # Common methods without receiver should be external
        assert detector.is_external("append", receiver=None, qualified_name=None, current_file="test.py")
        assert detector.is_external("extend", receiver=None, qualified_name=None, current_file="test.py")
        assert detector.is_external("items", receiver=None, qualified_name=None, current_file="test.py")

    def test_user_code_not_external(self):
        """User-defined names are not external."""
        detector = ExternalDetector()
        assert not detector.is_external("my_function", receiver=None, qualified_name=None, current_file="test.py")
        assert not detector.is_external("CustomClass", receiver=None, qualified_name=None, current_file="test.py")

    def test_known_package_receivers_detected(self):
        """Names with known package receivers are external."""
        detector = ExternalDetector()
        assert detector.is_external("DataFrame", receiver="pandas", qualified_name="pandas.DataFrame", current_file="test.py")
        assert detector.is_external("array", receiver="numpy", qualified_name="numpy.array", current_file="test.py")

    def test_nodejs_stdlib_detected(self):
        """Node.js stdlib modules are external for TypeScript/JavaScript files."""
        detector = ExternalDetector()
        # Should detect Node.js stdlib for .ts files
        assert detector.is_external("readFile", receiver="fs", qualified_name="fs.readFile", current_file="test.ts")
        assert detector.is_external("join", receiver="path", qualified_name="path.join", current_file="test.js")
        assert detector.is_external("createServer", receiver="http", qualified_name="http.createServer", current_file="test.tsx")
        # Should NOT detect for Python files
        assert not detector.is_external("readFile", receiver="fs", qualified_name="fs.readFile", current_file="test.py")

    def test_rust_crates_detected(self):
        """Rust crates are external for .rs files."""
        detector = ExternalDetector()
        # Should detect Rust crates for .rs files
        assert detector.is_external("Vec", receiver="std", qualified_name="std::Vec", current_file="test.rs")
        assert detector.is_external("Serialize", receiver="serde", qualified_name="serde::Serialize", current_file="main.rs")
        assert detector.is_external("Result", receiver="anyhow", qualified_name="anyhow::Result", current_file="lib.rs")
        # Should NOT detect for non-Rust files
        assert not detector.is_external("Vec", receiver="std", qualified_name="std::Vec", current_file="test.py")

    def test_java_external_detected(self):
        """Java external packages are external for .java files."""
        detector = ExternalDetector()
        # Should detect Java external packages for .java files
        assert detector.is_external("java.util.List", receiver=None, qualified_name=None, current_file="Test.java")
        assert detector.is_external("javax.servlet.http.HttpServlet", receiver=None, qualified_name=None, current_file="Main.java")
        assert detector.is_external("org.springframework.boot.SpringApplication", receiver=None, qualified_name=None, current_file="App.java")
        # Should NOT detect for non-Java files
        assert not detector.is_external("java.util.List", receiver=None, qualified_name=None, current_file="test.py")
