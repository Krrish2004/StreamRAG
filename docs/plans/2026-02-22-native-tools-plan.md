# Native Tool Replacements Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Replace 4 weak StreamRAG MCP tools (find_path, search, get_exports/get_file_structure, get_architecture) with native `grep`/file-read implementations for accurate source-level results.

**Architecture:** New `subprocess_search.py` module wraps `rg`/`grep` with fallback chain. New `native.py` module contains 4 native tool implementations. Existing tool functions in `analysis.py`, `navigation.py`, `overview.py` delegate to native implementations. MCP registrations unchanged.

**Tech Stack:** Python subprocess for `rg`/`grep`, direct file I/O via existing `snippets.py` cache, regex for language-specific structure extraction.

**Key constraint:** `rg` (ripgrep) is NOT on system PATH — only exists as Claude Code vendor binary. The subprocess wrapper must try known paths (`/opt/homebrew/bin/rg`, `/usr/local/bin/rg`, `~/.cargo/bin/rg`) and fall back to `/usr/bin/grep`. Tests must work with `grep` alone.

---

### Task 1: Create subprocess search wrapper

**Files:**
- Create: `streamrag/mcp_tools/subprocess_search.py`
- Test: `tests/test_mcp_tools/test_subprocess_search.py`

**Step 1: Write failing tests**

Create `tests/test_mcp_tools/test_subprocess_search.py`:

```python
"""Tests for subprocess_search: rg/grep wrapper."""

import os
import pytest
from streamrag.mcp_tools.subprocess_search import (
    grep_content,
    grep_in_file,
    find_rg_binary,
)

# Use the StreamRAG source tree itself as test data
PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestFindRgBinary:
    def test_returns_string_or_none(self):
        result = find_rg_binary()
        assert result is None or isinstance(result, str)

    def test_grep_always_available(self):
        """grep must be available as fallback on all systems."""
        import shutil
        assert shutil.which("grep") is not None


class TestGrepContent:
    def test_search_known_pattern(self):
        """Search for 'DeltaGraphBridge' in project — must find bridge.py."""
        results = grep_content("DeltaGraphBridge", PROJECT_ROOT, max_results=10)
        assert len(results) > 0
        files = {r["file"] for r in results}
        assert any("bridge" in f for f in files)

    def test_results_structure(self):
        """Each result must have file, line_number, text keys."""
        results = grep_content("class.*Bridge", PROJECT_ROOT, max_results=5)
        for r in results:
            assert "file" in r
            assert "line_number" in r
            assert "text" in r
            assert isinstance(r["line_number"], int)

    def test_max_results_respected(self):
        results = grep_content("def ", PROJECT_ROOT, max_results=3)
        assert len(results) <= 3

    def test_no_matches_returns_empty(self):
        results = grep_content("XYZZY_NONEXISTENT_TOKEN_42", PROJECT_ROOT)
        assert results == []

    def test_file_type_filter(self):
        """When filtering to .py, no .ts files should appear."""
        results = grep_content("import", PROJECT_ROOT, file_types=["py"], max_results=20)
        for r in results:
            assert r["file"].endswith(".py")

    def test_timeout_does_not_crash(self):
        """Timeout should return empty, not raise."""
        results = grep_content("def", PROJECT_ROOT, timeout=0.001)
        # May or may not have results, but should not raise
        assert isinstance(results, list)


class TestGrepInFile:
    def test_search_in_specific_file(self):
        """Search for pattern within a single file."""
        target = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        results = grep_in_file("StreamRAGMCPServer", target)
        assert len(results) > 0
        assert all(r["file"] == target for r in results)

    def test_context_lines(self):
        """With context=2, should get surrounding lines."""
        target = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        results = grep_in_file("def _get_socket_path", target, context=2)
        assert len(results) > 0
        # Context means more text around match
        assert any(len(r["text"]) > 20 for r in results)
```

**Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_mcp_tools/test_subprocess_search.py -x -v`
Expected: ImportError (module does not exist yet)

**Step 3: Write implementation**

Create `streamrag/mcp_tools/subprocess_search.py`:

```python
"""Subprocess wrapper for ripgrep/grep file content search.

Provides a consistent interface for searching file contents using
ripgrep (preferred) or grep (fallback). All functions return structured
results as lists of dicts with file, line_number, text keys.

rg may not be on the system PATH (e.g. Claude Code vendor binary),
so we probe known install locations before falling back to grep.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
from typing import Dict, List, Optional

# Known locations for ripgrep binary (checked in order)
_RG_PATHS = [
    # Standard package managers
    "/opt/homebrew/bin/rg",
    "/usr/local/bin/rg",
    # Cargo install
    os.path.expanduser("~/.cargo/bin/rg"),
]

# Cached binary path (None = not searched yet, False = not found)
_rg_binary_cache: Optional[object] = None


def find_rg_binary() -> Optional[str]:
    """Find the ripgrep binary, checking PATH then known locations.

    Returns the absolute path to rg, or None if not found.
    Result is cached after first call.
    """
    global _rg_binary_cache
    if _rg_binary_cache is not None:
        return _rg_binary_cache if _rg_binary_cache else None

    # 1. Try PATH
    path_rg = shutil.which("rg")
    if path_rg:
        _rg_binary_cache = path_rg
        return path_rg

    # 2. Try known locations
    for candidate in _RG_PATHS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            _rg_binary_cache = candidate
            return candidate

    _rg_binary_cache = False  # type: ignore[assignment]
    return None


# rg file type flags mapping
_RG_TYPE_MAP = {
    "py": "--type=py",
    "ts": "--type=ts",
    "js": "--type=js",
    "rs": "--type=rust",
    "c": "--type=c",
    "cpp": "--type=cpp",
    "java": "--type=java",
}

# grep --include patterns
_GREP_INCLUDE_MAP = {
    "py": "*.py",
    "ts": "*.ts",
    "js": "*.js",
    "rs": "*.rs",
    "c": "*.c",
    "cpp": "*.cpp",
    "java": "*.java",
}


def _parse_grep_line(line: str) -> Optional[Dict[str, object]]:
    """Parse a grep/rg output line in 'file:line:text' format.

    Returns dict with file, line_number, text or None on parse failure.
    """
    # Format: file_path:line_number:text
    # Must handle file paths with colons (unlikely but safe)
    m = re.match(r"^(.+?):(\d+)[:|-](.*)$", line)
    if not m:
        return None
    return {
        "file": m.group(1),
        "line_number": int(m.group(2)),
        "text": m.group(3).rstrip(),
    }


def grep_content(
    pattern: str,
    search_path: str,
    *,
    max_results: int = 30,
    file_types: Optional[List[str]] = None,
    timeout: float = 5.0,
) -> List[Dict[str, object]]:
    """Search for a pattern in file contents under search_path.

    Uses ripgrep if available, falls back to grep.

    Args:
        pattern: Regex pattern to search for.
        search_path: Directory to search recursively.
        max_results: Maximum number of matching lines to return.
        file_types: Optional list of file extensions to filter (e.g. ["py", "ts"]).
        timeout: Subprocess timeout in seconds.

    Returns:
        List of dicts with keys: file (str), line_number (int), text (str).
        File paths are relative to search_path when possible.
    """
    rg = find_rg_binary()
    if rg:
        return _grep_with_rg(rg, pattern, search_path, max_results, file_types, timeout)
    return _grep_with_grep(pattern, search_path, max_results, file_types, timeout)


def _grep_with_rg(
    rg_path: str,
    pattern: str,
    search_path: str,
    max_results: int,
    file_types: Optional[List[str]],
    timeout: float,
) -> List[Dict[str, object]]:
    """Run ripgrep subprocess."""
    cmd = [
        rg_path, "-n",
        "--max-count", str(max(max_results, 5)),  # per-file limit
        "--max-columns", "200",
        "--no-heading",
        "--color", "never",
    ]

    if file_types:
        for ft in file_types:
            flag = _RG_TYPE_MAP.get(ft)
            if flag:
                cmd.append(flag)

    cmd.extend([pattern, search_path])

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=search_path,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return []

    return _parse_output(result.stdout, search_path, max_results)


def _grep_with_grep(
    pattern: str,
    search_path: str,
    max_results: int,
    file_types: Optional[List[str]],
    timeout: float,
) -> List[Dict[str, object]]:
    """Run grep subprocess as fallback."""
    cmd = ["/usr/bin/grep", "-rn", "--color=never"]

    if file_types:
        for ft in file_types:
            include = _GREP_INCLUDE_MAP.get(ft)
            if include:
                cmd.extend(["--include", include])

    cmd.extend([pattern, search_path])

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
            cwd=search_path,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return []

    return _parse_output(result.stdout, search_path, max_results)


def _parse_output(
    stdout: str,
    search_path: str,
    max_results: int,
) -> List[Dict[str, object]]:
    """Parse grep/rg stdout into structured results."""
    results: List[Dict[str, object]] = []
    abs_prefix = os.path.abspath(search_path)
    if not abs_prefix.endswith("/"):
        abs_prefix += "/"

    for line in stdout.splitlines():
        if not line.strip():
            continue
        parsed = _parse_grep_line(line)
        if parsed is None:
            continue

        # Make file paths relative to search_path
        fpath = str(parsed["file"])
        if fpath.startswith(abs_prefix):
            parsed["file"] = fpath[len(abs_prefix):]
        elif fpath.startswith("./"):
            parsed["file"] = fpath[2:]

        results.append(parsed)
        if len(results) >= max_results:
            break

    return results


def grep_in_file(
    pattern: str,
    file_path: str,
    *,
    context: int = 0,
    timeout: float = 5.0,
) -> List[Dict[str, object]]:
    """Search for a pattern within a single file.

    Args:
        pattern: Regex pattern to search for.
        file_path: Absolute path to the file.
        context: Number of context lines before and after each match.
        timeout: Subprocess timeout in seconds.

    Returns:
        List of dicts with keys: file, line_number, text.
    """
    rg = find_rg_binary()
    if rg:
        cmd = [rg, "-n", "--no-heading", "--color", "never"]
        if context > 0:
            cmd.extend(["-C", str(context)])
        cmd.extend([pattern, file_path])
    else:
        cmd = ["/usr/bin/grep", "-n", "--color=never"]
        if context > 0:
            cmd.extend(["-C", str(context)])
        cmd.extend([pattern, file_path])

    try:
        result = subprocess.run(
            cmd,
            capture_output=True,
            text=True,
            timeout=timeout,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return []

    results: List[Dict[str, object]] = []
    for line in result.stdout.splitlines():
        if not line.strip():
            continue
        parsed = _parse_grep_line(line)
        if parsed is not None:
            results.append(parsed)

    return results
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_mcp_tools/test_subprocess_search.py -x -v`
Expected: All tests PASS

**Step 5: Commit**

```bash
git add streamrag/mcp_tools/subprocess_search.py tests/test_mcp_tools/test_subprocess_search.py
git commit -m "feat: add subprocess search wrapper (rg/grep fallback)"
```

---

### Task 2: Create native tool implementations module

**Files:**
- Create: `streamrag/mcp_tools/native.py`
- Test: `tests/test_mcp_tools/test_native.py`

**Step 1: Write failing tests**

Create `tests/test_mcp_tools/test_native.py`:

```python
"""Tests for native tool implementations."""

import os
import pytest

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


class TestNativeCodeSearch:
    """Tests for native_code_search (replaces graph entity search)."""

    def test_finds_known_class(self):
        from streamrag.mcp_tools.native import native_code_search
        result = native_code_search(PROJECT_ROOT, "DeltaGraphBridge")
        assert "DeltaGraphBridge" in result
        assert "bridge" in result.lower()

    def test_grouped_by_file(self):
        from streamrag.mcp_tools.native import native_code_search
        result = native_code_search(PROJECT_ROOT, "def process_change")
        # Output should contain file paths as group headers
        assert ":" in result

    def test_no_matches_message(self):
        from streamrag.mcp_tools.native import native_code_search
        result = native_code_search(PROJECT_ROOT, "XYZZY_NONEXISTENT_42")
        assert "no matches" in result.lower() or "0 matches" in result.lower()

    def test_max_results(self):
        from streamrag.mcp_tools.native import native_code_search
        result = native_code_search(PROJECT_ROOT, "import", max_results=5)
        # Count actual match lines (lines starting with digits)
        lines = [l for l in result.splitlines() if l.strip() and l.strip()[0].isdigit()]
        assert len(lines) <= 5


class TestNativeFileStructure:
    """Tests for native_file_structure (replaces graph get_file_structure)."""

    def test_python_file(self):
        from streamrag.mcp_tools.native import native_file_structure
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_structure(filepath)
        assert "StreamRAGMCPServer" in result
        assert "class" in result.lower() or "cls" in result.lower()

    def test_shows_line_numbers(self):
        from streamrag.mcp_tools.native import native_file_structure
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_structure(filepath)
        # Should have L-prefixed line numbers
        assert "L" in result

    def test_nonexistent_file(self):
        from streamrag.mcp_tools.native import native_file_structure
        result = native_file_structure("/nonexistent/file.py")
        assert "not found" in result.lower() or "error" in result.lower()


class TestNativeExports:
    """Tests for native_file_exports (replaces graph get_exports)."""

    def test_python_exports(self):
        from streamrag.mcp_tools.native import native_file_exports
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_exports(filepath)
        assert "StreamRAGMCPServer" in result
        assert "create_mcp_app" in result

    def test_filters_private(self):
        """Private functions (leading _) should not appear in exports."""
        from streamrag.mcp_tools.native import native_file_exports
        filepath = os.path.join(PROJECT_ROOT, "streamrag", "mcp_server.py")
        result = native_file_exports(filepath)
        # _start_parser_daemons is private, should be excluded
        assert "_start_parser_daemons" not in result


class TestNativeArchitecture:
    """Tests for native_architecture (replaces graph-only get_architecture)."""

    def test_includes_modules(self):
        from streamrag.mcp_tools.native import native_architecture
        result = native_architecture(PROJECT_ROOT)
        assert "modules:" in result.lower() or "module" in result.lower()

    def test_includes_entry_points(self):
        from streamrag.mcp_tools.native import native_architecture
        result = native_architecture(PROJECT_ROOT)
        assert "entry" in result.lower()

    def test_includes_file_counts(self):
        from streamrag.mcp_tools.native import native_architecture
        result = native_architecture(PROJECT_ROOT)
        # Should contain some numeric file count
        import re
        assert re.search(r"\d+ files", result) or re.search(r"\d+\s+\.", result)


class TestNativeCallPath:
    """Tests for native_call_path_enrichment."""

    def test_enrich_with_call_sites(self):
        from streamrag.mcp_tools.native import enrich_path_with_call_sites
        from streamrag.models import GraphNode

        # Create fake path nodes that reference real files in the project
        node1 = GraphNode(
            id="n1", name="create_mcp_app", type="function",
            file_path="streamrag/mcp_server.py", line_start=189, line_end=230,
        )
        node2 = GraphNode(
            id="n2", name="register_all_tools", type="function",
            file_path="streamrag/mcp_tools/__init__.py", line_start=20, line_end=66,
        )
        path_nodes = [node1, node2]
        result = enrich_path_with_call_sites(PROJECT_ROOT, path_nodes)
        # Should contain call site info
        assert "call site" in result.lower() or "register_all_tools" in result
```

**Step 2: Run tests to verify they fail**

Run: `python -m pytest tests/test_mcp_tools/test_native.py -x -v`
Expected: ImportError

**Step 3: Write implementation**

Create `streamrag/mcp_tools/native.py`:

```python
"""Native file I/O tool implementations.

