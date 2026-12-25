"""Interactive dashboard: a view onto the daemon, holding no graph itself."""

import math
import os
import select
import sys
import termios
import threading
import time
import tty
from typing import Any, Dict, Optional, Tuple

from rich.console import Console
from rich.layout import Layout
from rich.live import Live
from rich.text import Text

from streamrag.daemon_client import ensure_daemon, send_request
from streamrag.tui import views
from streamrag.tui.layout import positions, spin
from streamrag.tui.picture import image_size, to_text
from streamrag.tui.scene import find_sculta, render

FRAMES_PER_TURN = 72
REFRESH_SECONDS = 1.0
SPIN_SECONDS = 0.12
SIDE_COLUMNS = 44
CHROME_LINES = 4  # Header, tabs, spacer, footer


class MapPainter(threading.Thread):
    """Renders the spinning map off the UI thread, each angle only once."""

    def __init__(self) -> None:
        super().__init__(daemon=True)
        self.area: Tuple[int, int] = (0, 0)
        self.spinning = True
        self.visible = True
        self.picture: Optional[Text] = None
        self._scene: Optional[Tuple[int, Dict[str, Any], list]] = None

    def show(self, revision: int, summary: Dict[str, Any]) -> None:
        """Use a new version of the graph."""
        points = positions(summary["files"], summary["links"])
        self._scene = (revision, summary, points)

    def run(self) -> None:
        frame, drawn, cache = 0, None, {}
        while True:
            time.sleep(SPIN_SECONDS)
            scene, area = self._scene, self.area
            if scene is None or min(area) < 8 or not self.visible:
                continue
            if (scene[0], area) != drawn:
                drawn, cache = (scene[0], area), {}
            elif not self.spinning and frame in cache:
                continue
            if self.spinning:
                frame = (frame + 1) % FRAMES_PER_TURN
            if frame not in cache:
                _, summary, points = scene
                image = render(summary["files"], summary["links"],
                               spin(points, 2 * math.pi * frame / FRAMES_PER_TURN), image_size(*area))
                cache[frame] = to_text(image, *area)
            self.picture = cache[frame]


