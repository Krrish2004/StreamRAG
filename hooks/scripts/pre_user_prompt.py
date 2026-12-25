#!/usr/bin/env python3
"""UserPromptSubmit hook: injects graph-aware planning context before Claude plans.

When the user asks a code relationship question (e.g., "what breaks if I refactor X?"),
this hook provides relevant graph context BEFORE Claude starts exploring, so it can
go straight to the right files instead of grepping blindly.

Uses embedding-based query classification (InjectionGate) and hybrid scoring
(HybridScorer) for entity ranking, with subsystem clustering for architectural queries.
"""

import hashlib
import json
import os
import re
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
    from streamrag.storage.memory import load_project_state, load_state
    from streamrag.classify import classify_explore_prompt
    from streamrag.gating.injection_gate import InjectionGate
except ImportError:
    sys.exit(0)


# ── Session state (shared with pre_read_context) ────────────────────

_STATE_DIR = os.path.join(os.path.expanduser("~"), ".claude", "streamrag", "session_state")

def _reset_session_state(session_id):
    """Reset read counter on new user prompt (new turn).

    Preserves feedback tracker keys (consecutive_ignores, last_injected)
    so that cross-turn dampening state survives the per-turn reset.
    Only the per-turn counters (read_count, injected_entities) are cleared.
    """
    os.makedirs(_STATE_DIR, exist_ok=True)
    state_file = os.path.join(_STATE_DIR, f"{session_id}.json")

    # Load existing state to preserve feedback tracker fields
    old_state = {}
    try:
        with open(state_file, "r") as f:
            old_state = json.load(f)
    except (FileNotFoundError, json.JSONDecodeError, OSError):
        pass

    state = {
        "read_count": 0,
        "injected_entities": [],
        "last_update": time.time(),
        # Preserve feedback tracker state across turns
        "consecutive_ignores": old_state.get("consecutive_ignores", 0),
        "last_injected": old_state.get("last_injected", []),
    }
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


# ── Embedding index loading ──────────────────────────────────────────

def _project_hash(project_dir: str) -> str:
    """Generate a 12-char SHA256 hash of the absolute project path."""
    return hashlib.sha256(os.path.abspath(project_dir).encode()).hexdigest()[:12]


def _get_or_build_index(bridge, project_dir):
    """Load a cached EmbeddingIndex or build one from the graph.

    Checks for a cached index at ~/.claude/streamrag/embeddings/{project_hash}.npz.
    If it exists and has the same node count as the graph, load it.
    Otherwise, build from the graph and save for next time.

    If the embedding model is not yet cached locally (first-time ~200 MB
    download), returns None immediately to avoid blocking the hook's
    2-second SIGALRM timeout.  The daemon (which has no timeout) will
    build the index on its own schedule.

    Returns an EmbeddingIndex or None on failure.
    """
    try:
        from streamrag.embeddings.index import EmbeddingIndex
    except ImportError:
        return None

    cache_dir = os.path.join(os.path.expanduser("~"), ".claude", "streamrag", "embeddings")
    phash = _project_hash(project_dir)
    cache_path = os.path.join(cache_dir, f"index_{phash}.npz")

    # Try loading cached index
    if os.path.exists(cache_path):
        try:
            index = EmbeddingIndex.load(cache_path)
            # If the cached index has roughly the right size, use it
            if index.size > 0:
                return index
        except Exception:
            pass

    # Before attempting to build (which calls embed_texts -> get_model),
    # check if the fastembed model is already downloaded.  If not, the
    # download (~200 MB) would exceed the hook's 2-second SIGALRM timeout.
    try:
        from streamrag.embeddings.model import is_model_cached
        if not is_model_cached():
            return None
    except ImportError:
        return None

    # Build from graph and save
    try:
        index = EmbeddingIndex()
        index.build_from_graph(bridge.graph)
        if index.size == 0:
            return None
        os.makedirs(cache_dir, exist_ok=True)
        index.save(cache_path)
        return index
    except Exception:
        return None


