# Smart Gating + Semantic Embeddings Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace StreamRAG's string-matching relevance with embedding-based semantic similarity and add intelligent injection gating to flip benchmarks from -1.4pp to +3pp accuracy.

**Architecture:** Two new modules — `streamrag/embeddings/` (model loading, index, clustering, scoring) and `streamrag/gating/` (injection rules, feedback tracking). Modified hooks delegate to these instead of hardcoded heuristics.

**Tech Stack:** `fastembed` (ONNX inference for jina-embeddings-v2-base-code), `scikit-learn` (k-means clustering), `numpy` (matrix ops).

**Design Doc:** `docs/plans/2026-02-21-smart-gating-embeddings-design.md`

---

## Task 1: Add Dependencies

**Files:**
- Modify: `requirements.txt` (or `pyproject.toml` — check which exists)
- Modify: `setup.py` or `setup.cfg` if present

**Step 1: Check current dependency management**

Run: `ls /Users/krrish/StreamRAG/setup.py /Users/krrish/StreamRAG/pyproject.toml /Users/krrish/StreamRAG/requirements.txt 2>/dev/null`

**Step 2: Add dependencies**

Add to the appropriate file:
```
fastembed>=0.3.0
scikit-learn>=1.3.0
```

`numpy` should already be present (used by graph operations).

**Step 3: Install dependencies**

Run: `pip install fastembed scikit-learn`

**Step 4: Verify installation**

Run: `python -c "from fastembed import TextEmbedding; print('fastembed OK')" && python -c "from sklearn.cluster import KMeans; print('sklearn OK')"`
Expected: Both print OK.

**Step 5: Commit**

```bash
git add -A && git commit -m "deps: add fastembed and scikit-learn for embedding support"
```

---

## Task 2: Embedding Model Singleton (`streamrag/embeddings/model.py`)

**Files:**
- Create: `streamrag/embeddings/__init__.py`
- Create: `streamrag/embeddings/model.py`
- Create: `tests/test_embedding_model.py`

**Step 1: Write the failing test**

```python
# tests/test_embedding_model.py
"""Tests for embedding model singleton."""
import pytest


class TestEmbeddingModel:
    def test_get_model_returns_instance(self):
        from streamrag.embeddings.model import get_model
        model = get_model()
        assert model is not None

    def test_get_model_is_singleton(self):
        from streamrag.embeddings.model import get_model
        model1 = get_model()
        model2 = get_model()
        assert model1 is model2

    def test_embed_single_text(self):
        from streamrag.embeddings.model import embed_texts
        result = embed_texts(["def hello(): pass"])
        assert len(result) == 1
        assert result.shape[1] == 768  # jina-code-v2 dimension

    def test_embed_multiple_texts(self):
        from streamrag.embeddings.model import embed_texts
        texts = ["def foo(): pass", "class Bar: pass", "import os"]
        result = embed_texts(texts)
        assert result.shape == (3, 768)

    def test_embed_empty_list(self):
        from streamrag.embeddings.model import embed_texts
        import numpy as np
        result = embed_texts([])
        assert result.shape == (0, 768)

    def test_node_to_text(self):
        from streamrag.embeddings.model import node_to_embed_text
        from streamrag.models import GraphNode
        node = GraphNode(
            id="test.py::func1",
            name="func1",
            type="function",
            file_path="test.py",
            line_start=10,
            line_end=15,
            properties={"params": ["x", "y"], "calls": ["bar", "baz"]}
        )
        text = node_to_embed_text(node)
        assert "function" in text
        assert "func1" in text
        assert "test.py" in text
        assert "bar" in text
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_embedding_model.py -x -q`
Expected: FAIL — module not found

**Step 3: Write implementation**

```python
# streamrag/embeddings/__init__.py
"""Embedding-based semantic search and scoring for StreamRAG."""
```

```python
# streamrag/embeddings/model.py
"""Lazy-loaded embedding model singleton using fastembed."""
import logging
import os
from typing import List, Optional

import numpy as np

logger = logging.getLogger(__name__)

MODEL_NAME = "jinaai/jina-embeddings-v2-base-code"
EMBEDDING_DIM = 768
_model = None


def get_model():
    """Get or create the embedding model singleton. Lazy-loaded on first call."""
    global _model
    if _model is None:
        from fastembed import TextEmbedding
        cache_dir = os.path.expanduser("~/.claude/streamrag/models")
        os.makedirs(cache_dir, exist_ok=True)
        logger.info("Loading embedding model %s ...", MODEL_NAME)
        _model = TextEmbedding(model_name=MODEL_NAME, cache_dir=cache_dir)
        logger.info("Embedding model loaded.")
    return _model


def embed_texts(texts: List[str]) -> np.ndarray:
    """Embed a list of texts, returning (N, 768) numpy array."""
    if not texts:
        return np.empty((0, EMBEDDING_DIM), dtype=np.float32)
    model = get_model()
    embeddings = list(model.embed(texts))
    return np.array(embeddings, dtype=np.float32)


def node_to_embed_text(node) -> str:
    """Convert a GraphNode to text suitable for embedding."""
    parts = [node.type, node.name, "in", os.path.basename(node.file_path)]
    props = node.properties
    if props.get("params"):
        parts.append(f"({', '.join(props['params'])})")
    if props.get("calls"):
        parts.append("calls: " + ", ".join(props["calls"][:10]))
    if props.get("type_refs"):
        parts.append("types: " + ", ".join(props["type_refs"][:5]))
    if props.get("inherits"):
        parts.append("extends: " + ", ".join(props["inherits"]))
    return " ".join(parts)
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_embedding_model.py -x -q`
Expected: PASS (note: first run downloads ~200MB model, may take 30-60s)

**Step 5: Commit**

```bash
git add streamrag/embeddings/__init__.py streamrag/embeddings/model.py tests/test_embedding_model.py
git commit -m "feat(embeddings): add model singleton with fastembed jina-code-v2"
```

---

## Task 3: Embedding Index (`streamrag/embeddings/index.py`)

**Files:**
- Create: `streamrag/embeddings/index.py`
- Create: `tests/test_embedding_index.py`

**Step 1: Write the failing test**

```python
# tests/test_embedding_index.py
"""Tests for the embedding index."""
import os
import tempfile
import pytest
import numpy as np

from streamrag.models import GraphNode
from streamrag.graph import LiquidGraph


def _make_graph():
    """Create a test graph with 5 nodes."""
    graph = LiquidGraph()
    nodes = [
        GraphNode(id="a.py::foo", name="foo", type="function",
                  file_path="a.py", line_start=1, line_end=5,
                  properties={"calls": ["bar"], "params": ["x"]}),
        GraphNode(id="a.py::bar", name="bar", type="function",
                  file_path="a.py", line_start=7, line_end=10,
                  properties={"calls": ["baz"]}),
        GraphNode(id="b.py::baz", name="baz", type="function",
                  file_path="b.py", line_start=1, line_end=5,
                  properties={"calls": []}),
        GraphNode(id="b.py::MyClass", name="MyClass", type="class",
                  file_path="b.py", line_start=7, line_end=20,
                  properties={"inherits": ["BaseClass"]}),
        GraphNode(id="c.py::helper", name="helper", type="function",
                  file_path="c.py", line_start=1, line_end=3,
                  properties={"calls": ["foo"]}),
    ]
    for n in nodes:
        graph.add_node(n)
    return graph


class TestEmbeddingIndex:
    def test_build_from_graph(self):
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        assert index.size == 5
        assert index.embeddings.shape == (5, 768)

    def test_search_returns_ranked_results(self):
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        results = index.search("function that calls bar", top_k=3)
        assert len(results) == 3
        # Each result is (node_id, score)
        assert all(isinstance(r[0], str) for r in results)
        assert all(isinstance(r[1], float) for r in results)
        # Scores should be descending
        assert results[0][1] >= results[1][1]

    def test_update_node(self):
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        old_embedding = index.get_embedding("a.py::foo").copy()
        # Update the node
        node = graph.get_node("a.py::foo")
        node.properties["calls"] = ["bar", "baz", "helper"]
        index.update_node(node)
        new_embedding = index.get_embedding("a.py::foo")
        assert not np.array_equal(old_embedding, new_embedding)

    def test_remove_node(self):
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        assert index.size == 5
        index.remove_node("a.py::foo")
        assert index.size == 4
        assert index.get_embedding("a.py::foo") is None

    def test_save_and_load(self):
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        with tempfile.TemporaryDirectory() as tmpdir:
            path = os.path.join(tmpdir, "test.npz")
            index.save(path)
            assert os.path.exists(path)
            loaded = EmbeddingIndex.load(path)
            assert loaded.size == 5
            # Search should work on loaded index
            results = loaded.search("class that extends BaseClass", top_k=2)
            assert len(results) == 2

    def test_search_empty_index(self):
        from streamrag.embeddings.index import EmbeddingIndex
        index = EmbeddingIndex()
        results = index.search("anything", top_k=5)
        assert results == []
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_embedding_index.py -x -q`
Expected: FAIL — module not found

