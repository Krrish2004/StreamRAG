# MCP Tools Production-Grade Improvements

> **For Claude:** REQUIRED SUB-SKILL: Use superpowers:executing-plans to implement this plan task-by-task.

**Goal:** Make `ask_graph`, `find_path`, and `visualize_deps` production-grade MCP tools with rich output, robust routing, and complete coverage.

**Architecture:** Incremental polish of existing tools (Approach A). No new files — enhance `smart.py`, `analysis.py`, `visualization.py`, `formatting.py`, and `smart_query.py` in-place. All changes are additive except formatter rewrites.

**Tech Stack:** Python, LiquidGraph, Mermaid/DOT, regex NL patterns

---

## Task 1: Upgrade `find_path` — edge labels and file-level paths

The current `find_path` only returns node names with hop count. Production-grade means: show edge types on each hop, support file-level path queries, suggest reverse path when no forward path exists, and show numbered steps.

**Files:**
- Modify: `streamrag/graph.py:502-536` (add `find_path_with_edges` method)
- Modify: `streamrag/mcp_tools/analysis.py:145-186` (`tool_find_path`)
- Modify: `streamrag/mcp_tools/formatting.py:266-282` (`fmt_path`)
- Test: `tests/test_mcp_tools/test_analysis.py`

### Step 1: Add `find_path_with_edges` to LiquidGraph

Add a new method right after `find_path` (line 536) that returns both node IDs and edge types along the path.

```python
# In streamrag/graph.py, after find_path method (~line 536):

def find_path_with_edges(
    self,
    source_id: str,
    target_id: str,
    max_depth: int = 10,
) -> Optional[List[Tuple[str, Optional[str]]]]:
    """Find shortest path with edge types.

    Returns list of (node_id, edge_type_to_next) tuples.
    The last tuple has edge_type=None (no outgoing edge from terminal node).
    Returns None if no path exists.
    """
    if source_id == target_id:
        return [(source_id, None)]

    visited: Set[str] = {source_id}
    # parent[node_id] = (parent_id, edge_type_from_parent)
    parent: Dict[str, Tuple[str, str]] = {}
    queue: deque = deque([(source_id, 0)])

    while queue:
        current_id, depth = queue.popleft()
        if depth >= max_depth:
            continue
        for edge in self.get_outgoing_edges(current_id):
            if edge.target_id not in visited:
                visited.add(edge.target_id)
                parent[edge.target_id] = (current_id, edge.edge_type)
                if edge.target_id == target_id:
                    # Reconstruct path with edge types
                    path: List[Tuple[str, Optional[str]]] = []
                    cur = target_id
                    while cur in parent:
                        prev_id, etype = parent[cur]
                        path.append((cur, None))
                        # Set edge type on the previous entry
                        if path:
                            path[-1] = (cur, None)
                        cur = prev_id
                    path.append((cur, None))
                    path.reverse()
                    # Set edge types: path[i] connects to path[i+1] via edge
                    result: List[Tuple[str, Optional[str]]] = []
                    for idx in range(len(path)):
                        nid = path[idx][0]
                        if idx < len(path) - 1:
                            next_nid = path[idx + 1][0]
                            # Find the edge type from parent reconstruction
                            if next_nid in parent and parent[next_nid][0] == nid:
                                result.append((nid, parent[next_nid][1]))
                            else:
                                result.append((nid, "calls"))
                        else:
                            result.append((nid, None))
                    return result
                queue.append((edge.target_id, depth + 1))

    return None
```

### Step 2: Add `find_file_path` to LiquidGraph

Add a file-level BFS path finder, right after `find_path_with_edges`:

```python
def find_file_path(
    self,
    source_file: str,
    target_file: str,
    max_depth: int = 10,
) -> Optional[List[str]]:
    """Find shortest file-level dependency path.

    Returns list of file paths from source to target, or None.
    """
    if source_file == target_file:
        return [source_file]

    visited: Set[str] = {source_file}
    parent: Dict[str, str] = {}
    queue: deque = deque([(source_file, 0)])

    while queue:
        current_file, depth = queue.popleft()
        if depth >= max_depth:
            continue
        # Get all outgoing file deps from this file
        for node_id in self._nodes_by_file.get(current_file, set()):
            for edge in self.get_outgoing_edges(node_id):
                target_node = self.get_node(edge.target_id)
                if target_node is None:
                    continue
                next_file = target_node.file_path
                if next_file not in visited:
                    visited.add(next_file)
                    parent[next_file] = current_file
                    if next_file == target_file:
                        path = [target_file]
                        cur = target_file
                        while cur in parent:
                            cur = parent[cur]
                            path.append(cur)
                        return list(reversed(path))
                    queue.append((next_file, depth + 1))

    return None
```

### Step 3: Rewrite `fmt_path` for rich output

Replace `fmt_path` in `formatting.py:266-282`:

