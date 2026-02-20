"""C language extractor using regex-based parsing.

Simplified version of the C++ extractor: functions, structs, enums,
unions, typedefs, #define macros. No classes, namespaces, or templates.
"""

import re
from typing import Dict, FrozenSet, List, Tuple

from streamrag.languages.builtins import C_BUILTINS, C_COMMON_METHODS
from streamrag.languages.regex_base import RegexExtractor


class CExtractor(RegexExtractor):
    """Extract code entities from C source."""

    @property
    def language_id(self) -> str:
        """Return the language identifier for C.

        Returns:
            Language ID string 'c'
        """
        return "c"

    @property
    def supported_extensions(self) -> List[str]:
        """Return file extensions handled by this extractor.

        Returns:
            List containing '.c' extension
        """
        return [".c"]

    def can_handle(self, file_path: str) -> bool:
        """Check if this extractor can handle the given file.

        Args:
            file_path: Path to source file

        Returns:
            True if file has .c extension
        """
        return file_path.endswith(".c")

    # ── Comment/string stripping ────────────────────────────────────────

    _C_STRIP_PATTERN = re.compile(
        r'(?:'
        r'//[^\n]*'               # line comment
        r'|/\*[\s\S]*?\*/'        # block comment
        r"|'(?:[^'\\]|\\.)*'"     # char literal
        r'|"(?:[^"\\]|\\.)*"'     # string literal
        r')',
        re.MULTILINE,
    )

    def _strip_comments_and_strings(self, source: str) -> str:
        """Remove C comments and string literals from source code.

        Strips line comments (//), block comments (/* */), char literals ('x'),
        and string literals ("foo"). Replaces each stripped token with spaces
        to preserve line numbers.

        Args:
            source: C source code to process

        Returns:
            Source code with comments and strings replaced by spaces
        """
        def _replace(m: re.Match) -> str:
            """Replace matched text with spaces, preserving newlines."""
            return re.sub(r'[^\n]', ' ', m.group(0))
        return self._C_STRIP_PATTERN.sub(_replace, source)

    # ── Declaration patterns ────────────────────────────────────────────

    _FUNC_PATTERN = re.compile(
        r'(?:(?:static|inline|extern)\s+)*'
        r'(?:[\w*]+\s+)+?'
        r'(?P<name>[A-Za-z_]\w*)\s*\([^)]*\)\s*\{',
        re.MULTILINE,
    )

    _STRUCT_PATTERN = re.compile(
        r'(?:typedef\s+)?struct\s+(?P<name>[A-Za-z_]\w*)\s*\{',
        re.MULTILINE,
    )

    _ENUM_PATTERN = re.compile(
        r'(?:typedef\s+)?enum\s+(?P<name>[A-Za-z_]\w*)\s*\{',
        re.MULTILINE,
    )

    _UNION_PATTERN = re.compile(
        r'(?:typedef\s+)?union\s+(?P<name>[A-Za-z_]\w*)\s*\{',
        re.MULTILINE,
    )

    _TYPEDEF_PATTERN = re.compile(
        r'typedef\s+.*?\s+(?P<name>[A-Za-z_]\w*)\s*;',
        re.MULTILINE,
    )

    _DEFINE_PATTERN = re.compile(
        r'#\s*define\s+(?P<name>[A-Za-z_]\w*)(?:\s*\([^)]*\))?',
        re.MULTILINE,
    )

    def _get_declaration_patterns(self) -> Dict[str, List[re.Pattern]]:
        """Return regex patterns for C declarations grouped by entity type.

        Patterns match:
        - function: function definitions (return_type name(params) {...})
        - class: structs, enums, unions
        - variable: typedefs, #define macros

        Returns:
            Dictionary mapping entity type to list of compiled regex patterns
        """
        return {
            "function": [self._FUNC_PATTERN],
            "class": [self._STRUCT_PATTERN, self._ENUM_PATTERN, self._UNION_PATTERN],
            "variable": [self._TYPEDEF_PATTERN, self._DEFINE_PATTERN],
        }

    # ── Import patterns ─────────────────────────────────────────────────

    _INCLUDE_LOCAL = re.compile(
        r'#\s*include\s+"(?P<path>[^"]+)"',
        re.MULTILINE,
    )
    _INCLUDE_SYSTEM = re.compile(
        r'#\s*include\s+<(?P<path>[^>]+)>',
        re.MULTILINE,
    )

    def _get_import_patterns(self) -> List[re.Pattern]:
        """Return regex patterns for C include directives.

        Matches:
        - Local includes: #include "header.h"
        - System includes: #include <stdio.h>

        Returns:
            List of compiled include patterns
        """
        return [self._INCLUDE_LOCAL, self._INCLUDE_SYSTEM]

    def _parse_import_match(self, match: re.Match) -> List[Tuple[str, str]]:
        """Parse C include directive into (module_path, imported_name) pairs.

        Handles:
        - Local includes: #include "foo.h" → [(".", "foo.h")]
        - System includes: #include <stdio.h> → [("", "stdio.h")]

        Args:
            match: Regex match object from one of the include patterns

        Returns:
            List with single tuple of (module_path, header_path)
        """
        pattern = match.re
        path = match.group("path")
        if pattern is self._INCLUDE_LOCAL:
            return [(".", path)]
        elif pattern is self._INCLUDE_SYSTEM:
            return [("", path)]
        return []

    # ── Builtin filters ─────────────────────────────────────────────────

    def _get_builtin_names(self) -> FrozenSet[str]:
        """Return C language built-in type names.

        Returns:
            Frozen set of C primitive types and standard library types
        """
        return C_BUILTINS

    def _get_common_methods(self) -> FrozenSet[str]:
        """Return common function names across C standard library.

        Returns:
            Frozen set of frequently-used libc function names
        """
        return C_COMMON_METHODS
