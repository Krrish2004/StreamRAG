"""DeltaGraphBridge: Main pipeline for incremental graph updates."""

import gc
import hashlib
import logging
import os
from collections import defaultdict, deque
from typing import Iterator, Dict, List, Optional, Set, Tuple

from streamrag.bridge.js_modules import JsModules, is_js
from streamrag.extractor import extract
from streamrag.graph import LiquidGraph
from streamrag.models import (
    ASTEntity, BUILTINS, COMMON_ATTR_METHODS, SUPPORTED_EXTENSIONS,
    STDLIB_MODULES, KNOWN_EXTERNAL_PACKAGES,
    NODE_STDLIB_MODULES, KNOWN_RUST_CRATES, JAVA_EXTERNAL_PREFIXES,
    CodeChange, GraphEdge, GraphNode, GraphOperation,
    _is_test_file,
)
from streamrag.languages.builtins import (
    TS_BUILTINS, RUST_BUILTINS, CPP_BUILTINS, C_BUILTINS, JAVA_BUILTINS,
    REACT_HOOKS, REACT_BUILTINS,
)

try:  # Optional: hooks run under the bare system interpreter.
    import psutil
except ImportError:
    psutil = None

logger = logging.getLogger(__name__)

MAX_FILE_CONTENTS = 500  # Max files to cache full content for

# Language-specific builtins indexed by file extension.
_LANG_BUILTINS = {
    ".ts": TS_BUILTINS, ".tsx": TS_BUILTINS | REACT_BUILTINS | REACT_HOOKS,
    ".js": TS_BUILTINS, ".jsx": TS_BUILTINS | REACT_BUILTINS | REACT_HOOKS,
    ".mjs": TS_BUILTINS, ".cjs": TS_BUILTINS,
    ".rs": RUST_BUILTINS,
    ".cpp": CPP_BUILTINS, ".cc": CPP_BUILTINS, ".cxx": CPP_BUILTINS,
    ".hpp": CPP_BUILTINS, ".hh": CPP_BUILTINS, ".hxx": CPP_BUILTINS,
    ".h": CPP_BUILTINS | C_BUILTINS,
    ".c": C_BUILTINS,
    ".java": JAVA_BUILTINS,
}


def _path_similarity(file_a: str, file_b: str) -> int:
    """Score how similar two file paths are by shared directory prefix."""
    parts_a = file_a.split("/")
    parts_b = file_b.split("/")
    shared = 0
    for a, b in zip(parts_a, parts_b):
        if a == b:
            shared += 1
        else:
            break
    return shared


def _generate_node_id(file_path: str, entity_type: str, name: str) -> str:
    """Deterministic node ID: SHA256("{file_path}:{entity_type}:{name}")[:16]."""
    raw = f"{file_path}:{entity_type}:{name}"
    return hashlib.sha256(raw.encode()).hexdigest()[:16]


RESOLVE_BATCH_NODES = 200


def content_hash(content: str) -> str:
    return hashlib.sha256(content.encode("utf-8", "surrogatepass")).hexdigest()[:16]