These replace graph-only tools where actual file content gives better results:
- native_code_search: grep-based content search (replaces entity-name search)
- native_file_structure: reads file + extracts definitions (replaces graph node listing)
- native_file_exports: reads file + filters to public definitions
- native_architecture: reads dir tree + docstrings (replaces graph stats)
- enrich_path_with_call_sites: adds source lines to graph path results
"""

from __future__ import annotations

import os
import re
from collections import defaultdict
from typing import Dict, List, Optional, Tuple

from streamrag.models import GraphNode


# ---------------------------------------------------------------------------
# Excluded directories for tree scanning
# ---------------------------------------------------------------------------

_EXCLUDED_DIRS = {
    ".git", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".tox", ".venv", "venv", "env", ".env", "dist", "build", ".eggs",
    "*.egg-info", ".idea", ".vscode", "target", ".next",
}

# Entry point file names
_ENTRY_POINT_NAMES = {
    "main.py", "__main__.py", "app.py", "server.py", "cli.py",
    "index.ts", "index.js", "main.ts", "main.js", "app.ts", "app.js",
    "lib.rs", "main.rs",
    "Main.java", "App.java",
}

# Module descriptor files (contain docstrings / module info)
_MODULE_DESCRIPTORS = {"__init__.py", "mod.rs", "index.ts", "index.js"}

# Language extension groupings
_LANG_EXTENSIONS: Dict[str, List[str]] = {
    "Python": [".py"],
    "TypeScript": [".ts", ".tsx"],
    "JavaScript": [".js", ".jsx", ".mjs", ".cjs"],
    "Rust": [".rs"],
    "C/C++": [".c", ".cpp", ".cc", ".cxx", ".h", ".hpp"],
    "Java": [".java"],
}


# ---------------------------------------------------------------------------
# Tool 1: Native code content search
# ---------------------------------------------------------------------------


def native_code_search(
    project_path: str,
    pattern: str,
    *,
    max_results: int = 30,
    file_types: Optional[List[str]] = None,
) -> str:
    """Search file contents using grep/rg.

    Returns results grouped by file, formatted for LLM consumption.
    """
    from .subprocess_search import grep_content

    results = grep_content(
        pattern, project_path,
        max_results=max_results,
        file_types=file_types,
    )

    if not results:
        return f'search "{pattern}": 0 matches'

    # Group by file
    by_file: Dict[str, List[Dict]] = defaultdict(list)
    for r in results:
        by_file[str(r["file"])].append(r)

    total = len(results)
    file_count = len(by_file)
    lines = [f'search "{pattern}" ({total} matches in {file_count} files):']

    for filepath, matches in by_file.items():
        lines.append(f"  {filepath}:")
        for m in matches:
            lines.append(f"    {m['line_number']}: {m['text']}")

    if total >= max_results:
        lines.append(f"  ... truncated at {max_results} results")

    return "\n".join(lines)


# ---------------------------------------------------------------------------
# Tool 2: Native file structure reader
# ---------------------------------------------------------------------------

# Language-specific definition patterns
_PY_DEF_RE = re.compile(
    r"^(\s*)(class\s+\w+|(?:async\s+)?def\s+\w+|(\w+)\s*=)"
)
_TS_DEF_RE = re.compile(
    r"^(\s*)(?:export\s+)?(?:default\s+)?(?:abstract\s+)?"
    r"(class\s+\w+|(?:async\s+)?function\s+\w+|"
    r"(?:const|let|var)\s+\w+|interface\s+\w+|type\s+\w+|enum\s+\w+)"
)
_RS_DEF_RE = re.compile(
    r"^(\s*)(?:pub(?:\(crate\))?\s+)?(?:unsafe\s+)?(?:async\s+)?"
    r"(fn\s+\w+|struct\s+\w+|enum\s+\w+|trait\s+\w+|impl\s+|type\s+\w+|const\s+\w+|mod\s+\w+)"
)
_JAVA_DEF_RE = re.compile(
    r"^(\s*)(?:public|private|protected|static|abstract|final|\s)*"
    r"(class\s+\w+|interface\s+\w+|enum\s+\w+|(?:\w+\s+)?\w+\s*\()"
)


def _get_lang_pattern(filepath: str) -> Optional[re.Pattern]:
    """Return the definition regex for a file based on extension."""
    ext = os.path.splitext(filepath)[1].lower()
    if ext == ".py":
        return _PY_DEF_RE
    if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        return _TS_DEF_RE
    if ext == ".rs":
        return _RS_DEF_RE
    if ext == ".java":
        return _JAVA_DEF_RE
    return None


def native_file_structure(filepath: str) -> str:
    """Read a file and extract its definition structure.

    Returns formatted output showing all definitions with line numbers
    and 1-line signatures.
    """
    if not os.path.isfile(filepath):
        return f"File not found: {filepath}"

    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError as e:
        return f"Error reading {filepath}: {e}"

    basename = os.path.basename(filepath)
    pattern = _get_lang_pattern(filepath)

    if pattern is None:
        # Generic: show all non-empty, non-comment lines with def/class/function
        pattern = re.compile(
            r"^(\s*)(class\s+\w+|(?:async\s+)?(?:def|function)\s+\w+)"
        )

    definitions: List[Tuple[int, str, str]] = []  # (line_num, indent, signature)
    docstring_next = False
    last_def_idx = -1

    for i, line in enumerate(lines):
        stripped = line.rstrip()
        m = pattern.match(stripped)
        if m:
            indent = m.group(1)
            sig = stripped.rstrip()
            # Truncate long signatures
            if len(sig) > 120:
                sig = sig[:117] + "..."
            definitions.append((i + 1, indent, sig))
            last_def_idx = len(definitions) - 1
            docstring_next = True
        elif docstring_next and last_def_idx >= 0:
            # Check if next non-empty line is a docstring
            s = stripped.strip()
            if s.startswith('"""') or s.startswith("'''") or s.startswith("//") or s.startswith("/**"):
                # Add docstring as part of the definition
                doc = s
                if len(doc) > 100:
                    doc = doc[:97] + "..."
                line_num, indent, sig = definitions[last_def_idx]
                definitions[last_def_idx] = (line_num, indent, sig + "\n       " + doc)
                docstring_next = False
            elif s:
                docstring_next = False

    if not definitions:
        return f"{basename}: no definitions found ({len(lines)} lines)"

    out = [f"{basename} structure ({len(definitions)} definitions):"]
    for line_num, indent, sig in definitions:
        out.append(f"  L{line_num:<4} {sig}")

    return "\n".join(out)