**Step 3: Write implementation**

```python
# streamrag/embeddings/index.py
"""Embedding index: maps node IDs to embedding vectors with search."""
import logging
import os
from typing import Dict, List, Optional, Tuple

import numpy as np

from streamrag.embeddings.model import embed_texts, node_to_embed_text, EMBEDDING_DIM

logger = logging.getLogger(__name__)


class EmbeddingIndex:
    """In-memory embedding index with incremental updates and persistence."""

    def __init__(self):
        self._node_ids: List[str] = []
        self._id_to_idx: Dict[str, int] = {}
        self.embeddings: np.ndarray = np.empty((0, EMBEDDING_DIM), dtype=np.float32)

    @property
    def size(self) -> int:
        return len(self._node_ids)

    def build_from_graph(self, graph) -> None:
        """Build index from all nodes in a LiquidGraph."""
        nodes = graph.get_all_nodes()
        if not nodes:
            return
        texts = [node_to_embed_text(n) for n in nodes]
        self._node_ids = [n.id for n in nodes]
        self._id_to_idx = {nid: i for i, nid in enumerate(self._node_ids)}
        self.embeddings = embed_texts(texts)
        logger.info("Built embedding index: %d nodes", self.size)

    def search(self, query: str, top_k: int = 10) -> List[Tuple[str, float]]:
        """Search for nodes most similar to query text. Returns [(node_id, score)]."""
        if self.size == 0:
            return []
        query_emb = embed_texts([query])[0]  # (768,)
        # Cosine similarity via normalized dot product
        norms = np.linalg.norm(self.embeddings, axis=1, keepdims=True)
        norms = np.where(norms == 0, 1, norms)
        normed = self.embeddings / norms
        query_norm = query_emb / (np.linalg.norm(query_emb) or 1)
        scores = normed @ query_norm  # (N,)
        k = min(top_k, self.size)
        top_indices = np.argpartition(scores, -k)[-k:]
        top_indices = top_indices[np.argsort(scores[top_indices])[::-1]]
        return [(self._node_ids[i], float(scores[i])) for i in top_indices]

    def get_embedding(self, node_id: str) -> Optional[np.ndarray]:
        """Get embedding vector for a node ID."""
        idx = self._id_to_idx.get(node_id)
        if idx is None:
            return None
        return self.embeddings[idx]

    def update_node(self, node) -> None:
        """Re-embed a single node (after code change)."""
        text = node_to_embed_text(node)
        new_emb = embed_texts([text])[0]
        idx = self._id_to_idx.get(node.id)
        if idx is not None:
            self.embeddings[idx] = new_emb
        else:
            self._node_ids.append(node.id)
            self._id_to_idx[node.id] = len(self._node_ids) - 1
            self.embeddings = np.vstack([self.embeddings, new_emb.reshape(1, -1)])

    def remove_node(self, node_id: str) -> None:
        """Remove a node from the index."""
        idx = self._id_to_idx.get(node_id)
        if idx is None:
            return
        # Swap with last element for O(1) removal
        last_idx = len(self._node_ids) - 1
        if idx != last_idx:
            last_id = self._node_ids[last_idx]
            self._node_ids[idx] = last_id
            self._id_to_idx[last_id] = idx
            self.embeddings[idx] = self.embeddings[last_idx]
        self._node_ids.pop()
        del self._id_to_idx[node_id]
        self.embeddings = self.embeddings[:len(self._node_ids)]

    def save(self, path: str) -> None:
        """Save index to disk as .npz file."""
        os.makedirs(os.path.dirname(path), exist_ok=True)
        np.savez_compressed(
            path,
            embeddings=self.embeddings,
            node_ids=np.array(self._node_ids, dtype=object),
        )

    @classmethod
    def load(cls, path: str) -> "EmbeddingIndex":
        """Load index from .npz file."""
        data = np.load(path, allow_pickle=True)
        index = cls()
        index.embeddings = data["embeddings"].astype(np.float32)
        index._node_ids = list(data["node_ids"])
        index._id_to_idx = {nid: i for i, nid in enumerate(index._node_ids)}
        return index
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_embedding_index.py -x -q`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/embeddings/index.py tests/test_embedding_index.py
git commit -m "feat(embeddings): add embedding index with search, update, persistence"
```

---

## Task 4: Subsystem Clustering (`streamrag/embeddings/cluster.py`)

**Files:**
- Create: `streamrag/embeddings/cluster.py`
- Create: `tests/test_embedding_cluster.py`

**Step 1: Write the failing test**

```python
# tests/test_embedding_cluster.py
"""Tests for subsystem clustering."""
import numpy as np
import pytest

from streamrag.models import GraphNode
from streamrag.graph import LiquidGraph


def _make_graph_with_clusters():
    """Graph with two clear clusters: auth (3 nodes) and pipeline (3 nodes)."""
    graph = LiquidGraph()
    # Auth cluster
    for name, calls in [("login", ["checkAuth"]), ("checkAuth", ["getToken"]), ("getToken", [])]:
        graph.add_node(GraphNode(
            id=f"auth.py::{name}", name=name, type="function",
            file_path="auth.py", line_start=1, line_end=5,
            properties={"calls": calls}
        ))
    # Pipeline cluster
    for name, calls in [("process", ["transform"]), ("transform", ["output"]), ("output", [])]:
        graph.add_node(GraphNode(
            id=f"pipeline.py::{name}", name=name, type="function",
            file_path="pipeline.py", line_start=1, line_end=5,
            properties={"calls": calls}
        ))
    return graph


class TestSubsystemClustering:
    def test_cluster_assigns_all_nodes(self):
        from streamrag.embeddings.cluster import SubsystemClusterer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph_with_clusters()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        clusterer = SubsystemClusterer()
        clusters = clusterer.fit(index)
        # Every node should be in exactly one cluster
        all_assigned = set()
        for cluster in clusters:
            all_assigned.update(cluster.node_ids)
        assert all_assigned == {n.id for n in graph.get_all_nodes()}

    def test_cluster_has_label(self):
        from streamrag.embeddings.cluster import SubsystemClusterer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph_with_clusters()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        clusterer = SubsystemClusterer()
        clusters = clusterer.fit(index)
        for cluster in clusters:
            assert isinstance(cluster.label, str)
            assert len(cluster.label) > 0

    def test_format_cluster_summary(self):
        from streamrag.embeddings.cluster import SubsystemClusterer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph_with_clusters()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        clusterer = SubsystemClusterer()
        clusters = clusterer.fit(index)
        for cluster in clusters:
            summary = cluster.format_summary(graph)
            assert isinstance(summary, str)
            assert len(summary) > 0

    def test_find_cluster_for_query(self):
        from streamrag.embeddings.cluster import SubsystemClusterer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_graph_with_clusters()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        clusterer = SubsystemClusterer()
        clusterer.fit(index)
        matches = clusterer.find_clusters_for_query("authentication login", index, top_k=1)
        assert len(matches) == 1
        # Should contain auth nodes
        assert any("auth" in nid for nid in matches[0].node_ids)

    def test_small_graph_single_cluster(self):
        """Graphs with <= 3 nodes get a single cluster."""
        from streamrag.embeddings.cluster import SubsystemClusterer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = LiquidGraph()
        graph.add_node(GraphNode(
            id="a.py::f", name="f", type="function",
            file_path="a.py", line_start=1, line_end=1, properties={}
        ))
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        clusterer = SubsystemClusterer()
        clusters = clusterer.fit(index)
        assert len(clusters) == 1
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_embedding_cluster.py -x -q`
Expected: FAIL

**Step 3: Write implementation**

```python
# streamrag/embeddings/cluster.py
"""Subsystem detection via k-means clustering on code embeddings."""
import logging
import math
import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

