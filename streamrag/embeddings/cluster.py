"""Subsystem clustering for StreamRAG embeddings."""

import os
from dataclasses import dataclass
from typing import Dict, List

import numpy as np


@dataclass
class Subsystem:
    """A cluster of related code entities forming a subsystem."""

    cluster_id: int
    node_ids: List[str]
    label: str
    centroid: np.ndarray

    def format_summary(self, graph, max_chars: int = 500) -> str:
        """Format a human-readable summary of this subsystem.

        Groups entities by file and lists top names per file.
        """
        by_file: Dict[str, List] = {}
        for nid in self.node_ids:
            node = graph.get_node(nid)
            if node:
                by_file.setdefault(os.path.basename(node.file_path), []).append(node)
        lines = [f"[SR] {self.label} ({len(self.node_ids)} entities, {len(by_file)} files):"]
        for fname, nodes in sorted(by_file.items()):
            names = ", ".join(n.name for n in sorted(nodes, key=lambda n: n.line_start)[:5])
            lines.append(f"  {fname}: {names}")
            if sum(len(l) for l in lines) > max_chars:
                break
        return "\n".join(lines)