```python
def fmt_path(
    source: str,
    target: str,
    path_nodes: List[GraphNode],
    edge_types: Optional[List[Optional[str]]] = None,
    reverse_exists: bool = False,
) -> str:
    """Format shortest path with edge labels and numbered steps.

    Output (with edges):
        path source -> target (3 hops):
          1. startup (fn, src/main.py:5)
             -[calls]->
          2. handle_request (fn, src/api.py:10)
             -[calls]->
          3. validate (fn, src/auth.py:5)
             -[imports]->
          4. query (fn, src/db.py:1)

    Output (no path):
        path source -> target: no path found
        (reverse path exists: target -> source, 2 hops)

    Output (file-level):
        path src/api.py -> src/db.py (2 hops):
          src/api.py -> src/auth.py -> src/db.py
    """
    if not path_nodes:
        msg = f"path {source} -> {target}: no path found"
        if reverse_exists:
            msg += f"\n  (reverse path exists: {target} -> {source})"
        return msg

    hops = len(path_nodes) - 1

    # Single node (self-path)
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
    """Format a file-level dependency path.

    Output:
        file path src/api.py -> src/db.py (2 hops):
          src/api.py -> src/auth.py -> src/db.py
    """
    if not file_path_list:
        return f"file path {source} -> {target}: no path found"
    hops = len(file_path_list) - 1
    chain = " -> ".join(file_path_list)
    return f"file path {source} -> {target} ({hops} hops):\n  {chain}"
```

### Step 4: Rewrite `tool_find_path` for full features

Replace `tool_find_path` in `analysis.py:145-186`:

```python
def tool_find_path(
    server: "StreamRAGMCPServer",
    source: str,
    target: str,
) -> str:
    """Find the shortest dependency path between two entities or files.

    1. Try both source and target as files first (file-level path)
    2. Fall back to entity-level path with edge labels
    3. If no forward path, check reverse and mention it
    4. Try all source/target node combinations, pick shortest
    """
    from streamrag.mcp_tools.navigation import _resolve_file

    bridge = server._ensure_graph_loaded()
    graph: LiquidGraph = bridge.graph

    # --- File-level path ---
    source_file = _resolve_file(server, source)
    target_file = _resolve_file(server, target)

    if source_file is not None and target_file is not None:
        file_path_result = graph.find_file_path(source_file, target_file)
        if file_path_result is not None:
            return fmt_file_path(source, target, file_path_result)
        # Try reverse
        reverse_result = graph.find_file_path(target_file, source_file)
        if reverse_result is not None:
            result = fmt_file_path(source, target, [])
            return result + f"\n  (reverse path exists: {target} -> {source}, {len(reverse_result) - 1} hops)"
        return fmt_file_path(source, target, [])

    # --- Entity-level path ---
    source_nodes = _resolve_nodes(server, source)
    if not source_nodes:
        return f"Source '{source}' not found in graph"

    target_nodes = _resolve_nodes(server, target)
    if not target_nodes:
        return f"Target '{target}' not found in graph"

    # Try combinations, pick shortest path
    best_path: Optional[List[Tuple[str, Optional[str]]]] = None
    for src_node in source_nodes[:10]:
        for tgt_node in target_nodes[:10]:
            path_result = graph.find_path_with_edges(src_node.id, tgt_node.id)
            if path_result is not None:
                if best_path is None or len(path_result) < len(best_path):
                    best_path = path_result

    if best_path is not None:
        path_nodes: List[GraphNode] = []
        edge_types: List[Optional[str]] = []
        for node_id, etype in best_path:
            node = graph.get_node(node_id)
            if node is not None:
                path_nodes.append(node)
                edge_types.append(etype)
        return fmt_path(source, target, path_nodes, edge_types=edge_types)

    # No forward path — check reverse
    reverse_exists = False
    for tgt_node in target_nodes[:5]:
        for src_node in source_nodes[:5]:
            rev = graph.find_path(tgt_node.id, src_node.id)
            if rev is not None:
                reverse_exists = True
                break
        if reverse_exists:
            break

    return fmt_path(source, target, [], reverse_exists=reverse_exists)
```

### Step 5: Write tests for enhanced find_path

Add to `tests/test_mcp_tools/test_analysis.py`:

```python
class TestToolFindPathEnhanced:
    """Tests for enhanced find_path with edge labels, file paths, reverse hints."""

    def test_path_shows_edge_types(self, chain_server):
        """Path output includes edge type labels."""
        result = tool_find_path(chain_server, "startup", "query")
        assert "-[calls]->" in result

    def test_path_numbered_steps(self, chain_server):
        """Path output shows numbered steps."""
        result = tool_find_path(chain_server, "startup", "query")
        assert "1." in result
        assert "2." in result

    def test_file_level_path(self, chain_server):
        """File paths resolve to file-level BFS."""
        result = tool_find_path(chain_server, "src/main.py", "src/db.py")
        assert "file path" in result
        assert "src/main.py" in result
        assert "src/db.py" in result

    def test_file_level_no_path(self, chain_server):
        """No file-level path from db back to main."""
        result = tool_find_path(chain_server, "src/db.py", "src/main.py")
        assert "no path found" in result

    def test_reverse_path_hint(self, chain_server):
        """When no forward path exists but reverse does, mention it."""
        result = tool_find_path(chain_server, "query", "startup")
        assert "no path found" in result
        assert "reverse path exists" in result

    def test_self_path_shows_single_step(self, chain_server):
        """Self-path shows 0 hops with single numbered step."""
        result = tool_find_path(chain_server, "startup", "startup")
        assert "0 hops" in result
        assert "1." in result
```

### Step 6: Run tests, verify pass

```bash
cd /Users/krrish/StreamRAG && python -m pytest tests/test_mcp_tools/test_analysis.py -x -q
```

### Step 7: Commit

```bash
git add streamrag/graph.py streamrag/mcp_tools/analysis.py streamrag/mcp_tools/formatting.py tests/test_mcp_tools/test_analysis.py
git commit -m "feat: production-grade find_path with edge labels, file paths, reverse hints"
```

