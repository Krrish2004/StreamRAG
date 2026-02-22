"""Shared base class for regex-based language extractors.

Provides comment/string stripping, brace-counting, call extraction,
hash computation, and scope tracking. Language-specific subclasses
provide declaration patterns, import patterns, and builtin sets.
"""

import hashlib
import re
from abc import abstractmethod
from typing import Dict, FrozenSet, List, Optional, Tuple

from streamrag.languages.base import LanguageExtractor
from streamrag.models import ASTEntity


# Reserved keywords across C-family languages that can never be valid
# declaration names.  Used to filter false entities from _METHOD_PATTERN
# matches like `if (condition)` inside class bodies.
_RESERVED_KEYWORDS: frozenset = frozenset({
    # Control flow
    "if", "else", "for", "while", "do", "switch", "case", "default",
    "break", "continue", "return", "throw", "try", "catch", "finally",
    # Operators / unary keywords
    "void", "typeof", "instanceof", "new", "delete", "sizeof",
    # Literals / values
    "true", "false", "null", "undefined", "NaN", "Infinity",
    # Self-references
    "this", "super", "self",
    # Declarators
    "var", "let", "const", "static", "final",
    "function", "class", "struct", "enum", "interface", "trait",
    # Module keywords
    "import", "export", "package", "module", "namespace",
    # Access modifiers
    "public", "private", "protected", "abstract",
    # Async
    "async", "await", "yield",
    # Misc keywords
    "in", "of", "as", "is", "with", "debugger",
    # Rust
    "loop", "match", "fn", "impl", "pub", "mod", "use", "mut", "ref",
    "crate", "where", "type", "unsafe", "dyn", "extern", "move",
})


def _sha256_short(text: str, length: int = 12) -> str:
    """Compute truncated SHA256 hash of text.

    Args:
        text: Input text to hash
        length: Number of hex digits to return (default 12)

    Returns:
        Truncated hexadecimal hash string
    """
    return hashlib.sha256(text.encode()).hexdigest()[:length]


class RegexExtractor(LanguageExtractor):
    """Abstract regex-based extractor.

    Subclasses must implement:
    - _get_declaration_patterns() -> Dict[str, List[re.Pattern]]
    - _get_import_patterns() -> List[re.Pattern]
    - _parse_import_match(match) -> List[Tuple[str, str]]
    - _get_builtin_names() -> frozenset
    - _get_common_methods() -> frozenset
    """

    # ── Comment / string stripping ──────────────────────────────────────

    # Regex to match comments and strings while preserving line structure.
    # Order matters: longest match first to avoid partial matches.
    _STRIP_PATTERN = re.compile(
        r'(?:'
        r'//[^\n]*'               # single-line comment //
        r'|/\*[\s\S]*?\*/'        # block comment /* ... */
        r"|'''[\s\S]*?'''"        # Python triple-single
        r'|"""[\s\S]*?"""'        # Python triple-double
        r"|'(?:[^'\\]|\\.)*'"     # single-quoted string
        r'|"(?:[^"\\]|\\.)*"'     # double-quoted string
        r'|`(?:[^`\\]|\\.)*`'     # backtick template literal
        r')',
        re.MULTILINE,
    )

    def _strip_comments_and_strings(self, source: str) -> str:
        """Replace comments and string contents with spaces, preserving line numbers."""
        def _replace(m: re.Match) -> str:
            """Replace matched text with spaces, preserving newlines."""
            text = m.group(0)
            # Preserve newlines so line numbers stay correct
            return re.sub(r'[^\n]', ' ', text)
        return self._STRIP_PATTERN.sub(_replace, source)

    # ── Brace counting ──────────────────────────────────────────────────

    def _find_body_end(self, stripped_lines: List[str], start_line: int) -> int:
        """Find the closing brace line for a declaration starting at start_line.

        start_line is 0-indexed into stripped_lines.
        Returns 0-indexed line number of closing brace.

        Tracks parenthesis depth so braces inside parameter type annotations
        (e.g., ``params: { a: string }``) are not counted as body braces.
        Only braces at paren_depth == 0 are considered body-level.
        """
        depth = 0
        paren_depth = 0
        found_open = False
        for i in range(start_line, len(stripped_lines)):
            line = stripped_lines[i]
            for ch in line:
                if ch == '(':
                    paren_depth += 1
                elif ch == ')':
                    if paren_depth > 0:
                        paren_depth -= 1
                elif ch == '{' and paren_depth == 0:
                    depth += 1
                    found_open = True
                elif ch == '}' and paren_depth == 0:
                    depth -= 1
                    if found_open and depth == 0:
                        return i
        # No closing brace found — return last line
        return len(stripped_lines) - 1

    # ── Call extraction ─────────────────────────────────────────────────

    _CALL_PATTERN = re.compile(r'\b([A-Za-z_]\w*)\s*\(')
    _QUALIFIED_CALL_PATTERN = re.compile(r'\b([A-Za-z_]\w*(?:\.[A-Za-z_]\w*)?)\s*\(')

    # IPC / event dispatch patterns — extract string literal arguments as call targets
    # Matches: invoke("cmd"), emit("event"), emit_all("event"), dispatch("action"),
    # listen("event"), on("event"), once("event")
    _IPC_CALL_PATTERN = re.compile(
        r'\b(?:invoke|emit(?:_\w+)?|dispatch|listen|on|once)\s*\(\s*[\'"]([A-Za-z_]\w*)[\'"]',
    )

    def _extract_calls_from_body(self, body: str) -> List[str]:
        """Extract function/method calls from a body of code."""
        builtins = self._get_builtin_names()
        common = self._get_common_methods()
        calls = []
        seen = set()
        for m in self._QUALIFIED_CALL_PATTERN.finditer(body):
            name = m.group(1)
            if name in seen:
                continue
            seen.add(name)
            # Filter builtins and common methods
            bare = name.split(".")[-1] if "." in name else name
            if bare in builtins or name in builtins:
                continue
            if "." not in name and bare in common:
                continue
            # For qualified names, only filter if the bare part is common
            # AND the receiver is a builtin
            if "." in name:
                receiver = name.split(".")[0]
                if receiver in builtins:
                    continue
                if bare in common:
                    continue
            calls.append(name)
        return calls

    def _extract_ipc_calls_from_body(self, original_body: str) -> List[str]:
        """Extract IPC/event dispatch string literal arguments as call targets.

        Parses original (non-stripped) source to capture string arguments to
        invoke(), emit(), dispatch(), listen(), on(), once() calls.
        These become additional call references for cross-language edge creation.
        """
        targets = []
        seen = set()
        for m in self._IPC_CALL_PATTERN.finditer(original_body):
            name = m.group(1)
            if name not in seen:
                seen.add(name)
                targets.append(name)
        return targets

    # ── Hash computation ────────────────────────────────────────────────

    def _compute_signature_hash(self, text: str) -> str:
        """Hash the full text (signature + body) for change detection."""
        return _sha256_short(text)

    def _compute_structure_hash(self, text: str, name: str) -> str:
        """Hash text with name removed for rename detection."""
        nameless = text.replace(name, "___", 1)
        return _sha256_short(nameless)

    # ── Scope tracking ──────────────────────────────────────────────────

    def _apply_scoping(self, entities: List[ASTEntity]) -> List[ASTEntity]:
        """Apply hierarchical scoping to entities based on nesting level.

        Uses a scope stack to build qualified names for nested entities:
        - Top-level: "ClassName"
        - Nested method: "ClassName.method_name"
        - Deeply nested: "ClassName.method_name.nested_function"

        Algorithm:
        1. Maintain scope stack tracking current nesting path
        2. For each entity, pop stack until proper nesting depth reached
        3. Push entity onto stack and update its name with scope prefix
        4. Return modified entities with qualified names

        Critical for proper name resolution in languages with nested scopes.

        Args:
            entities: List of ASTEntity objects with line_start, line_end, name

        Returns:
            Same entity list with names updated to include scope prefixes
        """
        entities.sort(key=lambda e: (e.line_start, -(e.line_end - e.line_start)))
        scope_stack: List[Tuple[str, int]] = []  # (name, line_end)
        result = []

        for entity in entities:
            # Pop scopes that have ended before this entity
            while scope_stack and entity.line_start > scope_stack[-1][1]:
                scope_stack.pop()

            if scope_stack and entity.entity_type != "import":
                parent_name = scope_stack[-1][0]
                entity.name = f"{parent_name}.{entity.name}"

            # Push classes and modules as scope containers
            # Only push module_code if it has a body (multi-line)
            if entity.entity_type == "class":
                scope_stack.append((entity.name, entity.line_end))
            elif entity.entity_type == "module_code" and entity.line_end > entity.line_start:
                scope_stack.append((entity.name, entity.line_end))

            result.append(entity)

        return result

    # ── Type reference extraction (override in subclasses) ──────────────

    _TYPE_ANNOTATION_PATTERN = re.compile(r':\s*([A-Z][A-Za-z0-9_]*)')

    def _extract_type_refs_from_text(self, text: str) -> List[str]:
        """Extract type annotation references from declaration text."""
        return []  # Default: no type refs. Override in subclasses.

    # ── Decorator extraction ────────────────────────────────────────────

    _DECORATOR_PATTERN = re.compile(r'@(\w+(?:\.\w+)*)')

    def _extract_decorators(self, lines: List[str], decl_line: int) -> List[str]:
        """Extract decorator names from lines preceding a declaration."""
        decorators = []
        i = decl_line - 1
        while i >= 0:
            line = lines[i].strip()
            m = self._DECORATOR_PATTERN.match(line)
            if m:
                decorators.append(m.group(1))
                i -= 1
            else:
                break
        decorators.reverse()
        return decorators

    # ── Inheritance extraction ──────────────────────────────────────────

    def _extract_inherits(self, match: re.Match) -> List[str]:
        """Extract inheritance list from a declaration match.

        Subclasses should override if their pattern captures an inherits group.
        """
        try:
            inherits_str = match.group("inherits")
        except IndexError:
            return []
        if not inherits_str:
            return []
        # Split on commas, strip generics, whitespace
        bases = []
        for base in inherits_str.split(","):
            base = base.strip()
            # Remove generic params
            base = re.sub(r'<[^>]*>', '', base).strip()
            # Remove keywords like 'public', 'private', etc.
            parts = base.split()
            base = parts[-1] if parts else base
            if base and base[0].isupper():
                bases.append(base)
        return bases

    # ── JSX component extraction (TS/JS only, no-op by default) ────────

    def _extract_jsx_components(self, body: str) -> List[str]:
        """Extract JSX component usage from body text. Override in TS/JS."""
        return []

    # ── Main extract pipeline ───────────────────────────────────────────

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract code entities from source code.

        Pipeline: strip -> extract imports -> extract declarations ->
        find bodies -> extract calls/types/inheritance -> apply scoping.
        """
        if not source or not source.strip():
            return []

        lines = source.split("\n")
        stripped = self._strip_comments_and_strings(source)
        stripped_lines = stripped.split("\n")
        entities: List[ASTEntity] = []

        # 1. Extract imports (use original source so string literals are intact)
        entities.extend(self._extract_imports(source, lines))

        # 2. Extract declarations
        entities.extend(self._extract_declarations(
            source, lines, stripped, stripped_lines
        ))

        # 3. Apply scoping
        entities = self._apply_scoping(entities)

        return entities

    def _extract_imports(
        self, source: str, source_lines: List[str]
    ) -> List[ASTEntity]:
        """Extract import entities using language-specific patterns."""
        entities = []
        for pattern in self._get_import_patterns():
            for m in pattern.finditer(source):
                line_num = source[:m.start()].count("\n") + 1
                end_line = source[:m.end()].count("\n") + 1
                import_pairs = self._parse_import_match(m)
                for module, name in import_pairs:
                    sig = f"import:{module}:{name}"
                    entities.append(ASTEntity(
                        entity_type="import",
                        name=name,
                        line_start=line_num,
                        line_end=end_line,
                        signature_hash=_sha256_short(sig),
                        structure_hash=_sha256_short("other:import"),
                        imports=[(module, name)],
                    ))
        return entities

    def _extract_declarations(
        self, source: str, lines: List[str],
        stripped: str, stripped_lines: List[str],
    ) -> List[ASTEntity]:
        """Extract declaration entities using language-specific patterns."""
        entities = []
        patterns = self._get_declaration_patterns()

        for entity_type, pat_list in patterns.items():
            for pattern in pat_list:
                for m in pattern.finditer(stripped):
                    name = m.group("name")
                    if not name:
                        continue
                    if name in _RESERVED_KEYWORDS:
                        continue

                    line_start = stripped[:m.start()].count("\n") + 1
                    decl_line_idx = line_start - 1  # 0-indexed

                    # For bodyless declarations (e.g., mod foo;), use match end
                    match_text = m.group(0)
                    if entity_type == "module_code" and match_text.rstrip().endswith(";"):
                        line_end = stripped[:m.end()].count("\n") + 1
                    else:
                        # Find body end via brace counting
                        line_end = self._find_body_end(stripped_lines, decl_line_idx) + 1

                        # If no braces found on this line, check if it's a one-liner
                        if line_end == line_start:
                            # For variables/type aliases, just use the match end
                            if entity_type == "variable":
                                line_end = stripped[:m.end()].count("\n") + 1

                    # Extract raw body text for call extraction
                    body_lines = lines[decl_line_idx:line_end]
                    body_text = "\n".join(body_lines)
                    stripped_body = "\n".join(stripped_lines[decl_line_idx:line_end])

                    # Extract calls
                    calls = self._extract_calls_from_body(stripped_body)

                    # Extract IPC string literal calls (from original source)
                    ipc_calls = self._extract_ipc_calls_from_body(body_text)
                    calls.extend(c for c in ipc_calls if c not in calls)

                    # Extract JSX components (TS/JS only)
                    jsx = self._extract_jsx_components(stripped_body)
                    calls.extend(c for c in jsx if c not in calls)

                    # Extract type refs
                    type_refs = self._extract_type_refs_from_text(stripped_body)

                    # Extract inherits
                    inherits = self._extract_inherits(m)

                    # Extract decorators from original lines
                    decorators = self._extract_decorators(stripped_lines, decl_line_idx)

                    # Compute hashes from original source
                    sig_text = "\n".join(lines[decl_line_idx:line_end])
                    sig_hash = self._compute_signature_hash(sig_text)
                    struct_hash = self._compute_structure_hash(sig_text, name)

                    entities.append(ASTEntity(
                        entity_type=entity_type,
                        name=name,
                        line_start=line_start,
                        line_end=line_end,
                        signature_hash=sig_hash,
                        structure_hash=struct_hash,
                        calls=calls,
                        inherits=inherits,
                        type_refs=type_refs,
                        decorators=decorators,
                    ))

        # Deduplicate by (name, line_start), keeping the most specific match
        _type_priority = {"class": 0, "module_code": 1, "variable": 2, "function": 3}
        seen: Dict[Tuple[str, int], ASTEntity] = {}
        for entity in entities:
            key = (entity.name, entity.line_start)
            if key in seen:
                existing = seen[key]
                e_span = entity.line_end - entity.line_start
                x_span = existing.line_end - existing.line_start
                e_prio = _type_priority.get(entity.entity_type, 9)
                x_prio = _type_priority.get(existing.entity_type, 9)
                # Keep the one with the smaller span, or higher-priority type
                if e_span < x_span or (e_span == x_span and e_prio < x_prio):
                    seen[key] = entity
            else:
                seen[key] = entity
        return list(seen.values())

    # ── Abstract hooks for subclasses ───────────────────────────────────

    @abstractmethod
    def _get_declaration_patterns(self) -> Dict[str, List[re.Pattern]]:
        """Return entity_type -> list of compiled regex patterns.

        Each pattern must have a named group `?P<name>` for the entity name.
        Optionally: `?P<inherits>` for inheritance list.
        """
        ...

    @abstractmethod
    def _get_import_patterns(self) -> List[re.Pattern]:
        """Return list of compiled patterns matching import statements."""
        ...

    @abstractmethod
    def _parse_import_match(self, match: re.Match) -> List[Tuple[str, str]]:
        """Parse an import regex match into (module, name) tuples."""
        ...

    @abstractmethod
    def _get_builtin_names(self) -> FrozenSet[str]:
        """Return set of builtin names to filter from calls."""
        ...

    @abstractmethod
    def _get_common_methods(self) -> FrozenSet[str]:
        """Return set of common method names to filter from bare calls."""
        ...
