"""Lazy-loaded singleton for jina-embeddings-v2-base-code via fastembed."""

from __future__ import annotations

import os
import threading
from pathlib import Path
from typing import List

import numpy as np

from streamrag.models import GraphNode

# ---------------------------------------------------------------------------
# Constants
# ---------------------------------------------------------------------------

MODEL_NAME: str = "jinaai/jina-embeddings-v2-base-code"
EMBEDDING_DIM: int = 768
MODEL_CACHE_DIR: str = str(Path.home() / ".claude" / "streamrag" / "models")

# ---------------------------------------------------------------------------
# Singleton state
# ---------------------------------------------------------------------------

_model_instance = None
_model_lock = threading.Lock()


def is_model_cached() -> bool:
    """Check if the embedding model is already downloaded.

    Looks for any ONNX file inside the model cache directory, which
    indicates fastembed has already downloaded and unpacked the model
    weights.  This allows callers (especially hooks with tight SIGALRM
    timeouts) to skip embedding operations when a ~200 MB download
    would be required.
    """
    if not os.path.isdir(MODEL_CACHE_DIR):
        return False
    # fastembed stores models in subdirectories; look for any .onnx file
    for dirpath, _dirs, filenames in os.walk(MODEL_CACHE_DIR):
        for fname in filenames:
            if fname.endswith(".onnx"):
                return True
    return False


def get_model():
    """Return the TextEmbedding singleton, lazy-loaded on first call.

    The model weights are cached in ``~/.claude/streamrag/models`` so
    subsequent loads are fast.
    """
    global _model_instance
    if _model_instance is None:
        with _model_lock:
            if _model_instance is None:  # double-checked locking
                from fastembed import TextEmbedding

                os.makedirs(MODEL_CACHE_DIR, exist_ok=True)
                _model_instance = TextEmbedding(
                    model_name=MODEL_NAME,
                    cache_dir=MODEL_CACHE_DIR,
                )
    return _model_instance


def embed_texts(texts: List[str]) -> np.ndarray:
    """Embed a list of strings and return an (N, 768) float32 array.

    Parameters
    ----------
    texts:
        The strings to embed.  An empty list returns a
        ``(0, 768)`` shaped array.

    Returns
    -------
    np.ndarray
        Array of shape ``(len(texts), EMBEDDING_DIM)`` with dtype
        ``float32``.
    """
    if len(texts) == 0:
        return np.empty((0, EMBEDDING_DIM), dtype=np.float32)

    model = get_model()
    embeddings = list(model.embed(texts))
    return np.array(embeddings, dtype=np.float32)


def node_to_embed_text(node: GraphNode) -> str:
    """Convert a GraphNode into a single string suitable for embedding.

    The text includes the node type, name, file path, and any relevant
    properties (params, calls, type_refs, inherits, decorators).
    """
    parts: List[str] = [
        f"type:{node.type}",
        f"name:{node.name}",
        f"file:{node.file_path}",
    ]

    props = node.properties

    if props.get("params"):
        parts.append(f"params:{','.join(str(p) for p in props['params'])}")

    if props.get("calls"):
        parts.append(f"calls:{','.join(str(c) for c in props['calls'])}")

    if props.get("type_refs"):
        parts.append(f"type_refs:{','.join(str(t) for t in props['type_refs'])}")

    if props.get("inherits"):
        parts.append(f"inherits:{','.join(str(i) for i in props['inherits'])}")

    if props.get("decorators"):
        parts.append(f"decorators:{','.join(str(d) for d in props['decorators'])}")

    return " ".join(parts)
