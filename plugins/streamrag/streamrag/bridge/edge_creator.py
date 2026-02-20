"""First-pass edge creation with forward reference handling."""
from typing import List, Dict, Any, Optional
from dataclasses import dataclass

from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode, GraphEdge
from streamrag.bridge.node_finder import NodeFinder


@dataclass
class PendingEdge:
    """Edge that couldn't be resolved in first pass.

    Attributes:
        source_id: Source node ID
        target_name: Name of target (not found yet)
        edge_type: Type of edge (calls, imports, etc.)
        line_number: Line where reference occurs
        context: Additional context for resolution
    """
    source_id: str
    target_name: str
    edge_type: str
    line_number: int
    context: Dict[str, Any]


class EdgeCreator:
    """Creates edges in first pass, deferring unresolved references.

    First pass edge creation:
    1. Try to resolve target node
    2. If found, create edge immediately
    3. If not found (forward reference), add to pending list

    Pending edges are resolved in second pass after all nodes exist.
    """

    def __init__(self, graph: LiquidGraph, finder: NodeFinder):
        """Initialize edge creator.

        Args:
            graph: Code graph to add edges to
            finder: Node finder for resolving targets
        """
        self.graph = graph
        self.finder = finder
        self._pending_edges: List[PendingEdge] = []

    def create_edges_for_node(
        self,
        source_node: GraphNode,
        references: List[Dict[str, Any]],
        edge_type: str,
        context: Optional[Dict[str, Any]] = None
    ) -> int:
        """Create edges from source node to referenced names.

        Args:
            source_node: Node making the references
            references: List of reference dicts {name, line, ...}
            edge_type: Type of edge to create (calls, imports, etc.)
            context: Optional context for resolution

        Returns:
            Number of edges created (excludes pending)
        """
        if context is None:
            context = {}

        created_count = 0

        for ref in references:
            target_name = ref["name"]
            line_number = ref.get("line", source_node.line_start)

            # Try to find target
            target_node = self.finder.find_target(
                name=target_name,
                source_file=source_node.file_path,
                context=context,
                count_attempt=True
            )

            if target_node:
                # Create edge immediately
                edge = GraphEdge(
                    source_id=source_node.id,
                    target_id=target_node.id,
                    edge_type=edge_type
                )
                self.graph.add_edge(edge)
                created_count += 1
            else:
                # Defer to second pass (might be forward reference)
                # But only if not external (finder already filtered externals)
                if not self.finder.detector.is_external(target_name):
                    pending = PendingEdge(
                        source_id=source_node.id,
                        target_name=target_name,
                        edge_type=edge_type,
                        line_number=line_number,
                        context=context
                    )
                    self._pending_edges.append(pending)

        return created_count

    def get_pending_edges(self) -> List[Dict[str, Any]]:
        """Get list of pending edges for second pass.

        Returns:
            List of pending edge dicts
        """
        return [
            {
                "source_id": p.source_id,
                "target_name": p.target_name,
                "edge_type": p.edge_type,
                "line_number": p.line_number,
                "context": p.context
            }
            for p in self._pending_edges
        ]

    def clear_pending_edges(self) -> None:
        """Clear pending edges list (after second pass)."""
        self._pending_edges.clear()
