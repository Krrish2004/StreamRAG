"""Tests for streamrag.embeddings.model — singleton, embed_texts, node_to_embed_text."""

import numpy as np
import pytest

pytest.importorskip("fastembed", reason="embeddings are an optional extra")

from streamrag.embeddings.model import (
    EMBEDDING_DIM,
    embed_texts,
    get_model,
    node_to_embed_text,
)
from streamrag.models import GraphNode


# ------------------------------------------------------------------
# Singleton
# ------------------------------------------------------------------


def test_get_model_returns_instance():
    """get_model() should return a non-None TextEmbedding instance."""
    model = get_model()
    assert model is not None


def test_get_model_is_singleton():
    """Calling get_model() twice must return the exact same object."""
    a = get_model()
    b = get_model()
    assert a is b


# ------------------------------------------------------------------
# embed_texts
# ------------------------------------------------------------------


def test_embed_single_text():
    """A single text should produce shape (1, 768)."""
    result = embed_texts(["def hello(): pass"])
    assert isinstance(result, np.ndarray)
    assert result.shape == (1, EMBEDDING_DIM)
    assert result.dtype == np.float32


def test_embed_multiple_texts():
    """Three texts should produce shape (3, 768)."""
    texts = [
        "def hello(): pass",
        "class Foo(Bar): ...",
        "import os",
    ]
    result = embed_texts(texts)
    assert isinstance(result, np.ndarray)
    assert result.shape == (3, EMBEDDING_DIM)
    assert result.dtype == np.float32


def test_embed_empty_list():
    """An empty input list should return shape (0, 768)."""
    result = embed_texts([])
    assert isinstance(result, np.ndarray)
    assert result.shape == (0, EMBEDDING_DIM)
    assert result.dtype == np.float32


# ------------------------------------------------------------------
# node_to_embed_text
# ------------------------------------------------------------------


def test_node_to_text():
    """node_to_embed_text should include type, name, file, and calls."""
    node = GraphNode(
        id="abc123",
        type="function",
        name="process_data",
        file_path="src/main.py",
        line_start=10,
        line_end=25,
        properties={
            "params": ["x", "y"],
            "calls": ["validate", "transform"],
            "type_refs": ["DataFrame"],
            "inherits": [],
            "decorators": ["staticmethod"],
        },
    )
    text = node_to_embed_text(node)

    assert "type:function" in text
    assert "name:process_data" in text
    assert "file:src/main.py" in text
    assert "calls:validate,transform" in text
    assert "params:x,y" in text
    assert "type_refs:DataFrame" in text
    assert "decorators:staticmethod" in text
    # Empty inherits should NOT appear
    assert "inherits:" not in text