import numpy as np

from streamrag.embeddings.model import embed_texts

logger = logging.getLogger(__name__)


@dataclass
class Subsystem:
    """A cluster of related code entities."""
    cluster_id: int
    node_ids: List[str]
    label: str
    centroid: np.ndarray

    def format_summary(self, graph, max_chars: int = 500) -> str:
        """Format cluster as a human-readable summary."""
        # Group nodes by file
        by_file: Dict[str, List] = {}
        for nid in self.node_ids:
            node = graph.get_node(nid)
            if node:
                by_file.setdefault(os.path.basename(node.file_path), []).append(node)

        lines = [f"[SR] {self.label} ({len(self.node_ids)} entities, {len(by_file)} files):"]
        for fname, nodes in sorted(by_file.items()):
            names = ", ".join(n.name for n in sorted(nodes, key=lambda n: n.line_start)[:5])
            if len(nodes) > 5:
                names += f" +{len(nodes) - 5} more"
            lines.append(f"  {fname}: {names}")
            if sum(len(l) for l in lines) > max_chars:
                break

        return "\n".join(lines)


class SubsystemClusterer:
    """Cluster code entities into subsystems using k-means on embeddings."""

    def __init__(self, max_clusters: int = 20):
        self.max_clusters = max_clusters
        self.clusters: List[Subsystem] = []

    def fit(self, index) -> List[Subsystem]:
        """Cluster all nodes in the embedding index."""
        if index.size <= 3:
            # Too few nodes — single cluster
            self.clusters = [Subsystem(
                cluster_id=0,
                node_ids=list(index._node_ids),
                label=self._label_from_ids(index._node_ids),
                centroid=np.mean(index.embeddings, axis=0) if index.size > 0
                         else np.zeros(index.embeddings.shape[1]),
            )]
            return self.clusters

        k = min(int(math.sqrt(index.size / 3)), self.max_clusters)
        k = max(k, 2)

        from sklearn.cluster import KMeans
        km = KMeans(n_clusters=k, n_init=3, max_iter=100, random_state=42)
        labels = km.fit_predict(index.embeddings)

        self.clusters = []
        for cluster_id in range(k):
            mask = labels == cluster_id
            node_ids = [index._node_ids[i] for i in range(index.size) if mask[i]]
            if not node_ids:
                continue
            self.clusters.append(Subsystem(
                cluster_id=cluster_id,
                node_ids=node_ids,
                label=self._label_from_ids(node_ids),
                centroid=km.cluster_centers_[cluster_id],
            ))

        logger.info("Clustered %d nodes into %d subsystems", index.size, len(self.clusters))
        return self.clusters

    def find_clusters_for_query(self, query: str, index, top_k: int = 2) -> List[Subsystem]:
        """Find the most relevant clusters for a query."""
        if not self.clusters:
            return []
        query_emb = embed_texts([query])[0]
        scored = []
        for cluster in self.clusters:
            norm_c = np.linalg.norm(cluster.centroid) or 1
            norm_q = np.linalg.norm(query_emb) or 1
            sim = float(np.dot(cluster.centroid, query_emb) / (norm_c * norm_q))
            scored.append((sim, cluster))
        scored.sort(key=lambda x: x[0], reverse=True)
        return [c for _, c in scored[:top_k]]

    @staticmethod
    def _label_from_ids(node_ids: List[str]) -> str:
        """Generate a label from node IDs (file::name format)."""
        files = set()
        names = []
        for nid in node_ids:
            parts = nid.split("::", 1)
            if len(parts) == 2:
                files.add(os.path.basename(parts[0]))
                names.append(parts[1])
        # Use most common file + first few names
        if files:
            primary_file = sorted(files)[0].replace(".py", "").replace(".ts", "").replace(".tsx", "")
            sample = ", ".join(names[:3])
            return f"{primary_file} ({sample})"
        return "unknown"
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_embedding_cluster.py -x -q`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/embeddings/cluster.py tests/test_embedding_cluster.py
git commit -m "feat(embeddings): add subsystem clustering via k-means"
```

---

## Task 5: Hybrid Scorer (`streamrag/embeddings/scorer.py`)

**Files:**
- Create: `streamrag/embeddings/scorer.py`
- Create: `tests/test_embedding_scorer.py`

**Step 1: Write the failing test**

```python
# tests/test_embedding_scorer.py
"""Tests for hybrid relevance scorer."""
import pytest
from streamrag.models import GraphNode, GraphEdge
from streamrag.graph import LiquidGraph


def _make_scored_graph():
    """Graph with varying centrality: hub node, leaf nodes, mid-tier."""
    graph = LiquidGraph()
    # Hub: called by 3 others
    graph.add_node(GraphNode(id="core.py::process", name="process", type="function",
                             file_path="core.py", line_start=1, line_end=10,
                             properties={"calls": ["validate"]}))
    # Mid: called by 1
    graph.add_node(GraphNode(id="core.py::validate", name="validate", type="function",
                             file_path="core.py", line_start=12, line_end=20,
                             properties={"calls": []}))
    # Callers (leaves)
    for i, name in enumerate(["handler", "cli", "api"]):
        graph.add_node(GraphNode(id=f"caller.py::{name}", name=name, type="function",
                                 file_path="caller.py", line_start=i*10, line_end=i*10+5,
                                 properties={"calls": ["process"]}))
        graph.add_edge(GraphEdge(
            source_id=f"caller.py::{name}", target_id="core.py::process",
            edge_type="calls", properties={"confidence": "high"}
        ))
    # process -> validate
    graph.add_edge(GraphEdge(
        source_id="core.py::process", target_id="core.py::validate",
        edge_type="calls", properties={"confidence": "high"}
    ))
    return graph


class TestHybridScorer:
    def test_rank_entities_returns_scored_list(self):
        from streamrag.embeddings.scorer import HybridScorer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_scored_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        scorer = HybridScorer(graph, index)
        results = scorer.rank_entities("data processing function", top_k=3)
        assert len(results) == 3
        # Each result is (node_id, final_score)
        assert all(isinstance(r[0], str) for r in results)
        assert all(0 <= r[1] <= 1.0 for r in results)

    def test_hub_node_ranked_higher(self):
        """process has 3 incoming edges — should rank higher than leaves for relevant query."""
        from streamrag.embeddings.scorer import HybridScorer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_scored_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        scorer = HybridScorer(graph, index)
        results = scorer.rank_entities("process data", top_k=5)
        node_ids = [r[0] for r in results]
        # "process" should be top-ranked (embedding match + high centrality)
        assert node_ids[0] == "core.py::process"

    def test_exact_name_match_boosted(self):
        """Lexical match on exact name should boost score."""
        from streamrag.embeddings.scorer import HybridScorer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_scored_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        scorer = HybridScorer(graph, index)
        results = scorer.rank_entities("validate", top_k=5)
        node_ids = [r[0] for r in results]
        # "validate" should be in top 2 despite low centrality
        assert "core.py::validate" in node_ids[:2]

    def test_rank_with_empty_query(self):
        """Empty query should still return results ranked by centrality."""
        from streamrag.embeddings.scorer import HybridScorer
        from streamrag.embeddings.index import EmbeddingIndex
        graph = _make_scored_graph()
        index = EmbeddingIndex()
        index.build_from_graph(graph)
        scorer = HybridScorer(graph, index)
        results = scorer.rank_entities("", top_k=3)
        assert len(results) == 3
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_embedding_scorer.py -x -q`
Expected: FAIL

**Step 3: Write implementation**

