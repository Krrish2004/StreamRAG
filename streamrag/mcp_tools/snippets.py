"""Source snippet reader for MCP tool output.

Reads a few lines of source code for a GraphNode so that tool output
includes semantic context, not just structural metadata.
"""

from __future__ import annotations

import os
from typing import Dict, List, Tuple

from streamrag.models import GraphNode

# Simple file-line cache to avoid re-reading the same file.
# Keyed by path; the (mtime, size) stamp drops entries once the file is edited.
_file_cache: Dict[str, Tuple[Tuple[int, int], List[str]]] = {}
_MAX_CACHE_SIZE = 50

# Default number of source lines to include.
DEFAULT_MAX_LINES = 4


def read_snippet(
    project_path: str,
    node: GraphNode,
    max_lines: int = DEFAULT_MAX_LINES,
) -> List[str]:
    """Read source lines for a graph node.

    Returns up to *max_lines* lines starting from ``node.line_start``,
    bounded by ``node.line_end``.  Returns an empty list when the file
    cannot be read (missing, binary, permission error, etc.).

    Lines are right-stripped but otherwise unmodified.
    """
    if max_lines < 1:
        return []

    file_path = os.path.join(project_path, node.file_path)
    lines = _get_file_lines(file_path)
    if not lines:
        return []

    # line_start is 1-indexed
    start = max(0, node.line_start - 1)
    end = min(len(lines), start + max_lines)
    # Also respect node.line_end so we don't leak into the next entity
    if node.line_end > 0:
        end = min(end, node.line_end)

    return [line.rstrip() for line in lines[start:end]]


def _get_file_lines(file_path: str) -> List[str]:
    """Read and cache file lines."""
    try:
        stat = os.stat(file_path)
        stamp = (stat.st_mtime_ns, stat.st_size)
        cached = _file_cache.get(file_path)
        if cached and cached[0] == stamp:
            return cached[1]
        with open(file_path, "r", encoding="utf-8", errors="replace") as f:
            lines = f.readlines()
    except (OSError, IOError):
        return []

    # Evict oldest entry when cache is full.
    if len(_file_cache) >= _MAX_CACHE_SIZE:
        first_key = next(iter(_file_cache))
        del _file_cache[first_key]

    _file_cache[file_path] = (stamp, lines)
    return lines


def clear_cache() -> None:
    """Clear the file-line cache (useful in tests)."""
    _file_cache.clear()
