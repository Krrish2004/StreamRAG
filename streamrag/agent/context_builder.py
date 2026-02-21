"""Build context from graph state for Claude."""

import os
from typing import TYPE_CHECKING, Dict, List, Optional

from streamrag.bridge import DeltaGraphBridge

if TYPE_CHECKING:
    from streamrag.embeddings.cluster import Subsystem


def get_context_for_file(bridge: DeltaGraphBridge, file_path: str) -> Dict:
    """Get graph context for a specific file."""
    nodes = bridge.graph.get_nodes_by_file(file_path)
    entities = []
    for node in nodes:
        outgoing = bridge.graph.get_outgoing_edges(node.id)
        incoming = bridge.graph.get_incoming_edges(node.id)

        entities.append({
            "name": node.name,
            "type": node.type,
            "line_start": node.line_start,
            "line_end": node.line_end,
            "lines": f"{node.line_start}-{node.line_end}",
            "params": node.properties.get("params", []),
            "type_refs": node.properties.get("type_refs", []),
            "calls_out": [
                {"target": bridge.graph.get_node(e.target_id).name if bridge.graph.get_node(e.target_id) else e.target_id,
                 "type": e.edge_type,
                 "confidence": e.properties.get("confidence", ""),
                 "target_file": (bridge.graph.get_node(e.target_id).file_path if bridge.graph.get_node(e.target_id) else "")}
                for e in outgoing
            ],
            "called_by": [
                {"source": bridge.graph.get_node(e.source_id).name if bridge.graph.get_node(e.source_id) else e.source_id,
                 "type": e.edge_type,
                 "confidence": e.properties.get("confidence", ""),
                 "source_file": (bridge.graph.get_node(e.source_id).file_path if bridge.graph.get_node(e.source_id) else "")}
                for e in incoming
            ],
        })

    affected = set()
    for node in nodes:
        for name_dep in bridge.get_affected_files(file_path, node.name):
            affected.add(name_dep)

    return {
        "file_path": file_path,
        "entity_count": len(entities),
        "entities": entities,
        "affected_files": list(affected),
    }


def get_entity_signature(node_data: Dict) -> str:
    """Reconstruct a function/class signature from node properties.

    Returns e.g. "def process_change(change) -> List[GraphOperation]  L153-318"
    """
    name = node_data["name"]
    etype = node_data["type"]
    params = node_data.get("params", [])
    type_refs = node_data.get("type_refs", [])
    lines = node_data.get("lines", "")

    if etype == "function":
        param_str = ", ".join(params) if params else ""
        sig = f"def {name}({param_str})"
    elif etype == "class":
        sig = f"class {name}"
    elif etype == "import":
        sig = f"import {name}"
    else:
        sig = name

    if lines:
        sig += f"  L{lines}"
    return sig


def _format_affected_with_grouping(affected: List[str]) -> str:
    """Format affected files, collapsing directories with 3+ files.

    When affected files share a common directory prefix, collapse them:
      llm/providers/ (4 files), server.py, code_fixer.py
    """
    if not affected:
        return ""

    # Group by parent directory
    from collections import defaultdict
    dir_groups: Dict[str, List[str]] = defaultdict(list)
    for f in affected:
        parent = os.path.dirname(f)
        dir_groups[parent].append(f)

    parts = []
    shown_files = set()
    # Sort directories by number of files (largest groups first)
    for parent, files in sorted(dir_groups.items(), key=lambda x: -len(x[1])):
        if len(files) >= 3 and parent:
            # Collapse directory
            dir_display = parent.rstrip("/") + "/"
            parts.append(f"{dir_display} ({len(files)} files)")
            shown_files.update(files)
        else:
            for f in files:
                if f not in shown_files:
                    parts.append(os.path.basename(f))
                    shown_files.add(f)

    if len(parts) <= 5:
        return ", ".join(parts)
    return ", ".join(parts[:4]) + f" +{len(parts)-4} more"


