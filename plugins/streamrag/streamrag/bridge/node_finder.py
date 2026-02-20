"""Node finding strategies for resolving names to graph nodes."""
from typing import Optional, Dict, Any, List
from dataclasses import dataclass

from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode
from streamrag.bridge.external_detector import ExternalDetector


@dataclass
class FindContext:
    """Context for node finding operations.

    Attributes:
        source_file: File where the name is referenced
        scope: Current scope (e.g., "file.py::ClassName")
        imports: Import mapping {name: qualified_name}
        receiver: Optional receiver object (e.g., 'obj' in obj.method())
        qualified_name: Optional fully qualified name
    """
    source_file: str
    scope: Optional[str] = None
    imports: Optional[Dict[str, str]] = None
    receiver: Optional[str] = None
    qualified_name: Optional[str] = None


class NodeFinder:
    """Finds graph nodes for code names using multiple strategies.

    Applies strategies in order until a match is found:
    1. External detection (builtins, stdlib) → returns None
    2. Local scope (same file, current class)
    3. Import resolution (via import context)
    4. Global search (by name across all files)

    Reduces complexity from 60-branch monolithic function to
    focused strategy pattern.
    """

    def __init__(self, graph: LiquidGraph, detector: ExternalDetector):
        """Initialize node finder.

        Args:
            graph: Code graph to search
            detector: External name detector
        """
        self.graph = graph
        self.detector = detector
        self._stats = {
            "attempts": 0,
            "resolved": 0,
            "external_skipped": 0,
            "not_found": 0
        }

    def find_target(
        self,
        name: str,
        source_file: str,
        context: Dict[str, Any],
        count_attempt: bool = True
    ) -> Optional[GraphNode]:
        """Find target node for a name reference.

        Args:
            name: Name being referenced
            source_file: File containing the reference
            context: Context dict with scope, imports, etc.
            count_attempt: Whether to count in statistics

        Returns:
            GraphNode if found, None if external or not found
        """
        if count_attempt:
            self._stats["attempts"] += 1

        # Build structured context
        find_ctx = FindContext(
            source_file=source_file,
            scope=context.get("scope"),
            imports=context.get("imports"),
            receiver=context.get("receiver"),
            qualified_name=context.get("qualified_name")
        )

        # Apply strategies
        result = self._find_target_impl(name, find_ctx)

        # Update stats
        if count_attempt:
            if result is None:
                # Check if external or just not found
                if self.detector.is_external(
                    name,
                    receiver=find_ctx.receiver,
                    qualified_name=find_ctx.qualified_name
                ):
                    self._stats["external_skipped"] += 1
                else:
                    self._stats["not_found"] += 1
            else:
                self._stats["resolved"] += 1

        return result

    def _find_target_impl(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[GraphNode]:
        """Implementation of node finding with multiple strategies.

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            GraphNode if found, None otherwise
        """
        # Strategy 1: External detection
        if self.detector.is_external(name, ctx.receiver, ctx.qualified_name):
            return None

        # Strategy 2: Try local scope first (same file)
        node = self._find_in_local_scope(name, ctx)
        if node:
            return node

        # Strategy 3: Try import resolution
        if ctx.imports and name in ctx.imports:
            node = self._find_via_import(name, ctx)
            if node:
                return node

        # Strategy 4: Global search by name
        node = self._find_global(name, ctx)
        return node

    def _find_in_local_scope(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[GraphNode]:
        """Find node in local scope (same file, current class).

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            GraphNode if found in local scope
        """
        # Try current scope first (e.g., class methods)
        if ctx.scope:
            scoped_id = f"{ctx.scope}::{name}"
            node = self.graph.get_node(scoped_id)
            if node:
                return node

        # Try file-level
        file_nodes = self.graph.get_nodes_by_file(ctx.source_file)
        for node in file_nodes:
            if node.name == name:
                return node

        return None

    def _find_via_import(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[GraphNode]:
        """Find node via import resolution.

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            GraphNode if found via imports
        """
        if not ctx.imports or name not in ctx.imports:
            return None

        qualified = ctx.imports[name]
        # Get all nodes with this name
        nodes = self.graph.get_nodes_by_name(name)
        for node in nodes:
            # Match by qualified name or file path
            module_path = qualified.replace(".", "/")
            if (module_path in node.file_path or
                qualified.startswith(node.file_path.replace("/", ".").replace(".py", ""))):
                return node

        return None

    def _find_global(
        self,
        name: str,
        ctx: FindContext
    ) -> Optional[GraphNode]:
        """Find node globally by name.

        Args:
            name: Name to find
            ctx: Finding context

        Returns:
            First matching GraphNode by name
        """
        # Get all nodes with this name
        nodes = self.graph.get_nodes_by_name(name)
        if not nodes:
            return None

        # Prefer nodes from same directory
        if "/" in ctx.source_file:
            same_dir = [
                n for n in nodes
                if n.file_path.startswith(ctx.source_file.rsplit("/", 1)[0])
            ]
            if same_dir:
                return same_dir[0]

        return nodes[0]

    def get_stats(self) -> Dict[str, int]:
        """Get finding statistics.

        Returns:
            Dict with attempts, resolved, external_skipped, not_found counts
        """
        return self._stats.copy()
