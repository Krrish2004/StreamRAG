"""Workspace detection for multi-package projects."""

import os
import time
from typing import Dict, List, Optional

from streamrag.models import WORKSPACE_MANIFEST_FILES


_workspace_cache: Dict[str, str] = {}
_cache_timestamp: float = 0.0
_CACHE_TTL: float = 30.0  # seconds


def detect_workspaces(
    file_paths: List[str],
    project_root: str,
) -> Dict[str, str]:
    """Map each file path to its nearest workspace root.

    Walks up directories from each file looking for manifest files
    (package.json, Cargo.toml, etc). Returns {file_path: workspace_root}.
    Files that don't belong to any workspace map to project_root.
    Results are cached for performance (TTL: 30s, invalidated on rescan).
    """
    global _cache_timestamp
    now = time.monotonic()
    if now - _cache_timestamp > _CACHE_TTL:
        _workspace_cache.clear()
        _cache_timestamp = now

    result: Dict[str, str] = {}
    abs_root = os.path.abspath(project_root)

    for fp in file_paths:
        cache_key = f"{abs_root}:{fp}"
        if cache_key in _workspace_cache:
            result[fp] = _workspace_cache[cache_key]
            continue

        ws = _find_workspace_root(fp, abs_root)
        _workspace_cache[cache_key] = ws
        result[fp] = ws

    return result


def _find_workspace_root(file_path: str, project_root: str) -> str:
    """Find the nearest workspace root for a file by walking up."""
    if os.path.isabs(file_path):
        current = os.path.dirname(file_path)
    else:
        current = os.path.dirname(os.path.join(project_root, file_path))

    abs_root = os.path.abspath(project_root)

    while True:
        for manifest in WORKSPACE_MANIFEST_FILES:
            if os.path.isfile(os.path.join(current, manifest)):
                return os.path.relpath(current, abs_root) if current != abs_root else "."

        parent = os.path.dirname(current)
        if parent == current or not current.startswith(abs_root):
            break
        current = parent

    return "."


def group_by_workspace(
    file_paths: List[str],
    project_root: str,
) -> Dict[str, List[str]]:
    """Group file paths by their workspace root.

    Returns {workspace_root: [file_paths]}.
    """
    ws_map = detect_workspaces(file_paths, project_root)
    groups: Dict[str, List[str]] = {}
    for fp, ws in ws_map.items():
        groups.setdefault(ws, []).append(fp)
    return groups


def clear_cache() -> None:
    """Clear the workspace detection cache.

    Called during daemon rescan to ensure workspace changes are picked up.
    """
    global _cache_timestamp
    _workspace_cache.clear()
    _cache_timestamp = time.monotonic()
