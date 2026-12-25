"""Draw images with quadrant characters: 2x2 pixels per terminal cell."""

from typing import List, Optional, Tuple

from rich.style import Style
from rich.text import Text

from streamrag.tui.png import Image, Pixel

# Indexed by which quarters are filled: 1 top left, 2 top right, 4 bottom left, 8 bottom right
QUARTERS = " \u2598\u259d\u2580\u2596\u258c\u259e\u259b\u2597\u259a\u2590\u259c\u2584\u2599\u259f\u2588"
ZOOM = 1.2  # The corners of the square picture are empty; crop them


def image_size(columns: int, lines: int) -> int:
    """Side of the square image for an area of the terminal.

    A cell is about twice as tall as wide, so quarters are not square: each
    covers one image pixel across and two down.
    """
    return max(64, int(min(columns * 2, lines * 4) * ZOOM))


def _mean(pixels: List[Pixel]) -> Tuple[int, int, int]:
    return tuple(sum(channel) // len(pixels) for channel in zip(*pixels))


def _pair(upper: Pixel, lower: Pixel) -> Pixel:
    solid = [p for p in (upper, lower) if p is not None]
    return _mean(solid) if solid else None


def _hex(pixel: Tuple[int, int, int]) -> str:
    return "#%02x%02x%02x" % pixel


def _cell(quarters: List[Pixel]) -> Tuple[str, Optional[Style]]:
    """Best character and colours for four pixels."""
    solid = [p for p in quarters if p is not None]
    if not solid:
        return " ", None
    if len(solid) < 4:
        mask = sum(1 << i for i, p in enumerate(quarters) if p is not None)
        return QUARTERS[mask], Style(color=_hex(_mean(solid)))
    light = [sum(p) for p in solid]
    middle = (max(light) + min(light)) / 2
    bright = [p for p, value in zip(solid, light) if value > middle]
    if not bright or len(bright) == 4 or max(light) - min(light) < 24:
        return "\u2588", Style(color=_hex(_mean(solid)))
    mask = sum(1 << i for i, value in enumerate(light) if value > middle)
    dark = [p for p, value in zip(solid, light) if value <= middle]
    return QUARTERS[mask], Style(color=_hex(_mean(bright)), bgcolor=_hex(_mean(dark)))


def to_text(image: Image, columns: int, lines: int) -> Text:
    """The image centred in an area of the terminal."""
    rows, side = image.rows, image.width
    left, top = (side - columns * 2) // 2, (side - lines * 4) // 2

    def at(x: int, y: int) -> Pixel:
        return rows[y][x] if 0 <= x < side and 0 <= y < side else None

    text = Text(no_wrap=True, end="")
    for line in range(lines):
        y = top + 4 * line
        for column in range(columns):
            x = left + 2 * column
            text.append(*_cell([_pair(at(x + dx, y + dy), at(x + dx, y + dy + 1))
                                for dy in (0, 2) for dx in (0, 1)]))
        if line < lines - 1:
            text.append("\n")
    return text
