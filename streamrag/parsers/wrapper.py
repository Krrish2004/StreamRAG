"""NativeExtractor: LanguageExtractor backed by a native parser daemon.

Bridges the async NativeParserBridge to the synchronous LanguageExtractor ABC.
Falls back to a regex-based extractor when the daemon is unavailable.
"""

import asyncio
import logging
import os
from concurrent.futures import ThreadPoolExecutor
from typing import List

from streamrag.languages.base import LanguageExtractor
from streamrag.models import ASTEntity
from streamrag.parsers.bridge import NativeParserBridge

logger = logging.getLogger(__name__)

# Shared executor for running async bridge calls from synchronous code.
_executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="native-parser")


def _run_async(coro, timeout: float = 10.0):
    """Run an async coroutine from synchronous code, safe even inside an event loop."""
    # Always run in a fresh event loop on a separate thread to avoid
    # conflicts with any running loop (e.g., inside an async daemon).
    future = _executor.submit(asyncio.run, coro)
    return future.result(timeout=timeout)


def shutdown_executor() -> None:
    """Shut down the shared thread pool. Called during daemon teardown."""
    _executor.shutdown(wait=False)


class NativeExtractor(LanguageExtractor):
    """LanguageExtractor that delegates to a native parser daemon via socket.

    Falls back to a provided regex-based extractor when the daemon is
    unreachable or returns an error.
    """

    def __init__(
        self,
        language_id: str,
        extensions: List[str],
        bridge: NativeParserBridge,
        fallback: LanguageExtractor,
    ) -> None:
        self._language_id = language_id
        self._extensions = extensions
        self._bridge = bridge
        self._fallback = fallback

    # -- ABC implementation --------------------------------------------------

    @property
    def language_id(self) -> str:
        return self._language_id

    @property
    def supported_extensions(self) -> List[str]:
        return self._extensions

    def can_handle(self, file_path: str) -> bool:
        _, ext = os.path.splitext(file_path)
        return ext in self._extensions

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract entities via the daemon, falling back to regex on failure."""
        try:
            source_bytes = source.encode("utf-8")
            entities = _run_async(self._bridge.parse(source_bytes, file_path))
            if entities is not None:
                return [self._dict_to_entity(d) for d in entities]
        except Exception as exc:
            logger.debug(
                "Native parse failed for %s (%s), falling back: %s",
                file_path,
                self._language_id,
                exc,
            )

        # Fallback to regex extractor
        try:
            return self._fallback.extract(source, file_path)
        except Exception as exc:
            logger.debug(
                "Fallback extract also failed for %s: %s",
                file_path,
                exc,
            )
            return []

    # -- Helpers -------------------------------------------------------------

    @staticmethod
    def _dict_to_entity(d: dict) -> ASTEntity:
        """Convert a daemon response dict to an ASTEntity.

        Handles missing fields gracefully and converts import lists to tuples.
        """
        raw_imports = d.get("imports", [])
        imports = []
        for imp in raw_imports:
            if isinstance(imp, (list, tuple)) and len(imp) == 2:
                imports.append((str(imp[0]), str(imp[1])))
            else:
                logger.debug("Skipping malformed import entry: %s", imp)

        return ASTEntity(
            entity_type=d.get("entity_type", ""),
            name=d.get("name", ""),
            line_start=d.get("line_start", 0),
            line_end=d.get("line_end", 0),
            signature_hash=d.get("signature_hash", ""),
            structure_hash=d.get("structure_hash", ""),
            calls=d.get("calls", []),
            uses=d.get("uses", []),
            inherits=d.get("inherits", []),
            imports=imports,
            type_refs=d.get("type_refs", []),
            type_context=d.get("type_context", {}),
            params=d.get("params", []),
            decorators=d.get("decorators", []),
            old_name=d.get("old_name"),
        )
