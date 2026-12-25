"""Injection gate — decides when and how to inject context into Claude Code sessions."""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING, Dict, List, Optional

logger = logging.getLogger(__name__)

if TYPE_CHECKING:
    import numpy as np
    from streamrag.graph import LiquidGraph


@dataclass
class GateDecision:
    """Result of a gating decision."""

    should_inject: bool
    format_type: str  # "hub", "mini", "impact", "cluster", "silence"
    query_type: str = "unknown"  # "dependency", "architectural", "simple"
    budget: int = 0


# ── Pre-computed query-type centroids ────────────────────────────────────
# Each centroid is the mean embedding of representative example sentences.
# We store the example sentences and compute centroids lazily on first use.

_QUERY_TYPE_EXAMPLES: Dict[str, List[str]] = {
    "dependency": [
        "what calls this function",
        "who uses this module",
        "impact of changing",
        "what depends on this",
        "callers of this method",
    ],
    "architectural": [
        "list all persistence mechanisms",
        "describe the data flow",
        "how does the auth system work",
        "explain the architecture",
        "what subsystems exist",
    ],
    "simple": [
        "fix the bug in this file",
        "rename this variable",
        "update the error message",
        "add a parameter to this function",
        "change the type of this field",
    ],
}

_CENTROIDS: Optional[Dict[str, np.ndarray]] = None


def _get_centroids() -> Dict[str, np.ndarray]:
    """Lazily compute and cache query-type centroids."""
    global _CENTROIDS
    if _CENTROIDS is not None:
        return _CENTROIDS

    import numpy as np
    from streamrag.embeddings.model import embed_texts

    centroids: Dict[str, np.ndarray] = {}
    for qtype, examples in _QUERY_TYPE_EXAMPLES.items():
        embeddings = embed_texts(examples)  # (N, 768)
        centroids[qtype] = embeddings.mean(axis=0)
    _CENTROIDS = centroids
    return _CENTROIDS


# ── Regex fallback patterns ──────────────────────────────────────────────

_SIMPLE_RE = re.compile(
    r"\b(fix|bug|rename|add.*param|update.*line|change.*type|remove|delete|typo)\b",
    re.IGNORECASE,
)

_ARCHITECTURE_RE = re.compile(
    r"\b(list all|how does|describe|architecture|subsystem|pipeline|flow|mechanism|layer|trace.*end.to.end)\b",
    re.IGNORECASE,
)

_DEPENDENCY_RE = re.compile(
    r"\b(who\s+calls|what\s+calls|what\s+uses|what\s+imports|callers?\s+of|depends?\s+on|dependen\w+\s+of|impact\s+of|affects?\s+if|be\s+affected|affected\s+by|what\s+breaks|blast\s+radius|who\s+uses|who\s+imports|what\s+would|refactor\w*|deprecat\w*|migrat\w*)\b",
    re.IGNORECASE,
)

# Format map: query_type -> (format_type, budget)
_FORMAT_MAP: Dict[str, tuple] = {
    "dependency": ("impact", 800),
    "architectural": ("cluster", 1500),
    "simple": ("silence", 0),
}


