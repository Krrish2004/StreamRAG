"""Msgpack protocol for native parser daemons.

Frame format: [4 bytes: payload length (big-endian uint32)] [payload: msgpack bytes]

Request:  {"action": str, "source": bytes, "file_path": str}
Response: {"ok": bool, "entities": list, "error": str|None}
"""

import struct
from typing import Any, Dict


def encode_request(action: str, *, source: bytes = b"", file_path: str = "") -> bytes:
    """Encode a request as msgpack bytes."""
    import msgpack  # Here, because edit hooks run without it and never parse
    req = {"action": action, "source": source, "file_path": file_path}
    return msgpack.packb(req, use_bin_type=True)


def decode_response(data: bytes) -> Dict[str, Any]:
    """Decode a msgpack response."""
    import msgpack
    return msgpack.unpackb(data, raw=False)


def frame_message(payload: bytes) -> bytes:
    """Wrap payload in a length-prefixed frame."""
    return struct.pack(">I", len(payload)) + payload


def unframe_message(data: bytes) -> bytes:
    """Extract payload from a length-prefixed frame."""
    if len(data) < 4:
        raise ValueError("Frame too short")
    length = struct.unpack(">I", data[:4])[0]
    if len(data) < 4 + length:
        raise ValueError(f"Frame truncated: expected {length} bytes, got {len(data) - 4}")
    if len(data) > 4 + length:
        raise ValueError(f"Frame has {len(data) - 4 - length} trailing bytes")
    return data[4:4 + length]