class DeltaGraphBridge:
    """Orchestrates incremental graph updates from code changes.

    Pipeline: semantic gate -> delta computation -> removals (first!) ->
    additions -> modifications -> two-pass edge resolution -> cache updates.
    """

    def __init__(self, graph: Optional[LiquidGraph] = None,
                 extractor_registry: Optional["ExtractorRegistry"] = None,
                 versioned: bool = False,
                 memory_limit_mb: int = 2048,
                 batch_size: int = 100) -> None:
        """Initialize delta graph bridge (original implementation).

        Args:
            graph: Optional LiquidGraph (creates new if None)
            extractor_registry: Optional extractor registry
            versioned: Enable version tracking (default False)
            memory_limit_mb: Memory limit in MB (default 2048)
            batch_size: Batch size for processing (default 100)
        """
        self.graph = graph or LiquidGraph()
        self._file_contents: Dict[str, str] = {}
        self._tracked_files: Set[str] = set()
        self._dependency_index: Dict[str, Set[str]] = defaultdict(set)
        self._module_file_index: Dict[str, str] = {}  # "api.auth.service" → "api/auth/service.py"
        self._module_file_collisions: Set[str] = set()  # short names with ambiguous mappings
        self._latest_entities: List[ASTEntity] = []
        self._last_confidence: str = "none"
        self._resolution_stats: Dict[str, int] = {
            "total_attempted": 0,
            "resolved": 0,
            "ambiguous": 0,
            "to_test_file": 0,
            "external_skipped": 0,
        }
        self._registry = extractor_registry
        # file -> called names it contributes to _dependency_index
        self._file_dep_names: Dict[str, Set[str]] = {}
        # Absolute project root, used to re-read files given relative paths
        self.project_root: str = ""
        # While True, process_change only adds nodes; resolve_all_edges links them
        self._bulk_loading: bool = False
        # file -> hash of the indexed content, so unchanged files are skipped
        self._content_hashes: Dict[str, str] = {}
        # Top-level names importable from this project; these are never treated
        # as external even if a well-known package or stdlib module shares them
        self._local_packages: Set[str] = set()

        # Memory monitoring
        self._memory_limit_mb = memory_limit_mb

        # Batching
        self._batch_size = batch_size

        # V2 components (opt-in)
        self._op_log: List = []  # List of V2 GraphOp objects
        self._last_batch = None  # Optional OperationBatch from last process_change
        self._op_log_mark: int = 0  # Track batch boundaries in _op_log

        # VersionedGraph: tracks per-file versions and operation history
        self._versioned = None
        if versioned:
            from streamrag.v2.versioned_graph import VersionedGraph
            self._versioned = VersionedGraph(self.graph)

        # HierarchicalGraph + BoundedPropagator (set externally after init)
        self._hierarchical = None
        self._propagator = None
        self._propagating: bool = False  # recursion guard for propagation
        # SemanticPath cache: file_path -> List[SemanticPath]
        self._semantic_paths: Dict[str, list] = {}
        self._imported_files_cache: Optional[Dict[str, Set[str]]] = None

        # Similarity scorer for cross-file candidate ranking (lazy init)
        self._similarity_scorer = None

        # Convention resolver registry for cross-language resolution (lazy init)
        self._convention_registry = None

        # LLM-guided edge resolution
        self._ambiguous_edges: List[Dict] = []
        self._resolution_cache: Dict[str, str] = {}  # "file:name" -> resolved_node_id
        self._js = JsModules(self)
        # Transient context set by callers before _find_target_node calls
        self._resolve_context: Optional[Dict] = None  # {"source_id", "source_name", "edge_type"}

    def _get_module_file(self, module: str) -> Optional[str]:
        """Look up a module in the file index, returning None for ambiguous collisions."""
        if module in self._module_file_collisions:
            return None
        return self._module_file_index.get(module)

    @property
    def version(self) -> int:
        """Current graph version (0 if versioning disabled)."""
        return self._versioned.version if self._versioned else 0

    @property
    def _extractor_registry(self) -> "ExtractorRegistry":
        """Get or create extractor registry lazily.

        Returns:
            ExtractorRegistry instance
        """
        if self._registry is None:
            from streamrag.languages.registry import create_default_registry
            self._registry = create_default_registry()
        return self._registry

    def get_file_content(self, file_path: str) -> str:
        """Get the cached content for a file.

        Args:
            file_path: Path to the file

        Returns:
            Cached file content, or empty string if not cached
        """
        return self._file_contents.get(file_path, "")

    def get_memory_usage(self) -> float:
        """Get current memory usage in MB.

        Returns:
            Current memory usage in megabytes
        """
        if psutil is None:
            return 0.0
        return psutil.Process().memory_info().rss / 1024 / 1024

    def _is_near_memory_limit(self, threshold: float = 0.9) -> bool:
        """Check if memory usage is near the configured limit.

        Args:
            threshold: Fraction of memory_limit_mb to consider "near" (default 0.9 = 90%)

        Returns:
            True if current memory usage >= threshold * memory_limit_mb
        """
        current_mb = self.get_memory_usage()
        return current_mb >= (self._memory_limit_mb * threshold)

    def process_file_addition(self, file_path: str) -> List["GraphOperation"]:
        """Process a new file being added to the graph.

        Args:
            file_path: Path to the file to process

        Returns:
            List of GraphOperations from processing the file
        """
        # Read file content
        with open(file_path, 'r', encoding='utf-8', errors='ignore') as f:
            new_content = f.read()

        # Process as a change with empty old content
        from streamrag.models import CodeChange
        change = CodeChange(
            file_path=file_path,
            old_content="",
            new_content=new_content
        )
        return self.process_change(change)

    def process_files_batched(self, file_paths: List[str], show_progress: bool = False) -> int:
        """Process multiple files in batches with memory management.

        Handles all languages supported by the extractor registry
        (Python, TypeScript, JavaScript, Rust, C, C++, Java).

        Args:
            file_paths: List of file paths to process
            show_progress: Whether to print progress updates

        Returns:
            int: Number of files successfully processed
        """
        total = len(file_paths)
        processed = 0

        for i in range(0, total, self._batch_size):
            batch = file_paths[i:i + self._batch_size]

            # Check memory before processing batch
            if self._is_near_memory_limit():
                memory_mb = self.get_memory_usage()
                logger.info("Memory usage: %.1fMB / %dMB — running GC",
                            memory_mb, self._memory_limit_mb)
                gc.collect()

            # Process batch
            for file_path in batch:
                try:
                    if self._extractor_registry.can_handle(file_path):
                        self.process_file_addition(file_path)
                        processed += 1
                except Exception as e:
                    logger.debug("SKIP %s: %s", file_path, e)

            # Show progress every 5 batches
            if show_progress and ((i // self._batch_size) + 1) % 5 == 0:
                progress = (i + len(batch)) / total * 100
                logger.info("Progress: %.1f%% (%d/%d files)",
                            progress, i + len(batch), total)

        return processed

    def process_directory(self, directory: str, show_progress: bool = True) -> int:
        """Process all supported source files in a directory.

        Discovers and processes files for all languages supported by the
        extractor registry (Python, TypeScript, JavaScript, Rust, C, C++, Java).

        Args:
            directory: Path to directory to process
            show_progress: Whether to show progress updates

        Returns:
            int: Number of files processed
        """
        from streamrag.models import SUPPORTED_EXTENSIONS

        files = []
        for root, dirs, filenames in os.walk(directory):
            # Skip common ignore directories
            dirs[:] = [d for d in dirs if d not in {
                'node_modules', '.git', '__pycache__', '.venv', 'venv',
                '.pytest_cache', '.mypy_cache', 'build', 'dist',
                '.next', '.nuxt', 'target', 'out', '.turbo',
            }]

            for filename in filenames:
                if any(filename.endswith(ext) for ext in SUPPORTED_EXTENSIONS):
                    files.append(os.path.join(root, filename))

        if show_progress:
            logger.info("Found %d source files", len(files))

        return self.process_files_batched(files, show_progress=show_progress)

    def _extract(self, source: str, file_path: str = "",
                  shadow_fallback: bool = False) -> List[ASTEntity]:
        """Extract entities using the appropriate language extractor.

        For Python files, falls back to ShadowAST when the primary extractor
        returns empty on non-empty source (broken/incomplete code).
        Shadow fallback is opt-in to preserve is_semantic_change() behavior.
        """
        if file_path:
            ext = self._extractor_registry.get_extractor(file_path)
            if ext is not None:
                python_extractor = getattr(ext, "_extractor", None)
                if python_extractor is not None:
                    python_extractor.local_packages = self._local_packages
                result = ext.extract(source, file_path)
                if not result and shadow_fallback and source.strip() and file_path.endswith((".py", ".pyi")):
                    return self._shadow_extract(source)
                # Dual extraction: SemanticPaths for Python files
                if file_path.endswith((".py", ".pyi")) and result:
                    try:
                        from streamrag.v2.semantic_path import ScopeAwareExtractor
                        sem_ext = ScopeAwareExtractor(file_path)
                        self._semantic_paths[file_path] = sem_ext.extract(
                            source, file_path, python_extractor.take_tree() if python_extractor else None)
                    except (ImportError, Exception):
                        pass
                return result
        # Fallback to original Python extractor
        result = extract(source)
        if not result and shadow_fallback and source.strip():
            return self._shadow_extract(source)
        return result

    def _shadow_extract(self, source: str) -> List[ASTEntity]:
        """Fallback extraction using ShadowAST for broken Python code."""
        try:
            from streamrag.v2.shadow_ast import ShadowAST
            regions = ShadowAST().parse(source)
            entities = []
            for region in regions:
                for entity in region.entities:
                    # Tag shadow-extracted entities for auto-replacement on next successful parse
                    if not entity.signature_hash.startswith("shadow:"):
                        entity.signature_hash = f"shadow:{entity.signature_hash}"
                    entities.append(entity)
            return entities
        except Exception:
            return []

    def is_semantic_change(self, old_content: str, new_content: str,
                           file_path: str = "") -> bool:
        """Check if two versions differ semantically (not just whitespace/comments).

        If new content has a syntax error, this is NOT a semantic change
        (we don't create ghost nodes from broken code).

        Caches extraction results in _last_extraction for reuse by compute_delta.
        """
        old_entities = self._extract(old_content, file_path)
        new_entities = self._extract(new_content, file_path)

        # Cache for reuse in compute_delta (avoids double extraction)
        self._last_extraction = (old_content, new_content, file_path, old_entities, new_entities)
        self._latest_entities = new_entities

        # If new content fails to parse (SyntaxError), treat as non-semantic
        if new_content.strip() and not new_entities and old_entities:
            return False

        old_sigs = {(e.name, e.signature_hash) for e in old_entities}
        new_sigs = {(e.name, e.signature_hash) for e in new_entities}
        return old_sigs != new_sigs

    def compute_delta(
        self, file_path: str, old_content: str, new_content: str
    ) -> Tuple[List[ASTEntity], List[ASTEntity], List[ASTEntity]]:
        """Compute (added, removed, modified) entities between two file versions.

        Includes rename detection via entity_type + position_overlap + structure_hash.
        """
        # Reuse cached extraction from is_semantic_change if available
        cached = getattr(self, '_last_extraction', None)
        if (cached and cached[0] is old_content
                and cached[1] is new_content and cached[2] == file_path):
            old_entities = cached[3]
            new_entities = self._extract(new_content, file_path, shadow_fallback=True) if not cached[4] else cached[4]
            self._last_extraction = None
        else:
            old_entities = self._extract(old_content, file_path, shadow_fallback=True)
            new_entities = self._extract(new_content, file_path, shadow_fallback=True)

        self._latest_entities = new_entities

        # Key by (name, entity_type) to handle duplicate names across types
        old_map: Dict[Tuple[str, str], ASTEntity] = {
            (e.name, e.entity_type): e for e in old_entities
        }
        new_map: Dict[Tuple[str, str], ASTEntity] = {
            (e.name, e.entity_type): e for e in new_entities
        }

        old_keys = set(old_map.keys())
        new_keys = set(new_map.keys())

        potentially_removed = old_keys - new_keys
        potentially_added = new_keys - old_keys

        # Rename detection
        renamed: List[ASTEntity] = []
        matched_added: Set[Tuple[str, str]] = set()

        for old_key in list(potentially_removed):
            old_entity = old_map[old_key]
            for new_key in list(potentially_added - matched_added):
                new_entity = new_map[new_key]
                if (
                    old_entity.entity_type == new_entity.entity_type
                    and self._positions_overlap(old_entity, new_entity)
                    and old_entity.structure_hash == new_entity.structure_hash
                ):
                    # It's a rename
                    new_entity.old_name = old_entity.name
                    renamed.append(new_entity)
                    matched_added.add(new_key)
                    potentially_removed.discard(old_key)
                    break

        potentially_added -= matched_added

        # Actual results
        added = [new_map[k] for k in potentially_added]
        removed = [old_map[k] for k in potentially_removed]

        # Modification detection
        modified: List[ASTEntity] = []
        common_keys = old_keys & new_keys
        for key in common_keys:
            if old_map[key].signature_hash != new_map[key].signature_hash:
                modified.append(new_map[key])

        # Renames are appended to modified
        modified.extend(renamed)

        return added, removed, modified

    def process_change(self, change: CodeChange) -> List[GraphOperation]:
        """Main pipeline: process a code change and return graph operations.

        1. Semantic gate
        2. Compute delta
        3. Process removals (first!)
        4. Process additions
        5. Process modifications (handles renames)
        6. Two-pass edge resolution
        7. Update caches
        """
        file_path = change.file_path
        self.note_local_package(file_path)
        old_content = change.old_content
        new_content = change.new_content

        # The previous version may be unknown (evicted from the content cache)
        # even though the file is already in the graph. Diffing against "" would
        # leave deleted symbols behind, so diff against the graph instead.
        forgotten = [] if old_content else self._forgotten_entities(file_path, new_content)

        # 1. SEMANTIC GATE
        if not forgotten and not self.is_semantic_change(old_content, new_content, file_path):
            self._refresh_line_numbers(file_path)
            self._file_contents[file_path] = new_content
            self._tracked_files.add(file_path)
            # Evict content cache to prevent unbounded growth (keep tracked status)
            if len(self._file_contents) > MAX_FILE_CONTENTS:
                excess = len(self._file_contents) - MAX_FILE_CONTENTS
                keys_to_remove = list(self._file_contents.keys())[:excess]
                for k in keys_to_remove:
                    del self._file_contents[k]
            return []

        # 2. COMPUTE DELTA
        added, removed, modified = self.compute_delta(file_path, old_content, new_content)
        removed = removed + forgotten

        operations: List[GraphOperation] = []

        # 3. PROCESS REMOVALS (first!)
        for entity in removed:
            node_id = _generate_node_id(file_path, entity.entity_type, entity.name)
            # Capture callers before removal (for proactive breaking-change detection)
            had_callers = []
            for edge in self.graph.get_incoming_edges(node_id):
                src = self.graph.get_node(edge.source_id)
                if src and src.file_path != file_path:
                    had_callers.append(src.name)
            self.graph.remove_node(node_id)
            # V2: Record RemoveNode op
            try:
                from streamrag.v2.operations import RemoveNode as RemoveNodeOp
                self._op_log.append(RemoveNodeOp(node_id=node_id))
            except ImportError:
                pass
            props = {"name": entity.name}
            if had_callers:
                props["had_callers"] = had_callers
            operations.append(GraphOperation(
                op_type="remove_node",
                node_id=node_id,
                node_type=entity.entity_type,
                properties=props,
            ))

        if self._bulk_loading:
            return self._bulk_add(file_path, new_content, added, modified, operations)

        # 4. PROCESS ADDITIONS
        # Phase 1: Add all nodes first so same-file forward references resolve
        added.sort(key=lambda e: (0 if e.entity_type == "import" else 1, e.name))
        added_node_ids: List[str] = []
        for entity in added:
            node_id = _generate_node_id(file_path, entity.entity_type, entity.name)
            self._clear_outgoing_edges(node_id)
            node = GraphNode(
                id=node_id,
                type=entity.entity_type,
                name=entity.name,
                file_path=file_path,
                line_start=entity.line_start,
                line_end=entity.line_end,
                properties={
                    "signature_hash": entity.signature_hash,
                    "structure_hash": entity.structure_hash,
                    "calls": entity.calls,
                    "uses": entity.uses,
                    "inherits": entity.inherits,
                    "imports": entity.imports,
                    "type_refs": entity.type_refs,
                    "params": entity.params,
                    "decorators": entity.decorators,
                },
            )
            self.graph.add_node(node)
            added_node_ids.append(node_id)
            # V2: Record AddNode op
            try:
                from streamrag.v2.operations import AddNode as AddNodeOp
                self._op_log.append(AddNodeOp(node=node))
            except ImportError:
                pass

        # Phase 2: Create edges (all same-file nodes now exist in the graph)
        for entity, node_id in zip(added, added_node_ids):
            edges = self._create_first_pass_edges(entity, node_id, file_path)

            # Reverse import sweep: link existing import nodes to this new definition
            if entity.entity_type in ("function", "class", "variable"):
                for existing_node in self.graph.get_nodes_by_name(entity.name):
                    if (existing_node.type == "import"
                            and existing_node.file_path != file_path):
                        if not self._edge_exists(existing_node.id, node_id, "imports"):
                            self.graph.add_edge(GraphEdge(
                                source_id=existing_node.id,
                                target_id=node_id,
                                edge_type="imports",
                            ))
            operations.append(GraphOperation(
                op_type="add_node",
                node_id=node_id,
                node_type=entity.entity_type,
                properties=node.properties,
                edges=edges,
            ))

        # 5. PROCESS MODIFICATIONS
        for entity in modified:
            if entity.old_name is not None:
                # Rename: remove old, add new
                old_node_id = _generate_node_id(file_path, entity.entity_type, entity.old_name)
                self.graph.remove_node(old_node_id)

                new_node_id = _generate_node_id(file_path, entity.entity_type, entity.name)
                new_node = GraphNode(
                    id=new_node_id,
                    type=entity.entity_type,
                    name=entity.name,
                    file_path=file_path,
                    line_start=entity.line_start,
                    line_end=entity.line_end,
                    properties={
                        "signature_hash": entity.signature_hash,
                        "structure_hash": entity.structure_hash,
                        "calls": entity.calls,
                        "uses": entity.uses,
                        "inherits": entity.inherits,
                        "imports": entity.imports,
                        "type_refs": entity.type_refs,
                        "params": entity.params,
                        "decorators": entity.decorators,
                        "renamed_from": entity.old_name,
                    },
                )
                self.graph.add_node(new_node)
                # Create first-pass edges for the renamed node
                self._create_first_pass_edges(entity, new_node_id, file_path)
                # Reverse import sweep: link existing import nodes to renamed definition
                if entity.entity_type in ("function", "class", "variable"):
                    for existing_node in self.graph.get_nodes_by_name(entity.name):
                        if (existing_node.type == "import"
                                and existing_node.file_path != file_path):
                            self.graph.add_edge(GraphEdge(
                                source_id=existing_node.id,
                                target_id=new_node_id,
                                edge_type="imports",
                            ))
                # V2: Record rename as RemoveNode + AddNode
                try:
                    from streamrag.v2.operations import RemoveNode as RemoveNodeOp, AddNode as AddNodeOp
                    self._op_log.append(RemoveNodeOp(node_id=old_node_id))
                    self._op_log.append(AddNodeOp(node=new_node))
                except ImportError:
                    pass
            else:
                # Body change: update existing node
                node_id = _generate_node_id(file_path, entity.entity_type, entity.name)
                existing = self.graph.get_node(node_id)
                if existing:
                    existing.line_start = entity.line_start
                    existing.line_end = entity.line_end
                    existing.properties["signature_hash"] = entity.signature_hash
                    existing.properties["structure_hash"] = entity.structure_hash
                    # Update _callers_of index: remove old calls, add new
                    old_calls = existing.properties.get("calls", [])
                    for c in old_calls:
                        self.graph._callers_of[c].discard(existing.id)
                    existing.properties["calls"] = entity.calls
                    for c in entity.calls:
                        self.graph._callers_of[c].add(existing.id)
                    existing.properties["uses"] = entity.uses
                    existing.properties["inherits"] = entity.inherits
                    existing.properties["imports"] = entity.imports
                    existing.properties["type_refs"] = entity.type_refs
                    existing.properties["params"] = entity.params
                    existing.properties["decorators"] = entity.decorators
                    self.graph.index_references(existing)
                    # V2: Record UpdateNode op
                    try:
                        from streamrag.v2.operations import UpdateNode as UpdateNodeOp
                        self._op_log.append(UpdateNodeOp(
                            node_id=node_id,
                            updates={"signature_hash": entity.signature_hash},
                        ))
                    except ImportError:
                        pass
                    # Clear stale outgoing edges so re-resolution picks up changes
                    for edge in self.graph.get_outgoing_edges(node_id):
                        if edge.edge_type in ("calls", "inherits", "uses_type", "decorated_by"):
                            self.graph.remove_edge(edge.source_id, edge.target_id, edge.edge_type)
                else:
                    # Node doesn't exist: fall through to add
                    node = GraphNode(
                        id=node_id,
                        type=entity.entity_type,
                        name=entity.name,
                        file_path=file_path,
                        line_start=entity.line_start,
                        line_end=entity.line_end,
                        properties={
                            "signature_hash": entity.signature_hash,
                            "structure_hash": entity.structure_hash,
                            "calls": entity.calls,
                            "uses": entity.uses,
                            "inherits": entity.inherits,
                            "imports": entity.imports,
                            "type_refs": entity.type_refs,
                            "params": entity.params,
                            "decorators": entity.decorators,
                        },
                    )
                    self.graph.add_node(node)

            node_id = _generate_node_id(file_path, entity.entity_type, entity.name)
            operations.append(GraphOperation(
                op_type="update_node",
                node_id=node_id,
                node_type=entity.entity_type,
                properties={
                    "signature_hash": entity.signature_hash,
                    "name": entity.name,
                    **({"renamed_from": entity.old_name} if entity.old_name else {}),
                },
            ))

        # 5b. REBUILD SIMILARITY INDEXES (if graph structure changed)
        if added or modified:
            if self._similarity_scorer is None:
                from streamrag.similarity import EntitySimilarityScorer
                self._similarity_scorer = EntitySimilarityScorer(self.graph)
            self._similarity_scorer.invalidate()

        # 6. TWO-PASS EDGE RESOLUTION
        all_changed = added + modified
        for entity in all_changed:
            source_id = _generate_node_id(file_path, entity.entity_type, entity.name)
            self._resolve_pending_edges(entity, source_id, file_path)

        # 7. UPDATE CACHES
        self._file_contents[file_path] = new_content
        self._tracked_files.add(file_path)
        if len(self._file_contents) > MAX_FILE_CONTENTS:
            # Evict oldest content entries (FIFO, keep tracked status)
            excess = len(self._file_contents) - MAX_FILE_CONTENTS
            keys_to_remove = list(self._file_contents.keys())[:excess]
            for k in keys_to_remove:
                del self._file_contents[k]
        self._update_dependency_index(file_path)
        self._update_module_file_index(file_path)

        # 7b. RE-LINK DEPENDENTS and refresh positions of unmodified entities
        self._refresh_line_numbers(file_path)
        touched = {e.name for e in added + removed + modified}
        touched.update(e.old_name for e in modified if e.old_name)
        self._relink_dependents(file_path, touched)

        # Wrap V2 ops in OperationBatch for atomic record
        try:
            from streamrag.v2.operations import OperationBatch
            if self._op_log:
                # Create batch from ops accumulated this call
                batch_start = getattr(self, '_op_log_mark', 0)
                new_ops = self._op_log[batch_start:]
                if new_ops:
                    self._last_batch = OperationBatch(list(new_ops))
                # Clear processed ops
                self._op_log = []
                self._op_log_mark = 0
        except ImportError:
            pass

        # 8. RECORD IN VERSIONED GRAPH (if enabled)
        if self._versioned:
            for op in operations:
                self._versioned.record_operation(op, file_path=file_path)

        # 9. BOUNDED PROPAGATION (if enabled)
        if self._propagator and not self._propagating:
            self._propagating = True
            try:
                self._propagator.record_edit(file_path)
                result = self._propagator.propagate(
                    file_path,
                    update_fn=self._re_parse_file,
                    graph=self.graph,
                )
                # Extend operations with sync-processed results (informational)
                for fp in result.sync_processed:
                    operations.append(GraphOperation(
                        op_type="update_node",
                        node_id="",
                        node_type="propagation",
                        properties={"file": fp, "phase": "sync"},
                    ))
            finally:
                self._propagating = False

        # 10. TRACK FILE IN HIERARCHICAL GRAPH (if enabled)
        if self._hierarchical:
            self._hierarchical.open_file(file_path)

        return operations

    def note_local_package(self, file_path: str) -> None:
        """Record the top-level import name a Python file provides."""
        if not file_path.endswith((".py", ".pyi")) or os.path.isabs(file_path):
            return
        parts = file_path.replace("\\", "/").split("/")
        if parts[0] in ("src", "lib", "python") and len(parts) > 1:
            parts = parts[1:]
        name = parts[0] if len(parts) > 1 else os.path.splitext(parts[0])[0]
        if name not in ("test", "__init__"):
            self._local_packages.add(name)

    def _is_external_module(self, top: str, current_file: str) -> bool:
        """Whether a top-level module name is outside the project."""
        if current_file.endswith((".py", ".pyi")) and top in self._local_packages:
            return False
        return top in STDLIB_MODULES or top in KNOWN_EXTERNAL_PACKAGES

    def _forgotten_entities(self, file_path: str, new_content: str) -> List[ASTEntity]:
        """Graph entities of a file that its new content no longer defines."""
        known = self.graph.get_nodes_by_file(file_path)
        if not known:
            return []
        current = {(e.name, e.entity_type) for e in self._extract(new_content, file_path)}
        if not current and new_content.strip():
            return []  # Unparseable right now: keep the last good state
        return [
            ASTEntity(entity_type=n.type, name=n.name, line_start=n.line_start,
                      line_end=n.line_end, signature_hash="", structure_hash="")
            for n in known if (n.name, n.type) not in current
        ]

    def _refresh_line_numbers(self, file_path: str) -> None:
        """Move nodes to their current lines.

        An edit shifts every entity below it, including ones whose own code
        did not change and which the delta therefore never visits.
        """
        for entity in self._latest_entities:
            node = self.graph.get_node(
                _generate_node_id(file_path, entity.entity_type, entity.name))
            if node:
                node.line_start = entity.line_start
                node.line_end = entity.line_end

    def _clear_outgoing_edges(self, node_id: str) -> None:
        for edge in self.graph.get_outgoing_edges(node_id):
            self.graph.remove_edge(edge.source_id, edge.target_id, edge.edge_type)

    def _bulk_add(self, file_path: str, new_content: str, added: List[ASTEntity],
                  modified: List[ASTEntity],
                  operations: List[GraphOperation]) -> List[GraphOperation]:
        """Add nodes without linking them; the caller runs resolve_all_edges()."""
        for entity in added + modified:
            if entity.old_name is not None:
                self.graph.remove_node(
                    _generate_node_id(file_path, entity.entity_type, entity.old_name))
            node_id = _generate_node_id(file_path, entity.entity_type, entity.name)
            self.graph.add_node(GraphNode(
                id=node_id, type=entity.entity_type, name=entity.name, file_path=file_path,
                line_start=entity.line_start, line_end=entity.line_end,
                properties={
                    "signature_hash": entity.signature_hash,
                    "structure_hash": entity.structure_hash,
                    "calls": entity.calls, "uses": entity.uses,
                    "inherits": entity.inherits, "imports": entity.imports,
                    "type_refs": entity.type_refs, "params": entity.params,
                    "decorators": entity.decorators,
                },
            ))
            operations.append(GraphOperation(
                op_type="add_node", node_id=node_id, node_type=entity.entity_type,
                properties={"name": entity.name}))
        self._refresh_line_numbers(file_path)
        self._file_contents[file_path] = new_content
        self._tracked_files.add(file_path)
        while len(self._file_contents) > MAX_FILE_CONTENTS:
            del self._file_contents[next(iter(self._file_contents))]
        self._update_dependency_index(file_path)
        self._update_module_file_index(file_path)
        return operations

    def _relink_dependents(self, file_path: str, names: Set[str]) -> None:
        """Re-resolve other files' references to names defined in this file.

        A caller may have been indexed before its target existed, or its target
        may have been deleted and restored; both leave the call unlinked.
        """
        dependents: Set[str] = set()
        for name in names:
            dependents |= self.graph.get_referrers(name)
        importers = []
        others = []
        for node_id in dependents:
            node = self.graph.get_node(node_id)
            if node and node.file_path != file_path:
                (importers if node.type == "import" else others).append(node)
        for node in sorted(importers, key=lambda n: n.id):
            self._link_import(node)
        for node in sorted(others, key=lambda n: n.id):
            self._clear_outgoing_edges(node.id)
            self._link_references(node, ("inherits",))
            self._link_references(node, ("calls", "type_refs", "decorators"))

    def _link_import(self, node: GraphNode) -> int:
        """Create import edges for an import node. Returns edges created."""
        created = 0
        for imp in node.properties.get("imports", []):
            if not isinstance(imp, (list, tuple)) or len(imp) < 2 or imp[1] == "*":
                continue
            module, imported_name = imp[0], imp[1]
            target = self._find_import_target(imported_name, node.file_path, module=module)
            if target and target.id != node.id and not self._edge_exists(node.id, target.id, "imports"):
                self.graph.add_edge(GraphEdge(
                    source_id=node.id, target_id=target.id, edge_type="imports",
                    properties={"module": module, "name": imported_name, "confidence": "high"},
                ))
                created += 1
        return created

    # property holding referenced names -> (edge type, node types to try in order)
    _REFERENCE_KINDS = {
        "calls": ("calls", ("function", "class")),
        "inherits": ("inherits", ("class",)),
        "type_refs": ("uses_type", ("class",)),
        "decorators": ("decorated_by", ("function", "class")),
    }

    def _link_references(self, node: GraphNode, kinds: Tuple[str, ...]) -> int:
        """Resolve a node's stored references to edges. Returns edges created."""
        created = 0
        for kind in kinds:
            edge_type, target_types = self._REFERENCE_KINDS[kind]
            for name in node.properties.get(kind, []):
                self._resolve_context = {
                    "source_id": node.id, "source_name": node.name, "edge_type": edge_type}
                target = None
                for target_type in target_types:
                    target = self._find_target_node(
                        name, node.file_path, target_type, count_attempt=False)
                    if target:
                        break
                self._resolve_context = None
                if target and target.id != node.id \
                        and not self._edge_exists(node.id, target.id, edge_type):
                    self.graph.add_edge(GraphEdge(
                        source_id=node.id, target_id=target.id, edge_type=edge_type,
                        properties={"confidence": self._last_confidence},
                    ))
                    created += 1
        return created

    def _re_parse_file(self, file_path: str) -> List[GraphOperation]:
        """Re-parse a file and update the graph (for propagation)."""
        try:
            with open(os.path.join(self.project_root, file_path), "r", encoding="utf-8") as f:
                content = f.read()
        except (IOError, OSError):
            return []
        old_content = self._file_contents.get(file_path, "")
        if old_content == content or self._content_hashes.get(file_path) == content_hash(content):
            return []  # Its links were already refreshed by _relink_dependents
        change = CodeChange(file_path=file_path, old_content=old_content, new_content=content)
        return self.process_change(change)

    def _create_first_pass_edges(
        self, entity: ASTEntity, source_id: str, file_path: str
    ) -> List[Tuple[str, str]]:
        """Create edges during the first pass (within-file lookups)."""
        edges: List[Tuple[str, str]] = []

        for called_name in entity.calls:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "calls"}
            target = self._find_target_node(called_name, file_path, "function")
            confidence = self._last_confidence
            if target is None:
                target = self._find_target_node(called_name, file_path, "class", count_attempt=False)
                confidence = self._last_confidence
            self._resolve_context = None
            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "calls"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="calls",
                        properties={"confidence": confidence},
                    ))
                    edges.append((target.id, "calls"))

        for base_name in entity.inherits:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "inherits"}
            target = self._find_target_node(base_name, file_path, "class")
            confidence = self._last_confidence
            self._resolve_context = None
            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "inherits"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="inherits",
                        properties={"confidence": confidence},
                    ))
                    edges.append((target.id, "inherits"))

        # Import edges: link import entities to their definitions
        if entity.entity_type == "import":
            for _module, imported_name in entity.imports:
                if imported_name == "*":
                    star_edges = self._expand_star_import(entity, source_id, file_path, _module)
                    edges.extend(star_edges)
                    continue
                target = self._find_import_target(imported_name, file_path, module=_module)
                if target and target.id != source_id:
                    if not self._edge_exists(source_id, target.id, "imports"):
                        self.graph.add_edge(GraphEdge(
                            source_id=source_id,
                            target_id=target.id,
                            edge_type="imports",
                            properties={"module": _module, "name": imported_name, "confidence": "high"},
                        ))
                        edges.append((target.id, "imports"))

        # Type reference edges: link type annotations to class definitions
        for type_name in entity.type_refs:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "uses_type"}
            target = self._find_target_node(type_name, file_path, "class")
            confidence = self._last_confidence
            self._resolve_context = None
            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "uses_type"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="uses_type",
                        properties={"confidence": confidence},
                    ))
                    edges.append((target.id, "uses_type"))

        # Decorator edges: link decorated entities to decorator definitions
        for dec_name in entity.decorators:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "decorated_by"}
            target = self._find_target_node(dec_name, file_path, "function")
            confidence = self._last_confidence
            if target is None:
                target = self._find_target_node(dec_name, file_path, "class", count_attempt=False)
                confidence = self._last_confidence
            self._resolve_context = None
            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "decorated_by"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="decorated_by",
                        properties={"confidence": confidence},
                    ))
                    edges.append((target.id, "decorated_by"))

        return edges

    def _resolve_pending_edges(
        self, entity: ASTEntity, source_id: str, file_path: str
    ) -> None:
        """Two-pass edge resolution: prefer cross-file matches.

        Uses count_attempt=False because the first pass already counted each
        call in total_attempted/external_skipped.  This pass only adds to
        'resolved' when it finds a target the first pass missed.
        """
        # Resolve inherits edges
        for base_name in entity.inherits:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "inherits"}
            target = self._find_target_node(base_name, file_path, "class", count_attempt=False)
            confidence = self._last_confidence
            self._resolve_context = None
            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "inherits"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="inherits",
                        properties={"confidence": confidence},
                    ))

        # Resolve calls edges (uses import-context-aware _find_target_node)
        for called_name in entity.calls:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "calls"}
            target = self._find_target_node(called_name, file_path, "function", count_attempt=False)
            confidence = self._last_confidence
            if target is None:
                target = self._find_target_node(called_name, file_path, "class", count_attempt=False)
                confidence = self._last_confidence
            self._resolve_context = None

            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "calls"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="calls",
                        properties={"confidence": confidence},
                    ))

        # Resolve import edges
        if entity.entity_type == "import":
            for _module, imported_name in entity.imports:
                if imported_name == "*":
                    self._expand_star_import(entity, source_id, file_path, _module)
                    continue
                target = self._find_import_target(imported_name, file_path, module=_module)
                if target and target.id != source_id:
                    if not self._edge_exists(source_id, target.id, "imports"):
                        self.graph.add_edge(GraphEdge(
                            source_id=source_id,
                            target_id=target.id,
                            edge_type="imports",
                            properties={"module": _module, "name": imported_name, "confidence": "high"},
                        ))

        # Reverse import resolution: if this is a definition, link import nodes to it
        if entity.entity_type in ("function", "class", "variable"):
            for node in self.graph.get_nodes_by_name(entity.name):
                if (node.type == "import"
                        and node.file_path != file_path):
                    if not self._edge_exists(node.id, source_id, "imports"):
                        self.graph.add_edge(GraphEdge(
                            source_id=node.id,
                            target_id=source_id,
                            edge_type="imports",
                            properties={"confidence": "high"},
                        ))

        # Resolve type reference edges
        for type_name in entity.type_refs:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "uses_type"}
            target = self._find_target_node(type_name, file_path, "class", count_attempt=False)
            confidence = self._last_confidence
            self._resolve_context = None
            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "uses_type"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="uses_type",
                        properties={"confidence": confidence},
                    ))

        # Resolve decorator edges
        for dec_name in entity.decorators:
            self._resolve_context = {"source_id": source_id, "source_name": entity.name, "edge_type": "decorated_by"}
            target = self._find_target_node(dec_name, file_path, "function", count_attempt=False)
            confidence = self._last_confidence
            if target is None:
                target = self._find_target_node(dec_name, file_path, "class", count_attempt=False)
                confidence = self._last_confidence
            self._resolve_context = None
            if target and target.id != source_id:
                if not self._edge_exists(source_id, target.id, "decorated_by"):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=target.id,
                        edge_type="decorated_by",
                        properties={"confidence": confidence},
                    ))

    def resolve_all_edges(self) -> int:
        """Rebuild every edge from scratch. Returns the number created."""
        return sum(self.resolve_steps())

    def resolve_steps(self) -> Iterator[int]:
        """Final global resolution pass — rebuild edges deterministically.

        Yields edge counts in small batches so a server can answer requests
        in between. Edits applied meanwhile link themselves.

        Three-phase approach ensures identical output regardless of file
        processing order:

          Phase 0: Clear all non-import edges created during per-file
                   processing (these vary by file order).
          Phase 1: Fill in any missing import edges so
                   ``_get_imported_file_paths`` is complete.
          Phase 2: Rebuild all call/inherit/type_ref/decorator edges from
                   scratch using complete graph knowledge.

        """
        new_edges = 0
        all_nodes = sorted(self.graph._nodes.values(), key=lambda n: (n.file_path, n.name))

        # Phase 0: clear ALL edges and rebuild module index deterministically
        self.graph._outgoing_edges.clear()
        self.graph._incoming_edges.clear()
        # Rebuild _module_file_index from sorted file paths so collision
        # handling is identical regardless of original processing order.
        self._module_file_index.clear()
        self._module_file_collisions.clear()
        for file_path in sorted({n.file_path for n in all_nodes}):
            self._update_module_file_index(file_path)

        # Phase 1a: module-based import resolution
        import_nodes = [n for n in all_nodes if n.type == "import"]
        for node in import_nodes:
            new_edges += self._link_import(node)

        # Phase 1b: reverse import sweep — link import nodes to closest
        # definition by name match (replicates per-file reverse sweep).
        # Group definitions by name, then for each import node pick the
        # closest definition by path proximity (deterministic tiebreaker).
        definition_types = {"function", "class", "variable"}
        defs_by_name: Dict[str, List[GraphNode]] = {}
        for defn in all_nodes:
            if defn.type in definition_types:
                defs_by_name.setdefault(defn.name, []).append(defn)

        for imp_node in import_nodes:
            matching_defs = defs_by_name.get(imp_node.name, [])
            # Filter to cross-file definitions
            cross_file_defs = [d for d in matching_defs if d.file_path != imp_node.file_path]
            if not cross_file_defs:
                continue
            # Skip if already has an import edge from phase 1a
            has_import_edge = False
            for e in self.graph.get_outgoing_edges(imp_node.id):
                if e.edge_type == "imports":
                    has_import_edge = True
                    break
            if has_import_edge:
                continue
            # Pick closest by path similarity (deterministic via node.id)
            best = max(cross_file_defs, key=lambda d: (_path_similarity(imp_node.file_path, d.file_path), d.id))
            self.graph.add_edge(GraphEdge(
                source_id=imp_node.id, target_id=best.id,
                edge_type="imports",
            ))
            new_edges += 1

        # Imports are final now, so similarity scores are stable from here on.
        if self._similarity_scorer is None:
            from streamrag.similarity import EntitySimilarityScorer
            self._similarity_scorer = EntitySimilarityScorer(self.graph)
        self._similarity_scorer.invalidate()

        self._bulk_loading = False
        yield new_edges

        # Phase 2: inheritance first (method lookup walks it), then the rest
        for kinds in (("inherits",), ("calls", "type_refs", "decorators")):
            for start in range(0, len(all_nodes), RESOLVE_BATCH_NODES):
                # Import edges cannot change within a batch, only between them.
                self._imported_files_cache = {}
                try:
                    linked = sum(
                        self._link_references(node, kinds)
                        for node in all_nodes[start:start + RESOLVE_BATCH_NODES]
                        if self.graph.get_node(node.id) is node  # Not edited meanwhile
                    )
                finally:
                    self._imported_files_cache = None
                yield linked

    def _expand_star_import(
        self, entity: ASTEntity, source_id: str, file_path: str, module: str
    ) -> List[Tuple[str, str]]:
        """Expand `from module import *` into individual import edges.

        Looks up the module's file, gets its exports, and creates an import
        edge to each exported definition.
        """
        edges: List[Tuple[str, str]] = []
        target_file = self._get_module_file(module)
        if not target_file:
            return edges

        export_names = self.get_module_exports(target_file)
        target_nodes = self.graph.get_nodes_by_file(target_file)
        for name in export_names:
            # Find the definition node in the target file using file index
            for node in target_nodes:
                if (node.name == name
                        and node.type in ("function", "class", "variable")):
                    self.graph.add_edge(GraphEdge(
                        source_id=source_id,
                        target_id=node.id,
                        edge_type="imports",
                        properties={
                            "module": module,
                            "name": name,
                            "confidence": "medium",
                            "via_star": True,
                        },
                    ))
                    edges.append((node.id, "imports"))
                    break
        return edges

    def _follow_import_chain(self, import_node: GraphNode, max_hops: int = 5) -> Optional[GraphNode]:
        """Follow a chain of import nodes to find the actual definition.

        Given an import node that re-exports from another module, follow the
        imports chain until we find a function/class/variable definition.
        """
        visited = {import_node.id}
        current = import_node
        for _ in range(max_hops):
            found_next = False
            for edge in self.graph.get_outgoing_edges(current.id):
                if edge.edge_type == "imports":
                    target = self.graph.get_node(edge.target_id)
                    if target is None:
                        continue
                    if target.type in ("function", "class", "variable"):
                        return target  # Found the definition
                    if target.type == "import" and target.id not in visited:
                        visited.add(target.id)
                        current = target
                        found_next = True
                        break
            if not found_next:
                break
        return None

    def _find_import_target(
        self, name: str, current_file: str, module: str = ""
    ) -> Optional[GraphNode]:
        """Find the definition node that an import refers to.

        Uses module path to resolve to the correct file first,
        then falls back to cross-file name matching.
        Follows re-export chains when the immediate target is another import.
        """

        if is_js(current_file) and (not module or module.startswith((".", "@/", "~/"))):
            target_file = self._js.module_file(module, current_file) if module else current_file
            if not target_file:
                return None
            found = self._js.export(target_file, name) or self._js.export(target_file, "default")
            return found if isinstance(found, GraphNode) else None

        # Early exit: bare imports of external modules (import os, import json)
        if not module:
            # Bare import like "import requests" — name IS the module
            if self._is_external_module(name, current_file):
                return None
            # Check Node.js stdlib for JS/TS files
            ext = os.path.splitext(current_file)[1].lower()
            if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
                if name in NODE_STDLIB_MODULES:
                    return None

        # Early exit: module itself is external
        if module:
            top_module = module.split(".")[0]
            if self._is_external_module(top_module, current_file):
                return None
            # Node.js stdlib
            ext = os.path.splitext(current_file)[1].lower()
            if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
                if top_module in NODE_STDLIB_MODULES:
                    return None
                # npm scoped packages (@scope/pkg) are external
                if module.startswith("@"):
                    return None
            # Rust crates
            if ext == ".rs" and top_module in KNOWN_RUST_CRATES:
                return None
            # Java external packages
            if ext == ".java":
                if any(module.startswith(prefix) for prefix in JAVA_EXTERNAL_PREFIXES):
                    return None

        # Strategy 1: Use module path to find the exact target file
        if module:
            target_file = self._get_module_file(module)
            if target_file:
                # First try to find a definition node (sorted for determinism)
                candidate_ids = self.graph._nodes_by_name.get(name, set())
                for nid in sorted(candidate_ids):
                    node = self.graph._nodes.get(nid)
                    if (node and node.type in ("function", "class", "variable")
                            and node.file_path == target_file):
                        return node
                # If no definition, try import nodes and follow the chain
                for nid in sorted(candidate_ids):
                    node = self.graph._nodes.get(nid)
                    if (node and node.type == "import"
                            and node.file_path == target_file):
                        definition = self._follow_import_chain(node)
                        if definition:
                            return definition

        # Strategy 2: Fallback — prefer cross-file (closest path), then same-file
        cross_file_candidates: List[GraphNode] = []
        same_file_node: Optional[GraphNode] = None

        for node in sorted(self.graph.get_nodes_by_name(name), key=lambda n: n.id):
            if node.type in ("function", "class", "variable"):
                if node.file_path != current_file:
                    cross_file_candidates.append(node)
                else:
                    same_file_node = node

        if cross_file_candidates:
            # Pick closest by path similarity, then smallest ID for determinism
            best = max(cross_file_candidates, key=lambda c: (_path_similarity(current_file, c.file_path), c.id))
            return best
        if same_file_node:
            return same_file_node

        # Strategy 3: Follow re-export chains from cross-file import nodes
        reexport_candidates: List[GraphNode] = []
        for node in sorted(self.graph.get_nodes_by_name(name), key=lambda n: n.id):
            if (node.type == "import"
                    and node.file_path != current_file):
                definition = self._follow_import_chain(node)
                if definition:
                    reexport_candidates.append(definition)
        if reexport_candidates:
            best = max(reexport_candidates, key=lambda c: (_path_similarity(current_file, c.file_path), c.id))
            return best

        return None

    def _get_imported_file_paths(self, file_path: str) -> Set[str]:
        """Get set of file paths that this file imports from via import edges."""
        cache = self._imported_files_cache
        if cache is not None and file_path in cache:
            return cache[file_path]
        result: Set[str] = set()
        nodes = self.graph.get_nodes_by_file(file_path)
        for node in nodes:
            if node.type == "import":
                for edge in self.graph.get_outgoing_edges(node.id):
                    if edge.edge_type == "imports":
                        target = self.graph.get_node(edge.target_id)
                        if target:
                            result.add(target.file_path)
        if cache is not None:
            cache[file_path] = result
        return result

    def _resolve_receiver_to_file(
        self, receiver: str, current_file: str
    ) -> Optional[str]:
        """Resolve an import receiver name to its source file.

        If current_file has 'import auth_service' or 'from api.auth import auth_service',
        find the file that auth_service comes from.
        """
        # Check import nodes in current file for receiver name
        for node in self.graph.get_nodes_by_file(current_file):
            if node.type == "import" and node.name == receiver:
                # Follow import edge to find target file (pick closest if multiple)
                best_target: Optional[GraphNode] = None
                best_score = float("-inf")
                for edge in self.graph.get_outgoing_edges(node.id):
                    if edge.edge_type == "imports":
                        target = self.graph.get_node(edge.target_id)
                        if target:
                            score = _path_similarity(current_file, target.file_path)
                            if score > best_score or (score == best_score and (best_target is None or target.id < best_target.id)):
                                best_target = target
                                best_score = score
                if best_target:
                    return best_target.file_path
                # No edge yet — try module index from import metadata
                for module, imported in node.properties.get("imports", []):
                    # `from pkg import mod` / `import a.b as c` name a module;
                    # `from mod import obj` names something inside one.
                    dotted = f"{module}.{imported}" if module else imported
                    file_path = self._get_module_file(dotted) or (
                        self._get_module_file(module) if module else None)
                    if file_path:
                        return file_path
        # Try module-to-file index directly (receiver might be a module name)
        return self._get_module_file(receiver)

    def _is_external_name(self, name: str, current_file: str) -> bool:
        """Check if a name refers to an external/builtin symbol that cannot be in the graph."""
        # Python builtins
        if name in BUILTINS:
            return True

        # Language-specific builtins based on file extension
        ext = os.path.splitext(current_file)[1].lower()
        lang_builtins = _LANG_BUILTINS.get(ext)
        if lang_builtins and name in lang_builtins:
            return True

        # Qualified name checks
        if "." in name:
            receiver = name.split(".", 1)[0]

            # Receiver is a builtin type (e.g. Path.open, Enum.value, Dict.get)
            if receiver in BUILTINS:
                return True

            # Python stdlib or known external package
            if self._is_external_module(receiver, current_file):
                return True

            # Node.js stdlib modules (for .ts/.js/.tsx/.jsx files)
            if ext in (".ts", ".tsx", ".js", ".jsx", ".mjs", ".cjs"):
                if receiver in NODE_STDLIB_MODULES:
                    return True

            # Rust crates (for .rs files)
            if ext == ".rs":
                if receiver in KNOWN_RUST_CRATES:
                    return True

            # Java external packages (for .java files)
            if ext == ".java":
                if any(name.startswith(prefix) for prefix in JAVA_EXTERNAL_PREFIXES):
                    return True

            # Unresolvable receiver heuristic: lowercase receiver with no match
            # in module_file_index and no match as a class in the graph
            if receiver and receiver[0].islower():
                if receiver not in self._module_file_index:
                    class_ids = self.graph._nodes_by_name.get(receiver, set())
                    has_class = any(
                        self.graph._nodes.get(cid) and self.graph._nodes[cid].type == "class"
                        for cid in class_ids
                    )
                    if not has_class:
                        # Before marking external, check if the method part exists
                        # in the graph (instance method calls like graph.add_node)
                        method = name.split(".", 1)[1]
                        if not self.graph._nodes_by_method.get(method):
                            return True

            # Inherited framework method heuristic: Class.common_method where the
            # scoped name is NOT defined in the graph (e.g. Pydantic model_dump,
            # ORM execute, etc.)
            method = name.split(".", 1)[1]
            if method in COMMON_ATTR_METHODS:
                scoped_ids = self.graph._nodes_by_name.get(name, set())
                if not scoped_ids:
                    return True

        return False

    def _find_target_node(
        self, name: str, current_file: str, expected_type: str,
        count_attempt: bool = True,
    ) -> Optional[GraphNode]:
        """Find a target node by name with import-context disambiguation.

        Handles qualified names (e.g., "receiver.method") by resolving the
        receiver to a file first, then looking for the method in that file.

        Priority:
        1. Qualified name resolution (receiver → file → method in file)
        2. Exact match from imported file
        3. Exact match cross-file
        4. Exact match same-file
        5. Suffix match (.name) from imported file
        6. Suffix match cross-file
        7. Suffix match same-file
        8. Fallback get_node_by_name

        Returns None for builtins/common attr methods.
        When count_attempt=False, no stats are updated (used for second-pass
        retries and function→class fallback to avoid double-counting).
        """
        self._last_confidence = "none"

        js = is_js(current_file)
        if js and f"{current_file}:{name}" not in self._resolution_cache:
            binding = self._js.binding(name.split(".", 1)[0], current_file)
            if binding:
                found = self._js.reference(name, binding, expected_type)
                if count_attempt:
                    self._resolution_stats["total_attempted"] += 1
                    self._resolution_stats["resolved"] += found is not None
                self._last_confidence = "high" if found else "none"
                return found
            found = self._js.own_method(name, current_file, expected_type)
            if found:
                if count_attempt:
                    self._resolution_stats["total_attempted"] += 1
                    self._resolution_stats["resolved"] += 1
                self._last_confidence = "high"
                return found

        # External detection: skip names that can't be in the graph
        if self._is_external_name(name, current_file):
            if count_attempt:
                self._resolution_stats["external_skipped"] += 1
            return None

        if count_attempt:
            self._resolution_stats["total_attempted"] += 1

        # Delegate to inner implementation; only update resolved/to_test_file
        # stats when count_attempt is True (first pass).
        result = self._find_target_node_impl(name, current_file, expected_type,
                                             count_attempt=count_attempt)
        if js and result and "." not in name and result.file_path != current_file \
                and is_js(result.file_path) and self._js.is_module(current_file):
            return None  # Not imported, so not that one: modules share no names
        if result and count_attempt:
            self._resolution_stats["resolved"] += 1
            if _is_test_file(result.file_path):
                self._resolution_stats["to_test_file"] += 1
        return result

    def _find_target_node_impl(
        self, name: str, current_file: str, expected_type: str,
        count_attempt: bool = True,
    ) -> Optional[GraphNode]:
        """Inner implementation of target node resolution."""
        # Note: COMMON_ATTR_METHODS filtering is handled by the extractor.
        # Bare names from ast.Name calls (e.g. run()) are legitimate function
        # calls. Qualified names (Type.method) are precise from type context.

        # Check resolution cache (from LLM-guided resolution)
        cache_key = f"{current_file}:{name}"
        if cache_key in self._resolution_cache:
            cached_id = self._resolution_cache[cache_key]
            node = self.graph.get_node(cached_id)
            if node:
                self._last_confidence = "high"
                return node

        # Qualified name resolution: "receiver.method" → find method in receiver's file
        if "." in name:
            parts = name.split(".", 1)
            receiver, method = parts[0], parts[1]

            # Class-name qualified: find class node directly, then method in same file
            if receiver and receiver[0].isupper() and receiver not in BUILTINS:
                class_node = self._find_class(receiver, current_file)
                if class_node:
                    found = self._find_method(class_node, method, expected_type)
                    if found:
                        self._last_confidence = "high"
                        return found

            # Import-based resolution: resolve receiver as module/import
            if receiver not in BUILTINS:
                receiver_file = self._resolve_receiver_to_file(receiver, current_file)
                if receiver_file:
                    _imp_matches = [
                        node for node in self.graph.get_nodes_by_file(receiver_file)
                        if (node.type == expected_type
                            and (node.name == method
                                 or node.name == name
                                 or node.name.endswith(f".{method}")))
                    ]
                    if _imp_matches:
                        _imp_matches.sort(key=lambda n: (n.name != method, n.name != name, len(n.name), n.id))
                        self._last_confidence = "high"
                        return _imp_matches[0]

            # Method-name fallback for lowercase-receiver calls (e.g. graph.add_node)
            # Uses _nodes_by_method index for O(1) lookup instead of scanning all nodes
            if receiver and receiver[0].islower():
                method_candidates = self.graph._nodes_by_method.get(method, set())
                if method_candidates:
                    imported_files_for_method = self._get_imported_file_paths(current_file)
                    matching = []
                    for nid in sorted(method_candidates):
                        node = self.graph._nodes.get(nid)
                        if node and node.type == expected_type:
                            matching.append(node)
                    if len(matching) == 1:
                        self._last_confidence = "medium"
                        return matching[0]
                    elif matching:
                        # Prefer candidate from imported file (use scoring for ties)
                        imported_matches = [m for m in matching if m.file_path in imported_files_for_method]
                        if imported_matches:
                            if self._similarity_scorer:
                                best = max(imported_matches, key=lambda c: (self._similarity_scorer.score(current_file, c), c.id))
                            else:
                                best = max(imported_matches, key=lambda c: (_path_similarity(current_file, c.file_path), c.id))
                            self._last_confidence = "medium"
                            return best
                        # Fall back to path proximity scoring
                        if self._similarity_scorer:
                            best = max(matching, key=lambda c: (self._similarity_scorer.score(current_file, c), c.id))
                        else:
                            best = max(matching, key=lambda c: (_path_similarity(current_file, c.file_path), c.id))
                        self._last_confidence = "low"
                        return best

        # Enhanced resolution via SemanticPath (if available)
        if self._semantic_paths:
            try:
                from streamrag.v2.semantic_path import resolve_name as sp_resolve
                # Get scope chain for current file
                current_paths = self._semantic_paths.get(current_file, [])
                if current_paths:
                    resolved = sp_resolve(name, (), current_paths)
                    if resolved:
                        # Find the graph node matching the resolved SemanticPath
                        for node in self.graph.get_nodes_by_name(resolved.name):
                            if (node.type == expected_type
                                    and node.file_path == resolved.file_path):
                                self._last_confidence = "high"
                                return node
            except (ImportError, Exception):
                pass

        imported_files = self._get_imported_file_paths(current_file)

        cross_file_imported: Optional[GraphNode] = None
        cross_file_imported_score: float = float("-inf")
        cross_file_any: Optional[GraphNode] = None
        cross_file_any_score: float = float("-inf")
        same_file: Optional[GraphNode] = None

        suffix_cross_imported: Optional[GraphNode] = None
        suffix_cross_imported_score: float = float("-inf")
        suffix_cross_any: Optional[GraphNode] = None
        suffix_cross_any_score: float = float("-inf")
        suffix_same_file: Optional[GraphNode] = None

        suffix = f".{name}"

        caller_is_test = _is_test_file(current_file)
        candidate_count = 0
        all_candidates: List[GraphNode] = []

        # Use _nodes_by_name index for exact matches (deterministic via sorted IDs)
        exact_ids = self.graph._nodes_by_name.get(name, set())
        # Collect suffix matches from all names ending with ".name"
        suffix_ids = {
            nid for nid in self.graph._nodes_by_method.get(name.rsplit(".", 1)[-1], ())
            if nid in self.graph._nodes and self.graph._nodes[nid].name.endswith(suffix)
        }

        # Process exact matches first, then suffix matches (sorted for determinism)
        for nid in sorted(exact_ids | suffix_ids):
            node = self.graph._nodes.get(nid)
            if node is None or node.type != expected_type:
                continue
            is_exact = nid in exact_ids

            # Penalize test-file targets when caller is not a test file
            test_penalty = (not caller_is_test and _is_test_file(node.file_path))

            candidate_count += 1
            all_candidates.append(node)

            if is_exact:
                if node.file_path == current_file:
                    same_file = node
                elif node.file_path in imported_files:
                    if self._similarity_scorer:
                        imp_score = self._similarity_scorer.score(current_file, node)
                    else:
                        imp_score = _path_similarity(current_file, node.file_path)
                    if imp_score > cross_file_imported_score or (imp_score == cross_file_imported_score and (cross_file_imported is None or node.id < cross_file_imported.id)):
                        cross_file_imported = node
                        cross_file_imported_score = imp_score
                else:
                    if self._similarity_scorer:
                        score = self._similarity_scorer.score(current_file, node)
                    else:
                        score = _path_similarity(current_file, node.file_path)
                    if test_penalty:
                        score = float("-inf")
                    if score > cross_file_any_score or (score == cross_file_any_score and (cross_file_any is None or node.id < cross_file_any.id)):
                        cross_file_any = node
                        cross_file_any_score = score
            else:
                if node.file_path == current_file:
                    suffix_same_file = node
                elif node.file_path in imported_files:
                    if self._similarity_scorer:
                        imp_score = self._similarity_scorer.score(current_file, node)
                    else:
                        imp_score = _path_similarity(current_file, node.file_path)
                    if imp_score > suffix_cross_imported_score or (imp_score == suffix_cross_imported_score and (suffix_cross_imported is None or node.id < suffix_cross_imported.id)):
                        suffix_cross_imported = node
                        suffix_cross_imported_score = imp_score
                else:
                    if self._similarity_scorer:
                        score = self._similarity_scorer.score(current_file, node)
                    else:
                        score = _path_similarity(current_file, node.file_path)
                    if test_penalty:
                        score = float("-inf")
                    if score > suffix_cross_any_score or (score == suffix_cross_any_score and (suffix_cross_any is None or node.id < suffix_cross_any.id)):
                        suffix_cross_any = node
                        suffix_cross_any_score = score

        if candidate_count > 1 and count_attempt:
            self._resolution_stats["ambiguous"] += 1
            # Record ambiguous edge for LLM-guided resolution
            if len(self._ambiguous_edges) >= 100:
                self._ambiguous_edges.pop(0)
            ctx = self._resolve_context or {}
            self._ambiguous_edges.append({
                "source_id": ctx.get("source_id", ""),
                "source_name": ctx.get("source_name", ""),
                "source_file": current_file,
                "target_name": name,
                "edge_type": ctx.get("edge_type", "calls"),
                "candidates": [
                    {"node_id": c.id, "name": c.name, "file": c.file_path}
                    for c in all_candidates
                ],
                "resolved_id": None,
            })

        # Determine result and confidence
        # Priority: explicit imports > same-file > cross-file > suffix variants
        # Same-file beats cross_file_any because bare calls should resolve locally
        if cross_file_imported:
            result = cross_file_imported
            self._last_confidence = "high"
        elif same_file:
            result = same_file
            self._last_confidence = "high"
        elif cross_file_any:
            result = cross_file_any
            self._last_confidence = "medium"
        elif suffix_same_file:
            result = suffix_same_file
            self._last_confidence = "medium"
        elif suffix_cross_imported:
            result = suffix_cross_imported
            self._last_confidence = "medium"
        elif suffix_cross_any:
            result = suffix_cross_any
            self._last_confidence = "low"
        else:
            result = None

        if result:
            return result

        # Convention-based cross-language resolution
        conv_result, conv_confidence = self._find_target_via_convention(name, current_file)
        if conv_result:
            self._last_confidence = conv_confidence
            return conv_result

        # Inheritance chain traversal: if "ClassName.method", check parent classes
        if "." in name and expected_type == "function":
            inherited = self._find_in_parent_classes(name)
            if inherited:
                self._last_confidence = "low"
                return inherited

        # Index-based suffix fallback for bare names (e.g. "process_change" -> "DeltaGraphBridge.process_change")
        if "." not in name and expected_type == "function":
            suffix_target = f".{name}"
            candidates = []
            for nid in sorted(self.graph._nodes_by_method.get(name, ())):
                node = self.graph._nodes.get(nid)
                if (node and node.type == "function" and node.name.endswith(suffix_target)
                        and (caller_is_test or not _is_test_file(node.file_path))):
                    candidates.append(node)
            if len(candidates) == 1:
                self._last_confidence = "low"
                return candidates[0]
            elif candidates:
                for c in candidates:
                    if c.file_path in imported_files:
                        self._last_confidence = "low"
                        return c
                if self._similarity_scorer:
                    best = max(candidates, key=lambda c: self._similarity_scorer.score(current_file, c))
                else:
                    best = max(candidates, key=lambda c: _path_similarity(current_file, c.file_path))
                self._last_confidence = "low"
                return best

        # Fallback: get_node_by_name, but prefer non-test nodes when caller is source
        node_ids = self.graph._nodes_by_name.get(name)
        if node_ids:
            best = None
            for nid in sorted(node_ids):
                node = self.graph._nodes.get(nid)
                # An import line is not a definition; linking to it would hide
                # the caller from the real target.
                if node and node.type != "import":
                    if not caller_is_test and _is_test_file(node.file_path):
                        if best is None:
                            best = node  # keep as last resort
                    else:
                        self._last_confidence = "low"
                        return node
            if best:
                self._last_confidence = "low"
            return best
        return None

    def get_ambiguous_edges(self) -> List[Dict]:
        """Return unresolved ambiguous edges for LLM-guided resolution."""
        return [e for e in self._ambiguous_edges if e["resolved_id"] is None]

    def resolve_ambiguous_edge(
        self, source_file: str, target_name: str, resolved_target_id: str
    ) -> bool:
        """Resolve an ambiguous edge by specifying the correct target.

        Updates the graph edge to point to the resolved target, caches the
        resolution for future lookups, and marks the ambiguous entry as resolved.
        Returns True if the resolution was applied, False if edge/node not found.
        """
        resolved_node = self.graph.get_node(resolved_target_id)
        if resolved_node is None:
            return False

        # Update resolution cache
        cache_key = f"{source_file}:{target_name}"
        self._resolution_cache[cache_key] = resolved_target_id

        # Find and update ALL matching ambiguous entries, and fix their graph edges
        for i, entry in enumerate(self._ambiguous_edges):
            if entry["source_file"] == source_file and entry["target_name"] == target_name:
                source_id = entry.get("source_id", "")
                edge_type = entry.get("edge_type", "calls")

                # Update the graph edge: remove the wrong one, add the correct one
                if source_id:
                    for edge in self.graph.get_outgoing_edges(source_id):
                        if edge.edge_type == edge_type and edge.target_id != resolved_target_id:
                            candidate_ids = {c["node_id"] for c in entry["candidates"]}
                            if edge.target_id in candidate_ids:
                                self.graph.remove_edge(source_id, edge.target_id, edge_type)
                                if not self._edge_exists(source_id, resolved_target_id, edge_type):
                                    self.graph.add_edge(GraphEdge(
                                        source_id=source_id,
                                        target_id=resolved_target_id,
                                        edge_type=edge_type,
                                        properties={"confidence": "high"},
                                    ))
                                break

                self._ambiguous_edges[i]["resolved_id"] = resolved_target_id

        return True

    def _find_class(self, name: str, current_file: str) -> Optional[GraphNode]:
        """Pick the class a file means by ``name``: own, imported, then nearest."""
        candidates = [n for n in self.graph.get_nodes_by_name(name) if n.type == "class"]
        if len(candidates) < 2:
            return candidates[0] if candidates else None
        imported = self._get_imported_file_paths(current_file)
        return max(candidates, key=lambda c: (
            c.file_path == current_file, c.file_path in imported,
            _path_similarity(current_file, c.file_path), c.id))

    def _find_method(self, class_node: GraphNode, method: str,
                     expected_type: str) -> Optional[GraphNode]:
        """Find a method on a class or its nearest ancestor that defines it."""
        queue = deque([class_node])
        seen = {class_node.id}
        while queue:
            current = queue.popleft()
            for node in self.graph.get_nodes_by_name(f"{current.name}.{method}"):
                if node.file_path == current.file_path and node.type == expected_type:
                    return node
            for edge in self.graph.get_outgoing_edges(current.id):
                if edge.edge_type == "inherits" and edge.target_id not in seen:
                    seen.add(edge.target_id)
                    parent = self.graph.get_node(edge.target_id)
                    if parent:
                        queue.append(parent)
        return None

    def _find_in_parent_classes(self, qualified_name: str) -> Optional[GraphNode]:
        """Walk inheritance chain to find a method defined in a parent class.

        Given "ChildClass.method", find ChildClass, walk up inherits edges,
        and look for "ParentClass.method" in each ancestor.
        """
        class_name, method = qualified_name.rsplit(".", 1)
        # Collect all class nodes matching the name
        class_nodes = [n for n in self.graph.get_nodes_by_name(class_name)
                       if n.type == "class"]
        for class_node in class_nodes:
            # BFS up inheritance chain (max 5 levels)
            visited = {class_node.id}
            queue = [class_node.id]
            for _ in range(5):
                if not queue:
                    break
                next_queue = []
                for nid in queue:
                    for edge in self.graph.get_outgoing_edges(nid):
                        if edge.edge_type == "inherits" and edge.target_id not in visited:
                            visited.add(edge.target_id)
                            parent = self.graph.get_node(edge.target_id)
                            if parent:
                                next_queue.append(edge.target_id)
                                # Look for "ParentClass.method"
                                target_name = f"{parent.name}.{method}"
                                for fn in self.graph.get_nodes_by_name(target_name):
                                    if fn.type == "function":
                                        return fn
                queue = next_queue
        return None

    def _find_target_via_convention(
        self, name: str, current_file: str,
    ) -> Tuple[Optional[GraphNode], str]:
        """Try convention-based resolution for cross-language calls.

        Uses the ConventionResolverRegistry to match framework conventions
        like Tauri invoke → Rust #[command] functions.

        Returns (node, confidence) tuple.
        """
        if self._convention_registry is None:
            try:
                from streamrag.convention_resolvers import create_default_convention_registry
                self._convention_registry = create_default_convention_registry()
            except ImportError:
                return None, "none"

        match = self._convention_registry.resolve(
            source_file=current_file,
            called_name=name,
            graph_nodes=self.graph._nodes,
            nodes_by_name=self.graph._nodes_by_name,
            nodes_by_type=self.graph._nodes_by_type,
            callers_of=self.graph._callers_of,
        )

        if match is None:
            return None, "none"

        # Find the actual GraphNode for the matched target
        target_ids = self.graph._nodes_by_name.get(match.target_name, set())
        for nid in target_ids:
            node = self.graph._nodes.get(nid)
            if node and node.file_path == match.target_file:
                return node, match.confidence

        return None, "none"

    def _edge_exists(self, source_id: str, target_id: str, edge_type: str) -> bool:
        """Check if an edge already exists."""
        for edge in self.graph.get_outgoing_edges(source_id):
            if edge.target_id == target_id and edge.edge_type == edge_type:
                return True
        return False

    def _update_dependency_index(self, file_path: str) -> None:
        """Update the dependency index for a file (skips builtins)."""
        # Remove stale entries for this file first
        previous = self._file_dep_names.get(file_path)
        for called_name in (list(self._dependency_index) if previous is None
                            and file_path in self._tracked_files else previous or ()):
            self._dependency_index[called_name].discard(file_path)
        current: Set[str] = set()
        # Add current entries
        nodes = self.graph.get_nodes_by_file(file_path)
        for node in nodes:
            for called_name in node.properties.get("calls", []):
                if called_name not in BUILTINS and called_name not in COMMON_ATTR_METHODS:
                    self._dependency_index[called_name].add(file_path)
                    current.add(called_name)
        self._file_dep_names[file_path] = current

    def _update_module_file_index(self, file_path: str) -> None:
        """Register file path as module path with all suffix variants.

        "api/auth/auth_service.py" registers as:
          "auth_service" → file_path
          "auth.auth_service" → file_path
          "api.auth.auth_service" → file_path
        """
        module_path = file_path.replace("/", ".").replace("\\", ".")
        for ext in SUPPORTED_EXTENSIONS:
            if module_path.endswith(ext):
                module_path = module_path[:-len(ext)]
                break
        # Strip leading dots
        module_path = module_path.lstrip(".")
        if not module_path:
            return
        parts = module_path.split(".")
        # A package is importable by its own name, not as "pkg.__init__"
        if len(parts) > 1 and parts[-1] in ("__init__", "index", "mod"):
            self._register_module(module_path, file_path)
            parts = parts[:-1]
        for i in range(len(parts)):
            self._register_module(".".join(parts[i:]), file_path)

    def _register_module(self, suffix: str, file_path: str) -> None:
        """Index one dotted name, flagging it when two files claim it."""
        # First file wins for ambiguous suffixes
        if suffix not in self._module_file_index:
            self._module_file_index[suffix] = file_path
        elif self._module_file_index[suffix] != file_path:
            self._module_file_collisions.add(suffix)

    def _collect_direct_dependents(
        self, changed_file: str, changed_entity_name: str,
    ) -> Tuple[Set[str], deque]:
        """Phase 1+2: collect direct dependents and initialize BFS queue.

        Phase 1: Direct dependency index lookup
        Phase 2: Cross-file edges pointing TO entities in the changed file

        Returns (direct_set, queue) where queue is pre-seeded with
        (file_path, depth=1) tuples ready for _transitive_bfs(). The queue
        entries correspond exactly to the files in direct_set.
        """
        direct_set: Set[str] = set()
        queue: deque = deque()

        # Phase 1: Direct dependencies from index
        direct = self._dependency_index.get(changed_entity_name, set())
        for f in direct:
            if f != changed_file:
                direct_set.add(f)
                queue.append((f, 1))

        # Phase 2: Cross-file edges pointing TO entities in the changed file
        changed_nodes = self.graph.get_nodes_by_file(changed_file)
        for node in changed_nodes:
            for edge in self.graph.get_incoming_edges(node.id):
                source_node = self.graph.get_node(edge.source_id)
                if source_node and source_node.file_path != changed_file:
                    if source_node.file_path not in direct_set:
                        direct_set.add(source_node.file_path)
                        queue.append((source_node.file_path, 1))

        return direct_set, queue

    def _transitive_bfs(
        self, changed_file: str, visited: Set[str], queue: deque, max_depth: int,
    ) -> Set[str]:
        """Phase 3: Transitive BFS following INCOMING edges (callers of callers)."""
        transitive_set: Set[str] = set()
        while queue:
            current_file, depth = queue.popleft()
            if depth >= max_depth:
                continue
            file_nodes = self.graph.get_nodes_by_file(current_file)
            for node in file_nodes:
                for edge in self.graph.get_incoming_edges(node.id):
                    if edge.edge_type in ("calls", "imports", "inherits"):
                        source_node = self.graph.get_node(edge.source_id)
                        if source_node and source_node.file_path != changed_file:
                            if source_node.file_path not in visited:
                                visited.add(source_node.file_path)
                                transitive_set.add(source_node.file_path)
                                queue.append((source_node.file_path, depth + 1))
        return transitive_set

    def get_affected_files(
        self, changed_file: str, changed_entity_name: str,
        max_depth: int = 3,
        direct_only: bool = False,
    ) -> List[str]:
        """Find files affected by a change using BFS.

        Phase 1: Direct dependency index lookup
        Phase 2: Cross-file edges pointing TO entities in the changed file
        Phase 3: Transitive BFS following graph edges (capped at max_depth)

        When direct_only=True, skip Phase 3 and return only direct dependents.
        """
        direct_set, queue = self._collect_direct_dependents(changed_file, changed_entity_name)

        if direct_only:
            return list(direct_set)

        visited = set(direct_set)
        transitive = self._transitive_bfs(changed_file, visited, queue, max_depth)
        return list(direct_set | transitive)

    def get_affected_files_structured(
        self, changed_file: str, changed_entity_name: str,
        max_depth: int = 3,
    ) -> Dict[str, List[str]]:
        """Find affected files, separated into direct and transitive.

        Returns {"direct": [...], "transitive": [...]}.
        Phase 1+2 results go into "direct".
        Phase 3 results (excluding direct) go into "transitive".
        """
        direct_set, queue = self._collect_direct_dependents(changed_file, changed_entity_name)

        visited = set(direct_set)
        transitive_set = self._transitive_bfs(changed_file, visited, queue, max_depth)

        return {
            "direct": list(direct_set),
            "transitive": list(transitive_set),
        }

    def remove_file(self, file_path: str) -> List[GraphOperation]:
        """Remove all nodes and edges for a file. Returns list of removal operations."""
        operations: List[GraphOperation] = []
        nodes = self.graph.get_nodes_by_file(file_path)
        for node in list(nodes):
            self.graph.remove_node(node.id)
            operations.append(GraphOperation(
                op_type="remove_node",
                node_id=node.id,
                node_type=node.type,
                properties={"name": node.name},
            ))
        # Clean bridge caches
        self._file_contents.pop(file_path, None)
        self._tracked_files.discard(file_path)
        self._file_dep_names.pop(file_path, None)
        self._content_hashes.pop(file_path, None)
        self._semantic_paths.pop(file_path, None)
        # Clean dependency index entries referencing this file
        for key in list(self._dependency_index.keys()):
            self._dependency_index[key].discard(file_path)
            if not self._dependency_index[key]:
                del self._dependency_index[key]
        # Clean module_file_index entries pointing to this file
        for key in list(self._module_file_index.keys()):
            if self._module_file_index[key] == file_path:
                del self._module_file_index[key]
                self._module_file_collisions.discard(key)
        return operations

    def get_module_exports(self, file_path: str) -> List[str]:
        """Get module exports: __all__ if defined, else all top-level names."""
        nodes = self.graph.get_nodes_by_file(file_path)
        for node in nodes:
            if node.name == "__all__" and node.type == "variable":
                return list(node.properties.get("uses", []))
        # Fallback: all top-level names (no dot = not nested)
        return [n.name for n in nodes
                if n.type in ("function", "class", "variable")
                and "." not in n.name
                and n.name != "__all__"]

    def check_new_cycles(self, file_path: str) -> List[List[str]]:
        """Check for new circular dependencies involving the changed file.

        Uses default min_confidence="medium" to filter false positives from
        low-confidence edges (name coincidences).
        """
        all_cycles = self.graph.find_cycles(exclude_tests=True)
        return [c for c in all_cycles if file_path in c]

    def check_new_dead_code(self, file_path: str) -> List[GraphNode]:
        """Check for dead code in the changed file only."""
        all_dead = self.graph.find_dead_code(exclude_tests=True, exclude_framework=True)
        return [n for n in all_dead if n.file_path == file_path]

    def snapshot(self) -> "DeltaGraphBridge":
        """Deep copy the bridge including graph, caches, and dependency index."""
        new_bridge = DeltaGraphBridge(self.graph.snapshot(),
                                      extractor_registry=self._registry)
        new_bridge._file_contents = dict(self._file_contents)
        new_bridge._tracked_files = set(self._tracked_files)
        new_bridge._dependency_index = defaultdict(
            set, {k: set(v) for k, v in self._dependency_index.items()}
        )
        new_bridge._module_file_index = dict(self._module_file_index)
        new_bridge._module_file_collisions = set(self._module_file_collisions)
        new_bridge._resolution_stats = dict(self._resolution_stats)
        new_bridge._last_confidence = self._last_confidence
        new_bridge._ambiguous_edges = list(self._ambiguous_edges)
        new_bridge._resolution_cache = dict(self._resolution_cache)
        new_bridge._convention_registry = self._convention_registry
        return new_bridge

    @staticmethod
    def _positions_overlap(e1: ASTEntity, e2: ASTEntity) -> bool:
        """Check if two entities overlap in position."""
        if e1.line_start == e2.line_start:
            return True
        return e1.line_start <= e2.line_end and e2.line_start <= e1.line_end
