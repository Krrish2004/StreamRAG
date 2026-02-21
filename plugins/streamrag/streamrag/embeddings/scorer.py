"""Hybrid scorer combining embedding similarity, graph centrality, and lexical matching."""

from __future__ import annotations

import re
from functools import lru_cache
from typing import List, Tuple

import numpy as np

from streamrag.embeddings.index import EmbeddingIndex
from streamrag.embeddings.model import embed_texts
from streamrag.graph import LiquidGraph


class HybridScorer:
    """Combines embedding similarity, graph centrality, and lexical matching
    into a single ranking score for code entities.

    The final score for each entity is a weighted sum:

        final = W_E * embedding + W_C * centrality + W_L * lexical

    where each component is normalized to [0, 1].
    """

    WEIGHT_EMBEDDING = 0.5
    WEIGHT_CENTRALITY = 0.3
    WEIGHT_LEXICAL = 0.2

    def __init__(self, graph: LiquidGraph, index: EmbeddingIndex) -> None:
        self._graph = graph
        self._index = index
        self._centrality_cache: np.ndarray | None = None

    # ------------------------------------------------------------------
    # Public API
    # ------------------------------------------------------------------

    def rank_entities(self, query: str, top_k: int = 10) -> List[Tuple[str, float]]:
        """Rank indexed entities by hybrid score.

        Parameters
        ----------
        query:
            Free-text query string.
        top_k:
            Maximum number of results to return.

        Returns
        -------
        list of (node_id, score)
            Results sorted by descending final score.  Each score is in
            [0, 1].  Returns [] if the index is empty.
        """
        if self._index.size == 0:
            return []

        if top_k <= 0:
            return []

        embedding_scores = self._embedding_scores(query)
        centrality_scores = self._centrality_scores()
        lexical_scores = self._lexical_scores(query)

        final = (
            self.WEIGHT_EMBEDDING * embedding_scores
            + self.WEIGHT_CENTRALITY * centrality_scores
            + self.WEIGHT_LEXICAL * lexical_scores
        )

        k = min(top_k, len(final))
        top_indices = np.argpartition(final, -k)[-k:]
        top_indices = top_indices[np.argsort(final[top_indices])[::-1]]

        return [
            (self._index._node_ids[i], float(final[i]))
            for i in top_indices
        ]

    # ------------------------------------------------------------------
    # Component scores
    # ------------------------------------------------------------------

    def _embedding_scores(self, query: str) -> np.ndarray:
        """Cosine similarity of *query* against all indexed embeddings.

        Returns an array of shape ``(N,)`` with values normalized to [0, 1]
        via min-max normalization.
        """
        query_vec = embed_texts([query])[0]  # (EMBEDDING_DIM,)

        norms = np.linalg.norm(self._index.embeddings, axis=1)
        query_norm = np.linalg.norm(query_vec)

        denom = norms * query_norm
        denom = np.where(denom == 0, 1.0, denom)

        raw = self._index.embeddings @ query_vec / denom

        # Min-max normalize to [0, 1]
        mn, mx = raw.min(), raw.max()
        if mx - mn < 1e-12:
            return np.zeros_like(raw)
        return (raw - mn) / (mx - mn)

    def _centrality_scores(self) -> np.ndarray:
        """Degree centrality for each indexed node, cached after first call.

        For each node:  ``(in_degree + out_degree) / max_degree``

        Returns array of shape ``(N,)`` in [0, 1].
        """
        if self._centrality_cache is not None:
            return self._centrality_cache

        n = self._index.size
        degrees = np.zeros(n, dtype=np.float64)

        for i, node_id in enumerate(self._index._node_ids):
            in_deg = len(self._graph.get_incoming_edges(node_id))
            out_deg = len(self._graph.get_outgoing_edges(node_id))
            degrees[i] = in_deg + out_deg

        max_deg = degrees.max()
        if max_deg > 0:
            degrees /= max_deg
        self._centrality_cache = degrees
        return self._centrality_cache

    def _lexical_scores(self, query: str) -> np.ndarray:
        """Word-overlap score between *query* and each indexed node name.

        Scoring rules (first match wins):
        - Exact name match -> 1.0
        - Substring match (either direction) -> 0.6
        - CamelCase split overlap -> 0.4 * overlap_ratio

        Returns array of shape ``(N,)`` in [0, 1].
        """
        if not query.strip():
            return np.zeros(self._index.size, dtype=np.float64)

        query_lower = query.lower()
        query_words = set(re.findall(r"\w+", query_lower))

        n = self._index.size
        scores = np.zeros(n, dtype=np.float64)

        for i, node_id in enumerate(self._index._node_ids):
            node = self._graph.get_node(node_id)
            if node is None:
                continue

            name = node.name
            # Use the bare name (after last dot) for matching
            bare = name.rsplit(".", 1)[-1] if "." in name else name
            name_lower = bare.lower()

            # Exact match
            if name_lower in query_words or query_lower == name_lower:
                scores[i] = 1.0
                continue

            # Substring match (either direction)
            if name_lower in query_lower or query_lower in name_lower:
                scores[i] = 0.6
                continue

            # CamelCase split overlap
            name_parts = set(re.findall(r"[a-z]+", name_lower))
            if name_parts and query_words:
                overlap = len(name_parts & query_words)
                ratio = overlap / max(len(name_parts), len(query_words))
                scores[i] = 0.4 * ratio

        return scores
