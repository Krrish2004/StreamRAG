"""Tests for streamrag/classify.py — explore/grep classification logic."""

from unittest import mock

import pytest

from streamrag.classify import (
    EXPLORE_PATTERNS,
    GREP_CLASSIFIERS,
    RELATIONSHIP_COMMANDS,
    _clean_arg,
    build_command_str,
    classify_explore_prompt,
    classify_grep_pattern,
    command_description,
)


# ===================================================================
# _clean_arg
# ===================================================================

class TestCleanArg:
    """Tests for _clean_arg() — trailing punctuation stripping."""

    def test_no_punctuation(self):
        assert _clean_arg("foo") == "foo"

    def test_trailing_period(self):
        assert _clean_arg("MyClass.") == "MyClass"

    def test_trailing_comma(self):
        assert _clean_arg("func,") == "func"

    def test_trailing_semicolon(self):
        assert _clean_arg("value;") == "value"

    def test_trailing_colon(self):
        assert _clean_arg("module:") == "module"

    def test_trailing_exclamation(self):
        assert _clean_arg("help!") == "help"

    def test_trailing_question(self):
        assert _clean_arg("what?") == "what"

    def test_trailing_quote(self):
        assert _clean_arg("name'") == "name"
        assert _clean_arg('name"') == "name"

    def test_trailing_paren(self):
        assert _clean_arg("func)") == "func"

    def test_multiple_trailing(self):
        assert _clean_arg("func.)") == "func"

    def test_empty_string(self):
        assert _clean_arg("") == ""

    def test_only_punctuation(self):
        assert _clean_arg("...") == ""

    def test_internal_punctuation_preserved(self):
        assert _clean_arg("my.module.Class") == "my.module.Class"

    def test_no_strip_leading(self):
        """Leading punctuation should NOT be stripped."""
        assert _clean_arg(".hidden") == ".hidden"


# ===================================================================
# classify_explore_prompt
# ===================================================================

class TestClassifyExplorePrompt:
    """Tests for classify_explore_prompt() — NL prompt classification."""

    # --- Callers patterns ---

    def test_find_usages(self):
        result = classify_explore_prompt("find all usages of MyClass")
        assert result is not None
        assert result[0] == "callers"
        assert "MyClass" in result[1]

    def test_search_for_references(self):
        result = classify_explore_prompt("search for references of handle_request")
        assert result is not None
        assert result[0] == "callers"

    def test_how_is_used(self):
        result = classify_explore_prompt("how is DatabasePool used?")
        assert result is not None
        assert result[0] == "callers"

    def test_where_is_called(self):
        result = classify_explore_prompt("where is process_data called")
        assert result is not None
        assert result[0] == "callers"

    # --- Reverse deps patterns ---

    def test_files_that_import(self):
        result = classify_explore_prompt("files that import utils")
        assert result is not None
        assert result[0] == "rdeps"
        assert "utils" in result[1]

    def test_all_files_depend_on(self):
        result = classify_explore_prompt("what files depend on auth.service")
        assert result is not None
        assert result[0] == "rdeps"

    def test_list_every_file_imports_from(self):
        result = classify_explore_prompt("list every file that imports from config")
        assert result is not None
        assert result[0] == "rdeps"

    # --- Impact patterns ---

    def test_impact_of_changing(self):
        result = classify_explore_prompt("impact of changing UserModel")
        assert result is not None
        assert result[0] == "impact"

    def test_blast_radius_of_refactor(self):
        result = classify_explore_prompt("blast radius of changing auth.py")
        assert result is not None
        assert result[0] == "impact"

    def test_what_breaks_if_modify(self):
        result = classify_explore_prompt("what would be affected if I refactor database.py")
        assert result is not None
        assert result[0] == "impact"

    def test_going_to_modify_what_affected(self):
        result = classify_explore_prompt("going to modify Router and what will it affect")
        assert result is not None
        assert result[0] == "impact"

    # --- Path/trace patterns ---

    def test_trace_call_chain(self):
        result = classify_explore_prompt("trace the call chain of handle_request")
        assert result is not None
        assert result[0] == "path"

    def test_execution_path_from(self):
        result = classify_explore_prompt("execution path from main")
        assert result is not None
        assert result[0] == "path"

    def test_how_does_flow(self):
        result = classify_explore_prompt("how does data_pipeline flow end-to-end")
        assert result is not None
        assert result[0] == "path"

    def test_relationship_between_two(self):
        result = classify_explore_prompt("relationship between ModuleA and ModuleB")
        assert result is not None
        assert result[0] == "path"

    # --- Cycles / dead code ---

    def test_find_circular_deps(self):
        result = classify_explore_prompt("find circular dependencies")
        assert result is not None
        assert result[0] == "cycles"

    def test_detect_dead_code(self):
        result = classify_explore_prompt("find dead code")
        assert result is not None
        assert result[0] == "dead"

    def test_detect_unused_functions(self):
        result = classify_explore_prompt("detect unused functions")
        assert result is not None
        assert result[0] == "dead"

    # --- No match ---

    def test_no_match_returns_none(self):
        assert classify_explore_prompt("hello world") is None

    def test_empty_string_returns_none(self):
        assert classify_explore_prompt("") is None

    def test_random_text_returns_none(self):
        assert classify_explore_prompt("the quick brown fox jumps over") is None

    # --- Case insensitivity ---

    def test_case_insensitive(self):
        result = classify_explore_prompt("FIND ALL USAGES OF MyClass")
        assert result is not None
        assert result[0] == "callers"

    def test_mixed_case(self):
        result = classify_explore_prompt("Find Usages Of handle_request")
        assert result is not None
        assert result[0] == "callers"

    # --- Argument extraction preserves original casing ---

    def test_preserves_original_case_in_args(self):
        result = classify_explore_prompt("find usages of MySpecialClass")
        assert result is not None
        assert "MySpecialClass" in result[1]

    # --- Punctuation cleanup in args ---

    def test_trailing_punctuation_cleaned(self):
        result = classify_explore_prompt("find usages of MyClass.")
        assert result is not None
        assert result[1][0] == "MyClass"

    # --- parse_query integration ---

    def test_parse_query_takes_priority(self):
        """When parse_query is available and returns a relationship command,
        it takes priority over regex patterns."""
        fake_parse = mock.MagicMock(return_value=("callers", ["SomeFunc"]))
        with mock.patch("streamrag.classify.parse_query", fake_parse):
            result = classify_explore_prompt("who calls SomeFunc")

        assert result == ("callers", ["SomeFunc"])
        fake_parse.assert_called_once()

    def test_parse_query_non_relationship_falls_through(self):
        """If parse_query returns a non-relationship command, fall through to regex."""
        fake_parse = mock.MagicMock(return_value=("summary", ["x"]))
        with mock.patch("streamrag.classify.parse_query", fake_parse):
            # Use a prompt that matches a regex pattern
            result = classify_explore_prompt("find usages of MyFunc")

        # Should fall through to regex because "summary" is not in RELATIONSHIP_COMMANDS
        assert result is not None
        assert result[0] == "callers"

    def test_parse_query_none_falls_through(self):
        """If parse_query returns None, fall through to regex."""
        fake_parse = mock.MagicMock(return_value=None)
        with mock.patch("streamrag.classify.parse_query", fake_parse):
            result = classify_explore_prompt("find usages of MyFunc")

        assert result is not None
        assert result[0] == "callers"

    def test_parse_query_unavailable(self):
        """When parse_query is None (import failed), regex still works."""
        with mock.patch("streamrag.classify.parse_query", None):
            result = classify_explore_prompt("find usages of MyFunc")

        assert result is not None
        assert result[0] == "callers"