def format_rich_context(context: Dict, max_chars: int = 1000) -> str:
    """Budget-aware multi-line context formatter with cross-file relationships.

    Produces output like:
    [StreamRAG] bridge.py: 8fn 2cls
    Key: class DeltaGraphBridge L15, def process_change L153, def _extract L420
    Called by: process_change <-- daemon.py:handle_process_change, on_file_change.py:handle_change
      _extract <-- process_change (same file)
    Deps: graph.py, extractor.py, models.py
    Affected: daemon.py, on_file_change.py, pre_read_context.py +1 more
    """
    file_path = context["file_path"]
    basename = os.path.basename(file_path)
    entities = context.get("entities", [])
    affected = context.get("affected_files", [])

    # Count by type
    type_counts: Dict[str, int] = {}
    for e in entities:
        t = e["type"]
        if t in ("function", "class"):
            type_counts[t] = type_counts.get(t, 0) + 1

    count_parts = []
    for t in ("function", "class"):
        c = type_counts.get(t, 0)
        if c > 0:
            abbrev = "fn" if t == "function" else "cls"
            count_parts.append(f"{c}{abbrev}")

    # Header line (10% of budget)
    header = f"[StreamRAG] {basename}: {' '.join(count_parts)}" if count_parts else f"[StreamRAG] {basename}"
    lines = [header]
    budget = max_chars - len(header) - 2  # reserve for newlines

    # Key entities (20% of budget): top functions/classes with line numbers
    key_budget = int(budget * 0.2)
    if key_budget > 20:
        # Score entities: classes first, then by cross-file caller count, then line number
        key_entities = []
        for e in entities:
            if e["type"] not in ("function", "class"):
                continue
            cross_caller_count = sum(
                1 for cb in e.get("called_by", [])
                if cb.get("source_file", "") and cb["source_file"] != file_path
            )
            # Classes get priority (sort key: type_priority desc, cross_callers desc, line asc)
            type_priority = 1 if e["type"] == "class" else 0
            key_entities.append((type_priority, cross_caller_count, e))

        key_entities.sort(key=lambda x: (-x[0], -x[1], x[2].get("line_start", 0)))

        if key_entities:
            key_parts = []
            chars_used = 5  # "Key: " prefix
            for _, _, e in key_entities[:5]:
                if e["type"] == "class":
                    part = f"class {e['name']} L{e.get('line_start', '?')}"
                else:
                    part = f"def {e['name']} L{e.get('line_start', '?')}"
                if chars_used + len(part) + 2 <= key_budget:
                    key_parts.append(part)
                    chars_used += len(part) + 2  # ", " separator

            if key_parts:
                key_line = f"Key: {', '.join(key_parts)}"
                lines.append(key_line)
                budget -= len(key_line) + 1

    # Cross-file callers (30% of budget)
    caller_budget = int(budget * 0.35)
    if caller_budget > 20:
        # Collect cross-file callers per entity, sorted by caller count
        entity_callers: List[tuple] = []  # (entity_name, [(source_basename, source_name), ...])
        for e in entities:
            if e["type"] not in ("function", "class"):
                continue
            cross_callers = []
            same_callers = []
            for cb in e.get("called_by", []):
                src_file = cb.get("source_file", "")
                src_name = cb.get("source", "")
                if not src_file or not src_name:
                    continue
                if src_file == file_path:
                    same_callers.append(src_name)
                else:
                    cross_callers.append((os.path.basename(src_file), src_name))
            if cross_callers or same_callers:
                entity_callers.append((e["name"], cross_callers, same_callers))

        # Sort by most cross-file callers first
        entity_callers.sort(key=lambda x: len(x[1]), reverse=True)

        if entity_callers:
            caller_lines = []
            chars_used = 0
            for ename, cross, same in entity_callers[:3]:
                parts_list = []
                for src_base, src_name in cross[:3]:
                    parts_list.append(f"{src_base}:{src_name}")
                if len(cross) > 3:
                    parts_list.append(f"+{len(cross)-3} more")
                for sname in same[:2]:
                    parts_list.append(f"{sname} (same file)")
                if parts_list:
                    line = f"  {ename} <-- {', '.join(parts_list)}"
                    if chars_used + len(line) + 1 <= caller_budget:
                        caller_lines.append(line)
                        chars_used += len(line) + 1

            if caller_lines:
                lines.append("Called by:")
                lines.extend(caller_lines)
                budget -= chars_used + len("Called by:") + 2

    # Dependencies (20% of budget): unique files called out to
    dep_budget = int(max_chars * 0.2)
    if dep_budget > 15 and budget > 15:
        dep_files = set()
        for e in entities:
            for co in e.get("calls_out", []):
                tf = co.get("target_file", "")
                if tf and tf != file_path:
                    dep_files.add(os.path.basename(tf))
        if dep_files:
            sorted_deps = sorted(dep_files)
            if len(sorted_deps) <= 5:
                dep_str = ", ".join(sorted_deps)
            else:
                dep_str = ", ".join(sorted_deps[:4]) + f" +{len(sorted_deps)-4} more"
            dep_line = f"Deps: {dep_str}"
            if len(dep_line) <= dep_budget and len(dep_line) <= budget:
                lines.append(dep_line)
                budget -= len(dep_line) + 1

    # Affected files with module path grouping (20% of budget)
    aff_budget = int(max_chars * 0.2)
    if aff_budget > 15 and budget > 15 and affected:
        aff_str = _format_affected_with_grouping(affected)
        aff_line = f"Affected: {aff_str}"
        if len(aff_line) <= aff_budget and len(aff_line) <= budget:
            lines.append(aff_line)

    return "\n".join(lines)