class Dashboard:
    """Screen state and key handling."""

    def __init__(self, project_path: str, console: Console) -> None:
        self.project_path = project_path
        self.console = console
        self.tab = 0
        self.offset = 0
        self.typing: Optional[str] = None
        self.answer: Optional[str] = None
        self.status: Dict[str, Any] = {}
        self.summary: Optional[Dict[str, Any]] = None
        self.activity: list = []
        self.painter = MapPainter()
        self.painter.start()
        self._stop = threading.Event()

    # -- data ---------------------------------------------------------------

    def poll(self) -> None:
        """Keep state fresh until stopped. Runs on its own thread."""
        revision = None
        while not self._stop.is_set():
            reply = send_request(self.project_path, {"cmd": "dashboard", "revision": revision},
                                 timeout=20.0)
            if reply is None or "status" not in reply:
                self.status, revision = {}, None
                ensure_daemon(self.project_path)
            else:
                self.status, self.activity = reply["status"], reply["activity"]
                if "summary" in reply:
                    revision, self.summary = self.status["revision"], reply["summary"]
                    self.painter.show(revision, self.summary)
            self._stop.wait(REFRESH_SECONDS)

    def search(self, name: str) -> None:
        """Ask the same question an agent would."""
        if not name.strip():
            return
        reply = send_request(self.project_path, {
            "cmd": "call_tool", "tool": "get_callers", "source": "dashboard",
            "arguments": {"name": name.strip()}}, timeout=20.0)
        self.answer = (reply or {}).get("result") or "The StreamRAG daemon did not answer."
        self.offset = 0

    # -- keys ---------------------------------------------------------------

    def press(self, key: str) -> bool:
        """Handle a key. Returns False to quit."""
        if self.typing is not None:
            return self._type(key)
        if key in ("q", "\x03"):
            return False
        if key in "1234" and len(key) == 1:
            self.tab, self.answer, self.offset = int(key) - 1, None, 0
        elif key == "\t":
            self.tab, self.answer, self.offset = (self.tab + 1) % len(views.TABS), None, 0
        elif key == "/":
            self.typing = ""
        elif key == " ":
            self.painter.spinning = not self.painter.spinning
        elif key in ("\x1b[B", "j"):
            self.offset += 1
        elif key in ("\x1b[A", "k"):
            self.offset = max(0, self.offset - 1)
        elif key == "\x1b":
            self.answer = None
        return True

    def _type(self, key: str) -> bool:
        if key == "\x03":
            return False
        if key in ("\r", "\n"):
            name, self.typing = self.typing, None
            self.search(name)
        elif key == "\x1b":
            self.typing = None
        elif key in ("\x7f", "\b"):
            self.typing = self.typing[:-1]
        elif key.isprintable():
            self.typing += key
        return True

    # -- drawing ------------------------------------------------------------

    def _body(self, columns: int, rows: int) -> Any:
        if self.answer is not None:
            self.offset = min(self.offset, max(0, len(self.answer.splitlines()) - rows + 2))
            return views.answer(self.answer, rows, self.offset)
        if self.tab == 3:
            self.offset = min(self.offset, max(0, len(self.activity) - 1))
            return views.live(self.activity, rows, self.offset)
        if self.summary is None:
            return Text("\n  Reading the project…", style=views.MUTED)
        if not self.summary["files"]:
            return Text("\n  No linked source files here yet.", style=views.MUTED)
        if self.tab == 0:
            return self._map(columns, rows)
        longest = len(self.summary["hubs"]) if self.tab == 1 else \
            max(len(self.summary["cycles"]), len(self.summary["unused"]))
        self.offset = min(self.offset, max(0, longest - 1))
        return (views.hotspots if self.tab == 1 else views.risks)(self.summary, rows, self.offset)

    def _map(self, columns: int, rows: int) -> Any:
        side = min(SIDE_COLUMNS, columns // 2)
        self.painter.area = (columns - side, rows)
        body = Layout()
        body.split_row(
            Layout(self.painter.picture or Text("\n  Drawing the map…", style=views.MUTED)),
            Layout(views.side_panel(self.summary, rows), size=side))
        return body

    def screen(self) -> Layout:
        """The whole screen for the current terminal size."""
        columns, lines = self.console.size
        self.painter.visible = self.tab == 0 and self.answer is None
        root = Layout()
        project = os.path.basename(self.project_path)
        root.split_column(
            Layout(views.header(project, self.status, (self.summary or {}).get("counts", {})), size=1),
            Layout(views.tab_bar(self.tab, self.answer is not None), size=2),
            Layout(self._body(columns, max(4, lines - CHROME_LINES))),
            Layout(views.footer(self.typing), size=1))
        return root

    def run(self) -> None:
        """Take over the terminal until the user quits."""
        threading.Thread(target=self.poll, daemon=True).start()
        fd = sys.stdin.fileno()
        saved = termios.tcgetattr(fd)
        try:
            tty.setcbreak(fd)
            with Live(self.screen(), console=self.console, screen=True, auto_refresh=False) as live:
                while True:
                    ready, _, _ = select.select([fd], [], [], SPIN_SECONDS)
                    if ready and not all(map(self.press, split_keys(os.read(fd, 1024)))):
                        return
                    live.update(self.screen(), refresh=True)
        except KeyboardInterrupt:
            pass
        finally:
            self._stop.set()
            termios.tcsetattr(fd, termios.TCSADRAIN, saved)


def split_keys(data: bytes) -> list:
    """Separate a burst of input into keys, keeping arrow sequences whole."""
    text, keys = data.decode("utf-8", "ignore"), []
    while text:
        size = 3 if text.startswith("\x1b[") and len(text) >= 3 else 1
        keys.append(text[:size])
        text = text[size:]
    return keys


def run(project_path: str) -> int:
    """Open the dashboard, or explain why it cannot be opened."""
    console = Console()
    if not (sys.stdin.isatty() and sys.stdout.isatty()):
        console.print("The dashboard needs a terminal. For a text summary run: streamrag status",
                      markup=False)
        return 2
    Dashboard(os.path.abspath(project_path), console).run()
    if find_sculta() is None:
        console.print("Tip: install Sculta for smoother 3D (npm i -g sculta-3d).", style=views.MUTED)
    return 0