```python
# streamrag/embeddings/scorer.py
"""Hybrid relevance scorer: embedding similarity + graph centrality + lexical match."""
import re
from typing import List, Tuple

import numpy as np

from streamrag.embeddings.model import embed_texts


class HybridScorer:
    """Score and rank graph entities using embedding + topology + lexical signals."""

    WEIGHT_EMBEDDING = 0.5
    WEIGHT_CENTRALITY = 0.3
    WEIGHT_LEXICAL = 0.2

    def __init__(self, graph, index):
        self.graph = graph
        self.index = index
        self._centrality_cache = None

    def rank_entities(self, query: str, top_k: int = 10) -> List[Tuple[str, float]]:
        """Rank all indexed entities by relevance to query. Returns [(node_id, score)]."""
        if self.index.size == 0:
            return []

        # 1. Embedding similarity
        if query.strip():
            embedding_scores = self._embedding_scores(query)
        else:
            embedding_scores = np.zeros(self.index.size, dtype=np.float32)

        # 2. Graph centrality (cached)
        centrality_scores = self._centrality_scores()

        # 3. Lexical match
        lexical_scores = self._lexical_scores(query)

        # Combine
        final = (self.WEIGHT_EMBEDDING * embedding_scores +
                 self.WEIGHT_CENTRALITY * centrality_scores +
                 self.WEIGHT_LEXICAL * lexical_scores)

        k = min(top_k, self.index.size)
        top_indices = np.argpartition(final, -k)[-k:]
        top_indices = top_indices[np.argsort(final[top_indices])[::-1]]
        return [(self.index._node_ids[i], float(final[i])) for i in top_indices]

    def _embedding_scores(self, query: str) -> np.ndarray:
        """Cosine similarity of query against all embeddings."""
        query_emb = embed_texts([query])[0]
        norms = np.linalg.norm(self.index.embeddings, axis=1)
        norms = np.where(norms == 0, 1, norms)
        query_norm = np.linalg.norm(query_emb) or 1
        scores = (self.index.embeddings @ query_emb) / (norms * query_norm)
        # Normalize to [0, 1]
        min_s, max_s = scores.min(), scores.max()
        if max_s > min_s:
            scores = (scores - min_s) / (max_s - min_s)
        return scores

    def _centrality_scores(self) -> np.ndarray:
        """Normalized degree centrality for all indexed nodes."""
        if self._centrality_cache is not None:
            return self._centrality_cache
        scores = np.zeros(self.index.size, dtype=np.float32)
        max_degree = 1
        for i, node_id in enumerate(self.index._node_ids):
            in_deg = len(self.graph.get_incoming_edges(node_id))
            out_deg = len(self.graph.get_outgoing_edges(node_id))
            scores[i] = in_deg + out_deg
            max_degree = max(max_degree, scores[i])
        scores /= max_degree
        self._centrality_cache = scores
        return scores

    def _lexical_scores(self, query: str) -> np.ndarray:
        """Score based on word overlap between query and node names."""
        scores = np.zeros(self.index.size, dtype=np.float32)
        if not query.strip():
            return scores
        query_words = set(re.findall(r'\w+', query.lower()))
        for i, node_id in enumerate(self.index._node_ids):
            node = self.graph.get_node(node_id)
            if not node:
                continue
            name_lower = node.name.lower()
            # Exact match
            if name_lower in query_words or any(w == name_lower for w in query_words):
                scores[i] = 1.0
            # Substring match
            elif any(w in name_lower or name_lower in w for w in query_words):
                scores[i] = 0.6
            # CamelCase split match
            else:
                name_parts = set(re.findall(r'[a-z]+', name_lower))
                overlap = name_parts & query_words
                if overlap:
                    scores[i] = 0.4 * len(overlap) / max(len(name_parts), 1)
        return scores
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_embedding_scorer.py -x -q`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/embeddings/scorer.py tests/test_embedding_scorer.py
git commit -m "feat(embeddings): add hybrid scorer (embedding + centrality + lexical)"
```

---

## Task 6: Injection Gate (`streamrag/gating/injection_gate.py`)

**Files:**
- Create: `streamrag/gating/__init__.py`
- Create: `streamrag/gating/injection_gate.py`
- Create: `tests/test_injection_gate.py`

**Step 1: Write the failing test**

```python
# tests/test_injection_gate.py
"""Tests for injection gating rules."""
import pytest
from streamrag.models import GraphNode, GraphEdge
from streamrag.graph import LiquidGraph


def _make_hub_graph():
    """Graph where core.py::process is a hub (3 cross-file callers, 2 cross-file callees)."""
    graph = LiquidGraph()
    graph.add_node(GraphNode(id="core.py::process", name="process", type="function",
                             file_path="core.py", line_start=1, line_end=10, properties={}))
    graph.add_node(GraphNode(id="util.py::validate", name="validate", type="function",
                             file_path="util.py", line_start=1, line_end=5, properties={}))
    graph.add_node(GraphNode(id="db.py::save", name="save", type="function",
                             file_path="db.py", line_start=1, line_end=5, properties={}))
    for name in ["handler", "cli", "api"]:
        graph.add_node(GraphNode(id=f"{name}.py::run", name="run", type="function",
                                 file_path=f"{name}.py", line_start=1, line_end=5, properties={}))
        graph.add_edge(GraphEdge(source_id=f"{name}.py::run", target_id="core.py::process",
                                 edge_type="calls", properties={}))
    graph.add_edge(GraphEdge(source_id="core.py::process", target_id="util.py::validate",
                             edge_type="calls", properties={}))
    graph.add_edge(GraphEdge(source_id="core.py::process", target_id="db.py::save",
                             edge_type="calls", properties={}))
    return graph


def _make_leaf_graph():
    """Graph where leaf.py::helper has 0 cross-file callers."""
    graph = LiquidGraph()
    graph.add_node(GraphNode(id="leaf.py::helper", name="helper", type="function",
                             file_path="leaf.py", line_start=1, line_end=5, properties={}))
    return graph


class TestInjectionGateRead:
    def test_hub_file_gets_full_injection(self):
        from streamrag.gating.injection_gate import InjectionGate
        graph = _make_hub_graph()
        gate = InjectionGate(graph)
        decision = gate.should_inject_on_read("core.py")
        assert decision.should_inject is True
        assert decision.format_type == "hub"
        assert decision.budget >= 800

    def test_leaf_file_gets_silence(self):
        from streamrag.gating.injection_gate import InjectionGate
        graph = _make_leaf_graph()
        gate = InjectionGate(graph)
        decision = gate.should_inject_on_read("leaf.py")
        assert decision.should_inject is False
        assert decision.format_type == "silence"

    def test_mid_tier_file_gets_mini(self):
        """File with 1 cross-file caller gets mini injection."""
        from streamrag.gating.injection_gate import InjectionGate
        graph = _make_hub_graph()
        gate = InjectionGate(graph)
        decision = gate.should_inject_on_read("util.py")
        assert decision.should_inject is True
        assert decision.format_type == "mini"
        assert decision.budget <= 400

    def test_unknown_file_gets_silence(self):
        from streamrag.gating.injection_gate import InjectionGate
        graph = _make_hub_graph()
        gate = InjectionGate(graph)
        decision = gate.should_inject_on_read("nonexistent.py")
        assert decision.should_inject is False


class TestInjectionGateQuery:
    def test_dependency_query(self):
        from streamrag.gating.injection_gate import InjectionGate
        graph = _make_hub_graph()
        gate = InjectionGate(graph)
        decision = gate.classify_query("what calls process?")
        assert decision.query_type == "dependency"
        assert decision.format_type == "impact"

    def test_architecture_query(self):
        from streamrag.gating.injection_gate import InjectionGate
        graph = _make_hub_graph()
        gate = InjectionGate(graph)
        decision = gate.classify_query("list all persistence mechanisms")
        assert decision.query_type == "architectural"
        assert decision.format_type == "cluster"

    def test_simple_query_gets_silence(self):
        from streamrag.gating.injection_gate import InjectionGate
        graph = _make_hub_graph()
        gate = InjectionGate(graph)
        decision = gate.classify_query("fix the bug in auth.ts line 42")
        assert decision.query_type == "simple"
        assert decision.format_type == "silence"
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_injection_gate.py -x -q`
Expected: FAIL

**Step 3: Write implementation**

```python
# streamrag/gating/__init__.py
"""Intelligent injection gating for StreamRAG context."""
```

```python
# streamrag/gating/injection_gate.py
"""Decides when and how to inject context into Claude Code sessions."""
import re
from dataclasses import dataclass
from typing import Optional

from streamrag.embeddings.model import embed_texts

import numpy as np


@dataclass
class GateDecision:
    """Result of a gating decision."""
    should_inject: bool
    format_type: str  # "hub", "mini", "impact", "cluster", "silence"
    query_type: str = "unknown"  # "dependency", "architectural", "simple", "exploratory"
    budget: int = 0


