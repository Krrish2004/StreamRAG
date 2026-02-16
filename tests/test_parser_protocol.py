"""Tests for the native parser msgpack protocol."""

import pytest
from streamrag.parsers.protocol import encode_request, decode_response, frame_message, unframe_message


def test_encode_parse_request():
    import msgpack
    data = encode_request("parse", source=b"function foo() {}", file_path="test.ts")
    assert isinstance(data, bytes)
    decoded = msgpack.unpackb(data, raw=False)
    assert decoded["action"] == "parse"
    assert decoded["source"] == b"function foo() {}"
    assert decoded["file_path"] == "test.ts"


def test_decode_response_round_trip():
    """Test encode_request -> frame -> unframe -> decode_response round-trip."""
    raw = encode_request("parse", source=b"class Foo {}", file_path="test.ts")
    framed = frame_message(raw)
    unframed = unframe_message(framed)
    decoded = decode_response(unframed)
    assert decoded["action"] == "parse"
    assert decoded["source"] == b"class Foo {}"
    assert decoded["file_path"] == "test.ts"


def test_frame_round_trip():
    payload = b"hello world"
    framed = frame_message(payload)
    assert len(framed) == 4 + len(payload)
    unframed = unframe_message(framed)
    assert unframed == payload


def test_encode_ping():
    import msgpack
    data = encode_request("ping")
    assert isinstance(data, bytes)
    decoded = msgpack.unpackb(data, raw=False)
    assert decoded["action"] == "ping"


def test_unframe_too_short():
    with pytest.raises(ValueError, match="Frame too short"):
        unframe_message(b"\x00\x00")


def test_unframe_truncated():
    import struct
    # Frame header says 100 bytes but only 5 are provided
    data = struct.pack(">I", 100) + b"hello"
    with pytest.raises(ValueError, match="Frame truncated"):
        unframe_message(data)
