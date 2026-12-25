---
description: Gather the callers, dependencies and impact of a file or symbol before changing it
argument-hint: Session.request
---

Using the StreamRAG MCP tools, prepare to change $ARGUMENTS: run `get_callers` and `analyze_impact` on it
(for a file, `get_file_rdeps` and `analyze_impact`), then list what would need to change, with file:line.