---

## Task 2: Upgrade `visualize_deps` — edge labels, highlighting, subgraph grouping

Current visualization is bare Mermaid/DOT with no edge labels, no visual hierarchy, no target highlighting, and no stats. Production-grade means: labeled edges, target node styling, module-grouped subgraphs, direction control, and a summary line.

**Files:**
- Modify: `streamrag/mcp_tools/visualization.py` (full rewrite of renderers and BFS)
- Test: `tests/test_mcp_tools/test_visualization.py`

### Step 1: Add edge-type-aware BFS for files

Replace `_bfs_file_deps` to track edge types:

```python
def _bfs_file_deps(
    graph: "LiquidGraph",
    start_file: str,
    max_depth: int,
    direction: str = "both",
) -> Tuple[List[str], List[Tuple[str, str, str]]]:
    """BFS from a file to collect connected files and labeled edges.

    Args:
        direction: "forward" (outgoing only), "backward" (incoming only), "both"

    Returns (nodes, edges) where:
        nodes: list of file paths
        edges: list of (source_file, target_file, edge_type) tuples
    """
    visited: Set[str] = {start_file}
    queue: deque = deque([(start_file, 0)])
    all_files: List[str] = [start_file]
    all_edges: List[Tuple[str, str, str]] = []
    seen_edges: Set[Tuple[str, str]] = set()

    while queue:
        if len(all_files) > 50:
            break
        current_file, depth = queue.popleft()
        if depth >= max_depth:
            continue

        file_nodes = graph.get_nodes_by_file(current_file)
        for node in file_nodes:
            # Outgoing edges
            if direction in ("forward", "both"):
                for edge in graph.get_outgoing_edges(node.id):
                    target = graph.get_node(edge.target_id)
                    if target is not None and target.file_path != current_file:
                        edge_key = (current_file, target.file_path)
                        if edge_key not in seen_edges:
                            seen_edges.add(edge_key)
                            all_edges.append((current_file, target.file_path, edge.edge_type))
                        if target.file_path not in visited:
                            visited.add(target.file_path)
                            all_files.append(target.file_path)
                            queue.append((target.file_path, depth + 1))

            # Incoming edges
            if direction in ("backward", "both"):
                for edge in graph.get_incoming_edges(node.id):
                    source = graph.get_node(edge.source_id)
                    if source is not None and source.file_path != current_file:
                        edge_key = (source.file_path, current_file)
                        if edge_key not in seen_edges:
                            seen_edges.add(edge_key)
                            all_edges.append((source.file_path, current_file, edge.edge_type))
                        if source.file_path not in visited:
                            visited.add(source.file_path)
                            all_files.append(source.file_path)
                            queue.append((source.file_path, depth + 1))

    return all_files, all_edges
```

### Step 2: Add edge-type-aware entity BFS

Replace `_bfs_entity_deps` similarly:

```python
def _bfs_entity_deps(
    graph: "LiquidGraph",
    start_node_id: str,
    max_depth: int,
    direction: str = "both",
) -> Tuple[List[Tuple[str, str, str]], List[Tuple[str, str, str]]]:
    """BFS from an entity node to collect connected entities and labeled edges.

    Returns (node_infos, edges) where:
        node_infos: list of (name, type, file_path) tuples
        edges: list of (source_name, target_name, edge_type) tuples
    """
    start_node = graph.get_node(start_node_id)
    if start_node is None:
        return [], []

    visited: Set[str] = {start_node_id}
    queue: deque = deque([(start_node_id, 0)])
    node_infos: Dict[str, Tuple[str, str, str]] = {
        start_node_id: (start_node.name, start_node.type, start_node.file_path)
    }
    all_edges: List[Tuple[str, str, str]] = []
    seen_edges: Set[Tuple[str, str]] = set()

    while queue:
        if len(visited) > 50:
            break
        current_id, depth = queue.popleft()
        if depth >= max_depth:
            continue

        current = graph.get_node(current_id)
        if current is None:
            continue

        if direction in ("forward", "both"):
            for edge in graph.get_outgoing_edges(current_id):
                target = graph.get_node(edge.target_id)
                if target is not None:
                    edge_key = (current_id, target.id)
                    if edge_key not in seen_edges:
                        seen_edges.add(edge_key)
                        all_edges.append((current.name, target.name, edge.edge_type))
                    if target.id not in visited:
                        visited.add(target.id)
                        node_infos[target.id] = (target.name, target.type, target.file_path)
                        queue.append((target.id, depth + 1))

        if direction in ("backward", "both"):
            for edge in graph.get_incoming_edges(current_id):
                source = graph.get_node(edge.source_id)
                if source is not None:
                    edge_key = (source.id, current_id)
                    if edge_key not in seen_edges:
                        seen_edges.add(edge_key)
                        all_edges.append((source.name, current.name, edge.edge_type))
                    if source.id not in visited:
                        visited.add(source.id)
                        node_infos[source.id] = (source.name, source.type, source.file_path)
                        queue.append((source.id, depth + 1))

    return list(node_infos.values()), all_edges
```

### Step 3: Rewrite Mermaid renderer with labels, highlighting, subgraphs