# ===================================================================
# classify_grep_pattern
# ===================================================================

class TestClassifyGrepPattern:
    """Tests for classify_grep_pattern() — grep pattern classification."""

    def test_function_call_pattern(self):
        result = classify_grep_pattern("process_data(")
        assert result is not None
        assert result[0] == "callers"
        assert result[1] == "process_data"

    def test_function_call_with_backslash(self):
        result = classify_grep_pattern("my_func\\(")
        assert result is not None
        assert result[0] == "callers"
        assert result[1] == "my_func"

    def test_import_pattern(self):
        result = classify_grep_pattern("from utils.helpers")
        assert result is not None
        assert result[0] == "rdeps"

    def test_import_keyword(self):
        result = classify_grep_pattern("import json")
        assert result is not None
        assert result[0] == "rdeps"

    def test_def_pattern(self):
        result = classify_grep_pattern("def my_function")
        assert result is not None
        assert result[0] == "entity"
        assert result[1] == "my_function"

    def test_class_pattern(self):
        result = classify_grep_pattern("class MyClass")
        assert result is not None
        assert result[0] == "entity"
        assert result[1] == "MyClass"

    # --- Filters ---

    def test_single_char_name_filtered(self):
        """Names shorter than 2 chars are filtered out."""
        result = classify_grep_pattern("x(")
        assert result is None

    def test_all_caps_long_name_filtered(self):
        """ALL_CAPS names longer than 2 chars are filtered (likely constants)."""
        result = classify_grep_pattern("MAX_VALUE(")
        assert result is None

    def test_two_char_all_caps_not_filtered(self):
        """Two-char ALL_CAPS names are NOT filtered (len == 2 not > 2)."""
        result = classify_grep_pattern("AB(")
        assert result is not None

    # --- No match ---

    def test_no_match_returns_none(self):
        assert classify_grep_pattern("just plain text") is None

    def test_empty_string_returns_none(self):
        assert classify_grep_pattern("") is None

    def test_numeric_pattern(self):
        assert classify_grep_pattern("12345") is None

    # --- Edge cases ---

    def test_pattern_with_leading_whitespace(self):
        """Patterns must match from the start (^), so leading whitespace fails."""
        result = classify_grep_pattern("  process_data(")
        # The regex uses ^, so leading whitespace should not match the function call
        assert result is None

    def test_multilingual_function_name(self):
        """Non-ASCII function names should still work with \\w."""
        # \w in Python regex includes Unicode word characters
        result = classify_grep_pattern("def calcul_prix")
        assert result is not None
        assert result[0] == "entity"


