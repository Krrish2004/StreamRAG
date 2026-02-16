"""Registry fallback tests — verify React extractor always available."""

from streamrag.languages.registry import create_default_registry, _create_react_extractor


def test_react_extractor_always_available():
    """Registry always provides a React extractor regardless of tree-sitter."""
    registry = create_default_registry()
    ext = registry.get_extractor("component.tsx")
    assert ext is not None
    assert ext.language_id == "react"


def test_factory_returns_working_extractor():
    """The factory function returns an extractor that produces valid output."""
    ext = _create_react_extractor()
    code = (
        "import React from 'react';\n"
        "\n"
        "function App() {\n"
        "  return <Header />;\n"
        "}\n"
    )
    entities = ext.extract(code, "App.tsx")
    assert len(entities) > 0
    app = [e for e in entities if e.name == "App"]
    assert len(app) == 1
    assert app[0].entity_type == "function"


def test_factory_handles_empty_source():
    """Extractor from factory handles empty source gracefully."""
    ext = _create_react_extractor()
    assert ext.extract("", "empty.tsx") == []
    assert ext.extract("   \n  ", "whitespace.tsx") == []


def test_tsx_and_jsx_handled():
    """Both .tsx and .jsx files are handled by the React extractor."""
    ext = _create_react_extractor()
    assert ext.can_handle("component.tsx")
    assert ext.can_handle("component.jsx")
    assert not ext.can_handle("module.ts")
    assert not ext.can_handle("module.js")


def test_supported_extensions():
    """Supported extensions include .tsx and .jsx."""
    ext = _create_react_extractor()
    assert ".tsx" in ext.supported_extensions
    assert ".jsx" in ext.supported_extensions


def test_registry_tsx_not_conflict_with_ts():
    """TSX uses React extractor, TS uses TypeScript extractor."""
    registry = create_default_registry()
    tsx_ext = registry.get_extractor("component.tsx")
    ts_ext = registry.get_extractor("module.ts")
    assert tsx_ext is not None
    assert ts_ext is not None
    assert tsx_ext.language_id == "react"
    assert ts_ext.language_id == "typescript"
