"""Tests for streamrag.embeddings.scorer — HybridScorer ranking."""

from unittest.mock import patch

import numpy as np
import pytest

from streamrag.embeddings.index import EmbeddingIndex
from streamrag.embeddings.model import EMBEDDING_DIM
from streamrag.embeddings.scorer import HybridScorer
from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode


# ------------------------------------------------------------------
# Deterministic embedding vectors for each node / query
# ------------------------------------------------------------------

# Assign distinct direction vectors to each node so cosine similarity
# is controllable.  All vectors are unit-normalised after construction.

_DIM = EMBEDDING_DIM

def _unit(seed: int) -> np.ndarray:
    """Deterministic unit vector derived from *seed*."""
    rng = np.random.RandomState(seed)
    v = rng.randn(_DIM).astype(np.float32)
    v /= np.linalg.norm(v)
    return v

# Fixed vectors for 5 nodes (order matches _make_scored_graph helper)
_VEC_PROCESS  = _unit(0)
_VEC_VALIDATE = _unit(1)
_VEC_HANDLER  = _unit(2)
_VEC_CLI      = _unit(3)
_VEC_API      = _unit(4)

# Query vectors — "process data" is close to _VEC_PROCESS,
# "validate" is close to _VEC_VALIDATE.
_QUERY_PROCESS_DATA = 0.9 * _VEC_PROCESS + 0.1 * _unit(99)
_QUERY_PROCESS_DATA /= np.linalg.norm(_QUERY_PROCESS_DATA)

_QUERY_VALIDATE = 0.9 * _VEC_VALIDATE + 0.1 * _unit(98)
_QUERY_VALIDATE /= np.linalg.norm(_QUERY_VALIDATE)

_QUERY_EMPTY = _unit(50)  # neutral direction for empty string


def _fake_embed_texts(texts):
    """Mock for embed_texts that returns deterministic vectors based on text content.

    Node texts from ``node_to_embed_text`` look like:
        "type:function name:process file:core.py calls:validate"
    We match on the ``name:`` field for node texts, and on raw content
    for query strings.
    """
    result = []
    for text in texts:
        t = text.lower()
        # Node texts contain "name:<X>" — extract that for matching
        if "name:" in t:
            # Extract the name field value
            import re as _re
            m = _re.search(r"name:(\S+)", t)
            name_val = m.group(1) if m else ""
            if name_val == "process":
                result.append(_VEC_PROCESS.copy())
            elif name_val == "validate":
                result.append(_VEC_VALIDATE.copy())
            elif name_val == "handler":
                result.append(_VEC_HANDLER.copy())
            elif name_val == "cli":
                result.append(_VEC_CLI.copy())
            elif name_val == "api":
                result.append(_VEC_API.copy())
            else:
                result.append(_unit(hash(t) % 10000).copy())
        # Query strings (no "name:" prefix)
        elif "process" in t:
            result.append(_QUERY_PROCESS_DATA.copy())
        elif "validate" in t:
            result.append(_QUERY_VALIDATE.copy())
        elif t == "":
            result.append(_QUERY_EMPTY.copy())
        else:
            result.append(_unit(hash(t) % 10000).copy())
    return np.array(result, dtype=np.float32)


# ------------------------------------------------------------------
# Helper: build scored graph
# ------------------------------------------------------------------


def _make_scored_graph():
    """Build a LiquidGraph + EmbeddingIndex with 5 nodes and 4 edges.

    Nodes:
        core.py::process   (function, calls validate) — 3 incoming from handler, cli, api
        core.py::validate  (function)                 — 1 incoming from process
        caller.py::handler (function, calls process)
        caller.py::cli     (function, calls process)
        caller.py::api     (function, calls process)

    Edges:
        handler -> process
        cli     -> process
        api     -> process
        process -> validate
    """
    g = LiquidGraph()

    g.add_node(GraphNode(
        id="node_process",
        type="function",
        name="process",
        file_path="core.py",
        line_start=1,
        line_end=10,
        properties={"calls": ["validate"]},
    ))
    g.add_node(GraphNode(
        id="node_validate",
        type="function",
        name="validate",
        file_path="core.py",
        line_start=12,
        line_end=20,
        properties={},
    ))
    g.add_node(GraphNode(
        id="node_handler",
        type="function",
        name="handler",
        file_path="caller.py",
        line_start=1,
        line_end=5,
        properties={"calls": ["process"]},
    ))
    g.add_node(GraphNode(
        id="node_cli",
        type="function",
        name="cli",
        file_path="caller.py",
        line_start=7,
        line_end=11,
        properties={"calls": ["process"]},
    ))
    g.add_node(GraphNode(
        id="node_api",
        type="function",
        name="api",
        file_path="caller.py",
        line_start=13,
        line_end=17,
        properties={"calls": ["process"]},
    ))

    # Edges
    g.add_edge(GraphEdge(source_id="node_handler", target_id="node_process", edge_type="calls"))
    g.add_edge(GraphEdge(source_id="node_cli", target_id="node_process", edge_type="calls"))
    g.add_edge(GraphEdge(source_id="node_api", target_id="node_process", edge_type="calls"))
    g.add_edge(GraphEdge(source_id="node_process", target_id="node_validate", edge_type="calls"))

    # Build index with mocked embeddings
    index = EmbeddingIndex()
    with patch("streamrag.embeddings.index.embed_texts", side_effect=_fake_embed_texts):
        index.build_from_graph(g)

    return g, index


# ------------------------------------------------------------------
# Tests
# ------------------------------------------------------------------


@patch("streamrag.embeddings.scorer.embed_texts", side_effect=_fake_embed_texts)
def test_rank_entities_returns_scored_list(_mock):
    """rank_entities returns top_k results, each (str, float) with 0 <= score <= 1."""
    g, index = _make_scored_graph()
    scorer = HybridScorer(g, index)

    results = scorer.rank_entities("process data", top_k=3)
    assert len(results) == 3

    for node_id, score in results:
        assert isinstance(node_id, str)
        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0


@patch("streamrag.embeddings.scorer.embed_texts", side_effect=_fake_embed_texts)
def test_hub_node_ranked_higher(_mock):
    """'process data' query ranks core.py::process first (highest centrality + embedding match)."""
    g, index = _make_scored_graph()
    scorer = HybridScorer(g, index)

    results = scorer.rank_entities("process data", top_k=5)
    assert len(results) == 5
    assert results[0][0] == "node_process"


@patch("streamrag.embeddings.scorer.embed_texts", side_effect=_fake_embed_texts)
def test_exact_name_match_boosted(_mock):
    """'validate' query ranks core.py::validate in top 2 despite low centrality."""
    g, index = _make_scored_graph()
    scorer = HybridScorer(g, index)

    results = scorer.rank_entities("validate", top_k=5)
    top_2_ids = [nid for nid, _ in results[:2]]
    assert "node_validate" in top_2_ids


@patch("streamrag.embeddings.scorer.embed_texts", side_effect=_fake_embed_texts)
def test_rank_with_empty_query(_mock):
    """Empty string still returns results (ranked primarily by centrality)."""
    g, index = _make_scored_graph()
    scorer = HybridScorer(g, index)

    results = scorer.rank_entities("", top_k=5)
    assert len(results) == 5

    # All scores should be valid floats
    for node_id, score in results:
        assert isinstance(score, float)
        assert 0.0 <= score <= 1.0