```python
def _render_mermaid(
    nodes: List[str],
    edges: List[Tuple[str, str, str]],
    is_file_graph: bool,
    target_node: str = "",
) -> str:
    """Render nodes and edges as a Mermaid flowchart with edge labels, highlighting, and subgraphs."""
    lines = ["flowchart LR"]

    if is_file_graph:
        # Group files by directory
        groups: Dict[str, List[str]] = defaultdict(list)
        for node in nodes:
            directory = os.path.dirname(node) or "."
            groups[directory].append(node)

        # Emit subgraphs for directories with >1 file
        for directory, group_nodes in sorted(groups.items()):
            if len(group_nodes) > 1:
                dir_id = _sanitize_mermaid_id(directory)
                dir_label = os.path.basename(directory) or directory
                lines.append(f"  subgraph {dir_id}[\"{dir_label}/\"]")
                for node in group_nodes:
                    node_id = _sanitize_mermaid_id(node)
                    label = _short_label(node)
                    if node == target_node:
                        lines.append(f"    {node_id}[[\"{label}\"]]")
                    else:
                        lines.append(f"    {node_id}[\"{label}\"]")
                lines.append("  end")
            else:
                for node in group_nodes:
                    node_id = _sanitize_mermaid_id(node)
                    label = _short_label(node)
                    if node == target_node:
                        lines.append(f"  {node_id}[[\"{label}\"]]")
                    else:
                        lines.append(f"  {node_id}[\"{label}\"]")
    else:
        # Entity graph — no subgraphs
        for node in nodes:
            node_id = _sanitize_mermaid_id(node)
            if node == target_node:
                lines.append(f"  {node_id}[[\"{node}\"]]")
            else:
                lines.append(f"  {node_id}[\"{node}\"]")

    # Edge declarations with labels
    # Deduplicate edge types between same pair into combined label
    edge_labels: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    for source, target_name, etype in edges:
        edge_labels[(source, target_name)].add(etype)

    for (source, target_name), etypes in edge_labels.items():
        src_id = _sanitize_mermaid_id(source)
        tgt_id = _sanitize_mermaid_id(target_name)
        label = ", ".join(sorted(etypes))
        lines.append(f"  {src_id} -->|{label}| {tgt_id}")

    # Highlight target node styling
    if target_node:
        target_id = _sanitize_mermaid_id(target_node)
        lines.append(f"  style {target_id} stroke:#f66,stroke-width:3px")

    return "\n".join(lines)
```

### Step 4: Rewrite DOT renderer with labels and subgraphs

```python
def _render_dot(
    nodes: List[str],
    edges: List[Tuple[str, str, str]],
    is_file_graph: bool,
    target_node: str = "",
) -> str:
    """Render nodes and edges as a DOT digraph with edge labels and subgraphs."""
    lines = ["digraph deps {", "  rankdir=LR;", "  node [shape=box, fontname=\"Helvetica\"];"]

    if is_file_graph:
        groups: Dict[str, List[str]] = defaultdict(list)
        for node in nodes:
            directory = os.path.dirname(node) or "."
            groups[directory].append(node)

        cluster_idx = 0
        for directory, group_nodes in sorted(groups.items()):
            if len(group_nodes) > 1:
                dir_label = os.path.basename(directory) or directory
                lines.append(f"  subgraph cluster_{cluster_idx} {{")
                lines.append(f"    label=\"{dir_label}/\";")
                for node in group_nodes:
                    label = _short_label(node)
                    style = ", style=bold, color=red" if node == target_node else ""
                    lines.append(f"    \"{node}\" [label=\"{label}\"{style}];")
                lines.append("  }")
                cluster_idx += 1
            else:
                for node in group_nodes:
                    label = _short_label(node)
                    style = ", style=bold, color=red" if node == target_node else ""
                    lines.append(f"  \"{node}\" [label=\"{label}\"{style}];")
    else:
        for node in nodes:
            style = ", style=bold, color=red" if node == target_node else ""
            lines.append(f"  \"{node}\" [label=\"{node}\"{style}];")

    # Edges with labels
    edge_labels: Dict[Tuple[str, str], Set[str]] = defaultdict(set)
    for source, target_name, etype in edges:
        edge_labels[(source, target_name)].add(etype)

    for (source, target_name), etypes in edge_labels.items():
        label = ", ".join(sorted(etypes))
        lines.append(f"  \"{source}\" -> \"{target_name}\" [label=\"{label}\"];")

    lines.append("}")
    return "\n".join(lines)
```

### Step 5: Rewrite `tool_visualize_deps` with direction control and stats