def format_graph_summary(bridge: DeltaGraphBridge) -> str:
    """Format a human-readable graph summary."""
    lines = [
        f"Code Graph: {bridge.graph.node_count} entities, {bridge.graph.edge_count} edges",
    ]

    files = set()
    type_counts: Dict[str, int] = {}
    for node in bridge.graph._nodes.values():
        files.add(node.file_path)
        type_counts[node.type] = type_counts.get(node.type, 0) + 1

    lines.append(f"Files: {len(files)}")
    for t, c in sorted(type_counts.items()):
        lines.append(f"  {t}: {c}")

    return "\n".join(lines)


def format_hub_context(bridge: DeltaGraphBridge, file_path: str, budget: int = 1000) -> str:
    """Format A -- compact cross-file relationships for hub files.

    Produces output like:
    [SR] bridge.py: 8fn 2cls | Hub: called from 6 files, affects 4
    Key: DeltaGraphBridge.process_change L153, _extract L420
    <- daemon.py:handle_change, on_file_change.py:handle_change
    -> graph.py, extractor.py, models.py
    """
    basename = os.path.basename(file_path)
    nodes = bridge.graph.get_nodes_by_file(file_path)

    # Count fn/cls from nodes
    fn_count = sum(1 for n in nodes if n.type == "function")
    cls_count = sum(1 for n in nodes if n.type == "class")

    # Count cross-file incoming edges (caller files) and outgoing edges (callee files)
    caller_files: set = set()
    callee_files: set = set()
    # Track incoming edge count per node for sorting key entities
    node_incoming_count: Dict[str, int] = {}

    for node in nodes:
        incoming = bridge.graph.get_incoming_edges(node.id)
        cross_incoming = 0
        for edge in incoming:
            src_node = bridge.graph.get_node(edge.source_id)
            if src_node and src_node.file_path != file_path:
                caller_files.add(os.path.basename(src_node.file_path))
                cross_incoming += 1
        node_incoming_count[node.id] = cross_incoming

        outgoing = bridge.graph.get_outgoing_edges(node.id)
        for edge in outgoing:
            tgt_node = bridge.graph.get_node(edge.target_id)
            if tgt_node and tgt_node.file_path != file_path:
                callee_files.add(os.path.basename(tgt_node.file_path))

    # Build count string
    count_parts = []
    if fn_count:
        count_parts.append(f"{fn_count}fn")
    if cls_count:
        count_parts.append(f"{cls_count}cls")
    counts_str = " ".join(count_parts) if count_parts else "0 entities"

    header = (
        f"[SR] {basename}: {counts_str} | Hub: called from "
        f"{len(caller_files)} files, affects {len(callee_files)}"
    )
    lines = [header]

    # Key entities: top 5 sorted by incoming edge count desc
    key_nodes = [n for n in nodes if n.type in ("function", "class")]
    key_nodes.sort(key=lambda n: -node_incoming_count.get(n.id, 0))

    if key_nodes:
        key_parts = []
        for n in key_nodes[:5]:
            key_parts.append(f"{n.name} L{n.line_start}")
        lines.append(f"Key: {', '.join(key_parts)}")

    # Cross-file callers (arrow-left prefix), max 5
    caller_entries: List[str] = []
    for node in sorted(nodes, key=lambda n: -node_incoming_count.get(n.id, 0)):
        incoming = bridge.graph.get_incoming_edges(node.id)
        for edge in incoming:
            src_node = bridge.graph.get_node(edge.source_id)
            if src_node and src_node.file_path != file_path:
                entry = f"{os.path.basename(src_node.file_path)}:{src_node.name}"
                if entry not in caller_entries:
                    caller_entries.append(entry)
            if len(caller_entries) >= 5:
                break
        if len(caller_entries) >= 5:
            break

    if caller_entries:
        lines.append(f"\u2190 {', '.join(caller_entries)}")

    # Dependencies (arrow-right prefix), max 5
    dep_list = sorted(callee_files)[:5]
    if dep_list:
        lines.append(f"\u2192 {', '.join(dep_list)}")

    result = "\n".join(lines)
    if len(result) > budget:
        # Truncate at last complete line within budget
        result = result[:budget].rsplit("\n", 1)[0]
    return result


