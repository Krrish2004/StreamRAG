"""LLM-optimized output formatters for MCP tools.

All formatters produce concise, token-efficient plain text:
- One entity per line
- Arrows: -> (calls/depends), <- (called-by)
- Max 30 results by default, truncated with count
- Deduplication by node id where applicable
- No Rich markup, no prose
"""

from typing import Dict, List, Optional, Set, Tuple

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
    "module_code": "blk",
    "decorator": "dec",
    "property": "prop",
}

# Node types considered "definitions" (not imports).
_DEFINITION_TYPES: Set[str] = {
    "function", "class", "method", "variable", "constant",
    "interface", "type_alias", "enum", "module", "module_code",
    "decorator", "property",
}

# Max inline callers/callees before switching to multi-line format.
_INLINE_THRESHOLD = 5


def _abbrev(node_type: str) -> str:
    """Return abbreviated type string, falling back to the raw type."""
    return _TYPE_ABBREV.get(node_type, node_type)


def _dedup_nodes(
    nodes_with_edge: List[Tuple[GraphNode, str]],
) -> List[GraphNode]:
    """Deduplicate a list of (node, edge_type) tuples by node id."""
    seen: Set[str] = set()
    result: List[GraphNode] = []
    for node, _ in nodes_with_edge:
        if node.id not in seen:
            seen.add(node.id)
            result.append(node)
    return result


def fmt_node(node: GraphNode) -> str:
    """Format a single node as: name (type_abbrev, file:line)"""
    return f"{node.name} ({_abbrev(node.type)}, {node.file_path}:{node.line_start})"


def fmt_callers(
    target: GraphNode,
    callers: List[Tuple[GraphNode, str]],
) -> str:
    """Format callers of a target node.

    Deduplicates callers by node id. Uses inline format for <=5 callers,
    multi-line with truncation for larger sets.

    Output (small):
        name (type, file:line) <- file:caller:line, file:caller:line
    Output (large):
        name (type, file:line) <- 42 callers:
          file:caller:line
          file:caller:line
          ... and N more
    """
    header = fmt_node(target)
    if not callers:
        return f"{header} <- (none)"
    unique = _dedup_nodes(callers)
    users = [c for c in unique if c.type != "import"]
    using_files = {c.file_path for c in users}
    # An import next to a real use says nothing new; alone it is still a dependent.
    import_only = [c for c in unique if c.type == "import" and c.file_path not in using_files]
    if len(users) + len(import_only) <= _INLINE_THRESHOLD:
        return f"{header} <- " + ", ".join(
            f"{c.file_path}:{c.name}:{c.line_start}" for c in users + import_only)
    lines = [f"{header} <- {len(users)} callers:"]
    lines += [f"  {part}" for part in truncate_results(
        [f"{c.file_path}:{c.name}:{c.line_start}" for c in users])]
    if import_only:
        lines.append(f"  imported but not called in {len(import_only)} more files: " + ", ".join(
            truncate_results([f"{c.file_path}:{c.line_start}" for c in import_only], max_items=10)))
    return "\n".join(lines)


def fmt_callees(
    target: GraphNode,
    callees: List[Tuple[GraphNode, str]],
) -> str:
    """Format callees of a target node.

    Deduplicates callees by node id. Uses inline format for <=5 callees,
    multi-line with truncation for larger sets.

    Output (small):
        name (type, file:line) -> file:callee:line, file:callee:line
    Output (large):
        name (type, file:line) -> 42 callees:
          file:callee:line
          file:callee:line
          ... and N more
    """
    header = fmt_node(target)
    if not callees:
        return f"{header} -> (none)"
    unique = _dedup_nodes(callees)
    callee_parts = [
        f"{c.file_path}:{c.name}:{c.line_start}" for c in unique
    ]
    if len(callee_parts) <= _INLINE_THRESHOLD:
        return f"{header} -> {', '.join(callee_parts)}"
    # Multi-line with truncation
    callee_parts = truncate_results(callee_parts)
    lines = [f"{header} -> {len(unique)} callees:"]
    for part in callee_parts:
        lines.append(f"  {part}")
    return "\n".join(lines)


def fmt_file_deps(file_path: str, deps: List[str]) -> str:
    """Format file dependencies (imports).

    Output:
        file_path imports:
        dep1
        dep2
    """
    if not deps:
        return f"{file_path} imports: (none)"
    dep_lines = [f"  {dep}" for dep in deps]
    dep_lines = truncate_results(dep_lines)
    lines = [f"{file_path} imports:"]
    lines.extend(dep_lines)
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
    rdep_lines = [f"  {rdep}" for rdep in rdeps]
    rdep_lines = truncate_results(rdep_lines)
    lines = [f"{file_path} imported-by (depth={depth}):"]
    lines.extend(rdep_lines)
    return "\n".join(lines)


