"""Minimal PNG reader for the 8-bit RGB images Sculta writes."""

import struct
import zlib
from typing import List, NamedTuple, Optional, Tuple

Pixel = Optional[Tuple[int, int, int]]  # None is transparent


class Image(NamedTuple):
    """Rows of pixels, top to bottom."""

    width: int
    height: int
    rows: List[List[Pixel]]


def _unfilter(kind: int, line: bytearray, above: bytes, step: int) -> bytearray:
    if kind == 0:
        return line
    if kind == 2:
        return bytearray((a + b) & 255 for a, b in zip(line, above))
    for i in range(len(line)):
        left = line[i - step] if i >= step else 0
        up, corner = above[i], above[i - step] if i >= step else 0
        if kind == 1:
            guess = left
        elif kind == 3:
            guess = (left + up) >> 1
        else:
            base = left + up - corner
            dl, du, dc = abs(base - left), abs(base - up), abs(base - corner)
            guess = left if dl <= du and dl <= dc else up if du <= dc else corner
        line[i] = (line[i] + guess) & 255
    return line


def decode(data: bytes) -> Image:
    """Decode a non-interlaced 8-bit RGB PNG. Raises ValueError otherwise."""
    if data[:8] != b"\x89PNG\r\n\x1a\n":
        raise ValueError("not a PNG file")
    at, packed, width, height = 8, b"", 0, 0
    while at + 8 <= len(data):
        length, kind = struct.unpack(">I4s", data[at:at + 8])
        body = data[at + 8:at + 8 + length]
        if kind == b"IHDR":
            width, height, depth, color, _, _, interlace = struct.unpack(">IIBBBBB", body)
            if (depth, color, interlace) != (8, 2, 0):
                raise ValueError("only 8-bit RGB PNG is supported")
        elif kind == b"IDAT":
            packed += body
        at += 12 + length
    raw, stride = zlib.decompress(packed), width * 3
    above, rows = bytes(stride), []
    for y in range(height):
        start = y * (stride + 1)
        above = _unfilter(raw[start], bytearray(raw[start + 1:start + 1 + stride]), above, 3)
        rows.append([(above[x], above[x + 1], above[x + 2]) for x in range(0, stride, 3)])
    return Image(width, height, rows)