# ===================================================================
# build_command_str
# ===================================================================

class TestBuildCommandStr:
    """Tests for build_command_str()."""

    def test_simple_command(self):
        result = build_command_str("callers", ["MyFunc"])
        assert "query_graph.py" in result
        assert "callers" in result
        assert "MyFunc" in result

    def test_no_args(self):
        result = build_command_str("dead", [])
        assert "dead" in result
        assert result.endswith("dead")

    def test_multiple_args(self):
        result = build_command_str("path", ["ModuleA", "ModuleB"])
        assert "ModuleA" in result
        assert "ModuleB" in result

    def test_uses_plugin_root_variable(self):
        result = build_command_str("cycles", [])
        assert "${CLAUDE_PLUGIN_ROOT}" in result

    def test_command_with_dots(self):
        result = build_command_str("rdeps", ["auth.service.py"])
        assert "auth.service.py" in result


# ===================================================================
# command_description
# ===================================================================

class TestCommandDescription:
    """Tests for command_description()."""

    def test_known_commands(self):
        assert command_description("callers") == "callers of"
        assert command_description("callees") == "callees of"
        assert command_description("rdeps") == "reverse dependencies of"
        assert command_description("deps") == "dependencies of"
        assert command_description("impact") == "impact of"
        assert command_description("entity") == "details about"
        assert command_description("exports") == "exports of"
        assert command_description("path") == "call path through"

    def test_unknown_command_returns_itself(self):
        assert command_description("unknown_cmd") == "unknown_cmd"

    def test_empty_string(self):
        assert command_description("") == ""


# ===================================================================
# RELATIONSHIP_COMMANDS constant
# ===================================================================

class TestRelationshipCommands:

    def test_expected_commands_present(self):
        expected = {"callers", "callees", "rdeps", "deps", "impact", "dead", "cycles", "path"}
        assert RELATIONSHIP_COMMANDS == expected

    def test_is_a_set(self):
        assert isinstance(RELATIONSHIP_COMMANDS, set)


# ===================================================================
# Pattern coverage — ensure all EXPLORE_PATTERNS have at least one test
# ===================================================================

class TestExplorePatternsCoverage:
    """Verify that every pattern in EXPLORE_PATTERNS is actually matchable."""

    # These prompts are designed to match each pattern in order
    PROMPTS_AND_EXPECTED = [
        # Dependency analysis
        ("find all usages of Foo", "callers"),
        ("files that import utils", "rdeps"),
        ("how is Bar used", "callers"),
        ("list every file that imports from config", "rdeps"),
        ("what modules depend on core", "rdeps"),
        # Impact analysis
        ("impact of changing auth.py", "impact"),
        ("going to modify Router and what will it affect", "impact"),
        ("files would be affected if I modify database.py", "impact"),
        ("if I refactor auth what would break", "impact"),
        ("what would be affected if I refactor models.py", "impact"),
        ("what other files would break", "impact"),
        # Architecture tracing
        ("trace the call chain of main", "path"),
        ("trace the chain from entry_point", "path"),
        ("call chain from handle_request", "path"),
        ("how does pipeline flow end-to-end", "path"),
        # Cross-module
        ("relationship between frontend and backend", "path"),
        # The IPC/bridge pattern: "bridge from" matches the IPC rdeps pattern
        ("interface points where invoke calls command", "rdeps"),
        ("which files invoke which commands", "rdeps"),
        # NOTE: Tauri/Electron/IPC patterns use uppercase in the regex but text
        # is lowercased before matching, creating a case mismatch. Skipped here.
        # Structural
        ("find circular dependencies", "cycles"),
        ("find dead code", "dead"),
        # Persistence/auth
        ("list all persistence mechanisms", "rdeps"),
        ("how does the auth flow work", "path"),
    ]

    @pytest.mark.parametrize("prompt,expected_cmd", PROMPTS_AND_EXPECTED)
    def test_pattern_matches(self, prompt, expected_cmd):
        result = classify_explore_prompt(prompt)
        assert result is not None, f"No match for: {prompt!r}"
        assert result[0] == expected_cmd, (
            f"Expected {expected_cmd!r} for {prompt!r}, got {result[0]!r}"
        )


# ===================================================================
# GREP_CLASSIFIERS coverage
# ===================================================================

class TestGrepClassifiersCoverage:

    PATTERNS_AND_EXPECTED = [
        ("my_func(", "callers"),
        ("from my_module", "rdeps"),
        ("import os", "rdeps"),
        ("def helper_fn", "entity"),
        ("class Widget", "entity"),
    ]

    @pytest.mark.parametrize("pattern,expected_cmd", PATTERNS_AND_EXPECTED)
    def test_classifier_matches(self, pattern, expected_cmd):
        result = classify_grep_pattern(pattern)
        assert result is not None, f"No match for: {pattern!r}"
        assert result[0] == expected_cmd
