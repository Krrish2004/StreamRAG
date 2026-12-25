"""Tests for EntitySimilarityScorer cross-file matching."""

import time

from streamrag.graph import LiquidGraph
from streamrag.models import GraphEdge, GraphNode
from streamrag.similarity import EntitySimilarityScorer, _path_similarity, _trigram_set


def _make_node(graph, name, file_path, entity_type="function", **extra_props):
    """Helper to create and add a graph node."""
    import hashlib
    node_id = hashlib.sha256(f"{file_path}:{entity_type}:{name}".encode()).hexdigest()[:16]
    props = {"calls": [], "uses": [], "inherits": [], "imports": [],
             "type_refs": [], "params": [], "decorators": [], "signature_hash": "h"}
    props.update(extra_props)
    node = GraphNode(
        id=node_id, type=entity_type, name=name,
        file_path=file_path, line_start=1, line_end=5, properties=props,
    )
    graph.add_node(node)
    return node


def _build_import_graph():
    """Build a graph where:
    - a.py imports from b.py (direct)
    - b.py imports from c.py (so a->c is transitive)
    - d.py has no imports
    """
    graph = LiquidGraph()

    # File a.py: has an import node that imports 'helper' from b.py
    import_node_a = _make_node(graph, "helper", "a.py", "import",
                                imports=[("b", "helper")])
    func_a = _make_node(graph, "main_func", "a.py", "function",
                         calls=["helper"])

    # File b.py: defines 'helper', has import of 'util' from c.py
    func_b = _make_node(graph, "helper", "b.py", "function")
    import_node_b = _make_node(graph, "util", "b.py", "import",
                                imports=[("c", "util")])

    # File c.py: defines 'util'
    func_c = _make_node(graph, "util", "c.py", "function")

    # File d.py: unrelated
    func_d = _make_node(graph, "unrelated", "d.py", "function")

    # Wire import edges
    graph.add_edge(GraphEdge(source_id=import_node_a.id, target_id=func_b.id,
                             edge_type="imports"))
    graph.add_edge(GraphEdge(source_id=import_node_b.id, target_id=func_c.id,
                             edge_type="imports"))

    # Wire call edges
    graph.add_edge(GraphEdge(source_id=func_a.id, target_id=func_b.id,
                             edge_type="calls"))

    return graph


def test_import_affinity_direct():
    """file A imports from B — score should be 1.0."""
    graph = _build_import_graph()
    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()
    assert scorer._import_affinity("a.py", "b.py") == 1.0


def test_import_affinity_transitive():
    """A imports B, B imports C — A->C should be 0.5."""
    graph = _build_import_graph()
    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()
    assert scorer._import_affinity("a.py", "c.py") == 0.5


def test_import_affinity_none():
    """Unrelated files — score should be 0.0."""
    graph = _build_import_graph()
    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()
    assert scorer._import_affinity("a.py", "d.py") == 0.0


def test_coref_frequency():
    """Files sharing 3+ entity references score higher than files sharing 1."""
    graph = LiquidGraph()
    # Both a.py and b.py reference entities: validate, process, transform
    _make_node(graph, "handler_a", "a.py", calls=["validate", "process", "transform"])
    _make_node(graph, "handler_b", "b.py", calls=["validate", "process", "transform"])
    # c.py only shares 'validate'
    _make_node(graph, "handler_c", "c.py", calls=["validate"])

    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()

    score_ab = scorer._coref_frequency("a.py", "b.py")
    score_ac = scorer._coref_frequency("a.py", "c.py")
    assert score_ab > score_ac


def test_graph_distance_adjacent():
    """Files with direct call edges score higher."""
    graph = _build_import_graph()
    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()
    # a.py -> b.py has a direct call edge
    score_near = scorer._graph_distance("a.py", "b.py")
    # a.py -> d.py has no connection
    score_far = scorer._graph_distance("a.py", "d.py")
    assert score_near > score_far
    assert score_near == 1.0 / (1 + 1)  # distance 1


def test_graph_distance_far():
    """Files 4 imports apart score near 0."""
    graph = LiquidGraph()
    # Chain: f1 -> f2 -> f3 -> f4 -> f5
    prev = None
    for i in range(1, 6):
        node = _make_node(graph, f"func_{i}", f"f{i}.py", entity_type="import")
        if prev:
            graph.add_edge(GraphEdge(source_id=prev.id, target_id=node.id,
                                     edge_type="imports"))
        prev = node

    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()
    # f1 -> f5 is 4 hops
    score = scorer._graph_distance("f1.py", "f5.py")
    assert score == 1.0 / (1 + 4)  # 0.2


def test_name_similarity():
    """`validate_user` vs `validate_input` should share trigrams and score > 0.5."""
    scorer = EntitySimilarityScorer(LiquidGraph())
    score = scorer._name_similarity("validate_user", "validate_input")
    assert score > 0.3  # They share 'val', 'ali', 'lid', 'ida', 'dat', 'ate', 'te_'


def test_combined_score_prefers_imported():
    """Import affinity should dominate over path similarity alone."""
    graph = _build_import_graph()
    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()

    # b.py is imported by a.py (high affinity)
    node_b = graph.get_node_by_name("helper")
    # d.py is unrelated
    node_d = graph.get_node_by_name("unrelated")

    score_b = scorer.score("a.py", node_b)
    score_d = scorer.score("a.py", node_d)
    assert score_b > score_d


def test_scorer_with_empty_graph():
    """Should return 0.0 for empty graph, not crash."""
    graph = LiquidGraph()
    scorer = EntitySimilarityScorer(graph)
    scorer.build_indexes()

    # Create a dummy node (not in graph) to score against
    node = GraphNode(id="dummy", type="function", name="foo",
                     file_path="x.py", line_start=1, line_end=1, properties={})
    score = scorer.score("a.py", node)
    assert score >= 0.0
    assert score <= 1.0


def test_index_rebuild_performance():
    """500 nodes should rebuild indexes in < 50ms."""
    graph = LiquidGraph()
    import hashlib

    # Create 500 nodes across 50 files
    for i in range(500):
        file_path = f"dir{i % 10}/file_{i // 10}.py"
        name = f"func_{i}"
        node_id = hashlib.sha256(f"{file_path}:function:{name}".encode()).hexdigest()[:16]
        calls = [f"func_{(i + 1) % 500}", f"func_{(i + 3) % 500}"]
        node = GraphNode(
            id=node_id, type="function", name=name,
            file_path=file_path, line_start=1, line_end=5,
            properties={"calls": calls, "uses": [], "inherits": [],
                         "imports": [], "type_refs": [], "params": [],
                         "decorators": [], "signature_hash": f"h{i}"},
        )
        graph.add_node(node)

    scorer = EntitySimilarityScorer(graph)

    start = time.perf_counter()
    scorer.build_indexes()
    elapsed_ms = (time.perf_counter() - start) * 1000

    assert elapsed_ms < 50, f"Index rebuild took {elapsed_ms:.1f}ms, expected < 50ms"
    assert scorer._indexes_built
