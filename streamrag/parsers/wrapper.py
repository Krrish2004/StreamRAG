"""NativeExtractor: LanguageExtractor backed by a native parser daemon.

Bridges the async NativeParserBridge to the synchronous LanguageExtractor ABC.
Falls back to a regex-based extractor when the daemon is unavailable.
"""

import asyncio
import concurrent.futures
import logging
import os
import re
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import List, Optional

from streamrag.languages.base import LanguageExtractor
from streamrag.models import ASTEntity
from streamrag.parsers.bridge import NativeParserBridge

# IPC / event dispatch pattern — same as RegexExtractor._IPC_CALL_PATTERN.
# Applied as a post-processing step to native daemon results so that string
# arguments to invoke/emit/listen/etc. are captured as call targets.
_IPC_CALL_PATTERN = re.compile(
    r'\b(?:invoke|emit(?:_\w+)?|dispatch|listen|on|once)\s*\(\s*[\'"]([A-Za-z_]\w*)[\'"]',
)

logger = logging.getLogger(__name__)

# Shared executor for running async bridge calls from synchronous code.
_executor: Optional[ThreadPoolExecutor] = None
_executor_lock = threading.Lock()
_executor_is_shutdown = True


def _get_executor() -> ThreadPoolExecutor:
    """Get or create shared thread pool for async bridge calls.

    Thread-safe singleton pattern with 4 worker threads for running
    async parser daemon requests from synchronous code.

    Returns:
        Shared ThreadPoolExecutor instance
    """
    global _executor, _executor_is_shutdown
    with _executor_lock:
        if _executor is None or _executor_is_shutdown:
            _executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="native-parser")
            _executor_is_shutdown = False
        return _executor


def _run_async(coro, timeout: float = 10.0):
    """Run an async coroutine from synchronous code, safe even inside an event loop."""
    # Always run in a fresh event loop on a separate thread to avoid
    # conflicts with any running loop (e.g., inside an async daemon).
    future = _get_executor().submit(asyncio.run, coro)
    try:
        return future.result(timeout=timeout)
    except concurrent.futures.TimeoutError:
        future.cancel()
        raise


def shutdown_executor() -> None:
    """Shut down the shared thread pool. Called during daemon teardown."""
    global _executor, _executor_is_shutdown
    with _executor_lock:
        if _executor is not None:
            _executor.shutdown(wait=False)
            _executor = None
            _executor_is_shutdown = True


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
        """Initialize native extractor with daemon bridge and fallback.

        Args:
            language_id: Language identifier (e.g., "typescript", "rust")
            extensions: List of file extensions (e.g., [".ts", ".tsx"])
            bridge: NativeParserBridge for communicating with daemon
            fallback: Regex-based extractor to use when daemon unavailable
        """
        self._language_id = language_id
        self._extensions = extensions
        self._bridge = bridge
        self._fallback = fallback

    # -- ABC implementation --------------------------------------------------

    @property
    def language_id(self) -> str:
        """Return language identifier.

        Returns:
            Language ID string (e.g., "typescript", "rust")
        """
        return self._language_id

    @property
    def supported_extensions(self) -> List[str]:
        """Return supported file extensions.

        Returns:
            List of extension strings (e.g., [".ts", ".tsx"])
        """
        return self._extensions

    def can_handle(self, file_path: str) -> bool:
        """Check if file extension is supported.

        Args:
            file_path: Path to file

        Returns:
            True if file extension in supported_extensions
        """
        _, ext = os.path.splitext(file_path)
        return ext in self._extensions

    def extract(self, source: str, file_path: str = "") -> List[ASTEntity]:
        """Extract entities via the daemon, falling back to regex on failure."""
        try:
            source_bytes = source.encode("utf-8")
            entities = _run_async(self._bridge.parse(source_bytes, file_path))
            if entities is not None:
                result = [self._dict_to_entity(d) for d in entities]
                self._augment_ipc_calls(source, result)
                return result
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

    @staticmethod
    def _augment_ipc_calls(source: str, entities: List[ASTEntity]) -> None:
        """Add IPC string-literal call targets to native parser results.

        Native AST parsers extract function calls but miss string arguments
        to IPC functions (e.g. ``listen("event_name")``).  This applies the
        same IPC pattern used by the regex extractors to fill that gap.
        """
        lines = source.splitlines()
        for entity in entities:
            start = max(entity.line_start - 1, 0)
            end = min(entity.line_end, len(lines))
            body = "\n".join(lines[start:end])
            existing = set(entity.calls)
            for m in _IPC_CALL_PATTERN.finditer(body):
                name = m.group(1)
                if name not in existing:
                    entity.calls.append(name)
                    existing.add(name)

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