def format_impact_context(
    bridge: DeltaGraphBridge, node_ids: List[str], budget: int = 800
) -> str:
    """Format B -- focused on blast radius for dependency/impact queries.

    Produces output like:
    [SR] Impact of processAudio:
    Direct callers (3): App.tsx:useRecording L45, pipeline.ts:runPipeline L120
    Affected files (5): state_machine.ts, voice_pipeline.ts, ...
    Risk: High -- 3 cross-file callers
    """
    sections: List[str] = []

    for node_id in node_ids[:3]:
        node = bridge.graph.get_node(node_id)
        if not node:
            continue

        incoming = bridge.graph.get_incoming_edges(node_id)

        # Direct callers with cross-file classification
        direct_callers: List[str] = []
        cross_file_count = 0
        affected_files: set = set()

        for edge in incoming:
            src_node = bridge.graph.get_node(edge.source_id)
            if not src_node:
                continue
            caller_str = f"{os.path.basename(src_node.file_path)}:{src_node.name} L{src_node.line_start}"
            direct_callers.append(caller_str)
            if src_node.file_path != node.file_path:
                cross_file_count += 1
                affected_files.add(os.path.basename(src_node.file_path))

        # Also count outgoing edges' files as affected
        outgoing = bridge.graph.get_outgoing_edges(node_id)
        for edge in outgoing:
            tgt_node = bridge.graph.get_node(edge.target_id)
            if tgt_node and tgt_node.file_path != node.file_path:
                affected_files.add(os.path.basename(tgt_node.file_path))

        # Risk assessment
        if cross_file_count >= 3:
            risk = f"High \u2014 {cross_file_count} cross-file callers"
        elif cross_file_count >= 1:
            risk = f"Medium \u2014 {cross_file_count} cross-file caller{'s' if cross_file_count > 1 else ''}"
        else:
            risk = "Low \u2014 0 cross-file callers"

        lines = [f"[SR] Impact of {node.name}:"]

        if direct_callers:
            callers_str = ", ".join(direct_callers[:5])
            if len(direct_callers) > 5:
                callers_str += f" +{len(direct_callers) - 5} more"
            lines.append(f"Direct callers ({len(direct_callers)}): {callers_str}")

        if affected_files:
            aff_list = sorted(affected_files)[:5]
            aff_str = ", ".join(aff_list)
            if len(affected_files) > 5:
                aff_str += f" +{len(affected_files) - 5} more"
            lines.append(f"Affected files ({len(affected_files)}): {aff_str}")

        lines.append(f"Risk: {risk}")
        sections.append("\n".join(lines))

    result = "\n\n".join(sections)
    if len(result) > budget:
        result = result[:budget].rsplit("\n", 1)[0]
    return result


def format_cluster_context(
    bridge: DeltaGraphBridge,
    clusters: List["Subsystem"],
    budget: int = 500,
) -> str:
    """Format C -- subsystem overview for architectural queries.

    Takes a list of Subsystem objects and formats their summaries
    respecting the budget.
    """
    parts: List[str] = []
    chars_used = 0

    for cluster in clusters:
        # Allocate remaining budget to each cluster
        remaining = budget - chars_used
        if remaining <= 20:
            break
        summary = cluster.format_summary(bridge.graph, max_chars=remaining)
        parts.append(summary)
        chars_used += len(summary) + 1  # +1 for newline separator

    result = "\n".join(parts)
    if len(result) > budget:
        result = result[:budget].rsplit("\n", 1)[0]
    return result
