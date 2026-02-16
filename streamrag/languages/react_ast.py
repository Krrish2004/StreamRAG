"""React AST extractor using tree-sitter for full TSX/JSX parsing.

Provides accurate extraction by walking the real AST instead of regex
matching. Falls back to the regex-based ReactExtractor when tree-sitter
is not installed (see registry.py).
"""

import hashlib
import re
import threading
from typing import FrozenSet, List, Optional, Tuple

from streamrag.languages.base import LanguageExtractor
from streamrag.languages.builtins import (
    REACT_BUILTINS,
    REACT_COMMON_METHODS,
    REACT_HOOKS,
    REACT_TYPE_BUILTINS,
    TS_BUILTINS,
    TS_COMMON_METHODS,
    TS_TYPE_BUILTINS,
)
from streamrag.models import ASTEntity


def _sha256_short(text: str, length: int = 12) -> str:
    return hashlib.sha256(text.encode()).hexdigest()[:length]


# ── Availability check ──────────────────────────────────────────────────

def _is_available() -> bool:
    """Return True if tree-sitter and the TSX grammar are importable."""
    try:
        import tree_sitter  # noqa: F401
        import tree_sitter_typescript  # noqa: F401
        return True
    except ImportError:
        return False


def _create_tsx_parser():
    """Create a tree-sitter Parser configured for TSX."""
    import tree_sitter as ts
    import tree_sitter_typescript as ts_tsx

    language = ts.Language(ts_tsx.language_tsx())
    parser = ts.Parser(language)
    return parser


# ── Builtin filter sets ─────────────────────────────────────────────────

_COMBINED_BUILTINS: FrozenSet[str] = TS_BUILTINS | REACT_BUILTINS | REACT_HOOKS
_COMBINED_COMMON: FrozenSet[str] = TS_COMMON_METHODS | REACT_COMMON_METHODS
_COMBINED_TYPE_BUILTINS: FrozenSet[str] = TS_TYPE_BUILTINS | REACT_TYPE_BUILTINS

# Wrapper functions that produce entity_type="function"
_FUNCTION_WRAPPERS = frozenset({"memo", "forwardRef"})
# Wrapper functions that produce entity_type="variable"
_VARIABLE_WRAPPERS = frozenset({"lazy", "createContext"})


# ── Main extractor ──────────────────────────────────────────────────────

