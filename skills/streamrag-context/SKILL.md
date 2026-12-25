---
name: StreamRAG Context
description: Answers questions about how code is connected from a live graph. Use for what calls a function, what a change would break, dependencies, dead code, import cycles, and before any refactor that touches several files.
version: 3.0.0
---

# StreamRAG Context

StreamRAG keeps a graph of functions, classes, imports and calls, and checks the files on disk before every
answer. Use its MCP tools instead of grepping for a name.

| Question | Tool |
|---|---|
| Who calls or uses X? | `get_callers` |
| What does X call? | `get_callees` |
| Where is X defined? | `find_symbol` |
| What breaks if I change X? | `analyze_impact` |
| Which files matter for this task? | `scope_task` |
| What does F import, what imports F? | `get_file_deps`, `get_file_rdeps` |
| What is in F, what does it export? | `get_file_structure`, `get_exports` |
| How does A reach B? | `find_path` |
| Unused code, import cycles | `find_dead_code`, `find_cycles` |
| Big picture, diagrams | `get_architecture`, `visualize_deps` |
| Anything else | `ask_graph` |

## Habits

- Before changing or renaming something, call `get_callers`. With `depth` above 1 it follows callers of callers.
- Use `Class.method` when a method name is common.
- "No callers" is a hint, not proof: calls made through reflection, dependency injection or configuration
  are invisible to static analysis. Search for the name as text before deleting anything.
