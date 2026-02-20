"""Terminal formatting for StreamRAG using Rich library.

Provides colorful, well-formatted output for all StreamRAG commands.
Falls back to plain text if Rich is unavailable.
"""
import os
import sys

# Try to import Rich components
try:
    from rich.console import Console
    from rich.table import Table
    from rich.tree import Tree
    from rich.panel import Panel
    from rich.text import Text
    RICH_AVAILABLE = True
except ImportError:
    RICH_AVAILABLE = False


# Color scheme (category-based)
COLORS = {
    "node": "cyan",           # Functions, classes, variables
    "edge": "yellow",         # Calls, imports, inherits
    "file": "green",          # File paths
    "stat": "bright_blue",    # Numbers, percentages
    "success": "bright_green",# Success indicators
    "warning": "bright_yellow", # Warnings
    "error": "bright_red",    # Errors
    "header": "bold magenta", # Section titles
    "metadata": "dim white",  # Line numbers, IDs
}


def get_console():
    """Get a Rich Console instance or fallback.

    Returns:
        Rich Console if available, otherwise a simple wrapper.
    """
    if RICH_AVAILABLE:
        # Check for color disable flags
        no_color = os.environ.get("NO_COLOR") or os.environ.get("STREAMRAG_NO_COLOR")
        force_terminal = None if no_color else True
        return Console(force_terminal=force_terminal)
    else:
        # Fallback: simple wrapper that just prints
        class SimplePrinter:
            """Fallback printer when rich is unavailable."""
            def print(self, *args, **kwargs):
                """Print using built-in print function."""
                print(*args)
        return SimplePrinter()


def should_use_color():
    """Determine if color output should be used.

    Returns:
        bool: True if colors should be used, False otherwise.
    """
    if not RICH_AVAILABLE:
        return False

    # Respect NO_COLOR environment variable
    if os.environ.get("NO_COLOR") or os.environ.get("STREAMRAG_NO_COLOR"):
        return False

    # Check if stdout is a TTY
    if not sys.stdout.isatty():
        return False

    return True


def format_stats(data):
    """Format resolution statistics as a Rich Table or plain text.

    Args:
        data: Dictionary with keys: total_attempted, external_skipped,
              resolved, resolution_rate, ambiguous, resolved_to_test,
              node_count, edge_count, file_count

    Returns:
        Rich Table if available, otherwise formatted string.
    """
    if RICH_AVAILABLE:
        return _format_stats_rich(data)
    else:
        return _format_stats_plain(data)


def _format_stats_rich(data):
    """Format stats as Rich Table.

    Args:
        data: Dictionary with resolution and graph statistics

    Returns:
        Rich Table with formatted statistics
    """
    from rich.table import Table

    table = Table(title="StreamRAG Graph Statistics",
                  title_style=COLORS["header"],
                  border_style=COLORS["metadata"])

    # Resolution stats section
    table.add_column("Resolution", style=COLORS["header"], no_wrap=True)
    table.add_column("Value", style=COLORS["stat"], justify="right")

    table.add_row("Total attempted", str(data.get("total_attempted", 0)))
    table.add_row("External skipped", str(data.get("external_skipped", 0)))
    table.add_row("Resolved", f"{data.get('resolved', 0)}/{data.get('total_attempted', 0)}")
    table.add_row("Resolution rate", data.get("resolution_rate", "0.0%"))
    table.add_row("Ambiguous", str(data.get("ambiguous", 0)))
    table.add_row("Resolved to test", str(data.get("resolved_to_test", 0)))

    table.add_section()

    # Graph stats section
    table.add_row("Graph nodes", str(data.get("node_count", 0)))
    table.add_row("Graph edges", str(data.get("edge_count", 0)))
    table.add_row("Files tracked", str(data.get("file_count", 0)))

    return table


def _format_stats_plain(data):
    """Format stats as plain text (fallback)."""
    lines = ["Resolution Statistics:"]
    lines.append(f"  Total attempted:    {data.get('total_attempted', 0)}")
    lines.append(f"  External skipped:   {data.get('external_skipped', 0)}")
    lines.append(f"  Resolved:           {data.get('resolved', 0)}/{data.get('total_attempted', 0)} ({data.get('resolution_rate', '0.0%')})")
    lines.append(f"  Ambiguous:          {data.get('ambiguous', 0)}")
    lines.append(f"  Resolved to test:   {data.get('resolved_to_test', 0)}")
    lines.append(f"")
    lines.append(f"  Graph: {data.get('node_count', 0)} nodes, {data.get('edge_count', 0)} edges")
    lines.append(f"  Files tracked:      {data.get('file_count', 0)}")
    return "\n".join(lines)


