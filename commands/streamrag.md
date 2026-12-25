---
description: Show the code graph for this project (size, hotspots, most depended-on files)
allowed-tools: ["Bash"]
---

Run this and show the user its output as is:

```
"${CLAUDE_PLUGIN_ROOT}/bin/streamrag" status "${CLAUDE_PROJECT_DIR:-.}"
```

If it fails, run `"${CLAUDE_PLUGIN_ROOT}/bin/streamrag" doctor` and explain what is missing.
