#!/usr/bin/env python3
"""UserPromptSubmit hook: injects graph-aware planning context before Claude plans.

When the user asks a code relationship question (e.g., "what breaks if I refactor X?"),
this hook provides relevant graph context BEFORE Claude starts exploring, so it can
go straight to the right files instead of grepping blindly.

Includes:
- Query-type-aware budgets (dependency=500, impact=1500, architecture=2500, cross-module=2000)
- Relevance scoring for entity injection
- Session state tracking for entity deduplication
"""

import json
import os
import sys
import signal
import time
import re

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
    from streamrag.storage.memory import load_project_state, load_state
    from streamrag.classify import classify_explore_prompt
except ImportError:
    sys.exit(0)


# ── Query-type budget mapping ────────────────────────────────────────

QUERY_BUDGETS = {
    "callers": 800,
    "callees": 800,
    "rdeps": 500,
    "deps": 500,
    "impact": 1500,
    "dead": 500,
    "cycles": 500,
    "path": 2000,
}

# Architecture trace patterns get the largest budget
ARCHITECTURE_PATTERNS = [
    r"trace\s+(?:the\s+)?(?:complete\s+)?(?:call\s+)?(?:chain|flow|path|pipeline)",
    r"(?:call\s+chain|execution\s+path)\s+(?:from|when|through)",
    r"how\s+does\s+(?:\w+\s+)?(?:flow|work)\s+(?:end.to.end|through|from)",
    r"(?:start|begin).*?(?:through|via|to).*?(?:end|final|output)",
]

CROSS_MODULE_PATTERNS = [
    r"relationship\s+between\s+(?:the\s+)?(\w+).*?(?:and|&)\s+(?:the\s+)?(\w+)",
    r"(?:IPC|bridge|interface)\s+(?:points?|between)",
    r"(?:which|what)\s+(\w+)\s+(?:files?|modules?)\s+(?:invoke|call|use)\s+(?:which|what)\s+(\w+)",
    r"cross[\s-](?:module|language|file)\s+(?:depend|call|bridge|interface)",
]

DEFAULT_BUDGET = 500


def _classify_query_budget(prompt: str) -> int:
    """Determine context budget based on query type."""
    prompt_lower = prompt.lower()

    # Check architecture trace patterns first (highest budget)
    for pattern in ARCHITECTURE_PATTERNS:
        if re.search(pattern, prompt_lower):
            return 2500

    # Check cross-module patterns
    for pattern in CROSS_MODULE_PATTERNS:
        if re.search(pattern, prompt_lower):
            return 2000

    # Check classified command type
    result = classify_explore_prompt(prompt)
    if result is not None:
        command = result[0]
        return QUERY_BUDGETS.get(command, DEFAULT_BUDGET)

    return DEFAULT_BUDGET


# ── Relevance scoring ────────────────────────────────────────────────

def _score_entity_relevance(node, prompt_words, bridge):
    """Score a graph node's relevance to the user prompt.

    Returns a float 0.0-1.0:
    - 1.0: exact name match in prompt
    - 0.7: file path match in prompt
    - 0.5: is caller/callee of a matched entity
    - 0.3: shares a file with a matched entity
    """
    score = 0.0
    name_lower = node.name.lower()
    basename = os.path.basename(node.file_path).lower()

    # Exact name match
    for word in prompt_words:
        if word == name_lower or word == node.name:
            score = max(score, 1.0)
        elif word in name_lower or name_lower in word:
            score = max(score, 0.8)

    # File path match
    for word in prompt_words:
        if word in basename or basename.rstrip('.tsx').rstrip('.ts').rstrip('.py') == word:
            score = max(score, 0.7)

    return score


def _get_prompt_words(prompt):
    """Extract meaningful words from user prompt for relevance scoring."""
    tokens = re.split(r'[\s,;:?!`\'"()\[\]{}]+', prompt)
    words = set()
    for token in tokens:
        token = token.strip('./')
        if len(token) >= 2:
            words.add(token)
            words.add(token.lower())
    return words


# ── Session state (shared with pre_read_context) ────────────────────

_STATE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "streamrag", "session_state")

def _reset_session_state(session_id):
    """Reset read counter on new user prompt (new turn)."""
    os.makedirs(_STATE_DIR, exist_ok=True)
    state_file = os.path.join(_STATE_DIR, f"{session_id}.json")
    state = {"read_count": 0, "injected_entities": [], "last_update": time.time()}
    try:
        with open(state_file, "w") as f:
            json.dump(state, f)
    except OSError:
        pass


# ── Graph loading ────────────────────────────────────────────────────

def _load_graph(input_data):
    project_path = input_data.get("project_path", os.getcwd())
    bridge = load_project_state(project_path)
    if bridge is None:
        bridge = load_state(input_data.get("session_id", "default"))
    if bridge is None or bridge.graph.node_count == 0:
        return None
    return bridge