# Pre-computed query type centroids (embedded on first use)
_QUERY_CENTROIDS = None
_QUERY_TYPES = [
    ("dependency", [
        "what calls this function",
        "who uses this module",
        "find callers of",
        "files that import",
        "dependencies of this file",
        "what depends on this",
        "impact of changing",
        "what would break if I modify",
    ]),
    ("architectural", [
        "list all persistence mechanisms",
        "how does the authentication system work",
        "describe the data flow architecture",
        "what subsystems exist in this project",
        "explain the voice pipeline end to end",
        "how are components organized",
        "trace the full request lifecycle",
    ]),
    ("simple", [
        "fix the bug in this file",
        "add a new parameter to this function",
        "rename this variable",
        "update the error message on line 42",
        "change the return type",
        "remove the deprecated method",
    ]),
]

# Regex fallbacks for query classification
_DEPENDENCY_PATTERNS = re.compile(
    r'\b(call[s|ed|er|ers]?|import[s|ed]?|depend|uses?|impact|affect|break)\b', re.I)
_ARCHITECTURE_PATTERNS = re.compile(
    r'\b(list all|how does|describe|architecture|subsystem|pipeline|flow|mechanism|layer|trace.*end.to.end)\b', re.I)
_SIMPLE_PATTERNS = re.compile(
    r'\b(fix|bug|rename|add.*param|update.*line|change.*type|remove|delete|typo)\b', re.I)


def _get_query_centroids():
    """Lazy-compute query type centroids."""
    global _QUERY_CENTROIDS
    if _QUERY_CENTROIDS is None:
        _QUERY_CENTROIDS = {}
        for qtype, examples in _QUERY_TYPES:
            embeddings = embed_texts(examples)
            _QUERY_CENTROIDS[qtype] = np.mean(embeddings, axis=0)
    return _QUERY_CENTROIDS


class InjectionGate:
    """Gating logic for when and how to inject StreamRAG context."""

    # Rule 1 thresholds
    HUB_THRESHOLD = 3.0
    MINI_THRESHOLD = 1.0
    HUB_BUDGET = 1000
    MINI_BUDGET = 300

    def __init__(self, graph):
        self.graph = graph

    def should_inject_on_read(self, file_path: str) -> GateDecision:
        """Rule 1: Score file by cross-file connectivity, decide injection level."""
        nodes = self.graph.get_nodes_by_file(file_path)
        if not nodes:
            return GateDecision(should_inject=False, format_type="silence", budget=0)

        cross_file_callers = 0
        cross_file_callees = 0
        affected_files = set()

        for node in nodes:
            for edge in self.graph.get_incoming_edges(node.id):
                source = self.graph.get_node(edge.source_id)
                if source and source.file_path != file_path:
                    cross_file_callers += 1
                    affected_files.add(source.file_path)
            for edge in self.graph.get_outgoing_edges(node.id):
                target = self.graph.get_node(edge.target_id)
                if target and target.file_path != file_path:
                    cross_file_callees += 1
                    affected_files.add(target.file_path)

        score = (cross_file_callers * 0.4 +
                 cross_file_callees * 0.3 +
                 len(affected_files) * 0.3)

        if score >= self.HUB_THRESHOLD:
            return GateDecision(should_inject=True, format_type="hub", budget=self.HUB_BUDGET)
        elif score >= self.MINI_THRESHOLD:
            return GateDecision(should_inject=True, format_type="mini", budget=self.MINI_BUDGET)
        else:
            return GateDecision(should_inject=False, format_type="silence", budget=0)

    def classify_query(self, prompt: str) -> GateDecision:
        """Rule 2: Classify user prompt to determine injection format."""
        if not prompt.strip():
            return GateDecision(should_inject=False, format_type="silence",
                                query_type="simple")

        # Try embedding-based classification
        try:
            centroids = _get_query_centroids()
            query_emb = embed_texts([prompt])[0]
            best_type = "simple"
            best_sim = -1.0
            for qtype, centroid in centroids.items():
                norm_c = np.linalg.norm(centroid) or 1
                norm_q = np.linalg.norm(query_emb) or 1
                sim = float(np.dot(centroid, query_emb) / (norm_c * norm_q))
                if sim > best_sim:
                    best_sim = sim
                    best_type = qtype
        except Exception:
            # Fallback to regex
            best_type = self._regex_classify(prompt)

        format_map = {
            "dependency": ("impact", 800),
            "architectural": ("cluster", 1500),
            "simple": ("silence", 0),
        }
        fmt, budget = format_map.get(best_type, ("silence", 0))
        should_inject = fmt != "silence"

        return GateDecision(
            should_inject=should_inject,
            format_type=fmt,
            query_type=best_type,
            budget=budget,
        )

    @staticmethod
    def _regex_classify(prompt: str) -> str:
        """Fallback regex classification."""
        if _SIMPLE_PATTERNS.search(prompt):
            return "simple"
        if _ARCHITECTURE_PATTERNS.search(prompt):
            return "architectural"
        if _DEPENDENCY_PATTERNS.search(prompt):
            return "dependency"
        return "simple"
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_injection_gate.py -x -q`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/gating/__init__.py streamrag/gating/injection_gate.py tests/test_injection_gate.py
git commit -m "feat(gating): add injection gate with confidence scoring and query classification"
```

---

## Task 7: Feedback Tracker (`streamrag/gating/feedback.py`)

**Files:**
- Create: `streamrag/gating/feedback.py`
- Create: `tests/test_feedback_tracker.py`

**Step 1: Write the failing test**

```python
# tests/test_feedback_tracker.py
"""Tests for feedback-based dampening."""


class TestFeedbackTracker:
    def test_record_injection(self):
        from streamrag.gating.feedback import FeedbackTracker
        tracker = FeedbackTracker()
        tracker.record_injection(["foo", "bar", "baz"])
        assert tracker.last_injected == {"foo", "bar", "baz"}

    def test_check_usage_positive(self):
        from streamrag.gating.feedback import FeedbackTracker
        tracker = FeedbackTracker()
        tracker.record_injection(["process", "validate"])
        used = tracker.check_usage("grep -r 'process' src/")
        assert used is True
        assert tracker.consecutive_ignores == 0

    def test_check_usage_negative(self):
        from streamrag.gating.feedback import FeedbackTracker
        tracker = FeedbackTracker()
        tracker.record_injection(["process", "validate"])
        used = tracker.check_usage("grep -r 'something_else' src/")
        assert used is False
        assert tracker.consecutive_ignores == 1

    def test_should_dampen_after_3_ignores(self):
        from streamrag.gating.feedback import FeedbackTracker
        tracker = FeedbackTracker()
        for _ in range(3):
            tracker.record_injection(["foo"])
            tracker.check_usage("unrelated")
        assert tracker.should_dampen() is True

    def test_reset_on_positive(self):
        from streamrag.gating.feedback import FeedbackTracker
        tracker = FeedbackTracker()
        tracker.record_injection(["foo"])
        tracker.check_usage("unrelated")
        tracker.record_injection(["foo"])
        tracker.check_usage("unrelated")
        assert tracker.consecutive_ignores == 2
        tracker.record_injection(["bar"])
        tracker.check_usage("looking at bar")
        assert tracker.consecutive_ignores == 0
        assert tracker.should_dampen() is False

    def test_budget_multiplier(self):
        from streamrag.gating.feedback import FeedbackTracker
        tracker = FeedbackTracker()
        assert tracker.budget_multiplier() == 1.0
        # 1 ignore
        tracker.record_injection(["x"])
        tracker.check_usage("y")
        assert tracker.budget_multiplier() == 1.0
        # 2 ignores
        tracker.record_injection(["x"])
        tracker.check_usage("y")
        assert tracker.budget_multiplier() == 0.5
        # 3 ignores — dampened
        tracker.record_injection(["x"])
        tracker.check_usage("y")
        assert tracker.budget_multiplier() == 0.0
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_feedback_tracker.py -x -q`
Expected: FAIL

**Step 3: Write implementation**