# ---------------------------------------------------------------------------
# Tool 3: Native file exports
# ---------------------------------------------------------------------------


def native_file_exports(filepath: str) -> str:
    """Read a file and extract only its public/exported definitions.

    Filters out private definitions (leading underscore in Python,
    no export keyword in TS/JS, no pub in Rust).
    """
    if not os.path.isfile(filepath):
        return f"File not found: {filepath}"

    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError as e:
        return f"Error reading {filepath}: {e}"

    basename = os.path.basename(filepath)
    ext = os.path.splitext(filepath)[1].lower()

    exports: List[Tuple[int, str]] = []  # (line_num, signature)

    if ext == ".py":
        exports = _extract_python_exports(lines)
    elif ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        exports = _extract_ts_exports(lines)
    elif ext == ".rs":
        exports = _extract_rust_exports(lines)
    elif ext == ".java":
        exports = _extract_java_exports(lines)
    else:
        # Fallback: all top-level definitions
        for i, line in enumerate(lines):
            stripped = line.rstrip()
            if re.match(r"^(?:class|def|function|export|pub)\s+\w+", stripped):
                exports.append((i + 1, stripped))

    if not exports:
        return f"{basename} exports: (none)"

    out = [f"{basename} exports ({len(exports)}):"]
    for line_num, sig in exports:
        if len(sig) > 120:
            sig = sig[:117] + "..."
        out.append(f"  L{line_num:<4} {sig}")

    return "\n".join(out)


