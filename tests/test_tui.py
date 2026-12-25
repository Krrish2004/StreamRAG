"""Dashboard: data, drawing, keys, and the daemon feed behind it."""

import io

import pytest

pytest.importorskip("rich")
from rich.console import Console

from streamrag.bridge import DeltaGraphBridge
from streamrag.models import CodeChange
from streamrag.tui import app, scene, views
from streamrag.tui.data import summarize
from streamrag.tui.layout import positions, spin
from streamrag.tui.picture import image_size, to_text

FILES = {
    "core.py": "def base():\n    pass\n\ndef lonely():\n    pass\n",
    "one.py": "from core import base\nimport two\n\ndef a():\n    base()\n    two.b()\n",
    "two.py": "from core import base\nimport one\n\ndef b():\n    base()\n    one.a()\n",
}


@pytest.fixture
def summary():
    bridge = DeltaGraphBridge()
    for path, source in FILES.items():
        bridge.process_change(CodeChange(path, "", source))
    bridge.resolve_all_edges()
    return summarize(bridge.graph, "/work/demo")


def shown(renderable, width=120):
    console = Console(file=io.StringIO(), width=width, height=30)
    console.print(renderable)
    return console.file.getvalue()


@pytest.fixture
def dashboard(monkeypatch, summary):
    monkeypatch.setattr(app.MapPainter, "start", lambda self: None)
    d = app.Dashboard("/work/demo", Console(file=io.StringIO(), width=100, height=30))
    d.summary, d.status = summary, {"indexing": False}
    return d


def test_summary_names_hubs_cycles_and_unused(summary):
    assert summary["files"][0]["path"] == "core.py"
    assert summary["files"][0]["dependents"] == 2
    assert summary["hubs"][0]["name"] == "base"
    assert summary["hubs"][0]["callers"] == 2
    assert any("one.py" in c and "two.py" in c for c in summary["cycles"])
    assert "lonely" in [u["name"] for u in summary["unused"]]


@pytest.mark.parametrize("binary", [None, scene.find_sculta()])
def test_map_draws_with_and_without_sculta(monkeypatch, summary, binary):
    monkeypatch.setattr(scene, "find_sculta", lambda: binary)
    points = spin(positions(summary["files"], summary["links"]), 1.0)
    picture = to_text(scene.render(summary["files"], summary["links"], points, image_size(40, 16)), 40, 16)
    lines = picture.plain.split("\n")
    assert len(lines) == 16 and {len(line) for line in lines} == {40}
    assert picture.plain.strip()


def test_layout_is_stable(summary):
    first = positions(summary["files"], summary["links"])
    assert first == positions(summary["files"], summary["links"])


def test_keys_move_between_tabs_and_quit(dashboard):
    assert dashboard.press("3") and dashboard.tab == 2
    assert "Circular" in shown(dashboard.screen())
    dashboard.press("\t")
    assert dashboard.tab == 3
    assert dashboard.press("q") is False


def test_search_asks_the_daemon(dashboard, monkeypatch):
    asked = []
    monkeypatch.setattr(app, "send_request", lambda path, request, timeout: asked.append(request) or
                        {"result": "base <- 2 callers"})
    for key in app.split_keys(b"/base\r"):
        dashboard.press(key)
    assert asked[0]["arguments"] == {"name": "base"}
    assert "base <- 2 callers" in shown(dashboard.screen())
    dashboard.press("\x1b")
    assert dashboard.answer is None


def test_typing_q_does_not_quit(dashboard):
    assert all(dashboard.press(k) for k in "/quit")
    assert dashboard.typing == "quit"


def test_arrow_keys_stay_whole():
    assert app.split_keys(b"\x1b[Ax\x1b") == ["\x1b[A", "x", "\x1b"]


@pytest.mark.parametrize("size", [(20, 6), (60, 12), (220, 70)])
def test_any_terminal_size(summary, dashboard, size):
    dashboard.console = Console(file=io.StringIO(), width=size[0], height=size[1])
    for tab in "1234":
        dashboard.press(tab)
        dashboard.console.print(dashboard.screen())


def test_markup_in_code_is_shown_literally():
    assert "[bold]x[/nope]" in shown(views.answer("[bold]x[/nope]", 10, 0))


def test_needs_a_terminal(capsys):
    assert app.run(".") == 2
