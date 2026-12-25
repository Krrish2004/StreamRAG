"""Tests for Fix #2: NL Query — LLM Fallback."""

import json
import io
import contextlib
import os
from unittest.mock import patch, MagicMock

import pytest

from streamrag.smart_query import (
    parse_query, execute_query,
    _llm_query_fallback, _execute_llm_plan, _build_operations_schema,
    _strip_code_fences, _sanitize_query_for_prompt,
)
from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange


def _build_simple_bridge():
    """Build a simple bridge for testing."""
    bridge = DeltaGraphBridge()
    bridge.process_change(CodeChange(
        file_path="main.py",
        old_content="",
        new_content="def process():\n    return 42\n",
    ))
    return bridge


@pytest.fixture(autouse=True)
def model_chosen(monkeypatch):
    monkeypatch.setenv("STREAMRAG_LLM_MODEL", "test-model")


def test_no_request_is_made_unless_a_model_is_chosen(monkeypatch):
    from streamrag.smart_query import _llm_query_fallback
    monkeypatch.delenv("STREAMRAG_LLM_MODEL")
    client = MagicMock()
    with patch.dict("sys.modules", {"anthropic": client}):
        assert "Could not understand" in _llm_query_fallback(MagicMock(), "hm")
    client.Anthropic.assert_not_called()


class TestRegexFastPath:
    """Regression: regex fast path still works for all patterns."""

    def test_callers_pattern(self):
        result = parse_query("what calls process_change")
        assert result is not None
        assert result[0] == "callers"

    def test_callees_pattern(self):
        result = parse_query("what does main call")
        assert result is not None
        assert result[0] == "callees"

    def test_deps_pattern(self):
        result = parse_query("dependencies of main.py")
        assert result is not None
        assert result[0] == "deps"

    def test_rdeps_pattern(self):
        result = parse_query("what depends on bridge.py")
        assert result is not None
        assert result[0] == "rdeps"

    def test_impact_pattern(self):
        result = parse_query("impact of models.py")
        assert result is not None
        assert result[0] == "impact"

    def test_direct_impact_pattern(self):
        result = parse_query("direct impact of models.py")
        assert result is not None
        assert result[0] == "impact_direct"

    def test_dead_code_pattern(self):
        result = parse_query("find dead code")
        assert result is not None
        assert result[0] == "dead"

    def test_cycles_pattern(self):
        result = parse_query("circular dependencies")
        assert result is not None
        assert result[0] == "cycles"

    def test_path_pattern(self):
        result = parse_query("path from foo to bar")
        assert result is not None
        assert result[0] == "path"

    def test_search_pattern(self):
        result = parse_query("search test_.*")
        assert result is not None
        assert result[0] == "search"

    def test_summary_pattern(self):
        result = parse_query("summary")
        assert result is not None
        assert result[0] == "summary"

    def test_exports_pattern(self):
        result = parse_query("exports of main.py")
        assert result is not None
        assert result[0] == "exports"

    def test_entity_pattern(self):
        result = parse_query("detail of MyClass")
        assert result is not None
        assert result[0] == "entity"


class TestAnthropicNotInstalled:
    """When anthropic is not installed → standard error message."""

    def test_fallback_without_anthropic(self):
        bridge = _build_simple_bridge()
        with patch.dict("sys.modules", {"anthropic": None}):
            # Force ImportError
            import importlib
            # _llm_query_fallback should catch ImportError
            result = _llm_query_fallback(bridge, "some complex question about coupling")
            assert "Could not understand query" in result
            assert "Try questions like" in result


class TestLLMPlanExecution:
    """Test _execute_llm_plan with various responses."""

    def test_valid_json_plan_executed(self):
        """Valid JSON plan → executed correctly."""
        bridge = _build_simple_bridge()
        llm_response = json.dumps({
            "operations": [{"command": "search", "args": ["process"]}],
            "explanation": "Searching for entities matching 'process'"
        })
        result = _execute_llm_plan(bridge, llm_response, "find process")
        assert "Interpretation:" in result

    def test_json_with_markdown_fences(self):
        """JSON wrapped in markdown code fences → parsed correctly."""
        bridge = _build_simple_bridge()
        llm_response = '```json\n{"operations": [{"command": "search", "args": ["process"]}], "explanation": "test"}\n```'
        result = _execute_llm_plan(bridge, llm_response, "find process")
        assert "Interpretation:" in result

    def test_malformed_json_graceful_error(self):
        """Malformed JSON → graceful error."""
        bridge = _build_simple_bridge()
        result = _execute_llm_plan(bridge, "not valid json {{{", "test query")
        assert "Could not understand" in result

    def test_empty_operations(self):
        """Empty operations list → error message."""
        bridge = _build_simple_bridge()
        llm_response = json.dumps({"operations": [], "explanation": ""})
        result = _execute_llm_plan(bridge, llm_response, "test")
        assert "Could not understand" in result

    def test_unknown_command(self):
        """Unknown command in plan → error noted."""
        bridge = _build_simple_bridge()
        llm_response = json.dumps({
            "operations": [{"command": "nonexistent", "args": []}],
            "explanation": "test"
        })
        result = _execute_llm_plan(bridge, llm_response, "test")
        assert "Unknown command" in result

    def test_multi_operation_plan(self):
        """Multiple operations in a single plan → all executed."""
        bridge = _build_simple_bridge()
        llm_response = json.dumps({
            "operations": [
                {"command": "search", "args": ["process"]},
                {"command": "search", "args": ["main"]},
            ],
            "explanation": "Running two searches"
        })
        result = _execute_llm_plan(bridge, llm_response, "find process and main")
        assert "Interpretation:" in result


