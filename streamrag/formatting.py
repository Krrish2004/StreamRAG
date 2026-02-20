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
            def print(self, *args, **kwargs):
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
    """Format stats as Rich Table."""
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
