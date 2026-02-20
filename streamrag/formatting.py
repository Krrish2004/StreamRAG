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
