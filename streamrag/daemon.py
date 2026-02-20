"""StreamRAG Daemon: persistent asyncio server keeping DeltaGraphBridge in memory.

Eliminates per-hook process spawn + JSON deserialization overhead by serving
all hook requests over a Unix domain socket.

Protocol: newline-delimited JSON requests/responses.
Socket: ~/.claude/streamrag/daemon_{project_hash}.sock
PID: ~/.claude/streamrag/daemon_{project_hash}.pid
"""

import asyncio
import hashlib
import json
import logging
import os
import signal
import sys
import time
from collections import Counter
from typing import Any, Dict, List, Optional, Set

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

logger = logging.getLogger("streamrag.daemon")

# ============================================================================
# Constants: Magic numbers extracted for maintainability
# ============================================================================

# Auto-initialization timeouts and limits
AUTO_INIT_TIMEOUT_SECONDS: float = 7.0  # Max time for auto-init discovery (balance: quick enough for IDE, long enough for medium projects)
AUTO_INIT_MAX_FILES: int = 200  # Max files to process during auto-init (prevents blocking on huge repos)
AUTO_INIT_BATCH_SIZE: int = 20  # Files per batch during auto-init (allows progress reporting)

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
        self._initialized = False
        self._save_task: Optional[asyncio.Task] = None
        self._server: Optional[asyncio.AbstractServer] = None
        self._cleanup_counter = 0
        self._parser_manager = ParserDaemonManager(project_root=_PLUGIN_ROOT)
        # V2 integration
        self._debounce_buffers: Dict[str, dict] = {}  # file -> {content, timestamp}
        self._context_stabilizer = None  # Set in _load_or_create_bridge
        self._session_manager = None  # Set in _load_or_create_bridge
        self._propagation_task: Optional[asyncio.Task] = None

        # File watcher state
        self._file_mtimes: Dict[str, float] = {}  # file_path -> last mtime
        self._file_watch_task: Optional[asyncio.Task] = None
        self._file_watch_initialized: bool = False

    # ---- lifecycle --------------------------------------------------------

    def _load_or_create_bridge(self) -> DeltaGraphBridge:
        """Load existing state or create fresh bridge."""
        bridge = None
        if not is_state_stale(self.project_path):
            bridge = load_project_state(self.project_path)
        if bridge is None:
            bridge = DeltaGraphBridge(extractor_registry=self.registry)
        if bridge._registry is None:
            bridge._registry = self.registry

        # Enable versioned graph
        if bridge._versioned is None:
            try:
                from streamrag.v2.versioned_graph import VersionedGraph
                bridge._versioned = VersionedGraph(bridge.graph)
            except ImportError:
                pass

        # Enable hierarchical graph + propagator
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

        # Enable context stabilizer
        try:
            from streamrag.v2.context_stabilizer import AdaptiveContextStabilizer
            self._context_stabilizer = AdaptiveContextStabilizer()
        except ImportError:
            pass

        # Enable session manager (requires versioned graph)
        if bridge._versioned:
            try:
                from streamrag.v2.versioned_graph import AISessionManager
                self._session_manager = AISessionManager(bridge._versioned)
            except ImportError:
                pass

        return bridge

    def _ensure_bridge(self) -> DeltaGraphBridge:
        """Get or lazily create the bridge."""
        if self.bridge is None:
            self.bridge = self._load_or_create_bridge()
        return self.bridge

    def _maybe_auto_init(self, max_files: int = AUTO_INIT_MAX_FILES, timeout_s: float = AUTO_INIT_TIMEOUT_SECONDS) -> None:
        """Auto-initialize graph from project directory (idempotent)."""
        if self._initialized:
            return

        bridge = self._ensure_bridge()
        tracked = bridge._tracked_files or set(bridge._file_contents.keys())

        # Skip if already populated
        if len(tracked) >= max_files and bridge.graph.node_count > 0:
            self._initialized = True
            return

        if not os.path.isdir(self.project_path):
            self._initialized = True
            return

        supported_count = 0
        new_count = 0
        start = time.time()

        for root, dirs, files in os.walk(self.project_path):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
            for fname in files:
                if not self.registry.can_handle(fname):
                    continue
                supported_count += 1
                if supported_count > max_files:
                    break
                fpath = os.path.join(root, fname)
                rel_path = os.path.relpath(fpath, self.project_path)
                if rel_path in tracked:
                    continue
                if time.time() - start > timeout_s:
                    break
                try:
                    with open(fpath, "r") as f:
                        content = f.read()
                except (IOError, UnicodeDecodeError):
                    continue
                change = CodeChange(file_path=rel_path, old_content="", new_content=content)
                bridge.process_change(change)
                new_count += 1
            else:
                continue
            break

        if new_count > 0:
            self._dirty = True

        self._initialized = True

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
                bridge.remove_file(file_path)
                self._dirty = True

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
        while True:
            await asyncio.sleep(SAVE_INTERVAL_S)
            self._save_if_dirty()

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
        }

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
        if self._server:
            self._server.close()
        return {"ok": True}

    def handle_process_change(self, req: dict) -> dict:
        """Process a file change (Edit/Write/MultiEdit)."""
        file_path = req.get("file_path", "")
        abs_file_path = req.get("abs_file_path", "") or file_path
        project_path = req.get("project_path", self.project_path)

        if not file_path:
            return {}

        # Check if supported
        if not self.registry.can_handle(file_path):
            return {}

        bridge = self._ensure_bridge()

        # Normalize to relative path
        if os.path.isabs(file_path) and project_path:
            try:
                rel = os.path.relpath(file_path, project_path)
                if not rel.startswith(".."):
                    file_path = rel
            except ValueError:
                pass

        # Auto-init on first change
        self._maybe_auto_init()

        # Cleanup deleted files periodically
        self._cleanup_deleted_files()

        # Get old content from cache
        old_content = bridge._file_contents.get(file_path, "")

        # Read new content from disk
        read_path = abs_file_path if os.path.isabs(abs_file_path) else os.path.join(self.project_path, file_path)
        try:
            with open(read_path, "r") as f:
                new_content = f.read()
        except (IOError, OSError):
            return {}

        # Debounce: classify change tier
        try:
            from streamrag.v2.debouncer import DebounceTier
            tier = self._classify_change_tier(old_content, new_content)
            now = time.time()
            if tier < DebounceTier.STATEMENT:
                # Buffer this change
                self._debounce_buffers[file_path] = {
                    "new_content": new_content,
                    "old_content": old_content,
                    "timestamp": now,
                    "abs_file_path": abs_file_path,
                    "project_path": project_path,
                }
                return {}
            else:
                # Clear buffer for this file if any
                self._debounce_buffers.pop(file_path, None)
        except ImportError:
            pass  # Debouncer not available, process immediately

        change = CodeChange(
            file_path=file_path,
            old_content=old_content,
            new_content=new_content,
        )
        ops = bridge.process_change(change)
        self._dirty = True

        if not ops:
            return {}

        # Build minimal summary
        real_ops = [op for op in ops if op.node_type != "propagation"]
        msg = f"StreamRAG: {len(real_ops)} ops"

        # Surface breaking changes
        breaking = []
        for op in ops:
            if op.op_type == "remove_node" and op.properties.get("had_callers"):
                callers = op.properties["had_callers"]
                breaking.append(
                    f"{op.properties['name']} removed (used by {', '.join(callers[:MAX_CALLERS_DISPLAY])})"
                )
        if breaking:
            msg += " | BREAKING: " + "; ".join(breaking)

        # Proactive intelligence (when enabled)
        if os.environ.get("STREAMRAG_PROACTIVE", ""):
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
            except Exception:
                pass
            if warnings:
                msg += " | WARNINGS: " + "; ".join(warnings)

        # Invalidate context stabilizer cache
        if self._context_stabilizer:
            self._context_stabilizer.invalidate()

        return {"systemMessage": msg}

    def handle_get_read_context(self, req: dict) -> dict:
        """Get context for a file Read."""
        file_path = req.get("file_path", "")
        if not file_path:
            return {}

        if not any(file_path.endswith(ext) for ext in SUPPORTED_EXTENSIONS):
            return {}

        bridge = self._ensure_bridge()
        self._maybe_auto_init()

        if bridge.graph.node_count == 0:
            return {
                "systemMessage": "[StreamRAG] No code graph yet. It will initialize on your first file edit."
            }

        # Find nodes in this file
        nodes = bridge.graph.get_nodes_by_file(file_path)
        if not nodes:
            for fp in set(n.file_path for n in bridge.graph._nodes.values()):
                if fp.endswith(file_path) or file_path.endswith(fp) or file_path in fp:
                    nodes = bridge.graph.get_nodes_by_file(fp)
                    file_path = fp
                    break

        if not nodes:
            return {}

        # Track access in hierarchical graph
        if bridge._hierarchical:
            bridge._hierarchical.access_file(file_path)

        # Use context stabilizer if available
        if self._context_stabilizer:
            ctx = self._context_stabilizer.get_context(
                file_path, line=0, column=0, current_token="",
                stable_builder=lambda fp: self._build_stable_context(fp, bridge),
            )
            if ctx.is_within_stability_window:
                # Return cached result — skip expensive context rebuild
                if hasattr(self, '_last_read_context') and self._last_read_context.get("file") == file_path:
                    return self._last_read_context.get("result", {})

        budget = int(os.environ.get("STREAMRAG_CONTEXT_BUDGET", str(DEFAULT_CONTEXT_BUDGET)))
        try:
            from streamrag.agent.context_builder import get_context_for_file, format_rich_context
            context = get_context_for_file(bridge, file_path)
            msg = format_rich_context(context, max_chars=budget)
        except Exception:
            basename = os.path.basename(file_path)
            entity_count = len([n for n in nodes if n.type in ("function", "class")])
            msg = f"[StreamRAG] {basename}: {entity_count} entities"

        result = {"systemMessage": msg}
        if self._context_stabilizer:
            self._last_read_context = {"file": file_path, "result": result}
        return result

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

    def _build_stable_context(self, fp: str, bridge: DeltaGraphBridge):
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

        # Try classifying as a relationship query
        from streamrag.classify import classify_explore_prompt
        result = classify_explore_prompt(user_prompt)
        if result is not None:
            command, args = result
            output = self._execute_command(bridge, command, args)
            if output:
                # Truncate for prompt context
                if len(output) > MAX_USER_PROMPT_CONTEXT:
                    output = output[:MAX_USER_PROMPT_CONTEXT] + "\n... (truncated)"
                return {"systemMessage": f"[StreamRAG] Relevant graph context:\n{output}"}

        # Scan for entity/file mentions in the prompt
        import re
        tokens = re.split(r'[\s,;:?!`\'"()\[\]{}]+', user_prompt)
        words = set()
        for token in tokens:
            token = token.strip('./')
            if len(token) >= 2:
                words.add(token)

        matches = []
        for word in words:
            node = bridge.graph.get_node_by_name(word)
            if node:
                incoming = bridge.graph.get_incoming_edges(node.id)
                cross_callers = []
                for e in incoming:
                    src = bridge.graph.get_node(e.source_id)
                    if src and src.file_path != node.file_path:
                        cross_callers.append(f"{os.path.basename(src.file_path)}:{src.name}")

                affected = bridge.get_affected_files(node.file_path, node.name)

                info = f"{node.name} ({node.type}, {os.path.basename(node.file_path)} L{node.line_start}-{node.line_end})"
                if cross_callers:
                    info += f" -- called by: {', '.join(cross_callers[:MAX_CALLERS_DISPLAY])}"
                if affected:
                    aff_names = sorted(set(os.path.basename(f) for f in affected))[:MAX_AFFECTED_FILES_DISPLAY]
                    info += f" -- affects: {', '.join(aff_names)}"
                matches.append(info)

        # Check for file path mentions
        tracked_files = set()
        for node in bridge.graph.get_all_nodes():
            tracked_files.add(node.file_path)

        for word in words:
            for fp in tracked_files:
                if word in fp and word not in [m.split(' ')[0] for m in matches]:
                    affected = set()
                    for node in bridge.graph.get_nodes_by_file(fp):
                        for f in bridge.get_affected_files(fp, node.name):
                            affected.add(f)
                    if affected:
                        aff_names = sorted(set(os.path.basename(f) for f in affected))[:MAX_AFFECTED_FILES_DISPLAY]
                        matches.append(f"{fp} -- affects: {', '.join(aff_names)}")
                    else:
                        matches.append(fp)
                    break

        matches = matches[:MAX_ENTITY_MATCHES]
        if matches:
            lines = ["[StreamRAG] Relevant graph context:"]
            for m in matches:
                lines.append(f"  {m}")
            return {"systemMessage": "\n".join(lines)}

        return {}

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

        cross_file = []
        for edge in bridge.graph.get_all_edges():
            src = bridge.graph.get_node(edge.source_id)
            tgt = bridge.graph.get_node(edge.target_id)
            if src and tgt and src.file_path != tgt.file_path:
                cross_file.append(f"{src.file_path}:{src.name} -> {tgt.file_path}:{tgt.name}")

        if cross_file:
            lines.append(f"Cross-file deps ({len(cross_file)}):")
            for dep in cross_file[:MAX_CROSS_FILE_DEPS_DISPLAY]:
                lines.append(f"  {dep}")

        return {"systemMessage": "\n".join(lines)}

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
        except Exception:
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
        result = self._session_manager.complete_session(session_id)
        return {
            "status": result.status,
            "drift": result.drift,
            "can_apply": result.can_apply,
            "conflicts": [
                {
                    "type": c.conflict_type.value,
                    "severity": c.severity.value,
                    "node_id": c.node_id,
                    "description": c.description,
                }
                for c in result.conflicts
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
            except Exception as e:
                logger.debug("Propagation queue error: %s", e)

    async def _file_watch_loop(self) -> None:
        """Poll filesystem for new, modified, and deleted files periodically."""
        consecutive_errors = 0
        while True:
            interval = min(FILE_WATCH_INTERVAL * (2 ** consecutive_errors), FILE_WATCH_MAX_BACKOFF)
            await asyncio.sleep(interval)
            try:
                self._scan_for_file_changes()
                consecutive_errors = 0
            except Exception as e:
                consecutive_errors += 1
                logger.debug("File watch error (attempt %d): %s", consecutive_errors, e)

    def _scan_for_file_changes(self) -> int:
        """Scan project for file changes. Returns number of files processed."""
        if not os.path.isdir(self.project_path):
            return 0

        bridge = self._ensure_bridge()
        current_files: Dict[str, float] = {}
        changes_processed = 0

        for root, dirs, files in os.walk(self.project_path):
            dirs[:] = [d for d in dirs if not d.startswith(".") and d not in SKIP_DIRS]
            for fname in files:
                if not self.registry.can_handle(fname):
                    continue
                fpath = os.path.join(root, fname)
                rel_path = os.path.relpath(fpath, self.project_path)
                try:
                    mtime = os.path.getmtime(fpath)
                except OSError:
                    continue
                current_files[rel_path] = mtime

        if not self._file_watch_initialized:
            # First scan: just populate the mtime cache, don't process
            self._file_mtimes = current_files
            self._file_watch_initialized = True
            return 0

        # Detect new and modified files
        changed_files: List[str] = []
        for rel_path, mtime in current_files.items():
            old_mtime = self._file_mtimes.get(rel_path)
            if old_mtime is None or mtime > old_mtime:
                changed_files.append(rel_path)

        # Detect deleted files
        deleted_files = set(self._file_mtimes.keys()) - set(current_files.keys())

        # Sort by mtime descending so most recently changed files are processed first
        changed_files.sort(key=lambda p: current_files.get(p, 0), reverse=True)

        # Cap file changes per cycle to avoid blocking
        capped_changes = changed_files[:FILE_WATCH_BATCH_SIZE]
        capped_deletes = list(deleted_files)[:FILE_WATCH_BATCH_SIZE]

        # Process modifications and additions
        for rel_path in capped_changes:
            fpath = os.path.join(self.project_path, rel_path)
            try:
                with open(fpath, "r") as f:
                    new_content = f.read()
            except (IOError, UnicodeDecodeError):
                continue

            old_content = bridge._file_contents.get(rel_path, "")
            change = CodeChange(
                file_path=rel_path,
                old_content=old_content,
                new_content=new_content,
            )
            bridge.process_change(change)
            changes_processed += 1
            self._dirty = True

        # Process deletions (capped)
        for rel_path in capped_deletes:
            bridge.remove_file(rel_path)
            changes_processed += 1
            self._dirty = True

        # Update mtime cache: only update processed files so overflow files
        # are re-detected on the next cycle
        processed_set = set(capped_changes)
        for rel_path in processed_set:
            if rel_path in current_files:
                self._file_mtimes[rel_path] = current_files[rel_path]
        for rel_path in capped_deletes:
            self._file_mtimes.pop(rel_path, None)
        # Add mtimes for unchanged files (new files not in changed list)
        for rel_path, mtime in current_files.items():
            if rel_path not in self._file_mtimes and rel_path not in changed_files:
                self._file_mtimes[rel_path] = mtime

        if changes_processed > 0:
            logger.info("File watcher: processed %d changes", changes_processed)

        return changes_processed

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
        # Clear mtimes so all files appear "changed" on next scan
        self._file_mtimes = {}
        total = 0
        while True:
            count = self._scan_for_file_changes()
            total += count
            if count == 0:
                break
        return {"files_updated": total}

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
                        bridge = self._ensure_bridge()
                        old_content = bridge._file_contents.get(fp, buf["old_content"])
                        change = CodeChange(
                            file_path=fp,
                            old_content=old_content,
                            new_content=buf["new_content"],
                        )
                        bridge.process_change(change)
                        self._dirty = True
                    except Exception as e:
                        logger.debug("Debounce flush error: %s", e)

    # ---- dispatch ---------------------------------------------------------

    HANDLERS = {
        "ping": "handle_ping",
        "shutdown": "handle_shutdown",
        "process_change": "handle_process_change",
        "get_read_context": "handle_get_read_context",
        "classify_query": "handle_classify_query",
        "classify_user_prompt": "handle_classify_user_prompt",
        "get_compact_summary": "handle_get_compact_summary",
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

            request = json.loads(data.decode())
            response = self.dispatch(request)
            response_bytes = json.dumps(response).encode() + b"\n"
            writer.write(response_bytes)
            await writer.drain()
        except asyncio.TimeoutError:
            pass
        except Exception as e:
            try:
                err = json.dumps({"error": str(e)}).encode() + b"\n"
                writer.write(err)
                await writer.drain()
            except Exception:
                pass
        finally:
            writer.close()
            try:
                await writer.wait_closed()
            except Exception:
                pass

    async def run(self) -> None:
        """Start the daemon server."""
        sock_path = get_socket_path(self.project_path)
        pid_path = get_pid_path(self.project_path)

        # Clean up stale socket
        if os.path.exists(sock_path):
            os.unlink(sock_path)

        # Write PID
        with open(pid_path, "w") as f:
            f.write(str(os.getpid()))

        # Pre-load bridge
        self._ensure_bridge()
        self._maybe_auto_init()

        # Start native parser daemons
        for lang in ("typescript", "rust", "java"):
            try:
                self._parser_manager.ensure_running(lang)
            except Exception as exc:
                logger.debug("Failed to start %s daemon: %s", lang, exc)

        self._server = await asyncio.start_unix_server(self._handle_client, path=sock_path)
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

    async def _shutdown(self) -> None:
        """Graceful shutdown."""
        self._save_if_dirty()
        self._parser_manager.stop_all()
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

        for task_attr in ('_propagation_task', '_debounce_task', '_file_watch_task'):
            task = getattr(self, task_attr, None)
            if task:
                task.cancel()
                try:
                    await task
                except asyncio.CancelledError:
                    pass

        self._save_if_dirty()

        for path in (sock_path, pid_path):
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

    daemon = StreamRAGDaemon(args.project_path)
    asyncio.run(daemon.run())


if __name__ == "__main__":
    main()
