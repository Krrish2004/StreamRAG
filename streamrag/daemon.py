"""StreamRAG Daemon: persistent asyncio server keeping DeltaGraphBridge in memory.

Eliminates per-hook process spawn + JSON deserialization overhead by serving
all hook requests over a Unix domain socket.

Protocol: newline-delimited JSON requests/responses.
Socket: ~/.claude/streamrag/daemon_{project_hash}.sock
PID: ~/.claude/streamrag/daemon_{project_hash}.pid
"""

import asyncio
import fcntl
import hashlib
import json
import logging
import os
import signal
import subprocess
import sys
import time
from collections import Counter
from collections import deque
from typing import Any, Dict, Iterator, List, Optional, Set, Tuple

# Ensure plugin root is on path
_PLUGIN_ROOT = os.environ.get(
    "CLAUDE_PLUGIN_ROOT",
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
)
_parent = os.path.dirname(_PLUGIN_ROOT)
if _parent not in sys.path:
    sys.path.insert(0, _parent)
if _PLUGIN_ROOT not in sys.path:
    sys.path.insert(0, _PLUGIN_ROOT)

from streamrag.bridge import DeltaGraphBridge
from streamrag.bridge._original import content_hash as _content_hash
from streamrag.models import CodeChange, SUPPORTED_EXTENSIONS
from streamrag.storage.memory import (
    load_project_state,
    save_project_state,
    is_state_stale,
    serialize_graph,
    deserialize_graph,
)
from streamrag.languages.registry import create_default_registry
from streamrag.parsers.manager import ParserDaemonManager

# Gating imports (always available — pure Python)
from streamrag.gating.injection_gate import InjectionGate, GateDecision
from streamrag.agent.context_builder import format_hub_context, format_impact_context, format_cluster_context

# Embedding imports (optional — depend on fastembed / scikit-learn)
try:
    from streamrag.embeddings.index import EmbeddingIndex
    from streamrag.embeddings.scorer import HybridScorer
    from streamrag.embeddings.cluster import SubsystemClusterer
    # Also verify fastembed is installed (model.py imports it lazily)
    import importlib
    importlib.import_module("fastembed")
    HAS_EMBEDDINGS = True
except ImportError:
    HAS_EMBEDDINGS = False

logger = logging.getLogger("streamrag.daemon")

# ============================================================================
# Constants: Magic numbers extracted for maintainability
# ============================================================================

# Auto-initialization timeouts and limits
AUTO_INIT_MAX_FILES: int = 20000  # Safety cap; override with STREAMRAG_MAX_FILES. Hitting it is reported, never silent.
LOCK_WAIT_SECONDS: float = 15.0  # For a predecessor to finish saving
INDEX_SLICE_SECONDS: float = 0.02  # Background indexing yields to client requests at least this often
IDLE_SHUTDOWN_SECONDS: float = 3600.0  # Exit after this long without a request (STREAMRAG_IDLE_SECONDS)
MAX_FILE_BYTES: int = 1_000_000  # Skip larger sources: almost always generated or minified

# Context and output limits
DEFAULT_CONTEXT_BUDGET: int = 1000  # Token budget when STREAMRAG_CONTEXT_BUDGET not set (fits in typical IDE context window)
MAX_OUTPUT_LENGTH: int = 2000  # Truncate command outputs longer than this (prevents overwhelming context)
MAX_USER_PROMPT_CONTEXT: int = 500  # Max chars of graph context to inject into user prompts (prevents context pollution)

# Background task intervals (seconds)
SAVE_INTERVAL_SECONDS: float = 60.0  # How often to save graph to disk (balance: frequent enough to prevent loss, infrequent enough to not thrash disk)
DEBOUNCE_DELAY_SECONDS: float = 0.5  # Delay before processing buffered file changes (allows multiple keystrokes to settle)
PROPAGATION_LOOP_INTERVAL: float = 0.2  # How often to drain async propagation queue (fast enough for responsiveness)
FILE_WATCH_INTERVAL: float = 2.0  # Base interval for filesystem polling (slow enough to not thrash CPU)

# File change detection
MAX_BATCH_SIZE: int = 50  # Max files to process in one batch (prevents blocking event loop for too long)
FILE_WATCH_BATCH_SIZE: int = 20  # Max files to process per file-watch cycle (prevents blocking on large changesets)
FILE_WATCH_MAX_BACKOFF: float = 60.0  # Max backoff interval on repeated errors (prevents spinning on persistent failures)

# Graph statistics thresholds
LARGE_GRAPH_NODE_COUNT: int = 1000  # Warn if graph exceeds this size (indicates performance may degrade)
LARGE_GRAPH_EDGE_COUNT: int = 5000  # Warn if edges exceed this (indicates complex dependency graph)
MAX_CROSS_FILE_DEPS_DISPLAY: int = 10  # Max cross-file deps to show in compact summary (prevents overwhelming output)
MAX_AFFECTED_FILES_DISPLAY: int = 4  # Max affected files to show per entity (keeps output concise)
MAX_CALLERS_DISPLAY: int = 3  # Max callers to show in breaking change warnings (keeps output focused)
MAX_ENTITY_MATCHES: int = 5  # Max entity matches to show in user prompt classification (prevents spam)

# Network/RPC timeouts
CLIENT_READ_TIMEOUT: float = 10.0  # Max time to wait for client request (prevents hung connections)

# Cleanup and maintenance
CLEANUP_MODULO: int = 10  # Run cleanup every Nth process_change call (balances overhead vs staleness)

SAVE_INTERVAL_S = SAVE_INTERVAL_SECONDS  # Legacy alias for backward compatibility
SKIP_DIRS = {
    ".git", "__pycache__", "node_modules", "venv", ".venv",
    ".tox", ".mypy_cache", ".pytest_cache", "dist", "build", ".eggs",
    "target", "out", "bin", "obj",
}
# In a git project build output is ignored already, and src/bin is real source
GIT_SKIP_DIRS = {"__pycache__", "node_modules", "venv", ".venv", "dist"}
CATCH_UP_SECONDS = 10.0  # Longest a question waits for a mass change, such as a branch switch
RECURSION_LIMIT = 5000  # Long elif chains and concatenations nest deeply


