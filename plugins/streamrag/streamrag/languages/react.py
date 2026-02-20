"""React language extractor — extends TypeScript with React-specific semantics."""

import re
from typing import Dict, FrozenSet, List

from streamrag.languages.builtins import (
    REACT_BUILTINS,
    REACT_COMMON_METHODS,
    REACT_HOOKS,
    REACT_TYPE_BUILTINS,
    TS_BUILTINS,
    TS_COMMON_METHODS,
    TS_TYPE_BUILTINS,
)
from streamrag.languages.typescript import TypeScriptExtractor
from streamrag.models import ASTEntity


class ReactExtractor(TypeScriptExtractor):
    """Extract code entities from React TSX/JSX source with React semantics."""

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
        """Check if file has .tsx or .jsx extension.

        Args:
            file_path: Path to file

        Returns:
            True if file has supported extension
        """
        return any(file_path.endswith(ext) for ext in self.supported_extensions)

    # ── React-specific declaration patterns ──────────────────────────────

    _REACT_MEMO_PATTERN = re.compile(
        r'(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?memo\s*\(',
        re.MULTILINE,
    )

    _REACT_FORWARD_REF_PATTERN = re.compile(
        r'(?:export\s+)?(?:default\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?forwardRef\s*(?:<[^>]*>)?\s*\(',
        re.MULTILINE,
    )

    _REACT_LAZY_PATTERN = re.compile(
        r'(?:export\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?lazy\s*\(',
        re.MULTILINE,
    )

    _CREATE_CONTEXT_PATTERN = re.compile(
        r'(?:export\s+)?(?:const|let|var)\s+'
        r'(?P<name>[A-Za-z_$]\w*)\s*=\s*'
        r'(?:React\.)?createContext\s*(?:<[^>]*>)?\s*\(',
        re.MULTILINE,
    )

    _HOC_ARROW_PATTERN = re.compile(
        r'(?:export\s+)?(?:const|let|var)\s+'
        r'(?P<name>with[A-Z]\w*)\s*=\s*'
        r'(?:\([^)]*\)|[A-Za-z_$]\w*)\s*=>',
        re.MULTILINE,
    )

    _HOC_FUNC_PATTERN = re.compile(
        r'(?:export\s+)?(?:default\s+)?function\s+'
        r'(?P<name>with[A-Z]\w*)\s*\(',
        re.MULTILINE,
    )

    def _get_declaration_patterns(self) -> Dict[str, List[re.Pattern]]:
        """TypeScript patterns + React wrapper patterns."""
        base = super()._get_declaration_patterns()
        base["function"].extend([
            self._REACT_MEMO_PATTERN,
            self._REACT_FORWARD_REF_PATTERN,
            self._HOC_ARROW_PATTERN,
            self._HOC_FUNC_PATTERN,
        ])
        base["variable"].extend([
            self._REACT_LAZY_PATTERN,
            self._CREATE_CONTEXT_PATTERN,
        ])
        return base

    # ── Builtin overrides ────────────────────────────────────────────────

    _COMBINED_BUILTINS: FrozenSet[str] = TS_BUILTINS | REACT_BUILTINS | REACT_HOOKS
    _COMBINED_COMMON: FrozenSet[str] = TS_COMMON_METHODS | REACT_COMMON_METHODS
    _COMBINED_TYPE_BUILTINS: FrozenSet[str] = TS_TYPE_BUILTINS | REACT_TYPE_BUILTINS

    def _get_builtin_names(self) -> FrozenSet[str]:
        """Return TypeScript + React builtins and hooks.

        Returns:
            Frozen set of builtin names (TS + React + React hooks)
        """
        return self._COMBINED_BUILTINS

    def _get_common_methods(self) -> FrozenSet[str]:
        """Return TypeScript + React common methods.

        Returns:
            Frozen set of common method names (TS + React)
        """
        return self._COMBINED_COMMON

    def _extract_type_refs_from_text(self, text: str) -> List[str]:
        """Type refs filtered with React type builtins included."""
        refs = []
        seen = set()
        for pattern in (self._TYPE_REF_PATTERN, self._GENERIC_REF_PATTERN):
            for m in pattern.finditer(text):
                name = m.group(1)
                if name not in seen and name not in self._COMBINED_TYPE_BUILTINS:
                    seen.add(name)
                    refs.append(name)
        return refs

    # ── Post-processing pipeline ─────────────────────────────────────────

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract entities with React-specific enrichment.

        Extends TypeScript extraction with React semantics: custom hooks,
        component classification, and Props type linking.

        Args:
            source: React source code
            file_path: Optional file path

        Returns:
            List of ASTEntity with React-specific decorators and type_refs
        """
        entities = super().extract(source, file_path)
        entities = self._detect_custom_hooks(entities)
        entities = self._classify_components(entities, source)
        entities = self._link_props(entities, source)
        return entities

    _CUSTOM_HOOK_PATTERN = re.compile(r'^use[A-Z]')

    def _detect_custom_hooks(self, entities: List[ASTEntity]) -> List[ASTEntity]:
        """Tag functions named use[A-Z]* as custom hooks."""
        for entity in entities:
            if entity.entity_type == "function":
                bare = entity.name.split(".")[-1]
                if self._CUSTOM_HOOK_PATTERN.match(bare):
                    if "hook" not in entity.decorators:
                        entity.decorators.append("hook")
        return entities

    _RETURNS_JSX = re.compile(r'return\s*\(?.*?<[A-Z]', re.DOTALL)

    def _classify_components(
        self, entities: List[ASTEntity], source: str
    ) -> List[ASTEntity]:
        """Tag function components, class components, and HOCs."""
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
        self, entities: List[ASTEntity], source: str
    ) -> List[ASTEntity]:
        """Link components to their Props type via type_refs."""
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
