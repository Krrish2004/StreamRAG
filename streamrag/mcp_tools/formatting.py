"""LLM-optimized output formatters for MCP tools.

All formatters produce concise, token-efficient plain text:
- One entity per line
- Arrows: -> (calls/depends), <- (called-by)
- Max 30 results by default, truncated with count
- No Rich markup, no prose
"""

from typing import Any, Dict, List, Tuple

from streamrag.models import GraphNode

# Type abbreviation mapping for concise output.
_TYPE_ABBREV: Dict[str, str] = {
    "function": "fn",
    "class": "cls",
    "method": "fn",
    "import": "imp",
    "variable": "var",
    "constant": "const",
    "interface": "iface",
    "type_alias": "type",
    "enum": "enum",
    "module": "mod",
    "decorator": "dec",
    "property": "prop",
}


def _abbrev(node_type: str) -> str:
    """Return abbreviated type string, falling back to the raw type."""
    return _TYPE_ABBREV.get(node_type, node_type)


def _short_path(file_path: str) -> str:
    """Shorten file path by stripping common prefixes for readability."""
    return file_path


def fmt_node(node: GraphNode) -> str:
    """Format a single node as: name (type_abbrev, file:line)"""
    return f"{node.name} ({_abbrev(node.type)}, {node.file_path}:{node.line_start})"


def fmt_callers(
    target: GraphNode,
    callers: List[Tuple[GraphNode, str]],
) -> str:
    """Format callers of a target node.

    Output:
        name (type, file:line) <- file:caller:line, file:caller:line
    """
    header = fmt_node(target)
    if not callers:
        return f"{header} <- (none)"
    caller_parts = [
        f"{c.file_path}:{c.name}:{c.line_start}" for c, _ in callers
    ]
    return f"{header} <- {', '.join(caller_parts)}"


def fmt_callees(
    target: GraphNode,
    callees: List[Tuple[GraphNode, str]],
) -> str:
    """Format callees of a target node.

    Output:
        name (type, file:line) -> file:callee:line, file:callee:line
    """
    header = fmt_node(target)
    if not callees:
        return f"{header} -> (none)"
    callee_parts = [
        f"{c.file_path}:{c.name}:{c.line_start}" for c, _ in callees
    ]
    return f"{header} -> {', '.join(callee_parts)}"


def fmt_file_deps(file_path: str, deps: List[str]) -> str:
    """Format file dependencies (imports).

    Output:
        file_path imports:
        dep1
        dep2
    """
    if not deps:
        return f"{file_path} imports: (none)"
    lines = [f"{file_path} imports:"]
    for dep in deps:
        lines.append(f"  {dep}")
    return "\n".join(lines)


def fmt_file_rdeps(file_path: str, rdeps: List[str], depth: int) -> str:
    """Format reverse dependencies (who imports this file).

    Output:
        file_path imported-by (depth=N):
        rdep1
        rdep2
    """
    if not rdeps:
        return f"{file_path} imported-by (depth={depth}): (none)"
    lines = [f"{file_path} imported-by (depth={depth}):"]
    for rdep in rdeps:
        lines.append(f"  {rdep}")
    return "\n".join(lines)


def fmt_impact(
    target: str,
    target_file: str,
    direct: List[str],
    transitive: List[str],
) -> str:
    """Format impact analysis with risk level.

    Risk: HIGH if >=3 direct, MEDIUM if >=3 total, LOW otherwise.

    Output:
        IMPACT target (file) risk=HIGH
        direct (N): a, b, c
        transitive (N): x, y
    """
    total = len(direct) + len(transitive)
    if len(direct) >= 3:
        risk = "HIGH"
    elif total >= 3:
        risk = "MEDIUM"
    else:
        risk = "LOW"

    lines = [f"IMPACT {target} ({target_file}) risk={risk}"]
    if direct:
        lines.append(f"  direct ({len(direct)}): {', '.join(direct)}")
    else:
        lines.append("  direct (0): (none)")
    if transitive:
        lines.append(
            f"  transitive ({len(transitive)}): {', '.join(transitive)}"
        )
    else:
        lines.append("  transitive (0): (none)")
    return "\n".join(lines)