def format_entity(entity_data):
    """Format entity details as Rich Panel or plain text.

    Args:
        entity_data: Dictionary with keys: name, type, file, lines, id,
                    properties, outgoing (list), incoming (list)

    Returns:
        Rich Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE:
        return _format_entity_rich(entity_data)
    else:
        return _format_entity_plain(entity_data)


def _format_entity_rich(entity_data):
    """Format entity as Rich Panel."""
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text

    # Build entity info table
    info_table = Table(show_header=False, box=None, padding=(0, 1))
    info_table.add_column("Key", style=COLORS["metadata"])
    info_table.add_column("Value")

    info_table.add_row("Name:", Text(entity_data.get("name", ""), style=COLORS["node"]))
    info_table.add_row("Type:", Text(entity_data.get("type", ""), style=COLORS["stat"]))
    info_table.add_row("File:", Text(entity_data.get("file", ""), style=COLORS["file"]))
    info_table.add_row("Lines:", entity_data.get("lines", ""))
    info_table.add_row("ID:", Text(entity_data.get("id", ""), style=COLORS["metadata"]))

    # Add properties if present
    props = entity_data.get("properties", {})
    if props:
        for key, val in props.items():
            if val:
                info_table.add_row(f"{key}:", str(val))

    # Format outgoing edges
    outgoing = entity_data.get("outgoing", [])
    incoming = entity_data.get("incoming", [])

    lines = [info_table]

    if outgoing:
        lines.append(Text(f"\nOutgoing edges ({len(outgoing)}):", style=COLORS["header"]))
        for edge in outgoing:
            edge_text = Text()
            edge_text.append("  --", style=COLORS["metadata"])
            edge_text.append(edge.get("edge_type", ""), style=COLORS["edge"])
            edge_text.append("--> ", style=COLORS["metadata"])
            edge_text.append(edge.get("name", ""), style=COLORS["node"])
            if edge.get("file"):
                edge_text.append(f" ({edge['file']}:{edge.get('line_start', 0)})",
                               style=COLORS["file"])
            if edge.get("confidence"):
                edge_text.append(f" [{edge['confidence']}]", style=COLORS["metadata"])
            lines.append(edge_text)

    if incoming:
        lines.append(Text(f"\nIncoming edges ({len(incoming)}):", style=COLORS["header"]))
        for edge in incoming:
            edge_text = Text()
            edge_text.append("  <--", style=COLORS["metadata"])
            edge_text.append(edge.get("edge_type", ""), style=COLORS["edge"])
            edge_text.append("-- ", style=COLORS["metadata"])
            edge_text.append(edge.get("name", ""), style=COLORS["node"])
            if edge.get("file"):
                edge_text.append(f" ({edge['file']}:{edge.get('line_start', 0)})",
                               style=COLORS["file"])
            if edge.get("confidence"):
                edge_text.append(f" [{edge['confidence']}]", style=COLORS["metadata"])
            lines.append(edge_text)

    # Create panel with entity name as title
    from rich.console import Group
    content = Group(*lines)

    return Panel(
        content,
        title=f"Entity: {entity_data.get('name', 'Unknown')}",
        title_align="left",
        border_style=COLORS["node"],
    )


def _format_entity_plain(entity_data):
    """Format entity as plain text (fallback)."""
    lines = ["=" * 60]
    lines.append(f"Name:      {entity_data.get('name', '')}")
    lines.append(f"Type:      {entity_data.get('type', '')}")
    lines.append(f"File:      {entity_data.get('file', '')}")
    lines.append(f"Lines:     {entity_data.get('lines', '')}")
    lines.append(f"ID:        {entity_data.get('id', '')}")

    props = entity_data.get("properties", {})
    for key, val in props.items():
        if val:
            lines.append(f"  {key}: {val}")

    outgoing = entity_data.get("outgoing", [])
    if outgoing:
        lines.append(f"\nOutgoing edges ({len(outgoing)}):")
        for edge in outgoing:
            edge_str = f"  --{edge.get('edge_type', '')}--> {edge.get('name', '')}"
            if edge.get("file"):
                edge_str += f" ({edge['file']}:{edge.get('line_start', 0)})"
            if edge.get("confidence"):
                edge_str += f" [{edge['confidence']}]"
            lines.append(edge_str)

    incoming = entity_data.get("incoming", [])
    if incoming:
        lines.append(f"\nIncoming edges ({len(incoming)}):")
        for edge in incoming:
            edge_str = f"  <--{edge.get('edge_type', '')}-- {edge.get('name', '')}"
            if edge.get("file"):
                edge_str += f" ({edge['file']}:{edge.get('line_start', 0)})"
            if edge.get("confidence"):
                edge_str += f" [{edge['confidence']}]"
            lines.append(edge_str)

    return "\n".join(lines)


def format_callers(callers_data):
    """Format callers as Rich Tree or plain text.

    Args:
        callers_data: Dictionary with keys: entity (dict), callers (list)

    Returns:
        Rich Tree/Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE:
        return _format_callers_rich(callers_data)
    else:
        return _format_callers_plain(callers_data)