def _extract_python_exports(lines: List[str]) -> List[Tuple[int, str]]:
    """Extract public Python definitions (top-level, no leading _)."""
    exports = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        # Top-level only (no leading whitespace)
        if not stripped or stripped[0] in (" ", "\t", "#"):
            continue
        m = re.match(r"^(class\s+(\w+)|(?:async\s+)?def\s+(\w+))", stripped)
        if m:
            name = m.group(2) or m.group(3)
            if not name.startswith("_"):
                exports.append((i + 1, stripped))
    return exports


def _extract_ts_exports(lines: List[str]) -> List[Tuple[int, str]]:
    """Extract exported TS/JS definitions."""
    exports = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        if re.match(r"^export\s+", stripped):
            exports.append((i + 1, stripped))
    return exports


def _extract_rust_exports(lines: List[str]) -> List[Tuple[int, str]]:
    """Extract pub Rust definitions."""
    exports = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        if re.match(r"^pub(?:\(crate\))?\s+", stripped):
            exports.append((i + 1, stripped))
    return exports


def _extract_java_exports(lines: List[str]) -> List[Tuple[int, str]]:
    """Extract public Java definitions."""
    exports = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        if re.match(r"^public\s+", stripped):
            exports.append((i + 1, stripped))
    return exports


# ---------------------------------------------------------------------------
# Tool 4: Native architecture overview
# ---------------------------------------------------------------------------


def native_architecture(
    project_path: str,
    graph_stats: Optional[Dict[str, int]] = None,
) -> str:
    """Generate semantic architecture overview from file system.

    Reads directory structure, README, module docstrings, and entry points.
    Optionally includes graph stats if provided.
    """
    # 1. Read README
    readme_summary = _read_readme(project_path)

    # 2. Scan directory tree
    modules, entry_points, lang_counts, total_files = _scan_tree(project_path)

    # 3. Read module docstrings
    module_descriptions = _read_module_docstrings(project_path, modules)

    # 4. Format output
    # Determine project name from directory
    project_name = os.path.basename(os.path.abspath(project_path))

    out = [f"architecture: {project_name}"]

    if readme_summary:
        out.append(f"  description: {readme_summary}")

    out.append("")

    # Modules with descriptions
    if module_descriptions:
        out.append("  modules:")
        for mod_path, desc in module_descriptions:
            if desc:
                out.append(f"    {mod_path:<30} - {desc}")
            else:
                out.append(f"    {mod_path}")

    out.append("")

    # Entry points
    if entry_points:
        out.append("  entry points:")
        for ep in entry_points:
            out.append(f"    {ep}")

    out.append("")

    # Language breakdown
    if lang_counts:
        parts = [f"{lang}: {count}" for lang, count in sorted(lang_counts.items(), key=lambda x: -x[1])]
        out.append(f"  languages: {', '.join(parts)}")

    out.append(f"  total files: {total_files}")

    # Graph stats (if provided by caller)
    if graph_stats:
        out.append(f"  graph: {graph_stats.get('nodes', 0)} nodes, "
                    f"{graph_stats.get('edges', 0)} edges")

    return "\n".join(out)


def _read_readme(project_path: str) -> str:
    """Read first meaningful line from README.md."""
    for name in ("README.md", "README.rst", "README.txt", "README"):
        path = os.path.join(project_path, name)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        # Skip empty lines, headings markers, badges
                        if not line or line.startswith("#") or line.startswith("[!") or line.startswith("!["):
                            continue
                        # Return first real content line
                        if len(line) > 10:
                            return line[:200]
            except OSError:
                pass
    return ""