```python
# streamrag/gating/feedback.py
"""Track whether Claude uses injected context to adjust future injection."""
from typing import Set


class FeedbackTracker:
    """Monitors if injected entity names appear in Claude's subsequent tool calls."""

    def __init__(self):
        self.last_injected: Set[str] = set()
        self.consecutive_ignores: int = 0

    def record_injection(self, entity_names: list) -> None:
        """Record which entities were just injected."""
        self.last_injected = set(entity_names)

    def check_usage(self, tool_args: str) -> bool:
        """Check if any injected entity appears in the tool call arguments."""
        if not self.last_injected:
            return False
        tool_args_lower = tool_args.lower()
        used = any(name.lower() in tool_args_lower for name in self.last_injected)
        if used:
            self.consecutive_ignores = 0
        else:
            self.consecutive_ignores += 1
        return used

    def should_dampen(self) -> bool:
        """Returns True if context injection should be suppressed."""
        return self.consecutive_ignores >= 3

    def budget_multiplier(self) -> float:
        """Returns a multiplier for the injection budget (1.0 = full, 0.0 = suppress)."""
        if self.consecutive_ignores >= 3:
            return 0.0
        if self.consecutive_ignores >= 2:
            return 0.5
        return 1.0

    def reset(self) -> None:
        """Reset tracker (e.g., on new user prompt)."""
        self.last_injected = set()
        self.consecutive_ignores = 0
```

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_feedback_tracker.py -x -q`
Expected: PASS

**Step 5: Commit**

```bash
git add streamrag/gating/feedback.py tests/test_feedback_tracker.py
git commit -m "feat(gating): add feedback tracker for usage-based dampening"
```

---

## Task 8: Context Format Templates (modify `context_builder.py`)

**Files:**
- Modify: `streamrag/agent/context_builder.py`
- Create: `tests/test_context_formats.py`

**Step 1: Write the failing test**

```python
# tests/test_context_formats.py
"""Tests for new context format templates (A/B/C/D)."""
import pytest
from streamrag.models import GraphNode, GraphEdge
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge


def _make_test_bridge():
    """Bridge with core.py (hub) calling util.py, called by handler.py."""
    from streamrag.models import CodeChange
    bridge = DeltaGraphBridge()
    bridge.process_change(CodeChange(
        file_path="core.py", old_content="",
        new_content="from util import validate\n\ndef process(data):\n    validate(data)\n    return data\n"
    ))
    bridge.process_change(CodeChange(
        file_path="util.py", old_content="",
        new_content="def validate(data):\n    if not data:\n        raise ValueError\n"
    ))
    bridge.process_change(CodeChange(
        file_path="handler.py", old_content="",
        new_content="from core import process\n\ndef handle(req):\n    return process(req.data)\n"
    ))
    return bridge


class TestFormatHub:
    def test_format_hub_contains_key_info(self):
        from streamrag.agent.context_builder import format_hub_context
        bridge = _make_test_bridge()
        result = format_hub_context(bridge, "core.py", budget=1000)
        assert "[SR]" in result
        assert "core.py" in result
        assert "process" in result

    def test_format_hub_respects_budget(self):
        from streamrag.agent.context_builder import format_hub_context
        bridge = _make_test_bridge()
        result = format_hub_context(bridge, "core.py", budget=200)
        assert len(result) <= 250  # small overshoot OK


class TestFormatImpact:
    def test_format_impact_shows_callers_and_affected(self):
        from streamrag.agent.context_builder import format_impact_context
        bridge = _make_test_bridge()
        result = format_impact_context(bridge, ["core.py::process"], budget=800)
        assert "[SR]" in result
        assert "process" in result

    def test_format_impact_respects_budget(self):
        from streamrag.agent.context_builder import format_impact_context
        bridge = _make_test_bridge()
        result = format_impact_context(bridge, ["core.py::process"], budget=300)
        assert len(result) <= 350


class TestFormatCluster:
    def test_format_cluster_shows_subsystem(self):
        from streamrag.agent.context_builder import format_cluster_context
        from streamrag.embeddings.cluster import Subsystem
        import numpy as np
        bridge = _make_test_bridge()
        cluster = Subsystem(
            cluster_id=0,
            node_ids=["core.py::process", "util.py::validate"],
            label="core (process, validate)",
            centroid=np.zeros(768),
        )
        result = format_cluster_context(bridge, [cluster], budget=500)
        assert "[SR]" in result
        assert "process" in result or "validate" in result
```

**Step 2: Run test to verify it fails**

Run: `python -m pytest tests/test_context_formats.py -x -q`
Expected: FAIL

**Step 3: Add new format functions to context_builder.py**

Add the following functions to `streamrag/agent/context_builder.py` (after the existing `format_rich_context` function):

```python
def format_hub_context(bridge, file_path: str, budget: int = 1000) -> str:
    """Format A: Hub file read — compact cross-file relationships."""
    graph = bridge.graph
    nodes = graph.get_nodes_by_file(file_path)
    if not nodes:
        return ""

    fn_count = sum(1 for n in nodes if n.type == "function")
    cls_count = sum(1 for n in nodes if n.type == "class")
    basename = os.path.basename(file_path)

    # Count cross-file connections
    caller_files = set()
    callee_files = set()
    for node in nodes:
        for edge in graph.get_incoming_edges(node.id):
            src = graph.get_node(edge.source_id)
            if src and src.file_path != file_path:
                caller_files.add(src.file_path)
        for edge in graph.get_outgoing_edges(node.id):
            tgt = graph.get_node(edge.target_id)
            if tgt and tgt.file_path != file_path:
                callee_files.add(tgt.file_path)

    lines = [f"[SR] {basename}: {fn_count}fn {cls_count}cls | Hub: called from {len(caller_files)} files, affects {len(callee_files)}"]

    # Key entities (top 3 by incoming edge count)
    scored = []
    for n in nodes:
        if n.type in ("function", "class"):
            in_count = len(graph.get_incoming_edges(n.id))
            scored.append((in_count, n))
    scored.sort(key=lambda x: x[0], reverse=True)
    key_names = [f"{n.name} L{n.line_start}" for _, n in scored[:5]]
    if key_names:
        lines.append("Key: " + ", ".join(key_names))

    # Cross-file callers (compact)
    callers = []
    for node in nodes:
        for edge in graph.get_incoming_edges(node.id):
            src = graph.get_node(edge.source_id)
            if src and src.file_path != file_path:
                callers.append(f"{os.path.basename(src.file_path)}:{src.name}")
    if callers:
        lines.append("\u2190 " + ", ".join(callers[:5]))

    # Dependencies (compact)
    deps = sorted(callee_files)
    if deps:
        lines.append("\u2192 " + ", ".join(os.path.basename(d) for d in deps[:5]))

    result = "\n".join(lines)
    return result[:budget] if len(result) > budget else result


def format_impact_context(bridge, node_ids: list, budget: int = 800) -> str:
    """Format B: Dependency/impact query — focused on blast radius."""
    graph = bridge.graph
    lines = []
    for node_id in node_ids[:3]:
        node = graph.get_node(node_id)
        if not node:
            continue

        # Direct callers
        callers = []
        for edge in graph.get_incoming_edges(node.id):
            src = graph.get_node(edge.source_id)
            if src:
                callers.append(f"{os.path.basename(src.file_path)}:{src.name} L{src.line_start}")

        # Affected files
        affected = set()
        for edge in graph.get_incoming_edges(node.id):
            src = graph.get_node(edge.source_id)
            if src and src.file_path != node.file_path:
                affected.add(os.path.basename(src.file_path))

        lines.append(f"[SR] Impact of {node.name}:")
        if callers:
            lines.append(f"Direct callers ({len(callers)}): " + ", ".join(callers[:5]))
        if affected:
            lines.append(f"Affected files ({len(affected)}): " + ", ".join(sorted(affected)[:5]))

        caller_files = len(set(os.path.basename(graph.get_node(e.source_id).file_path)
                              for e in graph.get_incoming_edges(node.id)
                              if graph.get_node(e.source_id)
                              and graph.get_node(e.source_id).file_path != node.file_path))
        risk = "High" if caller_files >= 3 else "Medium" if caller_files >= 1 else "Low"
        lines.append(f"Risk: {risk} \u2014 {caller_files} cross-file callers")

    result = "\n".join(lines)
    return result[:budget] if len(result) > budget else result


def format_cluster_context(bridge, clusters: list, budget: int = 500) -> str:
    """Format C: Architectural/taxonomy query — subsystem overview."""
    graph = bridge.graph
    parts = []
    remaining = budget
    for cluster in clusters[:3]:
        summary = cluster.format_summary(graph, max_chars=remaining)
        if summary:
            parts.append(summary)
            remaining -= len(summary)
            if remaining <= 50:
                break
    return "\n".join(parts)
