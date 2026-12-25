"""Summarize the graph for the dashboard. Runs inside the daemon."""

import os
from collections import Counter, defaultdict
from typing import Any, Dict, List, Set

from streamrag.graph import LiquidGraph
from streamrag.models import _is_test_file

MAX_FILES = 400  # Beyond this a terminal picture is noise
MAX_ROWS = 60


def summarize(graph: LiquidGraph, project_path: str) -> Dict[str, Any]:
    """JSON-ready overview: files, links, hubs, cycles, unused code."""
    symbols: Counter = Counter()
    links: Dict[str, Set[str]] = defaultdict(set)
    callers: Dict[str, Set[str]] = defaultdict(set)
    for node in graph.get_all_nodes():
        if node.type in ("function", "class"):
            symbols[node.file_path] += 1
        elif node.file_path not in symbols:
            symbols[node.file_path] += 0
    for edge in graph.get_all_edges():
        source, target = graph.get_node(edge.source_id), graph.get_node(edge.target_id)
        if source is None or target is None:
            continue
        if source.file_path != target.file_path:
            links[source.file_path].add(target.file_path)
        if edge.edge_type == "calls":
            callers[target.id].add(source.id)

    dependents: Counter = Counter(t for targets in links.values() for t in targets)
    ranked = sorted(symbols, key=lambda f: (-dependents[f] - len(links[f]) / 4, f))
    shown = [f for f in ranked if dependents[f] or links[f]][:MAX_FILES]
    shown.sort(key=lambda f: (-dependents[f], f))
    groups = _groups(shown, links, dependents)
    index = {path: i for i, path in enumerate(shown)}
    return {
        "project": os.path.basename(project_path) or project_path,
        "files": [{"path": f, "symbols": symbols[f], "dependents": dependents[f],
                   "imports": len(links[f]), "test": _is_test_file(f),
                   "group": groups[f]} for f in shown],
        "links": sorted((index[s], index[t]) for s in shown for t in links[s] if t in index),
        "hubs": _hubs(graph, callers),
        "cycles": [list(c) for c in graph.find_cycles()[:MAX_ROWS]],
        "unused": [{"name": n.name, "file": n.file_path, "line": n.line_start}
                   for n in graph.find_dead_code()[:MAX_ROWS]],
        "counts": {"files": len(symbols), "symbols": sum(symbols.values()),
                   "links": graph.edge_count},
        "languages": Counter(os.path.splitext(f)[1].lstrip(".") for f in symbols).most_common(5),
    }


def _folder_of(path: str) -> str:
    return "/".join(path.split("/")[:-1][:2]) or "."


def _groups(files: List[str], links: Dict[str, Set[str]], dependents: Counter) -> Dict[str, str]:
    """Name the part of the project each file belongs to.

    Folders, unless one folder holds most files. Then a file joins the most
    used file it is linked with, so the picture still shows structure.
    """
    folders = {f: _folder_of(f) for f in files}
    if not files or Counter(folders.values()).most_common(1)[0][1] <= 0.6 * len(files):
        return folders
    centers = sorted(files, key=lambda f: (-dependents[f], f))[:7]

    def nearest(path: str) -> str:
        if path in centers:
            return f"near {os.path.basename(path)}"
        near = [c for c in centers if c in links.get(path, ()) or path in links.get(c, ())]
        # The least used neighbour says most: everything touches the top one.
        return f"near {os.path.basename(near[-1])}" if near else folders[path]

    return {f: nearest(f) for f in files}


def _hubs(graph: LiquidGraph, callers: Dict[str, Set[str]]) -> List[Dict[str, Any]]:
    rows = []
    for node_id, sources in sorted(callers.items(), key=lambda kv: (-len(kv[1]), kv[0]))[:MAX_ROWS]:
        node = graph.get_node(node_id)
        files = {graph.get_node(s).file_path for s in sources}
        rows.append({"name": node.name, "file": node.file_path, "line": node.line_start,
                     "callers": len(sources), "files": len(files)})
    return rows
