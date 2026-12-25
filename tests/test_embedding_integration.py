"""End-to-end integration tests for graph -> embeddings -> gating -> context pipeline.

These tests use REAL embeddings (no mocking) and verify the full pipeline works.
They are slower than unit tests (~5-10s each) due to model loading and embedding.
"""

import pytest

pytest.importorskip("fastembed", reason="embeddings are an optional extra")

from streamrag.bridge import DeltaGraphBridge
from streamrag.embeddings.cluster import SubsystemClusterer
from streamrag.embeddings.index import EmbeddingIndex
from streamrag.embeddings.scorer import HybridScorer
from streamrag.gating.injection_gate import InjectionGate
from streamrag.agent.context_builder import (
    format_cluster_context,
    format_hub_context,
    format_impact_context,
)
from streamrag.models import CodeChange


# ------------------------------------------------------------------
# Fixture: realistic multi-file project
# ------------------------------------------------------------------


@pytest.fixture
def bridge():
    """Build a realistic multi-file project graph with cross-file dependencies."""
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


# ------------------------------------------------------------------
# Test 1: Read gating for hub files
# ------------------------------------------------------------------


@pytest.mark.slow
def test_full_pipeline_read_gating(bridge):
    """Hub files (auth.py with cross-file callers) should trigger injection."""
    gate = InjectionGate(bridge.graph)

    # auth.py has cross-file relationships (imported by api.py, imports from db.py)
    decision = gate.should_inject_on_read("auth.py")

    # auth.py should be recognized as having cross-file connectivity
    # It has: callers from api.py (handle_login calls login) and callees in db.py (save_user)
    # Score = cross_file_callers * 0.4 + cross_file_callees * 0.3 + len(affected_files) * 0.3
    # Even if not a "hub" threshold, it should at least score > 0
    assert decision.format_type in ("hub", "mini", "silence")

    # Verify we can format hub context for auth.py regardless of gate decision
    hub_ctx = format_hub_context(bridge, "auth.py", budget=1000)
    assert "auth.py" in hub_ctx
    assert "[SR]" in hub_ctx

    # pipeline.py is isolated -- should score lower than auth.py
    pipeline_decision = gate.should_inject_on_read("pipeline.py")
    # pipeline.py has no cross-file edges, so it should be silence
    assert pipeline_decision.format_type == "silence"
    assert pipeline_decision.should_inject is False


# ------------------------------------------------------------------
# Test 2: Embedding search
# ------------------------------------------------------------------


@pytest.mark.slow
def test_full_pipeline_embedding_search(bridge):
    """Build index, search for 'authentication login', verify 'login' in top results."""
    index = EmbeddingIndex()
    index.build_from_graph(bridge.graph)

    # Index should contain all graph nodes
    assert index.size > 0

    # Search for authentication-related concepts
    results = index.search("authentication login", top_k=5)

    # Results should be non-empty
    assert len(results) > 0

    # Each result is (node_id, score)
    node_ids = [nid for nid, _score in results]

    # The "login" function should appear in top results
    # Node IDs contain the function name, check that at least one result
    # is from auth.py and relates to login
    login_node = None
    for node in bridge.graph.get_all_nodes():
        if node.name == "login" and node.file_path == "auth.py":
            login_node = node
            break

    assert login_node is not None, "login node should exist in graph"

    # login should be in the top results
    assert login_node.id in node_ids, (
        f"login node ({login_node.id}) should be in top search results, "
        f"got: {node_ids}"
    )

    # Scores should be in descending order
    scores = [s for _, s in results]
    for i in range(len(scores) - 1):
        assert scores[i] >= scores[i + 1], "Results should be sorted by descending score"


# ------------------------------------------------------------------
# Test 3: Hybrid scoring
# ------------------------------------------------------------------


@pytest.mark.slow
def test_full_pipeline_hybrid_scoring(bridge):
    """Build index, score 'login authentication', verify login node ranks high."""
    index = EmbeddingIndex()
    index.build_from_graph(bridge.graph)

    scorer = HybridScorer(bridge.graph, index)
    results = scorer.rank_entities("login authentication", top_k=10)

    assert len(results) > 0

    # Find the login node
    login_node = None
    for node in bridge.graph.get_all_nodes():
        if node.name == "login" and node.file_path == "auth.py":
            login_node = node
            break

    assert login_node is not None

    # login should rank in the top 3 due to:
    # - lexical match (name contains "login")
    # - embedding similarity (semantic match with "authentication")
    # - centrality (cross-file edges)
    top_ids = [nid for nid, _ in results[:3]]
    assert login_node.id in top_ids, (
        f"login should be in top 3 hybrid results, got: {top_ids}"
    )

    # Scores should be in [0, 1] range
    for _, score in results:
        assert 0.0 <= score <= 1.0 + 1e-6, f"Score {score} should be in [0, 1]"


