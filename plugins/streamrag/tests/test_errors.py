"""Tests for StreamRAG error types."""
import pytest
from streamrag.errors import (
    StreamRAGError,
    ParserError,
    GraphCorruptionError,
    ConfigurationError
)


def test_base_error_with_context():
    """Verify base error includes context."""
    err = StreamRAGError(
        "Something went wrong",
        file_path="test.py",
        line_number=42,
        suggestion="Try fixing the syntax",
        docs_url="https://docs.streamrag.dev/errors"
    )

    error_str = str(err)
    assert "Something went wrong" in error_str
    assert "test.py" in error_str
    assert "42" in error_str
    assert "Try fixing the syntax" in error_str
    assert "https://docs.streamrag.dev/errors" in error_str


def test_parser_error():
    """Verify parser error is a StreamRAG error."""
    err = ParserError("Parse failed", file_path="bad.py")

    assert isinstance(err, StreamRAGError)
    assert "Parse failed" in str(err)


def test_graph_corruption_error():
    """Verify graph corruption error."""
    err = GraphCorruptionError(
        "Checksum mismatch",
        suggestion="Try loading from backup"
    )

    assert isinstance(err, StreamRAGError)
    assert "Checksum mismatch" in str(err)


def test_configuration_error():
    """Verify configuration error."""
    err = ConfigurationError(
        "Invalid JSON",
        file_path=".streamrag.json",
        line_number=5,
        suggestion="Remove trailing comma"
    )

    assert isinstance(err, StreamRAGError)
    assert "Invalid JSON" in str(err)
