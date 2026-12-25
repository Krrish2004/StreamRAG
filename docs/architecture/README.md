# Architecture

StreamRAG keeps a graph of your code in memory and answers questions about it over MCP. This page explains how the
parts fit together, what happens when a file changes, and where to look in the source.

[Overview](#overview) · [A question](#what-happens-when-an-agent-asks) · [An edit](#what-happens-when-a-file-changes) ·
[The graph](#the-graph) · [Names](#how-names-become-links) · [Parsers](#parsers) ·
[Daemon](#the-life-of-a-daemon) · [Dashboard](#dashboard) · [Limits](#limits-and-failures) ·
[Unused code](#code-that-nothing-uses-yet) · [Source map](#source-map)

## Overview

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/system-dark.webp">
  <img alt="Claude Code, Codex and Antigravity CLI each talk to their own MCP server. Those servers and the dashboard connect to one daemon per project, which reads the project from disk, uses parsers for TypeScript, Rust, C, C++ and Java, and saves its graph." src="figures/system-light.webp">
</picture>

**One daemon per project owns the graph.** Everything else is a thin client, so agents working in the same project
share one index and get the same answers.

| Process | Lives as long as | Job |
|---|---|---|
| MCP server, `mcp_server.py` | the agent's session | Offers 16 tools and passes each call to the daemon |
| Daemon, `daemon.py` | an hour after the last request | Holds the graph, follows file changes, runs the tools |
| Native parsers, `parsers/` | until no daemon needs them | Parse the languages Python cannot |
| Dashboard, `tui/` | while it is open | Draws what the daemon tells it |

Clients and daemon exchange one line of JSON each way over a Unix socket in `~/.claude/streamrag/` that only your user
can open. The socket's name contains a hash of the project path.

Agents start `scripts/launch.py`, which uses only the standard library. On first run it installs the dependencies into
a private environment, then hands over to the real server.

## What happens when an agent asks

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/question-dark.webp">
  <img alt="Six steps. The agent asks who calls send, the MCP server passes it to the daemon, the daemon looks for changed files on disk, reads only those, runs the tool next to the graph, and returns callers with file and line." src="figures/question-light.webp">
</picture>

**Step 3 keeps answers current.** Before every tool call, the daemon compares each file's modification time with what it
has indexed. An agent can write a file and ask about it straight away, whether or not anything reported the write.

If a large change such as a branch switch takes longer than 10 seconds to read, the daemon answers anyway and says how
many files it is still reading. Answers given during the first index carry a similar notice.

If the daemon cannot be reached, the MCP server falls back to the last saved graph.

## What happens when a file changes

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/edit-dark.webp">
  <img alt="Six steps. A file is saved, both versions are parsed, a gate asks whether the meaning changed, the versions are compared, nodes are updated, the file's names are linked, and other files that mention a changed name are linked again." src="figures/edit-light.webp">
</picture>

`DeltaGraphBridge.process_change` in `bridge/_original.py` does this for one file:

1. **Parse** the old and the new text into functions, classes, variables and imports.
2. **Stop early** if none of them changed. A new comment only moves line numbers. So does a file that no longer parses:
   the graph keeps its last good version.
3. **Compare** by name and kind. Something that kept its kind, position and structure but not its name is a rename.
4. **Update nodes**, removals first. If a removed function still had callers, the result carries a `BREAKING` note.
   A rename does not, even if callers still use the old name.
5. **Link** the names used by what was added or changed.
6. **Link other files again** if they mention a name that changed. This is why adding a function connects callers that
   were written before it existed.

Three things can report a change: the check before each question, a file watcher, and in Claude Code a hook that runs
after each edit. The watcher looks every 2 seconds, or less often in a large project so that it stays near 2% of one core.

The first index takes a shorter route. It adds every node, then links everything in one pass, so the result does not
depend on the order in which files were read.

## The graph

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/model-dark.webp">
  <img alt="Example nodes and links. An import points to the function encode. The method Client.send calls encode, uses the type Response and is decorated by retry. The class Client inherits from Session." src="figures/model-light.webp">
</picture>

| Nodes | Links | Made from |
|---|---|---|
| `function` (methods too, as `Class.method`) | `calls` | Calls and constructors |
| `class` | `inherits` | Base classes |
| `variable` | `uses_type` | Type annotations |
| `import` | `imports` | Import lines, to the thing they import |
| `module_code` (code outside any function) | `decorated_by` | Decorators |

A node's id is a hash of its file, kind and name. Moving a function within its file keeps its id and its links.
Renaming it creates a new node.

`graph.py` also indexes nodes by name, by file and by the names they mention, so most questions are a few lookups
rather than a search.

**On disk** the graph is one JSON file per project, saved once a minute if it changed and again on exit. It includes a hash of each
file's content, so a restart only parses files whose content is different.

## How names become links

A parser sees `client.send()`. The graph has to decide which `send` that is, and this step decides how accurate the
answers are.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/resolution-dark.webp">
  <img alt="Six descending steps, each tried when the one before fails. Follow the import or class, use the type, look in the same or imported files, take a single candidate, take the closest match, or make no link. Confidence falls from high to none." src="figures/resolution-light.webp">
</picture>

The figure shows the general order. Each link records how sure it is.

- **JavaScript and TypeScript** follow modules exactly, in `bridge/js_modules.py`: named and default imports, namespaces,
  `export *`, re-exports, and `@/` and `~/` aliases. Two modules never share a name by accident, so there is no guessing
  between files.
- **Python** works out types first, in `extractor.py`: annotations, assignments such as `client = Client()`, attributes
  set on `self`, and `super()`. `client.send` then becomes `Client.send` before anything is looked up.
- **Other languages** rely more on the later steps: names in imported files, then the closest file.

Names from the standard library and from packages are not linked. Code that picks its target while running, such as
`getattr`, cannot be followed at all.

[The accuracy benchmark](../../benchmarks/accuracy) measures the result against independent tools.

## Parsers

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/parsing-dark.webp">
  <img alt="Python uses its own ast module. TypeScript and JavaScript use the TypeScript compiler, Rust, C and C++ use syn and libclang, and Java uses JavaParser. If a parser is missing, tree-sitter or regular expressions take over." src="figures/parsing-light.webp">
</picture>

Native parsers are separate processes, started only if the project contains their language, and shared between projects.
`parsers/wrapper.py` tries the native parser first and switches to the fallback if there is no answer, so a missing tool
costs accuracy but never stops the index.

| Language | Native parser | What it needs | Fallback |
|---|---|---|---|
| Python | none, uses `ast` | nothing | none needed |
| TypeScript, JavaScript | `parsers/typescript` | Node.js; the bundle is in the repository | tree-sitter for TSX and JSX, regex for the rest |
| Rust, C, C++ | `parsers/rust` | building with `cargo` | tree-sitter for Rust, regex for C and C++ |
| Java | `parsers/java` | Java; the parser is in the repository | regex |

**To add a language**, subclass `LanguageExtractor` in `languages/base.py` and register it in `languages/registry.py`.

## The life of a daemon

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/lifecycle-dark.webp">
  <img alt="Six stages. Take a lock, load the saved graph, start listening, index changed files, serve requests, then save and exit after an hour without requests." src="figures/lifecycle-light.webp">
</picture>

- **Only one can run.** Several agents may start a daemon at the same moment. The operating system's file lock lets one
  through and is released even if that daemon crashes.
- **It listens before it indexes.** Clients can see progress instead of timing out. Indexing runs in slices of about 20
  milliseconds so that requests are answered in between.
- **A saved graph more than a day old is ignored** and the project is indexed from the beginning.

While serving, it watches files, saves the graph every minute if it changed, and works through queued updates.

## Dashboard

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/dashboard-dark.webp">
  <img alt="Five stages. Data arrives from the daemon, layout pulls linked files together, scene draws them with Sculta or a built-in renderer, picture turns the image into characters, and views and app draw the terminal screen." src="figures/dashboard-light.webp">
</picture>

`streamrag tui` holds no graph. It asks the daemon for its state every second, and the daemon sends the large part, the
files and links, only when the graph has changed. The map is drawn on its own thread so the keyboard stays responsive.

The map uses [Sculta](https://www.npmjs.com/package/sculta-3d) if it is installed, and otherwise draws the same scene
itself.

## Limits and failures

| Situation | What happens |
|---|---|
| More than 20,000 files | The rest are left out, and answers say so. Change it with `STREAMRAG_MAX_FILES` |
| A file over 1 MB | Skipped |
| A file git ignores | Skipped in a git repository |
| Started in your home folder | Not indexed, and answers say so |
| A Python file with a syntax error | Keeps its last good version; if it never had one, it is left out until it parses |
| A file that makes a parser fail | Logged and skipped; the rest is indexed |
| The daemon has stopped | The next question starts it again |

## Code that nothing uses yet

These parts exist and are tested, but do not affect what you get today. Knowing this saves time when reading the source.

- **The `PreCompact` hook** runs, but Claude Code discards its output, so nothing is added to the summary.
- **Three hook scripts** are not registered in `hooks.json`: `pre_read_context.py`, `pre_explore_redirect.py` and
  `pre_user_prompt.py`. The daemon commands they use, and the injection gate behind them, have no other caller.
- **Embeddings** in `embeddings/`, an optional extra, are only used by those same commands.
- **AI sessions** in `v2/versioned_graph.py` can detect edits made while an agent was working. No client starts one.
- **`bridge/processor.py`** is the class other modules import, but it passes everything to `bridge/_original.py`. The
  modules beside it, such as `node_finder.py` and `edge_resolver.py`, are an unfinished split of that file.

## Source map

| Looking for | Start in |
|---|---|
| A tool's answer | `streamrag/mcp_tools/`, run inside the daemon by `host.py` |
| Requests, file watching, start and stop | `streamrag/daemon.py` |
| Updates and name resolution | `streamrag/bridge/_original.py`, `bridge/js_modules.py` |
| Nodes, links and searches | `streamrag/graph.py`, `streamrag/models.py` |
| Python parsing | `streamrag/extractor.py` |
| Other languages | `streamrag/languages/`, `streamrag/parsers/`, `parsers/` |
| Saving and loading | `streamrag/storage/memory.py` |
| Dashboard | `streamrag/tui/` |
| Install and setup | `install.sh`, `scripts/launch.py`, `streamrag/cli.py` |

The figures are modelled in Sculta by [`figures/build.py`](figures/build.py). Edit it and run it again to change one.
