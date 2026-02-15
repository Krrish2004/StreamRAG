"""Socket client for native parser daemons."""

import asyncio
import logging
import struct
from typing import Any, Dict, List, Optional

from streamrag.parsers.protocol import decode_response, encode_request, frame_message

logger = logging.getLogger(__name__)

MAX_RESPONSE_SIZE = 64 * 1024 * 1024  # 64 MB


class NativeParserBridge:
    """Connect to a parser daemon via Unix domain socket."""

    def __init__(self, socket_path: str, timeout: float = 5.0) -> None:
        self._socket_path = socket_path
        self._timeout = timeout

    async def ping(self) -> bool:
        """Check if daemon is alive."""
        try:
            resp = await self._send_request("ping")
            return resp is not None and resp.get("ok", False)
        except Exception as exc:
            logger.debug("Bridge ping failed for %s: %s", self._socket_path, exc)
            return False

    async def parse(self, source: bytes, file_path: str) -> Optional[List[Dict[str, Any]]]:
        """Send source to daemon, return entities or None on failure."""
        try:
            resp = await self._send_request("parse", source=source, file_path=file_path)
            if resp and resp.get("ok"):
                return resp.get("entities", [])
            return None
        except Exception as exc:
            logger.debug("Bridge parse failed for %s: %s", self._socket_path, exc)
            return None

    async def shutdown(self) -> bool:
        """Request daemon shutdown."""
        try:
            resp = await self._send_request("shutdown")
            return resp is not None and resp.get("ok", False)
        except Exception:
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
            except Exception:
                pass