class InjectionGate:
    """Decides when and how to inject context into Claude Code sessions."""

    HUB_THRESHOLD = 3.0
    MINI_THRESHOLD = 1.0
    HUB_BUDGET = 1000
    MINI_BUDGET = 300

    def __init__(self, graph: "LiquidGraph") -> None:
        self.graph = graph

    def should_inject_on_read(self, file_path: str) -> GateDecision:
        """Rule 1: Score a file by its cross-file connectivity.

        Score = cross_file_callers * 0.4 + cross_file_callees * 0.3
                + len(affected_files) * 0.3

        Returns a GateDecision with format_type hub / mini / silence.
        """
        nodes = self.graph.get_nodes_by_file(file_path)
        if not nodes:
            return GateDecision(should_inject=False, format_type="silence")

        cross_file_callers = 0
        cross_file_callees = 0
        affected_files: set = set()

        for node in nodes:
            # Incoming edges from different files → callers
            for edge in self.graph.get_incoming_edges(node.id):
                src = self.graph.get_node(edge.source_id)
                if src and src.file_path != file_path:
                    cross_file_callers += 1
                    affected_files.add(src.file_path)

            # Outgoing edges to different files → callees
            for edge in self.graph.get_outgoing_edges(node.id):
                tgt = self.graph.get_node(edge.target_id)
                if tgt and tgt.file_path != file_path:
                    cross_file_callees += 1
                    affected_files.add(tgt.file_path)

        score = (
            cross_file_callers * 0.4
            + cross_file_callees * 0.3
            + len(affected_files) * 0.3
        )

        if score >= self.HUB_THRESHOLD:
            return GateDecision(
                should_inject=True, format_type="hub", budget=self.HUB_BUDGET
            )
        if score >= self.MINI_THRESHOLD:
            return GateDecision(
                should_inject=True, format_type="mini", budget=self.MINI_BUDGET
            )
        return GateDecision(should_inject=False, format_type="silence")

    def classify_query(self, prompt: str) -> GateDecision:
        """Rule 2: Classify a user prompt and decide injection format.

        Tries embedding-based classification first, falls back to regex.
        """
        # ── Embedding-based classification ───────────────────────────
        query_type = self._classify_by_embedding(prompt)

        # ── Regex fallback ───────────────────────────────────────────
        if query_type is None:
            query_type = self._classify_by_regex(prompt)

        fmt, budget = _FORMAT_MAP.get(query_type, ("silence", 0))
        should_inject = fmt != "silence"

        return GateDecision(
            should_inject=should_inject,
            format_type=fmt,
            query_type=query_type,
            budget=budget,
        )

    # ── private helpers ──────────────────────────────────────────────────

    # Minimum cosine similarity for embedding classification to be trusted.
    # Below this threshold we fall back to regex to avoid misclassifying
    # non-code or ambiguous prompts.
    EMBEDDING_MIN_SIMILARITY = 0.50

    # Minimum gap between best and second-best similarity. If the margin is
    # too small the classification is ambiguous and we fall back to regex.
    EMBEDDING_MIN_MARGIN = 0.05

    def _classify_by_embedding(self, prompt: str) -> Optional[str]:
        """Embed the prompt, compare to centroids, return best match or None."""
        try:
            import numpy as np
            from streamrag.embeddings.model import embed_texts

            prompt_vec = embed_texts([prompt])  # (1, 768)
            if prompt_vec.shape[0] == 0:
                return None

            centroids = _get_centroids()
            sims: List[tuple] = []

            for qtype, centroid in centroids.items():
                # Cosine similarity
                dot = float(np.dot(prompt_vec[0], centroid))
                norm = float(
                    np.linalg.norm(prompt_vec[0]) * np.linalg.norm(centroid)
                )
                sim = dot / norm if norm > 0 else 0.0
                sims.append((qtype, sim))

            sims.sort(key=lambda x: x[1], reverse=True)
            best_type, best_sim = sims[0]

            # Low confidence: fall back to regex
            if best_sim < self.EMBEDDING_MIN_SIMILARITY:
                return None

            # Ambiguous: best and second-best are too close
            if len(sims) > 1 and (best_sim - sims[1][1]) < self.EMBEDDING_MIN_MARGIN:
                return None

            return best_type
        except Exception as exc:
            logger.warning(
                "Embedding classification failed, falling back to regex: %s", exc
            )
            return None

    @staticmethod
    def _classify_by_regex(prompt: str) -> str:
        """Classify using regex patterns. Returns query type string."""
        # Order: most specific (multi-word) first, then single-word fallback
        if _DEPENDENCY_RE.search(prompt):
            return "dependency"
        if _ARCHITECTURE_RE.search(prompt):
            return "architectural"
        if _SIMPLE_RE.search(prompt):
            return "simple"
        return "simple"
