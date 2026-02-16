"""Rust AST extractor using tree-sitter for full Rust parsing.

Provides accurate extraction by walking the real AST instead of regex
matching. Falls back to the regex-based RustExtractor when tree-sitter
is not installed (see registry.py).
"""

import hashlib
import threading
from typing import FrozenSet, List, Optional, Tuple

from streamrag.languages.base import LanguageExtractor
from streamrag.languages.builtins import RUST_BUILTINS, RUST_COMMON_METHODS
from streamrag.models import ASTEntity


def _sha256_short(text: str, length: int = 12) -> str:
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
        return "rust"

    @property
    def supported_extensions(self) -> List[str]:
        return [".rs"]

    def can_handle(self, file_path: str) -> bool:
        return file_path.endswith(".rs")

    def __init__(self) -> None:
        self._parser = _create_rust_parser()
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

        # Pass 1: imports (use declarations)
        self._collect_imports(root, source_bytes, entities)

        # Pass 2: declarations
        self._walk(root, source_bytes, entities, scope=[], pending_attrs=[])

        return entities

    # ── Pass 1: Import collection ───────────────────────────────────────

    def _collect_imports(
        self, root, source_bytes: bytes, entities: List[ASTEntity],
    ) -> None:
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
        """Parse a use_declaration into (module_path, local_name) pairs."""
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
        """Parse scoped_use_list: path::{items}."""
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
        """Parse a use_list: {A, B as C, D}."""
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
        """Parse use_as_clause: Foo as Bar → (path_to_Foo, Bar)."""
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
        """Get path from a use_wildcard node."""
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
        """Extract decorator names from #[attr] or #[attr(args)]."""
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
        if node.type == "call_expression":
            name = self._call_callee_name(node, source_bytes, scope)
            if name:
                bare = name.split(".")[-1] if "." in name else name
                bare = bare.split("::")[-1] if "::" in bare else bare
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

    def _call_callee_name(
        self, call_node, source_bytes: bytes, scope: List[str],
    ) -> Optional[str]:
        """Extract callee name from a call_expression."""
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
        """Extract macro name from macro_invocation (e.g., my_macro!(...))."""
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
        refs: List[str] = []
        seen: set = set()
        self._walk_type_refs(node, source_bytes, refs, seen)
        return refs

    def _walk_type_refs(
        self, node, source_bytes: bytes, refs: List[str], seen: set,
    ) -> None:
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
        """Extract supertraits from trait_bounds (e.g., trait Foo: Bar + Baz)."""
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
        return source_bytes[node.start_byte:node.end_byte].decode("utf-8")

    @staticmethod
    def _find_child(node, child_type: str):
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
        if scope:
            return ".".join(scope) + "." + name
        return name
