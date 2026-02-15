"""Socket client for native parser daemons."""

import asyncio
import struct
import msgpack
from typing import Any, Dict, List, Optional

from streamrag.parsers.protocol import encode_request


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
        except Exception:
            return False

    async def parse(self, source: bytes, file_path: str) -> Optional[List[Dict[str, Any]]]:
        """Send source to daemon, return entities or None on failure."""
        try:
            resp = await self._send_request("parse", source=source, file_path=file_path)
            if resp and resp.get("ok"):
                return resp.get("entities", [])
            return None
        except Exception:
            return None

    async def _send_request(self, action: str, **kwargs) -> Optional[Dict[str, Any]]:
        """Send a framed msgpack request and read framed response."""
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(self._socket_path),
            timeout=self._timeout,
        )
        try:
            payload = encode_request(action, **kwargs)
            frame = struct.pack(">I", len(payload)) + payload
            writer.write(frame)
            await writer.drain()

            header = await asyncio.wait_for(reader.readexactly(4), timeout=self._timeout)
            length = struct.unpack(">I", header)[0]
            data = await asyncio.wait_for(reader.readexactly(length), timeout=self._timeout)
            return msgpack.unpackb(data, raw=False)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass
