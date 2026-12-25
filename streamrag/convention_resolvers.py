"""Framework convention resolvers for cross-language edge resolution.

Handles patterns like Tauri invoke('cmd') → Rust #[command] fn cmd,
and barrel re-exports via index.ts / mod.rs.
"""

import os
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import Any, Dict, List, Optional, Set

from streamrag.models import GraphNode


@dataclass
class ConventionMatch:
    """Result of a convention-based resolution."""
    source_name: str
    target_name: str
    target_file: str
    confidence: str  # "high" / "medium" / "low"
    convention: str  # e.g. "tauri_invoke_to_command"


class ConventionResolver(ABC):
    """Base class for framework convention resolvers."""

    @abstractmethod
    def name(self) -> str:
        """Short name identifying this resolver."""
        ...

    @abstractmethod
    def can_resolve(
        self,
        source_file: str,
        called_name: str,
        graph_nodes: Dict[str, GraphNode],
        nodes_by_name: Dict[str, Set[str]],
        nodes_by_type: Optional[Dict[str, Set[str]]] = None,
        callers_of: Optional[Dict[str, Set[str]]] = None,
    ) -> bool:
        """Check if this resolver might handle this call."""
        ...

    @abstractmethod
    def resolve(
        self,
        source_file: str,
        called_name: str,
        graph_nodes: Dict[str, GraphNode],
        nodes_by_name: Dict[str, Set[str]],
        nodes_by_type: Optional[Dict[str, Set[str]]] = None,
        callers_of: Optional[Dict[str, Set[str]]] = None,
    ) -> Optional[ConventionMatch]:
        """Try to resolve the called name using framework conventions."""
        ...


class TauriCommandResolver(ConventionResolver):
    """Resolve TS/JS calls to Rust #[command] / #[tauri::command] functions.

    Handles patterns:
    - invoke('get_users') in TS → #[command] fn get_users in Rust
    - Direct function name matching from TS to decorated Rust functions
    - camelCase to snake_case conversion (e.g. getUsers → get_users)
    """

    _TS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
    _RUST_EXTENSIONS = (".rs",)
    _COMMAND_DECORATORS = {"command", "tauri::command"}

    def name(self) -> str:
        """Return resolver identifier.

        Returns:
            "tauri_command"
        """
        return "tauri_command"

    def can_resolve(self, source_file, called_name, graph_nodes, nodes_by_name,
                    nodes_by_type=None, callers_of=None):
        """Check if source is TS/JS file that might call Rust commands.

        Args:
            source_file: Path to source file
            called_name: Name being called
            graph_nodes: All graph nodes by ID
            nodes_by_name: Node IDs indexed by name

        Returns:
            True if source is TS/JS file
        """
        # Source must be TS/JS
        return any(source_file.endswith(ext) for ext in self._TS_EXTENSIONS)

    def resolve(self, source_file, called_name, graph_nodes, nodes_by_name,
                nodes_by_type=None, callers_of=None):
        """Resolve TS/JS invoke calls to Rust #[command] functions.

        Tries both original name and snake_case conversion (getUsers → get_users).
        Matches against Rust functions with #[command] or #[tauri::command] decorators.

        Args:
            source_file: Path to source file
            called_name: Name being called
            graph_nodes: All graph nodes by ID
            nodes_by_name: Node IDs indexed by name

        Returns:
            ConventionMatch if Rust command function found, None otherwise
        """
        # Generate candidate names: original + snake_case conversion
        candidates = {called_name}
        snake = self._camel_to_snake(called_name)
        if snake != called_name:
            candidates.add(snake)

        # Search for Rust functions with command decorator
        for candidate in candidates:
            node_ids = nodes_by_name.get(candidate, set())
            for nid in node_ids:
                node = graph_nodes.get(nid)
                if node is None:
                    continue
                if not any(node.file_path.endswith(ext) for ext in self._RUST_EXTENSIONS):
                    continue
                if node.type != "function":
                    continue
                decorators = set(node.properties.get("decorators", []))
                if decorators & self._COMMAND_DECORATORS:
                    return ConventionMatch(
                        source_name=called_name,
                        target_name=node.name,
                        target_file=node.file_path,
                        confidence="medium",
                        convention="tauri_invoke_to_command",
                    )

        return None

    @staticmethod
    def _camel_to_snake(name: str) -> str:
        """Convert camelCase to snake_case."""
        s1 = re.sub(r'([A-Z]+)([A-Z][a-z])', r'\1_\2', name)
        return re.sub(r'([a-z\d])([A-Z])', r'\1_\2', s1).lower()


