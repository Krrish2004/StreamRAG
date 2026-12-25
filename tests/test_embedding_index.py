"""Tests for streamrag.embeddings.index — EmbeddingIndex build, search, update, persistence."""

import os
import tempfile

import numpy as np
import pytest

pytest.importorskip("fastembed", reason="embeddings are an optional extra")

from streamrag.embeddings.index import EmbeddingIndex
from streamrag.embeddings.model import EMBEDDING_DIM
from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode


# ------------------------------------------------------------------
# Helper: build a small graph with 5 nodes across 3 files
# ------------------------------------------------------------------


def _make_graph() -> LiquidGraph:
    """Return a LiquidGraph with 5 nodes across 3 files.

    Nodes:
        a.py::foo      function, calls bar, params [x]
        a.py::bar      function, calls baz
        b.py::baz      function, no calls
        b.py::MyClass  class, inherits BaseClass
        c.py::helper   function, calls foo
    """
    g = LiquidGraph()

    g.add_node(GraphNode(
        id="node_foo",
        type="function",
        name="foo",
        file_path="a.py",
        line_start=1,
        line_end=5,
        properties={"calls": ["bar"], "params": ["x"]},
    ))
    g.add_node(GraphNode(
        id="node_bar",
        type="function",
        name="bar",
        file_path="a.py",
        line_start=7,
        line_end=10,
        properties={"calls": ["baz"]},
    ))
    g.add_node(GraphNode(
        id="node_baz",
        type="function",
        name="baz",
        file_path="b.py",
        line_start=1,
        line_end=3,
        properties={},
    ))
    g.add_node(GraphNode(
        id="node_myclass",
        type="class",
        name="MyClass",
        file_path="b.py",
        line_start=5,
        line_end=20,
        properties={"inherits": ["BaseClass"]},
    ))
    g.add_node(GraphNode(
        id="node_helper",
        type="function",
        name="helper",
        file_path="c.py",
        line_start=1,
        line_end=4,
        properties={"calls": ["foo"]},
    ))

    return g


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


def test_build_from_graph():
    """build_from_graph should index all 5 nodes with correct shape."""
    g = _make_graph()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    assert index.size == 5
    assert index.embeddings.shape == (5, EMBEDDING_DIM)
    assert index.embeddings.dtype == np.float32


def test_search_returns_ranked_results():
    """search should return top_k (node_id, score) pairs, descending."""
    g = _make_graph()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    results = index.search("function foo", top_k=3)
    assert len(results) == 3

    for node_id, score in results:
        assert isinstance(node_id, str)
        assert isinstance(score, float)

    # Scores must be in descending order
    scores = [s for _, s in results]
    assert scores == sorted(scores, reverse=True)


def test_update_node():
    """Updating a node's properties should change its embedding vector."""
    g = _make_graph()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    old_vec = index.get_embedding("node_foo").copy()

    # Change the node significantly
    updated = GraphNode(
        id="node_foo",
        type="class",
        name="TotallyDifferentName",
        file_path="z.py",
        line_start=100,
        line_end=200,
        properties={"inherits": ["AlphaBase", "BetaMixin"], "decorators": ["dataclass"]},
    )
    index.update_node(updated)

    new_vec = index.get_embedding("node_foo")
    assert new_vec is not None
    assert index.size == 5  # size unchanged
    assert not np.array_equal(old_vec, new_vec)

    # Also test appending a brand-new node
    brand_new = GraphNode(
        id="node_new",
        type="function",
        name="brand_new_func",
        file_path="d.py",
        line_start=1,
        line_end=2,
        properties={},
    )
    index.update_node(brand_new)
    assert index.size == 6
    assert index.get_embedding("node_new") is not None


def test_remove_node():
    """remove_node should shrink the index and nullify get_embedding."""
    g = _make_graph()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    assert index.get_embedding("node_baz") is not None
    index.remove_node("node_baz")

    assert index.size == 4
    assert index.get_embedding("node_baz") is None
    assert index.embeddings.shape == (4, EMBEDDING_DIM)

    # Other nodes should still be retrievable
    assert index.get_embedding("node_foo") is not None
    assert index.get_embedding("node_myclass") is not None


def test_save_and_load(tmp_path):
    """Round-trip save/load should preserve the index and support search."""
    g = _make_graph()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    save_path = str(tmp_path / "test_index.npz")
    index.save(save_path)
    assert os.path.exists(save_path)

    loaded = EmbeddingIndex.load(save_path)
    assert loaded.size == index.size
    assert loaded.embeddings.shape == index.embeddings.shape
    assert np.allclose(loaded.embeddings, index.embeddings)

    # Search should work on the loaded index
    results = loaded.search("class MyClass", top_k=5)
    assert len(results) == 5
    node_ids = [nid for nid, _ in results]
    assert "node_myclass" in node_ids


def test_search_empty_index():
    """Searching an empty index should return an empty list."""
    index = EmbeddingIndex()
    results = index.search("anything", top_k=10)
    assert results == []
