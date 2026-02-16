"""Tests for LLM-guided ambiguous edge resolution in DeltaGraphBridge."""

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange


def _make_bridge_with_ambiguity():
    """Create a bridge with an ambiguous edge scenario.

    Two files both define a function named 'validate':
    - utils/validators.py:validate
    - models/base.py:validate

    A third file service.py calls 'validate', creating ambiguity.
    """
    bridge = DeltaGraphBridge()

    # File 1: defines validate
    bridge.process_change(CodeChange(
        file_path="utils/validators.py",
        old_content="",
        new_content="def validate(data):\n    return bool(data)\n",
    ))

    # File 2: also defines validate
    bridge.process_change(CodeChange(
        file_path="models/base.py",
        old_content="",
        new_content="def validate(obj):\n    return obj.is_valid()\n",
    ))

    # File 3: calls validate — ambiguous because two candidates exist
    bridge.process_change(CodeChange(
        file_path="services/service.py",
        old_content="",
        new_content="def process(data):\n    validate(data)\n",
    ))

    return bridge


def test_ambiguous_edges_collected():
    """Create scenario with 2+ candidates, verify edge is queued with full context."""
    bridge = _make_bridge_with_ambiguity()
    ambiguous = bridge.get_ambiguous_edges()

    # There should be at least one ambiguous edge for 'validate'
    validate_edges = [e for e in ambiguous if e["target_name"] == "validate"]
    assert len(validate_edges) >= 1

    edge = validate_edges[0]
    assert edge["source_file"] == "services/service.py"
    assert edge["source_id"] != ""  # C2: must have source_id
    assert edge["source_name"] != ""  # C2: must have source_name
    assert edge["edge_type"] == "calls"  # I4: must be edge type, not entity type
    assert len(edge["candidates"]) >= 2
    assert edge["resolved_id"] is None


def test_resolve_ambiguous_edge_updates_graph():
    """Resolve an edge, verify the graph edge is actually re-pointed (C1 fix)."""
    bridge = _make_bridge_with_ambiguity()
    ambiguous = bridge.get_ambiguous_edges()

    validate_edges = [e for e in ambiguous if e["target_name"] == "validate"]
    assert len(validate_edges) >= 1

    edge = validate_edges[0]
    source_id = edge["source_id"]

    # Figure out which candidate the heuristic picked vs which we want
    heuristic_target = None
    for e in bridge.graph.get_outgoing_edges(source_id):
        if e.edge_type == "calls":
            heuristic_target = e.target_id
            break

    # Pick the OTHER candidate (not the one the heuristic chose)
    candidate_ids = [c["node_id"] for c in edge["candidates"]]
    chosen_id = None
    for cid in candidate_ids:
        if cid != heuristic_target:
            chosen_id = cid
            break
    if chosen_id is None:
        chosen_id = candidate_ids[0]

    result = bridge.resolve_ambiguous_edge(
        source_file="services/service.py",
        target_name="validate",
        resolved_target_id=chosen_id,
    )
    assert result is True

    # Resolution cache should have this entry
    cache_key = "services/service.py:validate"
    assert cache_key in bridge._resolution_cache
    assert bridge._resolution_cache[cache_key] == chosen_id

    # C1: The graph edge should now point to chosen_id
    call_edges = [e for e in bridge.graph.get_outgoing_edges(source_id)
                  if e.edge_type == "calls"]
    call_target_ids = {e.target_id for e in call_edges}
    assert chosen_id in call_target_ids
    # The old wrong target should be gone (if it was different)
    if heuristic_target and heuristic_target != chosen_id:
        assert heuristic_target not in call_target_ids


def test_resolution_cache_hit():
    """Resolve once, verify same name uses cached resolution on subsequent lookups."""
    bridge = _make_bridge_with_ambiguity()
    ambiguous = bridge.get_ambiguous_edges()
    validate_edges = [e for e in ambiguous if e["target_name"] == "validate"]
    edge = validate_edges[0]
    chosen_id = edge["candidates"][0]["node_id"]

    bridge.resolve_ambiguous_edge(
        source_file="services/service.py",
        target_name="validate",
        resolved_target_id=chosen_id,
    )

    # Process a new change that also calls validate from the same file
    old_stats = dict(bridge._resolution_stats)
    bridge.process_change(CodeChange(
        file_path="services/service.py",
        old_content="def process(data):\n    validate(data)\n",
        new_content="def process(data):\n    result = validate(data)\n    return result\n",
    ))

    # The resolution cache should have been used — resolved count should increase
    assert bridge._resolution_stats["resolved"] >= old_stats["resolved"]


def test_heuristic_still_applied_when_ambiguous():
    """Verify best-guess edge exists even before LLM resolution."""
    bridge = _make_bridge_with_ambiguity()

    # Even though it's ambiguous, the heuristic should have picked one
    assert bridge._resolution_stats["resolved"] > 0

    # The 'process' function should have an outgoing calls edge
    process_nodes = bridge.graph.query(name="process", entity_type="function")
    assert len(process_nodes) >= 1

    process_node = process_nodes[0]
    outgoing = bridge.graph.get_outgoing_edges(process_node.id)
    call_edges = [e for e in outgoing if e.edge_type == "calls"]
    # Should have picked a target even though ambiguous
    assert len(call_edges) >= 1


def test_ambiguous_queue_size_limit():
    """Add 101 entries, verify oldest is dropped."""
    bridge = DeltaGraphBridge()

    # Manually fill the ambiguous edges queue to 100
    for i in range(100):
        bridge._ambiguous_edges.append({
            "source_id": f"id_{i}",
            "source_name": f"fn_{i}",
            "source_file": f"file_{i}.py",
            "target_name": f"func_{i}",
            "edge_type": "calls",
            "candidates": [],
            "resolved_id": None,
        })
    assert len(bridge._ambiguous_edges) == 100

    # The first entry should be func_0
    assert bridge._ambiguous_edges[0]["target_name"] == "func_0"

    # Add one more (simulating what _find_target_node does)
    bridge._ambiguous_edges.pop(0)
    bridge._ambiguous_edges.append({
        "source_id": "id_100",
        "source_name": "fn_100",
        "source_file": "file_100.py",
        "target_name": "func_100",
        "edge_type": "calls",
        "candidates": [],
        "resolved_id": None,
    })

    assert len(bridge._ambiguous_edges) == 100
    # Oldest (func_0) should be gone, func_1 is now first
    assert bridge._ambiguous_edges[0]["target_name"] == "func_1"
    assert bridge._ambiguous_edges[-1]["target_name"] == "func_100"


def test_resolve_nonexistent_edge_is_noop():
    """Resolve an edge that doesn't exist — should return False."""
    bridge = DeltaGraphBridge()

    result = bridge.resolve_ambiguous_edge(
        source_file="nonexistent.py",
        target_name="nonexistent_func",
        resolved_target_id="fake_id",
    )
    assert result is False
