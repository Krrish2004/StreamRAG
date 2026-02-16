"""Tests for NativeParserBridge parse result caching."""

import asyncio
import os
import struct
import tempfile

import msgpack
import pytest

from streamrag.parsers.bridge import MAX_CACHE_SIZE, NativeParserBridge
from streamrag.parsers.protocol import frame_message


@pytest.fixture
def sock_path():
    with tempfile.TemporaryDirectory() as d:
        yield os.path.join(d, "test.sock")


class ParseCounter:
    """Tracks how many parse requests the mock daemon receives."""
    def __init__(self):
        self.count = 0


@pytest.fixture
def parse_counter():
    return ParseCounter()


@pytest.fixture
def mock_server(sock_path, parse_counter):
    """Mock parser daemon that tracks parse request count."""
    async def handler(reader, writer):
        header = await reader.readexactly(4)
        length = struct.unpack(">I", header)[0]
        payload = await reader.readexactly(length)
        request = msgpack.unpackb(payload, raw=False)

        if request.get("action") == "parse":
            parse_counter.count += 1
            response = {
                "ok": True,
                "entities": [{
                    "entity_type": "function",
                    "name": "hello",
                    "line_start": 1,
                    "line_end": 3,
                    "signature_hash": f"hash_{parse_counter.count}",
                }],
            }
        else:
            response = {"ok": True}

        resp_bytes = msgpack.packb(response, use_bin_type=True)
        writer.write(struct.pack(">I", len(resp_bytes)) + resp_bytes)
        await writer.drain()
        writer.close()
        try:
            await writer.wait_closed()
        except Exception:
            pass

    async def start():
        server = await asyncio.start_unix_server(handler, path=sock_path)
        return server

    return start


@pytest.mark.asyncio
async def test_cache_hit_returns_same_result(mock_server, sock_path, parse_counter):
    """Parse same source twice — second call should return cached result, not hit daemon."""
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)
        source = b"def hello(): pass"

        result1 = await bridge.parse(source, "test.py")
        assert result1 is not None
        assert parse_counter.count == 1

        result2 = await bridge.parse(source, "test.py")
        assert result2 is not None
        assert result2 == result1
        assert parse_counter.count == 1  # No second daemon call
        assert bridge.cache_stats["hits"] == 1
        assert bridge.cache_stats["misses"] == 1
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_cache_miss_on_changed_source(mock_server, sock_path, parse_counter):
    """Modify source content — should re-parse."""
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)

        await bridge.parse(b"def hello(): pass", "test.py")
        assert parse_counter.count == 1

        await bridge.parse(b"def hello(): return 1", "test.py")
        assert parse_counter.count == 2
        assert bridge.cache_stats["hits"] == 0
        assert bridge.cache_stats["misses"] == 2
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_cache_miss_on_different_file_path(mock_server, sock_path, parse_counter):
    """Same source, different file path — should re-parse."""
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)
        source = b"def hello(): pass"

        await bridge.parse(source, "a.py")
        assert parse_counter.count == 1

        await bridge.parse(source, "b.py")
        assert parse_counter.count == 2
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_cache_stats_tracking(mock_server, sock_path, parse_counter):
    """Verify hit/miss/size counts are accurate."""
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)

        assert bridge.cache_stats == {"hits": 0, "misses": 0, "size": 0}

        await bridge.parse(b"def a(): pass", "a.py")
        assert bridge.cache_stats == {"hits": 0, "misses": 1, "size": 1}

        await bridge.parse(b"def a(): pass", "a.py")
        assert bridge.cache_stats == {"hits": 1, "misses": 1, "size": 1}

        await bridge.parse(b"def b(): pass", "b.py")
        assert bridge.cache_stats == {"hits": 1, "misses": 2, "size": 2}
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_cache_lru_eviction(mock_server, sock_path, parse_counter):
    """Add MAX_CACHE_SIZE+1 files, verify oldest is evicted."""
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)

        # Fill cache to max
        for i in range(MAX_CACHE_SIZE):
            await bridge.parse(f"def f{i}(): pass".encode(), f"file_{i}.py")
        assert bridge.cache_stats["size"] == MAX_CACHE_SIZE

        # Add one more — should evict file_0.py
        await bridge.parse(b"def overflow(): pass", "overflow.py")
        assert bridge.cache_stats["size"] == MAX_CACHE_SIZE
        assert "file_0.py" not in bridge._cache_hashes
        assert "overflow.py" in bridge._cache_hashes

        # file_0.py should now be a cache miss
        old_misses = bridge.cache_stats["misses"]
        await bridge.parse(b"def f0(): pass", "file_0.py")
        assert bridge.cache_stats["misses"] == old_misses + 1
    finally:
        server.close()
        await server.wait_closed()


@pytest.mark.asyncio
async def test_clear_cache(mock_server, sock_path, parse_counter):
    """Verify clear_cache works per-file and globally."""
    server = await mock_server()
    try:
        bridge = NativeParserBridge(sock_path)

        await bridge.parse(b"def a(): pass", "a.py")
        await bridge.parse(b"def b(): pass", "b.py")
        assert bridge.cache_stats["size"] == 2

        # Clear single file
        bridge.clear_cache("a.py")
        assert bridge.cache_stats["size"] == 1
        assert "a.py" not in bridge._cache_hashes
        assert "b.py" in bridge._cache_hashes

        # Clear all
        bridge.clear_cache()
        assert bridge.cache_stats["size"] == 0
        assert len(bridge._cache_hashes) == 0
    finally:
        server.close()
        await server.wait_closed()
