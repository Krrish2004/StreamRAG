"""External name detection for filtering non-user code."""
from pathlib import Path
from typing import Optional

from streamrag.models import (
    BUILTINS, STDLIB_MODULES, KNOWN_EXTERNAL_PACKAGES, COMMON_ATTR_METHODS,
    NODE_STDLIB_MODULES, KNOWN_RUST_CRATES, JAVA_EXTERNAL_PREFIXES,
)
from streamrag.languages.builtins import (
    TS_BUILTINS, RUST_BUILTINS, CPP_BUILTINS, C_BUILTINS, JAVA_BUILTINS,
    TS_COMMON_METHODS, RUST_COMMON_METHODS, CPP_COMMON_METHODS, C_COMMON_METHODS, JAVA_COMMON_METHODS,
)


def _get_language_builtins(language: str) -> frozenset:
    """Get builtin names for a specific language.

    Args:
        language: Language name (python, typescript, rust, etc.)

    Returns:
        Frozen set of builtin names for the language
    """
    language_map = {
        "python": frozenset(),  # Python uses BUILTINS from models.py
        "typescript": TS_BUILTINS,
        "javascript": TS_BUILTINS,
        "rust": RUST_BUILTINS,
        "cpp": CPP_BUILTINS,
        "c": C_BUILTINS,
        "java": JAVA_BUILTINS,
    }
    return language_map.get(language.lower(), frozenset())


def _get_common_methods(language: str) -> frozenset:
    """Get common method names for a specific language.

    Args:
        language: Language name (python, typescript, rust, etc.)

    Returns:
        Frozen set of common method names for the language
    """
    language_map = {
        "python": COMMON_ATTR_METHODS,
        "typescript": TS_COMMON_METHODS,
        "javascript": TS_COMMON_METHODS,
        "rust": RUST_COMMON_METHODS,
        "cpp": CPP_COMMON_METHODS,
        "c": C_COMMON_METHODS,
        "java": JAVA_COMMON_METHODS,
    }
    return language_map.get(language.lower(), frozenset())


class ExternalDetector:
    """Detects whether a name refers to external (non-user) code.

    External code includes:
    - Language builtins (len, print, str, etc.)
    - Standard library modules (os, sys, json, etc.)
    - Known external packages (numpy, pandas, etc.)
    - Common attribute methods (append, extend, items, etc.)

    This filter prevents creating graph nodes for library code.
    """

    def __init__(self, language: str = "python", graph=None):
        """Initialize detector for a specific language.

        Args:
            language: Programming language for builtin lookup
            graph: Optional LiquidGraph instance for context-aware filtering
        """
        self.language = language
        self._lang_builtins = _get_language_builtins(language)
        self._common_methods = _get_common_methods(language)
        self._graph = graph

    def is_external(
        self,
        name: str,
        receiver: Optional[str] = None,
        qualified_name: Optional[str] = None,
        current_file: str = ""
    ) -> bool:
        """Check if a name refers to external (non-user) code.

        Args:
            name: The name to check
            receiver: Optional receiver object (e.g., 'os' in 'os.path')
            qualified_name: Optional fully qualified name (e.g., 'os.path.join')
            current_file: Current file path for language-specific checks

        Returns:
            True if name is external, False if it's user code
        """
        # Check language-agnostic builtins
        if name in BUILTINS:
            return True

        # Check language-specific builtins
        if name in self._lang_builtins:
            return True

        # Check standard library modules
        if name in STDLIB_MODULES:
            return True

        # Check qualified names from stdlib/external packages
        if qualified_name:
            # Check if qualified name starts with stdlib module
            for stdlib_mod in STDLIB_MODULES:
                if qualified_name.startswith(f"{stdlib_mod}."):
                    return True

            # Check if qualified name starts with known external package
            for ext_pkg in KNOWN_EXTERNAL_PACKAGES:
                if qualified_name.startswith(f"{ext_pkg}."):
                    return True

        # Check receiver against known packages
        if receiver:
            if receiver in STDLIB_MODULES:
                return True
            if receiver in KNOWN_EXTERNAL_PACKAGES:
                return True
            if receiver in BUILTINS:
                return True

        # Extract file extension for language-specific checks
        ext = Path(current_file).suffix if current_file else ""

        # Node.js stdlib modules (for .ts/.js/.tsx/.jsx files)
        if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
            if receiver in NODE_STDLIB_MODULES:
                return True

        # Rust crates (for .rs files)
        if ext == ".rs":
            if receiver in KNOWN_RUST_CRATES:
                return True

        # Java external packages (for .java files)
        if ext == ".java":
            for prefix in JAVA_EXTERNAL_PREFIXES:
                if name.startswith(prefix):
                    return True

        # Check common attribute methods (when receiver unknown)
        # Context-aware: if a node with this name exists in the graph, keep it
        if not receiver and name in self._common_methods:
            if self._graph is not None:
                node = self._graph.get_node_by_name(name)
                if node is not None:
                    return False  # Real user-defined entity, don't filter
            return True

        # Not external - this is user code
        return False

    def is_builtin(self, name: str) -> bool:
        """Check if name is a language builtin.

        Args:
            name: Name to check

        Returns:
            True if name is a builtin
        """
        return name in BUILTINS or name in self._lang_builtins

    def is_stdlib(self, name: str) -> bool:
        """Check if name is a standard library module.

        Args:
            name: Name to check

        Returns:
            True if name is from stdlib
        """
        return name in STDLIB_MODULES

    def is_known_package(self, name: str) -> bool:
        """Check if name is a known external package.

        Args:
            name: Name to check

        Returns:
            True if name is a known external package
        """
        return name in KNOWN_EXTERNAL_PACKAGES