# Which native parser daemon serves which extensions
_PARSER_EXTENSIONS = {
    "typescript": (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"),
    "rust": (".rs", ".c", ".cc", ".cpp", ".cxx", ".h", ".hh", ".hpp", ".hxx"),
    "java": (".java",),
}


def _env_number(name: str, default: float) -> float:
    """Read a numeric environment override, ignoring malformed values."""
    raw = os.environ.get(name)
    if not raw:
        return default
    try:
        return float(raw)
    except ValueError:
        logger.warning("Ignoring non-numeric %s=%r", name, raw)
        return default


def _git_files(project_path: str) -> Optional[List[str]]:
    """Files git would consider part of the project, honouring .gitignore.

    Returns None when the project is not a git work tree.
    """
    try:
        out = subprocess.run(
            ["git", "-C", project_path, "ls-files", "-co", "--exclude-standard", "-z", "--", "."],
            capture_output=True, timeout=20, check=True,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return list(dict.fromkeys(f for f in out.decode("utf-8", "surrogateescape").split("\0") if f))


def _get_state_dir() -> str:
    """Get the state directory for StreamRAG daemon data.

    Creates ~/.claude/streamrag directory for storing:
    - Unix domain sockets for daemon communication
    - PID files for process management
    - Graph snapshots and metadata

    Returns:
        Absolute path to ~/.claude/streamrag directory

    Note:
        Directory is created if it doesn't exist.
    """
    d = os.path.expanduser("~/.claude/streamrag")
    os.makedirs(d, exist_ok=True)
    return d


def _project_hash(project_path: str) -> str:
    """Generate a stable hash identifier for a project path.

    Creates a 12-character SHA256 hash of the absolute project path to
    uniquely identify daemon instances per project. This allows multiple
    projects to run separate daemon instances without conflicts.

    Args:
        project_path: Path to project root directory (relative or absolute)

    Returns:
        12-character hexadecimal hash string

    Example:
        >>> _project_hash("/Users/me/myproject")
        "a3f9d8e2b1c4"
    """
    return hashlib.sha256(os.path.abspath(project_path).encode()).hexdigest()[:12]


def get_socket_path(project_path: str) -> str:
    """Get the Unix domain socket path for a project's daemon.

    Socket path is unique per project, allowing multiple daemon instances
    to run simultaneously for different projects.

    Args:
        project_path: Path to project root directory

    Returns:
        Absolute path to Unix domain socket file

    Example:
        >>> get_socket_path("/Users/me/myproject")
        "/Users/me/.claude/streamrag/daemon_a3f9d8e2b1c4.sock"
    """
    return os.path.join(_get_state_dir(), f"daemon_{_project_hash(project_path)}.sock")


def get_pid_path(project_path: str) -> str:
    """Get the PID file path for a project's daemon.

    PID file is used to:
    - Track daemon process ID
    - Check if daemon is running
    - Send signals for shutdown/restart

    Args:
        project_path: Path to project root directory

    Returns:
        Absolute path to PID file

    Example:
        >>> get_pid_path("/Users/me/myproject")
        "/Users/me/.claude/streamrag/daemon_a3f9d8e2b1c4.pid"
    """
    return os.path.join(_get_state_dir(), f"daemon_{_project_hash(project_path)}.pid")


class StreamRAGDaemon:
    """Single-process daemon keeping DeltaGraphBridge in memory."""

    def __init__(self, project_path: str) -> None:
        """Initialize the StreamRAG daemon for a project.

        Sets up the daemon infrastructure:
        - Language extractor registry for parsing multiple languages
        - Parser daemon manager for native AST parsers
        - V2 features (debouncer, context stabilizer, session manager)
        - File watcher state for background sync
        - Background task handles (save, propagation, debounce, file watch)

        Args:
            project_path: Absolute or relative path to project root directory

        Note:
            Bridge is lazily initialized on first request to minimize startup time.
            V2 features (context stabilizer, session manager) are enabled if available.
        """
        self.project_path = os.path.abspath(project_path)
        self.bridge: Optional[DeltaGraphBridge] = None
        self.registry = create_default_registry()
        self._dirty = False
        self._graph_revision = 0
        self._tool_host = None  # Created on the first tool call
        self._activity: deque = deque(maxlen=100)
        self._summary: Optional[Tuple[int, dict]] = None  # (revision, dashboard data)
        self._initialized = False
        self._save_task: Optional[asyncio.Task] = None
        self._server: Optional[asyncio.AbstractServer] = None
        self._cleanup_counter = 0
        self._parser_manager = ParserDaemonManager(project_root=_PLUGIN_ROOT)
        self._parsers_tried: Set[str] = set()
        # V2 integration
        self._debounce_buffers: Dict[str, dict] = {}  # file -> {content, timestamp}
        self._context_stabilizer = None  # Set in _load_or_create_bridge
        self._session_manager = None  # Set in _load_or_create_bridge
        self._propagation_task: Optional[asyncio.Task] = None
        self._debounce_task: Optional[asyncio.Task] = None

        # File watcher state
        self._file_mtimes: Dict[str, float] = {}  # file_path -> last mtime
        self._file_watch_task: Optional[asyncio.Task] = None
        self._file_watch_initialized: bool = False

        # Embedding index and clusterer (lazily initialized — not at startup)
        self._embedding_index = None  # EmbeddingIndex or None
        self._clusterer = None  # SubsystemClusterer or None
        self._last_read_context = None

        # Background indexing progress, reported by ping
        self._indexing = False
        self._index_done = 0
        self._index_total = 0
        self._skipped_by_cap = 0
        self._last_request = time.time()

        # Session change tracking (for MCP session_changes tool)
        self._session_changes: List[Dict[str, Any]] = []

    # ---- lifecycle --------------------------------------------------------

    def _load_or_create_bridge(self) -> DeltaGraphBridge:
        """Load existing state or create fresh bridge."""
        bridge = self._load_or_create_base_bridge()
        self._enable_v2_features(bridge)
        return bridge

    def _load_or_create_base_bridge(self) -> DeltaGraphBridge:
        """Load existing bridge from disk or create new one.

        Returns bridge with registry set.
        """
        bridge = None
        if not is_state_stale(self.project_path):
            bridge = load_project_state(self.project_path)
        if bridge is None:
            bridge = DeltaGraphBridge(extractor_registry=self.registry)
        if bridge._registry is None:
            bridge._registry = self.registry
        bridge.project_root = self.project_path
        return bridge

    def _enable_v2_features(self, bridge: DeltaGraphBridge) -> None:
        """Enable V2 features (versioning, hierarchy, propagation, stabilization).

        Modifies bridge in-place to add V2 capabilities.
        """
        self._enable_versioned_graph(bridge)
        self._enable_hierarchical_graph(bridge)
        self._enable_context_stabilizer()
        self._enable_session_manager(bridge)

    def _enable_versioned_graph(self, bridge: DeltaGraphBridge) -> None:
        """Enable versioned graph if not already enabled."""
        if bridge._versioned is None:
            try:
                from streamrag.v2.versioned_graph import VersionedGraph
                bridge._versioned = VersionedGraph(bridge.graph)
            except ImportError:
                pass

    def _enable_hierarchical_graph(self, bridge: DeltaGraphBridge) -> None:
        """Enable hierarchical graph and propagator if available."""
        try:
            from streamrag.v2.hierarchical_graph import HierarchicalGraph
            from streamrag.v2.bounded_propagator import BoundedPropagator
            if bridge._hierarchical is None:
                bridge._hierarchical = HierarchicalGraph(graph=bridge.graph)
            if bridge._propagator is None:
                bridge._propagator = BoundedPropagator(graph=bridge.graph)
            else:
                bridge._propagator.graph = bridge.graph
        except ImportError:
            pass

    def _enable_context_stabilizer(self) -> None:
        """Enable context stabilizer if available."""
        try:
            from streamrag.v2.context_stabilizer import AdaptiveContextStabilizer
            self._context_stabilizer = AdaptiveContextStabilizer()
        except ImportError:
            pass

    def _enable_session_manager(self, bridge: DeltaGraphBridge) -> None:
        """Enable session manager if versioned graph is available."""
        if bridge._versioned:
            try:
                from streamrag.v2.versioned_graph import AISessionManager
                self._session_manager = AISessionManager(bridge._versioned)
            except ImportError:
                pass

    def _ensure_bridge(self) -> DeltaGraphBridge:
        """Get or lazily create the bridge."""
        if self.bridge is None:
            self.bridge = self._load_or_create_bridge()
        return self.bridge

    def _ensure_embedding_index(self):
        """Lazily build or load the embedding index and clusterer.

        Returns the EmbeddingIndex, or None if embeddings are unavailable.
        The index is cached so subsequent calls are free.
        """
        if self._embedding_index is not None:
            return self._embedding_index

        if not HAS_EMBEDDINGS:
            return None

        try:
            bridge = self._ensure_bridge()
            if bridge.graph.node_count == 0:
                return None

            # Determine cache path
            proj_hash = hashlib.sha256(self.project_path.encode()).hexdigest()[:12]
            cache_dir = os.path.expanduser("~/.claude/streamrag/embeddings")
            os.makedirs(cache_dir, exist_ok=True)
            cache_path = os.path.join(cache_dir, f"index_{proj_hash}.npz")

            # Try loading from disk first
            index = None
            if os.path.exists(cache_path):
                try:
                    index = EmbeddingIndex.load(cache_path)
                    logger.info("Loaded embedding index from cache (%d nodes)", index.size)
                except Exception as e:
                    logger.warning("Failed to load embedding cache: %s", e)
                    index = None

            # Build from scratch if cache miss or stale
            if index is None or index.size == 0:
                index = EmbeddingIndex()
                index.build_from_graph(bridge.graph)
                logger.info("Built embedding index (%d nodes)", index.size)
                try:
                    index.save(cache_path)
                except Exception as e:
                    logger.warning("Failed to save embedding index: %s", e)

            self._embedding_index = index

            # Fit clusterer
            try:
                clusterer = SubsystemClusterer()
                clusterer.fit(index)
                self._clusterer = clusterer
                logger.info("Fitted %d clusters", len(clusterer.clusters))
            except Exception as e:
                logger.warning("Failed to fit clusterer: %s", e)

            return self._embedding_index
        except Exception as e:
            logger.warning("Failed to build embedding index: %s", e)
            return None

    def _maybe_auto_init(self, max_files: Optional[int] = None) -> None:
        """Index the project to completion (idempotent, blocking).

        The running server indexes in the background instead; this is the
        path for in-process use, where the first query must see a full graph.
        """
        if self._initialized or self._indexing:
            return
        for _ in self._index_steps(max_files):
            pass

    def _too_broad(self) -> bool:
        """An agent started in the home folder is not a request to index it."""
        return self.project_path in (os.path.expanduser("~"), os.path.sep)

    def _discover_files(self) -> List[str]:
        """Relative paths of every supported source file in the project."""
        if not os.path.isdir(self.project_path) or self._too_broad():
            return []
        listed = _git_files(self.project_path)
        if listed is not None:
            return sorted(
                f for f in listed
                if self.registry.can_handle(f)
                and not any(part in GIT_SKIP_DIRS or part.startswith(".")
                            for part in f.split("/")[:-1])
            )
        found = []
        for root, dirs, files in os.walk(self.project_path):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
            found.extend(
                os.path.relpath(os.path.join(root, name), self.project_path)
                for name in files if self.registry.can_handle(name))
        return sorted(found)

    def _index_steps(self, max_files: Optional[int] = None) -> Iterator[None]:
        """Bring the graph in line with the files on disk, yielding per file.

        Files whose content hash matches the persisted graph are not parsed
        again, so restarting on an indexed project costs only file reads.
        """
        bridge = self._ensure_bridge()
        self._indexing = True
        try:
            files = self._discover_files()
            cap = max_files or int(_env_number("STREAMRAG_MAX_FILES", AUTO_INIT_MAX_FILES))
            self._skipped_by_cap = max(0, len(files) - cap)
            if self._skipped_by_cap:
                logger.warning("Indexing %d of %d files (STREAMRAG_MAX_FILES)", cap, len(files))
            files = files[:cap]
            self._index_total, self._index_done = len(files), 0

            changed = 0
            for gone in set(bridge._tracked_files) - set(files):
                bridge.remove_file(gone)
                changed += 1
            for rel_path in files:
                bridge.note_local_package(rel_path)

            bridge._bulk_loading = True
            for rel_path in files:
                if self._index_file(rel_path, bridge):
                    changed += 1
                self._index_done += 1
                yield
            if changed:
                for _ in bridge.resolve_steps():
                    yield
                self._mark_changed()
        finally:
            bridge._bulk_loading = False
            self._indexing = False
        self._file_watch_initialized = True
        self._initialized = True

    def _index_file(self, rel_path: str, bridge: DeltaGraphBridge) -> bool:
        """Index one file unless the graph already reflects it."""
        path = os.path.join(self.project_path, rel_path)
        try:
            stat = os.stat(path)
        except OSError:
            return False
        content = self._read_source(path)
        self._file_mtimes[rel_path] = stat.st_mtime
        if content is None or bridge._content_hashes.get(rel_path) == _content_hash(content):
            return False
        self._apply_content(rel_path, content, bridge)
        return True

    @staticmethod
    def _read_source(path: str) -> Optional[str]:
        """Read a source file, or None if unreadable, binary or oversized."""
        try:
            if os.path.getsize(path) > MAX_FILE_BYTES:
                return None
            with open(path, "r", encoding="utf-8") as f:
                return f.read()
        except (OSError, UnicodeDecodeError):
            return None

    def _apply_content(self, rel_path: str, content: str, bridge: DeltaGraphBridge) -> List:
        """Feed new file content through the bridge and remember its hash."""
        self._start_parsers_for({os.path.splitext(rel_path)[1]})
        try:
            ops = bridge.process_change(CodeChange(
                file_path=rel_path,
                old_content=bridge._file_contents.get(rel_path, ""),
                new_content=content,
            ))
        except Exception:  # One odd file must not cost the project its graph
            logger.exception("Could not read %s; leaving it out", rel_path)
            ops = []
        bridge._content_hashes[rel_path] = _content_hash(content)
        self._record_edit(rel_path, ops)
        return ops

    def _mark_changed(self) -> None:
        self._dirty = True
        self._graph_revision += 1

    async def _index_in_background(self) -> None:
        """Index without blocking client requests."""
        loop = asyncio.get_running_loop()
        try:
            await loop.run_in_executor(None, self._start_needed_parsers)
            slice_end = time.monotonic() + INDEX_SLICE_SECONDS
            for _ in self._index_steps():
                if time.monotonic() >= slice_end:
                    await asyncio.sleep(0)
                    slice_end = time.monotonic() + INDEX_SLICE_SECONDS
            self._save_if_dirty()
        except Exception:
            logger.exception("Background indexing failed")

    def _start_needed_parsers(self) -> None:
        """Start native parsers only for languages this project contains."""
        self._start_parsers_for({os.path.splitext(f)[1] for f in self._discover_files()})

    def _start_parsers_for(self, present: Set[str]) -> None:
        """Start the parsers for these file extensions, trying each one once."""
        for lang, extensions in _PARSER_EXTENSIONS.items():
            if lang in self._parsers_tried or present.isdisjoint(extensions):
                continue
            self._parsers_tried.add(lang)
            try:
                self._parser_manager.ensure_running(lang)
            except Exception as exc:
                logger.info("Parser daemon %s not available: %s", lang, exc)

    def _remove_file_from_embedding_index(self, file_path: str, bridge: DeltaGraphBridge) -> None:
        """Remove all nodes for a file from the embedding index.

        Called before bridge.remove_file() so that node IDs are still
        available in the graph for lookup.
        """
        if self._embedding_index is None:
            return
        try:
            nodes = bridge.graph.get_nodes_by_file(file_path)
            for node in nodes:
                self._embedding_index.remove_node(node.id)
        except Exception as e:
            logger.warning("Embedding index removal failed for %s: %s", file_path, e)

    def _cleanup_deleted_files(self) -> None:
        """Remove nodes for files that no longer exist on disk (every Nth call)."""
        self._cleanup_counter += 1
        if self._cleanup_counter % CLEANUP_MODULO != 1:
            return

        bridge = self._ensure_bridge()
        tracked = bridge._tracked_files or set(bridge._file_contents.keys())
        for file_path in list(tracked):
            check_path = file_path
            if not os.path.isabs(file_path):
                check_path = os.path.join(self.project_path, file_path)
            if not os.path.exists(check_path):
                self._remove_file_from_embedding_index(file_path, bridge)
                bridge.remove_file(file_path)
                self._dirty = True
                self._graph_revision += 1

    def _classify_change_tier(self, old_content: str, new_content: str) -> int:
        """Classify a file change into a debounce tier based on diff size.

        Returns a DebounceTier-compatible int:
          SEMANTIC (3): multi-line diff or large change
          STATEMENT (2): single-line multi-char change
          TOKEN (1): single-char change
          BUFFER_ONLY (-1): identical content
        """
        try:
            from streamrag.v2.debouncer import DebounceTier
        except ImportError:
            return 3  # SEMANTIC fallback — always process

        if old_content == new_content:
            return DebounceTier.BUFFER_ONLY

        old_lines = old_content.splitlines(keepends=True)
        new_lines = new_content.splitlines(keepends=True)

        # Count changed lines
        changed_lines = 0
        total_char_diff = abs(len(new_content) - len(old_content))

        max_lines = max(len(old_lines), len(new_lines))
        min_lines = min(len(old_lines), len(new_lines))

        # Different line counts = multi-line change
        if abs(len(old_lines) - len(new_lines)) > 1:
            return DebounceTier.SEMANTIC

        for i in range(min_lines):
            if old_lines[i] != new_lines[i]:
                changed_lines += 1

        changed_lines += max_lines - min_lines

        if changed_lines > 1:
            return DebounceTier.SEMANTIC
        elif changed_lines == 1 and total_char_diff > 1:
            return DebounceTier.STATEMENT
        elif total_char_diff <= 1:
            return DebounceTier.TOKEN
        else:
            return DebounceTier.STATEMENT

    def _save_if_dirty(self) -> None:
        """Save project state if dirty."""
        if self._dirty and self.bridge is not None:
            try:
                save_project_state(self.bridge, self.project_path)
                self._dirty = False
            except Exception as e:
                logger.warning("Failed to save state: %s", e)

    async def _periodic_save_loop(self) -> None:
        """Save state every SAVE_INTERVAL_S if dirty."""
        idle_limit = _env_number("STREAMRAG_IDLE_SECONDS", IDLE_SHUTDOWN_SECONDS)
        while True:
            await asyncio.sleep(min(SAVE_INTERVAL_S, idle_limit))
            self._save_if_dirty()
            if time.time() - self._last_request > idle_limit:
                logger.info("Idle for %.0fs, shutting down", idle_limit)
                await self._shutdown()

    def _stop_parsers_if_unused(self) -> None:
        """Stop the shared parser daemons unless another project needs them."""
        from streamrag.daemon_client import is_socket_live
        own = get_socket_path(self.project_path)
        for name in os.listdir(_get_state_dir()):
            path = os.path.join(_get_state_dir(), name)
            if name.startswith("daemon_") and name.endswith(".sock") and path != own \
                    and is_socket_live(path):
                return
        self._parser_manager.stop_all()

    # ---- RPC handlers -----------------------------------------------------

    def handle_ping(self, _req: dict) -> dict:
        """Handle ping request for daemon health check.

        Used by clients to verify daemon is alive and get basic graph stats.

        Args:
            _req: Request dictionary (unused)

        Returns:
            Dict with keys:
                - alive: Always True
                - nodes: Current node count in graph
                - edges: Current edge count in graph

        Note:
            Ensures bridge is loaded if not already in memory.
        """
        bridge = self._ensure_bridge()
        return {
            "alive": True,
            "nodes": bridge.graph.node_count,
            "edges": bridge.graph.edge_count,
            "revision": self._graph_revision,
            "instance": os.getpid(),
            "indexing": self._indexing,
            "indexed": self._index_done,
            "total": self._index_total,
            "skipped_by_cap": self._skipped_by_cap,
            "too_broad": self._too_broad(),
        }

    def handle_call_tool(self, req: dict) -> dict:
        """Run an MCP tool against the live graph."""
        if self._tool_host is None:
            from streamrag.mcp_tools.host import ToolHost
            self._tool_host = ToolHost(self)
        started = time.perf_counter()
        arguments = req.get("arguments", {})
        result = self._tool_host.call(req["tool"], arguments)
        if req.get("source") != "dashboard":
            self._record({"kind": "query", "tool": req["tool"],
                          "about": ", ".join(v for v in arguments.values() if v and isinstance(v, str)),
                          "ms": (time.perf_counter() - started) * 1000})
        return {"result": result}

    def _record(self, event: dict) -> None:
        """Add to the activity feed shown in the dashboard."""
        self._activity.append({"time": time.time(), **event})

    def _record_edit(self, path: str, operations: List) -> None:
        kinds = [op.op_type for op in operations if op.node_type != "propagation"]
        if kinds and not self._indexing:
            self._record({"kind": "edit", "about": path,
                          "added": kinds.count("add_node"), "removed": kinds.count("remove_node"),
                          "changed": kinds.count("update_node")})

    def handle_dashboard(self, req: dict) -> dict:
        """State for the TUI; the heavy part only when the graph has changed."""
        status = self.handle_ping({})
        reply = {"status": status, "activity": list(self._activity)}
        if req.get("revision") != status["revision"] and not self._indexing:
            if self._summary is None or self._summary[0] != status["revision"]:
                from streamrag.tui.data import summarize
                graph = self._ensure_bridge().graph
                self._summary = (status["revision"], summarize(graph, self.project_path))
            reply["summary"] = self._summary[1]
        return reply

    def handle_place_matches(self, req: dict) -> dict:
        """Which definition does each text match of a name use? See streamrag/grep.py."""
        graph = self._ensure_bridge().graph
        wanted = {n.id: n for n in graph.get_all_nodes()
                  if n.type in ("function", "class") and n.name.split(".")[-1] in req["names"]}
        if self._indexing:
            return {"indexing": True}
        if not wanted:
            return {"places": []}
        return {"places": [self._place(graph, wanted, file, line) for file, line in req["matches"]]}

    @staticmethod
    def _place(graph, wanted: dict, file: str, line: int) -> dict:
        around = sorted((n for n in graph.get_nodes_by_file(file) if n.line_start <= line <= n.line_end),
                        key=lambda n: (n.type == "module_code", n.line_end - n.line_start))
        if any(n.id in wanted and n.line_start == line for n in around):
            return {"kind": "definition", "uses": [], "inside": ""}
        if around and around[0].type == "import":
            return {"kind": "import", "uses": [], "inside": ""}
        for node in around:
            uses = sorted({f"{wanted[e.target_id].name} ({wanted[e.target_id].file_path}:"
                           f"{wanted[e.target_id].line_start})"
                           for e in graph.get_outgoing_edges(node.id) if e.target_id in wanted})
            if uses:
                return {"kind": "other", "uses": uses, "inside": node.name}
            if node.type == "function":
                break  # An outer scope's use is not this line's
        return {"kind": "other", "uses": [], "inside": around[0].name if around else ""}

    async def _catch_up_with_disk(self) -> int:
        """Apply edits the watcher has not seen yet, so answers are never stale.

        Agents often query right after writing a file, and not every client
        has a hook that reports the write. Returns how many are still pending.
        """
        if self._indexing or not self._initialized:
            return 0
        loop = asyncio.get_running_loop()
        current = await loop.run_in_executor(None, self._collect_current_files)
        deadline = time.monotonic() + CATCH_UP_SECONDS
        while True:
            self._scan_for_file_changes(current)
            pending = sum(self._file_mtimes.get(f) != mtime for f, mtime in current.items()) \
                + len(self._file_mtimes.keys() - current.keys())
            if not pending or time.monotonic() >= deadline:
                return pending
            await asyncio.sleep(0)

    def handle_get_graph_snapshot(self, _req: dict) -> dict:
        """Return a consistent live graph for MCP queries after edits."""
        graph = serialize_graph(self._ensure_bridge())
        graph["file_contents"] = {}  # Queries never need sources; keep the payload small
        return {"revision": self._graph_revision, "graph": graph}

    def handle_shutdown(self, _req: dict) -> dict:
        """Handle graceful shutdown request from client.

        Saves any dirty state to disk, stops the Unix server, and signals
        the event loop to clean up background tasks.

        Args:
            _req: Request dictionary (unused)

        Returns:
            Dict with key 'ok': True

        Note:
            Full cleanup (socket removal, parser daemon shutdown) happens
            in _cleanup() after the server loop exits.
        """
        self._save_if_dirty()
        self._stop_parsers_if_unused()
        if self._server:
            self._server.close()
        return {"ok": True}

    def handle_process_change(self, req: dict) -> dict:
        """Process a file change (Edit/Write/MultiEdit)."""
        file_path = req.get("file_path", "")
        abs_file_path = req.get("abs_file_path", "") or file_path
        project_path = req.get("project_path", self.project_path)

        if not file_path or not self.registry.can_handle(file_path):
            return {}

        bridge = self._ensure_bridge()
        file_path = self._normalize_file_path(file_path, project_path)

        # Auto-init on first change
        self._maybe_auto_init()
        self._cleanup_deleted_files()

        # Read file contents
        old_content = bridge._file_contents.get(file_path, "")
        new_content = self._read_file_content(file_path, abs_file_path)
        if new_content is None:
            return {}

        # Check if should debounce
        if self._should_debounce_change(file_path, old_content, new_content, abs_file_path, project_path):
            return {}

        # Process change
        ops = self._process_file_change(bridge, file_path, old_content, new_content)
        if not ops:
            return {}

        # Update embedding index for changed nodes (if already built)
        if self._embedding_index is not None:
            try:
                changed_nodes = bridge.graph.get_nodes_by_file(file_path)
                if changed_nodes:
                    self._embedding_index.update_nodes_batch(changed_nodes)
            except Exception as e:
                logger.warning("Embedding update failed for %s: %s", file_path, e)

        # Build response message
        msg = self._build_change_summary(ops, file_path, bridge)

        # Track session change for MCP session_changes tool
        add_count = sum(1 for op in ops if op.op_type == "add_node")
        remove_count = sum(1 for op in ops if op.op_type == "remove_node")
        change_type = "added" if remove_count == 0 and add_count > 0 else "modified"
        self._session_changes.append({
            "file": file_path,
            "ops": len(ops),
            "type": change_type,
        })

        # Invalidate context stabilizer cache
        if self._context_stabilizer:
            self._context_stabilizer.invalidate()

        return {"systemMessage": msg}

    def _normalize_file_path(self, file_path: str, project_path: str) -> str:
        """Normalize file path to relative path if possible."""
        if os.path.isabs(file_path) and project_path:
            try:
                rel = os.path.relpath(file_path, project_path)
                if not rel.startswith(".."):
                    return rel
            except ValueError:
                pass
        return file_path

    def _read_file_content(self, file_path: str, abs_file_path: str) -> Optional[str]:
        """Read file content from disk.

        Returns file content string, or None if read failed.
        """
        read_path = abs_file_path if os.path.isabs(abs_file_path) else os.path.join(self.project_path, file_path)
        try:
            with open(read_path, "r", encoding="utf-8") as f:
                return f.read()
        except (IOError, OSError):
            return None

    def _should_debounce_change(self, file_path: str, old_content: str, new_content: str,
                                abs_file_path: str, project_path: str) -> bool:
        """Check if change should be debounced (buffered).

        Returns True if change should be buffered, False to process immediately.
        """
        try:
            from streamrag.v2.debouncer import DebounceTier
        except ImportError:
            return False  # Debouncer not available, process immediately
        tier = self._classify_change_tier(old_content, new_content)
        if tier < DebounceTier.STATEMENT:
            # Buffer this change
            self._debounce_buffers[file_path] = {
                "new_content": new_content,
                "old_content": old_content,
                "timestamp": time.time(),
                "abs_file_path": abs_file_path,
                "project_path": project_path,
            }
            return True
        # Clear buffer for this file if any
        self._debounce_buffers.pop(file_path, None)
        return False

    def _process_file_change(self, bridge: DeltaGraphBridge, file_path: str,
                            old_content: str, new_content: str) -> List:
        """Process file change through bridge and return operations."""
        self._start_parsers_for({os.path.splitext(file_path)[1]})
        change = CodeChange(
            file_path=file_path,
            old_content=old_content,
            new_content=new_content,
        )
        ops = bridge.process_change(change)
        bridge._content_hashes[file_path] = _content_hash(new_content)
        self._mark_changed()
        self._record_edit(file_path, ops)
        return ops

    def _build_change_summary(self, ops: List, file_path: str, bridge: DeltaGraphBridge) -> str:
        """Build summary message for change operations.

        Includes operation count, breaking changes, and proactive warnings.
        """
        real_ops = [op for op in ops if op.node_type != "propagation"]
        msg = f"StreamRAG: {len(real_ops)} ops"

        # Surface breaking changes
        breaking = self._collect_breaking_changes(ops)
        if breaking:
            msg += " | BREAKING: " + "; ".join(breaking)

        # Proactive intelligence (when enabled)
        if os.environ.get("STREAMRAG_PROACTIVE", ""):
            warnings = self._collect_proactive_warnings(file_path, ops, bridge)
            if warnings:
                msg += " | WARNINGS: " + "; ".join(warnings)

        return msg

    def _collect_breaking_changes(self, ops: List) -> List[str]:
        """Collect breaking changes from operations.

        Returns list of formatted breaking change descriptions.
        """
        breaking = []
        for op in ops:
            if op.op_type == "remove_node" and getattr(op, 'properties', None) and op.properties.get("had_callers"):
                callers = op.properties["had_callers"]
                breaking.append(
                    f"{op.properties['name']} removed (used by {', '.join(callers[:MAX_CALLERS_DISPLAY])})"
                )
        return breaking

    def _collect_proactive_warnings(self, file_path: str, ops: List, bridge: DeltaGraphBridge) -> List[str]:
        """Collect proactive warnings (cycles, dead code).

        Returns list of warning messages.
        """
        warnings = []
        t0 = time.time()
        try:
            cycles = bridge.check_new_cycles(file_path)
            if cycles:
                warnings.append(f"Circular dep: {' -> '.join(cycles[0][:4])}")
            if time.time() - t0 < 3.0:
                dead = bridge.check_new_dead_code(file_path)
                new_adds = {op.properties.get("name") for op in ops if op.op_type == "add_node"}
                new_dead = [n for n in dead if n.name in new_adds]
                if new_dead:
                    warnings.append(f"New unused: {', '.join(n.name for n in new_dead[:MAX_CALLERS_DISPLAY])}")
        except Exception as e:
            logger.debug("Warning generation failed: %s", e)
        return warnings

    def handle_get_read_context(self, req: dict) -> dict:
        """Get context for a file Read."""
        file_path = req.get("file_path", "")
        if not file_path or not any(file_path.endswith(ext) for ext in SUPPORTED_EXTENSIONS):
            return {}

        bridge = self._ensure_bridge()
        self._maybe_auto_init()

        if bridge.graph.node_count == 0:
            return {
                "systemMessage": "[StreamRAG] No code graph yet. It will initialize on your first file edit."
            }

        # Find nodes in this file
        file_path, nodes = self._find_file_nodes(file_path, bridge)
        if not nodes:
            return {}

        # Track access in hierarchical graph
        if bridge._hierarchical:
            bridge._hierarchical.access_file(file_path)

        # Check if can use cached context
        cached_result = self._try_get_cached_context(file_path, bridge)
        if cached_result:
            return cached_result

        # Use gating to decide injection format
        msg = None
        gate_silence = False
        try:
            gate = InjectionGate(bridge.graph)
            decision = gate.should_inject_on_read(file_path)
            if not decision.should_inject:
                gate_silence = True
            elif decision.format_type == "hub":
                msg = format_hub_context(bridge, file_path, budget=decision.budget)
            elif decision.format_type == "mini":
                msg = self._build_context_message(file_path, nodes, bridge, budget=decision.budget)
        except Exception as e:
            logger.warning("Gating failed for read context, falling back: %s", e)

        # Gate says silence — respect it, inject nothing
        if gate_silence:
            return {}

        # Fallback to existing context builder (only if gating didn't produce a message)
        if msg is None:
            msg = self._build_context_message(file_path, nodes, bridge)

        result = {"systemMessage": msg}

        # Cache result if stabilizer available
        if self._context_stabilizer:
            self._last_read_context = {"file": file_path, "result": result}
        return result

    def _find_file_nodes(self, file_path: str, bridge: DeltaGraphBridge) -> tuple[str, List]:
        """Find nodes for a file, trying fuzzy matching if exact match fails.

        Returns tuple of (matched_file_path, nodes_list).
        """
        nodes = bridge.graph.get_nodes_by_file(file_path)
        if nodes:
            return file_path, nodes

        # Try fuzzy matching
        for fp in set(bridge.graph._nodes_by_file.keys()):
            if fp.endswith(file_path) or file_path.endswith(fp) or file_path in fp:
                nodes = bridge.graph.get_nodes_by_file(fp)
                return fp, nodes

        return file_path, []

    def _try_get_cached_context(self, file_path: str, bridge: DeltaGraphBridge) -> Optional[dict]:
        """Try to get cached context from stabilizer.

        Returns cached result dict if available and valid, None otherwise.
        """
        if not self._context_stabilizer:
            return None

        ctx = self._context_stabilizer.get_context(
            file_path, line=0, column=0, current_token="",
            stable_builder=lambda fp: self._build_stable_context(fp, bridge),
        )
        if not ctx.is_within_stability_window:
            return None

        # Return cached result — skip expensive context rebuild
        if self._last_read_context is not None and self._last_read_context.get("file") == file_path:
            return self._last_read_context.get("result", {})

        return None

    def _build_context_message(self, file_path: str, nodes: List, bridge: DeltaGraphBridge,
                               budget: Optional[int] = None) -> str:
        """Build context message for file read.

        Tries rich context builder, falls back to simple entity count.

        Args:
            file_path: Path to the file.
            nodes: List of graph nodes for this file.
            bridge: The DeltaGraphBridge instance.
            budget: Optional token budget override. If None, uses env var or default.
        """
        if budget is None:
            try:
                budget = int(os.environ.get("STREAMRAG_CONTEXT_BUDGET", DEFAULT_CONTEXT_BUDGET))
            except (ValueError, TypeError):
                budget = DEFAULT_CONTEXT_BUDGET
        try:
            from streamrag.agent.context_builder import get_context_for_file, format_rich_context
            context = get_context_for_file(bridge, file_path)
            return format_rich_context(context, max_chars=budget)
        except Exception as e:
            logger.warning("Context builder failed for %s: %s", file_path, e)
            basename = os.path.basename(file_path)
            entity_count = len([n for n in nodes if n.type in ("function", "class")])
            return f"[StreamRAG] {basename}: {entity_count} entities"

    def handle_classify_query(self, req: dict) -> dict:
        """Classify and optionally execute a relationship query (Explore/Grep redirect)."""
        tool_name = req.get("tool_name", "")
        tool_input = req.get("tool_input", {})

        bridge = self._ensure_bridge()
        self._maybe_auto_init()

        if bridge.graph.node_count == 0:
            return {}

        if tool_name == "Task":
            return self._handle_task_classify(tool_input, bridge)
        elif tool_name == "Grep":
            return self._handle_grep_classify(tool_input, bridge)
        return {}

    def _build_stable_context(self, fp: str, bridge: DeltaGraphBridge) -> "StableContext":
        """Build a stable context snapshot for a file.

        Extracts file-level entities (functions, classes, imports) to
        create a StableContext object for use by the context stabilizer.
        This enables caching of context across multiple reads when the
        file structure hasn't changed.

        Args:
            fp: File path
            bridge: DeltaGraphBridge instance containing the graph

        Returns:
            StableContext object with file entities and imports

        Note:
            Requires streamrag.v2.context_stabilizer to be available.
        """
        from streamrag.v2.context_stabilizer import StableContext
        file_nodes = bridge.graph.get_nodes_by_file(fp)
        entities = [n.name for n in file_nodes if n.type in ("function", "class")]
        imports = [n.name for n in file_nodes if n.type == "import"]
        return StableContext(
            file_path=fp,
            imports=imports,
            available_symbols=entities,
        )

    def _handle_task_classify(self, tool_input: dict, bridge: DeltaGraphBridge) -> dict:
        """Handle Task/Explore classification."""
        subagent_type = tool_input.get("subagent_type", "")
        if subagent_type.lower() != "explore":
            return {}

        prompt = tool_input.get("prompt", "")
        description = tool_input.get("description", "")
        if not prompt and not description:
            return {}

        from streamrag.classify import classify_explore_prompt, build_command_str

        result = classify_explore_prompt(prompt) if prompt else None
        if result is None and description:
            result = classify_explore_prompt(description)
        if result is None:
            return {}

        command, args = result
        output = self._execute_command(bridge, command, args)
        if output:
            return {"systemMessage": f"[StreamRAG] Graph context:\n{output}"}

        cmd_str = build_command_str(command, args)
        return {
            "systemMessage": f"[StreamRAG] This query can be answered from the code graph.\nRun: {cmd_str}",
        }

    def _handle_grep_classify(self, tool_input: dict, bridge: DeltaGraphBridge) -> dict:
        """Handle Grep classification."""
        pattern = tool_input.get("pattern", "")
        if not pattern:
            return {}

        from streamrag.classify import classify_grep_pattern, build_command_str, command_description

        result = classify_grep_pattern(pattern)
        if result is None:
            return {}

        command, name = result
        output = self._execute_command(bridge, command, [name])
        if output:
            return {"systemMessage": f"[StreamRAG] Graph context:\n{output}"}

        cmd_str = build_command_str(command, [name])
        desc = command_description(command)
        return {"systemMessage": f"[StreamRAG Hint] Looking for {desc} `{name}`? Try:\n  {cmd_str}"}

    def handle_classify_user_prompt(self, req: dict) -> dict:
        """Classify user prompt and return relevant graph context."""
        user_prompt = req.get("user_prompt", "")
        if not user_prompt or len(user_prompt) < 5:
            return {}

        bridge = self._ensure_bridge()
        self._maybe_auto_init()

        if bridge.graph.node_count == 0:
            return {}

        # Try classifying as a relationship query (existing path)
        query_result = self._try_classify_as_query(user_prompt, bridge)
        if query_result:
            return query_result

        # Use gating to classify the query and decide format
        try:
            gate = InjectionGate(bridge.graph)
            decision = gate.classify_query(user_prompt)

            if decision.format_type == "silence":
                return {}

            if decision.format_type == "impact":
                # Use HybridScorer if embedding index is available
                gated_result = self._try_impact_context(user_prompt, bridge, decision)
                if gated_result:
                    return gated_result

            if decision.format_type == "cluster":
                # Use SubsystemClusterer if available
                gated_result = self._try_cluster_context(user_prompt, bridge, decision)
                if gated_result:
                    return gated_result
        except Exception as e:
            logger.warning("Gating failed for user prompt, falling back: %s", e)

        # Fallback: scan for entity/file mentions in the prompt
        words = self._extract_words_from_prompt(user_prompt)
        matches = self._find_entity_matches(words, bridge)
        matches.extend(self._find_file_matches(words, bridge, matches))

        return self._format_matches_response(matches)

    def _try_impact_context(self, prompt: str, bridge: DeltaGraphBridge,
                            decision: GateDecision) -> Optional[dict]:
        """Try to build impact context using HybridScorer.

        Lazily builds the embedding index if not yet initialized.
        Returns systemMessage dict if successful, None to fall back.
        """
        if not HAS_EMBEDDINGS:
            return None
        try:
            index = self._ensure_embedding_index()
            if index is None or index.size == 0:
                return None

            scorer = HybridScorer(bridge.graph, index)
            ranked = scorer.rank_entities(prompt, top_k=5)
            if not ranked:
                return None

            node_ids = [nid for nid, _score in ranked]
            msg = format_impact_context(bridge, node_ids, budget=decision.budget)
            if msg:
                return {"systemMessage": msg}
        except Exception as e:
            logger.warning("Impact context failed: %s", e)
        return None

    def _try_cluster_context(self, prompt: str, bridge: DeltaGraphBridge,
                             decision: GateDecision) -> Optional[dict]:
        """Try to build cluster context using SubsystemClusterer.

        Lazily builds the embedding index if not yet initialized.
        Returns systemMessage dict if successful, None to fall back.
        """
        if not HAS_EMBEDDINGS:
            return None
        try:
            index = self._ensure_embedding_index()
            if index is None or self._clusterer is None:
                return None

            clusters = self._clusterer.find_clusters_for_query(prompt, index, top_k=2)
            if not clusters:
                return None

            msg = format_cluster_context(bridge, clusters, budget=decision.budget)
            if msg:
                return {"systemMessage": msg}
        except Exception as e:
            logger.warning("Cluster context failed: %s", e)
        return None

    def _try_classify_as_query(self, user_prompt: str, bridge: DeltaGraphBridge) -> Optional[dict]:
        """Try classifying prompt as a relationship query.

        Returns systemMessage dict if successful, None otherwise.
        """
        from streamrag.classify import classify_explore_prompt
        result = classify_explore_prompt(user_prompt)
        if result is None:
            return None

        command, args = result
        output = self._execute_command(bridge, command, args)
        if not output:
            return None

        # Truncate for prompt context
        if len(output) > MAX_USER_PROMPT_CONTEXT:
            output = output[:MAX_USER_PROMPT_CONTEXT] + "\n... (truncated)"
        return {"systemMessage": f"[StreamRAG] Relevant graph context:\n{output}"}

    def _extract_words_from_prompt(self, user_prompt: str) -> Set[str]:
        """Extract meaningful words from user prompt.

        Splits on delimiters and filters by length.
        """
        import re
        tokens = re.split(r'[\s,;:?!`\'"()\[\]{}]+', user_prompt)
        words = set()
        for token in tokens:
            token = token.strip('./')
            if len(token) >= 2:
                words.add(token)
        return words

    def _find_entity_matches(self, words: Set[str], bridge: DeltaGraphBridge) -> List[str]:
        """Find entity matches for words in the graph.

        Returns formatted entity info strings with callers and affected files.
        """
        matches = []
        for word in words:
            node = bridge.graph.get_node_by_name(word)
            if not node:
                continue

            cross_callers = self._get_cross_file_callers(node, bridge)
            try:
                affected = bridge.get_affected_files(node.file_path, node.name)
            except Exception as e:
                logger.debug("get_affected_files failed for %s: %s", node.name, e)
                affected = []

            info = f"{node.name} ({node.type}, {os.path.basename(node.file_path)} L{node.line_start}-{node.line_end})"
            if cross_callers:
                info += f" -- called by: {', '.join(cross_callers[:MAX_CALLERS_DISPLAY])}"
            if affected:
                aff_names = sorted(set(os.path.basename(f) for f in affected))[:MAX_AFFECTED_FILES_DISPLAY]
                info += f" -- affects: {', '.join(aff_names)}"
            matches.append(info)
        return matches

    def _get_cross_file_callers(self, node, bridge: DeltaGraphBridge) -> List[str]:
        """Get list of cross-file callers for a node.

        Returns formatted caller strings like "file.py:function_name".
        """
        incoming = bridge.graph.get_incoming_edges(node.id)
        cross_callers = []
        for e in incoming:
            src = bridge.graph.get_node(e.source_id)
            if src and src.file_path != node.file_path:
                cross_callers.append(f"{os.path.basename(src.file_path)}:{src.name}")
        return cross_callers

    def _find_file_matches(self, words: Set[str], bridge: DeltaGraphBridge, existing_matches: List[str]) -> List[str]:
        """Find file path matches for words.

        Returns formatted file info strings with affected files.
        """
        tracked_files = set(bridge.graph._nodes_by_file.keys())
        matched_entities = {m.split(' ')[0] for m in existing_matches}
        matches = []

        for word in words:
            for fp in tracked_files:
                if word in fp and word not in matched_entities:
                    affected = self._get_file_affected_files(fp, bridge)
                    if affected:
                        aff_names = sorted(set(os.path.basename(f) for f in affected))[:MAX_AFFECTED_FILES_DISPLAY]
                        matches.append(f"{fp} -- affects: {', '.join(aff_names)}")
                    else:
                        matches.append(fp)
                    break
        return matches

    def _get_file_affected_files(self, file_path: str, bridge: DeltaGraphBridge) -> Set[str]:
        """Get all files affected by entities in a file."""
        affected = set()
        for node in bridge.graph.get_nodes_by_file(file_path):
            for f in bridge.get_affected_files(file_path, node.name):
                affected.add(f)
        return affected

    def _format_matches_response(self, matches: List[str]) -> dict:
        """Format entity/file matches into a systemMessage response."""
        matches = matches[:MAX_ENTITY_MATCHES]
        if not matches:
            return {}

        lines = ["[StreamRAG] Relevant graph context:"]
        for m in matches:
            lines.append(f"  {m}")
        return {"systemMessage": "\n".join(lines)}

    def handle_get_compact_summary(self, req: dict) -> dict:
        """Get compact summary for context preservation (pre_compact)."""
        bridge = self._ensure_bridge()

        if bridge.graph.node_count == 0:
            return {}

        files: Set[str] = set()
        all_nodes = bridge.graph.get_all_nodes()
        for node in all_nodes:
            files.add(node.file_path)

        entity_counts: Dict[str, int] = {}
        for node in all_nodes:
            entity_counts[node.type] = entity_counts.get(node.type, 0) + 1

        lines = [
            f"StreamRAG Code Graph: {bridge.graph.node_count} entities, "
            f"{bridge.graph.edge_count} edges across {len(files)} files.",
        ]
        for etype, count in sorted(entity_counts.items()):
            lines.append(f"  {etype}: {count}")

        cross_file_count = 0
        cross_file_samples: List[str] = []
        for edge in bridge.graph.get_all_edges():
            src = bridge.graph.get_node(edge.source_id)
            tgt = bridge.graph.get_node(edge.target_id)
            if src and tgt and src.file_path != tgt.file_path:
                cross_file_count += 1
                if len(cross_file_samples) < MAX_CROSS_FILE_DEPS_DISPLAY:
                    cross_file_samples.append(f"{src.file_path}:{src.name} -> {tgt.file_path}:{tgt.name}")

        if cross_file_count:
            lines.append(f"Cross-file deps ({cross_file_count}):")
            for dep in cross_file_samples:
                lines.append(f"  {dep}")

        return {"systemMessage": "\n".join(lines)}

    def handle_get_session_changes(self, req: dict) -> dict:
        """Return all file changes tracked during this daemon session."""
        return {"changes": self._session_changes}

    def _execute_command(self, bridge: DeltaGraphBridge, command: str, args: list) -> Optional[str]:
        """Execute a StreamRAG query command, return output string or None."""
        scripts_dir = os.path.join(_PLUGIN_ROOT, "scripts")
        if scripts_dir not in sys.path:
            sys.path.insert(0, scripts_dir)

        from io import StringIO
        import contextlib

        try:
            if "query_graph" in sys.modules:
                qg = sys.modules["query_graph"]
            else:
                import query_graph as qg

            cmd_fn = qg.COMMANDS.get(command)
            if cmd_fn is None:
                return None

            buf = StringIO()
            with contextlib.redirect_stdout(buf):
                cmd_fn(bridge, args)

            output = buf.getvalue().strip()
            if not output:
                return None
            if len(output) > MAX_OUTPUT_LENGTH:
                output = output[:MAX_OUTPUT_LENGTH] + "\n... (truncated)"
            return output
        except Exception as e:
            logger.debug("Command execution failed: %s", e)
            return None

    def handle_start_session(self, _req: dict) -> dict:
        """Start an AI session for conflict detection."""
        if not self._session_manager:
            return {"error": "Session manager not available"}
        session = self._session_manager.start_session()
        return {
            "session_id": session.session_id,
            "base_version": session.base_version,
        }

    def handle_complete_session(self, req: dict) -> dict:
        """Complete an AI session and check for conflicts."""
        if not self._session_manager:
            return {"error": "Session manager not available"}
        session_id = req.get("session_id", "")
        if not session_id:
            return {"error": "session_id required"}
        try:
            result = self._session_manager.complete_session(session_id)
        except (KeyError, ValueError) as exc:
            return {"error": f"Invalid session: {exc}"}
        if result is None:
            return {"error": f"Session {session_id} not found"}
        return {
            "status": getattr(result, "status", "unknown"),
            "drift": getattr(result, "drift", 0),
            "can_apply": getattr(result, "can_apply", False),
            "conflicts": [
                {
                    "type": c.conflict_type.value,
                    "severity": c.severity.value,
                    "node_id": c.node_id,
                    "description": c.description,
                }
                for c in getattr(result, "conflicts", [])
            ],
        }

    async def _periodic_propagation_loop(self) -> None:
        """Drain async propagation queue periodically."""
        while True:
            await asyncio.sleep(PROPAGATION_LOOP_INTERVAL)
            try:
                if self.bridge and self.bridge._propagator:
                    if self.bridge._propagator.async_queue_size > 0:
                        self.bridge._propagator.process_async_queue(
                            max_items=5, update_fn=self.bridge._re_parse_file
                        )
                        self._dirty = True
                        self._graph_revision += 1
            except Exception as e:
                logger.warning("Propagation queue error: %s", e)

    async def _file_watch_loop(self) -> None:
        """Poll filesystem for new, modified, and deleted files periodically."""
        loop = asyncio.get_running_loop()
        consecutive_errors = 0
        scan_cost = 0.0
        while True:
            # Spend at most ~2% of one core on polling, however large the repo.
            interval = max(FILE_WATCH_INTERVAL, scan_cost * 50)
            await asyncio.sleep(min(interval * (2 ** consecutive_errors), FILE_WATCH_MAX_BACKOFF))
            if not self._initialized:
                continue
            try:
                started = time.monotonic()
                current = await loop.run_in_executor(None, self._collect_current_files)
                scan_cost = time.monotonic() - started
                self._scan_for_file_changes(current)
                consecutive_errors = 0
            except Exception as e:
                consecutive_errors += 1
                logger.warning("File watch error (attempt %d): %s", consecutive_errors, e)

    def _scan_for_file_changes(self, current_files: Optional[Dict[str, float]] = None) -> int:
        """Scan project for file changes. Returns number of files processed."""
        if not os.path.isdir(self.project_path):
            return 0

        bridge = self._ensure_bridge()
        if current_files is None:
            current_files = self._collect_current_files()

        if not self._file_watch_initialized:
            # On restart, persisted graphs may predate offline edits. Treat
            # current files as pending work rather than marking them current.
            # The bounded watcher drains this queue over subsequent cycles.
            self._file_watch_initialized = True
            self._file_mtimes = {}

        # Detect changes
        changed_files = self._detect_changed_files(current_files)
        deleted_files = self._detect_deleted_files(current_files)

        # Process changes
        changes_processed = self._process_file_modifications(changed_files, current_files, bridge)
        changes_processed += self._process_file_deletions(deleted_files, bridge)

        # Update mtime cache
        self._update_mtime_cache(changed_files, deleted_files, current_files)

        if changes_processed > 0:
            logger.info("File watcher: processed %d changes", changes_processed)

        return changes_processed

    def _collect_current_files(self) -> Dict[str, float]:
        """Walk project directory and collect current file mtimes.

        Returns dict mapping relative file paths to modification times.
        """
        current_files: Dict[str, float] = {}
        for rel_path in self._discover_files():
            try:
                current_files[rel_path] = os.path.getmtime(
                    os.path.join(self.project_path, rel_path))
            except OSError:
                continue  # Listed by git but deleted from disk
        return current_files

    def _detect_changed_files(self, current_files: Dict[str, float]) -> List[str]:
        """Detect new and modified files.

        Returns sorted list of changed files (most recent first), capped at batch size.
        """
        changed_files: List[str] = []
        for rel_path, mtime in current_files.items():
            old_mtime = self._file_mtimes.get(rel_path)
            if mtime != old_mtime:  # != also catches checkouts that restore older mtimes
                changed_files.append(rel_path)

        # Sort by mtime descending so most recently changed files are processed first
        changed_files.sort(key=lambda p: current_files.get(p, 0), reverse=True)
        return changed_files[:FILE_WATCH_BATCH_SIZE]

    def _detect_deleted_files(self, current_files: Dict[str, float]) -> List[str]:
        """Detect deleted files.

        Returns list of deleted file paths, capped at batch size.
        """
        deleted_files = set(self._file_mtimes.keys()) - set(current_files.keys())
        return list(deleted_files)[:FILE_WATCH_BATCH_SIZE]

    def _process_file_modifications(self, changed_files: List[str],
                                    current_files: Dict[str, float],
                                    bridge: DeltaGraphBridge) -> int:
        """Process modified and new files.

        Returns count of files processed.
        """
        changes_processed = 0
        for rel_path in changed_files:
            content = self._read_source(os.path.join(self.project_path, rel_path))
            if content is None or bridge._content_hashes.get(rel_path) == _content_hash(content):
                continue
            self._apply_content(rel_path, content, bridge)
            changes_processed += 1
            self._mark_changed()
        return changes_processed

    def _process_file_deletions(self, deleted_files: List[str], bridge: DeltaGraphBridge) -> int:
        """Process deleted files.

        Removes nodes from the embedding index before removing from the graph
        (node IDs must still be resolvable during embedding cleanup).

        Returns count of files processed.
        """
        for rel_path in deleted_files:
            self._remove_file_from_embedding_index(rel_path, bridge)
            bridge.remove_file(rel_path)
            self._dirty = True
            self._graph_revision += 1
        return len(deleted_files)

    def _update_mtime_cache(self, changed_files: List[str], deleted_files: List[str],
                           current_files: Dict[str, float]) -> None:
        """Update mtime cache with processed changes.

        Only updates processed files so overflow files are re-detected on next cycle.
        """
        # Update mtimes for processed changes
        for rel_path in changed_files:
            if rel_path in current_files:
                self._file_mtimes[rel_path] = current_files[rel_path]

        # Remove deleted files
        for rel_path in deleted_files:
            self._file_mtimes.pop(rel_path, None)

    def handle_rescan(self, _req: dict) -> dict:
        """Force a full project re-scan and return file count.

        Loops until all files are processed (the per-cycle cap means
        a single _scan_for_file_changes call may not cover the whole project).
        """
        if not self._file_watch_initialized:
            # First-time: run init scan so subsequent scan detects changes
            self._scan_for_file_changes()
        # Clear workspace cache so workspace changes are picked up
        from streamrag.workspace import clear_cache as clear_workspace_cache
        clear_workspace_cache()
        # Forget what was indexed so every file is parsed again
        self._file_mtimes = {}
        self._ensure_bridge()._content_hashes.clear()
        total = 0
        while True:
            pending = len(self._detect_changed_files(self._collect_current_files()))
            total += self._scan_for_file_changes()
            if not pending:
                break
        return {"files_updated": total}

    def _flush_buffered_change(self, file_path: str, buffered: dict) -> None:
        """Apply a small edit once typing pauses, using what the file says now."""
        bridge = self._ensure_bridge()
        path = os.path.join(self.project_path, buffered.get("abs_file_path") or file_path)
        content = self._read_source(path)
        if content is None or bridge._content_hashes.get(file_path) == _content_hash(content):
            return
        self._apply_content(file_path, content, bridge)
        self._mark_changed()

    async def _debounce_flush_loop(self) -> None:
        """Flush stale debounce buffers after inactivity."""
        while True:
            await asyncio.sleep(DEBOUNCE_DELAY_SECONDS)
            now = time.time()
            stale = [
                fp for fp, buf in self._debounce_buffers.items()
                if now - buf["timestamp"] > DEBOUNCE_DELAY_SECONDS
            ]
            for fp in stale:
                buf = self._debounce_buffers.pop(fp, None)
                if buf:
                    try:
                        self._flush_buffered_change(fp, buf)
                    except Exception as e:
                        logger.warning("Debounce flush error for %s: %s", fp, e)

    # ---- dispatch ---------------------------------------------------------

    HANDLERS = {
        "ping": "handle_ping",
        "get_graph_snapshot": "handle_get_graph_snapshot",
        "shutdown": "handle_shutdown",
        "call_tool": "handle_call_tool",
        "dashboard": "handle_dashboard",
        "place_matches": "handle_place_matches",
        "process_change": "handle_process_change",
        "get_read_context": "handle_get_read_context",
        "classify_query": "handle_classify_query",
        "classify_user_prompt": "handle_classify_user_prompt",
        "get_compact_summary": "handle_get_compact_summary",
        "get_session_changes": "handle_get_session_changes",
        "start_session": "handle_start_session",
        "complete_session": "handle_complete_session",
        "rescan": "handle_rescan",
    }

    def dispatch(self, request: dict) -> dict:
        """Dispatch a JSON-RPC request to the appropriate handler.

        Maps command strings to handler methods and catches exceptions to
        return error responses instead of crashing the daemon.

        Args:
            request: Dict with required key 'cmd' and optional handler-specific keys

        Returns:
            Handler response dict, or {"error": "..."} on failure

        Raises:
            No exceptions are raised; all errors are caught and returned as
            {"error": str(exception)} responses.

        Example:
            >>> daemon.dispatch({"cmd": "ping"})
            {"alive": True, "nodes": 42, "edges": 123}
            >>> daemon.dispatch({"cmd": "unknown"})
            {"error": "Unknown command: unknown"}
        """
        cmd = request.get("cmd", "")
        handler_name = self.HANDLERS.get(cmd)
        if handler_name is None:
            return {"error": f"Unknown command: {cmd}"}
        handler = getattr(self, handler_name)
        try:
            return handler(request)
        except Exception as e:
            logger.exception("Error handling %s", cmd)
            return {"error": str(e)}

    # ---- server -----------------------------------------------------------

    async def _handle_client(self, reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        """Handle a single client connection."""
        try:
            data = await asyncio.wait_for(reader.readline(), timeout=CLIENT_READ_TIMEOUT)
            if not data:
                return

            self._last_request = time.time()
            request = json.loads(data.decode())
            pending = await self._catch_up_with_disk() if request.get("cmd") in ("call_tool", "place_matches") else 0
            response = self.dispatch(request)
            if pending and "result" in response:
                response["result"] = (f"[StreamRAG is still reading {pending} changed files; "
                                      f"this answer may be incomplete.]\n{response['result']}")
            response_bytes = json.dumps(response).encode() + b"\n"
            writer.write(response_bytes)
            await writer.drain()
        except asyncio.TimeoutError:
            logger.debug("Client read timed out")
        except Exception as e:
            logger.warning("Client handler error: %s", e)
            try:
                err = json.dumps({"error": str(e)}).encode() + b"\n"
                writer.write(err)
                await writer.drain()
            except Exception as exc:
                logger.debug("Failed to send error response: %s", exc)
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass  # Connection already closed

    async def run(self) -> None:
        """Start the daemon server."""
        sock_path = get_socket_path(self.project_path)
        pid_path = get_pid_path(self.project_path)

        # Hooks and the MCP server may both launch a daemon at the same moment.
        # The lock lets exactly one survive; it is released by the OS on exit.
        lock = await self._acquire_instance_lock(pid_path + ".lock", sock_path)
        if lock is None:
            logger.info("Another daemon already serves %s", self.project_path)
            return

        if os.path.exists(sock_path):
            os.unlink(sock_path)
        with open(pid_path, "w", encoding="utf-8") as f:
            f.write(str(os.getpid()))

        self._ensure_bridge()
        # Listen first, index second: clients can then see progress instead of
        # timing out and mistaking a cold start for an empty project.
        self._indexing = True
        self._server = await asyncio.start_unix_server(self._handle_client, path=sock_path)
        os.chmod(sock_path, 0o600)
        self._index_task = asyncio.create_task(self._index_in_background())
        self._save_task = asyncio.create_task(self._periodic_save_loop())
        self._propagation_task = asyncio.create_task(self._periodic_propagation_loop())
        self._debounce_task = asyncio.create_task(self._debounce_flush_loop())
        self._file_watch_task = asyncio.create_task(self._file_watch_loop())

        logger.info("Daemon started: pid=%d socket=%s nodes=%d edges=%d",
                     os.getpid(), sock_path,
                     self.bridge.graph.node_count if self.bridge else 0,
                     self.bridge.graph.edge_count if self.bridge else 0)

        # Handle signals for clean shutdown
        loop = asyncio.get_event_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, lambda: asyncio.ensure_future(self._shutdown()))

        try:
            await self._server.serve_forever()
        except asyncio.CancelledError:
            pass
        finally:
            await self._cleanup(sock_path, pid_path)
            lock.close()

    @staticmethod
    async def _acquire_instance_lock(lock_path: str, sock_path: str):
        """Lock file held by this process, or None if another daemon is serving.

        A predecessor that is still saving on its way out holds the lock but
        no longer accepts connections; wait for it instead of giving up.
        """
        from streamrag.daemon_client import is_socket_live

        lock = open(lock_path, "w", encoding="utf-8")
        deadline = time.monotonic() + LOCK_WAIT_SECONDS
        while True:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return lock
            except OSError:
                if is_socket_live(sock_path) or time.monotonic() >= deadline:
                    lock.close()
                    return None
            await asyncio.sleep(0.05)

    async def _shutdown(self) -> None:
        """Graceful shutdown."""
        self._save_if_dirty()
        self._stop_parsers_if_unused()
        if self._server:
            self._server.close()

    async def _cleanup(self, sock_path: str, pid_path: str) -> None:
        """Clean up socket and PID files."""
        if self._save_task:
            self._save_task.cancel()
            try:
                await self._save_task
            except asyncio.CancelledError:
                pass

        for task_attr in ('_index_task', '_propagation_task', '_debounce_task', '_file_watch_task'):
            task = getattr(self, task_attr, None)
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        self._save_if_dirty()

        try:
            with open(pid_path, encoding="utf-8") as f:
                owned = f.read().strip() == str(os.getpid())
        except OSError:
            owned = False
        for path in (sock_path, pid_path) if owned else ():  # Never a successor's files
            try:
                os.unlink(path)
            except OSError:
                pass

        logger.info("Daemon stopped")


def main() -> None:
    """Entry point: python3 -m streamrag.daemon --project-path <path>"""
    import argparse

    parser = argparse.ArgumentParser(description="StreamRAG daemon server")
    parser.add_argument("--project-path", required=True, help="Project root directory")
    parser.add_argument("--log-level", default="WARNING", help="Logging level")
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper(), logging.WARNING),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    sys.setrecursionlimit(max(sys.getrecursionlimit(), RECURSION_LIMIT))
    daemon = StreamRAGDaemon(args.project_path)
    asyncio.run(daemon.run())


if __name__ == "__main__":
    main()
