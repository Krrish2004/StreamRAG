"""Shared pytest fixtures for StreamRAG tests."""

import os
import tempfile

# Isolate the suite before anything resolves "~": tests must neither read the
# developer's real graphs nor leave daemons and sockets in ~/.claude.
_real_model_cache = os.path.expanduser("~/.claude/streamrag/models")
_home = tempfile.TemporaryDirectory(prefix="srag-")
os.environ["HOME"] = _home.name
os.environ["STREAMRAG_DISABLE_DAEMON"] = "1"
os.environ.pop("CLAUDE_PROJECT_DIR", None)
if os.path.isdir(_real_model_cache):  # Reuse the downloaded embedding model
    os.makedirs(os.path.join(_home.name, ".claude/streamrag"))
    os.symlink(_real_model_cache, os.path.join(_home.name, ".claude/streamrag/models"))

import pytest

from streamrag.graph import LiquidGraph
from streamrag.extractor import ASTExtractor
from streamrag.bridge import DeltaGraphBridge


@pytest.fixture
def empty_graph():
    return LiquidGraph()


@pytest.fixture
def extractor():
    return ASTExtractor()


@pytest.fixture
def bridge():
    return DeltaGraphBridge()


@pytest.fixture
def sample_python_code():
    return '''
def hello(name):
    return f"Hello, {name}"

class UserService:
    def get_user(self, user_id):
        return self.db.query(user_id)

    def delete_user(self, user_id):
        user = self.get_user(user_id)
        self.db.delete(user)
'''


@pytest.fixture
def fifty_functions_code():
    """Generate code with 50 functions."""
    lines = []
    for i in range(50):
        lines.append(f"def func_{i}(x):")
        lines.append(f"    return x + {i}")
        lines.append("")
    return "\n".join(lines)


@pytest.fixture
def real_daemon(monkeypatch):
    """Allow this test to launch a real daemon (inside the isolated home)."""
    monkeypatch.delenv("STREAMRAG_DISABLE_DAEMON")
