"""Tests for NativeExtractor wrapper."""

import asyncio
from unittest.mock import AsyncMock, MagicMock, patch

import pytest

from streamrag.languages.base import LanguageExtractor
from streamrag.models import ASTEntity
from streamrag.parsers.bridge import NativeParserBridge
from streamrag.parsers.wrapper import NativeExtractor


# ---------------------------------------------------------------------------
# Fixtures
# ---------------------------------------------------------------------------

def _make_bridge(parse_return=None):
    """Create a mock NativeParserBridge whose parse() returns *parse_return*."""
    bridge = MagicMock(spec=NativeParserBridge)
    bridge.parse = AsyncMock(return_value=parse_return)
    return bridge


def _make_fallback(language="typescript", extensions=None, entities=None):
    """Create a mock LanguageExtractor used as fallback."""
    fb = MagicMock(spec=LanguageExtractor)
    fb.language_id = language
    fb.supported_extensions = extensions or [".ts"]
    fb.extract.return_value = entities or []
    fb.can_handle.return_value = True
    return fb


SAMPLE_ENTITY_DICT = {
    "entity_type": "function",
    "name": "greet",
    "line_start": 1,
    "line_end": 5,
    "signature_hash": "aabbccdd1234",
    "structure_hash": "11223344aabb",
    "calls": ["console.log", "format"],
    "uses": ["name"],
    "inherits": [],
    "imports": [["react", "useState"], ["./utils", "helper"]],
    "type_refs": ["string", "number"],
    "type_context": {"name": "string"},
    "params": ["name", "age"],
    "decorators": ["memo"],
}

SAMPLE_ENTITY_MINIMAL = {
    "entity_type": "variable",
    "name": "x",
    "line_start": 10,
    "line_end": 10,
    "signature_hash": "deadbeef",
    "structure_hash": "cafebabe",
}


# ---------------------------------------------------------------------------
# dict -> ASTEntity conversion
# ---------------------------------------------------------------------------

class TestDictToEntity:
    """_dict_to_entity should faithfully map dicts to ASTEntity objects."""

    def test_full_fields(self):
        entity = NativeExtractor._dict_to_entity(SAMPLE_ENTITY_DICT)

        assert isinstance(entity, ASTEntity)
        assert entity.entity_type == "function"
        assert entity.name == "greet"
        assert entity.line_start == 1
        assert entity.line_end == 5
        assert entity.signature_hash == "aabbccdd1234"
        assert entity.structure_hash == "11223344aabb"
        assert entity.calls == ["console.log", "format"]
        assert entity.uses == ["name"]
        assert entity.inherits == []
        assert entity.type_refs == ["string", "number"]
        assert entity.type_context == {"name": "string"}
        assert entity.params == ["name", "age"]
        assert entity.decorators == ["memo"]

    def test_imports_converted_to_tuples(self):
        entity = NativeExtractor._dict_to_entity(SAMPLE_ENTITY_DICT)
        assert entity.imports == [("react", "useState"), ("./utils", "helper")]
        # Each import should be a tuple, not a list
        for imp in entity.imports:
            assert isinstance(imp, tuple)

    def test_minimal_fields_use_defaults(self):
        entity = NativeExtractor._dict_to_entity(SAMPLE_ENTITY_MINIMAL)

        assert entity.entity_type == "variable"
        assert entity.name == "x"
        assert entity.line_start == 10
        assert entity.line_end == 10
        assert entity.calls == []
        assert entity.uses == []
        assert entity.inherits == []
        assert entity.imports == []
        assert entity.type_refs == []
        assert entity.type_context == {}
        assert entity.params == []
        assert entity.decorators == []
        assert entity.old_name is None

    def test_empty_dict_defaults_gracefully(self):
        entity = NativeExtractor._dict_to_entity({})
        assert entity.entity_type == ""
        assert entity.name == ""
        assert entity.line_start == 0
        assert entity.line_end == 0
        assert entity.signature_hash == ""
        assert entity.structure_hash == ""

    def test_old_name_preserved(self):
        d = dict(SAMPLE_ENTITY_MINIMAL)
        d["old_name"] = "previous_x"
        entity = NativeExtractor._dict_to_entity(d)
        assert entity.old_name == "previous_x"


# ---------------------------------------------------------------------------
# Properties
# ---------------------------------------------------------------------------

class TestProperties:
    def test_language_id(self):
        bridge = _make_bridge()
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts", ".tsx"], bridge, fb)
        assert ext.language_id == "typescript"

    def test_supported_extensions(self):
        bridge = _make_bridge()
        fb = _make_fallback()
        ext = NativeExtractor("rust", [".rs"], bridge, fb)
        assert ext.supported_extensions == [".rs"]


