"""Tests for native parser wiring in registry and factory functions.

Verifies that create_default_registry() returns NativeExtractor instances,
that each factory function produces correct configuration, and that the
ImportError fallback path works correctly.
"""

import os
from unittest.mock import patch

import pytest

from streamrag.languages.registry import (
    ExtractorRegistry,
    _SOCKET_DIR,
    _create_native_c_extractor,
    _create_native_cpp_extractor,
    _create_native_java_extractor,
    _create_native_javascript_extractor,
    _create_native_react_extractor,
    _create_native_rust_extractor,
    _create_native_typescript_extractor,
    create_default_registry,
)
from streamrag.parsers.wrapper import NativeExtractor


# ---------------------------------------------------------------------------
# CRITICAL: Registry returns NativeExtractor for all non-Python languages
# ---------------------------------------------------------------------------


class TestRegistryNativeExtractorTypes:
    """Verify create_default_registry() wraps non-Python extractors in NativeExtractor."""

    @pytest.fixture
    def registry(self):
        return create_default_registry()

    _EXTENSION_MAP = {
        "react": ".tsx",
        "typescript": ".ts",
        "javascript": ".js",
        "rust": ".rs",
        "cpp": ".cpp",
        "c": ".c",
        "java": ".java",
    }

    @pytest.mark.parametrize(
        "language,ext",
        list(_EXTENSION_MAP.items()),
        ids=list(_EXTENSION_MAP.keys()),
    )
    def test_extractor_is_native(self, registry, language, ext):
        extractor = registry.get_extractor(f"test{ext}")
        assert extractor is not None, f"No extractor for {ext}"
        assert isinstance(extractor, NativeExtractor), (
            f"{language} extractor should be NativeExtractor, got {type(extractor).__name__}"
        )

    def test_python_extractor_is_not_native(self, registry):
        extractor = registry.get_extractor("test.py")
        assert extractor is not None
        assert not isinstance(extractor, NativeExtractor), (
            "Python extractor should NOT be NativeExtractor"
        )

    def test_all_languages_registered(self, registry):
        expected = {"python", "react", "typescript", "javascript", "rust", "cpp", "c", "java"}
        assert set(registry.supported_languages) == expected


# ---------------------------------------------------------------------------
# HIGH: Factory function unit tests
# ---------------------------------------------------------------------------


