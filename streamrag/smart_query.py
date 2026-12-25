"""Natural language query router for StreamRAG.

Maps informal questions to graph query commands using regex patterns.
"""

import os
import re
import sys
from typing import List, Optional, Tuple


# (regex_pattern, command, arg_group_index_or_None)
# Patterns are tried in order; first match wins.
NL_PATTERNS: List[Tuple[str, str, Optional[int]]] = [
    # ── Callers / who calls ──
    (r"(?:who|what)\s+(?:calls?|invokes?|uses?|references?)\s+(\S+)", "callers", 1),
    (r"callers?\s+(?:of\s+)?(\S+)", "callers", 1),
    (r"where\s+is\s+(\S+)\s+(?:called|used|invoked|referenced)", "callers", 1),
    (r"(?:usages?|references?)\s+(?:of\s+|for\s+)?(\S+)", "callers", 1),
    (r"who\s+(?:depends|relies)\s+on\s+(\S+)", "callers", 1),
    (r"find\s+(?:all\s+)?(?:usages?|references?)\s+(?:of\s+|for\s+)?(\S+)", "callers", 1),
    (r"(\S+)\s+is\s+(?:called|used|invoked)\s+(?:by|where|in)", "callers", 1),

    # ── Callees / what does X call ──
    (r"what\s+does\s+(\S+)\s+(?:call|invoke|use|import|depend\s+on)", "callees", 1),
    (r"callees?\s+(?:of\s+)?(\S+)", "callees", 1),
    (r"(\S+)\s+(?:calls?|depends\s+on|uses?)\s+what", "callees", 1),
    (r"what\s+(?:does|is)\s+(\S+)\s+(?:using|importing|calling)", "callees", 1),
    (r"(?:internal\s+)?dependencies\s+of\s+(?:function|class|method)\s+(\S+)", "callees", 1),

    # ── Reverse dependencies (must be before forward deps) ──
    (r"reverse\s+dep(?:endencie)?s\s+(?:of\s+|for\s+)?(\S+)", "rdeps", 1),
    (r"what\s+depends\s+on\s+(\S+)", "rdeps", 1),
    (r"what\s+(?:files?|modules?)\s+(?:use|import|require|depend\s+on)\s+(\S+)", "rdeps", 1),
    (r"dependents?\s+(?:of\s+)?(\S+)", "rdeps", 1),
    (r"who\s+imports?\s+(\S+)", "rdeps", 1),
    (r"(?:files?|modules?)\s+(?:that\s+)?import\s+(\S+)", "rdeps", 1),
    (r"(?:files?|modules?)\s+(?:that\s+)?depend\s+on\s+(\S+)", "rdeps", 1),
    (r"what\s+would\s+break\s+if\s+(?:I\s+)?(?:change|remove|delete)\s+(\S+)", "rdeps", 1),

    # ── Forward dependencies (file-level) ──
    (r"(?:forward\s+)?dep(?:endencie)?s\s+(?:of\s+|for\s+)?(\S+)", "deps", 1),
    (r"what\s+(?:does|files?)\s+(\S+)\s+(?:depend\s+on|import|require)", "deps", 1),
    (r"imports?\s+(?:of\s+|in\s+|for\s+)(\S+)", "deps", 1),
    (r"what\s+does\s+(\S+)\s+import", "deps", 1),

    # ── Direct impact analysis ──
    (r"direct\s+(?:impact|affected\s+files?)\s+(?:of\s+|by\s+)?(\S+)", "impact_direct", 1),

    # ── Impact analysis ──
    (r"(?:impact|affected|blast\s+radius)\s+(?:of\s+|by\s+|from\s+)?(?:(?:changes?\s+(?:to\s+|in\s+))|(?:(?:changing|modifying|editing)\s+))?(\S+)", "impact", 1),
    (r"what\s+(?:is|would\s+be)\s+affected\s+(?:by|if)\s+(?:I\s+)?(?:change|modify|edit|remove|delete)\s+(\S+)", "impact", 1),
    (r"what\s+\w+\s+(?:would|will|could|are|get)\s+(?:be\s+)?affected\s+(?:by|if|when)\s+(?:\w+\s+)?(?:chang(?:e|ing)|modify(?:ing)?|edit(?:ing)?)\s+(\S+)", "impact", 1),
    (r"(?:files?|modules?)\s+(?:that\s+)?(?:would|will|could|are|get)\s+(?:be\s+)?affected\s+(?:by\s+)?(?:changes?\s+(?:to|in)\s+)?(\S+)", "impact", 1),
    (r"(?:risk|danger)\s+(?:of\s+)?(?:changing|modifying|editing)\s+(\S+)", "impact", 1),
    (r"(?:how\s+)?(?:risky|dangerous)\s+(?:is\s+)?(?:it\s+)?(?:to\s+)?(?:change|modify|edit)\s+(\S+)", "impact", 1),

    # ── Dead code ──
    (r"(?:dead|unused|unreachable|orphan(?:ed)?)\s+(?:code|functions?|classes?|methods?|entities?)", "dead", None),
    (r"find\s+(?:dead|unused|unreachable)\s+(?:code|functions?)", "dead", None),
    (r"what(?:'s|\s+is)\s+(?:not\s+)?(?:used|unused|unreferenced)", "dead", None),
    (r"cleanup\s+(?:candidates?|opportunities)", "dead", None),

    # ── Cycles ──
    (r"(?:circular|cyclic)\s+(?:dep(?:endencie)?s?|imports?|references?)", "cycles", None),
    (r"(?:find\s+)?(?:dependency\s+)?cycles?", "cycles", None),
    (r"(?:import\s+)?loops?", "cycles", None),

    # ── Path ──
    (r"(?:path|route|chain|connection)\s+(?:from\s+)?(\S+)\s+(?:to|->)\s+(\S+)", "path", None),
    (r"how\s+(?:does|is|are)\s+(\S+)\s+(?:connected|related|linked)\s+to\s+(\S+)", "path", None),
    (r"(?:relationship|connection)\s+(?:between|from)\s+(\S+)\s+(?:and|to)\s+(\S+)", "path", None),
    (r"(\S+)\s+->+\s+(\S+)", "path", None),
    (r"how\s+does\s+(\S+)\s+(?:reach|get\s+to|connect\s+to)\s+(\S+)", "path", None),

    # ── Search ──
    (r"(?:search|find|look\s+for|locate)\s+(?:entities?\s+)?(?:matching\s+|named?\s+|called\s+)?['\"]?(\S+?)['\"]?$", "search", 1),
    (r"(?:entities?|functions?|classes?|symbols?|definitions?)\s+(?:matching|like|named|called)\s+['\"]?(\S+?)['\"]?$", "search", 1),
    (r"where\s+is\s+(\S+)\s+defined", "search", 1),
    (r"(?:definition|source)\s+(?:of\s+)?(\S+)", "search", 1),

    # ── Summary / Architecture ──
    (r"(?:summary|overview|architecture|stats|statistics|big\s+picture)", "summary", None),
    (r"how\s+(?:big|large)\s+is\s+(?:the\s+)?(?:project|codebase|graph)", "summary", None),
    (r"(?:project|codebase)\s+(?:summary|overview|structure)", "summary", None),

    # ── Visualize ──
    (r"(?:visuali[zs]e|diagram|draw|chart|map)\s*(?:of\s+|for\s+)?(\S+)?", "visualize", 1),

    # ── File structure / exports (must be before entity detail to match "what is in X") ──
    (r"(?:exports?|public\s+API|symbols?\s+in)\s+(?:of\s+|for\s+|from\s+|in\s+)?(\S+)", "exports", 1),
    (r"what\s+does\s+(\S+)\s+export", "exports", 1),
    (r"(?:structure|contents?|entities)\s+(?:of\s+|in\s+)?(\S+)", "exports", 1),
    (r"what(?:'s|\s+is)\s+(?:in|inside)\s+(\S+)", "exports", 1),

    # ── Entity detail ──
    (r"(?:detail|info|about|describe)\s+(?:of\s+|for\s+|on\s+)?(\S+)", "entity", 1),
    (r"(?:show|describe|explain)\s+(?:me\s+)?(?:the\s+)?(?:details?\s+(?:of|for|about)\s+)?(\S+)", "entity", 1),
    (r"what\s+is\s+(\S+)", "entity", 1),
]


