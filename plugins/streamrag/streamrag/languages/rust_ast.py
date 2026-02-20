"""Rust AST extractor using tree-sitter for full Rust parsing.

Provides accurate extraction by walking the real AST instead of regex
matching. Falls back to the regex-based RustExtractor when tree-sitter
is not installed (see registry.py).
"""

import hashlib
import re
import threading
from typing import FrozenSet, List, Optional, Tuple

from streamrag.languages.base import LanguageExtractor
from streamrag.languages.builtins import RUST_BUILTINS, RUST_COMMON_METHODS
from streamrag.models import ASTEntity


def _sha256_short(text: str, length: int = 12) -> str:
    """Generate a short SHA256 hash for entity identification.

    Args:
        text: The input text to hash (typically source code).
        length: Number of hex characters to return from the hash (default: 12).

    Returns:
        The first `length` characters of the SHA256 hex digest.
    """
    return hashlib.sha256(text.encode()).hexdigest()[:length]


# ── Availability check ──────────────────────────────────────────────────

def _is_available() -> bool:
    """Return True if tree-sitter and the Rust grammar are importable."""
    try:
        import tree_sitter  # noqa: F401
        import tree_sitter_rust  # noqa: F401
        return True
    except ImportError:
        return False


def _create_rust_parser():
    """Create a tree-sitter Parser configured for Rust."""
    import tree_sitter as ts
    import tree_sitter_rust as ts_rust

    language = ts.Language(ts_rust.language())
    parser = ts.Parser(language)
    return parser


# ── Builtin filter sets ─────────────────────────────────────────────────

_COMBINED_BUILTINS: FrozenSet[str] = RUST_BUILTINS
_COMBINED_COMMON: FrozenSet[str] = RUST_COMMON_METHODS

# Rust emit methods whose first string argument is an IPC event name
_RUST_EMIT_METHODS = {"emit", "emit_all", "emit_to"}

# Rust type builtins that should be filtered from type_refs
_TYPE_BUILTINS: FrozenSet[str] = frozenset({
    # Primitives
    "bool", "char", "str", "i8", "i16", "i32", "i64", "i128", "isize",
    "u8", "u16", "u32", "u64", "u128", "usize", "f32", "f64",
    # Prelude types
    "Box", "Vec", "String", "Option", "Result",
    "Some", "None", "Ok", "Err",
    "Clone", "Copy", "Send", "Sync", "Sized", "Unpin",
    "Drop", "Default", "Debug", "Display",
    "Fn", "FnMut", "FnOnce",
    "Iterator", "IntoIterator", "ExactSizeIterator",
    "From", "Into", "TryFrom", "TryInto",
    "AsRef", "AsMut", "Borrow", "BorrowMut",
    "Eq", "PartialEq", "Ord", "PartialOrd", "Hash",
    "Add", "Sub", "Mul", "Div", "Rem", "Neg", "Not",
    "Deref", "DerefMut", "Index", "IndexMut",
    "Read", "Write", "Seek", "BufRead",
    "ToOwned", "ToString",
    # Std containers
    "HashMap", "HashSet", "BTreeMap", "BTreeSet", "VecDeque", "LinkedList",
    # Concurrency
    "Arc", "Rc", "Mutex", "RwLock", "Cell", "RefCell",
    "Pin", "Waker", "Future", "Poll",
    # Path
    "Path", "PathBuf", "OsStr", "OsString",
    # Misc
    "Cow", "PhantomData",
    # Common generic params
    "T", "K", "V", "U", "E", "S", "R",
    # Self
    "Self",
})


# ── Main extractor ──────────────────────────────────────────────────────

