"""Accuracy tests — cases where AST parsing is specifically better than regex.

These test the key advantages of tree-sitter over regex-based extraction:
- Destructured params don't break brace counting
- Combined imports parsed correctly
- Generic arrows parsed correctly
- No false positives from strings or comments
"""

import pytest

try:
    from streamrag.languages.react_ast import ReactASTExtractor, _is_available
    ts_available = _is_available()
except ImportError:
    ts_available = False

pytestmark = pytest.mark.skipif(not ts_available, reason="tree-sitter not installed")


@pytest.fixture
def ext():
    return ReactASTExtractor()


# ── Destructured params (regex brace counting failure) ──────────────────


def test_destructured_params_no_brace_failure(ext):
    """Destructured params like ({ title }: Props) should not break extraction."""
    code = (
        "function Card({ title, body, footer }: CardProps) {\n"
        "  const result = processCard(title);\n"
        "  return <div>{title}</div>;\n"
        "}\n"
        "\n"
        "function NextComponent() {\n"
        "  return <span>ok</span>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Card.tsx")
    card = [e for e in entities if e.name == "Card"]
    next_comp = [e for e in entities if e.name == "NextComponent"]

    assert len(card) == 1
    assert len(next_comp) == 1
    # Card should have correct line range (not swallow NextComponent)
    assert card[0].line_end < next_comp[0].line_start
    # Calls should be extracted from the right body
    assert "processCard" in card[0].calls


def test_nested_destructured_params(ext):
    """Deeply nested destructuring in params."""
    code = (
        "function Widget({ config: { theme, layout }, data }: WidgetProps) {\n"
        "  return <Layout theme={theme}>{data}</Layout>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Widget.tsx")
    widget = [e for e in entities if e.name == "Widget"]
    assert len(widget) == 1
    assert "WidgetProps" in widget[0].type_refs


# ── Combined imports ────────────────────────────────────────────────────


def test_combined_default_and_named_import(ext):
    """import React, { useState, useEffect } from 'react' — single statement."""
    code = "import React, { useState, useEffect } from 'react';\n"
    entities = ext.extract(code, "app.tsx")
    names = {e.name for e in entities if e.entity_type == "import"}
    assert "React" in names
    assert "useState" in names
    assert "useEffect" in names


def test_combined_import_with_alias(ext):
    """import Mod, { foo as bar } from 'module'."""
    code = "import Mod, { foo as bar } from 'module';\n"
    entities = ext.extract(code, "app.tsx")
    names = {e.name for e in entities if e.entity_type == "import"}
    assert "Mod" in names
    assert "bar" in names
    # Original name preserved in imports tuple
    bar_entity = [e for e in entities if e.name == "bar"][0]
    assert ("module", "foo") in bar_entity.imports


# ── Generic arrow functions ─────────────────────────────────────────────


def test_generic_arrow_function(ext):
    """Generic arrow: <T,>(key: string) => ... should be parsed."""
    code = (
        "const getItem = <T,>(key: string): T | null => {\n"
        "  return lookup(key);\n"
        "};\n"
    )
    entities = ext.extract(code, "utils.tsx")
    func = [e for e in entities if e.name == "getItem"]
    assert len(func) == 1
    assert func[0].entity_type == "function"
    assert "lookup" in func[0].calls


def test_generic_arrow_multiple_type_params(ext):
    """<K extends string, V>(map: Map<K, V>) => ... should be parsed."""
    code = (
        "const mapValues = <K extends string, V>(map: Map<K, V>): V[] => {\n"
        "  return extractValues(map);\n"
        "};\n"
    )
    entities = ext.extract(code, "utils.tsx")
    func = [e for e in entities if e.name == "mapValues"]
    assert len(func) == 1
    assert "extractValues" in func[0].calls


# ── No false positives from strings ─────────────────────────────────────


def test_no_false_positive_from_string_content(ext):
    """Function-like text inside strings should not create entities."""
    code = (
        "const message = 'function fakeFunc() { return false; }';\n"
        "const other = \"class FakeClass extends Base {}\";\n"
        "\n"
        "function realFunc() {\n"
        "  return process(message);\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    funcs = [e for e in entities if e.entity_type == "function"]
    assert len(funcs) == 1
    assert funcs[0].name == "realFunc"


def test_no_false_positive_from_template_literal(ext):
    """Template literal containing declaration-like text."""
    code = (
        "const template = `\n"
        "  function helperInTemplate() {\n"
        "    return 42;\n"
        "  }\n"
        "`;\n"
        "\n"
        "function actualHelper() {\n"
        "  return render(template);\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    funcs = [e for e in entities if e.entity_type == "function"]
    assert len(funcs) == 1
    assert funcs[0].name == "actualHelper"


# ── No false positives from comments ────────────────────────────────────


def test_no_false_positive_from_single_line_comment(ext):
    """// function commented() {} should not create an entity."""
    code = (
        "// function commentedOut() { return 1; }\n"
        "\n"
        "function realOne() {\n"
        "  return compute();\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    funcs = [e for e in entities if e.entity_type == "function"]
    assert len(funcs) == 1
    assert funcs[0].name == "realOne"


def test_no_false_positive_from_block_comment(ext):
    """/* function inBlock() {} */ should not create an entity."""
    code = (
        "/*\n"
        " * function oldImplementation(x: number) {\n"
        " *   return x * 2;\n"
        " * }\n"
        " */\n"
        "\n"
        "function newImplementation(x: number) {\n"
        "  return multiply(x, 2);\n"
        "}\n"
    )
    entities = ext.extract(code, "utils.tsx")
    funcs = [e for e in entities if e.entity_type == "function"]
    assert len(funcs) == 1
    assert funcs[0].name == "newImplementation"


# ── Param extraction accuracy ───────────────────────────────────────────


def test_destructured_params_extracted(ext):
    """Destructured params should list the individual names."""
    code = (
        "function Card({ title, body }: CardProps) {\n"
        "  return <div>{title}</div>;\n"
        "}\n"
    )
    entities = ext.extract(code, "Card.tsx")
    card = [e for e in entities if e.name == "Card"][0]
    assert "title" in card.params
    assert "body" in card.params