_STOP_WORDS = {"me", "the", "a", "an", "this", "that", "my", "your", "it", "its"}

# Commands where captured args may be incidental English words, not code entities.
# For these, we validate that captured args look like code identifiers.
_AMBIGUOUS_COMMANDS = {"entity", "visualize"}


def _looks_like_code_entity(name: str) -> bool:
    """Return True if *name* looks like a code identifier, not a plain English word.

    Code identifiers have at least one of: dots, underscores, slashes,
    mixed case (camelCase/PascalCase), or ALL_CAPS.  A single all-lowercase
    word with no special characters is treated as English.
    """
    if not name:
        return False
    # File paths and qualified names
    if "/" in name or "\\" in name or "::" in name or "." in name:
        return True
    # snake_case or _private
    if "_" in name:
        return True
    # PascalCase or camelCase (upper letter after position 0)
    if any(c.isupper() for c in name[1:]):
        return True
    # ALL_CAPS (len >= 2 to avoid single-letter matches)
    if name.isupper() and len(name) >= 2:
        return True
    # All lowercase, no special chars → probably English
    return False


def _ensure_query_graph():
    """Ensure query_graph module is importable and return it."""
    scripts_dir = os.path.join(
        os.environ.get("CLAUDE_PLUGIN_ROOT",
                       os.path.dirname(os.path.dirname(os.path.abspath(__file__)))),
        "scripts",
    )
    if scripts_dir not in sys.path:
        sys.path.insert(0, scripts_dir)

    if 'query_graph' in sys.modules:
        return sys.modules['query_graph']
    import query_graph as qg
    return qg


def parse_query(query: str) -> Optional[Tuple[str, List[str]]]:
    """Parse a natural language query into a command + args.

    Returns (command_name, [args]) or None if no pattern matches.
    """
    original = query.strip().rstrip("?")
    query_lower = original.lower()

    for pattern, command, arg_group in NL_PATTERNS:
        # Match against lowercased query for case-insensitive keyword matching
        m = re.search(pattern, query_lower, re.IGNORECASE)
        if m:
            # Extract args from the ORIGINAL query to preserve entity name casing
            m_orig = re.search(pattern, original, re.IGNORECASE)
            if m_orig is None:
                m_orig = m  # fallback
            args = []
            if command == "path":
                # Path needs two args from groups 1 and 2
                if m_orig.lastindex and m_orig.lastindex >= 2:
                    args = [m_orig.group(1), m_orig.group(2)]
                else:
                    continue
            elif arg_group is not None:
                val = m_orig.group(arg_group)
                if val:
                    # Skip stop words captured as entity names
                    if val.lower() in _STOP_WORDS:
                        continue
                    args = [val]
            # For ambiguous commands, validate the arg looks like code
            if command in _AMBIGUOUS_COMMANDS and args:
                if not _looks_like_code_entity(args[0]):
                    continue
            return (command, args)

    return None


def _extract_code_tokens(query: str) -> List[str]:
    """Extract code-like tokens from a natural language query.

    Finds identifiers that look like code: camelCase, snake_case,
    PascalCase, qualified names (a.b), and file paths.
    Returns tokens ordered by likelihood of being a code entity.
    """
    tokens = []
    seen = set()

    # 1. File paths (contain / or end with an extension)
    for m in re.finditer(r'[\w./\\-]+\.\w{1,5}', query):
        tok = m.group(0)
        if tok not in seen:
            seen.add(tok)
            tokens.append(tok)

    # 2. Qualified names (a.b.c)
    for m in re.finditer(r'\b[A-Za-z_]\w*(?:\.[A-Za-z_]\w*)+\b', query):
        tok = m.group(0)
        if tok not in seen:
            seen.add(tok)
            tokens.append(tok)

    # 3. Code identifiers (camelCase, PascalCase, snake_case, UPPER_CASE)
    nl_stops = {
        "what", "who", "how", "does", "is", "are", "the", "from", "to",
        "in", "of", "for", "and", "or", "with", "by", "this", "that",
        "find", "show", "list", "get", "tell", "about", "where", "can",
        "which", "all", "any", "there", "between", "calls", "call",
        "uses", "used", "depends", "function", "class", "file", "method",
    }
    for m in re.finditer(r'\b[A-Za-z_][A-Za-z0-9_]*\b', query):
        word = m.group(0)
        if word in seen or len(word) < 3 or word.lower() in nl_stops:
            continue
        # Must look like code: contains uppercase after first char,
        # or contains underscore, or is all-uppercase
        if (any(c.isupper() for c in word[1:])
                or '_' in word
                or word.isupper()):
            seen.add(word)
            tokens.append(word)

    # 4. Remaining identifiers >= 4 chars not in stops
    for m in re.finditer(r'\b[A-Za-z_][A-Za-z0-9_]*\b', query):
        word = m.group(0)
        if word not in seen and len(word) >= 4 and word.lower() not in nl_stops:
            seen.add(word)
            tokens.append(word)

    return tokens


def _graph_search_fallback(bridge, query: str) -> Optional[str]:
    """Try to answer a query by extracting code tokens and searching the graph.

    Returns a formatted result string, or None if nothing found.
    """
    tokens = _extract_code_tokens(query)
    if not tokens:
        return None

    results = []
    for token in tokens[:5]:  # Try top 5 tokens
        # Try exact name match
        nodes = bridge.graph.get_nodes_by_name(token)
        if not nodes:
            # Try suffix match
            suffix = f".{token}"
            nodes = [n for n in bridge.graph._nodes.values() if n.name.endswith(suffix)]
        if not nodes:
            # Try regex match
            try:
                nodes = bridge.graph.query_regex(token)
            except re.error:
                continue

        if nodes:
            # Show matching entities with their relationships
            lines = [f'Found {len(nodes)} entities matching "{token}":']
            for node in nodes[:10]:
                entry = f"  {node.name} ({node.type}, {node.file_path}:{node.line_start})"
                # Show callers/callees summary
                incoming = bridge.graph.get_incoming_edges(node.id)
                outgoing = bridge.graph.get_outgoing_edges(node.id)
                if incoming or outgoing:
                    parts = []
                    if incoming:
                        caller_names = []
                        for edge in incoming[:5]:
                            src = bridge.graph.get_node(edge.source_id)
                            if src:
                                caller_names.append(src.name)
                        if caller_names:
                            parts.append(f"<- {', '.join(caller_names)}")
                    if outgoing:
                        callee_names = []
                        for edge in outgoing[:5]:
                            tgt = bridge.graph.get_node(edge.target_id)
                            if tgt:
                                callee_names.append(tgt.name)
                        if callee_names:
                            parts.append(f"-> {', '.join(callee_names)}")
                    if parts:
                        entry += " " + " ".join(parts)
                lines.append(entry)
            if len(nodes) > 10:
                lines.append(f"  ... and {len(nodes) - 10} more")
            results.append("\n".join(lines))

    if results:
        return "\n\n".join(results)
    return None


def execute_query(bridge, query: str) -> str:
    """Execute a natural language query against the bridge.

    Returns the formatted result string.
    """
    parsed = parse_query(query)
    if parsed is None:
        # Try graph search before LLM fallback
        graph_result = _graph_search_fallback(bridge, query)
        if graph_result is not None:
            return graph_result
        return _llm_query_fallback(bridge, query)

    command, args = parsed

    # Translate compound commands
    if command == "impact_direct":
        command = "impact"
        args.append("--direct-only")

    from io import StringIO
    import contextlib

    # Capture stdout from the command
    buf = StringIO()

    try:
        qg = _ensure_query_graph()

        cmd_fn = qg.COMMANDS.get(command)
        if cmd_fn is None:
            # Handle summary and visualize which are new
            if command == "summary":
                return _run_summary(bridge)
            elif command == "visualize":
                return _run_visualize(bridge, args)
            return f"Unknown command: {command}"

        with contextlib.redirect_stdout(buf):
            cmd_fn(bridge, args)

        return buf.getvalue().strip()

    except Exception as e:
        return f"Error executing '{command}': {e}"


def _run_summary(bridge) -> str:
    """Generate architecture summary."""
    from io import StringIO
    import contextlib

    qg = _ensure_query_graph()

    if hasattr(qg, 'cmd_summary'):
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            qg.cmd_summary(bridge, [])
        return buf.getvalue().strip()

    # Fallback: basic summary
    from streamrag.agent.context_builder import format_graph_summary
    return format_graph_summary(bridge)


def _run_visualize(bridge, args) -> str:
    """Generate visualization."""
    from io import StringIO
    import contextlib

    qg = _ensure_query_graph()

    if hasattr(qg, 'cmd_visualize'):
        buf = StringIO()
        with contextlib.redirect_stdout(buf):
            qg.cmd_visualize(bridge, args)
        return buf.getvalue().strip()

    return "Visualization not available."


def _build_operations_schema() -> str:
    """Build a schema of available commands for the LLM."""
    commands_info = {
        "callers": "callers <name> — Who calls/imports/inherits this entity?",
        "callees": "callees <name> — What does this entity call/import/inherit?",
        "deps": "deps <file> — Forward file dependencies",
        "rdeps": "rdeps <file> — Reverse file dependencies (what depends on this)",
        "impact": "impact <file> [name] [--direct-only] — Impact analysis of changes",
        "dead": "dead [--all] — Find dead/unused code",
        "path": "path <source> <target> — Shortest dependency path",
        "search": "search <regex> — Search entities by regex pattern",
        "cycles": "cycles [--strict] — Find circular dependencies",
        "entity": "entity <name> — Full detail for an entity",
        "exports": "exports <file> — Module exports",
        "summary": "summary — Architecture overview",
        "visualize": "visualize [file] — Generate dependency visualization",
    }

    lines = ["Available graph query commands:"]
    for cmd, desc in commands_info.items():
        lines.append(f"  {desc}")

    lines.append("\nComposite patterns:")
    lines.append("  'tightly coupled' → find pairs with bidirectional deps (callers + callees)")
    lines.append("  'most complex' → entities with most callees (sort by count)")
    lines.append("  'hub entities' → highest fan-in (callers count)")

    return "\n".join(lines)


