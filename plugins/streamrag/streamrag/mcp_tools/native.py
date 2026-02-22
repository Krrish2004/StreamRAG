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


_EXCLUDED_DIRS = {
    ".git", "node_modules", "__pycache__", ".mypy_cache", ".pytest_cache",
    ".tox", ".venv", "venv", "env", ".env", "dist", "build", ".eggs",
    ".idea", ".vscode", "target", ".next",
}

_ENTRY_POINT_NAMES = {
    "main.py", "__main__.py", "app.py", "server.py", "cli.py",
    "index.ts", "index.js", "main.ts", "main.js", "app.ts", "app.js",
    "lib.rs", "main.rs",
    "Main.java", "App.java",
}

_MODULE_DESCRIPTORS = {"__init__.py", "mod.rs", "index.ts", "index.js"}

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
    from .subprocess_search import grep_content

    results = grep_content(
        pattern, project_path,
        max_results=max_results,
        file_types=file_types,
    )

    if not results:
        return f'search "{pattern}": 0 matches'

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

_PY_DEF_RE = re.compile(
    r"^(\s*)(class\s+\w+|(?:async\s+)?def\s+\w+)"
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
    r"^(\s*)(?:(?:public|private|protected|static|abstract|final)\s+)*"
    r"(class\s+\w+|interface\s+\w+|enum\s+\w+)"
)


def _get_lang_pattern(filepath: str) -> Optional[re.Pattern]:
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
        pattern = re.compile(
            r"^(\s*)(class\s+\w+|(?:async\s+)?(?:def|function)\s+\w+)"
        )

    definitions: List[Tuple[int, str, str]] = []
    docstring_next = False
    last_def_idx = -1

    for i, line in enumerate(lines):
        stripped = line.rstrip()
        m = pattern.match(stripped)
        if m:
            indent = m.group(1)
            sig = stripped.rstrip()
            if len(sig) > 120:
                sig = sig[:117] + "..."
            definitions.append((i + 1, indent, sig))
            last_def_idx = len(definitions) - 1
            docstring_next = True
        elif docstring_next and last_def_idx >= 0:
            s = stripped.strip()
            if s.startswith('"""') or s.startswith("'''") or s.startswith("//") or s.startswith("/**"):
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
    if not os.path.isfile(filepath):
        return f"File not found: {filepath}"

    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except OSError as e:
        return f"Error reading {filepath}: {e}"

    basename = os.path.basename(filepath)
    ext = os.path.splitext(filepath)[1].lower()

    exports: List[Tuple[int, str]] = []

    if ext == ".py":
        exports = _extract_python_exports(lines)
    elif ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
        exports = _extract_ts_exports(lines)
    elif ext == ".rs":
        exports = _extract_rust_exports(lines)
    elif ext == ".java":
        exports = _extract_java_exports(lines)
    else:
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
    exports = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        if not stripped or stripped[0] in (" ", "\t", "#"):
            continue
        m = re.match(r"^(class\s+(\w+)|(?:async\s+)?def\s+(\w+))", stripped)
        if m:
            name = m.group(2) or m.group(3)
            if not name.startswith("_"):
                exports.append((i + 1, stripped))
    return exports


def _extract_ts_exports(lines: List[str]) -> List[Tuple[int, str]]:
    exports = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        if re.match(r"^export\s+", stripped):
            exports.append((i + 1, stripped))
    return exports


def _extract_rust_exports(lines: List[str]) -> List[Tuple[int, str]]:
    exports = []
    for i, line in enumerate(lines):
        stripped = line.rstrip()
        if re.match(r"^pub(?:\(crate\))?\s+", stripped):
            exports.append((i + 1, stripped))
    return exports


