"""Language extractor registry and factory."""

import logging
import os
from typing import Dict, List, Optional

from streamrag.languages.base import LanguageExtractor

logger = logging.getLogger(__name__)


class ExtractorRegistry:
    """Registry for language extractors.

    Usage:
        registry = ExtractorRegistry()
        registry.register(PythonExtractor())
        extractor = registry.get_extractor("main.py")
    """

    def __init__(self) -> None:
        """Initialize empty registry with extension cache."""
        self._extractors: List[LanguageExtractor] = []
        self._extension_cache: Dict[str, LanguageExtractor] = {}

    def register(self, extractor: LanguageExtractor) -> None:
        """Register a language extractor."""
        self._extractors.append(extractor)
        for ext in extractor.supported_extensions:
            self._extension_cache[ext] = extractor

    def get_extractor(self, file_path: str) -> Optional[LanguageExtractor]:
        """Find the appropriate extractor for a file.

        Strategy:
        1. Fast path: check extension cache
        2. Slow path: call can_handle on each registered extractor
        """
        _, ext = os.path.splitext(file_path)
        if ext in self._extension_cache:
            return self._extension_cache[ext]

        for extractor in self._extractors:
            if extractor.can_handle(file_path):
                return extractor

        return None

    @property
    def supported_languages(self) -> List[str]:
        """Return list of registered language IDs.

        Returns:
            List of language ID strings (e.g., ["python", "rust"])
        """
        return [e.language_id for e in self._extractors]

    def can_handle(self, file_path: str) -> bool:
        """Check if any registered extractor can handle file.

        Args:
            file_path: Path to file

        Returns:
            True if file can be handled by a registered extractor
        """
        return self.get_extractor(file_path) is not None


def _create_react_extractor() -> "LanguageExtractor":
    """Create the best available React extractor.

    Prefers tree-sitter AST extractor when available, falls back to regex.
    """
    try:
        from streamrag.languages.react_ast import ReactASTExtractor, _is_available
        if _is_available():
            return ReactASTExtractor()
    except ImportError:
        pass
    from streamrag.languages.react import ReactExtractor
    return ReactExtractor()


def _create_rust_extractor() -> "LanguageExtractor":
    """Create the best available Rust extractor.

    Prefers tree-sitter AST extractor when available, falls back to regex.
    """
    try:
        from streamrag.languages.rust_ast import RustASTExtractor, _is_available
        if _is_available():
            return RustASTExtractor()
    except ImportError:
        pass
    from streamrag.languages.rust import RustExtractor
    return RustExtractor()


_SOCKET_DIR = os.path.expanduser("~/.claude/streamrag/parsers")


def _create_native_react_extractor() -> "LanguageExtractor":
    """Create a native-backed React extractor with tree-sitter/regex fallback."""
    from streamrag.parsers.bridge import NativeParserBridge
    from streamrag.parsers.wrapper import NativeExtractor

    fallback = _create_react_extractor()
    bridge = NativeParserBridge(os.path.join(_SOCKET_DIR, "typescript.sock"))
    return NativeExtractor(
        language_id="react",
        extensions=[".tsx", ".jsx"],
        bridge=bridge,
        fallback=fallback,
    )


def _create_native_typescript_extractor() -> "LanguageExtractor":
    """Create a native-backed TypeScript extractor with regex fallback."""
    from streamrag.languages.typescript import TypeScriptExtractor
    from streamrag.parsers.bridge import NativeParserBridge
    from streamrag.parsers.wrapper import NativeExtractor

    bridge = NativeParserBridge(os.path.join(_SOCKET_DIR, "typescript.sock"))
    return NativeExtractor(
        language_id="typescript",
        extensions=[".ts"],
        bridge=bridge,
        fallback=TypeScriptExtractor(),
    )


def _create_native_javascript_extractor() -> "LanguageExtractor":
    """Create a native-backed JavaScript extractor with regex fallback."""
    from streamrag.languages.javascript import JavaScriptExtractor
    from streamrag.parsers.bridge import NativeParserBridge
    from streamrag.parsers.wrapper import NativeExtractor

    bridge = NativeParserBridge(os.path.join(_SOCKET_DIR, "typescript.sock"))
    return NativeExtractor(
        language_id="javascript",
        extensions=[".js", ".mjs", ".cjs"],
        bridge=bridge,
        fallback=JavaScriptExtractor(),
    )