class TestBuildOperationsSchema:
    """Test _build_operations_schema."""

    def test_schema_has_commands(self):
        schema = _build_operations_schema()
        assert "callers" in schema
        assert "callees" in schema
        assert "impact" in schema
        assert "dead" in schema
        assert "cycles" in schema
        assert "search" in schema

    def test_schema_has_visualize(self):
        schema = _build_operations_schema()
        assert "visualize" in schema

    def test_schema_has_composite_patterns(self):
        schema = _build_operations_schema()
        assert "tightly coupled" in schema
        assert "most complex" in schema

    def test_schema_no_bridge_param(self):
        """_build_operations_schema takes no arguments (bridge removed)."""
        # This test verifies the signature change — calling with no args should work
        schema = _build_operations_schema()
        assert isinstance(schema, str)


class TestStripCodeFences:
    """Test _strip_code_fences helper."""

    def test_strips_json_fences(self):
        text = '```json\n{"key": "value"}\n```'
        assert _strip_code_fences(text) == '{"key": "value"}'

    def test_strips_plain_fences(self):
        text = '```\n{"key": "value"}\n```'
        assert _strip_code_fences(text) == '{"key": "value"}'

    def test_no_fences_unchanged(self):
        text = '{"key": "value"}'
        assert _strip_code_fences(text) == '{"key": "value"}'

    def test_only_strips_first_and_last(self):
        """Fences in the middle are preserved (only first/last stripped)."""
        text = '```json\nline1\n```inner```\nline2\n```'
        result = _strip_code_fences(text)
        assert "```inner```" in result


class TestSanitizeQuery:
    """Test _sanitize_query_for_prompt."""

    def test_escapes_angle_brackets(self):
        result = _sanitize_query_for_prompt("what is <script>alert('xss')</script>")
        assert "<script>" not in result
        assert "&lt;script&gt;" in result

    def test_plain_text_unchanged(self):
        result = _sanitize_query_for_prompt("what calls process_change")
        assert result == "what calls process_change"


class TestLLMQueryFallbackIntegration:
    """Integration test with mocked Anthropic client."""

    def test_complex_query_with_mock_client(self):
        """Complex query → correct command translation (mock test)."""
        bridge = _build_simple_bridge()

        mock_response = MagicMock()
        mock_response.content = [MagicMock(text=json.dumps({
            "operations": [{"command": "search", "args": ["process"]}],
            "explanation": "Searching for process-related entities"
        }))]

        mock_client = MagicMock()
        mock_client.messages.create.return_value = mock_response

        mock_anthropic = MagicMock()
        mock_anthropic.Anthropic.return_value = mock_client

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}):
            result = _llm_query_fallback(bridge, "show me all tightly coupled modules")
            assert "Searching for" in result or "process" in result.lower()

    def test_api_error_graceful(self):
        """API error → graceful error message without internal details."""
        bridge = _build_simple_bridge()

        mock_anthropic = MagicMock()
        mock_anthropic.Anthropic.side_effect = Exception("API key not set")

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}):
            result = _llm_query_fallback(bridge, "complex query")
            assert "Could not understand" in result
            # Internal error details should NOT be exposed
            assert "API key not set" not in result

    def test_empty_response_content(self):
        """Empty response.content → graceful error message."""
        bridge = _build_simple_bridge()

        mock_response = MagicMock()
        mock_response.content = []  # empty

        mock_client = MagicMock()
        mock_client.messages.create.return_value = mock_response

        mock_anthropic = MagicMock()
        mock_anthropic.Anthropic.return_value = mock_client

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}):
            result = _llm_query_fallback(bridge, "some query")
            assert "empty response" in result.lower() or "Could not understand" in result

    def test_env_var_model_override(self):
        """STREAMRAG_LLM_MODEL env var is respected."""
        bridge = _build_simple_bridge()

        mock_response = MagicMock()
        mock_response.content = [MagicMock(text=json.dumps({
            "operations": [{"command": "search", "args": ["x"]}],
            "explanation": "test"
        }))]

        mock_client = MagicMock()
        mock_client.messages.create.return_value = mock_response

        mock_anthropic = MagicMock()
        mock_anthropic.Anthropic.return_value = mock_client

        with patch.dict("sys.modules", {"anthropic": mock_anthropic}), \
             patch.dict(os.environ, {"STREAMRAG_LLM_MODEL": "claude-haiku-4-5-20251001"}):
            _llm_query_fallback(bridge, "test query")
            # Verify the model was passed to the API
            call_kwargs = mock_client.messages.create.call_args
            assert call_kwargs is not None
            assert call_kwargs[1]["model"] == "claude-haiku-4-5-20251001"


class TestExecuteQueryIntegration:
    """Integration tests for execute_query end-to-end."""

    def test_regex_matched_query_executes(self):
        """Query matching regex → executes without LLM fallback."""
        bridge = _build_simple_bridge()
        result = execute_query(bridge, "search process")
        # Should find the process function
        assert "process" in result.lower()

    def test_unmatched_query_falls_back(self):
        """Query not matching regex → falls back to LLM (or error)."""
        bridge = _build_simple_bridge()
        # Patch out anthropic to get a clean error path
        with patch.dict("sys.modules", {"anthropic": None}):
            result = execute_query(bridge, "which modules have the highest coupling ratio overall")
            assert "Could not understand" in result or "Try questions like" in result
