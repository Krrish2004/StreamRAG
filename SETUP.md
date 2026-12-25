# Setup

Installing is covered in the [README](README.md#install). This page is for when something does not work.

Run `streamrag doctor` first. Without the installer the command is `<plugin folder>/bin/streamrag`.

| Symptom | Fix |
|---|---|
| Agent says the MCP server failed to start | Run `streamrag doctor`. The usual cause is Python older than 3.10, or no network on first start |
| `ensurepip is not available` on Debian or Ubuntu | `sudo apt install python3-venv`, or install [uv](https://docs.astral.sh/uv/) |
| "StreamRAG does not index a whole home folder" | Start the agent inside a project |
| TypeScript results look thin | Install Node.js 18+, then restart the agent |
| Anything else | Look in `~/.claude/streamrag/daemon_*.log`. Deleting `~/.claude/streamrag` is safe: it is rebuilt |

## Settings

Environment variables, all optional:

| Variable | Meaning |
|---|---|
| `STREAMRAG_MAX_FILES` | Most files to index |
| `STREAMRAG_IDLE_SECONDS` | How long the background process waits before exiting |
| `STREAMRAG_SCULTA` | Path to the `sculta` program, for the 3D map |
| `STREAMRAG_LLM_MODEL` | Off by default. A Claude model that `ask_graph` may use for questions it cannot parse. Sends the question to Anthropic, and needs the `anthropic` package and `ANTHROPIC_API_KEY` |

## Building the parsers

Only needed when changing them, or for the full C and C++ parser:

```bash
cd parsers/typescript && npm ci && npm run typecheck && npm run build
cd parsers/rust && cargo build --release     # needs libclang
cd parsers/java && mvn package
```
