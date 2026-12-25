"""What each dashboard tab shows. Pure functions from state to renderables."""

import time
from typing import Any, Dict, List, Sequence, Tuple

from rich import box
from rich.console import Group, RenderableType
from rich.panel import Panel
from rich.progress_bar import ProgressBar
from rich.table import Table
from rich.text import Text

from streamrag.tui.layout import PALETTE, group_slots

ACCENT, MUTED, WARN, GOOD = "#54aaff", "#7d8799", "#ffb347", "#6fdc8c"
TABS = ("Map", "Hotspots", "Risks", "Live")
KEYS = (("1-4", "tabs"), ("/", "who calls…"), ("space", "spin"), ("↑↓", "scroll"), ("q", "quit"))


def slot_color(slot: int) -> str:
    """Hex colour of a palette slot."""
    return "#%02x%02x%02x" % tuple(int(255 * c) for c in PALETTE[slot])


def header(project: str, status: Dict[str, Any], counts: Dict[str, int]) -> Text:
    """Project name, connection state and totals."""
    text = Text(no_wrap=True, overflow="ellipsis")
    text.append(" StreamRAG ", style=f"bold #0b1020 on {ACCENT}")
    text.append(f"  {project}  ", style="bold default")
    if not status:
        text.append("● connecting", style=WARN)
    elif status.get("indexing"):
        text.append(f"● indexing {status['indexed']}/{status['total']}", style=WARN)
    else:
        text.append("● live", style=GOOD)
    if counts:
        text.append(f"   {counts['files']:,} files   {counts['symbols']:,} symbols   "
                    f"{counts['links']:,} links", style=MUTED)
    return text


def tab_bar(active: int, searching: bool) -> Text:
    """Numbered tabs with the active one highlighted."""
    text = Text(" ")
    for i, name in enumerate(TABS):
        style = f"bold {ACCENT} underline" if i == active and not searching else MUTED
        text.append(f"{i + 1} {name}", style=style)
        text.append("    ")
    return text


def footer(typing: str = None) -> Text:
    """Key hints, or the search prompt while typing."""
    text = Text(" ", no_wrap=True)
    if typing is not None:
        return text.append("Who calls ", style="bold default").append(typing, style=ACCENT) \
                   .append("█", style=ACCENT).append("   enter to search, esc to cancel", style=MUTED)
    for key, label in KEYS:
        text.append(key, style="bold default").append(f" {label}   ", style=MUTED)
    return text


def _table(*columns: Tuple[str, Dict[str, Any]]) -> Table:
    table = Table(box=None, expand=True, padding=(0, 1), header_style=MUTED)
    for name, options in columns:
        table.add_column(name, no_wrap=True, overflow="ellipsis", **options)
    return table


def side_panel(summary: Dict[str, Any], rows: int) -> RenderableType:
    """Legend and most depended-on files, beside the map."""
    files = summary["files"]
    slots = group_slots(files)
    legend = Text()
    last = len(PALETTE) - 1
    for group, slot in list(slots.items())[:last]:
        legend.append("● ", style=slot_color(slot)).append(f"{group}\n")
    if len(slots) > last:
        legend.append("● ", style=slot_color(last)).append(f"{len(slots) - last} more\n")
    top = _table(("Most depended on", {"ratio": 1}), ("files", {"justify": "right", "width": 5}))
    for f in files[:max(1, rows - legend.plain.count("\n") - 3)]:
        top.add_row(Text(f["path"], style=slot_color(slots[f["group"]])), str(f["dependents"]))
    return Group(legend, top)


