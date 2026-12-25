"""Follow JavaScript and TypeScript imports to the definitions they name.

ES modules say exactly where a name comes from, so nothing here is guessed:
a name is imported, defined in the file, or not part of the project.
"""

import os
import posixpath
from typing import TYPE_CHECKING, Any, NamedTuple, Optional, Set, Union

from streamrag.models import GraphNode

if TYPE_CHECKING:
    from streamrag.bridge._original import DeltaGraphBridge

JS_EXTENSIONS = (".ts", ".tsx", ".mts", ".cts", ".js", ".jsx", ".mjs", ".cjs")
ALIASES = ("@/", "~/")  # Conventional names for the source root
DEFINITIONS = ("function", "class", "variable")


class Namespace(NamedTuple):
    """A whole module bound to one name: `import * as util from './util'`."""

    file: str


Target = Union[GraphNode, Namespace, None]


def is_js(path: str) -> bool:
    """Whether a file uses JavaScript module rules."""
    return path.lower().endswith(JS_EXTENSIONS)


class JsModules:
    """Import resolution over the graph of a bridge."""

    def __init__(self, bridge: "DeltaGraphBridge") -> None:
        self._bridge = bridge

    def _indexed(self, path: str) -> bool:
        return bool(self._bridge.graph.get_nodes_by_file(path))

    def module_file(self, module: str, current_file: str) -> Optional[str]:
        """The project file an import specifier names."""
        if module.startswith(ALIASES):
            stem = os.path.splitext(module[2:])[0] if is_js(module) else module[2:]
            return self._bridge._get_module_file(stem.replace("/", "."))
        if not module.startswith("."):
            return None
        path = posixpath.normpath(posixpath.join(posixpath.dirname(current_file), module))
        stems = [path]
        if is_js(path):  # './util.js' is how TypeScript spells './util.ts'
            if self._indexed(path):
                return path
            stems.insert(0, posixpath.splitext(path)[0])
        for stem in stems:
            for ending in ("", "/index"):
                for extension in JS_EXTENSIONS:
                    candidate = posixpath.normpath(stem + ending + extension)
                    if self._indexed(candidate):
                        return candidate
        return None

    def _node(self, file: str, kind: str, name: str) -> Optional[GraphNode]:
        graph = self._bridge.graph
        for node_id in graph._nodes_by_name.get(name, ()):
            node = graph.get_node(node_id)
            if node and node.file_path == file and node.type == kind:
                return node
        return None

    def export(self, file: str, name: str, seen: Optional[Set[Any]] = None) -> Target:
        """What a module exports under a name, through any re-exports."""
        seen = seen if seen is not None else set()
        if (file, name) in seen:
            return None
        seen.add((file, name))
        for kind in DEFINITIONS:
            node = self._node(file, kind, name)
            if node:
                return node
        passed_on = self._node(file, "import", name)
        if passed_on:
            return self._follow(passed_on, seen)
        for node in self._bridge.graph.get_nodes_by_file(file):
            if node.type == "import" and node.properties.get("params") == ["export *"]:
                found = self._follow_star(node, name, seen)
                if found:
                    return found
        return None

    def _follow_star(self, node: GraphNode, name: str, seen: Set[Any]) -> Target:
        module = node.properties["imports"][0][0]
        file = self.module_file(module, node.file_path)
        return self.export(file, name, seen) if file else None

    def _follow(self, node: GraphNode, seen: Set[Any]) -> Target:
        for module, original in node.properties.get("imports", []):
            # `export default Button` is recorded as an import from the file itself
            file = self.module_file(module, node.file_path) if module else node.file_path
            if not file:
                continue
            if original == "*":
                return Namespace(file)
            return self.export(file, original, seen) or self.export(file, "default", seen)
        return None

    def binding(self, name: str, current_file: str) -> Optional[GraphNode]:
        """The import that brings a name into a file from inside the project."""
        node = self._node(current_file, "import", name)
        if node and any(m.startswith((".",) + ALIASES) for m, _ in node.properties.get("imports", [])):
            return node
        return None

    def reference(self, name: str, binding: GraphNode, expected_type: str) -> Optional[GraphNode]:
        """The definition meant by `name`, whose first part is an import."""
        parts = name.split(".")[1:]
        target = self._follow(binding, set())
        while parts and isinstance(target, Namespace):
            target = self.export(target.file, parts.pop(0))
        if not isinstance(target, GraphNode):
            return None
        if parts:
            if target.type == "class":
                return self._bridge._find_method(target, parts[0], expected_type)
            return self._node(target.file_path, expected_type, f"{target.name}.{parts[0]}")
        return target if target.type == expected_type else None

    def own_method(self, name: str, current_file: str, expected_type: str) -> Optional[GraphNode]:
        """`Class.method` for a class in the same file, inherited methods included."""
        owner, _, method = name.partition(".")
        cls = self._node(current_file, "class", owner) if method else None
        return self._bridge._find_method(cls, method, expected_type) if cls else None

    def is_module(self, file: str) -> bool:
        """Whether a file imports anything, so unknown names in it are globals."""
        return any(n.type == "import" for n in self._bridge.graph.get_nodes_by_file(file))
