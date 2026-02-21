#!/usr/bin/env python3
"""PreToolUse hook: injects StreamRAG context when reading a file.

Triggered on Read. Sends request to daemon for fast in-memory lookup.
Falls back to direct graph loading if daemon is unavailable.

Uses embedding-based injection gating to decide whether to inject context:
- Hub files (high cross-file connectivity) get full hub-format context
- Mid-tier files get compact mini-format context
- Leaf files (no cross-file connections) get no injection (silence)

FeedbackTracker dampens injection when Claude ignores injected context.
"""

import json
import os
import sys
import signal
import time

# Timeout safety: 2 seconds max (SIGALRM is Unix-only)
if hasattr(signal, "SIGALRM"):
    signal.signal(signal.SIGALRM, lambda *_: sys.exit(0))
    signal.alarm(2)

# Add plugin root to Python path
PLUGIN_ROOT = os.environ.get("CLAUDE_PLUGIN_ROOT")
if PLUGIN_ROOT:
    parent_dir = os.path.dirname(PLUGIN_ROOT)
    if parent_dir not in sys.path:
        sys.path.insert(0, parent_dir)
    if PLUGIN_ROOT not in sys.path:
        sys.path.insert(0, PLUGIN_ROOT)

try:
    from streamrag.models import SUPPORTED_EXTENSIONS
except ImportError as e:
    print(json.dumps({
        "systemMessage": f"[StreamRAG] Plugin import failed: {e}. Context injection disabled."
    }), file=sys.stdout)
    sys.exit(0)


# ── Turn dampening via file-based session state ──────────────────────

_STATE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "streamrag", "session_state")

def _get_session_state(session_id):
    """Load session state (read count, injected entities) from disk."""
    os.makedirs(_STATE_DIR, exist_ok=True)
    state_file = os.path.join(_STATE_DIR, f"{session_id}.json")
    try:
        with open(state_file, "r") as f:
            state = json.load(f)
        # Reset if state is stale (>10 minutes since last update)
        if time.time() - state.get("last_update", 0) > 600:
            return {"read_count": 0, "injected_entities": [], "last_update": time.time()}
        return state
    except (FileNotFoundError, json.JSONDecodeError):
        return {"read_count": 0, "injected_entities": [], "last_update": time.time()}

def _save_session_state(session_id, state):
    """Save session state to disk."""
    os.makedirs(_STATE_DIR, exist_ok=True)
    state_file = os.path.join(_STATE_DIR, f"{session_id}.json")
    state["last_update"] = time.time()
    try:
        with open(state_file, "w") as f:
            json.dump(state, f)
    except OSError:
        pass

def _load_feedback_tracker(state):
    """Reconstruct a FeedbackTracker from session state."""
    from streamrag.gating.feedback import FeedbackTracker
    tracker = FeedbackTracker()
    tracker.consecutive_ignores = state.get("consecutive_ignores", 0)
    tracker.last_injected = set(state.get("last_injected", []))
    return tracker


def _save_feedback_state(state, tracker):
    """Persist FeedbackTracker fields into session state dict."""
    state["consecutive_ignores"] = tracker.consecutive_ignores
    state["last_injected"] = list(tracker.last_injected)


