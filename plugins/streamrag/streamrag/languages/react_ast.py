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
    """Generate a short SHA-256 hash for signature/structure identity.

    Args:
        text: The input string to hash.
        length: Number of hex digits to return (default 12).

    Returns:
        Truncated hex digest string.
    """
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
    """Create a tree-sitter Parser configured for TSX.

    Returns:
        A tree_sitter.Parser instance configured with the TSX language grammar,
        capable of parsing TypeScript with JSX syntax.
    """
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
        """Return language identifier.

        Returns:
            "react"
        """
        return "react"

    @property
    def supported_extensions(self) -> List[str]:
        """Return supported file extensions.

        Returns:
            List containing .tsx and .jsx
        """
        return [".tsx", ".jsx"]

    def can_handle(self, file_path: str) -> bool:
        """Check if this extractor can handle the given file path.

        Args:
            file_path: Path to the source file.

        Returns:
            True if the file has a .tsx or .jsx extension.
        """
        return any(file_path.endswith(ext) for ext in self.supported_extensions)

    def __init__(self) -> None:
        """Initialize the React AST extractor with a TSX parser.

        Sets up a thread-safe tree-sitter parser configured for TSX/JSX syntax.
        """
        self._parser = _create_tsx_parser()
        self._parser_lock = threading.Lock()

    # ── Public API ──────────────────────────────────────────────────────

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract code entities from React/TypeScript source using tree-sitter AST.

        Performs a multi-pass extraction:
        1. ES6 import statements
        2. CommonJS require() calls
        3. Functions, classes, interfaces, enums, type aliases
        4. Post-processing for React-specific patterns (hooks, components, props)

        Args:
            source: TypeScript/TSX source code string.
            file_path: Optional file path for context (currently unused).

        Returns:
            List of ASTEntity objects representing all extracted code entities.
        """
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
        """Collect ES6 import statements from the AST root.

        Walks top-level import_statement nodes and creates an ASTEntity for each
        imported name, tracking both the local name and original exported name.

        Args:
            root: Tree-sitter root node of the parsed AST.
            source_bytes: UTF-8 encoded source for extracting node text.
            entities: Output list to append import entities to.
        """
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
        """Extract the module path from an import statement node.

        Args:
            node: Tree-sitter import_statement node.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            Module path string with quotes stripped (e.g., "react" from 'react').
        """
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
        """Collect import names from an import_clause node.

        Handles default imports, named imports, and namespace imports
        (e.g., import Foo, { Bar } from 'module' or import * as Baz from 'module').

        Args:
            node: Tree-sitter import_clause node.
            source_bytes: UTF-8 encoded source for extracting node text.
            results: Output list of (local_name, original_name) tuples.
        """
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
        """Collect named imports from a named_imports node.

        Handles both simple and aliased forms:
        - { Foo } → (Foo, Foo)
        - { Foo as Bar } → (Bar, Foo)

        Args:
            node: Tree-sitter named_imports node.
            source_bytes: UTF-8 encoded source for extracting node text.
            results: Output list of (local_name, original_name) tuples.
        """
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
        """Handle CommonJS require() patterns for import detection.

        Detects CommonJS module imports:
        - Simple require: `const X = require('module')`
        - Destructured require: `const {a, b} = require('module')`
        - Nested destructuring: `const {x: {y}} = require('module')`

        Extracts imported names and creates ASTEntity imports for the graph.

        Algorithm:
        1. Find all variable_declarator nodes with require call_expression
        2. Extract module name from require('...')
        3. Collect names from declarator (handles destructuring via _collect_destructured_names)
        4. Create import entities for each (module, name) pair

        Mutates entities list in-place by appending discovered imports.

        Args:
            root: tree-sitter root node
            source_bytes: source code as bytes
            entities: List to append import entities to (mutated in-place)

        Returns:
            None (mutates entities list)
        """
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
        """Recursively walk the AST extracting declarations.

        Dispatches to specialized extractors based on node type:
        - Functions, classes, interfaces, enums, type aliases
        - Variable declarations (for arrow functions and React wrappers)
        - Export statements (unwrapped and recursed)

        Args:
            node: Current tree-sitter node to walk.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path (e.g., ["OuterClass", "innerMethod"]).
        """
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
        """Extract a function declaration and recurse into its body.

        Handles regular function declarations and generator functions.
        Extracts calls, type references, parameters, and decorators.
        Recursively processes nested declarations within the function body.

        Args:
            node: Tree-sitter function_declaration or generator_function_declaration node.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract variable declarations that represent functions or React components.

        Handles:
        - Arrow functions: const foo = () => {}
        - Function expressions: const foo = function() {}
        - React wrappers: const Foo = memo(...), const Bar = forwardRef(...)
        - Type assertions: const foo = (() => {}) as SomeType
        - Satisfies expressions: const foo = (() => {}) satisfies SomeType

        Args:
            node: Tree-sitter lexical_declaration or variable_declaration node.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract an arrow function or function expression assigned to a variable.

        Creates a function entity with extracted calls, type references, and parameters.
        Does not recurse into the function body for nested declarations (arrow functions
        are typically leaf nodes in the declaration tree).

        Args:
            decl_node: Parent variable declaration node (for full text and line range).
            declarator_node: Variable declarator node containing name and value.
            arrow_node: The arrow_function or function_expression node.
            name: Extracted variable name.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract React wrapper patterns like memo(), forwardRef(), createContext().

        Determines entity type based on the wrapper function:
        - memo, forwardRef → function
        - lazy, createContext → variable
        - withXxx pattern (HOC) → function
        - Other calls wrapping arrow functions → function

        Args:
            decl_node: Parent variable declaration node (for full text and line range).
            declarator_node: Variable declarator node containing name and value.
            call_node: The call_expression node wrapping the function.
            name: Extracted variable name.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract a class declaration and its methods.

        Handles both regular and abstract class declarations. Extracts inheritance,
        calls within the class body, type references, and decorators. Recursively
        processes method definitions within the class.

        Args:
            node: Tree-sitter class_declaration or abstract_class_declaration node.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract a class method or public field definition.

        Creates a function entity scoped under the containing class. Extracts
        calls, type references, and parameters from the method body.

        Args:
            node: Tree-sitter method_definition or public_field_definition node.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path (should include the class name).
        """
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
        """Extract a TypeScript interface declaration.

        Creates a class entity (interfaces are treated as class-like for dependency
        analysis). Extracts inheritance via extends clauses.

        Args:
            node: Tree-sitter interface_declaration node.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract a TypeScript enum declaration.

        Creates a class entity (enums are treated as class-like for dependency
        analysis). Does not extract individual enum members.

        Args:
            node: Tree-sitter enum_declaration node.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract a TypeScript type alias declaration.

        Creates a variable entity (type aliases are treated as variable-like for
        dependency analysis). Does not extract type references within the alias.

        Args:
            node: Tree-sitter type_alias_declaration node.
            source_bytes: UTF-8 encoded source for extracting node text.
            lines: Source code split by newlines (for post-processing).
            entities: Output list to append extracted entities to.
            scope: Current scope path for creating scoped names.
        """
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
        """Extract all function/component calls from a node subtree.

        Finds both regular function calls (call_expression) and JSX component
        references (jsx_element, jsx_self_closing_element). Filters out builtins,
        common methods, and type builtins.

        Args:
            node: Tree-sitter node to walk for calls.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            List of unique call names (deduplicated via internal seen set).
        """
        if node is None:
            return []
        calls: List[str] = []
        seen: set = set()
        self._walk_calls(node, source_bytes, calls, seen)
        return calls

    # IPC/event dispatch function names whose first string argument should be a call target
    _IPC_CALLEES = frozenset({"invoke", "emit", "dispatch", "listen", "on", "once"})

    # Event handler registration functions whose handler argument should be a call target
    _HANDLER_CALLEES = frozenset({"addEventListener", "removeEventListener"})

    def _walk_calls(
        self, node, source_bytes: bytes, calls: List[str], seen: set,
    ) -> None:
        """Recursively walk AST to collect function calls and JSX component usage.

        Collects two types of calls:
        1. Regular function calls: `foo()`, `obj.method()`
        2. JSX components: `<Button />` (only capitalized names per React conventions)

        Special handling:
        - this.method() extraction: Extracts "method" from member expressions
        - JSX filtering: Only includes capitalized component names (React components)
        - IPC string literal extraction: invoke("cmd") → adds "cmd" as call target
        - Event handler extraction: addEventListener("click", handler) → adds handler
        - Deduplication: Uses seen set to avoid duplicate entries
        - Receiver filtering: Excludes "this" and "super" prefixes

        Mutates calls list in-place by appending discovered call/component names.

        Args:
            node: tree-sitter node to walk from
            source_bytes: source code as bytes
            calls: List to append call names to (mutated in-place)
            seen: Set of already-seen calls for deduplication

        Returns:
            None (mutates calls and seen)
        """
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

                # IPC string literal extraction: invoke("cmd_name") → add "cmd_name"
                if bare in self._IPC_CALLEES:
                    self._extract_ipc_string_target(node, source_bytes, calls, seen)

                # Event handler extraction: addEventListener("click", handler) → add handler
                if bare in self._HANDLER_CALLEES:
                    self._extract_handler_target(node, source_bytes, calls, seen)

        elif node.type in ("jsx_element", "jsx_self_closing_element"):
            tag = self._jsx_tag_name(node, source_bytes)
            if tag and tag[0].isupper() and tag not in seen:
                if tag not in _COMBINED_BUILTINS and tag not in _COMBINED_TYPE_BUILTINS:
                    seen.add(tag)
                    calls.append(tag)

        for child in node.children:
            self._walk_calls(child, source_bytes, calls, seen)

    def _extract_ipc_string_target(
        self, call_node, source_bytes: bytes, calls: List[str], seen: set,
    ) -> None:
        """Extract the first string argument from an IPC call as a call target.

        For invoke("start_recording"), extracts "start_recording" as a call reference
        to enable cross-language edge creation (TS → Rust command).
        """
        args_node = self._find_child(call_node, "arguments")
        if not args_node:
            return
        for arg in args_node.children:
            if arg.type == "string":
                raw = self._node_text(arg, source_bytes).strip("'\"")
                # Only add valid identifiers (not paths, URLs, etc.)
                if raw and re.match(r'^[A-Za-z_]\w*$', raw) and raw not in seen:
                    seen.add(raw)
                    calls.append(raw)
                return  # Only first string argument

    def _extract_handler_target(
        self, call_node, source_bytes: bytes, calls: List[str], seen: set,
    ) -> None:
        """Extract the handler function from addEventListener/on calls.

        For addEventListener("click", handleClick), extracts "handleClick" as a call.
        For addEventListener("keydown", (e) => { ... }), extracts calls inside the arrow.
        """
        args_node = self._find_child(call_node, "arguments")
        if not args_node:
            return
        arg_children = [c for c in args_node.children if c.type not in (",", "(", ")")]
        if len(arg_children) >= 2:
            handler_arg = arg_children[1]
            if handler_arg.type == "identifier":
                name = self._node_text(handler_arg, source_bytes)
                if name not in seen and name not in _COMBINED_BUILTINS:
                    seen.add(name)
                    calls.append(name)

    def _call_callee_name(self, call_node, source_bytes: bytes) -> Optional[str]:
        """Extract the callee name from a call_expression node.

        Handles:
        - Simple calls: foo() → "foo"
        - Member expressions: obj.method() → "obj.method"
        - Chained calls: a.b.c() → uses intermediate qualifier
        - this.method() → "this.method"

        Args:
            call_node: Tree-sitter call_expression node.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            Callee name string, or None if not extractable.
        """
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
        """Extract the tag name from a JSX element node.

        Handles both regular JSX elements (<Foo>...</Foo>) and self-closing
        elements (<Bar />). Also handles member expressions (e.g., <Foo.Bar />).

        Args:
            node: Tree-sitter jsx_element or jsx_self_closing_element node.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            JSX tag name string, or None if not extractable.
        """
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
        """Extract all type references from a node subtree.

        Walks type_identifier nodes and filters out built-in TypeScript and
        React type names (e.g., String, Number, FC, ComponentProps).

        Args:
            node: Tree-sitter node to walk for type references.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            List of unique type reference names (deduplicated via internal seen set).
        """
        refs: List[str] = []
        seen: set = set()
        self._walk_type_refs(node, source_bytes, refs, seen)
        return refs

    def _walk_type_refs(
        self, node, source_bytes: bytes, refs: List[str], seen: set,
    ) -> None:
        """Recursively walk AST nodes to collect type identifier references.

        Filters out built-in TypeScript and React types to focus on user-defined
        types and interfaces.

        Args:
            node: Current tree-sitter node.
            source_bytes: UTF-8 encoded source for extracting node text.
            refs: Output list to append type reference names to.
            seen: Set for deduplication across the walk.
        """
        if node.type == "type_identifier":
            name = self._node_text(node, source_bytes)
            if name not in seen and name not in _COMBINED_TYPE_BUILTINS:
                seen.add(name)
                refs.append(name)

        for child in node.children:
            self._walk_type_refs(child, source_bytes, refs, seen)

    # ── Parameter extraction ────────────────────────────────────────────

    def _extract_params(self, node, source_bytes: bytes) -> List[str]:
        """Extract parameter names from a function or method node.

        Finds the formal_parameters child and collects all parameter names,
        including destructured parameters.

        Args:
            node: Tree-sitter function, method, or arrow function node.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            List of parameter names (includes destructured names).
        """
        params_node = self._find_child(node, "formal_parameters")
        if not params_node:
            return []
        return self._collect_param_names(params_node, source_bytes)

    def _extract_params_from_call_wrapper(
        self, call_node, source_bytes: bytes,
    ) -> List[str]:
        """Extract parameters from the first arrow/function argument in a call wrapper.

        Used for React wrapper patterns like memo(() => {...}) to extract the
        parameters of the wrapped function.

        Args:
            call_node: Tree-sitter call_expression node wrapping a function.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            List of parameter names from the wrapped function, or empty list.
        """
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
        """Collect parameter names from formal_parameters node, flattening destructured patterns.

        Handles complex parameter patterns:
        - Simple: `(x, y)` -> ["x", "y"]
        - Destructured object: `({a, b})` -> ["a", "b"]
        - Aliased destructured: `({a: x, b: y})` -> ["x", "y"]
        - Rest parameters: `(...rest)` -> ["rest"]
        - Optional parameters: `(x?)` -> ["x"]
        - Nested destructuring: `({a: {b}})` -> ["b"]

        Critical for extracting parameter names from TypeScript/React function signatures
        with destructured props.

        Args:
            params_node: tree-sitter formal_parameters node
            source_bytes: source code as bytes

        Returns:
            List of all parameter names (flattened from destructured patterns)
        """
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
        """Recursively collect names from destructured patterns (object/array destructuring).

        Handles nested patterns:
        - Object pattern: `{a, b}` -> appends "a", "b" to names
        - Aliased pattern: `{a: x}` -> appends "x" to names (shorthand key name)
        - Array pattern: `[a, b]` -> appends "a", "b" to names
        - Rest pattern: `{...rest}` -> appends "rest" to names
        - Nested patterns: `{a: {b}}` -> recursively processes inner pattern

        Mutates the names list in-place by appending discovered names.

        Args:
            node: tree-sitter object_pattern or array_pattern node
            source_bytes: source code as bytes
            names: List to append discovered names to (mutated in-place)

        Returns:
            None (mutates names list)
        """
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
        """Extract TypeScript decorator names from a declaration node.

        Handles:
        - Simple decorators: @foo → ["foo"]
        - Call decorators: @bar(args) → ["bar"]
        - Member decorators: @baz.qux → ["baz.qux"]

        Args:
            node: Tree-sitter declaration node (function, class, etc.).
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            List of decorator names.
        """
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
        """Extract base class and interface names from a class or interface node.

        Handles:
        - Class extends: class Foo extends Bar → ["Bar"]
        - Member expressions: class Foo extends React.Component → ["Component"]
        - Interface extends: interface Foo extends Bar → ["Bar"]

        Args:
            node: Tree-sitter class_declaration or interface_declaration node.
            source_bytes: UTF-8 encoded source for extracting node text.

        Returns:
            List of base class/interface names.
        """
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
        """Detect and mark custom React hooks with a 'hook' decorator.

        Custom hooks follow the naming pattern useXxx (starting with 'use' followed
        by an uppercase letter). This decorator helps with dependency analysis.

        Args:
            entities: List of extracted entities to scan.

        Returns:
            The same list with 'hook' decorator added to detected custom hooks.
        """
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
        """Detect and classify React components and higher-order components (HOCs).

        Classification rules:
        - Classes extending Component/PureComponent → 'component' decorator
        - Functions starting with 'with' + uppercase → 'hoc' decorator
        - Capitalized functions returning JSX → 'component' decorator

        Args:
            entities: List of extracted entities to classify.
            source: Full source code for inspecting function bodies.

        Returns:
            The same list with decorators added to detected components/HOCs.
        """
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
        """Link React components to their props type interfaces.

        Detects props types from two patterns:
        - FC<PropsType> or FunctionComponent<PropsType>
        - (props: PropsType) or ({ foo, bar }: PropsType)

        Adds the props type to the component's type_refs for dependency tracking.

        Args:
            entities: List of extracted entities (must be post-classified).
            source: Full source code for inspecting signature lines.

        Returns:
            The same list with props type refs added to components.
        """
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
        """Extract the source text for a tree-sitter node.

        Args:
            node: Tree-sitter node.
            source_bytes: UTF-8 encoded source code.

        Returns:
            Decoded text string corresponding to the node's byte range.
        """
        return source_bytes[node.start_byte:node.end_byte].decode("utf-8")

    @staticmethod
    def _find_child(node, child_type: str):
        """Find the first child node with the specified type.

        Args:
            node: Parent tree-sitter node.
            child_type: Node type string to search for.

        Returns:
            First matching child node, or None if not found.
        """
        for child in node.children:
            if child.type == child_type:
                return child
        return None

    @staticmethod
    def _decl_name(node, source_bytes: bytes) -> Optional[str]:
        """Extract the name from a declaration node.

        Args:
            node: Tree-sitter declaration node (function, class, interface, etc.).
            source_bytes: UTF-8 encoded source code.

        Returns:
            Declaration name string, or None if not found.
        """
        for child in node.children:
            if child.type in ("identifier", "type_identifier"):
                return source_bytes[child.start_byte:child.end_byte].decode("utf-8")
        return None

    @staticmethod
    def _scoped_name(name: str, scope: List[str]) -> str:
        """Create a scoped name by joining scope path and base name.

        Args:
            name: Base name of the entity.
            scope: List of parent scope names (e.g., ["OuterClass", "innerMethod"]).

        Returns:
            Scoped name string (e.g., "OuterClass.innerMethod.name") or just name if
            scope is empty.
        """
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
