"""Second-pass edge resolution for forward references."""
from typing import List, Dict, Any

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge
from streamrag.bridge.node_finder import NodeFinder


class EdgeResolver:
    """Resolves pending edges in second pass.

    After all nodes are added, resolves forward references that
    couldn't be found in first pass. Uses same NodeFinder but
    with count_attempt=False to avoid double-counting in stats.
    """

    def __init__(self, graph: LiquidGraph, finder: NodeFinder):
        """Initialize edge resolver.

        Args:
            graph: Code graph to add resolved edges to
            finder: Node finder for resolving targets
        """
        self.graph = graph
        self.finder = finder

    def resolve_pending_edge(self, pending: Dict[str, Any]) -> bool:
        """Resolve a single pending edge.

        Args:
            pending: Pending edge dict with source_id, target_name, etc.

        Returns:
            True if resolved and edge created, False otherwise
        """
        source_id = pending["source_id"]
        target_name = pending["target_name"]
        edge_type = pending["edge_type"]
        line_number = pending["line_number"]
        context = pending.get("context", {})

        # Get source node (verify it still exists)
        source_node = self.graph.get_node(source_id)
        if not source_node:
            return False

        # Try to find target (don't count in stats - second pass)
        target_node = self.finder.find_target(
            name=target_name,
            source_file=source_node.file_path,
            context=context,
            count_attempt=False  # Don't double-count
        )

        if target_node:
            # Create edge (line_number not used in GraphEdge)
            edge = GraphEdge(
                source_id=source_id,
                target_id=target_node.id,
                edge_type=edge_type
            )
            self.graph.add_edge(edge)
            return True

        return False

    def resolve_batch(self, pending_edges: List[Dict[str, Any]]) -> Dict[str, int]:
        """Resolve a batch of pending edges.

        Args:
            pending_edges: List of pending edge dicts

        Returns:
            Stats dict with resolved and unresolved counts
        """
        stats = {
            "resolved": 0,
            "unresolved": 0
        }

        for pending in pending_edges:
            if self.resolve_pending_edge(pending):
                stats["resolved"] += 1
            else:
                stats["unresolved"] += 1

        return stats
