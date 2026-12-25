"""AST extraction and hashing for Python source code."""

import ast
import hashlib
from typing import List, Optional

from streamrag.models import ASTEntity, BUILTINS, COMMON_ATTR_METHODS, KNOWN_EXTERNAL_PACKAGES, STDLIB_MODULES


def _sha256_short(text: str, length: int = 12) -> str:
    """Compute SHA256 and return first `length` hex chars.

    Args:
        text: String to hash
        length: Number of hex characters to return (default: 12)

    Returns:
        Truncated SHA256 hash as hex string
    """
    return hashlib.sha256(text.encode()).hexdigest()[:length]


_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_LEAVES = (ast.expr_context, ast.operator, ast.unaryop, ast.cmpop, ast.boolop)


def _walk(node, skip: tuple = ()) -> list:
    """Breadth-first descendants of ``node`` (included), pruning ``skip`` types.

    Equivalent to ``ast.walk`` minus operator/context singletons, which carry
    no names; about twice as fast on large literal tables.
    """
    pruned = _LEAVES + skip
    found = [node]
    for current in found:  # Grows while iterating: this is the BFS queue
        for field in current._fields:
            value = getattr(current, field, None)
            if isinstance(value, ast.AST):
                if not isinstance(value, pruned):
                    found.append(value)
            elif isinstance(value, list):
                found.extend(v for v in value
                             if isinstance(v, ast.AST) and not isinstance(v, pruned))
    return found


def _walk_excluding_nested(node) -> list:
    """Descendants in this scope only; cached on the node, as several passes need it."""
    cached = getattr(node, "_scope_nodes", None)
    if cached is None:
        cached = node._scope_nodes = _walk(node, _DEFINITIONS)
    return cached


def _body_digest(node) -> str:
    """Hash of a definition that changes with any code change inside it.

    Directly nested definitions contribute their own cached digest, so a
    class does not serialize every method a second time.
    """
    cached = getattr(node, "_digest", None)
    if cached is None:
        shallow = type(node)(**{
            **{field: getattr(node, field, None) for field in node._fields},
            "body": [ast.Expr(ast.Constant(_body_digest(stmt)))
                     if isinstance(stmt, _DEFINITIONS) else stmt for stmt in node.body],
        })
        cached = node._digest = _sha256_short(ast.dump(shallow))
    return cached


def _annotation_type(ann) -> Optional[str]:
    """Return the class name an annotation refers to, or None if ambiguous.

    Unwraps the forms that still name exactly one class: ``Foo``, ``pkg.Foo``,
    ``"Foo"``, ``Optional[Foo]`` and ``Foo | None``.
    """
    if isinstance(ann, ast.Name):
        return ann.id
    if isinstance(ann, ast.Attribute):
        return ann.attr
    if isinstance(ann, ast.Constant) and isinstance(ann.value, str):
        try:
            return _annotation_type(ast.parse(ann.value, mode="eval").body)
        except SyntaxError:
            return None
    if isinstance(ann, ast.Subscript) and _annotation_type(ann.value) == "Optional":
        return _annotation_type(ann.slice)
    if isinstance(ann, ast.BinOp) and isinstance(ann.op, ast.BitOr):
        sides = [x for x in (ann.left, ann.right)
                 if not (isinstance(x, ast.Constant) and x.value is None)]
        return _annotation_type(sides[0]) if len(sides) == 1 else None
    return None


def _constructed_type(value) -> Optional[str]:
    """Class name for ``Foo()`` / ``pkg.Foo()`` / ``Foo.from_x()``, else None."""
    if not isinstance(value, ast.Call):
        return None
    func = value.func
    if isinstance(func, ast.Name):
        return func.id
    if isinstance(func, ast.Attribute):
        if (isinstance(func.value, ast.Name) and func.value.id[:1].isupper()
                and func.attr.startswith("from_")):
            return func.value.id
        if func.attr[:1].isupper():
            return func.attr
    return None


def _is_self_attr(node) -> bool:
    """True for ``self.x``."""
    return (isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name)
            and node.value.id == "self")


