---
description: Open the live StreamRAG dashboard next to this session
allowed-tools: ["Bash"]
---

Run:

```
"${CLAUDE_PLUGIN_ROOT}/bin/streamrag" split "${CLAUDE_PROJECT_DIR:-.}"
```

Inside tmux this opens the dashboard in a pane on the right. Otherwise it prints the command to run in a
second terminal; pass that command on to the user. Do not run `streamrag tui` yourself: it is interactive.
