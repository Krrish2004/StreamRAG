"""Tests for external name detection logic."""
import pytest
from streamrag.bridge.external_detector import ExternalDetector
from streamrag.graph import LiquidGraph


class TestExternalDetector:
    """Test external name detection."""

    def test_builtin_names_detected(self):
        """Builtin names like 'len', 'print' are external."""
        detector = ExternalDetector()
        assert detector.is_external("len", receiver=None, qualified_name=None)
        assert detector.is_external("print", receiver=None, qualified_name=None)
        assert detector.is_external("str", receiver=None, qualified_name=None)

    def test_stdlib_modules_detected(self):
        """Stdlib modules like 'os', 'sys' are external."""
        detector = ExternalDetector()
        assert detector.is_external("os", receiver=None, qualified_name=None)
        assert detector.is_external("sys", receiver=None, qualified_name=None)
        assert detector.is_external("json", receiver=None, qualified_name=None)

    def test_qualified_stdlib_names_detected(self):
        """Qualified names from stdlib are external."""
        detector = ExternalDetector()
        assert detector.is_external("path", receiver="os", qualified_name="os.path")
        assert detector.is_external("argv", receiver="sys", qualified_name="sys.argv")

    def test_common_methods_detected(self):
        """Common attribute methods are external."""
        detector = ExternalDetector()
        # Common methods without receiver should be external
        assert detector.is_external("append", receiver=None, qualified_name=None)
        assert detector.is_external("extend", receiver=None, qualified_name=None)
        assert detector.is_external("items", receiver=None, qualified_name=None)

    def test_user_code_not_external(self):
        """User-defined names are not external."""
        detector = ExternalDetector()
        assert not detector.is_external("my_function", receiver=None, qualified_name=None)
        assert not detector.is_external("CustomClass", receiver=None, qualified_name=None)

    def test_known_package_receivers_detected(self):
        """Names with known package receivers are external."""
        detector = ExternalDetector()
        assert detector.is_external("DataFrame", receiver="pandas", qualified_name="pandas.DataFrame")
        assert detector.is_external("array", receiver="numpy", qualified_name="numpy.array")
