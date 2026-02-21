"""In-memory embedding index with search, incremental updates, and persistence."""

from __future__ import annotations

from typing import Dict, List, Optional, Tuple

import numpy as np

from streamrag.embeddings.model import EMBEDDING_DIM, embed_texts, node_to_embed_text
from streamrag.models import GraphNode


class EmbeddingIndex:
    """In-memory embedding index over graph nodes.

    Maintains a dense float32 matrix of shape ``(N, EMBEDDING_DIM)`` aligned
    with an ordered list of node IDs.  Supports cosine similarity search,
    single-node incremental updates, and NumPy-based persistence.
    """

    def __init__(self) -> None:
        self._node_ids: List[str] = []
        self._id_to_idx: Dict[str, int] = {}
        self.embeddings: np.ndarray = np.empty((0, EMBEDDING_DIM), dtype=np.float32)

    # ------------------------------------------------------------------
    # Properties
    # ------------------------------------------------------------------

    @property
    def size(self) -> int:
        """Number of indexed nodes."""
        return len(self._node_ids)

    # ------------------------------------------------------------------
    # Bulk build
    # ------------------------------------------------------------------

    def build_from_graph(self, graph) -> None:
        """Embed every node in *graph* and populate the index.

        Parameters
        ----------
        graph:
            A ``LiquidGraph`` instance.  Uses ``graph.get_all_nodes()``.
        """
        nodes: List[GraphNode] = graph.get_all_nodes()
        if not nodes:
            self._node_ids = []
            self._id_to_idx = {}
            self.embeddings = np.empty((0, EMBEDDING_DIM), dtype=np.float32)
            return

        texts = [node_to_embed_text(n) for n in nodes]
        self.embeddings = embed_texts(texts)
        self._node_ids = [n.id for n in nodes]
        self._id_to_idx = {nid: i for i, nid in enumerate(self._node_ids)}

    # ------------------------------------------------------------------
    # Search
    # ------------------------------------------------------------------

    def search(self, query: str, top_k: int = 10) -> List[Tuple[str, float]]:
        """Cosine-similarity search over the index.

        Parameters
        ----------
        query:
            Free-text query string.
        top_k:
            Maximum number of results to return.

        Returns
        -------
        list of (node_id, score)
            Results sorted by descending cosine similarity score.
        """
        if self.size == 0:
            return []

        if top_k <= 0:
            return []

        query_vec = embed_texts([query])[0]  # shape (EMBEDDING_DIM,)

        # Cosine similarity: dot(a, b) / (||a|| * ||b||)
        norms = np.linalg.norm(self.embeddings, axis=1)
        query_norm = np.linalg.norm(query_vec)

        # Guard against zero-norm vectors
        denom = norms * query_norm
        denom = np.where(denom == 0, 1.0, denom)

        scores = self.embeddings @ query_vec / denom

        # top_k indices (descending score)
        k = min(top_k, self.size)
        top_indices = np.argpartition(scores, -k)[-k:]
        top_indices = top_indices[np.argsort(scores[top_indices])[::-1]]

        return [(self._node_ids[i], float(scores[i])) for i in top_indices]

    # ------------------------------------------------------------------
    # Single-node access
    # ------------------------------------------------------------------

    def get_embedding(self, node_id: str) -> Optional[np.ndarray]:
        """Return the embedding vector for *node_id*, or ``None``."""
        idx = self._id_to_idx.get(node_id)
        if idx is None:
            return None
        return self.embeddings[idx].copy()

    # ------------------------------------------------------------------
    # Incremental updates
    # ------------------------------------------------------------------

    def update_node(self, node: GraphNode) -> None:
        """Re-embed a single node.

        If the node already exists in the index its vector is updated
        in-place.  Otherwise it is appended.
        """
        text = node_to_embed_text(node)
        vec = embed_texts([text])[0]  # shape (EMBEDDING_DIM,)

        idx = self._id_to_idx.get(node.id)
        if idx is not None:
            # Update in place
            self.embeddings[idx] = vec
        else:
            # Append
            self._id_to_idx[node.id] = len(self._node_ids)
            self._node_ids.append(node.id)
            self.embeddings = np.vstack([self.embeddings, vec[np.newaxis, :]])

    def update_nodes_batch(self, nodes: List[GraphNode]) -> None:
        """Re-embed multiple nodes efficiently.

        Existing nodes are updated in-place; new nodes are appended
        in a single vstack to avoid O(N) copies per node.
        """
        if not nodes:
            return

        texts = [node_to_embed_text(n) for n in nodes]
        vecs = embed_texts(texts)  # (len(nodes), EMBEDDING_DIM)

        new_ids: List[str] = []
        new_vecs: List[np.ndarray] = []

        for node, vec in zip(nodes, vecs):
            idx = self._id_to_idx.get(node.id)
            if idx is not None:
                self.embeddings[idx] = vec
            else:
                new_ids.append(node.id)
                new_vecs.append(vec)

        if new_vecs:
            start_idx = len(self._node_ids)
            self._node_ids.extend(new_ids)
            for i, nid in enumerate(new_ids):
                self._id_to_idx[nid] = start_idx + i
            self.embeddings = np.vstack([self.embeddings] + [v[np.newaxis, :] for v in new_vecs])

    def remove_node(self, node_id: str) -> None:
        """Remove a node from the index.

        Uses swap-with-last for O(1) removal from the dense array.
        """
        idx = self._id_to_idx.get(node_id)
        if idx is None:
            return

        last_idx = len(self._node_ids) - 1

        if idx != last_idx:
            # Swap with last element
            last_id = self._node_ids[last_idx]
            self._node_ids[idx] = last_id
            self._id_to_idx[last_id] = idx
            self.embeddings[idx] = self.embeddings[last_idx]

        # Remove last element
        self._node_ids.pop()
        del self._id_to_idx[node_id]
        self.embeddings = self.embeddings[:len(self._node_ids)]

    # ------------------------------------------------------------------
    # Persistence
    # ------------------------------------------------------------------

    def save(self, path: str) -> None:
        """Save the index to a compressed ``.npz`` file.

        The archive contains:
        - ``embeddings``: the (N, EMBEDDING_DIM) float32 matrix
        - ``node_ids``: the ordered node-ID array (as ``U`` dtype)
        """
        np.savez_compressed(
            path,
            embeddings=self.embeddings,
            node_ids=np.array(self._node_ids, dtype="U"),
        )

    @classmethod
    def load(cls, path: str) -> "EmbeddingIndex":
        """Load an index from a ``.npz`` file previously written by :meth:`save`.

        Returns a new :class:`EmbeddingIndex` instance ready for search.
        """
        data = np.load(path, allow_pickle=False)
        index = cls()
        index.embeddings = data["embeddings"].astype(np.float32)
        index._node_ids = list(data["node_ids"])
        index._id_to_idx = {nid: i for i, nid in enumerate(index._node_ids)}
        return index
