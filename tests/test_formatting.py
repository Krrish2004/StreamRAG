"""Tests for StreamRAG formatting module."""
import pytest


def test_formatting_module_exists():
    """Verify formatting module can be imported."""
    from streamrag import formatting
    assert formatting is not None


def test_rich_available_flag():
    """Verify RICH_AVAILABLE flag is set."""
    from streamrag.formatting import RICH_AVAILABLE
    assert isinstance(RICH_AVAILABLE, bool)


def test_get_console_returns_console():
    """Verify get_console returns a Console or fallback."""
    from streamrag.formatting import get_console
    console = get_console()
    assert console is not None