def _extract_java_exports(lines: List[str]) -> List[Tuple[int, str]]:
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
    readme_summary = _read_readme(project_path)
    modules, entry_points, lang_counts, total_files = _scan_tree(project_path)
    module_descriptions = _read_module_docstrings(project_path, modules)
    project_name = os.path.basename(os.path.abspath(project_path))

    out = [f"architecture: {project_name}"]

    if readme_summary:
        out.append(f"  description: {readme_summary}")

    out.append("")

    if module_descriptions:
        out.append("  modules:")
        for mod_path, desc in module_descriptions:
            if desc:
                out.append(f"    {mod_path:<30} - {desc}")
            else:
                out.append(f"    {mod_path}")

    out.append("")

    if entry_points:
        out.append("  entry points:")
        for ep in entry_points:
            out.append(f"    {ep}")

    out.append("")

    if lang_counts:
        parts = [f"{lang}: {count}" for lang, count in sorted(lang_counts.items(), key=lambda x: -x[1])]
        out.append(f"  languages: {', '.join(parts)}")

    out.append(f"  total files: {total_files}")

    if graph_stats:
        out.append(f"  graph: {graph_stats.get('nodes', 0)} nodes, "
                    f"{graph_stats.get('edges', 0)} edges")

    return "\n".join(out)


def _read_readme(project_path: str) -> str:
    for name in ("README.md", "README.rst", "README.txt", "README"):
        path = os.path.join(project_path, name)
        if os.path.isfile(path):
            try:
                with open(path, "r", encoding="utf-8", errors="replace") as f:
                    for line in f:
                        line = line.strip()
                        if not line or line.startswith("#") or line.startswith("[!") or line.startswith("!["):
                            continue
                        if len(line) > 10:
                            return line[:200]
            except OSError:
                pass
    return ""


def _scan_tree(
    project_path: str,
) -> Tuple[List[str], List[str], Dict[str, int], int]:
    modules: List[str] = []
    entry_points: List[str] = []
    lang_counts: Dict[str, int] = defaultdict(int)
    total_files = 0

    ext_to_lang = {}
    for lang, exts in _LANG_EXTENSIONS.items():
        for ext in exts:
            ext_to_lang[ext] = lang

    for root, dirs, files in os.walk(project_path):
        dirs[:] = [d for d in dirs if d not in _EXCLUDED_DIRS and not d.endswith(".egg-info")]

        rel_root = os.path.relpath(root, project_path)
        if rel_root == ".":
            rel_root = ""

        has_descriptor = any(f in files for f in _MODULE_DESCRIPTORS)
        if has_descriptor and rel_root:
            modules.append(rel_root + "/")

        for f in files:
            ext = os.path.splitext(f)[1].lower()
            if ext in ext_to_lang:
                total_files += 1
                lang_counts[ext_to_lang[ext]] += 1

            if f in _ENTRY_POINT_NAMES:
                ep = os.path.join(rel_root, f) if rel_root else f
                entry_points.append(ep)

    return modules, entry_points, dict(lang_counts), total_files


def _read_module_docstrings(
    project_path: str,
    module_dirs: List[str],
) -> List[Tuple[str, str]]:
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
    try:
        with open(filepath, "r", encoding="utf-8", errors="replace") as f:
            content = f.read(2000)
    except OSError:
        return ""

    for quote in ('"""', "'''"):
        idx = content.find(quote)
        if idx >= 0:
            end = content.find(quote, idx + 3)
            if end >= 0:
                doc = content[idx + 3 : end].strip()
                first_line = doc.split("\n")[0].strip()
                if len(first_line) > 100:
                    first_line = first_line[:97] + "..."
                return first_line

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
    from .subprocess_search import grep_in_file

    if not path_nodes:
        return "no path found"

    hops = len(path_nodes) - 1
    if hops == 0:
        node = path_nodes[0]
        return f"path {node.name} -> {node.name} (0 hops):\n  1. {node.name} ({node.type}, {node.file_path}:{node.line_start})"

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

            next_node = path_nodes[i + 1]
            caller_file = os.path.join(project_path, node.file_path)

            callee_short = next_node.name.rsplit(".", 1)[-1]
            matches = grep_in_file(callee_short, caller_file, context=1)

            if matches:
                m = matches[0]
                lines.append(f"     call site ({node.file_path}:{m['line_number']}):")
                lines.append(f"     | {m['text']}")

    return "\n".join(lines)
