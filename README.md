<div align="center">

<picture>
  <source media="(prefers-color-scheme: dark)" srcset=".github/images/banner-dark.webp">
  <img alt="StreamRAG: A live code graph that gives AI coding tools the structure of your codebase." src=".github/images/banner-light.webp" width="100%">
</picture>

[Install](#install) · [What it answers](#what-it-answers) · [Dashboard](#dashboard) · [Benchmarks](#benchmarks) · [Limits](#limits)

</div>

StreamRAG keeps a graph of your code: what calls what, what a change reaches, what is unused, where the cycles
are. You explore it in a terminal dashboard, and your coding agent can query it. It checks the files on disk
before every answer, so the graph is never behind your edits.

It runs on your machine as an MCP server. It needs no account or API key, and your code is not sent anywhere.

<div align="center">
<img src="assets/demo.gif" alt="The StreamRAG dashboard exploring the rich library" width="840"/>

[Watch the full demo (45 s)](assets/demo.mp4). Everything in it is a real recording.
</div>

## Install

**Claude Code**, inside a session:

```
/plugin marketplace add Krrish2004/StreamRAG
/plugin install streamrag@streamrag
```

**Codex, Antigravity CLI and Claude Code**, whichever you have, plus the `streamrag` command:

```bash
curl -fsSL https://raw.githubusercontent.com/Krrish2004/StreamRAG/main/install.sh | sh
```

Restart the agent and ask it "use StreamRAG: who calls `<a function>`?". The first start downloads a few Python packages into
a private environment in `~/.claude/streamrag/venv`; nothing else on your system changes.

You need macOS or Linux (or WSL) and Python 3.10+. With Node.js 18+ installed, TypeScript and JavaScript are
read by the TypeScript compiler; without it, by a simpler parser that finds noticeably less.
If anything looks wrong, run `streamrag doctor`.

## What it answers

| Ask your agent | StreamRAG tool |
|---|---|
| "Who calls `Session.request`?" | `get_callers` |
| "What breaks if I change `models.py`?" | `analyze_impact` |
| "Which files matter for adding rate limiting?" | `scope_task` |
| "Where is `parse_options` defined?" | `find_symbol` |
| "How does the CLI end up in the database layer?" | `find_path` |
| "Is any of this unused? Any import cycles?" | `find_dead_code`, `find_cycles` |
| "Give me the big picture, with a diagram" | `get_architecture`, `visualize_deps` |

Also `get_callees`, `get_file_deps`, `get_file_rdeps`, `get_file_structure`, `get_exports`, `session_changes`
and `ask_graph`. In Claude Code, edits that remove something still in use are flagged as they happen.

**Name StreamRAG when you want it.** Left to choose, agents search with grep, and for "who calls this?" they
do that well ([measured below](#benchmarks)). Use StreamRAG to look around a project yourself, and for questions
about the whole of it: hotspots, cycles, unused code, what a change reaches.

## Dashboard

```bash
streamrag tui            # in any project
streamrag status         # the same facts as plain text
```

In Claude Code, `/streamrag-dashboard` opens it in a tmux pane next to your session.

| | |
|---|---|
| <img src="assets/gallery/3-hotspots.png" alt="Hotspots: most called functions"/> | <img src="assets/gallery/4-risks.png" alt="Risks: import cycles and unused code"/> |
| <img src="assets/gallery/5-callers.png" alt="Callers of a class"/> | <img src="assets/gallery/6-live.png" alt="Live feed of agent questions and edits"/> |

The spinning map is drawn with [Sculta](https://www.npmjs.com/package/sculta-3d) when it is installed
(`npm i -g sculta-3d`) and with a built-in renderer when it is not.

## Benchmarks

**Does it name the right callers?** We compared its answers with those of a real type checker (jedi for Python,
the TypeScript compiler for TypeScript) on projects that were never looked at while tuning.

<img src="assets/gallery/7-accuracy.png" alt="F1 of StreamRAG and grep on five Python packages" width="840"/>

| Project | Calls | Precision | Recall | F1 | grep F1 |
|---|--:|--:|--:|--:|--:|
| requests | 244 | .99 | .98 | **.99** | .83 |
| jinja2 | 1,016 | .97 | .95 | **.96** | .81 |
| typer | 680 | .98 | .93 | **.95** | .79 |
| aiohttp | 1,385 | .97 | .90 | **.94** | .39 |
| werkzeug | 948 | .98 | .88 | **.93** | .52 |
| ky (TypeScript) | 254 | 1.00 | .98 | **.99** | |
| TanStack query-core (TypeScript) | 583 | .99 | .93 | **.96** | |
| pinia (TypeScript) | 60 | 1.00 | 1.00 | **1.00** | |

The grep column is its raw matches, with nobody reading them. An agent does read them, which changes the picture:

**Does it make agents better or cheaper?** Not at finding callers. We asked Claude Code (Sonnet) "which functions
call X?" for randomly drawn functions in the five Python projects above, with and without StreamRAG installed:

| | Runs each | F1, grep only | F1, StreamRAG installed | Tokens, grep only | Tokens, StreamRAG installed |
|---|--:|--:|--:|--:|--:|
| Any function | 16 | 1.00 | 1.00 | 49k | 53k |
| Names that appear 80+ times | 24 | .98 | .98 | 70k | 69k |

In all 40 runs with StreamRAG installed the agent never called it. Answering from the graph inside `grep` itself
did not help either: it used more tokens and was no more accurate
([experiment](https://github.com/Krrish2004/StreamRAG/tree/experiment/define-grep),
[every run](benchmarks/agent)). We have not tested larger projects, real edits, or whole-project questions.

**Is it fast on a big project?** SciPy, 1,002 files and 46,700 links, on a 24-core Linux desktop:

| | |
|---|--:|
| First index | 18 s (33 s with the machine busy) |
| Question, answered through the daemon | about 10 ms |
| Edit a file, then get an answer that includes it | under 0.1 s typical, 1.5 s worst |
| Restart with nothing changed | 1 to 2 s |
| Memory | about 320 MB |

A 100-file project is ready in about two seconds.

Reproduce: [`benchmarks/accuracy/run.py`](benchmarks/accuracy/run.py) and
[`benchmarks/scale.py`](benchmarks/scale.py). An agent report on an older
version, with too few tasks to settle anything, is [here](benchmarks/BENCHMARK_REPORT.md).

## Limits

- **Languages.** Python and TypeScript/JavaScript are measured above. Rust, Java, C and C++ work, but we have
  not measured how accurate they are. C and C++ use simple pattern matching unless you build the parser in
  `parsers/rust`.
- **Dynamic code.** Calls made through reflection, dependency injection or plugin registries are invisible.
  "No callers" is a hint to check, not permission to delete.
- **Python types** come from annotations, imports and assignments, not from full type inference.
- **Windows** works only through WSL.

## How it works

One background process per project keeps the graph in memory. A question from any agent goes to that process,
which first compares files with what it has indexed, updates only the functions that changed, and then answers.
Claude Code, Codex, Antigravity and the dashboard share the same process. It exits after sitting idle.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/architecture/figures/system-dark.webp">
  <img alt="Each agent talks to its own MCP server. The servers and the dashboard share one daemon per project, which holds the live graph." src="docs/architecture/figures/system-light.webp">
</picture>

[Architecture](docs/architecture/README.md) explains each part, with figures.

## Commands

| | |
|---|---|
| `streamrag tui` · `status [--json]` | Dashboard, or a text summary |
| `streamrag setup [claude\|codex\|antigravity]` | Connect the agents installed on this machine |
| `streamrag doctor` | Check every part and say how to fix it |
| `/streamrag` · `/streamrag-ask` · `/streamrag-context` · `/streamrag-dashboard` | In Claude Code |

To remove it: `/plugin uninstall streamrag@streamrag`, `codex mcp remove streamrag`, `agy mcp remove streamrag`,
then delete `~/.claude/streamrag` and `~/.local/share/streamrag`.

## Contributing

```bash
pip install -e ".[dev,ast,parsers]"
python -m pytest tests/ -q
```

See [CLAUDE.md](CLAUDE.md) for how the code is laid out. [MIT licence](LICENSE).
