"""Tests for the native parser msgpack protocol."""

import pytest
from streamrag.parsers.protocol import encode_request, decode_response, frame_message, unframe_message


def test_encode_parse_request():
    data = encode_request("parse", source=b"function foo() {}", file_path="test.ts")
    assert isinstance(data, bytes)


def test_decode_response():
    import msgpack
    response = {
        "ok": True,
        "entities": [{
            "entity_type": "function",
            "name": "foo",
            "line_start": 1,
            "line_end": 1,
            "signature_hash": "abc123def456",
            "structure_hash": "654fedcba321",
            "calls": [],
            "inherits": [],
            "type_refs": [],
            "decorators": [],
            "imports": [],
            "params": [],
        }]
    }
    raw = msgpack.packb(response, use_bin_type=True)
    result = decode_response(raw)
    assert result["ok"] is True
    assert len(result["entities"]) == 1
    assert result["entities"][0]["name"] == "foo"


def test_frame_round_trip():
    payload = b"hello world"
    framed = frame_message(payload)
    assert len(framed) == 4 + len(payload)
    unframed = unframe_message(framed)
    assert unframed == payload


def test_encode_ping():
    data = encode_request("ping")
    assert isinstance(data, bytes)


def test_unframe_too_short():
    with pytest.raises(ValueError, match="Frame too short"):
        unframe_message(b"\x00\x00")


def test_unframe_truncated():
    import struct
    # Frame header says 100 bytes but only 5 are provided
    data = struct.pack(">I", 100) + b"hello"
    with pytest.raises(ValueError, match="Frame truncated"):
        unframe_message(data)