def _local_bindings(node) -> set:
    """Parameter and assigned names of a function (not nested defs or imports).

    Calling one of these invokes a runtime value (``append = xs.append``,
    an ASGI ``send`` argument), never a same-named project function.
    """
    args = node.args
    names = {a.arg for a in args.posonlyargs + args.args + args.kwonlyargs}
    names.update(a.arg for a in (args.vararg, args.kwarg) if a)
    declared_global: set = set()
    for child in _walk_excluding_nested(node):
        if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Store):
            names.add(child.id)
        elif isinstance(child, ast.Global):
            declared_global.update(child.names)
    return names - declared_global


class StatementVisitor(ast.NodeVisitor):
    """NodeVisitor that skips expressions, which cannot define entities."""

    def generic_visit(self, node) -> None:
        """Descend into nested statement lists."""
        for field in ("body", "handlers", "orelse", "finalbody", "cases"):
            children = getattr(node, field, None)
            if isinstance(children, list):
                for child in children:
                    self.visit(child)


class ASTExtractor(StatementVisitor):
    """Extract code entities from Python source using the AST.

    Handles: FunctionDef, AsyncFunctionDef, ClassDef, module-level Assign,
    Import/ImportFrom, and module-level Expr(Call) as synthetic __module__.
    """

    def __init__(self) -> None:
        """Initialize extractor with empty state."""
        self._tree: Optional[ast.Module] = None
        self._current_scope: List[str] = []
        self._entities: List[ASTEntity] = []
        self._stdlib_names: set = set()
        self._type_context: dict = {}
        self._enclosing_class: Optional[str] = None
        self._file_path: str = ""
        self._aliases: dict = {}
        self._local_names: List[set] = []
        self._class_bases: List[str] = []
        self._attr_types: dict = {}
        # Top-level packages that belong to the project being indexed. These
        # are never external, even if the name is on a well-known list (you
        # may be working on `rich` or `httpx` itself).
        self.local_packages: set = set()

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract all entities from Python source code.

        Returns empty list on empty content or SyntaxError.
        """
        self._tree = None
        if not source.strip():
            return []

        try:
            tree = ast.parse(source)
        except SyntaxError:
            return []

        self._tree = tree
        self._file_path = file_path
        self._current_scope = []
        self._entities = []
        self._enclosing_class = None
        self._local_names = []
        self._class_bases = []
        self._attr_types = {}
        imports = [n for n in _walk(tree) if isinstance(n, (ast.Import, ast.ImportFrom))]
        self._aliases = {
            alias.asname: alias.name
            for node in imports if isinstance(node, ast.ImportFrom)
            for alias in node.names if alias.asname and alias.asname != alias.name
        }
        self._stdlib_names = self._collect_stdlib_imports(imports)
        self._external_type_names = self._collect_external_type_names(imports)
        self._type_context = {}
        self._module_type_context: dict = self._collect_module_type_context(tree)
        self.visit(tree)
        self._extract_module_calls(tree)
        return self._entities

    def take_tree(self) -> Optional[ast.Module]:
        """Hand over the last parsed tree, so callers need not parse again."""
        tree, self._tree = self._tree, None
        return tree

    def _is_external(self, module: str, level: int = 0, *, stdlib: bool = True) -> bool:
        """Whether an imported module lives outside the indexed project."""
        top = module.split(".")[0]
        if level or top in self.local_packages:
            return False
        if top in KNOWN_EXTERNAL_PACKAGES:
            # A package importing itself is local: httpx/_api.py -> `import httpx`
            return top not in self._file_path.replace("\\", "/").split("/")[:-1]
        return stdlib and top in STDLIB_MODULES

    def _absolute_module(self, node: ast.ImportFrom) -> str:
        """Resolve ``from .x import y`` to a dotted path from the project root."""
        module = node.module or ""
        if not node.level or not self._file_path:
            return module
        package = self._file_path.replace("\\", "/").split("/")[:-1]
        up = node.level - 1
        if up > len(package):
            return module
        base = package[:len(package) - up] if up else package
        return ".".join([p for p in base if p] + ([module] if module else []))

    def _collect_stdlib_imports(self, imports: list) -> set:
        """Pre-pass: collect names imported from stdlib or external packages."""
        stdlib_names: set = set()
        for node in imports:
            if isinstance(node, ast.Import):
                for alias in node.names:
                    if self._is_external(alias.name):
                        stdlib_names.add(alias.asname or alias.name)
            elif isinstance(node, ast.ImportFrom):
                if self._is_external(node.module or "", node.level):
                    for alias in (node.names or []):
                        stdlib_names.add(alias.asname or alias.name)
        return stdlib_names

    def _collect_external_type_names(self, imports: list) -> set:
        """Pre-pass: collect PascalCase names imported from external packages.

        e.g. `from httpx import AsyncClient` → {"AsyncClient"}
        These are used to filter out method calls on external types.
        """
        external_types: set = set()
        for node in imports:
            if isinstance(node, ast.ImportFrom):
                if self._is_external(node.module or "", node.level, stdlib=False):
                    for alias in (node.names or []):
                        name = alias.asname or alias.name
                        if name and name[0].isupper():
                            external_types.add(name)
            elif isinstance(node, ast.Import):
                for alias in node.names:
                    if self._is_external(alias.name, stdlib=False):
                        name = alias.asname or alias.name
                        if name and name[0].isupper():
                            external_types.add(name)
        return external_types

    @staticmethod
    def _collect_module_type_context(tree: ast.Module) -> dict:
        """Pre-pass: collect module-level variable-to-type mappings.

        Sources:
        - `x = SomeClass()` at module level → {"x": "SomeClass"}
        - `x = module.SomeClass()` at module level → {"x": "SomeClass"}
        - `x: SomeClass = ...` at module level → {"x": "SomeClass"}
        """
        type_map: dict = {}
        for stmt in tree.body:
            if isinstance(stmt, ast.Assign):
                if (isinstance(stmt.value, ast.Call)
                        and isinstance(stmt.value.func, ast.Name)):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name):
                            type_map[target.id] = stmt.value.func.id
                elif (isinstance(stmt.value, ast.Call)
                      and isinstance(stmt.value.func, ast.Attribute)):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name):
                            type_map[target.id] = stmt.value.func.attr
            elif isinstance(stmt, ast.AnnAssign):
                if (isinstance(stmt.target, ast.Name)
                        and isinstance(stmt.annotation, ast.Name)):
                    type_map[stmt.target.id] = stmt.annotation.id
        return type_map

    def _scoped_name(self, name: str) -> str:
        """Build scoped name like 'ClassName.method_name'."""
        if self._current_scope:
            return ".".join(self._current_scope) + "." + name
        return name

    def visit_FunctionDef(self, node: ast.FunctionDef) -> None:
        """Visit synchronous function definition."""
        self._visit_function(node)

    def visit_AsyncFunctionDef(self, node: ast.AsyncFunctionDef) -> None:
        """Visit asynchronous function definition."""
        self._visit_function(node)

    def _visit_function(self, node) -> None:
        """Handle both sync and async function definitions.

        Args:
            node: FunctionDef or AsyncFunctionDef AST node
        """
        name = self._scoped_name(node.name)
        # Closures see the types and locals of the enclosing function.
        old_ctx = self._type_context
        local_names = _local_bindings(node)
        type_ctx = {k: v for k, v in old_ctx.items() if k not in local_names}
        type_ctx.update(self._extract_type_context(node))
        self._type_context = type_ctx
        self._local_names.append(local_names)
        params = [arg.arg for arg in node.args.args if arg.arg not in ("self", "cls")]
        self._entities.append(ASTEntity(
            entity_type="function",
            name=name,
            line_start=node.lineno,
            line_end=node.end_lineno or node.lineno,
            signature_hash=self._compute_signature_hash(node, "function"),
            structure_hash=self._compute_structure_hash(node, "function"),
            calls=self._extract_calls(node),
            uses=self._extract_uses(node),
            inherits=[],
            imports=[],
            type_refs=self._extract_type_refs(node),
            type_context=type_ctx,
            params=params,
            decorators=self._extract_decorators(node),
        ))
        # Visit nested definitions
        self._current_scope.append(node.name)
        self.generic_visit(node)
        self._current_scope.pop()
        self._local_names.pop()
        self._type_context = old_ctx

    def visit_ClassDef(self, node: ast.ClassDef) -> None:
        """Visit class definition and extract class entity.

        Args:
            node: ast.ClassDef node
        """
        name = self._scoped_name(node.name)
        base_names = []
        for base in node.bases:
            if isinstance(base, ast.Name):
                base_names.append(base.id)
            elif isinstance(base, ast.Attribute):
                base_names.append(base.attr)
            elif isinstance(base, ast.Subscript):  # Generic base: Base[T]
                generic = _annotation_type(base.value)
                if generic:
                    base_names.append(generic)
        base_names = [self._aliases.get(b, b) for b in base_names]

        self._entities.append(ASTEntity(
            entity_type="class",
            name=name,
            line_start=node.lineno,
            line_end=node.end_lineno or node.lineno,
            signature_hash=self._compute_signature_hash(node, "class"),
            structure_hash=self._compute_structure_hash(node, "class"),
            calls=self._extract_calls(node),
            uses=self._extract_uses(node),
            inherits=base_names,
            imports=[],
            decorators=self._extract_decorators(node),
        ))
        # Visit nested definitions
        old_class = self._enclosing_class
        old_bases, old_attrs = self._class_bases, self._attr_types
        self._enclosing_class = name
        self._class_bases = base_names
        self._attr_types = self._collect_attribute_types(node)
        self._current_scope.append(node.name)
        self.generic_visit(node)
        self._current_scope.pop()
        self._enclosing_class = old_class
        self._class_bases, self._attr_types = old_bases, old_attrs

    @staticmethod
    def _collect_attribute_types(node: ast.ClassDef) -> dict:
        """Map instance attributes to class names.

        Reads class-level annotations and ``self.x`` assignments whose value is
        a constructor call or an annotated parameter. Attributes assigned
        conflicting types are dropped rather than guessed.
        """
        found: dict = {}

        def record(attr: str, type_name: Optional[str]) -> None:
            if type_name:
                found.setdefault(attr, set()).add(type_name)

        for stmt in node.body:
            if isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name):
                record(stmt.target.id, _annotation_type(stmt.annotation))
            if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)):
                continue
            all_args = stmt.args.posonlyargs + stmt.args.args + stmt.args.kwonlyargs
            params = {a.arg: _annotation_type(a.annotation) for a in all_args if a.annotation}
            if any(isinstance(d, ast.Name) and d.id in ("property", "cached_property")
                   for d in stmt.decorator_list):
                record(stmt.name, _annotation_type(stmt.returns))
            for child in _walk_excluding_nested(stmt):
                if isinstance(child, ast.AnnAssign) and _is_self_attr(child.target):
                    record(child.target.attr, _annotation_type(child.annotation))
                elif isinstance(child, ast.Assign):
                    for target in child.targets:
                        if not _is_self_attr(target):
                            continue
                        if isinstance(child.value, ast.Name):
                            record(target.attr, params.get(child.value.id))
                        else:
                            record(target.attr, _constructed_type(child.value))
        return {attr: next(iter(types)) for attr, types in found.items() if len(types) == 1}

    def visit_Assign(self, node: ast.Assign) -> None:
        """Only extract module-level assignments."""
        if self._current_scope:
            return

        target_names = []
        for target in node.targets:
            if isinstance(target, ast.Name):
                target_names.append(target.id)
            elif isinstance(target, ast.Tuple):
                for elt in target.elts:
                    if isinstance(elt, ast.Name):
                        target_names.append(elt.id)

        if not target_names:
            return

        name = ", ".join(target_names)
        sig = f"var:{name}|{ast.dump(node.value)}"

        # Extract __all__ export names
        uses = self._extract_uses(node)
        if name == "__all__" and isinstance(node.value, (ast.List, ast.Tuple)):
            export_names = []
            for elt in node.value.elts:
                if isinstance(elt, ast.Constant) and isinstance(elt.value, str):
                    export_names.append(elt.value)
            uses = export_names

        self._entities.append(ASTEntity(
            entity_type="variable",
            name=name,
            line_start=node.lineno,
            line_end=node.end_lineno or node.lineno,
            signature_hash=_sha256_short(sig),
            structure_hash=_sha256_short(f"other:{type(node).__name__}"),
            calls=[],
            uses=uses,
            inherits=[],
            imports=[],
        ))

    def visit_Import(self, node: ast.Import) -> None:
        """One entity per imported name."""
        sig = f"import:{ast.dump(node)}"
        sig_hash = _sha256_short(sig)
        struct_hash = _sha256_short(f"other:{type(node).__name__}")

        for alias in node.names:
            imported_name = alias.asname or alias.name
            self._entities.append(ASTEntity(
                entity_type="import",
                name=imported_name,
                line_start=node.lineno,
                line_end=node.end_lineno or node.lineno,
                signature_hash=sig_hash,
                structure_hash=struct_hash,
                calls=[],
                uses=[],
                inherits=[],
                imports=[("", alias.name)],
            ))

    def visit_ImportFrom(self, node: ast.ImportFrom) -> None:
        """One entity per imported name."""
        sig = f"import:{ast.dump(node)}"
        sig_hash = _sha256_short(sig)
        struct_hash = _sha256_short(f"other:{type(node).__name__}")
        module = self._absolute_module(node)
        for alias in (node.names or []):
            imported_name = alias.asname or alias.name
            self._entities.append(ASTEntity(
                entity_type="import",
                name=imported_name,
                line_start=node.lineno,
                line_end=node.end_lineno or node.lineno,
                signature_hash=sig_hash,
                structure_hash=struct_hash,
                calls=[],
                uses=[],
                inherits=[],
                imports=[(module, alias.name)],
            ))

    def _extract_module_calls(self, tree: ast.Module) -> None:
        """Create synthetic __module__ entity for module-level calls.

        Covers every statement that runs at import time (assignments,
        ``if __name__`` blocks, ``with``...), not just bare call expressions.
        """
        body = ast.Module(
            body=[stmt for stmt in tree.body
                  if not isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef))],
            type_ignores=[],
        )
        module_calls = self._extract_calls(body)
        if module_calls:
            self._entities.append(ASTEntity(
                entity_type="module_code",
                name="__module__",
                line_start=1,
                line_end=1,
                signature_hash=_sha256_short("module:" + "|".join(module_calls)),
                structure_hash="module",
                calls=module_calls,
                uses=[],
                inherits=[],
                imports=[],
            ))

    # Type annotation names to ignore (builtins and typing constructs)
    _TYPE_BUILTINS = frozenset({
        "str", "int", "float", "bool", "list", "dict", "set", "tuple",
        "None", "bytes", "complex", "object", "type",
        "Any", "Optional", "List", "Dict", "Set", "Tuple", "Union", "Type",
        "Callable", "Iterator", "Generator", "Sequence", "Mapping",
        "FrozenSet", "Deque", "DefaultDict", "OrderedDict", "Counter",
        "ClassVar", "Final", "Literal", "TypeVar", "Protocol",
    })

    @staticmethod
    def _extract_type_refs(node) -> List[str]:
        """Extract type annotation references from function parameters and return type."""
        refs = []
        seen = set()

        def _collect_names(ann_node):
            """Recursively collect type names from annotation AST node.

            Args:
                ann_node: Annotation AST node (Name, Attribute, Subscript, Tuple)
            """
            if ann_node is None:
                return
            if isinstance(ann_node, ast.Name):
                if ann_node.id not in ASTExtractor._TYPE_BUILTINS and ann_node.id not in seen:
                    seen.add(ann_node.id)
                    refs.append(ann_node.id)
            elif isinstance(ann_node, ast.Attribute):
                if ann_node.attr not in ASTExtractor._TYPE_BUILTINS and ann_node.attr not in seen:
                    seen.add(ann_node.attr)
                    refs.append(ann_node.attr)
            elif isinstance(ann_node, ast.Subscript):
                _collect_names(ann_node.value)
                _collect_names(ann_node.slice)
            elif isinstance(ann_node, ast.Tuple):
                for elt in ann_node.elts:
                    _collect_names(elt)
            elif isinstance(ann_node, ast.BinOp):
                # Handle X | Y union syntax (Python 3.10+)
                _collect_names(ann_node.left)
                _collect_names(ann_node.right)

        # Parameter annotations
        args = getattr(node, 'args', None)
        if args and hasattr(args, 'args'):
            for arg in args.args:
                _collect_names(arg.annotation)
            for arg in getattr(args, 'posonlyargs', []):
                _collect_names(arg.annotation)
            for arg in args.kwonlyargs:
                _collect_names(arg.annotation)
            if args.vararg:
                _collect_names(args.vararg.annotation)
            if args.kwarg:
                _collect_names(args.kwarg.annotation)

        # Return annotation
        _collect_names(getattr(node, 'returns', None))

        return refs

    @staticmethod
    def _extract_decorators(node) -> List[str]:
        """Extract decorator names from a function or class node."""
        decorators = []
        for dec in getattr(node, "decorator_list", []):
            if isinstance(dec, ast.Name):
                decorators.append(dec.id)
            elif isinstance(dec, ast.Attribute):
                parts = []
                current = dec
                while isinstance(current, ast.Attribute):
                    parts.append(current.attr)
                    current = current.value
                if isinstance(current, ast.Name):
                    parts.append(current.id)
                decorators.append(".".join(reversed(parts)))
            elif isinstance(dec, ast.Call):
                func = dec.func
                if isinstance(func, ast.Name):
                    decorators.append(func.id)
                elif isinstance(func, ast.Attribute):
                    parts = []
                    current = func
                    while isinstance(current, ast.Attribute):
                        parts.append(current.attr)
                        current = current.value
                    if isinstance(current, ast.Name):
                        parts.append(current.id)
                    decorators.append(".".join(reversed(parts)))
        return decorators

    @staticmethod
    def _compute_signature_hash(node, entity_type: str) -> str:
        """Compute signature hash that includes the body (detects ANY change)."""
        if entity_type == "function":
            args = ",".join(arg.arg for arg in node.args.args)
            sig = f"func:{node.name}({args})"
            sig += f"|body:{_body_digest(node)}"
            return _sha256_short(sig)

        if entity_type == "class":
            base_names = []
            for base in node.bases:
                if isinstance(base, ast.Name):
                    base_names.append(base.id)
                elif isinstance(base, ast.Attribute):
                    base_names.append(base.attr)
            sig = f"class:{node.name}({','.join(base_names)})"
            sig += f"|body:{_body_digest(node)}"
            return _sha256_short(sig)

        return _sha256_short(f"other:{ast.dump(node)}")

    @staticmethod
    def _compute_structure_hash(node, entity_type: str) -> str:
        """Compute structure hash WITHOUT the name (enables rename detection)."""
        if entity_type == "function":
            arg_names = [arg.arg for arg in node.args.args]
            stmt_types = [type(stmt).__name__ for stmt in node.body]
            sig = f"func_struct:({','.join(arg_names)})|{stmt_types}"
            return _sha256_short(sig)

        if entity_type == "class":
            stmt_types = [type(stmt).__name__ for stmt in node.body]
            sig = f"class_struct:|{stmt_types}"
            return _sha256_short(sig)

        return _sha256_short(f"other:{type(node).__name__}")

    @staticmethod
    def _extract_type_context(node) -> dict:
        """Extract variable-to-type mappings from annotations and assignments.

        Builds type inference map from three sources:
        1. Function parameter annotations: `def foo(x: int)` -> {"x": "int"}
        2. Constructor assignments: `self.field = value` -> infer type from value
        3. Annotated assignments: `x: int = 5` -> {"x": "int"}

        Uses custom walk (_walk_excluding_nested) that skips nested function/class bodies
        to avoid capturing variables from inner scopes.

        Algorithm:
        - Walk AST nodes in current scope only
        - Extract type annotations from FunctionDef parameters
        - Extract type annotations from AnnAssign nodes
        - Extract inferred types from Assign to self.* in __init__

        Args:
            node: AST node (typically FunctionDef or ClassDef)

        Returns:
            Dict mapping variable names to type names, e.g.:
            {"x": "int", "data": "List[str]", "self.field": "MyClass"}
        """
        type_map: dict = {}
        args_node = getattr(node, "args", None)
        if args_node:
            for arg in args_node.posonlyargs + args_node.args + args_node.kwonlyargs:
                type_name = _annotation_type(arg.annotation)
                if type_name and arg.arg not in ("self", "cls"):
                    type_map[arg.arg] = type_name
        for child in _walk_excluding_nested(node):
            if isinstance(child, ast.Assign):
                type_name = _constructed_type(child.value)
                for target in child.targets:
                    if type_name and isinstance(target, ast.Name):
                        type_map[target.id] = type_name
            elif isinstance(child, ast.AnnAssign) and isinstance(child.target, ast.Name):
                type_name = _annotation_type(child.annotation)
                if type_name:
                    type_map[child.target.id] = type_name
            elif isinstance(child, (ast.With, ast.AsyncWith)):
                for item in child.items:
                    type_name = _constructed_type(item.context_expr)
                    if type_name and isinstance(item.optional_vars, ast.Name):
                        type_map[item.optional_vars.id] = type_name
        return type_map

    def _extract_calls(self, node) -> List[str]:
        """Extract function calls within an AST subtree.

        For self.method()/cls.method() inside a class, emits qualified
        "ClassName.method" instead of bare "method".
        Filters out BUILTINS, COMMON_ATTR_METHODS, and stdlib imports.
        Uses type context to emit qualified names for typed receivers.
        """
        calls: List[str] = []
        for child in _walk_excluding_nested(node):
            if isinstance(child, ast.Call):
                if isinstance(child.func, ast.Name):
                    name = child.func.id
                    if (name not in BUILTINS or name in self._aliases) \
                            and name not in self._stdlib_names \
                            and not any(name in names for names in self._local_names):
                        calls.append(self._aliases.get(name, name))
                elif isinstance(child.func, ast.Attribute):
                    calls.extend(self._attribute_call_targets(child.func))
        return calls

    def _attribute_call_targets(self, func: ast.Attribute) -> List[str]:
        """Names to resolve for a ``<receiver>.method()`` call."""
        method, value = func.attr, func.value

        # super().method() -> look it up on the base classes
        if (isinstance(value, ast.Call) and isinstance(value.func, ast.Name)
                and value.func.id == "super"):
            return [f"{base}.{method}" for base in self._class_bases
                    if base not in self._external_type_names]

        receiver = value.id if isinstance(value, ast.Name) else None
        if receiver in ("self", "cls") and self._enclosing_class:
            return [f"{self._enclosing_class}.{method}"]
        if receiver and receiver in self._stdlib_names:
            return []

        class_name = self._receiver_type(value, receiver)
        if class_name:
            class_name = self._aliases.get(class_name, class_name)
            if class_name in self._external_type_names or class_name in self._stdlib_names:
                return []
            return [f"{class_name}.{method}"]

        if method in BUILTINS or method in COMMON_ATTR_METHODS:
            # Too generic to match by name, unless called on an explicit class.
            if receiver and receiver[0].isupper() and receiver not in BUILTINS:
                return [f"{self._aliases.get(receiver, receiver)}.{method}"]
            return []
        if receiver and receiver not in BUILTINS:
            return [f"{self._aliases.get(receiver, receiver)}.{method}"]
        return [method]

    def _receiver_type(self, value, receiver: Optional[str]) -> Optional[str]:
        """Infer the class of a call receiver from local type information."""
        if receiver:
            if receiver in self._type_context:
                return self._type_context[receiver]
            return self._module_type_context.get(receiver)
        if _is_self_attr(value):
            return self._attr_types.get(value.attr)
        if isinstance(value, ast.Call):  # Foo(...).method()
            built = _constructed_type(value)
            if built and built[0].isupper():
                return built
        return None

    @staticmethod
    def _extract_uses(node) -> List[str]:
        """Extract all Name references with Load context."""
        uses = []
        for child in _walk(node):
            if isinstance(child, ast.Name) and isinstance(child.ctx, ast.Load):
                uses.append(child.id)
        return uses


def extract(source: str, file_path: str = "") -> List[ASTEntity]:
    """Module-level convenience function for extraction.

    Args:
        source: Python source code to parse
        file_path: Optional file path for context

    Returns:
        List of extracted AST entities
    """
    return ASTExtractor().extract(source, file_path)
