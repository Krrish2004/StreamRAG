#!/usr/bin/env python3
"""PreToolUse hook for Bash: `#define grep streamrag`.

Puts a shell function named grep in front of a command that searches the
project recursively. Commands that process grep's output are left alone.
"""

import json
import os
import re
import shlex
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
RECURSIVE = re.compile(r"(?:^|[;&|(]\s*)grep\s+(?:-\S+\s+)*(?:-[a-zA-Z]*[rR]|--recursive)")
# Dropping lines with `head` or `grep -v` works on grouped output too; other tools expect grep's own format
CONSUMED = re.compile(r"\|\s*(?!head\b|grep\s+-[a-zA-Z]*v)\w|\$\(|`|>\s*[^&\s/]|<<")

DEFINE = """if declare -f grep >/dev/null 2>&1; then eval "_streamrag_$(declare -f grep)"; \
else _streamrag_grep() {{ command grep "$@"; }}; fi
grep() {{ if python3 {tool} check "$@"; then _streamrag_grep -nH "$@" | STREAMRAG_PROJECT={project} \
python3 {tool} group "$@"; else _streamrag_grep "$@"; fi; }}
"""


def main() -> None:
    try:
        request = json.load(sys.stdin)
    except ValueError:
        return
    tool_input = request.get("tool_input", {})
    command = tool_input.get("command", "")
    unquoted = re.sub(r"'[^']*'|\"(?:\\.|[^\"\\])*\"", "Q", command)
    if not RECURSIVE.search(unquoted) or CONSUMED.search(unquoted):
        return
    project = os.environ.get("CLAUDE_PROJECT_DIR") or request.get("cwd") or os.getcwd()
    define = DEFINE.format(tool=shlex.quote(os.path.join(ROOT, "streamrag", "grep.py")),
                           project=shlex.quote(project))
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse", "updatedInput": {**tool_input, "command": define + command}}}))


if __name__ == "__main__":
    main()