def fmt_impact(
    target: str,
    target_file: str,
    direct: List[str],
    transitive: List[str],
) -> str:
    """Format impact analysis with risk level.

    Risk: HIGH if >=3 direct, MEDIUM if >=3 total, LOW otherwise.
    Truncates direct/transitive lists at 20 each.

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
        shown = direct[:20]
        overflow = f", ... and {len(direct) - 20} more" if len(direct) > 20 else ""
        lines.append(f"  direct ({len(direct)}): {', '.join(shown)}{overflow}")
    else:
        lines.append("  direct (0): (none)")
    if transitive:
        shown = transitive[:20]
        overflow = f", ... and {len(transitive) - 20} more" if len(transitive) > 20 else ""
        lines.append(
            f"  transitive ({len(transitive)}): {', '.join(shown)}{overflow}"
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
    Deduplicates caller/callee names and caps at 8 per entity.
    Truncates total entities at 50.

    Output:
        file_path (N entities):
        name (type, line) <- caller1, caller2 -> callee1, callee2
    """
    if not entities:
        return f"{file_path}: (empty)"
    total = len(entities)
    shown = entities[:50]
    lines = [f"{file_path} ({total} entities):"]
    for node, callers, callees in shown:
        parts = [f"  {node.name} ({_abbrev(node.type)}, L{node.line_start})"]
        if callers:
            # Deduplicate caller names, cap at 8
            seen: Set[str] = set()
            unique_names: List[str] = []
            for c, _ in callers:
                if c.name not in seen:
                    seen.add(c.name)
                    unique_names.append(c.name)
            if len(unique_names) > 8:
                parts.append(f"<- {', '.join(unique_names[:8])}, +{len(unique_names) - 8}")
            else:
                parts.append(f"<- {', '.join(unique_names)}")
        if callees:
            seen2: Set[str] = set()
            unique_names2: List[str] = []
            for c, _ in callees:
                if c.name not in seen2:
                    seen2.add(c.name)
                    unique_names2.append(c.name)
            if len(unique_names2) > 8:
                parts.append(f"-> {', '.join(unique_names2[:8])}, +{len(unique_names2) - 8}")
            else:
                parts.append(f"-> {', '.join(unique_names2)}")
        lines.append(" ".join(parts))
    if total > 50:
        lines.append(f"  ... and {total - 50} more entities")
    return "\n".join(lines)


def fmt_search_results(
    pattern: str,
    matches: List[GraphNode],
) -> str:
    """Format search results (entities matching a pattern).

    Output:
        search "pattern" (N matches):
        name (type, file:line)
    """
    if not matches:
        return f'search "{pattern}": no matches'
    # Sort by file path then line
    matches = sorted(matches, key=lambda n: (n.file_path, n.line_start))
    lines = [f'search "{pattern}" ({len(matches)} matches):']
    node_lines = [f"  {fmt_node(node)}" for node in matches]
    node_lines = truncate_results(node_lines)
    lines.extend(node_lines)
    return "\n".join(lines)


def fmt_exports(
    file_path: str,
    exports: List[GraphNode],
) -> str:
    """Format file exports (definition entities only).

    Output:
        file_path exports (N):
        name (type, line)
    """
    if not exports:
        return f"{file_path} exports: (none)"
    lines = [f"{file_path} exports ({len(exports)}):"]
    shown = exports[:50]
    for node in shown:
        lines.append(f"  {node.name} ({_abbrev(node.type)}, L{node.line_start})")
    if len(exports) > 50:
        lines.append(f"  ... and {len(exports) - 50} more")
    return "\n".join(lines)


def fmt_path(
    source: str,
    target: str,
    path_nodes: List[GraphNode],
    edge_types: Optional[List[Optional[str]]] = None,
    reverse_exists: bool = False,
) -> str:
    """Format shortest path with edge labels and numbered steps."""
    if not path_nodes:
        msg = f"path {source} -> {target}: no path found"
        if reverse_exists:
            msg += f"\n  (reverse path exists: {target} -> {source})"
        return msg

    hops = len(path_nodes) - 1
    if hops == 0:
        return f"path {source} -> {target} (0 hops):\n  1. {fmt_node(path_nodes[0])}"

    lines = [f"path {source} -> {target} ({hops} hops):"]
    for i, node in enumerate(path_nodes):
        lines.append(f"  {i + 1}. {fmt_node(node)}")
        if i < len(path_nodes) - 1:
            etype = "calls"
            if edge_types and i < len(edge_types) and edge_types[i]:
                etype = edge_types[i]
            lines.append(f"     -[{etype}]->")

    return "\n".join(lines)


def fmt_file_path(
    source: str,
    target: str,
    file_path_list: List[str],
) -> str:
    """Format a file-level dependency path."""
    if not file_path_list:
        return f"file path {source} -> {target}: no path found"
    hops = len(file_path_list) - 1
    chain = " -> ".join(file_path_list)
    return f"file path {source} -> {target} ({hops} hops):\n  {chain}"


def fmt_dead_code(dead_nodes: List[GraphNode]) -> str:
    """Format dead code (unreferenced nodes).

    Truncates at 30 entries.

    Output:
        dead code (N):
        name (type, file:line)
    """
    if not dead_nodes:
        return "dead code (0): none found"
    lines = [f"dead code ({len(dead_nodes)}):"]
    node_lines = [f"  {fmt_node(node)}" for node in dead_nodes]
    node_lines = truncate_results(node_lines)
    lines.extend(node_lines)
    return "\n".join(lines)


def fmt_cycles(cycles: List[List[str]]) -> str:
    """Format dependency cycles.

    Truncates at 20 cycles.

    Output:
        cycles (N):
        a -> b -> c -> a
    """
    if not cycles:
        return "cycles (0): none found"
    lines = [f"cycles ({len(cycles)}):"]
    cycle_lines = [f"  {' -> '.join(cycle)}" for cycle in cycles]
    cycle_lines = truncate_results(cycle_lines, max_items=20)
    lines.extend(cycle_lines)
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


def fmt_snippet(lines: List[str], indent: str = "  ") -> str:
    """Format source snippet lines with ``|`` prefix.

    Returns an empty string when *lines* is empty so callers can
    unconditionally append the result.

    Example output::

        | export function LoginGate({ children }: Props) {
        |   const { session } = useSupabase();
        |   const persist = usePersistence();
    """
    if not lines:
        return ""
    return "\n".join(f"{indent}| {line}" for line in lines)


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