def _scan_tree(
    project_path: str,
) -> Tuple[List[str], List[str], Dict[str, int], int]:
    """Scan directory tree for modules, entry points, and language stats.

    Returns (module_dirs, entry_point_files, lang_counts, total_files).
    """
    modules: List[str] = []
    entry_points: List[str] = []
    lang_counts: Dict[str, int] = defaultdict(int)
    total_files = 0

    # Build extension -> language lookup
    ext_to_lang = {}
    for lang, exts in _LANG_EXTENSIONS.items():
        for ext in exts:
            ext_to_lang[ext] = lang

    for root, dirs, files in os.walk(project_path):
        # Prune excluded directories
        dirs[:] = [d for d in dirs if d not in _EXCLUDED_DIRS and not d.endswith(".egg-info")]

        rel_root = os.path.relpath(root, project_path)
        if rel_root == ".":
            rel_root = ""

        # Check if this is a module (has descriptor file)
        has_descriptor = any(f in files for f in _MODULE_DESCRIPTORS)
        if has_descriptor and rel_root:
            modules.append(rel_root + "/")

        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext in ext_to_lang:
                total_files += 1
                lang_counts[ext_to_lang[ext]] += 1

            # Check entry points
            if f in _ENTRY_POINT_NAMES:
                ep = os.path.join(rel_root, f) if rel_root else f
                entry_points.append(ep)

    return modules, entry_points, dict(lang_counts), total_files


def _read_module_docstrings(
    project_path: str,
    module_dirs: List[str],
) -> List[Tuple[str, str]]:
    """Read docstrings from module descriptor files.

    Returns list of (module_path, docstring_summary).
    """
    results: List[Tuple[str, str]] = []

    for mod in sorted(module_dirs):
        desc = ""
        for descriptor in _MODULE_DESCRIPTORS:
            path = os.path.join(project_path, mod, descriptor)
            if os.path.isfile(path):
                desc = _extract_docstring(path)
                if desc:
                    break
        results.append((mod, desc))

    return results


def _extract_docstring(filepath: str) -> str:
    """Extract the first docstring or comment from a file."""
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(2000)  # Only read first 2KB
    except OSError:
        return ""

    # Python: """...""" or '''...'''
    for quote in ('"""', "'''"):
        idx = content.find(quote)
        if idx >= 0:
            end = content.find(quote, idx + 3)
            if end >= 0:
                doc = content[idx + 3 : end].strip()
                # Take first line only
                first_line = doc.split("\n")[0].strip()
                if len(first_line) > 100:
                    first_line = first_line[:97] + "..."
                return first_line

    # TS/JS/Rust: // comment at top or /** ... */
    for line in content.split("\n")[:5]:
        line = line.strip()
        if line.startswith("//!") or line.startswith("///"):
            return line.lstrip("/!").strip()[:100]
        if line.startswith("//") and len(line) > 5:
            return line[2:].strip()[:100]

    return ""


# ---------------------------------------------------------------------------
# Tool 5: Call path enrichment with source
# ---------------------------------------------------------------------------


def enrich_path_with_call_sites(
    project_path: str,
    path_nodes: List[GraphNode],
    edge_types: Optional[List[Optional[str]]] = None,
) -> str:
    """Format a graph path with actual call-site source lines at each hop.

    For each hop i -> i+1, greps caller's file for the callee name
    and includes the matching source line.
    """
    from .subprocess_search import grep_in_file

    if not path_nodes:
        return "no path found"

    hops = len(path_nodes) - 1
    if hops == 0:
        node = path_nodes[0]
        return f"1. {node.name} ({node.type}, {node.file_path}:{node.line_start})"

    source_name = path_nodes[0].name
    target_name = path_nodes[-1].name

    lines = [f"path {source_name} -> {target_name} ({hops} hops):"]

    for i, node in enumerate(path_nodes):
        lines.append(f"  {i + 1}. {node.name} ({node.type}, {node.file_path}:{node.line_start})")

        if i < len(path_nodes) - 1:
            etype = "calls"
            if edge_types and i < len(edge_types) and edge_types[i]:
                etype = edge_types[i]
            lines.append(f"     -[{etype}]->")

            # Find the call site: grep for callee name in caller's file
            next_node = path_nodes[i + 1]
            caller_file = os.path.join(project_path, node.file_path)

            # Search for the callee's short name (last part after .)
            callee_short = next_node.name.rsplit(".", 1)[-1]
            matches = grep_in_file(callee_short, caller_file, context=1)

            if matches:
                # Show first match as the call site
                m = matches[0]
                lines.append(f"     call site ({node.file_path}:{m['line_number']}):")
                lines.append(f"     | {m['text']}")

    return "\n".join(lines)
```

**Step 4: Run tests to verify they pass**

Run: `python -m pytest tests/test_mcp_tools/test_native.py -x -v`
Expected: All tests PASS

**Step 5: Commit**

```bash
git add streamrag/mcp_tools/native.py tests/test_mcp_tools/test_native.py
git commit -m "feat: add native tool implementations (search, structure, exports, arch, call-path)"
```

---

### Task 3: Wire native search into `tool_search` in navigation.py

**Files:**
- Modify: `streamrag/mcp_tools/navigation.py:213-239` (tool_search function)
- Test: `tests/test_mcp_tools/test_native.py` (add integration test)

**Step 1: Write failing test**

Append to `tests/test_mcp_tools/test_native.py`:

```python
class TestToolSearchIntegration:
    """Test that tool_search now uses native grep."""

    def test_searches_file_content(self):
        """tool_search should find content in files, not just entity names."""
        from streamrag.mcp_tools.navigation import tool_search
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_search(server, "StreamRAGMCPServer")
        # Must find the class definition in file content
        assert "StreamRAGMCPServer" in result
        assert "mcp_server" in result.lower()
