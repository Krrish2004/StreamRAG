"""Tests for streamrag.embeddings.cluster — SubsystemClusterer."""

import numpy as np
import pytest

pytest.importorskip("fastembed", reason="embeddings are an optional extra")

from streamrag.embeddings.cluster import Subsystem, SubsystemClusterer
from streamrag.embeddings.index import EmbeddingIndex
from streamrag.embeddings.model import EMBEDDING_DIM
from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode


# ------------------------------------------------------------------
# Helper: build a graph with 6 nodes in 2 files forming 2 clusters
# ------------------------------------------------------------------


def _make_graph_with_clusters() -> LiquidGraph:
    """Return a LiquidGraph with 6 nodes across 2 files.

    auth.py cluster:
        login      — function, calls checkAuth
        checkAuth  — function, calls getToken
        getToken   — function, no calls

    pipeline.py cluster:
        process    — function, calls transform
        transform  — function, calls output
        output     — function, no calls
    """
    g = LiquidGraph()

    g.add_node(GraphNode(
        id="auth.py::login",
        type="function",
        name="login",
        file_path="auth.py",
        line_start=1,
        line_end=10,
        properties={"calls": ["checkAuth"]},
    ))
    g.add_node(GraphNode(
        id="auth.py::checkAuth",
        type="function",
        name="checkAuth",
        file_path="auth.py",
        line_start=12,
        line_end=20,
        properties={"calls": ["getToken"]},
    ))
    g.add_node(GraphNode(
        id="auth.py::getToken",
        type="function",
        name="getToken",
        file_path="auth.py",
        line_start=22,
        line_end=30,
        properties={},
    ))
    g.add_node(GraphNode(
        id="pipeline.py::process",
        type="function",
        name="process",
        file_path="pipeline.py",
        line_start=1,
        line_end=10,
        properties={"calls": ["transform"]},
    ))
    g.add_node(GraphNode(
        id="pipeline.py::transform",
        type="function",
        name="transform",
        file_path="pipeline.py",
        line_start=12,
        line_end=20,
        properties={"calls": ["output"]},
    ))
    g.add_node(GraphNode(
        id="pipeline.py::output",
        type="function",
        name="output",
        file_path="pipeline.py",
        line_start=22,
        line_end=30,
        properties={},
    ))

    return g


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


def test_cluster_assigns_all_nodes():
    """Every node should appear in exactly one cluster."""
    g = _make_graph_with_clusters()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    clusterer = SubsystemClusterer(max_clusters=10)
    clusters = clusterer.fit(index)

    # Collect all assigned node IDs across clusters
    all_assigned = []
    for cluster in clusters:
        all_assigned.extend(cluster.node_ids)

    # Every node in the index should be assigned
    assert sorted(all_assigned) == sorted(index._node_ids)
    # No duplicates — each node in exactly one cluster
    assert len(all_assigned) == len(set(all_assigned))


def test_cluster_has_label():
    """Each cluster should have a non-empty label string."""
    g = _make_graph_with_clusters()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    clusterer = SubsystemClusterer(max_clusters=10)
    clusters = clusterer.fit(index)

    for cluster in clusters:
        assert isinstance(cluster.label, str)
        assert len(cluster.label) > 0


def test_format_cluster_summary():
    """Each cluster's format_summary() should return a non-empty string."""
    g = _make_graph_with_clusters()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    clusterer = SubsystemClusterer(max_clusters=10)
    clusters = clusterer.fit(index)

    for cluster in clusters:
        summary = cluster.format_summary(g)
        assert isinstance(summary, str)
        assert len(summary) > 0


def test_find_cluster_for_query():
    """Query 'authentication login' should find a cluster containing auth nodes."""
    g = _make_graph_with_clusters()
    index = EmbeddingIndex()
    index.build_from_graph(g)

    clusterer = SubsystemClusterer(max_clusters=10)
    clusterer.fit(index)

    results = clusterer.find_clusters_for_query("authentication login", index, top_k=2)
    assert len(results) >= 1

    # The top cluster should contain at least one auth node
    top_cluster = results[0]
    auth_ids = {"auth.py::login", "auth.py::checkAuth", "auth.py::getToken"}
    assert any(nid in auth_ids for nid in top_cluster.node_ids)


def test_small_graph_single_cluster():
    """A graph with only 1 node should produce exactly 1 cluster."""
    g = LiquidGraph()
    g.add_node(GraphNode(
        id="solo.py::alone",
        type="function",
        name="alone",
        file_path="solo.py",
        line_start=1,
        line_end=5,
        properties={},
    ))

    index = EmbeddingIndex()
    index.build_from_graph(g)

    clusterer = SubsystemClusterer()
    clusters = clusterer.fit(index)

    assert len(clusters) == 1
    assert clusters[0].node_ids == ["solo.py::alone"]