def _execute_command(bridge, command, args, budget=500):
    scripts_dir = os.path.join(
        os.environ.get("CLAUDE_PLUGIN_ROOT",
                       os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "scripts",
    )
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)

    from io import StringIO
    import contextlib

    try:
        if 'query_graph' in sys.modules:
            qg = sys.modules['query_graph']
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
        if len(output) > budget:
            output = output[:budget] + "\n... (truncated)"
        return output
    except Exception:
        return None


def _scan_for_entities(bridge, prompt, budget=500):
    """Scan user prompt for entity/file names with relevance scoring."""
    prompt_words = _get_prompt_words(prompt)
    all_nodes = list(bridge.graph.get_all_nodes())

    # Score all nodes
    scored = []
    for node in all_nodes:
        score = _score_entity_relevance(node, prompt_words, bridge)
        if score > 0.0:
            scored.append((score, node))

    # Sort by relevance descending
    scored.sort(key=lambda x: -x[0])

    matches = []
    chars_used = 0

    for score, node in scored[:8]:  # Top 8 matches
        # Get callers
        incoming = bridge.graph.get_incoming_edges(node.id)
        cross_callers = []
        for e in incoming:
            src = bridge.graph.get_node(e.source_id)
            if src and src.file_path != node.file_path:
                cross_callers.append(f"{os.path.basename(src.file_path)}:{src.name}")

        # Get affected files
        affected = bridge.get_affected_files(node.file_path, node.name)

        info = f"{node.name} ({node.type}, {os.path.basename(node.file_path)} L{node.line_start}-{node.line_end})"
        if cross_callers:
            info += f" -- called by: {', '.join(cross_callers[:3])}"
        if affected:
            aff_names = sorted(set(os.path.basename(f) for f in affected))[:4]
            info += f" -- affects: {', '.join(aff_names)}"

        if chars_used + len(info) > budget:
            break
        matches.append(info)
        chars_used += len(info) + 3  # +3 for "  " prefix and newline

    # Also check for file path matches
    tracked_files = set()
    for node in all_nodes:
        tracked_files.add(node.file_path)

    for word in prompt_words:
        for fp in tracked_files:
            if word in fp and word not in [m.split(' ')[0] for m in matches]:
                affected = set()
                for node in bridge.graph.get_nodes_by_file(fp):
                    for f in bridge.get_affected_files(fp, node.name):
                        affected.add(f)
                if affected:
                    aff_names = sorted(set(os.path.basename(f) for f in affected))[:4]
                    info = f"{fp} -- affects: {', '.join(aff_names)}"
                else:
                    info = fp
                if chars_used + len(info) <= budget:
                    matches.append(info)
                    chars_used += len(info) + 3
                break  # One match per word

    return matches


def _fallback_handle(input_data):
    """Direct graph processing (no daemon)."""
    user_prompt = input_data.get("user_prompt", "")
    if not user_prompt or len(user_prompt) < 5:
        return None

    bridge = _load_graph(input_data)
    if bridge is None:
        return None

    # Determine budget based on query type
    budget = _classify_query_budget(user_prompt)

    # Try classifying as a relationship query
    result = classify_explore_prompt(user_prompt)
    if result is not None:
        command, args = result
        # Enhance rdeps with depth 2 for transitive coverage
        if command == "rdeps":
            args = list(args) + ["--depth", "2"]
        output = _execute_command(bridge, command, args, budget=budget)
        if output:
            return {"systemMessage": f"[StreamRAG] Relevant graph context:\n{output}"}

    # Scan for entity/file mentions with relevance scoring
    matches = _scan_for_entities(bridge, user_prompt, budget=budget)
    if matches:
        lines = ["[StreamRAG] Relevant graph context:"]
        for m in matches:
            lines.append(f"  {m}")
        return {"systemMessage": "\n".join(lines)}

    return None


def main():
    try:
        raw_input = sys.stdin.read()
        input_data = json.loads(raw_input)
    except (json.JSONDecodeError, IOError):
        sys.exit(0)

    hook_event = input_data.get("hook_event_name", "")
    if hook_event != "UserPromptSubmit":
        sys.exit(0)

    user_prompt = input_data.get("user_prompt", "")
    if not user_prompt or len(user_prompt) < 5:
        sys.exit(0)

    # Reset session state on new user prompt (prevents stale dampening)
    session_id = input_data.get("session_id", "default")
    _reset_session_state(session_id)

    # Fast path: daemon
    project_path = input_data.get("project_path", os.getcwd())
    budget = _classify_query_budget(user_prompt)
    try:
        from streamrag.daemon_client import ensure_daemon, send_request
        if ensure_daemon(project_path):
            response = send_request(project_path, {
                "cmd": "classify_user_prompt",
                "user_prompt": user_prompt,
                "project_path": project_path,
                "session_id": session_id,
                "budget": budget,
            }, timeout=1.5)
            if response is not None:
                if response:  # Non-empty response
                    print(json.dumps(response), file=sys.stdout)
                sys.exit(0)
    except Exception:
        pass

    # Fallback: direct processing
    result = _fallback_handle(input_data)
    if result:
        print(json.dumps(result), file=sys.stdout)

    sys.exit(0)


if __name__ == "__main__":
    main()
