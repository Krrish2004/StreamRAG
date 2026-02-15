"""Tests for NativeParserBridge socket client."""

import asyncio
import os
import tempfile
import msgpack
import struct
import pytest
from streamrag.parsers.bridge import NativeParserBridge
from streamrag.parsers.protocol import frame_message


@pytest.fixture
def sock_path():
    with tempfile.TemporaryDirectory() as d:
        yield os.path.join(d, "test.sock")


@pytest.fixture
def mock_server(sock_path):
    """A mock parser daemon that echoes back a fixed response."""
    async def handler(reader, writer):
        # Read length prefix
        header = await reader.readexactly(4)
        length = struct.unpack(">I", header)[0]
        payload = await reader.readexactly(length)
        request = msgpack.unpackb(payload, raw=False)

        if request.get("action") == "ping":
            response = {"ok": True, "language": "test"}
        elif request.get("action") == "parse":
            response = {
                "ok": True,
                "entities": [{
                    "entity_type": "function",
                    "name": "hello",
                    "line_start": 1,
                    "line_end": 3,
                    "signature_hash": "abc123",
                    "structure_hash": "def456",
                    "calls": ["world"],
                    "inherits": [],
                    "type_refs": [],
                    "decorators": [],
                    "imports": [],
                    "params": ["name"],
                }]
            }
        else:
            response = {"ok": False, "error": "unknown action"}

        resp_bytes = msgpack.packb(response, use_bin_type=True)
        writer.write(struct.pack(">I", len(resp_bytes)) + resp_bytes)
        await writer.drain()
        writer.close()

    async def start():
        server = await asyncio.start_unix_server(handler, path=sock_path)
        return server

    return start


@pytest.mark.asyncio
async def test_ping(sock_path, mock_server):
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)
        result = await bridge.ping()
        assert result is True
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_parse(sock_path, mock_server):
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)
        entities = await bridge.parse(b"function hello(name) {}", "test.ts")
        assert len(entities) == 1
        assert entities[0]["name"] == "hello"
        assert entities[0]["calls"] == ["world"]
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_connection_failure():
    bridge = NativeParserBridge("/nonexistent/path.sock")
    result = await bridge.ping()
    assert result is False


@pytest.mark.asyncio
async def test_parse_returns_none_on_failure():
    bridge = NativeParserBridge("/nonexistent/path.sock")
    entities = await bridge.parse(b"code", "test.ts")
    assert entities is None