```python
def tool_visualize_deps(
    server: "StreamRAGMCPServer",
    target: str,
    format: str = "mermaid",
    depth: int = 2,
) -> str:
    """Generate a dependency diagram for a file or entity.

    Args:
        target: File path (suffix match) or entity name.
        format: "mermaid" or "dot".
        depth: BFS traversal depth (1-10, default 2).

    Returns:
        A Mermaid flowchart or DOT digraph string with edge labels,
        target highlighting, module subgraphs, and summary stats.
    """
    from streamrag.mcp_tools.navigation import _resolve_file, _resolve_nodes

    depth = max(1, min(depth, 10))

    fmt = format.lower().strip()
    if fmt not in ("mermaid", "dot"):
        fmt = "mermaid"

    bridge = server._ensure_graph_loaded()
    graph = bridge.graph

    # Try as file first
    resolved_file = _resolve_file(server, target)
    if resolved_file is not None:
        nodes, edges = _bfs_file_deps(graph, resolved_file, depth)
        if not edges:
            return f"No dependencies found for file '{target}'"
        if fmt == "dot":
            diagram = _render_dot(nodes, edges, is_file_graph=True, target_node=resolved_file)
        else:
            diagram = _render_mermaid(nodes, edges, is_file_graph=True, target_node=resolved_file)
        return f"{diagram}\n\n{len(nodes)} files, {len(edges)} edges, depth={depth}"

    # Try as entity name
    entity_nodes = _resolve_nodes(server, target)
    if not entity_nodes:
        return f"Target '{target}' not found in graph (tried as file and entity)"

    node = entity_nodes[0]
    node_infos, edges = _bfs_entity_deps(graph, node.id, depth)
    if not edges:
        return f"No dependencies found for entity '{target}'"
    entity_names = [info[0] for info in node_infos]
    if fmt == "dot":
        diagram = _render_dot(entity_names, edges, is_file_graph=False, target_node=node.name)
    else:
        diagram = _render_mermaid(entity_names, edges, is_file_graph=False, target_node=node.name)
    return f"{diagram}\n\n{len(entity_names)} entities, {len(edges)} edges, depth={depth}"
```

### Step 6: Add `import os` and `defaultdict` to visualization.py imports

At the top of `visualization.py`, ensure these imports exist:

```python
import os
from collections import defaultdict, deque
```

### Step 7: Update tests for enhanced visualization

Replace and extend `tests/test_mcp_tools/test_visualization.py` test classes. Add:

```python
class TestRenderMermaidEnhanced:
    def test_edge_labels(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_mermaid(nodes, edges, is_file_graph=True)
        assert "|calls|" in result

    def test_target_highlighting(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_mermaid(nodes, edges, is_file_graph=True, target_node="src/auth.py")
        assert "stroke:#f66" in result
        assert '[[' in result  # double-bracket = stadium shape for target

    def test_subgraph_grouping(self):
        nodes = ["src/auth.py", "src/db.py", "lib/utils.py"]
        edges = [("src/auth.py", "lib/utils.py", "imports")]
        result = _render_mermaid(nodes, edges, is_file_graph=True)
        assert "subgraph" in result
        assert "src" in result

    def test_multiple_edge_types_combined(self):
        nodes = ["a", "b"]
        edges = [("a", "b", "calls"), ("a", "b", "imports")]
        result = _render_mermaid(nodes, edges, is_file_graph=False)
        assert "calls" in result
        assert "imports" in result


class TestRenderDotEnhanced:
    def test_edge_labels(self):
        nodes = ["src/auth.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_dot(nodes + ["src/db.py"], edges, is_file_graph=True)
        assert 'label="calls"' in result

    def test_target_highlighting(self):
        nodes = ["src/auth.py", "src/db.py"]
        edges = [("src/auth.py", "src/db.py", "calls")]
        result = _render_dot(nodes, edges, is_file_graph=True, target_node="src/auth.py")
        assert "bold" in result or "red" in result


class TestVisualizeDepsEnhanced:
    def test_stats_appended(self, chain_server):
        result = tool_visualize_deps(chain_server, "src/api.py")
        assert "files" in result
        assert "edges" in result
        assert "depth=" in result

    def test_target_highlighted_in_output(self, chain_server):
        result = tool_visualize_deps(chain_server, "src/api.py")
        assert "stroke:#f66" in result or "[[" in result
```

### Step 8: Run tests, verify pass

```bash
cd /Users/krrish/StreamRAG && python -m pytest tests/test_mcp_tools/test_visualization.py -x -q
```

### Step 9: Commit

```bash
git add streamrag/mcp_tools/visualization.py tests/test_mcp_tools/test_visualization.py
git commit -m "feat: production-grade visualize_deps with edge labels, highlighting, subgraphs"
```

---

## Task 3: Upgrade `ask_graph` — robust NL routing with synonyms, multi-command, file detection

Current `ask_graph` has ~20 regex patterns and a dumb fallback. Production-grade means: 50+ patterns covering all phrasings, file path auto-detection, better error messages with graph-aware suggestions, and proper synonym handling.

**Files:**
- Modify: `streamrag/smart_query.py:14-73` (expand NL_PATTERNS)
- Modify: `streamrag/mcp_tools/smart.py` (better dispatch, graph-aware help)
- Test: `tests/test_mcp_tools/test_smart.py`

### Step 1: Expand NL_PATTERNS in smart_query.py

Replace the `NL_PATTERNS` list (`smart_query.py:14-73`) with comprehensive coverage:

```python
NL_PATTERNS: List[Tuple[str, str, Optional[int]]] = [
    # ── Callers / who calls ──
    (r"(?:who|what)\s+(?:calls?|invokes?|uses?|references?)\s+(\S+)", "callers", 1),
    (r"callers?\s+(?:of\s+)?(\S+)", "callers", 1),
    (r"where\s+is\s+(\S+)\s+(?:called|used|invoked|referenced)", "callers", 1),
    (r"(?:usages?|references?)\s+(?:of\s+|for\s+)?(\S+)", "callers", 1),
    (r"who\s+(?:depends|relies)\s+on\s+(\S+)", "callers", 1),
    (r"find\s+(?:all\s+)?(?:usages?|references?)\s+(?:of\s+|for\s+)?(\S+)", "callers", 1),
    (r"(\S+)\s+is\s+(?:called|used|invoked)\s+(?:by|where|in)", "callers", 1),

    # ── Callees / what does X call ──
    (r"what\s+does\s+(\S+)\s+(?:call|invoke|use|import|depend\s+on)", "callees", 1),
    (r"callees?\s+(?:of\s+)?(\S+)", "callees", 1),
    (r"(\S+)\s+(?:calls?|depends\s+on|uses?)\s+what", "callees", 1),
    (r"what\s+(?:does|is)\s+(\S+)\s+(?:using|importing|calling)", "callees", 1),
    (r"(?:internal\s+)?dependencies\s+of\s+(?:function|class|method)\s+(\S+)", "callees", 1),

    # ── Reverse dependencies (must be before forward deps) ──
    (r"reverse\s+dep(?:endencie)?s\s+(?:of\s+|for\s+)?(\S+)", "rdeps", 1),
    (r"what\s+depends\s+on\s+(\S+)", "rdeps", 1),
    (r"what\s+(?:files?|modules?)\s+(?:use|import|require|depend\s+on)\s+(\S+)", "rdeps", 1),
    (r"dependents?\s+(?:of\s+)?(\S+)", "rdeps", 1),
    (r"who\s+imports?\s+(\S+)", "rdeps", 1),
    (r"(?:files?|modules?)\s+(?:that\s+)?import\s+(\S+)", "rdeps", 1),
    (r"(?:files?|modules?)\s+(?:that\s+)?depend\s+on\s+(\S+)", "rdeps", 1),
    (r"what\s+would\s+break\s+if\s+(?:I\s+)?(?:change|remove|delete)\s+(\S+)", "rdeps", 1),

    # ── Forward dependencies (file-level) ──
    (r"(?:forward\s+)?dep(?:endencie)?s\s+(?:of\s+|for\s+)?(\S+)", "deps", 1),
    (r"what\s+(?:does|files?)\s+(\S+)\s+(?:depend\s+on|import|require)", "deps", 1),
    (r"imports?\s+(?:of\s+|in\s+|for\s+)?(\S+)", "deps", 1),
    (r"what\s+does\s+(\S+)\s+import", "deps", 1),

    # ── Direct impact analysis ──
    (r"direct\s+(?:impact|affected\s+files?)\s+(?:of\s+|by\s+)?(\S+)", "impact_direct", 1),

    # ── Impact analysis ──
    (r"(?:impact|affected|blast\s+radius)\s+(?:of\s+|by\s+|from\s+)?(?:(?:changes?\s+(?:to\s+|in\s+))|(?:(?:changing|modifying|editing)\s+))?(\S+)", "impact", 1),
    (r"what\s+(?:is|would\s+be)\s+affected\s+(?:by|if)\s+(?:I\s+)?(?:change|modify|edit|remove|delete)\s+(\S+)", "impact", 1),
    (r"what\s+\w+\s+(?:would|will|could|are|get)\s+(?:be\s+)?affected\s+(?:by|if|when)\s+(?:\w+\s+)?(?:chang(?:e|ing)|modify(?:ing)?|edit(?:ing)?)\s+(\S+)", "impact", 1),
    (r"(?:files?|modules?)\s+(?:that\s+)?(?:would|will|could|are|get)\s+(?:be\s+)?affected\s+(?:by\s+)?(?:changes?\s+(?:to|in)\s+)?(\S+)", "impact", 1),
    (r"(?:risk|danger)\s+(?:of\s+)?(?:changing|modifying|editing)\s+(\S+)", "impact", 1),
    (r"(?:how\s+)?(?:risky|dangerous)\s+(?:is\s+)?(?:it\s+)?(?:to\s+)?(?:change|modify|edit)\s+(\S+)", "impact", 1),

    # ── Dead code ──
    (r"(?:dead|unused|unreachable|orphan(?:ed)?)\s+(?:code|functions?|classes?|methods?|entities?)", "dead", None),
    (r"find\s+(?:dead|unused|unreachable)\s+(?:code|functions?)", "dead", None),
    (r"what(?:'s|\s+is)\s+(?:not\s+)?(?:used|unused|unreferenced)", "dead", None),
    (r"cleanup\s+(?:candidates?|opportunities)", "dead", None),

    # ── Cycles ──
    (r"(?:circular|cyclic)\s+(?:dep(?:endencie)?s?|imports?|references?)", "cycles", None),
    (r"(?:find\s+)?(?:dependency\s+)?cycles?", "cycles", None),
    (r"(?:import\s+)?loops?", "cycles", None),

    # ── Path ──
    (r"(?:path|route|chain|connection)\s+(?:from\s+)?(\S+)\s+(?:to|->)\s+(\S+)", "path", None),
    (r"how\s+(?:does|is|are)\s+(\S+)\s+(?:connected|related|linked)\s+to\s+(\S+)", "path", None),
    (r"(?:relationship|connection)\s+(?:between|from)\s+(\S+)\s+(?:and|to)\s+(\S+)", "path", None),
    (r"(\S+)\s+->+\s+(\S+)", "path", None),
    (r"how\s+does\s+(\S+)\s+(?:reach|get\s+to|connect\s+to)\s+(\S+)", "path", None),

    # ── Search ──
    (r"(?:search|find|look\s+for|locate)\s+(?:entities?\s+)?(?:matching\s+|named?\s+|called\s+)?['\"]?(\S+?)['\"]?$", "search", 1),
    (r"(?:entities?|functions?|classes?|symbols?|definitions?)\s+(?:matching|like|named|called)\s+['\"]?(\S+?)['\"]?$", "search", 1),
    (r"where\s+is\s+(\S+)\s+defined", "search", 1),
    (r"(?:definition|source)\s+(?:of\s+)?(\S+)", "search", 1),

    # ── Summary / Architecture ──
    (r"(?:summary|overview|architecture|stats|statistics|big\s+picture)", "summary", None),
    (r"how\s+(?:big|large)\s+is\s+(?:the\s+)?(?:project|codebase|graph)", "summary", None),
    (r"(?:project|codebase)\s+(?:summary|overview|structure)", "summary", None),

    # ── Visualize ──
    (r"(?:visuali[zs]e|diagram|draw|graph|chart|map)\s*(?:of\s+|for\s+)?(\S+)?", "visualize", 1),

    # ── Entity detail ──
    (r"(?:detail|info|about|describe)\s+(?:of\s+|for\s+|on\s+)?(\S+)", "entity", 1),
    (r"(?:show|describe|explain)\s+(?:me\s+)?(?:the\s+)?(?:details?\s+(?:of|for|about)\s+)?(\S+)", "entity", 1),
    (r"what\s+is\s+(\S+)", "entity", 1),

    # ── File structure / exports ──
    (r"(?:exports?|public\s+API|symbols?\s+in)\s+(?:of\s+|for\s+|from\s+|in\s+)?(\S+)", "exports", 1),
    (r"what\s+does\s+(\S+)\s+export", "exports", 1),
    (r"(?:structure|contents?|entities)\s+(?:of\s+|in\s+)?(\S+)", "exports", 1),
    (r"what(?:'s|\s+is)\s+(?:in|inside)\s+(\S+)", "exports", 1),
]
```