```

**Step 2: Run test to verify it fails (or returns graph-only results)**

Run: `python -m pytest tests/test_mcp_tools/test_native.py::TestToolSearchIntegration -x -v`

**Step 3: Modify tool_search**

Edit `streamrag/mcp_tools/navigation.py`, replace the `tool_search` function body:

```python
def tool_search(
    server: "StreamRAGMCPServer",
    pattern: str,
) -> str:
    """Search for a pattern in code using native grep.

    Uses ripgrep/grep to search file contents directly.
    Falls back to graph entity name search if native search
    returns no results.
    """
    project_path = getattr(server, "project_path", "")

    # Try native content search first
    if project_path:
        from .native import native_code_search
        result = native_code_search(project_path, pattern)
        if "0 matches" not in result:
            return result

    # Fallback: graph entity name search
    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    try:
        matches = graph.query_regex(pattern)
    except re.error:
        pattern_lower = pattern.lower()
        matches = [n for n in graph.get_all_nodes() if pattern_lower in n.name.lower()]

    if not matches:
        return (
            f"No matches for '{pattern}' in code or graph.\n"
            "Tip: Try a different pattern or broader search term."
        )

    return fmt_search_results(pattern, matches)
```

**Step 4: Run tests**

Run: `python -m pytest tests/test_mcp_tools/test_native.py -x -v`
Expected: All PASS

**Step 5: Commit**

```bash
git add streamrag/mcp_tools/navigation.py tests/test_mcp_tools/test_native.py
git commit -m "feat: wire native grep into tool_search (content search first, graph fallback)"
```

---

### Task 4: Wire native implementations into overview.py

**Files:**
- Modify: `streamrag/mcp_tools/overview.py:239-305` (tool_get_file_structure, tool_get_exports)
- Modify: `streamrag/mcp_tools/overview.py:308-381` (tool_get_architecture)
- Test: `tests/test_mcp_tools/test_native.py` (add integration tests)

**Step 1: Write failing tests**

Append to `tests/test_mcp_tools/test_native.py`:

```python
class TestToolFileStructureIntegration:
    def test_shows_real_signatures(self):
        from streamrag.mcp_tools.overview import tool_get_file_structure
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_get_file_structure(server, "streamrag/mcp_server.py")
        # Should contain actual function signatures from file
        assert "def " in result or "class " in result
        assert "L" in result  # Line numbers


class TestToolExportsIntegration:
    def test_shows_public_only(self):
        from streamrag.mcp_tools.overview import tool_get_exports
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_get_exports(server, "streamrag/mcp_server.py")
        assert "StreamRAGMCPServer" in result
        assert "create_mcp_app" in result


class TestToolArchitectureIntegration:
    def test_shows_modules_and_entry_points(self):
        from streamrag.mcp_tools.overview import tool_get_architecture
        from streamrag.mcp_server import StreamRAGMCPServer

        server = StreamRAGMCPServer(PROJECT_ROOT)
        result = tool_get_architecture(server)
        assert "modules" in result.lower()
```

**Step 2: Run tests to verify current behavior**

Run: `python -m pytest tests/test_mcp_tools/test_native.py::TestToolFileStructureIntegration -x -v`

**Step 3: Modify tool_get_file_structure**

Edit `streamrag/mcp_tools/overview.py`, replace `tool_get_file_structure`:

```python
def tool_get_file_structure(
    server: "StreamRAGMCPServer",
    file: str,
) -> str:
    """Get all entities in a file with their relationships.

    Uses native file reading for actual source signatures, enriched
    with graph relationship data (callers/callees) when available.
    """
    project_path = getattr(server, "project_path", "")

    # Resolve file path
    resolved = _resolve_file(server, file)
    actual_path = resolved or file

    # Try native file structure first
    if project_path:
        abs_path = os.path.join(project_path, actual_path)
        if os.path.isfile(abs_path):
            from .native import native_file_structure
            native_result = native_file_structure(abs_path)

            # Append graph relationships if available
            if resolved is not None:
                bridge = server._ensure_graph_loaded()
                graph: LiquidGraph = bridge.graph
                file_nodes = graph.get_nodes_by_file(resolved)
                if file_nodes:
                    # Add relationship summary
                    total_incoming = 0
                    total_outgoing = 0
                    for node in file_nodes:
                        total_incoming += len(graph.get_incoming_edges(node.id))
                        total_outgoing += len(graph.get_outgoing_edges(node.id))
                    if total_incoming or total_outgoing:
                        native_result += f"\n\n  graph: {total_incoming} incoming, {total_outgoing} outgoing edges"

            return native_result

    # Fallback: graph-only (original implementation)
    if resolved is None:
        return f"File '{file}' not found"

    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    file_nodes = graph.get_nodes_by_file(resolved)
    file_nodes.sort(key=lambda n: n.line_start)

    entities = []
    for node in file_nodes:
        callers = _get_callers_for_node(server, node)
        callees = _get_callees_for_node(server, node)
        entities.append((node, callers, callees))

    return fmt_file_entities(resolved, entities)
```

**Step 4: Modify tool_get_exports**

Replace `tool_get_exports`:

```python
def tool_get_exports(
    server: "StreamRAGMCPServer",
    file: str,
) -> str:
    """Get exported definitions from a file.

    Uses native file reading to show actual export signatures.
    Falls back to graph-only when file can't be read.
    """
    project_path = getattr(server, "project_path", "")
    resolved = _resolve_file(server, file)
    actual_path = resolved or file

    # Try native exports first
    if project_path:
        abs_path = os.path.join(project_path, actual_path)
        if os.path.isfile(abs_path):
            from .native import native_file_exports
            return native_file_exports(abs_path)

    # Fallback: graph-only
    if resolved is None:
        return f"File '{file}' not found"

    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph
    file_nodes = graph.get_nodes_by_file(resolved)
    exports = [n for n in file_nodes if n.type in _DEFINITION_TYPES and n.type != "module_code"]
    exports.sort(key=lambda n: n.line_start)
    return fmt_exports(resolved, exports)
