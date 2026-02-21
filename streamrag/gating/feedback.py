"""Feedback tracker for usage-based dampening of context injection."""

from __future__ import annotations

from typing import Set


class FeedbackTracker:
    """Tracks whether Claude uses injected context to adjust future injection.

    Monitors consecutive ignores of injected entities and provides dampening
    signals (budget multiplier, should_dampen flag) so the injection system
    can back off when context is not being used.
    """

    def __init__(self) -> None:
        self.last_injected: Set[str] = set()
        self.consecutive_ignores: int = 0

    def record_injection(self, entity_names: list) -> None:
        """Record which entities were just injected."""
        self.last_injected = set(entity_names)

    def check_usage(self, tool_args: str) -> bool:
        """Check if any injected entity name appears in tool_args (case-insensitive).

        If found: reset consecutive_ignores to 0, return True.
        If not found: increment consecutive_ignores, return False.

        NOTE: This method is currently a **placeholder for v4's MCP feedback loop**.
        It is not called from any hook because hooks (PreToolUse, UserPromptSubmit)
        cannot observe Claude's subsequent responses or tool calls. Wiring this
        into hooks would require a PostToolUse or PostResponse hook that can
        inspect Claude's output — which is only feasible with MCP server tools
        (v4) where the tool handler can see the full conversation context.
        The method and its tests are retained so that the v4 MCP integration
        can call ``tracker.check_usage(tool_args)`` directly.
        """
        tool_args_lower = tool_args.lower()
        for name in self.last_injected:
            if name.lower() in tool_args_lower:
                self.consecutive_ignores = 0
                return True
        self.consecutive_ignores += 1
        return False

    def should_dampen(self) -> bool:
        """Return True if consecutive_ignores >= 3."""
        return self.consecutive_ignores >= 3

    def budget_multiplier(self) -> float:
        """Return a multiplier for the injection budget.

        - 1.0 if ignores < 2
        - 0.5 if ignores == 2
        - 0.0 if ignores >= 3
        """
        if self.consecutive_ignores < 2:
            return 1.0
        elif self.consecutive_ignores == 2:
            return 0.5
        else:
            return 0.0

    def reset(self) -> None:
        """Clear all state."""
        self.last_injected = set()
        self.consecutive_ignores = 0