class RustASTExtractor(LanguageExtractor):
    """Extract code entities from Rust source using tree-sitter AST."""

    @property
    def language_id(self) -> str:
        """Return language identifier.

        Returns:
            "rust"
        """
        return "rust"

    @property
    def supported_extensions(self) -> List[str]:
        """Return supported file extensions.

        Returns:
            List containing .rs
        """
        return [".rs"]

    def can_handle(self, file_path: str) -> bool:
        """Check if file has .rs extension.

        Args:
            file_path: Path to file

        Returns:
            True if file has .rs extension
        """
        return file_path.endswith(".rs")

    def __init__(self) -> None:
        """Initialize Rust AST extractor with tree-sitter parser."""
        self._parser = _create_rust_parser()
        self._parser_lock = threading.Lock()

    # ── Public API ──────────────────────────────────────────────────────

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract entities from Rust source using tree-sitter AST.

        Args:
            source: Rust source code
            file_path: Optional file path

        Returns:
            List of ASTEntity with functions, structs, enums, traits, etc.
        """
        if not source or not source.strip():
            return []

        source_bytes = source.encode("utf-8")
        with self._parser_lock:
            tree = self._parser.parse(source_bytes)
        root = tree.root_node

        entities: List[ASTEntity] = []

        # Pass 1: imports (use declarations)
        self._collect_imports(root, source_bytes, entities)

        # Pass 2: declarations
        self._walk(root, source_bytes, entities, scope=[], pending_attrs=[])

        return entities

    # ── Pass 1: Import collection ───────────────────────────────────────

    def _collect_imports(
        self, root, source_bytes: bytes, entities: List[ASTEntity],
    ) -> None:
        """Collect all use declarations from the root AST node.

        Walks the root node's children looking for use_declaration nodes,
        parses them into (module_path, imported_name) pairs, and creates
        import entities for the graph.

        Args:
            root: The root tree-sitter AST node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append extracted import entities to.
        """
        for node in root.children:
            if node.type != "use_declaration":
                continue

            line_start = node.start_point[0] + 1
            line_end = node.end_point[0] + 1
            text = self._node_text(node, source_bytes)
            sig_hash = _sha256_short(f"import:{text}")
            struct_hash = _sha256_short("other:import")

            pairs = self._parse_use_declaration(node, source_bytes)
            for module, name in pairs:
                entities.append(ASTEntity(
                    entity_type="import",
                    name=name,
                    line_start=line_start,
                    line_end=line_end,
                    signature_hash=sig_hash,
                    structure_hash=struct_hash,
                    imports=[(module, name)],
                ))

    def _parse_use_declaration(
        self, node, source_bytes: bytes,
    ) -> List[Tuple[str, str]]:
        """Parse a Rust `use` declaration into module/name pairs.

        Handles multiple Rust import patterns:
        - Simple use: `use std::collections::HashMap;`
        - Scoped use: `use std::collections::{HashMap, HashSet};`
        - Wildcard use: `use std::collections::*;`
        - Aliased use: `use std::collections::HashMap as Map;`

        Args:
            node: tree-sitter use_declaration node
            source_bytes: source code as bytes

        Returns:
            List of (module_path, imported_name) tuples, e.g.:
            [("std.collections", "HashMap"), ("std.collections", "HashSet")]
        """
        results: List[Tuple[str, str]] = []
        for child in node.children:
            if child.type == "scoped_identifier":
                # use std::collections::HashMap;
                path, name = self._split_scoped_identifier(child, source_bytes)
                if name:
                    results.append((path, name))
            elif child.type == "scoped_use_list":
                # use crate::module::{Foo, Bar as Baz};
                self._parse_scoped_use_list(child, source_bytes, results)
            elif child.type == "use_wildcard":
                # use module::*;
                path = self._use_wildcard_path(child, source_bytes)
                results.append((path, "*"))
            elif child.type == "use_as_clause":
                # use crate::Foo as Bar;
                orig, alias = self._parse_use_as_clause(child, source_bytes)
                if alias:
                    results.append((orig, alias))
            elif child.type == "use_list":
                # use {Foo, Bar};
                self._parse_use_list(child, source_bytes, "", results)
            elif child.type == "identifier":
                # use something;
                name = self._node_text(child, source_bytes)
                results.append(("", name))
        return results

    def _split_scoped_identifier(
        self, node, source_bytes: bytes,
    ) -> Tuple[str, str]:
        """Split a scoped_identifier into (path, name)."""
        full = self._node_text(node, source_bytes)
        parts = full.split("::")
        if len(parts) >= 2:
            return "::".join(parts[:-1]), parts[-1]
        return "", full

    def _parse_scoped_use_list(
        self, node, source_bytes: bytes, results: List[Tuple[str, str]],
    ) -> None:
        """Parse scoped_use_list: path::{items}.

        Handles Rust imports like `use crate::module::{Foo, Bar as Baz};`.
        Extracts the base path and delegates to _parse_use_list for the items.

        Args:
            node: The scoped_use_list tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            results: List to append (module_path, name) tuples to.
        """
        path = ""
        use_list = None
        for child in node.children:
            if child.type in ("scoped_identifier", "identifier", "crate"):
                path = self._node_text(child, source_bytes)
            elif child.type == "use_list":
                use_list = child
        if use_list:
            self._parse_use_list(use_list, source_bytes, path, results)

    def _parse_use_list(
        self, node, source_bytes: bytes, path: str,
        results: List[Tuple[str, str]],
    ) -> None:
        """Parse a use_list: {A, B as C, D}.

        Handles the items inside curly braces in Rust use statements.
        Supports identifiers, use_as_clause (aliasing), scoped_identifier,
        self, and wildcards.

        Args:
            node: The use_list tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            path: The base module path for these imports.
            results: List to append (module_path, name) tuples to.
        """
        for child in node.children:
            if child.type == "identifier":
                name = self._node_text(child, source_bytes)
                results.append((path, name))
            elif child.type == "use_as_clause":
                orig, alias = self._parse_use_as_clause(child, source_bytes)
                if alias:
                    results.append((path, alias))
            elif child.type == "scoped_identifier":
                # Nested: use module::{sub::Thing}
                full = self._node_text(child, source_bytes)
                parts = full.split("::")
                name = parts[-1] if parts else full
                sub_path = path + "::" + "::".join(parts[:-1]) if len(parts) > 1 else path
                results.append((sub_path, name))
            elif child.type == "self":
                results.append((path, "self"))
            elif child.type == "use_wildcard":
                results.append((path, "*"))

    def _parse_use_as_clause(
        self, node, source_bytes: bytes,
    ) -> Tuple[str, str]:
        """Parse use_as_clause: Foo as Bar → (path_to_Foo, Bar).

        Extracts the original name/path and the alias from Rust import
        aliasing syntax like `use std::io::Error as IoError;`.

        Args:
            node: The use_as_clause tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.

        Returns:
            Tuple of (original_name, alias_name). If only one identifier found,
            returns ("", identifier).
        """
        identifiers = []
        for child in node.children:
            if child.type == "identifier":
                identifiers.append(self._node_text(child, source_bytes))
            elif child.type == "scoped_identifier":
                identifiers.append(self._node_text(child, source_bytes))
        if len(identifiers) >= 2:
            return identifiers[0], identifiers[-1]
        return "", identifiers[0] if identifiers else ""

    def _use_wildcard_path(self, node, source_bytes: bytes) -> str:
        """Get path from a use_wildcard node.

        Extracts the module path from wildcard imports like `use module::*;`.

        Args:
            node: The use_wildcard tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.

        Returns:
            The module path string, or empty string if not found.
        """
        for child in node.children:
            if child.type in ("scoped_identifier", "identifier", "crate"):
                return self._node_text(child, source_bytes)
        return ""

    # ── Pass 2: Declaration walk ────────────────────────────────────────

    def _walk(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        pending_attrs: List[str],
    ) -> None:
        """Walk the AST collecting code declarations.

        Recursively traverses the tree-sitter AST, extracting functions,
        structs, enums, traits, impls, type aliases, consts, statics,
        modules, and macro definitions. Handles Rust attribute collection
        and proper scoping.

        Args:
            node: The current tree-sitter AST node to walk.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append extracted entities to.
            scope: Current scope path (e.g., ["MyStruct"] for nested items).
            pending_attrs: Accumulated attributes from previous #[attr] nodes.
        """
        collected_attrs: List[str] = list(pending_attrs)

        for child in node.children:
            ntype = child.type

            if ntype == "attribute_item":
                # Collect attributes for the next declaration
                attrs = self._parse_attribute(child, source_bytes)
                collected_attrs.extend(attrs)
                continue

            if ntype == "function_item":
                self._extract_function(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "function_signature_item":
                # Trait method signature (no body)
                self._extract_function_signature(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "struct_item":
                self._extract_struct(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "enum_item":
                self._extract_enum(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "trait_item":
                self._extract_trait(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "impl_item":
                self._extract_impl(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "type_item":
                self._extract_type_alias(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "const_item":
                self._extract_const_static(
                    child, source_bytes, entities, scope, collected_attrs,
                    kind="const",
                )
                collected_attrs = []

            elif ntype == "static_item":
                self._extract_const_static(
                    child, source_bytes, entities, scope, collected_attrs,
                    kind="static",
                )
                collected_attrs = []

            elif ntype == "mod_item":
                self._extract_mod(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "macro_definition":
                self._extract_macro_definition(
                    child, source_bytes, entities, scope, collected_attrs,
                )
                collected_attrs = []

            elif ntype == "use_declaration":
                # Handled in pass 1
                collected_attrs = []

            else:
                # Non-declaration node: reset attrs, don't recurse at top level
                collected_attrs = []

    # ── Attribute parsing ───────────────────────────────────────────────

    def _parse_attribute(self, node, source_bytes: bytes) -> List[str]:
        """Extract decorator names from #[attr] or #[attr(args)].

        Parses Rust attribute syntax like #[derive(Debug)] or #[inline]
        and extracts the attribute identifiers.

        Args:
            node: The attribute_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.

        Returns:
            List of attribute names found in this attribute item.
        """
        decorators: List[str] = []
        for child in node.children:
            if child.type == "attribute":
                for sub in child.children:
                    if sub.type == "identifier":
                        decorators.append(self._node_text(sub, source_bytes))
                    elif sub.type == "scoped_identifier":
                        decorators.append(self._node_text(sub, source_bytes))
        return decorators

    # ── Function extraction ─────────────────────────────────────────────

    def _extract_function(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract a function declaration with its calls, types, and parameters.

        Parses Rust function items including standalone functions, methods in
        impl blocks, and trait default methods. Extracts function calls from
        the body, type references from signatures, and parameter names.

        Args:
            node: The function_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the extracted function entity to.
            scope: Current scope path for nested functions.
            decorators: List of Rust attributes like ["inline", "derive(Debug)"].
        """
        name = self._find_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        body_node = self._find_child(node, "block")
        calls = self._extract_calls(body_node or node, source_bytes, scope)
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
            decorators=list(decorators),
        ))

    def _extract_function_signature(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract trait method signature (no body)."""
        name = self._find_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        type_refs = self._extract_type_refs(node, source_bytes)
        params = self._extract_params(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="function",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            type_refs=type_refs,
            params=params,
            decorators=list(decorators),
        ))

    # ── Struct extraction ───────────────────────────────────────────────

    def _extract_struct(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract a struct declaration with type references.

        Parses Rust struct definitions including tuple structs, unit structs,
        and regular structs with fields. Extracts type references from field
        declarations and generic bounds.

        Args:
            node: The struct_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the extracted struct entity to.
            scope: Current scope path (empty at module level).
            decorators: List of Rust attributes like ["derive(Clone)"].
        """
        name = self._find_type_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)
        type_refs = [r for r in self._extract_type_refs(node, source_bytes) if r != name]

        entities.append(ASTEntity(
            entity_type="class",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            type_refs=type_refs,
            decorators=list(decorators),
        ))

    # ── Enum extraction ─────────────────────────────────────────────────

    def _extract_enum(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract an enum declaration with type references.

        Parses Rust enum definitions including variants with tuple data,
        struct data, or discriminants. Extracts type references from
        variant fields and generic bounds.

        Args:
            node: The enum_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the extracted enum entity to.
            scope: Current scope path (empty at module level).
            decorators: List of Rust attributes like ["derive(Debug)"].
        """
        name = self._find_type_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)
        type_refs = [r for r in self._extract_type_refs(node, source_bytes) if r != name]

        entities.append(ASTEntity(
            entity_type="class",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            type_refs=type_refs,
            decorators=list(decorators),
        ))

    # ── Trait extraction ────────────────────────────────────────────────

    def _extract_trait(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract a trait declaration with bounds and nested methods.

        Parses Rust trait definitions including trait bounds (supertrait
        requirements), type references, and walks the trait body to extract
        method signatures and default method implementations.

        Args:
            node: The trait_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the extracted trait entity and methods to.
            scope: Current scope path (empty at module level).
            decorators: List of Rust attributes.
        """
        name = self._find_type_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)
        inherits = self._extract_trait_bounds(node, source_bytes)
        type_refs = [r for r in self._extract_type_refs(node, source_bytes) if r != name]

        entities.append(ASTEntity(
            entity_type="class",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            inherits=inherits,
            type_refs=type_refs,
            decorators=list(decorators),
        ))

        # Walk trait body for method signatures and default methods
        body = self._find_child(node, "declaration_list")
        if body:
            self._walk(body, source_bytes, entities, scope + [name], pending_attrs=[])

    # ── Impl block extraction ───────────────────────────────────────────

    def _extract_impl(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract an impl block with nested methods.

        Parses Rust impl blocks for both inherent implementations
        (`impl Type { }`) and trait implementations (`impl Trait for Type { }`).
        Creates an entity for the impl block and walks the body to extract
        methods scoped under the target type.

        Args:
            node: The impl_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the impl entity and methods to.
            scope: Current scope path (empty at module level).
            decorators: List of Rust attributes.
        """
        impl_target, trait_name = self._parse_impl_header(node, source_bytes)
        if not impl_target:
            return

        scoped = self._scoped_name(impl_target, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        inherits = [trait_name] if trait_name else []

        entities.append(ASTEntity(
            entity_type="class",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(impl_target, "___", 1)),
            inherits=inherits,
            decorators=list(decorators),
        ))

        # Walk impl body — scope methods under the impl target
        body = self._find_child(node, "declaration_list")
        if body:
            self._walk(
                body, source_bytes, entities,
                scope + [impl_target], pending_attrs=[],
            )

    def _parse_impl_header(
        self, node, source_bytes: bytes,
    ) -> Tuple[Optional[str], Optional[str]]:
        """Parse impl header, returning (target_type, trait_name_or_None).

        - `impl Server { }` → ("Server", None)
        - `impl Handler for Server { }` → ("Server", "Handler")
        """
        type_ids: List[str] = []
        has_for = False
        for child in node.children:
            if child.type == "type_identifier":
                type_ids.append(self._node_text(child, source_bytes))
            elif child.type == "generic_type":
                # impl Foo<T> or impl Trait for Foo<T>
                for sub in child.children:
                    if sub.type == "type_identifier":
                        type_ids.append(self._node_text(sub, source_bytes))
                        break
            elif child.type == "scoped_type_identifier":
                # impl module::Type
                full = self._node_text(child, source_bytes)
                parts = full.split("::")
                type_ids.append(parts[-1])
            elif child.type == "for":
                has_for = True

        if has_for and len(type_ids) >= 2:
            # impl Trait for Type
            return type_ids[1], type_ids[0]
        elif type_ids:
            # impl Type
            return type_ids[0], None
        return None, None

    # ── Type alias extraction ───────────────────────────────────────────

    def _extract_type_alias(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract a type alias declaration with type references.

        Parses Rust type alias declarations like `type Result<T> = std::io::Result<T>;`.
        Extracts type references from the aliased type expression.

        Args:
            node: The type_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the extracted type alias entity to.
            scope: Current scope path.
            decorators: List of Rust attributes.
        """
        name = self._find_type_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)
        type_refs = [r for r in self._extract_type_refs(node, source_bytes) if r != name]

        entities.append(ASTEntity(
            entity_type="variable",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            type_refs=type_refs,
            decorators=list(decorators),
        ))

    # ── Const / static extraction ───────────────────────────────────────

    def _extract_const_static(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str], kind: str = "const",
    ) -> None:
        """Extract a const or static declaration with type references.

        Parses Rust constant and static variable declarations. Extracts
        type references from the type annotation and initializer expression.

        Args:
            node: The const_item or static_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the extracted constant entity to.
            scope: Current scope path.
            decorators: List of Rust attributes.
            kind: Either "const" or "static" (for documentation purposes).
        """
        name = self._find_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)
        type_refs = self._extract_type_refs(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="variable",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            type_refs=type_refs,
            decorators=list(decorators),
        ))

    # ── Module extraction ───────────────────────────────────────────────

    def _extract_mod(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract a module declaration and walk inline module body.

        Parses Rust inline module declarations like `mod foo { }`. Creates
        a module entity and recursively walks the module body to extract
        nested items scoped under the module name.

        Args:
            node: The mod_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the module entity and nested items to.
            scope: Current scope path.
            decorators: List of Rust attributes.
        """
        name = self._find_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="module_code",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            decorators=list(decorators),
        ))

        # Walk inline module body
        body = self._find_child(node, "declaration_list")
        if body:
            self._walk(
                body, source_bytes, entities,
                scope + [name], pending_attrs=[],
            )

    # ── Macro definition extraction ─────────────────────────────────────

    def _extract_macro_definition(
        self, node, source_bytes: bytes,
        entities: List[ASTEntity], scope: List[str],
        decorators: List[str],
    ) -> None:
        """Extract a macro_rules! definition.

        Parses Rust declarative macro definitions created with macro_rules!.
        Treats macros as function-like entities in the graph.

        Args:
            node: The macro_definition tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            entities: List to append the extracted macro entity to.
            scope: Current scope path.
            decorators: List of Rust attributes.
        """
        name = self._find_identifier(node, source_bytes)
        if not name:
            return

        scoped = self._scoped_name(name, scope)
        line_start = node.start_point[0] + 1
        line_end = node.end_point[0] + 1
        text = self._node_text(node, source_bytes)

        entities.append(ASTEntity(
            entity_type="function",
            name=scoped,
            line_start=line_start,
            line_end=line_end,
            signature_hash=_sha256_short(text),
            structure_hash=_sha256_short(text.replace(name, "___", 1)),
            decorators=list(decorators),
        ))

    # ── Call extraction ─────────────────────────────────────────────────

    def _extract_calls(
        self, node, source_bytes: bytes, scope: List[str],
    ) -> List[str]:
        """Extract function and macro calls from an AST subtree.

        Walks the AST node recursively to find all call_expression and
        macro_invocation nodes, filtering out builtins and common methods.
        Returns deduplicated call names.

        Args:
            node: The AST node to search (typically a function body).
            source_bytes: The source code as UTF-8 bytes.
            scope: Current scope path for resolving self.method() calls.

        Returns:
            List of called function/method/macro names.
        """
        if node is None:
            return []
        calls: List[str] = []
        seen: set = set()
        self._walk_calls(node, source_bytes, calls, seen, scope)
        return calls

    def _walk_calls(
        self, node, source_bytes: bytes,
        calls: List[str], seen: set, scope: List[str],
    ) -> None:
        """Recursively walk AST to collect call_expression and macro_invocation nodes.

        Filters and collects Rust-specific call patterns:
        - Function calls: `foo()`, `module::function()`
        - Method calls: `obj.method()`, `self.method()` (scope-resolved)
        - Macro invocations: `println!()`, `vec![]`

        Filtering logic:
        - Skips builtin methods (defined in RUST_COMMON_METHODS)
        - Skips generic builtins (clone, iter, etc.)
        - Handles scoped calls with :: separator
        - Deduplicates based on seen set

        Mutates calls list in-place by appending discovered call names.

        Args:
            node: tree-sitter node to walk from
            source_bytes: source code as bytes
            calls: List to append call names to (mutated in-place)
            seen: Set of already-seen calls for deduplication
            scope: Current impl block scope (e.g., "MyStruct") for self resolution

        Returns:
            None (mutates calls and seen)
        """
        if node.type == "call_expression":
            name = self._call_callee_name(node, source_bytes, scope)
            if name:
                bare = name.split(".")[-1] if "." in name else name
                bare = bare.split("::")[-1] if "::" in bare else bare
                # Check if this is an emit method -> extract string arg
                if bare in _RUST_EMIT_METHODS:
                    skip_first = (bare == "emit_to")
                    self._extract_rust_ipc_string(node, source_bytes, calls, seen, skip_first)
                is_builtin = bare in _COMBINED_BUILTINS or name in _COMBINED_BUILTINS
                is_common = bare in _COMBINED_COMMON
                if not is_builtin and not is_common and name not in seen:
                    seen.add(name)
                    calls.append(name)

        elif node.type == "macro_invocation":
            name = self._macro_invocation_name(node, source_bytes)
            if name:
                is_builtin = name in _COMBINED_BUILTINS
                if not is_builtin and name not in seen:
                    seen.add(name)
                    calls.append(name)

        for child in node.children:
            self._walk_calls(child, source_bytes, calls, seen, scope)

    def _extract_rust_ipc_string(
        self, call_node, source_bytes: bytes, calls: List[str], seen: set,
        skip_first: bool = False,
    ) -> None:
        """Extract event name string argument from Rust emit calls.

        For ``emit``/``emit_all``, the first string literal is the event name.
        For ``emit_to("window", "event", ...)``, the first string is the
        window label — pass *skip_first=True* to extract the second string
        instead.

        Only valid identifiers (matching ``[A-Za-z_]\\w*``) are extracted;
        URLs, paths, or other non-identifier strings are ignored.

        Args:
            call_node: tree-sitter call_expression node
            source_bytes: source code as bytes
            calls: List to append extracted event names to (mutated in-place)
            seen: Set for deduplication (mutated in-place)
            skip_first: If True, skip the first string_literal (for emit_to)
        """
        for child in call_node.children:
            if child.type == "arguments":
                found_first = False
                for arg in child.children:
                    if arg.type == "string_literal":
                        if skip_first and not found_first:
                            found_first = True
                            continue
                        raw = self._node_text(arg, source_bytes).strip('"')
                        if raw and re.match(r'^[A-Za-z_]\w*$', raw) and raw not in seen:
                            seen.add(raw)
                            calls.append(raw)
                        return
                return

    def _call_callee_name(
        self, call_node, source_bytes: bytes, scope: List[str],
    ) -> Optional[str]:
        """Extract callee name from a call_expression node with scope resolution.

        Handles multiple call syntaxes:
        - Identifier: `foo()` -> "foo"
        - Scoped call: `std::collections::HashMap::new()` -> "std.collections.HashMap.new"
        - Field expression: `self.method()` -> "CurrentType.method" (scope-resolved)
        - Method call: `obj.method()` -> "method" (if obj is not self)

        For `self.method()` calls within an impl scope, resolves self to the implementing
        type name, enabling accurate call graph edges within impl blocks.

        Args:
            call_node: tree-sitter call_expression node
            source_bytes: source code as bytes
            scope: Current impl block scope name (e.g., "MyStruct") or None

        Returns:
            Fully qualified callee name or None if unable to extract
        """
        func = None
        for child in call_node.children:
            if child.type == "arguments":
                break
            func = child
        if func is None:
            return None

        if func.type == "identifier":
            return self._node_text(func, source_bytes)

        elif func.type == "scoped_identifier":
            # Foo::bar(1) → "Foo.bar"
            full = self._node_text(func, source_bytes)
            parts = full.split("::")
            if len(parts) >= 2:
                receiver = parts[-2]
                method = parts[-1]
                if receiver in _COMBINED_BUILTINS:
                    return None
                return f"{receiver}.{method}"
            return full

        elif func.type == "field_expression":
            # self.validate() or obj.method()
            obj_name = None
            method_name = None
            for child in func.children:
                if child.type == "self":
                    obj_name = "self"
                elif child.type == "identifier":
                    if obj_name is None:
                        obj_name = self._node_text(child, source_bytes)
                elif child.type == "field_identifier":
                    method_name = self._node_text(child, source_bytes)
                elif child.type == "field_expression":
                    # Chained: a.b.c() — use the deepest obj
                    obj_name = self._node_text(child, source_bytes)

            if obj_name == "self" and method_name:
                # self.method() → resolve to Type.method if inside impl
                if scope:
                    return f"{scope[0]}.{method_name}"
                return method_name
            elif obj_name and method_name:
                if obj_name in _COMBINED_BUILTINS:
                    return None
                return f"{obj_name}.{method_name}"
            elif method_name:
                return method_name

        return None

    def _macro_invocation_name(self, node, source_bytes: bytes) -> Optional[str]:
        """Extract macro name from macro_invocation (e.g., my_macro!(...)).

        Parses Rust macro invocations like println!(...) or vec![...],
        extracting the macro name from both simple identifiers and
        scoped identifiers (module::macro!).

        Args:
            node: The macro_invocation tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.

        Returns:
            The macro name (just the final segment for scoped macros),
            or None if not found.
        """
        for child in node.children:
            if child.type == "identifier":
                return self._node_text(child, source_bytes)
            elif child.type == "scoped_identifier":
                full = self._node_text(child, source_bytes)
                parts = full.split("::")
                return parts[-1] if parts else full
        return None

    # ── Type reference extraction ───────────────────────────────────────

    def _extract_type_refs(self, node, source_bytes: bytes) -> List[str]:
        """Extract type references from an AST subtree.

        Walks the node recursively to find all type_identifier and
        scoped_type_identifier nodes, filtering out Rust builtin types
        (primitives, prelude types, common generics). Returns deduplicated
        type names.

        Args:
            node: The AST node to search (e.g., function signature, struct).
            source_bytes: The source code as UTF-8 bytes.

        Returns:
            List of user-defined type names referenced.
        """
        refs: List[str] = []
        seen: set = set()
        self._walk_type_refs(node, source_bytes, refs, seen)
        return refs

    def _walk_type_refs(
        self, node, source_bytes: bytes, refs: List[str], seen: set,
    ) -> None:
        """Recursively walk AST collecting type_identifier nodes.

        Helper for _extract_type_refs that performs the actual recursive
        traversal, deduplication, and builtin type filtering.

        Args:
            node: The current tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.
            refs: List to append found type names to.
            seen: Set for deduplication of type names.
        """
        if node.type == "type_identifier":
            name = self._node_text(node, source_bytes)
            if name not in seen and name not in _TYPE_BUILTINS:
                seen.add(name)
                refs.append(name)

        elif node.type == "scoped_type_identifier":
            # e.g., std::io::Result — just use the last segment
            full = self._node_text(node, source_bytes)
            parts = full.split("::")
            name = parts[-1] if parts else full
            # Skip the generic part if present
            name = name.split("<")[0].strip()
            if name not in seen and name not in _TYPE_BUILTINS:
                seen.add(name)
                refs.append(name)

        for child in node.children:
            self._walk_type_refs(child, source_bytes, refs, seen)

    # ── Parameter extraction ────────────────────────────────────────────

    def _extract_params(self, node, source_bytes: bytes) -> List[str]:
        """Extract parameter names from a function signature.

        Parses the parameters node to extract parameter identifiers,
        handling patterns like `mut x` and skipping self parameters.

        Args:
            node: The function_item or function_signature_item node.
            source_bytes: The source code as UTF-8 bytes.

        Returns:
            List of parameter names (excluding self).
        """
        params_node = self._find_child(node, "parameters")
        if not params_node:
            return []
        names: List[str] = []
        for child in params_node.children:
            if child.type == "parameter":
                # First identifier child is the param name
                for sub in child.children:
                    if sub.type == "identifier":
                        names.append(self._node_text(sub, source_bytes))
                        break
                    elif sub.type == "mut_pattern":
                        # mut x
                        for ms in sub.children:
                            if ms.type == "identifier":
                                names.append(self._node_text(ms, source_bytes))
                                break
                        break
            elif child.type == "self_parameter":
                # Skip &self, &mut self, self
                pass
        return names

    # ── Trait bounds extraction ──────────────────────────────────────────

    def _extract_trait_bounds(self, node, source_bytes: bytes) -> List[str]:
        """Extract supertraits from trait_bounds (e.g., trait Foo: Bar + Baz).

        Parses trait bound syntax to extract supertrait requirements
        from trait definitions like `trait Foo: Bar + Baz`. Filters out
        builtin traits from the prelude.

        Args:
            node: The trait_item tree-sitter node.
            source_bytes: The source code as UTF-8 bytes.

        Returns:
            List of supertrait names (user-defined only).
        """
        bases: List[str] = []
        for child in node.children:
            if child.type == "trait_bounds":
                for sub in child.children:
                    if sub.type == "type_identifier":
                        name = self._node_text(sub, source_bytes)
                        if name not in _COMBINED_BUILTINS:
                            bases.append(name)
                    elif sub.type == "generic_type":
                        for gs in sub.children:
                            if gs.type == "type_identifier":
                                name = self._node_text(gs, source_bytes)
                                if name not in _COMBINED_BUILTINS:
                                    bases.append(name)
                                break
        return bases

    # ── Tree-sitter helpers ─────────────────────────────────────────────

    @staticmethod
    def _node_text(node, source_bytes: bytes) -> str:
        """Extract text for tree-sitter node.

        Args:
            node: Tree-sitter node
            source_bytes: Source code as bytes

        Returns:
            Decoded text string for node
        """
        return source_bytes[node.start_byte:node.end_byte].decode("utf-8")

    @staticmethod
    def _find_child(node, child_type: str):
        """Find first child node of given type.

        Args:
            node: Parent tree-sitter node
            child_type: Type string to search for

        Returns:
            First matching child node or None
        """
        for child in node.children:
            if child.type == child_type:
                return child
        return None

    @staticmethod
    def _find_identifier(node, source_bytes: bytes) -> Optional[str]:
        """Find the first `identifier` child."""
        for child in node.children:
            if child.type == "identifier":
                return source_bytes[child.start_byte:child.end_byte].decode("utf-8")
        return None

    @staticmethod
    def _find_type_identifier(node, source_bytes: bytes) -> Optional[str]:
        """Find the first `type_identifier` child."""
        for child in node.children:
            if child.type == "type_identifier":
                return source_bytes[child.start_byte:child.end_byte].decode("utf-8")
        return None

    @staticmethod
    def _scoped_name(name: str, scope: List[str]) -> str:
        """Build fully qualified name from scope chain.

        Args:
            name: Base name
            scope: List of parent scope names

        Returns:
            Dot-separated qualified name (e.g., "Foo.Bar.baz")
        """
        if scope:
            return ".".join(scope) + "." + name
        return name
