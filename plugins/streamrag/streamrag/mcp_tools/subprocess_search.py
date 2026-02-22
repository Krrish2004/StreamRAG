"""Subprocess wrapper for ripgrep/grep file content search.

Provides a consistent interface for searching file contents using
ripgrep (preferred) or grep (fallback). All functions return structured
results as lists of dicts with file, line_number, text keys.

rg may not be on the system PATH (e.g. Claude Code vendor binary),
so we probe known install locations before falling back to grep.
"""

from __future__ import annotations

import glob
import os
import re
import shutil
import subprocess
from typing import Dict, List, Optional


def _discover_rg_paths() -> List[str]:
    """Build list of candidate rg binary paths, including vendored copies."""
    paths = [
        "/opt/homebrew/bin/rg",
        "/usr/local/bin/rg",
        os.path.expanduser("~/.cargo/bin/rg"),
    ]
    # Claude Code vendors rg inside its npm package
    for nvm_rg in glob.glob(os.path.expanduser(
        "~/.nvm/versions/node/*/lib/node_modules/@anthropic-ai/claude-code/vendor/ripgrep/*/rg"
    )):
        paths.append(nvm_rg)
    # Also check npm global without nvm
    for global_rg in glob.glob(
        "/usr/local/lib/node_modules/@anthropic-ai/claude-code/vendor/ripgrep/*/rg"
    ):
        paths.append(global_rg)
    return paths


# Known locations for ripgrep binary (checked in order)
_RG_PATHS = _discover_rg_paths()

_rg_binary_cache: Optional[object] = None


def find_rg_binary() -> Optional[str]:
    global _rg_binary_cache
    if _rg_binary_cache is not None:
        return _rg_binary_cache if _rg_binary_cache else None

    path_rg = shutil.which("rg")
    if path_rg:
        _rg_binary_cache = path_rg
        return path_rg

    for candidate in _RG_PATHS:
        if os.path.isfile(candidate) and os.access(candidate, os.X_OK):
            _rg_binary_cache = candidate
            return candidate

    _rg_binary_cache = False
    return None


_RG_TYPE_MAP = {
    "py": "--type=py",
    "ts": "--type=ts",
    "js": "--type=js",
    "rs": "--type=rust",
    "c": "--type=c",
    "cpp": "--type=cpp",
    "java": "--type=java",
}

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
    cmd = [
        rg_path, "-n",
        "--max-count", str(max(max_results, 5)),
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
            cmd, capture_output=True, encoding="utf-8", errors="replace",
            timeout=timeout, cwd=search_path,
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
    cmd = ["/usr/bin/grep", "-rnI", "--color=never",
           "-m", str(max(max_results, 5))]
    # Exclude common build/dependency directories (rg does this via .gitignore)
    for d in ("node_modules", "dist", ".git", "__pycache__", ".next",
              "build", "target", ".tox", ".venv", "venv"):
        cmd.extend(["--exclude-dir", d])
    if file_types:
        for ft in file_types:
            include = _GREP_INCLUDE_MAP.get(ft)
            if include:
                cmd.extend(["--include", include])
    cmd.extend([pattern, search_path])

    try:
        result = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace",
            timeout=timeout, cwd=search_path,
        )
    except (subprocess.TimeoutExpired, FileNotFoundError, OSError):
        return []

    return _parse_output(result.stdout, search_path, max_results)


def _parse_output(
    stdout: str,
    search_path: str,
    max_results: int,
) -> List[Dict[str, object]]:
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
    max_results: int = 50,
    context: int = 0,
    timeout: float = 5.0,
) -> List[Dict[str, object]]:
    limit = max(max_results, 5)
    rg = find_rg_binary()
    if rg:
        cmd = [rg, "-n", "-H", "--no-heading", "--color", "never",
               "--max-count", str(limit)]
        if context > 0:
            cmd.extend(["-C", str(context)])
        cmd.extend([pattern, file_path])
    else:
        cmd = ["/usr/bin/grep", "-nI", "-H", "--color=never",
               "-m", str(limit)]
        if context > 0:
            cmd.extend(["-C", str(context)])
        cmd.extend([pattern, file_path])

    try:
        result = subprocess.run(
            cmd, capture_output=True, encoding="utf-8", errors="replace",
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