class ReactASTExtractor(LanguageExtractor):
    """Extract code entities from React TSX/JSX source using tree-sitter AST."""

    @property
    def language_id(self) -> str:
        return "react"

    @property
    def supported_extensions(self) -> List[str]:
        return [".tsx", ".jsx"]

    def can_handle(self, file_path: str) -> bool:
        return any(file_path.endswith(ext) for ext in self.supported_extensions)

    def __init__(self) -> None:
        self._parser = _create_tsx_parser()
        self._parser_lock = threading.Lock()

    # ── Public API ──────────────────────────────────────────────────────

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        if not source or not source.strip():
            return []

        source_bytes = source.encode("utf-8")
        with self._parser_lock:
            tree = self._parser.parse(source_bytes)
        root = tree.root_node

        entities: List[ASTEntity] = []
        lines = source.split("\n")

        # Pass 1: imports
        self._collect_imports(root, source_bytes, entities)

        # Pass 1b: require() imports
        self._collect_require_imports(root, source_bytes, entities)

        # Pass 2: declarations
        self._walk(root, source_bytes, lines, entities, scope=[])

        # Post-processing (same semantics as regex ReactExtractor)
        entities = self._detect_custom_hooks(entities)
        entities = self._classify_components(entities, source)
        entities = self._link_props(entities, source)

        return entities

    # ── Pass 1: Import collection ───────────────────────────────────────

    def _collect_imports(
        self, root, source_bytes: bytes, entities: List[ASTEntity],
    ) -> None:
        for node in root.children:
            if node.type != "import_statement":
                continue

            line_start = node.start_point[0] + 1
            line_end = node.end_point[0] + 1
            text = self._node_text(node, source_bytes)
            sig_hash = _sha256_short(f"import:{text}")
            struct_hash = _sha256_short("other:import")

            module = self._import_module(node, source_bytes)
            names = self._import_names(node, source_bytes)

            for local_name, orig_name in names:
                entities.append(ASTEntity(
                    entity_type="import",
                    name=local_name,
                    line_start=line_start,
                    line_end=line_end,
                    signature_hash=sig_hash,
                    structure_hash=struct_hash,
                    imports=[(module, orig_name)],
                ))

    def _import_module(self, node, source_bytes: bytes) -> str:
        for child in node.children:
            if child.type == "string":
                raw = self._node_text(child, source_bytes)
                return raw.strip("'\"")
        return ""

    def _import_names(
        self, node, source_bytes: bytes,
    ) -> List[Tuple[str, str]]:
        """Return (local_name, original_name) pairs for an import statement."""
        results: List[Tuple[str, str]] = []
        for child in node.children:
            if child.type == "import_clause":
                self._collect_import_clause(child, source_bytes, results)
        return results

    def _collect_import_clause(
        self, node, source_bytes: bytes, results: List[Tuple[str, str]],
    ) -> None:
        for child in node.children:
            if child.type == "identifier":
                name = self._node_text(child, source_bytes)
                results.append((name, name))
            elif child.type == "named_imports":
                self._collect_named_imports(child, source_bytes, results)
            elif child.type == "namespace_import":
                for sub in child.children:
                    if sub.type == "identifier":
                        name = self._node_text(sub, source_bytes)
                        results.append((name, name))

    def _collect_named_imports(
        self, node, source_bytes: bytes, results: List[Tuple[str, str]],
    ) -> None:
        for child in node.children:
            if child.type == "import_specifier":
                orig = None
                alias = None
                for sub in child.children:
                    if sub.type == "identifier":
                        if orig is None:
                            orig = self._node_text(sub, source_bytes)
                        else:
                            alias = self._node_text(sub, source_bytes)
                if orig:
                    local = alias if alias else orig
                    results.append((local, orig))

    def _collect_require_imports(
        self, root, source_bytes: bytes, entities: List[ASTEntity],
    ) -> None:
        """Handle CommonJS require() patterns."""
        for node in root.children:
            if node.type not in ("lexical_declaration", "variable_declaration"):
                continue
            for child in node.children:
                if child.type != "variable_declarator":
                    continue
                value = self._declarator_value(child)
                if value is None or value.type != "call_expression":
                    continue
                callee = self._call_callee_name(value, source_bytes)
                if callee != "require":
                    continue
                # Get module path from arguments
                args_node = self._find_child(value, "arguments")
                if not args_node:
                    continue
                module = ""
                for arg in args_node.children:
                    if arg.type == "string":
                        module = self._node_text(arg, source_bytes).strip("'\"")
                        break
                if not module:
                    continue

                line_start = node.start_point[0] + 1
                line_end = node.end_point[0] + 1
                sig_hash = _sha256_short(f"import:{self._node_text(node, source_bytes)}")
                struct_hash = _sha256_short("other:import")

                # Check for destructured: const { a, b } = require(...)
                name_node = self._find_child(child, "object_pattern")
                if name_node:
                    names = []
                    self._collect_destructured_names(name_node, source_bytes, names)
                    for n in names:
                        entities.append(ASTEntity(
                            entity_type="import",
                            name=n,
                            line_start=line_start,
                            line_end=line_end,
                            signature_hash=sig_hash,
                            structure_hash=struct_hash,
                            imports=[(module, n)],
                        ))
                else:
                    # Default: const X = require(...)
                    id_node = self._find_child(child, "identifier")
                    if id_node:
                        name = self._node_text(id_node, source_bytes)
                        entities.append(ASTEntity(
                            entity_type="import",
                            name=name,
                            line_start=line_start,
                            line_end=line_end,
                            signature_hash=sig_hash,
                            structure_hash=struct_hash,
                            imports=[(module, name)],
                        ))

    # ── Pass 2: Declaration walk ────────────────────────────────────────

    def _walk(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        for child in node.children:
            ntype = child.type

            if ntype in ("function_declaration", "generator_function_declaration"):
                self._extract_function(child, source_bytes, lines, entities, scope)

            elif ntype in ("lexical_declaration", "variable_declaration"):
                self._extract_variable_declaration(child, source_bytes, lines, entities, scope)

            elif ntype == "class_declaration":
                self._extract_class(child, source_bytes, lines, entities, scope)

            elif ntype == "interface_declaration":
                self._extract_interface(child, source_bytes, lines, entities, scope)

            elif ntype == "abstract_class_declaration":
                self._extract_class(child, source_bytes, lines, entities, scope)

            elif ntype == "enum_declaration":
                self._extract_enum(child, source_bytes, lines, entities, scope)

            elif ntype == "type_alias_declaration":
                self._extract_type_alias(child, source_bytes, lines, entities, scope)

            elif ntype == "export_statement":
                self._walk(child, source_bytes, lines, entities, scope)

            elif ntype == "import_statement":
                pass  # handled in pass 1

            else:
                self._walk(child, source_bytes, lines, entities, scope)

    # ── Function declarations ───────────────────────────────────────────

    def _extract_function(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        name = self._decl_name(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        body_node = self._find_child(node, "statement_block")
        calls = self._extract_calls(body_node or node, source_bytes)
        type_refs = self._extract_type_refs(node, source_bytes)
        params = self._extract_params(node, source_bytes)
        decorators = self._extract_decorators(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="function",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            calls=calls,
            type_refs=type_refs,
            params=params,
            decorators=decorators,
        ))

        # Recurse into body for nested declarations
        if body_node:
            self._walk(body_node, source_bytes, lines, entities, scope + [name])

    # ── Variable declarations (arrow fns, React wrappers, etc.) ─────────

    def _extract_variable_declaration(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        for child in node.children:
            if child.type != "variable_declarator":
                continue

            name_node = self._find_child(child, "identifier")
            if not name_node:
                continue
            name = self._node_text(name_node, source_bytes)

            value_node = self._declarator_value(child)
            if not value_node:
                continue

            actual_value = value_node
            # Unwrap type assertions: value as Type
            if value_node.type == "as_expression":
                for sub in value_node.children:
                    if sub.type != "type_identifier" and sub.type != "as":
                        actual_value = sub
                        break
            # Unwrap satisfies expressions
            if value_node.type == "satisfies_expression":
                for sub in value_node.children:
                    if sub.type != "type_identifier" and sub.type != "satisfies":
                        actual_value = sub
                        break

            if actual_value.type == "arrow_function":
                self._extract_arrow_function(
                    node, child, actual_value, name, source_bytes, lines, entities, scope,
                )
            elif actual_value.type == "call_expression":
                self._extract_call_wrapper(
                    node, child, actual_value, name, source_bytes, lines, entities, scope,
                )
            elif actual_value.type == "function_expression":
                self._extract_arrow_function(
                    node, child, actual_value, name, source_bytes, lines, entities, scope,
                )

    def _extract_arrow_function(
        self, decl_node, declarator_node, arrow_node,
        name: str, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        scoped = self._scoped_name(name, scope)
        line_start = decl_node.start_point[0] + 1
        line_end = decl_node.end_point[0] + 1
        text = self._node_text(decl_node, source_bytes)

        body_node = self._find_child(arrow_node, "statement_block")
        calls = self._extract_calls(body_node or arrow_node, source_bytes)
        type_refs = self._extract_type_refs(decl_node, source_bytes)
        params = self._extract_params(arrow_node, source_bytes)
        decorators = self._extract_decorators(decl_node, source_bytes)

        entities.append(ASTEntity(
            entity_type="function",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            calls=calls,
            type_refs=type_refs,
            params=params,
            decorators=decorators,
        ))

    def _extract_call_wrapper(
        self, decl_node, declarator_node, call_node,
        name: str, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        callee = self._call_callee_name(call_node, source_bytes)
        bare_callee = callee.split(".")[-1] if callee else ""

        if bare_callee in _FUNCTION_WRAPPERS:
            entity_type = "function"
        elif bare_callee in _VARIABLE_WRAPPERS:
            entity_type = "variable"
        elif re.match(r'^with[A-Z]', name):
            # HOC pattern: const withAuth = (Component) => ...
            entity_type = "function"
        else:
            # Check if the call wraps an arrow function or function expression
            has_fn_arg = False
            args_node = self._find_child(call_node, "arguments")
            if args_node:
                for arg in args_node.children:
                    if arg.type in ("arrow_function", "function_expression"):
                        has_fn_arg = True
                        break
            if has_fn_arg:
                entity_type = "function"
            else:
                return

        scoped = self._scoped_name(name, scope)
        line_start = decl_node.start_point[0] + 1
        line_end = decl_node.end_point[0] + 1
        text = self._node_text(decl_node, source_bytes)

        body_node = call_node
        calls = self._extract_calls(body_node, source_bytes)
        type_refs = self._extract_type_refs(decl_node, source_bytes)
        params = self._extract_params_from_call_wrapper(call_node, source_bytes)
        decorators = self._extract_decorators(decl_node, source_bytes)

        entities.append(ASTEntity(
            entity_type=entity_type,
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            calls=calls,
            type_refs=type_refs,
            params=params,
            decorators=decorators,
        ))

    # ── Class declarations ──────────────────────────────────────────────

    def _extract_class(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        name = self._decl_name(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        inherits = self._extract_inherits(node, source_bytes)
        calls = self._extract_calls(node, source_bytes)
        type_refs = self._extract_type_refs(node, source_bytes)
        decorators = self._extract_decorators(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="class",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            calls=calls,
            inherits=inherits,
            type_refs=type_refs,
            decorators=decorators,
        ))

        # Walk class body for methods
        body = self._find_child(node, "class_body")
        if body:
            for child in body.children:
                if child.type in ("method_definition", "public_field_definition"):
                    self._extract_method(child, source_bytes, lines, entities, scope + [name])

    def _extract_method(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        name_node = self._find_child(node, "property_identifier")
        if not name_node:
            return
        name = self._node_text(name_node, source_bytes)

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        body_node = self._find_child(node, "statement_block")
        calls = self._extract_calls(body_node or node, source_bytes)
        type_refs = self._extract_type_refs(node, source_bytes)
        params = self._extract_params(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="function",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            calls=calls,
            type_refs=type_refs,
            params=params,
        ))

    # ── Interface declarations ──────────────────────────────────────────

    def _extract_interface(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        name = self._decl_name(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)
        inherits = self._extract_inherits(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="class",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            inherits=inherits,
        ))

    # ── Enum declarations ───────────────────────────────────────────────

    def _extract_enum(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        name = self._decl_name(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="class",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
        ))

    # ── Type alias declarations ─────────────────────────────────────────

    def _extract_type_alias(
        self, node, source_bytes: bytes, lines: List[str],
        entities: List[ASTEntity], scope: List[str],
    ) -> None:
        name = self._decl_name(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="variable",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
        ))

    # ── Call extraction (call_expression + JSX) ─────────────────────────

    def _extract_calls(self, node, source_bytes: bytes) -> List[str]:
        if node is None:
            return []
        calls: List[str] = []
        seen: set = set()
        self._walk_calls(node, source_bytes, calls, seen)
        return calls

    def _walk_calls(
        self, node, source_bytes: bytes, calls: List[str], seen: set,
    ) -> None:
        if node.type == "call_expression":
            name = self._call_callee_name(node, source_bytes)
            if name:
                bare = name.split(".")[-1] if "." in name else name
                is_builtin = bare in _COMBINED_BUILTINS or name in _COMBINED_BUILTINS
                is_common = bare in _COMBINED_COMMON
                # Special case: this.method() → emit bare method name
                if "." in name and name.split(".")[0] == "this":
                    bare_method = name.split(".", 1)[1]
                    if bare_method not in seen and bare_method not in _COMBINED_BUILTINS and bare_method not in _COMBINED_COMMON:
                        seen.add(bare_method)
                        calls.append(bare_method)
                elif not is_builtin and not is_common and name not in seen:
                    # For qualified calls, also filter if receiver is builtin
                    if "." in name:
                        receiver = name.split(".")[0]
                        if receiver in _COMBINED_BUILTINS:
                            pass  # skip
                        elif name not in seen:
                            seen.add(name)
                            calls.append(name)
                    else:
                        seen.add(name)
                        calls.append(name)

        elif node.type in ("jsx_element", "jsx_self_closing_element"):
            tag = self._jsx_tag_name(node, source_bytes)
            if tag and tag[0].isupper() and tag not in seen:
                if tag not in _COMBINED_BUILTINS and tag not in _COMBINED_TYPE_BUILTINS:
                    seen.add(tag)
                    calls.append(tag)

        for child in node.children:
            self._walk_calls(child, source_bytes, calls, seen)

    def _call_callee_name(self, call_node, source_bytes: bytes) -> Optional[str]:
        func = None
        for child in call_node.children:
            if child.type in ("arguments", "type_arguments"):
                break
            func = child
        if func is None:
            return None

        if func.type == "identifier":
            return self._node_text(func, source_bytes)
        elif func.type == "member_expression":
            obj_node = None
            prop_node = None
            for child in func.children:
                if child.type == "identifier" or child.type == "this":
                    if obj_node is None:
                        obj_node = child
                elif child.type == "member_expression":
                    # Chained: a.b.c() → use b as the qualifier
                    if obj_node is None:
                        for mc in child.children:
                            if mc.type == "property_identifier":
                                obj_node = mc
                elif child.type == "property_identifier":
                    prop_node = child
            if obj_node and prop_node:
                obj = self._node_text(obj_node, source_bytes)
                prop = self._node_text(prop_node, source_bytes)
                return f"{obj}.{prop}"
            elif prop_node:
                return self._node_text(prop_node, source_bytes)
        return None

    def _jsx_tag_name(self, node, source_bytes: bytes) -> Optional[str]:
        for child in node.children:
            if child.type in ("jsx_opening_element", "jsx_self_closing_element"):
                # The first identifier child is the tag name
                for sub in child.children:
                    if sub.type == "identifier":
                        return self._node_text(sub, source_bytes)
                    elif sub.type == "member_expression":
                        return self._node_text(sub, source_bytes)
                return None
            # For self-closing at top level
            if child.type == "identifier":
                return self._node_text(child, source_bytes)
        return None

    # ── Type reference extraction ───────────────────────────────────────

    def _extract_type_refs(self, node, source_bytes: bytes) -> List[str]:
        refs: List[str] = []
        seen: set = set()
        self._walk_type_refs(node, source_bytes, refs, seen)
        return refs

    def _walk_type_refs(
        self, node, source_bytes: bytes, refs: List[str], seen: set,
    ) -> None:
        if node.type == "type_identifier":
            name = self._node_text(node, source_bytes)
            if name not in seen and name not in _COMBINED_TYPE_BUILTINS:
                seen.add(name)
                refs.append(name)

        for child in node.children:
            self._walk_type_refs(child, source_bytes, refs, seen)

    # ── Parameter extraction ────────────────────────────────────────────

    def _extract_params(self, node, source_bytes: bytes) -> List[str]:
        params_node = self._find_child(node, "formal_parameters")
        if not params_node:
            return []
        return self._collect_param_names(params_node, source_bytes)

    def _extract_params_from_call_wrapper(
        self, call_node, source_bytes: bytes,
    ) -> List[str]:
        args_node = self._find_child(call_node, "arguments")
        if not args_node:
            return []
        for child in args_node.children:
            if child.type in ("arrow_function", "function_expression"):
                fp = self._find_child(child, "formal_parameters")
                if fp:
                    return self._collect_param_names(fp, source_bytes)
        return []

    def _collect_param_names(self, params_node, source_bytes: bytes) -> List[str]:
        names: List[str] = []
        for child in params_node.children:
            if child.type == "required_parameter" or child.type == "optional_parameter":
                # Could be: identifier, or object_pattern (destructured)
                for sub in child.children:
                    if sub.type == "identifier":
                        names.append(self._node_text(sub, source_bytes))
                    elif sub.type == "object_pattern":
                        self._collect_destructured_names(sub, source_bytes, names)
                    elif sub.type == "array_pattern":
                        self._collect_destructured_names(sub, source_bytes, names)
            elif child.type == "identifier":
                names.append(self._node_text(child, source_bytes))
            elif child.type == "object_pattern":
                self._collect_destructured_names(child, source_bytes, names)
            elif child.type == "rest_pattern":
                for sub in child.children:
                    if sub.type == "identifier":
                        names.append(self._node_text(sub, source_bytes))
        return names

    def _collect_destructured_names(
        self, node, source_bytes: bytes, names: List[str],
    ) -> None:
        for child in node.children:
            if child.type == "shorthand_property_identifier_pattern":
                names.append(self._node_text(child, source_bytes))
            elif child.type == "pair_pattern":
                # { key: alias } - collect the alias (value side)
                value_child = None
                for sub in child.children:
                    if sub.type == "identifier":
                        value_child = sub
                if value_child:
                    names.append(self._node_text(value_child, source_bytes))
            elif child.type == "identifier":
                names.append(self._node_text(child, source_bytes))
            elif child.type == "rest_pattern":
                for sub in child.children:
                    if sub.type == "identifier":
                        names.append(self._node_text(sub, source_bytes))
            elif child.type == "object_pattern":
                self._collect_destructured_names(child, source_bytes, names)
            elif child.type == "array_pattern":
                self._collect_destructured_names(child, source_bytes, names)

    # ── Decorator extraction ────────────────────────────────────────────

    def _extract_decorators(self, node, source_bytes: bytes) -> List[str]:
        decorators: List[str] = []
        for child in node.children:
            if child.type == "decorator":
                for sub in child.children:
                    if sub.type == "identifier":
                        decorators.append(self._node_text(sub, source_bytes))
                    elif sub.type == "call_expression":
                        callee = self._call_callee_name(sub, source_bytes)
                        if callee:
                            decorators.append(callee)
                    elif sub.type == "member_expression":
                        decorators.append(self._node_text(sub, source_bytes))
        return decorators

    # ── Inheritance extraction ──────────────────────────────────────────

    def _extract_inherits(self, node, source_bytes: bytes) -> List[str]:
        bases: List[str] = []
        for child in node.children:
            if child.type == "class_heritage":
                for sub in child.children:
                    if sub.type == "extends_clause":
                        for ext_child in sub.children:
                            if ext_child.type == "identifier":
                                bases.append(self._node_text(ext_child, source_bytes))
                            elif ext_child.type == "member_expression":
                                # e.g. React.Component
                                prop = None
                                for mc in ext_child.children:
                                    if mc.type == "property_identifier":
                                        prop = mc
                                if prop:
                                    bases.append(self._node_text(prop, source_bytes))
            # interface extends
            if child.type == "extends_type_clause":
                for sub in child.children:
                    if sub.type == "type_identifier":
                        bases.append(self._node_text(sub, source_bytes))
        return bases

    # ── React post-processing ───────────────────────────────────────────

    _CUSTOM_HOOK_PATTERN = re.compile(r'^use[A-Z]')

    def _detect_custom_hooks(self, entities: List[ASTEntity]) -> List[ASTEntity]:
        for entity in entities:
            if entity.entity_type == "function":
                bare = entity.name.split(".")[-1]
                if self._CUSTOM_HOOK_PATTERN.match(bare):
                    if "hook" not in entity.decorators:
                        entity.decorators.append("hook")
        return entities

    _RETURNS_JSX = re.compile(r'return\s*\(?.*?<[A-Z]', re.DOTALL)

    def _classify_components(
        self, entities: List[ASTEntity], source: str,
    ) -> List[ASTEntity]:
        lines = source.split("\n")
        for entity in entities:
            bare = entity.name.split(".")[-1]
            if entity.entity_type == "class":
                if any(b in ("Component", "PureComponent") for b in entity.inherits):
                    if "component" not in entity.decorators:
                        entity.decorators.append("component")
                continue
            if entity.entity_type != "function":
                continue
            if re.match(r'^with[A-Z]', bare):
                if "hoc" not in entity.decorators:
                    entity.decorators.append("hoc")
                continue
            if bare[0:1].isupper():
                body = "\n".join(lines[entity.line_start - 1 : entity.line_end])
                if self._RETURNS_JSX.search(body):
                    if "component" not in entity.decorators:
                        entity.decorators.append("component")
        return entities

    _PROPS_TYPE = re.compile(r'(?:props|{[^}]*})\s*:\s*([A-Z][A-Za-z0-9_]*)')
    _FC_GENERIC = re.compile(r'(?:FC|FunctionComponent)\s*<\s*([A-Z][A-Za-z0-9_]*)\s*>')

    def _link_props(
        self, entities: List[ASTEntity], source: str,
    ) -> List[ASTEntity]:
        lines = source.split("\n")
        for entity in entities:
            if "component" not in entity.decorators:
                continue
            sig_line = lines[entity.line_start - 1] if entity.line_start <= len(lines) else ""
            m = self._FC_GENERIC.search(sig_line)
            if m:
                props_type = m.group(1)
                if props_type not in entity.type_refs:
                    entity.type_refs.append(props_type)
                continue
            m = self._PROPS_TYPE.search(sig_line)
            if m:
                props_type = m.group(1)
                if props_type not in entity.type_refs:
                    entity.type_refs.append(props_type)
        return entities

    # ── Tree-sitter helpers ─────────────────────────────────────────────

    @staticmethod
    def _node_text(node, source_bytes: bytes) -> str:
        return source_bytes[node.start_byte:node.end_byte].decode("utf-8")

    @staticmethod
    def _find_child(node, child_type: str):
        for child in node.children:
            if child.type == child_type:
                return child
        return None

    @staticmethod
    def _decl_name(node, source_bytes: bytes) -> Optional[str]:
        for child in node.children:
            if child.type in ("identifier", "type_identifier"):
                return source_bytes[child.start_byte:child.end_byte].decode("utf-8")
        return None

    @staticmethod
    def _scoped_name(name: str, scope: List[str]) -> str:
        if scope:
            return ".".join(scope) + "." + name
        return name

    @staticmethod
    def _declarator_value(declarator_node):
        """Get the value (right-hand side) of a variable_declarator."""
        saw_eq = False
        for child in declarator_node.children:
            if saw_eq:
                return child
            if child.type == "=" or (hasattr(child, 'text') and child.type == "="):
                saw_eq = True
        # Fallback: last child after identifier and optional type
        children = [c for c in declarator_node.children
                    if c.type not in ("identifier", "type_annotation", ":")]
        return children[-1] if children else None
