"""Structural similarity scoring for cross-file edge resolution."""

from collections import defaultdict, deque
from typing import Dict, Optional, Set

from streamrag.graph import LiquidGraph
from streamrag.models import GraphNode


def _path_similarity(file_a: str, file_b: str) -> float:
    """Score how similar two file paths are by shared directory prefix.

    Normalized to 0.0-1.0 range.
    """
    parts_a = file_a.split("/")
    parts_b = file_b.split("/")
    shared = 0
    for a, b in zip(parts_a, parts_b):
        if a == b:
            shared += 1
        else:
            break
    max_parts = max(len(parts_a), len(parts_b))
    if max_parts == 0:
        return 0.0
    return shared / max_parts


def _trigram_set(s: str) -> Set[str]:
    """Return the set of character trigrams for a string."""
    if len(s) < 3:
        return {s} if s else set()
    return {s[i:i + 3] for i in range(len(s) - 2)}


class EntitySimilarityScorer:
    """Score cross-file candidate nodes using structural signals.

    Combines import affinity, co-reference frequency, call graph proximity,
    name similarity, and path similarity into a 0.0-1.0 score.
    """

    def __init__(self, graph: LiquidGraph) -> None:
        """Initialize similarity calculator with graph.

        Args:
            graph: LiquidGraph to analyze for similarity metrics
        """
        self._graph = graph
        self._import_index: Dict[str, Set[str]] = {}  # file -> files it imports from
        self._coref_index: Dict[str, Set[str]] = {}   # entity_name -> files referencing it
        self._file_refs: Dict[str, Set[str]] = {}     # file -> set of entity names referenced
        self._neighbors: Dict[str, Set[str]] = {}     # file -> files one import away
        self._file_distances: Dict[str, Dict[str, int]] = {}  # file -> hops to others
        self._indexes_built = False

    def invalidate(self) -> None:
        """Mark indexes stale; they are rebuilt only if a tie needs scoring."""
        self._indexes_built = False

    def build_indexes(self) -> None:
        """Build import and co-reference indexes from graph."""
        self._import_index.clear()
        self._coref_index.clear()
        self._file_refs.clear()
        self._file_distances.clear()
        self._neighbors.clear()

        # Build import index: for each file, which files does it import from?
        for node in self._graph.get_all_nodes():
            if node.type != "import":
                continue
            source_file = node.file_path
            if source_file not in self._import_index:
                self._import_index[source_file] = set()
            for edge in self._graph.get_outgoing_edges(node.id):
                if edge.edge_type == "imports":
                    target = self._graph.get_node(edge.target_id)
                    if target:
                        self._import_index[source_file].add(target.file_path)

        for source_file, targets in self._import_index.items():
            for target_file in targets:
                self._neighbors.setdefault(source_file, set()).add(target_file)
                self._neighbors.setdefault(target_file, set()).add(source_file)

        # Build co-reference index + reverse file-refs index
        for node in self._graph.get_all_nodes():
            calls = node.properties.get("calls", [])
            uses = node.properties.get("uses", [])
            type_refs = node.properties.get("type_refs", [])
            inherits = node.properties.get("inherits", [])
            all_refs = set(calls) | set(uses) | set(type_refs) | set(inherits)
            for name in all_refs:
                if name not in self._coref_index:
                    self._coref_index[name] = set()
                self._coref_index[name].add(node.file_path)
            # Reverse index: file -> all entity names it references
            if all_refs:
                if node.file_path not in self._file_refs:
                    self._file_refs[node.file_path] = set()
                self._file_refs[node.file_path].update(all_refs)

        self._indexes_built = True

    def score(self, source_file: str, candidate_node: GraphNode) -> float:
        """Score a candidate node for cross-file edge resolution.

        Returns 0.0-1.0 score combining multiple signals.
        """
        if not self._indexes_built:
            self.build_indexes()

        target_file = candidate_node.file_path
        if source_file == target_file:
            return 0.5  # Same-file matches get a neutral score

        import_score = self._import_affinity(source_file, target_file)
        coref_score = self._coref_frequency(source_file, target_file)
        distance_score = self._graph_distance(source_file, target_file)
        name_score = self._name_similarity(
            source_file.rsplit("/", 1)[-1].rsplit(".", 1)[0],
            target_file.rsplit("/", 1)[-1].rsplit(".", 1)[0],
        )
        path_score = _path_similarity(source_file, target_file)

        return (
            0.4 * import_score
            + 0.25 * coref_score
            + 0.2 * distance_score
            + 0.1 * name_score
            + 0.05 * path_score
        )

    def _import_affinity(self, file_a: str, file_b: str) -> float:
        """1.0 if file_a imports from file_b, 0.5 if transitive, 0.0 otherwise."""
        direct_imports = self._import_index.get(file_a, set())
        if file_b in direct_imports:
            return 1.0

        # Check transitive (1 hop): does any file that file_a imports also import file_b?
        for intermediate in direct_imports:
            transitive = self._import_index.get(intermediate, set())
            if file_b in transitive:
                return 0.5

        # Also check reverse: does file_b import from file_a?
        reverse_imports = self._import_index.get(file_b, set())
        if file_a in reverse_imports:
            return 0.8

        return 0.0

    def _coref_frequency(self, file_a: str, file_b: str) -> float:
        """Score based on how many shared entity references exist between files.

        Uses reverse file-refs index for O(min(|refs_a|, |refs_b|)) lookup.
        """
        refs_a = self._file_refs.get(file_a, set())
        refs_b = self._file_refs.get(file_b, set())
        if not refs_a or not refs_b:
            return 0.0
        shared = len(refs_a & refs_b)
        # Normalize: cap at 10 shared references -> 1.0
        return min(shared / 10.0, 1.0)

    def _graph_distance(self, file_a: str, file_b: str) -> float:
        """1.0 / (1 + BFS_distance) between files in the import graph."""
        return 1.0 / (1 + self._bfs_file_distance(file_a, file_b))

    def _bfs_file_distance(self, file_a: str, file_b: str, max_depth: int = 5) -> int:
        """Hops between two files over imports, in either direction.

        Only imports count: they are linked before anything is scored, so the
        result does not depend on the order in which calls get resolved.
        Returns max_depth + 1 if unreachable within max_depth.
        """
        distances = self._file_distances.get(file_a)
        if distances is None:
            distances = self._file_distances[file_a] = self._distances_from(file_a, max_depth)
        return distances.get(file_b, max_depth + 1)

    def _distances_from(self, start: str, max_depth: int) -> Dict[str, int]:
        distances = {start: 0}
        queue: deque = deque([start])
        while queue:
            current = queue.popleft()
            if distances[current] >= max_depth:
                continue
            for neighbor in self._neighbors.get(current, ()):
                if neighbor not in distances:
                    distances[neighbor] = distances[current] + 1
                    queue.append(neighbor)
        return distances

    def _name_similarity(self, name_a: str, name_b: str) -> float:
        """Jaccard similarity on character trigrams of entity names."""
        tris_a = _trigram_set(name_a.lower())
        tris_b = _trigram_set(name_b.lower())
        if not tris_a and not tris_b:
            return 0.0
        intersection = len(tris_a & tris_b)
        union = len(tris_a | tris_b)
        if union == 0:
            return 0.0
        return intersection / union