def _format_callers_rich(callers_data):
    """Format callers as Rich Tree."""
    from rich.tree import Tree
    from rich.text import Text

    entity = callers_data["entity"]
    callers = callers_data.get("callers", [])

    # Create root node
    root_text = Text()
    root_text.append(entity["name"], style=COLORS["node"])
    root_text.append(f" ({entity['file']}:{entity['line_start']})", style=COLORS["file"])

    tree = Tree(root_text, guide_style=COLORS["metadata"])

    if not callers:
        tree.add(Text("(no callers)", style=COLORS["metadata"]))
    else:
        for caller in callers:
            caller_text = Text()
            caller_text.append(caller.get("name", ""), style=COLORS["node"])
            caller_text.append(f" ({caller.get('file', '')}:{caller.get('line_start', 0)})",
                             style=COLORS["file"])
            caller_text.append(f" --{caller.get('edge_type', '')}-->", style=COLORS["edge"])
            if caller.get("confidence"):
                caller_text.append(f" [{caller['confidence']}]", style=COLORS["metadata"])
            tree.add(caller_text)

    return tree


def _format_callers_plain(callers_data):
    """Format callers as plain text (fallback)."""
    entity = callers_data["entity"]
    callers = callers_data.get("callers", [])

    lines = [f"\nCallers of {entity['name']} ({entity['file']}:{entity['line_start']}):"]

    if not callers:
        lines.append("  (none)")
    else:
        for caller in callers:
            edge_str = f"  <--{caller.get('edge_type', '')}-- {caller.get('name', '')}"
            edge_str += f" ({caller.get('file', '')}:{caller.get('line_start', 0)})"
            if caller.get("confidence"):
                edge_str += f" [{caller['confidence']}]"
            lines.append(edge_str)

    return "\n".join(lines)