class TauriEventResolver(ConventionResolver):
    """Match Rust emit("event") -> TS listen("event") and vice versa.

    Handles Tauri event system patterns where both sides reference an event
    name string that doesn't correspond to a function definition. Scans
    entities' calls lists in the opposite language to find matching event names.
    """

    _TS_EXTENSIONS = (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs")
    _RUST_EXTENSIONS = (".rs",)

    def name(self) -> str:
        return "tauri_event"

    def can_resolve(self, source_file, called_name, graph_nodes, nodes_by_name,
                    nodes_by_type=None, callers_of=None):
        """Activate when called_name has no function/class definition in graph."""
        node_ids = nodes_by_name.get(called_name, set())
        for nid in node_ids:
            node = graph_nodes.get(nid)
            if node and node.type in ("function", "class"):
                return False  # Has a real definition, let normal resolution handle it
        # Only for Rust or TS/JS sources
        is_rust = any(source_file.endswith(ext) for ext in self._RUST_EXTENSIONS)
        is_ts = any(source_file.endswith(ext) for ext in self._TS_EXTENSIONS)
        return is_rust or is_ts

    def resolve(self, source_file, called_name, graph_nodes, nodes_by_name,
                nodes_by_type=None, callers_of=None):
        """Find cross-language function whose calls list contains called_name."""
        is_rust_source = any(source_file.endswith(ext) for ext in self._RUST_EXTENSIONS)

        # Determine target language extensions
        if is_rust_source:
            target_exts = self._TS_EXTENSIONS
        else:
            target_exts = self._RUST_EXTENSIONS

        # Fast path: use reverse calls index for O(1) lookup
        if callers_of is not None:
            caller_ids = callers_of.get(called_name, set())
            for nid in caller_ids:
                node = graph_nodes.get(nid)
                if node is None or node.type not in ("function", "class"):
                    continue
                if any(node.file_path.endswith(ext) for ext in target_exts):
                    return ConventionMatch(
                        source_name=called_name,
                        target_name=node.name,
                        target_file=node.file_path,
                        confidence="low",
                        convention="tauri_event",
                    )
            return None

        # Medium path: use type index to narrow candidates
        if nodes_by_type is not None:
            candidate_ids = set()
            for ntype in ("function", "class"):
                candidate_ids.update(nodes_by_type.get(ntype, set()))
            for nid in candidate_ids:
                node = graph_nodes.get(nid)
                if node is None:
                    continue
                if not any(node.file_path.endswith(ext) for ext in target_exts):
                    continue
                if called_name in node.properties.get("calls", []):
                    return ConventionMatch(
                        source_name=called_name,
                        target_name=node.name,
                        target_file=node.file_path,
                        confidence="low",
                        convention="tauri_event",
                    )
            return None

        # Slow fallback: scan all nodes
        for node in graph_nodes.values():
            if node.type not in ("function", "class"):
                continue
            if not any(node.file_path.endswith(ext) for ext in target_exts):
                continue
            if called_name in node.properties.get("calls", []):
                return ConventionMatch(
                    source_name=called_name,
                    target_name=node.name,
                    target_file=node.file_path,
                    confidence="low",
                    convention="tauri_event",
                )

        return None


class BarrelReExportResolver(ConventionResolver):
    """Follow barrel re-export chains (index.ts, mod.rs) to find actual definitions.

    Handles patterns:
    - import { Foo } from './components' → components/index.ts re-exports Foo
    - mod.rs re-exports from submodules
    """

    _BARREL_FILES = {"index.ts", "index.tsx", "index.js", "index.jsx", "mod.rs", "__init__.py"}

    def name(self) -> str:
        """Return resolver identifier.

        Returns:
            "barrel_reexport"
        """
        return "barrel_reexport"

    def can_resolve(self, source_file, called_name, graph_nodes, nodes_by_name,
                    nodes_by_type=None, callers_of=None):
        """Check if barrel file imports this name.

        Only activates when index.ts/mod.rs/__init__.py imports called_name.

        Args:
            source_file: Path to source file
            called_name: Name being called
            graph_nodes: All graph nodes by ID
            nodes_by_name: Node IDs indexed by name

        Returns:
            True if barrel file imports this name
        """
        # Use name index to find import nodes with this name (O(k) vs O(N))
        node_ids = nodes_by_name.get(called_name, set())
        for nid in node_ids:
            node = graph_nodes.get(nid)
            if node and node.type == "import":
                base = os.path.basename(node.file_path)
                if base in self._BARREL_FILES:
                    return True
        return False

    def resolve(self, source_file, called_name, graph_nodes, nodes_by_name,
                nodes_by_type=None, callers_of=None):
        """Follow barrel re-exports to find actual definition.

        Finds barrel files (index.ts, mod.rs, __init__.py) that import called_name,
        then locates the actual definition in non-barrel files within those directories.
        Picks definition closest to source file by shared path prefix.

        Args:
            source_file: Path to source file
            called_name: Name being called
            graph_nodes: All graph nodes by ID
            nodes_by_name: Node IDs indexed by name

        Returns:
            ConventionMatch with actual definition location, None if not found
        """
        # Find barrel files that re-export this name
        barrel_files = set()
        for nid in nodes_by_name.get(called_name, ()):
            node = graph_nodes.get(nid)
            if node and node.type == "import":
                base = os.path.basename(node.file_path)
                if base in self._BARREL_FILES:
                    barrel_files.add(os.path.dirname(node.file_path))

        if not barrel_files:
            return None

        # Find the actual definition in a non-barrel file within a barrel's directory tree
        node_ids = nodes_by_name.get(called_name, set())
        definitions = []
        for nid in sorted(node_ids):
            node = graph_nodes.get(nid)
            if node and node.type in ("function", "class", "variable"):
                base = os.path.basename(node.file_path)
                if base not in self._BARREL_FILES:
                    # Only include definitions reachable from a barrel file's directory
                    def_dir = node.file_path.replace("\\", "/")
                    for barrel_dir in barrel_files:
                        norm_barrel = barrel_dir.replace("\\", "/")
                        def_parent = os.path.dirname(def_dir)
                        if (def_dir.startswith(norm_barrel + "/") or def_dir == norm_barrel or
                                norm_barrel.startswith(def_parent + "/") or norm_barrel == def_parent):
                            definitions.append(node)
                            break

        if not definitions:
            return None

        # Pick the definition closest in directory structure to source file
        source_parts = source_file.replace("\\", "/").split("/")
        best = None
        best_score = -1
        for defn in definitions:
            def_parts = defn.file_path.replace("\\", "/").split("/")
            shared = 0
            for a, b in zip(source_parts, def_parts):
                if a == b:
                    shared += 1
                else:
                    break
            if shared > best_score:
                best_score = shared
                best = defn

        if best:
            return ConventionMatch(
                source_name=called_name,
                target_name=best.name,
                target_file=best.file_path,
                confidence="low",
                convention="barrel_reexport",
            )
        return None


class ConventionResolverRegistry:
    """Registry that chains convention resolvers, first match wins."""

    def __init__(self) -> None:
        """Initialize empty resolver registry."""
        self._resolvers: List[ConventionResolver] = []

    def register(self, resolver: ConventionResolver) -> None:
        """Add resolver to end of resolution chain.

        Args:
            resolver: ConventionResolver instance to register
        """
        self._resolvers.append(resolver)

    def resolve(
        self,
        source_file: str,
        called_name: str,
        graph_nodes: Dict[str, GraphNode],
        nodes_by_name: Dict[str, Set[str]],
        nodes_by_type: Optional[Dict[str, Set[str]]] = None,
        callers_of: Optional[Dict[str, Set[str]]] = None,
    ) -> Optional[ConventionMatch]:
        """Try each resolver in order, return first match."""
        for resolver in self._resolvers:
            if resolver.can_resolve(source_file, called_name, graph_nodes, nodes_by_name,
                                    nodes_by_type=nodes_by_type, callers_of=callers_of):
                match = resolver.resolve(source_file, called_name, graph_nodes, nodes_by_name,
                                         nodes_by_type=nodes_by_type, callers_of=callers_of)
                if match is not None:
                    return match
        return None


def create_default_convention_registry() -> ConventionResolverRegistry:
    """Create the default convention resolver registry with all built-in resolvers."""
    registry = ConventionResolverRegistry()
    registry.register(TauriCommandResolver())
    registry.register(TauriEventResolver())
    registry.register(BarrelReExportResolver())
    return registry
