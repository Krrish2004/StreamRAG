"""Main bridge processor orchestrating code change processing.

This is a lightweight wrapper that delegates to the original implementation
while providing a clean interface for the refactored modules.

The refactoring is in progress - this file will eventually contain the
full implementation once all modules are fully extracted and tested.
"""
import gc
from typing import List, Optional, Dict, Any
import psutil

from streamrag.graph import LiquidGraph
from streamrag.models import CodeChange, GraphNode, GraphEdge, GraphOperation
from streamrag.bridge.constants import (
    DEFAULT_MEMORY_LIMIT_MB,
    MEMORY_WARNING_THRESHOLD,
    BATCH_SIZE_DEFAULT,
    BATCH_SIZE_GC_TRIGGER
)
from streamrag.bridge.external_detector import ExternalDetector
from streamrag.bridge.node_finder import NodeFinder
from streamrag.bridge.edge_creator import EdgeCreator
from streamrag.bridge.edge_resolver import EdgeResolver
from streamrag.bridge._original import DeltaGraphBridge as OriginalBridge


class DeltaGraphBridge:
    """Orchestrates processing of code changes into graph updates.

    Refactored from monolithic 1738-line file into focused modules:
    - ExternalDetector: Filter non-user code
    - NodeFinder: Resolve names to nodes
    - EdgeCreator: Create edges (first pass)
    - EdgeResolver: Resolve forward references (second pass)

    This class coordinates the workflow while delegating to the original
    implementation during the refactoring transition period.
    """

    def __init__(
        self,
        graph: LiquidGraph = None,
        extractor_registry = None,
        versioned: bool = False,
        memory_limit_mb: int = DEFAULT_MEMORY_LIMIT_MB,
        batch_size: int = BATCH_SIZE_DEFAULT,
        language: str = "python"
    ):
        """Initialize bridge processor.

        Args:
            graph: Code graph to update (created if None)
            extractor_registry: Language extractor registry (optional)
            versioned: Whether to enable versioning (default False)
            memory_limit_mb: Memory limit in MB (default 2048)
            batch_size: Files per batch (default 100)
            language: Programming language (default "python")
        """
        # Delegate to original implementation
        self._original = OriginalBridge(
            graph=graph,
            extractor_registry=extractor_registry,
            versioned=versioned,
            memory_limit_mb=memory_limit_mb,
            batch_size=batch_size
        )

        # Expose graph and settings for compatibility
        self.graph = self._original.graph
        self._memory_limit_mb = memory_limit_mb
        self._batch_size = batch_size
        self._language = language

        # Initialize focused modules (for future use)
        self.external_detector = ExternalDetector(language, graph=self.graph)
        self.node_finder = NodeFinder(self.graph, self.external_detector)
        self.edge_creator = EdgeCreator(self.graph, self.node_finder)
        self.edge_resolver = EdgeResolver(self.graph, self.node_finder)

        # Memory monitoring
        self._process = psutil.Process()

    def process_change(self, change: CodeChange) -> List[GraphOperation]:
        """Process a code change into graph updates.

        Args:
            change: Code change to process

        Returns:
            List of graph operations performed
        """
        return self._original.process_change(change)

    def get_memory_usage(self) -> float:
        """Get current memory usage in MB.

        Returns:
            Memory usage in megabytes
        """
        memory_bytes = self._process.memory_info().rss
        return memory_bytes / 1024 / 1024

    def _is_near_memory_limit(self, threshold: float = MEMORY_WARNING_THRESHOLD) -> bool:
        """Check if near memory limit.

        Args:
            threshold: Warning threshold (default 0.9 = 90%)

        Returns:
            True if current usage >= threshold * limit
        """
        current_mb = self.get_memory_usage()
        return current_mb >= (self._memory_limit_mb * threshold)

    def process_files_batched(
        self,
        file_paths: List[str],
        show_progress: bool = False
    ) -> int:
        """Process files in batches with memory management.

        Args:
            file_paths: List of file paths to process
            show_progress: Whether to show progress bar

        Returns:
            Number of files successfully processed
        """
        return self._original.process_files_batched(file_paths, show_progress)

    def process_directory(self, directory: str, show_progress: bool = True) -> int:
        """Process all supported source files in a directory.

        Args:
            directory: Directory path
            show_progress: Whether to show progress

        Returns:
            Number of files successfully processed
        """
        return self._original.process_directory(directory, show_progress)

    def upsert_file(self, file_path: str) -> List:
        """Add or update a single file in the graph.

        Reads the file, extracts entities, and processes it as a change.
        If the file was already in the graph, existing nodes are updated.

        Args:
            file_path: Path to the source file

        Returns:
            List of GraphOperations performed
        """
        return self._original.process_file_addition(file_path)

    def get_file_content(self, file_path: str) -> str:
        """Get cached file content.

        Args:
            file_path: Path to file

        Returns:
            File content from cache
        """
        return self._original._file_contents.get(file_path, "")

    def get_stats(self) -> Dict[str, int]:
        """Get processing statistics.

        Returns:
            Dict with resolution stats from the original bridge
        """
        return dict(self._original._resolution_stats)

    @property
    def version(self) -> int:
        """Get current version (for versioned bridges).

        Returns:
            Current version number
        """
        return getattr(self._original, 'version', 0)

    # Delegate other methods and attributes to original implementation
    def __getattr__(self, name):
        """Delegate missing attributes to the original DeltaGraphBridge implementation.

        This wrapper delegates most attributes to self._original (DeltaGraphBridge),
        enabling incremental refactoring without breaking existing code. Only
        attributes explicitly defined on DeltaGraphBridgeWrapper take precedence.

        Delegation pattern allows gradual migration from monolithic _original.py
        to modular processor components.

        Args:
            name: Attribute name to look up

        Returns:
            Attribute value from _original implementation

        Raises:
            AttributeError: If attribute doesn't exist on _original either
        """
        return getattr(self._original, name)

    def __setattr__(self, name, value):
        """Route attribute setting to wrapper vs. delegated original implementation.

        Routing logic:
        - Wrapper attributes (graph, _original, etc.): Set on wrapper
        - Delegated attributes (everything else): Set on self._original

        This ensures that attributes owned by the wrapper (like self.graph) are
        stored on the wrapper instance, while attributes owned by the original
        implementation are delegated properly.

        Special case: During __init__, _original doesn't exist yet, so set all
        attributes on wrapper temporarily.

        Args:
            name: Attribute name to set
            value: Value to assign

        Returns:
            None (mutates either self or self._original)
        """
        # These attributes belong to the wrapper itself
        wrapper_attrs = {
            '_original', 'graph', '_memory_limit_mb', '_batch_size', '_language',
            'external_detector', 'node_finder', 'edge_creator', 'edge_resolver',
            '_process'
        }

        if name in wrapper_attrs or not hasattr(self, '_original'):
            # Set on wrapper
            super().__setattr__(name, value)
        else:
            # Delegate to original implementation
            setattr(self._original, name, value)