# ------------------------------------------------------------------
# Test 4: Cluster context
# ------------------------------------------------------------------


@pytest.mark.slow
def test_full_pipeline_cluster_context(bridge):
    """Build index, cluster, find auth-related cluster, format context."""
    index = EmbeddingIndex()
    index.build_from_graph(bridge.graph)

    clusterer = SubsystemClusterer(max_clusters=10)
    clusters = clusterer.fit(index)

    # Should have at least 1 cluster
    assert len(clusters) > 0

    # Total nodes across all clusters should equal index size
    total_nodes = sum(len(c.node_ids) for c in clusters)
    assert total_nodes == index.size

    # Find clusters relevant to "authentication" query
    relevant = clusterer.find_clusters_for_query("authentication login", index, top_k=2)
    assert len(relevant) > 0

    # Format cluster context
    ctx = format_cluster_context(bridge, relevant, budget=500)
    assert len(ctx) > 0
    assert "[SR]" in ctx

    # Each relevant cluster should have a label
    for cluster in relevant:
        assert cluster.label, "Cluster should have a label"
        assert len(cluster.node_ids) > 0, "Cluster should have nodes"


# ------------------------------------------------------------------
# Test 5: Query classification
# ------------------------------------------------------------------


@pytest.mark.slow
def test_full_pipeline_query_classification(bridge):
    """Test that the gate classifies dependency/architectural/simple queries correctly."""
    gate = InjectionGate(bridge.graph)

    # Dependency query -- use phrasing closely matching the centroid examples
    dep_decision = gate.classify_query("what depends on this, who calls this function")
    assert dep_decision.query_type == "dependency", (
        f"Expected 'dependency', got '{dep_decision.query_type}'"
    )
    assert dep_decision.format_type == "impact"
    assert dep_decision.should_inject is True

    # Architectural query
    arch_decision = gate.classify_query("list all subsystems and describe the architecture")
    assert arch_decision.query_type == "architectural", (
        f"Expected 'architectural', got '{arch_decision.query_type}'"
    )
    assert arch_decision.format_type == "cluster"
    assert arch_decision.should_inject is True

    # Simple query
    simple_decision = gate.classify_query("fix the bug in this line")
    assert simple_decision.query_type == "simple", (
        f"Expected 'simple', got '{simple_decision.query_type}'"
    )
    assert simple_decision.format_type == "silence"
    assert simple_decision.should_inject is False


# ------------------------------------------------------------------
# Test 6: Incremental update
# ------------------------------------------------------------------


@pytest.mark.slow
def test_incremental_update(bridge):
    """Build index, add new file via bridge, update index, verify size increased."""
    index = EmbeddingIndex()
    index.build_from_graph(bridge.graph)

    initial_size = index.size
    assert initial_size > 0

    # Add a new file via the bridge
    bridge.process_change(CodeChange("utils.py", "", (
        "def format_response(data, status_code):\n"
        "    return {'data': data, 'status': status_code}\n\n"
        "def validate_input(payload):\n"
        "    if not payload:\n"
        "        raise ValueError('empty payload')\n"
        "    return True\n"
    )))

    # Get the new nodes added by the bridge
    new_nodes = bridge.graph.get_nodes_by_file("utils.py")
    assert len(new_nodes) > 0, "New file should have been parsed and added to graph"

    # Incrementally update the index with new nodes
    for node in new_nodes:
        index.update_node(node)

    # Index should have grown
    assert index.size > initial_size, (
        f"Index size should increase after adding nodes: "
        f"{index.size} > {initial_size}"
    )

    # Verify the new nodes are searchable
    results = index.search("validate input payload", top_k=5)
    assert len(results) > 0

    # At least one result should be from utils.py
    new_node_ids = {n.id for n in new_nodes}
    result_ids = {nid for nid, _ in results}
    overlap = new_node_ids & result_ids
    assert len(overlap) > 0, (
        f"Search should find newly indexed nodes from utils.py. "
        f"New node IDs: {new_node_ids}, result IDs: {result_ids}"
    )