### Step 2: Add file path detection to `_dispatch`

In `smart.py`, update `_dispatch` to auto-detect file paths in args and route appropriately:

```python
def _is_file_like(name: str) -> bool:
    """Check if a name looks like a file path."""
    return (
        "." in name
        and any(name.endswith(ext) for ext in (
            ".py", ".ts", ".tsx", ".js", ".jsx", ".rs", ".go",
            ".java", ".c", ".cpp", ".h", ".hpp", ".rb", ".swift",
            ".kt", ".cs", ".vue", ".svelte", ".mjs", ".cjs",
        ))
    ) or "/" in name or "\\" in name
```

### Step 3: Improve help text with graph-aware examples

Replace `_HELP_TEXT` and add a function that generates context-aware help:

```python
def _build_help_text(server: "StreamRAGMCPServer") -> str:
    """Build help text with examples from the actual graph."""
    lines = [
        "I couldn't understand that question. Try:",
        '  "who calls <name>"          → find callers of a function/class',
        '  "what does <name> call"     → find callees',
        '  "dependencies of <file>"    → file-level forward deps',
        '  "what depends on <file>"    → file-level reverse deps',
        '  "impact of <file>"          → blast radius analysis',
        '  "path from <a> to <b>"      → shortest dependency path',
        '  "find dead code"            → unreachable functions',
        '  "find cycles"               → circular dependencies',
        '  "structure of <file>"       → file entities and relationships',
        '  "summary"                   → architecture overview',
        '  "where is <name> defined"   → find symbol definition',
        '  "visualize <file>"          → dependency diagram',
    ]

    # Add examples from the actual graph
    try:
        bridge = server._ensure_graph_loaded()
        graph = bridge.graph
        sample_names = []
        sample_files = []
        for node in graph.get_all_nodes()[:100]:
            if node.type in ("function", "class") and node.name not in sample_names:
                sample_names.append(node.name)
            if node.file_path not in sample_files:
                sample_files.append(node.file_path)
            if len(sample_names) >= 3 and len(sample_files) >= 2:
                break
        if sample_names or sample_files:
            lines.append("")
            lines.append("Examples from your codebase:")
            if sample_names:
                lines.append(f'  "who calls {sample_names[0]}"')
            if len(sample_names) >= 2:
                lines.append(f'  "path from {sample_names[0]} to {sample_names[1]}"')
            if sample_files:
                lines.append(f'  "impact of {sample_files[0]}"')
    except Exception:
        pass

    return "\n".join(lines)
```

### Step 4: Update `_keyword_fallback` to use graph-aware help

```python
def _keyword_fallback(
    server: "StreamRAGMCPServer",
    question: str,
) -> str:
    """Try keyword extraction + scope_task as a last resort."""
    from streamrag.mcp_tools.overview import extract_keywords, tool_scope_task

    keywords = extract_keywords(question)
    if keywords:
        task_str = " ".join(keywords)
        result = tool_scope_task(server, task_str)
        if "no relevant files found" not in result:
            return f'Interpreted as scope query for: {task_str}\n\n{result}'

    return _build_help_text(server)
```

### Step 5: Update `tool_ask_graph` to use graph-aware help

Replace the final fallback in `_dispatch`:

```python
        # Unrecognized command with args — try scope_task as fallback
        if args:
            return tool_scope_task(server, " ".join(args))

        return _build_help_text(server)
```

And update `tool_ask_graph`:

```python
def tool_ask_graph(
    server: "StreamRAGMCPServer",
    question: str,
) -> str:
    """Route a natural language question to the right graph tool."""
    if not question or not question.strip():
        return _build_help_text(server)

    try:
        from streamrag.smart_query import parse_query
        parsed = parse_query(question)
    except Exception as e:
        logger.debug("parse_query failed: %s", e)
        parsed = None

    if parsed is not None:
        command, args = parsed
        return _dispatch(server, command, args)

    return _keyword_fallback(server, question)
```

### Step 6: Write tests for enhanced ask_graph

Add to `tests/test_mcp_tools/test_smart.py`:

```python
class TestAskGraphEnhancedRouting:
    """Tests for expanded NL pattern coverage."""

    def test_usages_of(self, server):
        """'usages of validate' -> callers."""
        result = tool_ask_graph(server, "usages of validate")
        assert "handle_request" in result

    def test_references_of(self, server):
        """'references of validate' -> callers."""
        result = tool_ask_graph(server, "references of validate")
        assert "handle_request" in result

    def test_where_is_defined(self, server):
        """'where is validate defined' -> find_symbol."""
        result = tool_ask_graph(server, "where is validate defined")
        assert "validate" in result
        assert "src/auth.py" in result

    def test_what_is(self, server):
        """'what is validate' -> entity detail."""
        result = tool_ask_graph(server, "what is validate")
        assert "validate" in result

    def test_arrow_syntax(self, server):
        """'startup -> query' -> path."""
        result = tool_ask_graph(server, "startup -> query")
        assert "startup" in result
        assert "query" in result

    def test_relationship_between(self, server):
        """'relationship between startup and query' -> path."""
        result = tool_ask_graph(server, "relationship between startup and query")
        assert "startup" in result
        assert "query" in result

    def test_what_would_break(self, server):
        """'what would break if I change src/db.py' -> rdeps."""
        result = tool_ask_graph(server, "what would break if I change src/db.py")
        assert "src/auth.py" in result

    def test_how_risky_to_change(self, server):
        """'how risky is it to change src/db.py' -> impact."""
        result = tool_ask_graph(server, "how risky is it to change src/db.py")
        assert "IMPACT" in result

    def test_whats_in_file(self, server):
        """'what is in src/api.py' -> file structure."""
        result = tool_ask_graph(server, "what is in src/api.py")
        assert "handle_request" in result

    def test_project_overview(self, server):
        """'how big is the project' -> summary."""
        result = tool_ask_graph(server, "how big is the project")
        assert "architecture" in result.lower()

    def test_import_loops(self, server):
        """'import loops' -> cycles."""
        result = tool_ask_graph(server, "import loops")
        assert "cycles" in result.lower()

    def test_cleanup_candidates(self, server):
        """'cleanup candidates' -> dead code."""
        result = tool_ask_graph(server, "cleanup candidates")
        assert "dead code" in result.lower()


class TestAskGraphContextAwareHelp:
    """Tests for graph-aware help text."""

    def test_help_includes_examples(self, server):
        """Help text should include examples from the graph."""
        result = tool_ask_graph(server, "xyzzy nonsense gibberish")
        assert "couldn't understand" in result.lower() or "try" in result.lower()

    def test_empty_graph_still_shows_help(self):
        """Empty graph shows generic help."""
        graph = LiquidGraph()
        srv = FakeServer(graph)
        result = tool_ask_graph(srv, "xyzzy")
        assert "try" in result.lower()
```

### Step 7: Run all tests

```bash
cd /Users/krrish/StreamRAG && python -m pytest tests/test_mcp_tools/ -x -q
```

### Step 8: Commit

```bash
git add streamrag/smart_query.py streamrag/mcp_tools/smart.py tests/test_mcp_tools/test_smart.py
git commit -m "feat: production-grade ask_graph with 55+ NL patterns, graph-aware help"
```

---

## Task 4: Update existing tests for compatibility and run full suite

The refactored code changes function signatures (edge tuples are now 3-element, `fmt_path` has new params). Existing tests must be updated to match.

**Files:**
- Modify: `tests/test_mcp_tools/test_visualization.py` (edge tuples now 3-element)
- Modify: `tests/test_mcp_tools/test_formatting.py` (fmt_path signature change)
- Modify: `tests/test_mcp_tools/test_integration.py` (verify new output format)

### Step 1: Update test_visualization.py edge tuples

All test calls to `_render_mermaid` and `_render_dot` now pass 3-element edge tuples `(source, target, edge_type)` instead of 2-element. Update every test that constructs edges.

### Step 2: Update test_formatting.py for fmt_path

Tests calling `fmt_path` need to account for the new `edge_types` and `reverse_exists` params (both optional, so old calls should still work but verify output format).

### Step 3: Run full test suite

```bash
cd /Users/krrish/StreamRAG && python -m pytest tests/ -x -q
```

All tests must pass (including the ~600 non-MCP tests).

### Step 4: Commit

```bash
git add tests/
git commit -m "test: update existing tests for new find_path/visualize signatures"
```

---

## Task 5: Deploy and verify

### Step 1: Rsync to plugin directory

```bash
rsync -av --exclude='__pycache__' --exclude='.git' --exclude='*.egg-info' \
  /Users/krrish/StreamRAG/streamrag/ /Users/krrish/.claude/streamrag/StreamRAG/streamrag/
```

### Step 2: Run full test suite one more time

```bash
cd /Users/krrish/StreamRAG && python -m pytest tests/ -x -q
```

### Step 3: Final commit

```bash
git add -A
git commit -m "feat: production-grade MCP tools — ask_graph, find_path, visualize_deps"
```