# ── Fallback handler (gated) ─────────────────────────────────────────

def _mentioned_entities_context(bridge, prompt, budget):
    """Context for symbols named in the prompt; needs no embedding model."""
    from streamrag.agent.context_builder import format_impact_context

    node_ids = [
        node.id for word in dict.fromkeys(re.findall(r"[A-Za-z_][\w.]{2,}", prompt))
        for node in bridge.graph.get_nodes_by_name(word)
        if node.type in ("function", "class")
    ]
    output = format_impact_context(bridge, node_ids[:5], budget=budget) if node_ids else None
    return {"systemMessage": output} if output else None


def _fallback_handle(input_data):
    """Direct graph processing (no daemon) with embedding-based gating."""
    user_prompt = input_data.get("user_prompt", "")
    if not user_prompt or len(user_prompt) < 5:
        return None

    bridge = _load_graph(input_data)
    if bridge is None:
        return None

    # Step 1: Classify the query using InjectionGate
    gate = InjectionGate(bridge.graph)
    decision = gate.classify_query(user_prompt)

    # Step 2: Silence — no injection needed
    if decision.format_type == "silence":
        return None

    budget = decision.budget

    # Step 3: Always try classify_explore_prompt first for any non-silence query.
    # This preserves existing relationship query command support (callers, rdeps,
    # impact, path, etc.) regardless of which format_type the gate chose.
    result = classify_explore_prompt(user_prompt)
    if result is not None:
        command, args = result
        if command == "rdeps":
            args = list(args) + ["--depth", "2"]
        output = _execute_command(bridge, command, args, budget=budget)
        if output:
            return {"systemMessage": f"[StreamRAG] Relevant graph context:\n{output}"}

    # Step 4: Impact format — dependency/impact queries (HybridScorer fallback)
    if decision.format_type == "impact":
        try:
            from streamrag.embeddings.scorer import HybridScorer
            from streamrag.agent.context_builder import format_impact_context

            project_dir = input_data.get("project_path", os.getcwd())
            index = _get_or_build_index(bridge, project_dir)
            if index is not None and index.size > 0:
                scorer = HybridScorer(bridge.graph, index)
                results = scorer.rank_entities(user_prompt, top_k=5)
                if results:
                    node_ids = [node_id for node_id, _score in results]
                    output = format_impact_context(bridge, node_ids, budget=budget)
                    if output:
                        return {"systemMessage": output}
        except Exception:
            pass

        return _mentioned_entities_context(bridge, user_prompt, budget)

    # Step 5: Cluster format — architectural/taxonomy queries
    if decision.format_type == "cluster":
        try:
            from streamrag.embeddings.cluster import SubsystemClusterer
            from streamrag.agent.context_builder import format_cluster_context

            project_dir = input_data.get("project_path", os.getcwd())
            index = _get_or_build_index(bridge, project_dir)
            if index is not None and index.size > 0:
                clusterer = SubsystemClusterer()
                clusterer.fit(index)
                clusters = clusterer.find_clusters_for_query(user_prompt, index)
                if clusters:
                    output = format_cluster_context(bridge, clusters, budget=budget)
                    if output:
                        return {"systemMessage": output}
        except Exception:
            pass

        return None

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
    try:
        from streamrag.daemon_client import ensure_daemon, send_request
        if ensure_daemon(project_path):
            response = send_request(project_path, {
                "cmd": "classify_user_prompt",
                "user_prompt": user_prompt,
                "project_path": project_path,
                "session_id": session_id,
            }, timeout=1.5)
            if response is not None:
                if response:  # Non-empty response
                    print(json.dumps(response), file=sys.stdout)
                sys.exit(0)
    except Exception:
        pass

    # Fallback: direct processing with gating
    result = _fallback_handle(input_data)
    if result:
        print(json.dumps(result), file=sys.stdout)

    sys.exit(0)


if __name__ == "__main__":
    main()