def _strip_code_fences(text: str) -> str:
    """Strip markdown code fences from LLM response (first and last lines only)."""
    lines = text.strip().split("\n")
    if lines and lines[0].strip().startswith("```"):
        lines = lines[1:]
    if lines and lines[-1].strip().startswith("```"):
        lines = lines[:-1]
    return "\n".join(lines)


def _execute_llm_plan(bridge, llm_response: str, original_query: str) -> str:
    """Parse LLM JSON response and execute the operations."""
    import json
    from io import StringIO
    import contextlib

    qg = _ensure_query_graph()

    text = _strip_code_fences(llm_response)

    try:
        plan = json.loads(text)
    except json.JSONDecodeError:
        return f"Could not understand query: '{original_query}'\n(LLM returned invalid JSON)"

    operations = plan.get("operations", [])
    explanation = plan.get("explanation", "")

    if not operations:
        return f"Could not understand query: '{original_query}'"

    results = []
    if explanation:
        results.append(f"Interpretation: {explanation}\n")

    for op in operations:
        cmd_name = op.get("command", "")
        args = op.get("args", [])

        cmd_fn = qg.COMMANDS.get(cmd_name)
        if cmd_fn is None:
            results.append(f"[Unknown command: {cmd_name}]")
            continue

        buf = StringIO()
        try:
            with contextlib.redirect_stdout(buf):
                cmd_fn(bridge, args)
            output = buf.getvalue().strip()
            if output:
                results.append(output)
        except Exception as e:
            results.append(f"[Error in {cmd_name}: {e}]")

    return "\n\n".join(results) if results else f"No results for: '{original_query}'"


def _sanitize_query_for_prompt(query: str) -> str:
    """Sanitize user query to prevent prompt injection via XML tags."""
    return query.replace("<", "&lt;").replace(">", "&gt;")


def _llm_query_fallback(bridge, query: str) -> str:
    """Use LLM to interpret a natural language query and map it to graph operations.

    Off unless STREAMRAG_LLM_MODEL is set: nothing leaves the machine by default.
    """
    model = os.environ.get("STREAMRAG_LLM_MODEL")
    try:
        if not model:
            raise ImportError("no model chosen")
        import anthropic
    except ImportError:
        return (
            f"Could not understand query: '{query}'\n\n"
            "Try questions like:\n"
            "  - 'what calls process_change'\n"
            "  - 'what depends on bridge.py'\n"
            "  - 'impact of models.py'\n"
            "  - 'find dead code'\n"
            "  - 'path from foo to bar'\n"
            "  - 'search test_.*'\n"
            "  - 'summary'\n"
            "  - 'visualize bridge.py'\n"
        )

    schema = _build_operations_schema()
    safe_query = _sanitize_query_for_prompt(query)

    system_prompt = (
        "You are a code graph query planner. Given a natural language question "
        "about a codebase, translate it into one or more graph query operations. "
        "Respond with JSON only (no markdown)."
    )

    user_prompt = f"""{schema}

Response format:
{{"operations": [{{"command": "...", "args": ["..."]}}], "explanation": "brief explanation"}}

<user_query>
{safe_query}
</user_query>"""

    try:
        client = anthropic.Anthropic(timeout=10.0)
        response = client.messages.create(
            model=model,
            max_tokens=500,
            system=system_prompt,
            messages=[{"role": "user", "content": user_prompt}],
        )
        if not response.content:
            return f"Could not understand query: '{query}'\n\n(LLM returned empty response)"
        llm_text = response.content[0].text
        return _execute_llm_plan(bridge, llm_text, query)
    except Exception:
        return (
            f"Could not understand query: '{query}'\n\n"
            "Try questions like:\n"
            "  - 'what calls process_change'\n"
            "  - 'what depends on bridge.py'\n"
            "  - 'impact of models.py'\n"
            "  - 'find dead code'\n"
        )
