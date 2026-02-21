"""Tests for embedding-based query gating in pre_user_prompt.py.

These tests verify that the InjectionGate correctly classifies user prompts
into the right format_type (impact, cluster, silence) based on query intent.
Embedding model is mocked to avoid loading real weights in CI.
"""

from __future__ import annotations

from unittest.mock import patch

import numpy as np

from streamrag.gating.injection_gate import InjectionGate, GateDecision
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange


def _build_graph():
    """Build a small graph with cross-file calls for gating tests."""
    bridge = DeltaGraphBridge()

    bridge.process_change(CodeChange(
        file_path="audio.py",
        old_content="",
        new_content=(
            "def processAudio(data):\n"
            "    return data\n"
        ),
    ))

    bridge.process_change(CodeChange(
        file_path="pipeline.py",
        old_content="",
        new_content=(
            "from audio import processAudio\n\n"
            "def runPipeline():\n"
            "    return processAudio([])\n"
        ),
    ))

    bridge.process_change(CodeChange(
        file_path="recorder.py",
        old_content="",
        new_content=(
            "from audio import processAudio\n\n"
            "def startRecording():\n"
            "    processAudio(None)\n"
        ),
    ))

    return bridge


def _fake_embed_texts(texts):
    """Return deterministic pseudo-embeddings based on text content.

    Maps specific query keywords to distinct directions in 768-d space so that
    cosine similarity produces sensible classification results:
    - dependency keywords ("call", "use", "depend") -> direction 0
    - architectural keywords ("list", "mechanism", "architecture") -> direction 1
    - simple/fix keywords ("fix", "bug", "rename") -> direction 2
    """
    result = []
    for text in texts:
        vec = np.zeros(768, dtype=np.float32)
        text_lower = text.lower()

        # Dependency-like
        for kw in ("call", "use", "depend", "impact", "import", "who", "what files"):
            if kw in text_lower:
                vec[0] += 1.0
                vec[3] += 0.5

        # Architectural-like
        for kw in ("list all", "mechanism", "architecture", "subsystem",
                    "pipeline", "flow", "describe", "how does", "explain"):
            if kw in text_lower:
                vec[1] += 1.0
                vec[4] += 0.5

        # Simple/fix-like
        for kw in ("fix", "bug", "rename", "typo", "update", "change the",
                    "add a param", "null pointer", "line 42"):
            if kw in text_lower:
                vec[2] += 1.0
                vec[5] += 0.5

        # Normalize to unit vector (or small noise if no keywords matched)
        norm = np.linalg.norm(vec)
        if norm > 0:
            vec = vec / norm
        else:
            # Small random-ish direction for unknown text
            vec[6] = 1.0

        result.append(vec)

    return np.array(result, dtype=np.float32)


def _fake_centroids():
    """Return pre-computed centroids using the fake embedder."""
    return {
        "dependency": _fake_embed_texts(["what calls this function"])[0],
        "architectural": _fake_embed_texts(["list all persistence mechanisms"])[0],
        "simple": _fake_embed_texts(["fix the bug in this file"])[0],
    }


@patch("streamrag.embeddings.model.embed_texts", side_effect=_fake_embed_texts)
@patch("streamrag.gating.injection_gate._get_centroids", side_effect=_fake_centroids)
def test_dependency_query_gets_impact_format(_mock_centroids, _mock_embed):
    """'what files call processAudio?' should classify as dependency/impact."""
    bridge = _build_graph()
    gate = InjectionGate(bridge.graph)
    decision = gate.classify_query("what files call processAudio?")

    assert decision.query_type == "dependency"
    assert decision.format_type == "impact"
    assert decision.budget > 0
    assert decision.should_inject is True


@patch("streamrag.embeddings.model.embed_texts", side_effect=_fake_embed_texts)
@patch("streamrag.gating.injection_gate._get_centroids", side_effect=_fake_centroids)
def test_taxonomy_query_gets_cluster_format(_mock_centroids, _mock_embed):
    """'list all persistence mechanisms' should classify as architectural/cluster."""
    bridge = _build_graph()
    gate = InjectionGate(bridge.graph)
    decision = gate.classify_query("list all persistence mechanisms")

    assert decision.query_type == "architectural"
    assert decision.format_type == "cluster"
    assert decision.budget > 0
    assert decision.should_inject is True


@patch("streamrag.embeddings.model.embed_texts", side_effect=_fake_embed_texts)
@patch("streamrag.gating.injection_gate._get_centroids", side_effect=_fake_centroids)
def test_fix_query_gets_silence(_mock_centroids, _mock_embed):
    """'fix the null pointer on line 42' should classify as simple/silence."""
    bridge = _build_graph()
    gate = InjectionGate(bridge.graph)
    decision = gate.classify_query("fix the null pointer on line 42")

    assert decision.query_type == "simple"
    assert decision.format_type == "silence"
    assert decision.budget == 0
    assert decision.should_inject is False