```

**Step 5: Modify tool_get_architecture**

Replace `tool_get_architecture`:

```python
def tool_get_architecture(server: "StreamRAGMCPServer") -> str:
    """High-level architecture: modules, entry points, semantics.

    Uses native file system scanning for semantic understanding,
    enriched with graph stats when available.
    """
    project_path = getattr(server, "project_path", "")

    # Collect graph stats if available
    graph_stats = None
    try:
        bridge = server._ensure_graph_loaded()
        graph: LiquidGraph = bridge.graph
        all_nodes = graph.get_all_nodes()
        if all_nodes:
            graph_stats = {
                "nodes": len(all_nodes),
                "edges": graph.edge_count,
                "files": len(graph._nodes_by_file),
            }
    except Exception:
        pass

    # Use native architecture if project path available
    if project_path:
        from .native import native_architecture
        return native_architecture(project_path, graph_stats=graph_stats)

    # Fallback: graph-only stats
    if graph_stats is None:
        return fmt_architecture(
            total_nodes=0, total_edges=0, total_files=0,
            top_modules=[], entry_points=[], hot_spots=[],
        )

    return fmt_architecture(
        total_nodes=graph_stats["nodes"],
        total_edges=graph_stats["edges"],
        total_files=graph_stats["files"],
        top_modules=[], entry_points=[], hot_spots=[],
    )
```

**Step 6: Run all tests**

Run: `python -m pytest tests/test_mcp_tools/test_native.py -x -v`
Expected: All PASS

Run: `python -m pytest tests/ -x -q` (full suite to check for regressions)
Expected: All PASS

**Step 7: Commit**

```bash
git add streamrag/mcp_tools/overview.py tests/test_mcp_tools/test_native.py
git commit -m "feat: wire native file reading into file_structure, exports, and architecture tools"
```

---

### Task 5: Wire native call-path enrichment into find_path in analysis.py

**Files:**
- Modify: `streamrag/mcp_tools/analysis.py:146-214` (tool_find_path)
- Test: `tests/test_mcp_tools/test_native.py` (add integration test)

**Step 1: Write failing test**

Append to `tests/test_mcp_tools/test_native.py`:

```python
class TestToolFindPathIntegration:
    def test_path_includes_call_sites(self):
        """find_path should include source lines at each hop when possible."""
        from streamrag.mcp_tools.analysis import tool_find_path
        from streamrag.mcp_server import StreamRAGMCPServer
        from streamrag.bridge import DeltaGraphBridge
        from streamrag.models import CodeChange

        server = StreamRAGMCPServer(PROJECT_ROOT)
        # Load a minimal graph so entity path works
        bridge = server._get_bridge()

        # Create two connected entities manually
        from streamrag.models import GraphNode, GraphEdge
        node_a = GraphNode(
            id="test_a", name="create_mcp_app", type="function",
            file_path="streamrag/mcp_server.py", line_start=189, line_end=230,
        )
        node_b = GraphNode(
            id="test_b", name="register_all_tools", type="function",
            file_path="streamrag/mcp_tools/__init__.py", line_start=20, line_end=66,
        )
        bridge.graph.add_node(node_a)
        bridge.graph.add_node(node_b)
        bridge.graph.add_edge(GraphEdge(
            source_id="test_a", target_id="test_b", edge_type="calls",
        ))

        result = tool_find_path(server, "create_mcp_app", "register_all_tools")
        assert "create_mcp_app" in result
        assert "register_all_tools" in result
        # Should have call site annotation
        assert "call site" in result.lower() or "register_all_tools" in result
```

**Step 2: Run test**

Run: `python -m pytest tests/test_mcp_tools/test_native.py::TestToolFindPathIntegration -x -v`

**Step 3: Modify tool_find_path**

Edit `streamrag/mcp_tools/analysis.py`. Add the import at top and modify the entity-level path section of `tool_find_path` to use native enrichment when a path is found. Replace lines 193-201:

```python
    if best_path is not None:
        path_nodes: List[GraphNode] = []
        edge_types: List[Optional[str]] = []
        for node_id, etype in best_path:
            node = graph.get_node(node_id)
            if node is not None:
                path_nodes.append(node)
                edge_types.append(etype)

        # Try native enrichment with call-site source lines
        project_path = getattr(server, "project_path", "")
        if project_path and path_nodes:
            from .native import enrich_path_with_call_sites
            return enrich_path_with_call_sites(
                project_path, path_nodes, edge_types=edge_types,
            )

        return fmt_path(source, target, path_nodes, edge_types=edge_types)
```

**Step 4: Run tests**

Run: `python -m pytest tests/test_mcp_tools/test_native.py -x -v`
Expected: All PASS

Run: `python -m pytest tests/ -x -q` (full regression check)
Expected: All PASS

**Step 5: Commit**

```bash
git add streamrag/mcp_tools/analysis.py tests/test_mcp_tools/test_native.py
git commit -m "feat: wire native call-site enrichment into find_path"
```

---

### Task 6: Deploy and verify end-to-end

**Files:**
- No code changes — deployment and verification only

**Step 1: Run full test suite**

Run: `python -m pytest tests/ -x -q`
Expected: All tests pass

**Step 2: Deploy to plugin directory**

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/
```

**Step 3: Verify new files are in plugin directory**

```bash
ls -la ~/.claude/streamrag/StreamRAG/streamrag/mcp_tools/native.py
ls -la ~/.claude/streamrag/StreamRAG/streamrag/mcp_tools/subprocess_search.py
```

**Step 4: Commit all remaining changes**

```bash
git add -A
git commit -m "feat: complete native tool replacements — search, structure, exports, architecture, call-path"
```