def format_callees(callees_data):
    """Format callees as Rich Tree or plain text.

    Args:
        callees_data: Dictionary with keys: entity (dict), callees (list)

    Returns:
        Rich Tree/Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE:
        return _format_callees_rich(callees_data)
    else:
        return _format_callees_plain(callees_data)


def _format_callees_rich(callees_data):
    """Format callees as Rich Tree."""
    from rich.tree import Tree
    from rich.text import Text

    entity = callees_data["entity"]
    callees = callees_data.get("callees", [])

    # Create root node
    root_text = Text()
    root_text.append(entity["name"], style=COLORS["node"])
    root_text.append(f" ({entity['file']}:{entity['line_start']})", style=COLORS["file"])

    tree = Tree(root_text, guide_style=COLORS["metadata"])

    if not callees:
        tree.add(Text("(no callees)", style=COLORS["metadata"]))
    else:
        for callee in callees:
            callee_text = Text()
            callee_text.append(f"--{callee.get('edge_type', '')}-->", style=COLORS["edge"])
            callee_text.append(f" {callee.get('name', '')}", style=COLORS["node"])
            callee_text.append(f" ({callee.get('file', '')}:{callee.get('line_start', 0)})",
                             style=COLORS["file"])
            if callee.get("confidence"):
                callee_text.append(f" [{callee['confidence']}]", style=COLORS["metadata"])
            tree.add(callee_text)

    return tree


def _format_callees_plain(callees_data):
    """Format callees as plain text (fallback)."""
    entity = callees_data["entity"]
    callees = callees_data.get("callees", [])

    lines = [f"\nCallees of {entity['name']} ({entity['file']}:{entity['line_start']}):"]

    if not callees:
        lines.append("  (none)")
    else:
        for callee in callees:
            edge_str = f"  --{callee.get('edge_type', '')}--> {callee.get('name', '')}"
            edge_str += f" ({callee.get('file', '')}:{callee.get('line_start', 0)})"
            if callee.get("confidence"):
                edge_str += f" [{callee['confidence']}]"
            lines.append(edge_str)

    return "\n".join(lines)


def format_impact(impact_data):
    """Format impact analysis as Rich Panel or plain text.

    Args:
        impact_data: Dictionary with keys: file, entity (optional),
                    affected_files (list)

    Returns:
        Rich Panel if available, otherwise formatted string.
    """
    if RICH_AVAILABLE:
        return _format_impact_rich(impact_data)
    else:
        return _format_impact_plain(impact_data)


def _format_impact_rich(impact_data):
    """Format impact analysis as Rich Panel."""
    from rich.panel import Panel
    from rich.text import Text

    file_path = impact_data.get("file", "")
    entity = impact_data.get("entity", "")
    affected = impact_data.get("affected_files", [])

    title = Text()
    title.append("Impact of ", style=COLORS["header"])
    title.append(file_path, style=COLORS["file"])
    if entity:
        title.append(f":{entity}", style=COLORS["node"])

    if not affected:
        content = Text("(no affected files)", style=COLORS["metadata"])
    else:
        lines = []
        lines.append(Text(f"Affected files ({len(affected)}):", style=COLORS["header"]))
        for f in sorted(affected):
            file_text = Text()
            file_text.append("  • ", style=COLORS["metadata"])
            file_text.append(f, style=COLORS["file"])
            lines.append(file_text)

        from rich.console import Group
        content = Group(*lines)

    return Panel(content, title=title, title_align="left", border_style=COLORS["stat"])


def _format_impact_plain(impact_data):
    """Format impact analysis as plain text (fallback)."""
    file_path = impact_data.get("file", "")
    entity = impact_data.get("entity", "")
    affected = impact_data.get("affected_files", [])

    title = f"\nImpact of {file_path}"
    if entity:
        title += f":{entity}"
    title += ":"

    lines = [title]

    if not affected:
        lines.append("  (no affected files)")
    else:
        for f in sorted(affected):
            lines.append(f"  {f}")

    return "\n".join(lines)


def format_summary(summary_data):
    """Format architecture summary as Rich Panel or plain text.

    Args:
        summary_data: Dictionary with keys: node_count, edge_count,
                     file_count, type_counts, key_classes, entry_points,
                     core_utilities, hot_spots

    Returns:
        Rich Panel with tables if available, otherwise formatted string.
    """
    if RICH_AVAILABLE:
        return _format_summary_rich(summary_data)
    else:
        return _format_summary_plain(summary_data)


def _format_summary_rich(summary_data):
    """Format summary as Rich Panel with multiple tables."""
    from rich.panel import Panel
    from rich.table import Table
    from rich.text import Text
    from rich.console import Group

    # Overview stats
    overview = Table(show_header=False, box=None, padding=(0, 1))
    overview.add_column("Metric", style=COLORS["header"])
    overview.add_column("Value", style=COLORS["stat"], justify="right")

    overview.add_row("Entities", str(summary_data.get("node_count", 0)))
    overview.add_row("Edges", str(summary_data.get("edge_count", 0)))
    overview.add_row("Files", str(summary_data.get("file_count", 0)))

    # Type counts
    type_counts = summary_data.get("type_counts", {})
    for entity_type, count in sorted(type_counts.items()):
        overview.add_row(f"  {entity_type}", str(count))

    sections = [Text("Architecture Summary", style=COLORS["header"]), overview]

    # Key classes
    key_classes = summary_data.get("key_classes", [])
    if key_classes:
        sections.append(Text("\nKey Classes (by method count):", style=COLORS["header"]))
        for cls_name, count in key_classes[:10]:
            cls_text = Text()
            cls_text.append("  • ", style=COLORS["metadata"])
            cls_text.append(cls_name, style=COLORS["node"])
            cls_text.append(f": {count} methods", style=COLORS["stat"])
            sections.append(cls_text)

    # Entry points
    entry_points = summary_data.get("entry_points", [])
    if entry_points:
        sections.append(Text("\nEntry Points (cross-file fan-in):", style=COLORS["header"]))
        for name, count in entry_points[:10]:
            entry_text = Text()
            entry_text.append("  • ", style=COLORS["metadata"])
            entry_text.append(name, style=COLORS["node"])
            entry_text.append(f": {count} callers", style=COLORS["stat"])
            sections.append(entry_text)

    # Core utilities
    core_utils = summary_data.get("core_utilities", [])
    if core_utils:
        sections.append(Text("\nCore Utilities (cross-file fan-out):", style=COLORS["header"]))
        for name, count in core_utils[:10]:
            util_text = Text()
            util_text.append("  • ", style=COLORS["metadata"])
            util_text.append(name, style=COLORS["node"])
            util_text.append(f": {count} deps", style=COLORS["stat"])
            sections.append(util_text)

    # Hot spots
    hot_spots = summary_data.get("hot_spots", [])
    if hot_spots:
        sections.append(Text("\nHot Spots (cross-file edges):", style=COLORS["header"]))
        for file_path, count in hot_spots[:10]:
            import os
            hot_text = Text()
            hot_text.append("  • ", style=COLORS["metadata"])
            hot_text.append(os.path.basename(file_path), style=COLORS["file"])
            hot_text.append(f": {count} edges", style=COLORS["stat"])
            sections.append(hot_text)

    content = Group(*sections)

    return Panel(content, title="StreamRAG Architecture Summary",
                title_align="left", border_style=COLORS["header"])


def _format_summary_plain(summary_data):
    """Format summary as plain text (fallback)."""
    lines = ["\nArchitecture Summary"]
    lines.append("=" * 50)
    lines.append(f"Entities: {summary_data.get('node_count', 0)}  "
                f"Edges: {summary_data.get('edge_count', 0)}  "
                f"Files: {summary_data.get('file_count', 0)}")

    type_counts = summary_data.get("type_counts", {})
    for entity_type, count in sorted(type_counts.items()):
        lines.append(f"  {entity_type}: {count}")

    key_classes = summary_data.get("key_classes", [])
    if key_classes:
        lines.append("\nKey Classes (by method count, top 10):")
        for cls_name, count in key_classes[:10]:
            lines.append(f"  {cls_name}: {count} methods")

    entry_points = summary_data.get("entry_points", [])
    if entry_points:
        lines.append("\nEntry Points (highest cross-file fan-in, top 10):")
        for name, count in entry_points[:10]:
            lines.append(f"  {name}: {count} callers")

    core_utils = summary_data.get("core_utilities", [])
    if core_utils:
        lines.append("\nCore Utilities (highest cross-file fan-out, top 10):")
        for name, count in core_utils[:10]:
            lines.append(f"  {name}: {count} deps")

    hot_spots = summary_data.get("hot_spots", [])
    if hot_spots:
        lines.append("\nHot Spots (most cross-file edges, top 10):")
        import os
        for file_path, count in hot_spots[:10]:
            lines.append(f"  {os.path.basename(file_path)}: {count} cross-file edges")

    return "\n".join(lines)


def format_error(error_data):
    """Format error message as Rich Panel or plain text.

    Args:
        error_data: Dictionary with keys: message, details (optional),
                   command (optional)

    Returns:
        Rich Panel in red if available, otherwise formatted string.
    """
    if RICH_AVAILABLE:
        return _format_error_rich(error_data)
    else:
        return _format_error_plain(error_data)


def _format_error_rich(error_data):
    """Format error as Rich Panel with red border."""
    from rich.panel import Panel
    from rich.text import Text

    message = error_data.get("message", "Error")
    details = error_data.get("details", "")
    command = error_data.get("command", "")

    lines = []

    if details:
        lines.append(Text(details, style=COLORS["error"]))

    if command:
        lines.append(Text(f"\nCommand: {command}", style=COLORS["metadata"]))

    from rich.console import Group
    content = Group(*lines) if lines else Text(message, style=COLORS["error"])

    return Panel(
        content,
        title=f"Error: {message}",
        title_align="left",
        border_style=COLORS["error"],
    )


def _format_error_plain(error_data):
    """Format error as plain text (fallback)."""
    message = error_data.get("message", "Error")
    details = error_data.get("details", "")
    command = error_data.get("command", "")

    lines = [f"Error: {message}"]

    if details:
        lines.append(details)

    if command:
        lines.append(f"Command: {command}")

    return "\n".join(lines)
