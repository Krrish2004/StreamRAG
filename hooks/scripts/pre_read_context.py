#!/usr/bin/env python3
"""PreToolUse hook: injects StreamRAG context when reading a file.

Triggered on Read. Sends request to daemon for fast in-memory lookup.
Falls back to direct graph loading if daemon is unavailable.

Includes turn dampening to prevent context feedback loops:
- After 5 Read calls in a session: reduce context budget by 50%
- After 10 Read calls: skip context injection entirely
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

def _get_dampened_budget(read_count, base_budget=1000):
    """Calculate context budget based on how many reads have occurred.

    Returns None if context should be skipped entirely.
    """
    if read_count >= 10:
        return None  # Skip context injection
    if read_count >= 5:
        return base_budget // 2  # Half budget
    return base_budget


def _fallback_read_context(input_data, file_path, budget=1000, injected_entities=None):
    """Original logic: load graph from disk and build context."""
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

    try:
        from streamrag.agent.context_builder import get_context_for_file, format_rich_context
        context = get_context_for_file(bridge, file_path)

        # Entity deduplication: filter out already-injected entities
        new_entities = []
        if injected_entities is not None:
            injected_set = set(injected_entities)
            filtered = []
            for e in context.get("entities", []):
                if e["name"] not in injected_set:
                    filtered.append(e)
                    new_entities.append(e["name"])
            context["entities"] = filtered
        else:
            new_entities = [e["name"] for e in context.get("entities", [])]

        msg = format_rich_context(context, max_chars=budget)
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

    # Load session state for turn dampening
    session_id = input_data.get("session_id", "default")
    state = _get_session_state(session_id)
    read_count = state.get("read_count", 0)
    injected_entities = state.get("injected_entities", [])

    # Check if we should dampen or skip
    base_budget = int(os.environ.get("STREAMRAG_CONTEXT_BUDGET", "1000"))
    budget = _get_dampened_budget(read_count, base_budget)
    if budget is None:
        # Skip context injection entirely after 10 reads
        sys.exit(0)

    # Fast path: daemon
    project_path = input_data.get("project_path", os.getcwd())
    try:
        from streamrag.daemon_client import ensure_daemon, send_request
        if ensure_daemon(project_path):
            response = send_request(project_path, {
                "cmd": "get_read_context",
                "file_path": file_path,
                "project_path": project_path,
                "session_id": session_id,
                "budget": budget,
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

    # Fallback: direct graph loading
    result, new_entities = _fallback_read_context(
        input_data, file_path, budget=budget, injected_entities=injected_entities
    )

    # Update session state
    state["read_count"] = read_count + 1
    state["injected_entities"] = (injected_entities + new_entities)[-50:]  # Keep last 50
    _save_session_state(session_id, state)

    print(json.dumps(result), file=sys.stdout)
    sys.exit(0)


if __name__ == "__main__":
    main()