def hotspots(summary: Dict[str, Any], rows: int, offset: int) -> RenderableType:
    """Symbols by number of callers: what is risky to change."""
    table = _table(("Symbol", {"ratio": 3}), ("callers", {"justify": "right", "width": 7}),
                   ("in files", {"justify": "right", "width": 8}), ("", {"width": 22}),
                   ("Defined at", {"ratio": 3}))
    hubs = summary["hubs"]
    most = max((h["callers"] for h in hubs), default=1)
    for h in hubs[offset:offset + rows - 1]:
        table.add_row(Text(h["name"], style="bold default"), str(h["callers"]), str(h["files"]),
                      ProgressBar(total=most, completed=h["callers"], width=20,
                                  complete_style=ACCENT, finished_style=WARN, style="#232a3a"),
                      Text(f"{h['file']}:{h['line']}", style=MUTED))
    return table if hubs else Text("\n  No calls between functions found yet.", style=MUTED)


def risks(summary: Dict[str, Any], rows: int, offset: int) -> RenderableType:
    """Import cycles and code nothing refers to."""
    cycles = Text(no_wrap=True, overflow="ellipsis")
    for c in summary["cycles"][offset:offset + rows - 3]:
        cycles.append("↻ ", style=WARN).append(" → ".join(p.split("/")[-1] for p in c) + "\n")
    unused = _table(("", {"ratio": 1}), ("", {"ratio": 1}))
    unused.show_header = False
    for u in summary["unused"][offset:offset + rows - 3]:
        unused.add_row(u["name"], Text(f"{u['file']}:{u['line']}", style=MUTED))
    grid = Table.grid(expand=True, padding=(0, 1))
    grid.add_column(ratio=1)
    grid.add_column(ratio=1)
    none = Text("None found.", style=GOOD)
    grid.add_row(
        Panel(cycles if summary["cycles"] else none, title=Text("Circular dependencies", style="bold default"),
              border_style="#2b3447", box=box.ROUNDED, height=rows),
        Panel(unused if summary["unused"] else none, title=Text("No references found (check before deleting)", style="bold default"),
              border_style="#2b3447", box=box.ROUNDED, height=rows))
    return grid


def _ago(then: float) -> str:
    seconds = max(0, int(time.time() - then))
    return "now" if seconds < 2 else f"{seconds}s" if seconds < 60 else \
        f"{seconds // 60}m" if seconds < 3600 else f"{seconds // 3600}h"


def activity_line(event: Dict[str, Any]) -> Tuple[Text, Text, Text]:
    """One feed row: what happened, to what, and the outcome."""
    if event["kind"] == "query":
        return (Text(f"? {event['tool']}", style=ACCENT), Text(event["about"], style="bold default"),
                Text(f"{event['ms']:.1f} ms", style=GOOD))
    parts = [f"{sign}{event[key]}" for sign, key in (("+", "added"), ("−", "removed"), ("~", "changed"))
             if event[key]]
    return Text("✎ edit", style=WARN), Text(event["about"], style="bold default"), Text(" ".join(parts) + " symbols")


def live(activity: Sequence[Dict[str, Any]], rows: int, offset: int) -> RenderableType:
    """Questions agents ask and edits as they land, newest first."""
    if not activity:
        return Text("\n  Waiting. Questions from Claude Code or Codex and file edits show up here "
                    "as they happen.", style=MUTED)
    table = _table(("", {"width": 6, "justify": "right"}), ("Event", {"ratio": 2}),
                   ("About", {"ratio": 4}), ("Result", {"ratio": 2}))
    newest: List[Dict[str, Any]] = list(reversed(activity))
    for event in newest[offset:offset + rows - 1]:
        table.add_row(Text(_ago(event["time"]), style=MUTED), *activity_line(event))
    return table


def answer(text: str, rows: int, offset: int) -> RenderableType:
    """Scrollable tool output."""
    lines = text.splitlines()
    return Panel(Text("\n".join(lines[offset:offset + rows - 2]), no_wrap=True, overflow="ellipsis"),
                 border_style=ACCENT, box=box.ROUNDED, height=rows,
                 subtitle=f"{min(len(lines), offset + rows - 2)}/{len(lines)} lines, esc to close")