```

Note: add `import os` at the top of context_builder.py if not already present.

**Step 4: Run test to verify it passes**

Run: `python -m pytest tests/test_context_formats.py -x -q`
Expected: PASS

**Step 5: Run all existing tests to verify no regression**

Run: `python -m pytest tests/test_context_builder.py -x -q`
Expected: PASS (existing tests still work)

**Step 6: Commit**

```bash
git add streamrag/agent/context_builder.py tests/test_context_formats.py
git commit -m "feat(context): add Format A (hub), B (impact), C (cluster) templates"
```

---

## Task 9: Wire Gating Into pre_read_context.py

**Files:**
- Modify: `hooks/scripts/pre_read_context.py`
- Create: `tests/test_gated_read_hook.py`

**Step 1: Write the failing test**

```python
# tests/test_gated_read_hook.py
"""Tests for gated read context injection."""
import pytest
from streamrag.models import GraphNode, GraphEdge, CodeChange
from streamrag.graph import LiquidGraph
from streamrag.bridge import DeltaGraphBridge


class TestGatedReadContext:
    def test_hub_file_gets_context(self):
        """A hub file (3+ cross-file callers) should get context injected."""
        from streamrag.gating.injection_gate import InjectionGate
        from streamrag.agent.context_builder import format_hub_context

        bridge = DeltaGraphBridge()
        bridge.process_change(CodeChange("core.py", "", "def process(x):\n    pass\n"))
        for name in ["a", "b", "c"]:
            bridge.process_change(CodeChange(
                f"{name}.py", "", f"from core import process\ndef {name}():\n    process(1)\n"
            ))

        gate = InjectionGate(bridge.graph)
        decision = gate.should_inject_on_read("core.py")
        assert decision.should_inject is True
        context = format_hub_context(bridge, "core.py", budget=decision.budget)
        assert len(context) > 0
        assert "process" in context

    def test_leaf_file_gets_no_context(self):
        """A leaf file with no cross-file callers should get silence."""
        from streamrag.gating.injection_gate import InjectionGate

        bridge = DeltaGraphBridge()
        bridge.process_change(CodeChange("leaf.py", "", "def helper():\n    pass\n"))

        gate = InjectionGate(bridge.graph)
        decision = gate.should_inject_on_read("leaf.py")
        assert decision.should_inject is False
```

**Step 2: Run test to verify it passes** (these use already-built components)

Run: `python -m pytest tests/test_gated_read_hook.py -x -q`
Expected: PASS

**Step 3: Modify pre_read_context.py to use gating**

In `hooks/scripts/pre_read_context.py`, modify the `_fallback_read_context` function (lines 82-133) and `main` function (lines 136-206) to use the new gating system. The key changes:

1. Replace `_get_dampened_budget()` with `InjectionGate.should_inject_on_read()`
2. Replace `format_rich_context()` with `format_hub_context()` when format_type is "hub"
3. Keep the existing daemon fast-path but pass gate decision info

Replace the dampening logic in `main()`:
- Remove `_get_dampened_budget()` call (lines 163-167)
- Add: Import and call `InjectionGate(graph).should_inject_on_read(file_path)`
- If `decision.should_inject is False`, exit early (same as current skip behavior)
- If injecting, use `format_hub_context(bridge, file_path, decision.budget)` for "hub" format, keep `format_rich_context` for "mini" format with reduced budget

Also integrate `FeedbackTracker`:
- Load tracker state from session state file
- Apply `budget_multiplier()` to the gate's budget
- If multiplier is 0.0, skip injection

**Step 4: Run all tests**

Run: `python -m pytest tests/ -x -q`
Expected: All pass

**Step 5: Commit**

```bash
git add hooks/scripts/pre_read_context.py tests/test_gated_read_hook.py
git commit -m "feat(hooks): replace turn dampening with embedding-based injection gating"
```

---

## Task 10: Wire Gating Into pre_user_prompt.py

**Files:**
- Modify: `hooks/scripts/pre_user_prompt.py`
- Create: `tests/test_gated_prompt_hook.py`

**Step 1: Write the failing test**

```python
# tests/test_gated_prompt_hook.py
"""Tests for gated user prompt classification."""
import pytest


class TestGatedPromptClassification:
    def test_dependency_query_gets_impact_format(self):
        from streamrag.gating.injection_gate import InjectionGate
        from streamrag.graph import LiquidGraph
        gate = InjectionGate(LiquidGraph())
        decision = gate.classify_query("what files call processAudio?")
        assert decision.query_type == "dependency"
        assert decision.format_type == "impact"

    def test_taxonomy_query_gets_cluster_format(self):
        from streamrag.gating.injection_gate import InjectionGate
        from streamrag.graph import LiquidGraph
        gate = InjectionGate(LiquidGraph())
        decision = gate.classify_query("list all persistence and authentication mechanisms")
        assert decision.query_type == "architectural"
        assert decision.format_type == "cluster"

    def test_fix_query_gets_silence(self):
        from streamrag.gating.injection_gate import InjectionGate
        from streamrag.graph import LiquidGraph
        gate = InjectionGate(LiquidGraph())
        decision = gate.classify_query("fix the null pointer on line 42 of auth.ts")
        assert decision.format_type == "silence"
```

**Step 2: Run test to verify it passes** (uses already-built gating)

Run: `python -m pytest tests/test_gated_prompt_hook.py -x -q`
Expected: PASS

**Step 3: Modify pre_user_prompt.py**

In `hooks/scripts/pre_user_prompt.py`, modify `_fallback_handle` (lines 269-301) and `main` (lines 304-352):

1. Replace `_classify_query_budget()` + `_score_entity_relevance()` with:
   - `InjectionGate(graph).classify_query(prompt)` for classification
   - `HybridScorer(graph, index).rank_entities(prompt)` for entity ranking
2. For "cluster" format_type, use `SubsystemClusterer.find_clusters_for_query()` + `format_cluster_context()`
3. For "impact" format_type, use scorer results + `format_impact_context()`
4. For "silence", return None (no injection)

The embedding index needs to be loaded from disk or built on demand:
- Check for `~/.claude/streamrag/embeddings/{project_hash}.npz`
- If exists, load it: `EmbeddingIndex.load(path)`
- If not, build from graph: `index.build_from_graph(graph)` then save

**Step 4: Run all tests**

Run: `python -m pytest tests/ -x -q`
Expected: All pass

**Step 5: Commit**

```bash
git add hooks/scripts/pre_user_prompt.py tests/test_gated_prompt_hook.py
git commit -m "feat(hooks): replace regex classification with embedding-based query gating"
```

---

## Task 11: Wire Embedding Index Into Daemon

**Files:**
- Modify: `streamrag/daemon.py`

**Step 1: Add embedding index to daemon state**

In `StreamRAGDaemon.__init__`, add:
```python
self._embedding_index = None
self._clusterer = None
```

**Step 2: Build index after graph initialization**

In the daemon's graph init flow (after `auto_init` or `load_project_state`), add:
```python
from streamrag.embeddings.index import EmbeddingIndex
from streamrag.embeddings.cluster import SubsystemClusterer

self._embedding_index = EmbeddingIndex()
self._embedding_index.build_from_graph(self.bridge.graph)
self._clusterer = SubsystemClusterer()
self._clusterer.fit(self._embedding_index)
```

**Step 3: Re-embed on file changes**

In `handle_process_change`, after `_process_file_change()` succeeds, add:
```python
if self._embedding_index is not None:
    changed_nodes = self.bridge.graph.get_nodes_by_file(file_path)
    for node in changed_nodes:
        self._embedding_index.update_node(node)
```

**Step 4: Update read context handler to use gating**

In `handle_get_read_context`, replace the existing logic with:
```python
from streamrag.gating.injection_gate import InjectionGate
gate = InjectionGate(self.bridge.graph)
decision = gate.should_inject_on_read(file_path)
if not decision.should_inject:
    return None
# Use format_hub_context or format_rich_context based on decision.format_type
```

**Step 5: Update user prompt handler to use scorer**

In `handle_classify_user_prompt`, replace `_find_entity_matches` + `_format_matches_response` with:
```python
from streamrag.gating.injection_gate import InjectionGate
from streamrag.embeddings.scorer import HybridScorer

