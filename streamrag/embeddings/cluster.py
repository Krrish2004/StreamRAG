"""Subsystem clustering for StreamRAG embeddings."""

import logging
import math
import os
from collections import Counter
from dataclasses import dataclass
from typing import Dict, List

import numpy as np

logger = logging.getLogger(__name__)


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
        current_len = len(lines[0])
        for fname, nodes in sorted(by_file.items()):
            names = ", ".join(n.name for n in sorted(nodes, key=lambda n: n.line_start)[:5])
            candidate = f"  {fname}: {names}"
            # +1 for the newline separator
            if current_len + 1 + len(candidate) > max_chars:
                break
            lines.append(candidate)
            current_len += 1 + len(candidate)
        return "\n".join(lines)


class SubsystemClusterer:
    """Cluster graph nodes into subsystems using k-means on embeddings."""

    def __init__(self, max_clusters: int = 20) -> None:
        self.max_clusters = max_clusters
        self.clusters: List[Subsystem] = []

    def fit(self, index) -> List[Subsystem]:
        """Cluster all nodes in an EmbeddingIndex.

        If the index has 3 or fewer nodes, all are placed in a single cluster.
        Otherwise k-means is used with k = min(sqrt(n/3), max_clusters), minimum 2.

        Parameters
        ----------
        index:
            An ``EmbeddingIndex`` instance with ``_node_ids``, ``embeddings``,
            and ``size`` attributes.

        Returns
        -------
        list of Subsystem
        """
        from sklearn.cluster import KMeans

        if index.size <= 3:
            if index.size == 0:
                self.clusters = []
                return self.clusters
            # Single cluster with all nodes
            centroid = np.mean(index.embeddings, axis=0) if index.size > 0 else np.zeros(index.embeddings.shape[1])
            label = self._label_from_ids(list(index._node_ids))
            cluster = Subsystem(
                cluster_id=0,
                node_ids=list(index._node_ids),
                label=label,
                centroid=centroid,
            )
            self.clusters = [cluster]
            return self.clusters

        k = min(int(math.sqrt(index.size / 3)), self.max_clusters)
        k = max(k, 2)

        km = KMeans(n_clusters=k, n_init=3, max_iter=100, random_state=42)
        labels = km.fit_predict(index.embeddings)

        clusters: List[Subsystem] = []
        for cluster_id in range(k):
            mask = labels == cluster_id
            node_ids = [index._node_ids[i] for i in range(index.size) if mask[i]]
            if not node_ids:
                continue
            label = self._label_from_ids(node_ids)
            centroid = km.cluster_centers_[cluster_id]
            clusters.append(Subsystem(
                cluster_id=cluster_id,
                node_ids=node_ids,
                label=label,
                centroid=centroid,
            ))

        self.clusters = clusters
        return self.clusters

    def find_clusters_for_query(self, query: str, index, top_k: int = 2) -> List[Subsystem]:
        """Find the most relevant clusters for a query string.

        Embeds the query, then ranks clusters by cosine similarity between the
        query embedding and each cluster centroid.

        Parameters
        ----------
        query:
            Free-text query string.
        index:
            An ``EmbeddingIndex`` instance (used to access the embedding model).
        top_k:
            Number of clusters to return.

        Returns
        -------
        list of Subsystem
            Top clusters sorted by descending similarity.
        """
        from streamrag.embeddings.model import embed_texts

        if not self.clusters:
            return []

        if not query or not query.strip():
            return []

        query_vec = embed_texts([query])[0]  # shape (EMBEDDING_DIM,)

        # Stack centroids into a matrix
        centroids = np.vstack([c.centroid for c in self.clusters])

        # Cosine similarity
        norms = np.linalg.norm(centroids, axis=1)
        query_norm = np.linalg.norm(query_vec)
        denom = norms * query_norm
        denom = np.where(denom == 0, 1.0, denom)
        scores = centroids @ query_vec / denom

        # Top-k
        k = min(top_k, len(self.clusters))
        top_indices = np.argsort(scores)[::-1][:k]

        return [self.clusters[i] for i in top_indices]

    @staticmethod
    def _label_from_ids(node_ids: List[str]) -> str:
        """Generate a human-readable label from node IDs.

        Node IDs are expected to have the format ``file.py::name``.  The label
        groups by file and lists entity names, e.g.
        ``"auth (login, checkAuth, getToken)"``.

        Parameters
        ----------
        node_ids:
            List of node ID strings.

        Returns
        -------
        str
            A descriptive label for the cluster.
        """
        file_names: List[str] = []
        entity_names: List[str] = []

        for nid in node_ids:
            if "::" in nid:
                file_part, name_part = nid.rsplit("::", 1)
                base = os.path.basename(file_part)
                # Strip extension for cleaner label
                root, _ = os.path.splitext(base)
                file_names.append(root)
                entity_names.append(name_part)
            else:
                entity_names.append(nid)

        # Pick the most common file as the label prefix
        if file_names:
            counter = Counter(file_names)
            primary_file = counter.most_common(1)[0][0]
        else:
            primary_file = "unknown"

        # Show up to 3 entity names
        shown = entity_names[:3]
        suffix = f" ({', '.join(shown)})" if shown else ""
        return f"{primary_file}{suffix}"