def _create_native_rust_extractor() -> "LanguageExtractor":
    """Create a native-backed Rust extractor with tree-sitter/regex fallback."""
    from streamrag.parsers.bridge import NativeParserBridge
    from streamrag.parsers.wrapper import NativeExtractor

    fallback = _create_rust_extractor()
    bridge = NativeParserBridge(os.path.join(_SOCKET_DIR, "rust.sock"))
    return NativeExtractor(
        language_id="rust",
        extensions=[".rs"],
        bridge=bridge,
        fallback=fallback,
    )


def _create_native_cpp_extractor() -> "LanguageExtractor":
    """Create a native-backed C++ extractor with regex fallback."""
    from streamrag.languages.cpp import CppExtractor
    from streamrag.parsers.bridge import NativeParserBridge
    from streamrag.parsers.wrapper import NativeExtractor

    bridge = NativeParserBridge(os.path.join(_SOCKET_DIR, "rust.sock"))
    return NativeExtractor(
        language_id="cpp",
        extensions=[".cpp", ".cc", ".cxx", ".hpp", ".hh", ".hxx", ".h"],
        bridge=bridge,
        fallback=CppExtractor(),
    )


def _create_native_c_extractor() -> "LanguageExtractor":
    """Create a native-backed C extractor with regex fallback."""
    from streamrag.languages.c import CExtractor
    from streamrag.parsers.bridge import NativeParserBridge
    from streamrag.parsers.wrapper import NativeExtractor

    bridge = NativeParserBridge(os.path.join(_SOCKET_DIR, "rust.sock"))
    return NativeExtractor(
        language_id="c",
        extensions=[".c"],
        bridge=bridge,
        fallback=CExtractor(),
    )


def _create_native_java_extractor() -> "LanguageExtractor":
    """Create a native-backed Java extractor with regex fallback."""
    from streamrag.languages.java import JavaExtractor
    from streamrag.parsers.bridge import NativeParserBridge
    from streamrag.parsers.wrapper import NativeExtractor

    bridge = NativeParserBridge(os.path.join(_SOCKET_DIR, "java.sock"))
    return NativeExtractor(
        language_id="java",
        extensions=[".java"],
        bridge=bridge,
        fallback=JavaExtractor(),
    )


def create_default_registry() -> ExtractorRegistry:
    """Create a registry with all built-in extractors.

    Prefers native parser daemons when the parsers package is available,
    falling back to tree-sitter or regex extractors transparently.
    """
    from streamrag.languages.python import PythonExtractor

    registry = ExtractorRegistry()
    registry.register(PythonExtractor())

    _NATIVE_FACTORIES = [
        (_create_native_react_extractor, _create_react_extractor),
        (_create_native_typescript_extractor, lambda: __import__('streamrag.languages.typescript', fromlist=['TypeScriptExtractor']).TypeScriptExtractor()),
        (_create_native_javascript_extractor, lambda: __import__('streamrag.languages.javascript', fromlist=['JavaScriptExtractor']).JavaScriptExtractor()),
        (_create_native_rust_extractor, _create_rust_extractor),
        (_create_native_cpp_extractor, lambda: __import__('streamrag.languages.cpp', fromlist=['CppExtractor']).CppExtractor()),
        (_create_native_c_extractor, lambda: __import__('streamrag.languages.c', fromlist=['CExtractor']).CExtractor()),
        (_create_native_java_extractor, lambda: __import__('streamrag.languages.java', fromlist=['JavaExtractor']).JavaExtractor()),
    ]
    for native_fn, fallback_fn in _NATIVE_FACTORIES:
        try:
            registry.register(native_fn())
        except ImportError:
            logger.debug("Native %s unavailable, using fallback", getattr(native_fn, '__name__', 'unknown'))
            registry.register(fallback_fn())

    return registry
