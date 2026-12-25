"""Run the MCP tools inside the daemon, next to the live graph.

Shipping the graph to the MCP process after every edit costs seconds on a
large repository; shipping the question to the graph costs milliseconds.
"""

from typing import Any, Callable, Dict


class _Collector:
    """Stands in for the MCP app and records the tool functions."""

    def __init__(self) -> None:
        self.tools: Dict[str, Callable[..., str]] = {}

    def tool(self, *_args: Any, **_kwargs: Any) -> Callable:
        def decorate(fn: Callable[..., str]) -> Callable[..., str]:
            self.tools = {**self.tools, fn.__name__: fn}
            return fn
        return decorate


class ToolHost:
    """The server interface the tools expect, backed by a daemon in-process."""

    def __init__(self, daemon: Any) -> None:
        from streamrag.mcp_tools import register_all_tools

        self._daemon = daemon
        self.project_path: str = daemon.project_path
        collector = _Collector()
        register_all_tools(collector, self)
        self._tools = collector.tools

    def _ensure_graph_loaded(self) -> Any:
        return self._daemon._ensure_bridge()

    def _query_daemon(self, request: dict, timeout: float = 2.0) -> dict:
        return self._daemon.dispatch(request)

    def call(self, name: str, arguments: Dict[str, Any]) -> str:
        """Run one tool. Raises KeyError for an unknown name."""
        return self._tools[name](**arguments)