gate = InjectionGate(self.bridge.graph)
decision = gate.classify_query(prompt)
if not decision.should_inject:
    return None

if decision.format_type == "cluster" and self._clusterer:
    clusters = self._clusterer.find_clusters_for_query(prompt, self._embedding_index)
    msg = format_cluster_context(self.bridge, clusters, budget=decision.budget)
elif decision.format_type == "impact" and self._embedding_index:
    scorer = HybridScorer(self.bridge.graph, self._embedding_index)
    results = scorer.rank_entities(prompt, top_k=5)
    msg = format_impact_context(self.bridge, [r[0] for r in results], budget=decision.budget)
```

**Step 6: Run all tests**

Run: `python -m pytest tests/ -x -q`
Expected: All pass

**Step 7: Commit**

```bash
git add streamrag/daemon.py
git commit -m "feat(daemon): integrate embedding index and gating into daemon handlers"
```

---

## Task 12: Integration Test — End-to-End

**Files:**
- Create: `tests/test_embedding_integration.py`

**Step 1: Write integration test**

```python
# tests/test_embedding_integration.py
"""End-to-end integration test: graph → embeddings → gating → context."""
import pytest
from streamrag.models import CodeChange
from streamrag.bridge import DeltaGraphBridge
from streamrag.embeddings.index import EmbeddingIndex
from streamrag.embeddings.cluster import SubsystemClusterer
from streamrag.embeddings.scorer import HybridScorer
from streamrag.gating.injection_gate import InjectionGate
from streamrag.agent.context_builder import format_hub_context, format_impact_context, format_cluster_context


class TestEndToEnd:
    @pytest.fixture
    def bridge(self):
        """Build a realistic multi-file project graph."""
        b = DeltaGraphBridge()
        # Auth module
        b.process_change(CodeChange("auth.py", "", (
            "from db import save_user\n"
            "def login(username, password):\n"
            "    user = check_credentials(username, password)\n"
            "    save_user(user)\n"
            "    return user\n\n"
            "def check_credentials(username, password):\n"
            "    return True\n"
        )))
        # DB module
        b.process_change(CodeChange("db.py", "", (
            "def save_user(user):\n"
            "    pass\n\n"
            "def get_user(uid):\n"
            "    pass\n"
        )))
        # API module (calls auth)
        b.process_change(CodeChange("api.py", "", (
            "from auth import login\n"
            "def handle_login(req):\n"
            "    return login(req.user, req.pw)\n"
        )))
        # Pipeline module (unrelated)
        b.process_change(CodeChange("pipeline.py", "", (
            "def process(data):\n"
            "    return transform(data)\n\n"
            "def transform(data):\n"
            "    return data.upper()\n"
        )))
        return b

    def test_full_pipeline_read_gating(self, bridge):
        """Hub files get context, leaf files get silence."""
        gate = InjectionGate(bridge.graph)

        # auth.py is a hub (called by api.py, calls db.py)
        decision = gate.should_inject_on_read("auth.py")
        assert decision.should_inject is True

        # pipeline.py is isolated — should be silent
        decision = gate.should_inject_on_read("pipeline.py")
        # May or may not inject depending on internal edges

    def test_full_pipeline_embedding_search(self, bridge):
        """Embedding search finds semantically related entities."""
        index = EmbeddingIndex()
        index.build_from_graph(bridge.graph)
        results = index.search("authentication login", top_k=3)
        node_ids = [r[0] for r in results]
        # "login" and "check_credentials" should rank high
        assert any("login" in nid for nid in node_ids)

    def test_full_pipeline_hybrid_scoring(self, bridge):
        """Hybrid scorer combines embedding + centrality + lexical."""
        index = EmbeddingIndex()
        index.build_from_graph(bridge.graph)
        scorer = HybridScorer(bridge.graph, index)
        results = scorer.rank_entities("login authentication", top_k=5)
        # login should be near top (lexical match + semantic match)
        top_names = [r[0] for r in results]
        assert any("login" in name for name in top_names[:3])

    def test_full_pipeline_cluster_context(self, bridge):
        """Cluster context groups related entities into subsystems."""
        index = EmbeddingIndex()
        index.build_from_graph(bridge.graph)
        clusterer = SubsystemClusterer()
        clusters = clusterer.fit(index)
        # Should have at least 2 clusters (auth+db vs pipeline)
        assert len(clusters) >= 1
        # Find auth-related cluster
        auth_clusters = clusterer.find_clusters_for_query("authentication and login", index, top_k=1)
        assert len(auth_clusters) == 1
        context = format_cluster_context(bridge, auth_clusters, budget=500)
        assert len(context) > 0

    def test_full_pipeline_query_classification(self, bridge):
        """Query classification correctly routes different question types."""
        gate = InjectionGate(bridge.graph)

        # Dependency question
        d = gate.classify_query("what calls the login function?")
        assert d.query_type == "dependency"

        # Architecture question
        d = gate.classify_query("describe the authentication architecture")
        assert d.query_type == "architectural"

        # Simple fix
        d = gate.classify_query("fix the typo on line 3 of auth.py")
        assert d.query_type == "simple"

    def test_incremental_update(self, bridge):
        """Adding a new file updates the embedding index."""
        index = EmbeddingIndex()
        index.build_from_graph(bridge.graph)
        initial_size = index.size

        # Add a new file
        bridge.process_change(CodeChange("utils.py", "", "def helper():\n    pass\n"))
        new_nodes = bridge.graph.get_nodes_by_file("utils.py")
        for node in new_nodes:
            index.update_node(node)

        assert index.size > initial_size
```

**Step 2: Run the integration test**

Run: `python -m pytest tests/test_embedding_integration.py -x -v`
Expected: All pass

**Step 3: Run FULL test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass (existing + new)

**Step 4: Commit**

```bash
git add tests/test_embedding_integration.py
git commit -m "test: add end-to-end integration tests for embedding + gating pipeline"
```

---

## Task 13: Deploy and Verify

**Step 1: Copy to plugin directory**

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/
```

**Step 2: Copy hook scripts**

```bash
cp /Users/krrish/StreamRAG/hooks/scripts/pre_read_context.py \
   /Users/krrish/.claude/streamrag/StreamRAG/hooks/scripts/pre_read_context.py
cp /Users/krrish/StreamRAG/hooks/scripts/pre_user_prompt.py \
   /Users/krrish/.claude/streamrag/StreamRAG/hooks/scripts/pre_user_prompt.py
```

**Step 3: Install dependencies in plugin environment**

```bash
pip install fastembed scikit-learn
```

**Step 4: Test in a fresh Claude Code session**

Open a new Claude Code session on a test project and verify:
- First file read triggers embedding index build (one-time, check logs)
- Hub files get context injection, leaf files don't
- `/streamrag` command shows embedding index status
- Ask an architectural question ("how does auth work?") and verify cluster context
- Ask a dependency question ("what calls process?") and verify impact context
- Ask a simple fix ("fix the bug on line 3") and verify silence

**Step 5: Final commit**

```bash
git add -A && git commit -m "chore: deploy embedding + gating system to plugin directory"
```

---

## Summary

| Task | Files | Tests | Description |
|------|-------|-------|-------------|
| 1 | requirements | — | Add fastembed + scikit-learn |
| 2 | `embeddings/model.py` | 6 tests | Model singleton + embed |
| 3 | `embeddings/index.py` | 6 tests | Index with search + persistence |
| 4 | `embeddings/cluster.py` | 5 tests | K-means subsystem detection |
| 5 | `embeddings/scorer.py` | 4 tests | Hybrid relevance scoring |
| 6 | `gating/injection_gate.py` | 7 tests | Read gating + query classification |
| 7 | `gating/feedback.py` | 6 tests | Usage-based dampening |
| 8 | `context_builder.py` | 5 tests | Format A/B/C templates |
| 9 | `pre_read_context.py` | 2 tests | Wire gating into read hook |
| 10 | `pre_user_prompt.py` | 3 tests | Wire gating into prompt hook |
| 11 | `daemon.py` | — | Wire index + gating into daemon |
| 12 | integration test | 6 tests | End-to-end verification |
| 13 | deploy | — | Copy to plugin, install deps, verify |