class TestNativeFactoryFunctions:
    """Verify each _create_native_*_extractor() factory produces correct config."""

    def test_react_factory(self):
        ext = _create_native_react_extractor()
        assert isinstance(ext, NativeExtractor)
        assert ext.language_id == "react"
        assert ext.supported_extensions == [".tsx", ".jsx"]
        assert ext._bridge._socket_path == os.path.join(_SOCKET_DIR, "typescript.sock")
        assert ext._fallback is not None

    def test_typescript_factory(self):
        ext = _create_native_typescript_extractor()
        assert isinstance(ext, NativeExtractor)
        assert ext.language_id == "typescript"
        assert ext.supported_extensions == [".ts"]
        assert ext._bridge._socket_path == os.path.join(_SOCKET_DIR, "typescript.sock")

    def test_javascript_factory(self):
        ext = _create_native_javascript_extractor()
        assert isinstance(ext, NativeExtractor)
        assert ext.language_id == "javascript"
        assert ext.supported_extensions == [".js", ".mjs", ".cjs"]
        assert ext._bridge._socket_path == os.path.join(_SOCKET_DIR, "typescript.sock")

    def test_rust_factory(self):
        ext = _create_native_rust_extractor()
        assert isinstance(ext, NativeExtractor)
        assert ext.language_id == "rust"
        assert ext.supported_extensions == [".rs"]
        assert ext._bridge._socket_path == os.path.join(_SOCKET_DIR, "rust.sock")

    def test_cpp_factory(self):
        ext = _create_native_cpp_extractor()
        assert isinstance(ext, NativeExtractor)
        assert ext.language_id == "cpp"
        assert ext.supported_extensions == [".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".h"]
        assert ext._bridge._socket_path == os.path.join(_SOCKET_DIR, "rust.sock")

    def test_c_factory(self):
        ext = _create_native_c_extractor()
        assert isinstance(ext, NativeExtractor)
        assert ext.language_id == "c"
        assert ext.supported_extensions == [".c"]
        assert ext._bridge._socket_path == os.path.join(_SOCKET_DIR, "rust.sock")

    def test_java_factory(self):
        ext = _create_native_java_extractor()
        assert isinstance(ext, NativeExtractor)
        assert ext.language_id == "java"
        assert ext.supported_extensions == [".java"]
        assert ext._bridge._socket_path == os.path.join(_SOCKET_DIR, "java.sock")

    def test_react_fallback_type(self):
        ext = _create_native_react_extractor()
        # Fallback should be either ReactASTExtractor or ReactExtractor
        fallback = ext._fallback
        assert fallback.language_id == "react"

    def test_rust_fallback_type(self):
        ext = _create_native_rust_extractor()
        fallback = ext._fallback
        assert fallback.language_id == "rust"

    def test_typescript_fallback_type(self):
        from streamrag.languages.typescript import TypeScriptExtractor
        ext = _create_native_typescript_extractor()
        assert isinstance(ext._fallback, TypeScriptExtractor)

    def test_javascript_fallback_type(self):
        from streamrag.languages.javascript import JavaScriptExtractor
        ext = _create_native_javascript_extractor()
        assert isinstance(ext._fallback, JavaScriptExtractor)

    def test_cpp_fallback_type(self):
        from streamrag.languages.cpp import CppExtractor
        ext = _create_native_cpp_extractor()
        assert isinstance(ext._fallback, CppExtractor)

    def test_c_fallback_type(self):
        from streamrag.languages.c import CExtractor
        ext = _create_native_c_extractor()
        assert isinstance(ext._fallback, CExtractor)

    def test_java_fallback_type(self):
        from streamrag.languages.java import JavaExtractor
        ext = _create_native_java_extractor()
        assert isinstance(ext._fallback, JavaExtractor)


# ---------------------------------------------------------------------------
# MEDIUM: ImportError fallback path
# ---------------------------------------------------------------------------


class TestRegistryImportErrorFallback:
    """Verify the except ImportError branch in create_default_registry()."""

    def test_fallback_when_native_unavailable(self):
        # Per-language try/except: patch ALL native factories to trigger fallback
        with patch(
            "streamrag.languages.registry._create_native_react_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_typescript_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_javascript_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_rust_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_cpp_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_c_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_java_extractor",
            side_effect=ImportError("parsers not available"),
        ):
            registry = create_default_registry()

        # All languages should still be registered
        expected = {"python", "react", "typescript", "javascript", "rust", "cpp", "c", "java"}
        assert set(registry.supported_languages) == expected

        # Non-Python extractors should NOT be NativeExtractor
        for ext_str in (".ts", ".js", ".rs", ".cpp", ".c", ".java", ".tsx"):
            extractor = registry.get_extractor(f"test{ext_str}")
            assert extractor is not None, f"No extractor for {ext_str} in fallback path"
            assert not isinstance(extractor, NativeExtractor), (
                f"Fallback extractor for {ext_str} should not be NativeExtractor"
            )

    def test_fallback_python_unaffected(self):
        # Per-language try/except: patch ALL native factories to trigger fallback
        with patch(
            "streamrag.languages.registry._create_native_react_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_typescript_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_javascript_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_rust_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_cpp_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_c_extractor",
            side_effect=ImportError("parsers not available"),
        ), patch(
            "streamrag.languages.registry._create_native_java_extractor",
            side_effect=ImportError("parsers not available"),
        ):
            registry = create_default_registry()

        ext = registry.get_extractor("test.py")
        assert ext is not None
        assert ext.language_id == "python"

    def test_fallback_mid_sequence_importerror(self):
        """Patching a MIDDLE factory verifies per-language isolation (R1 fix)."""
        with patch(
            "streamrag.languages.registry._create_native_rust_extractor",
            side_effect=ImportError("rust parsers not available"),
        ):
            registry = create_default_registry()

        # All languages should still be registered
        expected = {"python", "react", "typescript", "javascript", "rust", "cpp", "c", "java"}
        assert set(registry.supported_languages) == expected

        # No duplicate language_ids
        lang_ids = registry.supported_languages
        assert len(lang_ids) == len(set(lang_ids)), f"Duplicate language_ids: {lang_ids}"

        # Languages registered before the failure should still be NativeExtractor
        for ext_str in (".tsx", ".ts", ".js"):
            extractor = registry.get_extractor(f"test{ext_str}")
            assert isinstance(extractor, NativeExtractor), (
                f"Extractor for {ext_str} should still be NativeExtractor"
            )

        # Rust should NOT be NativeExtractor (it was the one that failed)
        rust_ext = registry.get_extractor("test.rs")
        assert rust_ext is not None
        assert not isinstance(rust_ext, NativeExtractor), (
            "Rust extractor should be fallback, not NativeExtractor"
        )

        # Languages registered after the failure should still be NativeExtractor
        for ext_str in (".cpp", ".c", ".java"):
            extractor = registry.get_extractor(f"test{ext_str}")
            assert isinstance(extractor, NativeExtractor), (
                f"Extractor for {ext_str} should still be NativeExtractor"
            )


# ---------------------------------------------------------------------------
# Socket path consistency
# ---------------------------------------------------------------------------


class TestSocketPathConsistency:
    """Verify socket paths are consistent between registry and manager."""

    def test_socket_dir_matches_manager(self):
        from streamrag.parsers.manager import ParserDaemonManager

        mgr = ParserDaemonManager(project_root="/tmp")
        manager_socket_dir = os.path.dirname(mgr.socket_path("typescript"))
        assert _SOCKET_DIR == manager_socket_dir

    def test_socket_names_match_manager(self):
        from streamrag.parsers.manager import ParserDaemonManager

        mgr = ParserDaemonManager(project_root="/tmp")
        for lang in ("typescript", "rust", "java"):
            expected = mgr.socket_path(lang)
            actual = os.path.join(_SOCKET_DIR, f"{lang}.sock")
            assert actual == expected, f"Socket mismatch for {lang}: {actual} != {expected}"