# ---------------------------------------------------------------------------
# can_handle
# ---------------------------------------------------------------------------

class TestCanHandle:
    def test_matching_extension(self):
        bridge = _make_bridge()
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts", ".tsx"], bridge, fb)
        assert ext.can_handle("src/app.ts") is True
        assert ext.can_handle("components/Button.tsx") is True

    def test_non_matching_extension(self):
        bridge = _make_bridge()
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts", ".tsx"], bridge, fb)
        assert ext.can_handle("main.py") is False
        assert ext.can_handle("lib.rs") is False

    def test_no_extension(self):
        bridge = _make_bridge()
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts", ".tsx"], bridge, fb)
        assert ext.can_handle("Makefile") is False

    def test_case_sensitive(self):
        bridge = _make_bridge()
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)
        # Extensions are typically lowercase; uppercase should not match
        assert ext.can_handle("file.TS") is False


# ---------------------------------------------------------------------------
# extract — success path (bridge returns entities)
# ---------------------------------------------------------------------------

class TestExtractSuccess:
    def test_bridge_entities_converted(self):
        bridge = _make_bridge(parse_return=[SAMPLE_ENTITY_DICT])
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        result = ext.extract("function greet(name: string) {}", "app.ts")

        assert len(result) == 1
        assert isinstance(result[0], ASTEntity)
        assert result[0].name == "greet"
        assert result[0].entity_type == "function"
        # Fallback should NOT have been called
        fb.extract.assert_not_called()

    def test_bridge_called_with_utf8_source(self):
        bridge = _make_bridge(parse_return=[])
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        source = "const x = 42;"
        ext.extract(source, "test.ts")

        bridge.parse.assert_called_once_with(source.encode("utf-8"), "test.ts")

    def test_multiple_entities(self):
        bridge = _make_bridge(parse_return=[SAMPLE_ENTITY_DICT, SAMPLE_ENTITY_MINIMAL])
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        result = ext.extract("code", "test.ts")
        assert len(result) == 2
        assert result[0].name == "greet"
        assert result[1].name == "x"

    def test_empty_entity_list_from_bridge(self):
        bridge = _make_bridge(parse_return=[])
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        result = ext.extract("", "test.ts")
        assert result == []
        fb.extract.assert_not_called()


# ---------------------------------------------------------------------------
# extract — fallback path (bridge returns None)
# ---------------------------------------------------------------------------

class TestExtractFallback:
    def test_bridge_returns_none_uses_fallback(self):
        bridge = _make_bridge(parse_return=None)
        fallback_entity = ASTEntity(
            entity_type="function",
            name="fallback_fn",
            line_start=1,
            line_end=3,
            signature_hash="fb_sig",
            structure_hash="fb_str",
        )
        fb = _make_fallback(entities=[fallback_entity])
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        result = ext.extract("function fallback_fn() {}", "test.ts")

        assert len(result) == 1
        assert result[0].name == "fallback_fn"
        fb.extract.assert_called_once_with("function fallback_fn() {}", "test.ts")

    def test_bridge_exception_uses_fallback(self):
        bridge = _make_bridge()
        bridge.parse = AsyncMock(side_effect=Exception("connection refused"))
        fb = _make_fallback(entities=[])
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        result = ext.extract("code", "test.ts")

        assert result == []
        fb.extract.assert_called_once()

    def test_fallback_exception_returns_empty(self):
        """If both bridge and fallback fail, return empty list."""
        bridge = _make_bridge(parse_return=None)
        fb = _make_fallback()
        fb.extract.side_effect = Exception("fallback failed")
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        result = ext.extract("code", "test.ts")
        assert result == []


# ---------------------------------------------------------------------------
# extract — empty source
# ---------------------------------------------------------------------------

class TestExtractEdgeCases:
    def test_empty_source(self):
        bridge = _make_bridge(parse_return=[])
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        result = ext.extract("", "test.ts")
        assert result == []

    def test_unicode_source(self):
        """Unicode source should be encoded as UTF-8 for the bridge."""
        bridge = _make_bridge(parse_return=[])
        fb = _make_fallback()
        ext = NativeExtractor("typescript", [".ts"], bridge, fb)

        source = "const greeting = '\u3053\u3093\u306b\u3061\u306f';"
        ext.extract(source, "test.ts")

        bridge.parse.assert_called_once_with(source.encode("utf-8"), "test.ts")
