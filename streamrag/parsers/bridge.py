"""Socket client for native parser daemons."""

import asyncio
import hashlib
import logging
import struct
from collections import OrderedDict
from typing import Any, Dict, List, Optional

from streamrag.parsers.protocol import decode_response, encode_request, frame_message

logger = logging.getLogger(__name__)

MAX_RESPONSE_SIZE = 64 * 1024 * 1024  # 64 MB
MAX_CACHE_SIZE = 500  # Max files to cache parse results for


class NativeParserBridge:
    """Connect to a parser daemon via Unix domain socket."""

    def __init__(self, socket_path: str, timeout: float = 5.0) -> None:
        """Initialize parser bridge with socket path and caching.

        Args:
            socket_path: Path to Unix domain socket
            timeout: Socket operation timeout in seconds (default 5.0)
        """
        self._socket_path = socket_path
        self._timeout = timeout
        # Parse result cache: file_path -> entities (LRU ordered)
        self._cache: OrderedDict[str, List[Dict[str, Any]]] = OrderedDict()
        # Content hash cache: file_path -> sha256 hash
        self._cache_hashes: Dict[str, str] = {}
        self._cache_hits: int = 0
        self._cache_misses: int = 0

    @property
    def cache_stats(self) -> Dict[str, int]:
        """Return cache hit/miss/size statistics."""
        return {
            "hits": self._cache_hits,
            "misses": self._cache_misses,
            "size": len(self._cache),
        }

    def clear_cache(self, file_path: Optional[str] = None) -> None:
        """Clear cache for a specific file or all files."""
        if file_path is not None:
            self._cache.pop(file_path, None)
            self._cache_hashes.pop(file_path, None)
        else:
            self._cache.clear()
            self._cache_hashes.clear()

    async def ping(self) -> bool:
        """Check if daemon is alive."""
        try:
            resp = await self._send_request("ping")
            return resp is not None and resp.get("ok", False)
        except Exception as exc:
            logger.debug("Bridge ping failed for %s: %s", self._socket_path, exc)
            return False

    async def parse(self, source: bytes, file_path: str) -> Optional[List[Dict[str, Any]]]:
        """Send source to daemon, return entities or None on failure.

        Results are cached by SHA256(source + file_path). Cache hits skip
        the daemon call entirely.
        """
        content_hash = hashlib.sha256(source + file_path.encode()).hexdigest()[:16]
        if self._cache_hashes.get(file_path) == content_hash:
            self._cache_hits += 1
            # Move to end for LRU ordering
            self._cache.move_to_end(file_path)
            return self._cache[file_path]

        self._cache_misses += 1
        try:
            resp = await self._send_request("parse", source=source, file_path=file_path)
            if resp and resp.get("ok"):
                entities = resp.get("entities", [])
                # LRU eviction before inserting
                while len(self._cache) >= MAX_CACHE_SIZE:
                    evicted_path, _ = self._cache.popitem(last=False)
                    self._cache_hashes.pop(evicted_path, None)
                self._cache[file_path] = entities
                self._cache_hashes[file_path] = content_hash
                return entities
            return None
        except Exception as exc:
            logger.debug("Bridge parse failed for %s: %s", self._socket_path, exc)
            return None

    async def shutdown(self) -> bool:
        """Request daemon shutdown."""
        try:
            resp = await self._send_request("shutdown")
            return resp is not None and resp.get("ok", False)
        except Exception as exc:
            logger.debug("Shutdown request failed for %s: %s", self._socket_path, exc)
            return False

    async def _send_request(self, action: str, **kwargs) -> Optional[Dict[str, Any]]:
        """Send a framed msgpack request and read framed response."""
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(self._socket_path),
            timeout=self._timeout,
        )
        try:
            payload = encode_request(action, **kwargs)
            writer.write(frame_message(payload))
            await writer.drain()

            header = await asyncio.wait_for(reader.readexactly(4), timeout=self._timeout)
            length = struct.unpack(">I", header)[0]
            if length > MAX_RESPONSE_SIZE:
                raise ValueError(f"Response too large: {length} bytes")
            data = await asyncio.wait_for(reader.readexactly(length), timeout=self._timeout)
            return decode_response(data)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception as exc:
                logger.debug("Failed to close writer for %s: %s", self._socket_path, exc)