def fmt_file_entities(
    file_path: str,
    entities: List[
        Tuple[
            GraphNode,
            List[Tuple[GraphNode, str]],
            List[Tuple[GraphNode, str]],
        ]
    ],
) -> str:
    """Format all entities in a file with their relationships.

    Each entity on one line, with callers (<-) and callees (->) appended.

    Output:
        file_path (N entities):
        name (type, line) <- caller1, caller2 -> callee1, callee2
    """
    if not entities:
        return f"{file_path}: (empty)"
    lines = [f"{file_path} ({len(entities)} entities):"]
    for node, callers, callees in entities:
        parts = [f"  {node.name} ({_abbrev(node.type)}, L{node.line_start})"]
        if callers:
            caller_names = [c.name for c, _ in callers]
            parts.append(f"<- {', '.join(caller_names)}")
        if callees:
            callee_names = [c.name for c, _ in callees]
            parts.append(f"-> {', '.join(callee_names)}")
        lines.append(" ".join(parts))
    return "\n".join(lines)


def fmt_path(
    source: str,
    target: str,
    path_nodes: List[GraphNode],
) -> str:
    """Format shortest path between two nodes.

    Output:
        path source -> target (N hops):
        node1 (type, file:line) -> node2 (type, file:line) -> ...
    """
    if not path_nodes:
        return f"path {source} -> {target}: no path found"
    hops = len(path_nodes) - 1
    node_strs = [fmt_node(n) for n in path_nodes]
    chain = " -> ".join(node_strs)
    return f"path {source} -> {target} ({hops} hops):\n  {chain}"


def fmt_dead_code(dead_nodes: List[GraphNode]) -> str:
    """Format dead code (unreferenced nodes).

    Output:
        dead code (N):
        name (type, file:line)
    """
    if not dead_nodes:
        return "dead code (0): none found"
    lines = [f"dead code ({len(dead_nodes)}):"]
    for node in dead_nodes:
        lines.append(f"  {fmt_node(node)}")
    return "\n".join(lines)


def fmt_cycles(cycles: List[List[str]]) -> str:
    """Format dependency cycles.

    Output:
        cycles (N):
        a -> b -> c -> a
    """
    if not cycles:
        return "cycles (0): none found"
    lines = [f"cycles ({len(cycles)}):"]
    for cycle in cycles:
        lines.append(f"  {' -> '.join(cycle)}")
    return "\n".join(lines)


def fmt_architecture(
    total_nodes: int,
    total_edges: int,
    total_files: int,
    top_modules: List[Tuple[str, int]],
    entry_points: List[str],
    hot_spots: List[Tuple[str, int]],
) -> str:
    """Format architecture overview.

    Output:
        architecture: N nodes, N edges, N files
        top modules: mod1 (N), mod2 (N)
        entry points: ep1, ep2
        hot spots: hs1 (N refs), hs2 (N refs)
    """
    lines = [
        f"architecture: {total_nodes} nodes, {total_edges} edges, {total_files} files"
    ]
    if top_modules:
        mod_parts = [f"{m} ({c})" for m, c in top_modules]
        lines.append(f"  top modules: {', '.join(mod_parts)}")
    else:
        lines.append("  top modules: (none)")
    if entry_points:
        lines.append(f"  entry points: {', '.join(entry_points)}")
    else:
        lines.append("  entry points: (none)")
    if hot_spots:
        hs_parts = [f"{name} ({refs} refs)" for name, refs in hot_spots]
        lines.append(f"  hot spots: {', '.join(hs_parts)}")
    else:
        lines.append("  hot spots: (none)")
    return "\n".join(lines)


def fmt_scope(
    task: str,
    files: List[Tuple[str, float, str]],
) -> str:
    """Format scope task result (files with relevance and reason).

    Output:
        scope "task description":
        file (score) reason
    """
    if not files:
        return f'scope "{task}": no relevant files found'
    lines = [f'scope "{task}" ({len(files)} files):']
    for file_path, score, reason in files:
        lines.append(f"  {file_path} ({score:.1f}) {reason}")
    return "\n".join(lines)


def truncate_results(
    items: List[str],
    max_items: int = 30,
) -> List[str]:
    """Truncate a list of formatted items, appending '... and N more' if needed.

    Returns the (possibly truncated) list. Does not join items.
    """
    if len(items) <= max_items:
        return list(items)
    truncated = list(items[:max_items])
    remaining = len(items) - max_items
    truncated.append(f"... and {remaining} more")
    return truncated