def _fallback_read_context(input_data, file_path, injected_entities=None,
                           feedback_tracker=None):
    """Load graph from disk, apply injection gating, and build context."""
    from streamrag.storage.memory import load_project_state, load_state

    project_path = input_data.get("project_path", os.getcwd())
    bridge = load_project_state(project_path)
    if bridge is None:
        bridge = load_state(input_data.get("session_id", "default"))
    if bridge is None:
        return {
            "systemMessage": "[StreamRAG] No code graph yet. It will initialize on your first file edit."
        }, []

    nodes = bridge.graph.get_nodes_by_file(file_path)
    if not nodes:
        for fp in set(n.file_path for n in bridge.graph._nodes.values()):
            if fp.endswith(file_path) or file_path.endswith(fp) or file_path in fp:
                nodes = bridge.graph.get_nodes_by_file(fp)
                file_path = fp
                break

    if not nodes:
        return {}, []

    if hasattr(bridge, '_hierarchical') and bridge._hierarchical:
        bridge._hierarchical.access_file(file_path)

    # ── Injection gating ──────────────────────────────────────────────
    from streamrag.gating.injection_gate import InjectionGate
    gate = InjectionGate(bridge.graph)
    decision = gate.should_inject_on_read(file_path)

    if not decision.should_inject:
        return {}, []

    # Apply feedback dampening to budget
    budget = decision.budget
    if feedback_tracker is not None:
        multiplier = feedback_tracker.budget_multiplier()
        if multiplier == 0.0:
            return {}, []
        budget = int(budget * multiplier)

    try:
        if decision.format_type == "hub":
            from streamrag.agent.context_builder import format_hub_context
            msg = format_hub_context(bridge, file_path, budget=budget)
        else:
            # "mini" or any other format — use rich context
            from streamrag.agent.context_builder import get_context_for_file, format_rich_context
            context = get_context_for_file(bridge, file_path)

            # Entity deduplication: filter out already-injected entities
            if injected_entities is not None:
                injected_set = set(injected_entities)
                context["entities"] = [
                    e for e in context.get("entities", [])
                    if e["name"] not in injected_set
                ]

            msg = format_rich_context(context, max_chars=budget)

        # Collect entity names from the nodes for tracking
        new_entities = [n.name for n in nodes if n.type in ("function", "class")]
        # Deduplicate against already-injected
        if injected_entities is not None:
            injected_set = set(injected_entities)
            new_entities = [n for n in new_entities if n not in injected_set]

    except Exception:
        basename = os.path.basename(file_path)
        entity_count = len([n for n in nodes if n.type in ("function", "class")])
        msg = f"[StreamRAG] {basename}: {entity_count} entities"
        new_entities = []

    return {"systemMessage": msg}, new_entities


def main():
    try:
        raw_input = sys.stdin.read()
        input_data = json.loads(raw_input)
    except (json.JSONDecodeError, IOError):
        sys.exit(0)

    tool_name = input_data.get("tool_name", "")
    if tool_name != "Read":
        sys.exit(0)

    tool_input = input_data.get("tool_input", {})
    file_path = tool_input.get("file_path", "")
    if not file_path:
        sys.exit(0)

    if not any(file_path.endswith(ext) for ext in SUPPORTED_EXTENSIONS):
        print(json.dumps({}), file=sys.stdout)
        sys.exit(0)

    # Load session state and feedback tracker
    session_id = input_data.get("session_id", "default")
    state = _get_session_state(session_id)
    read_count = state.get("read_count", 0)
    injected_entities = state.get("injected_entities", [])
    feedback_tracker = _load_feedback_tracker(state)

    # Check feedback dampening — skip if multiplier is 0.0
    if feedback_tracker.budget_multiplier() == 0.0:
        sys.exit(0)

    # Fast path: daemon
    # NOTE: The daemon path intentionally skips FeedbackTracker updates.
    # The daemon manages its own injection gating (InjectionGate) in-process
    # and does not rely on file-based feedback state. FeedbackTracker dampening
    # only applies to the fallback path below, where the hook loads the graph
    # from disk and needs a lightweight mechanism to avoid over-injection.
    # Full usage-based feedback (check_usage) is deferred to v4 MCP tools.
    project_path = input_data.get("project_path", os.getcwd())
    try:
        from streamrag.daemon_client import ensure_daemon, send_request
        if ensure_daemon(project_path):
            response = send_request(project_path, {
                "cmd": "get_read_context",
                "file_path": file_path,
                "project_path": project_path,
                "session_id": session_id,
                "injected_entities": injected_entities,
            }, timeout=1.5)
            if response is not None:
                # Update session state
                state["read_count"] = read_count + 1
                # Track new entities from daemon response
                msg = response.get("systemMessage", "")
                if msg:
                    state["injected_entities"] = injected_entities[-50:]  # Keep last 50
                _save_session_state(session_id, state)
                print(json.dumps(response), file=sys.stdout)
                sys.exit(0)
    except Exception:
        pass

    # Fallback: direct graph loading with injection gating
    result, new_entities = _fallback_read_context(
        input_data, file_path,
        injected_entities=injected_entities,
        feedback_tracker=feedback_tracker,
    )

    # Update session state
    state["read_count"] = read_count + 1
    state["injected_entities"] = (injected_entities + new_entities)[-50:]  # Keep last 50
    # Record injection for feedback tracking
    if new_entities:
        feedback_tracker.record_injection(new_entities)
    _save_feedback_state(state, feedback_tracker)
    _save_session_state(session_id, state)

    print(json.dumps(result), file=sys.stdout)
    sys.exit(0)


if __name__ == "__main__":
    main()
