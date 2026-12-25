# Architecture

StreamRAG keeps a graph of your code in memory and answers questions about it over MCP. This page describes the
system as it is today, in version 3.0.0: how the parts fit together, what happens when a file changes, and where to
look in the source. Each statement names the file and lines it was read from. Paths without a folder are under
`streamrag/`.

[Guide](#how-this-guide-is-organised) · [Overview](#overview) · [A question](#what-happens-when-an-agent-asks) ·
[An edit](#what-happens-when-a-file-changes) · [The graph](#the-graph) · [Names](#how-names-become-links) ·
[Parsers](#parsers) · [Daemon](#the-life-of-a-daemon) · [Dashboard](#dashboard) · [Limits](#limits-and-failures) ·
[Unused code](#code-that-nothing-uses-yet) · [Source map](#source-map)

## How this guide is organised

The guide has three parts.

1. **This page** is the overview of the system today.
2. **Fifteen module pages** in [`modules/`](modules/) describe one module each: the code today with file and line,
   its contracts, its failure behaviour, its problems, and its target design.
3. **[decisions.md](decisions.md)** is the target design, decisions D-01 to D-48, and the reason for each. Nothing in
   it is built unless a decision says "Built".

| Module page | What it covers |
|---|---|
| [Daemon and its client](modules/daemon.md) | The background process per project and the module that starts it and sends it requests |
| [MCP server](modules/mcp-server.md) | The process an agent starts; it lists the tools and passes each call to the daemon |
| [MCP tools](modules/mcp-tools.md) | The 16 questions an agent asks about the graph |
| [Update pipeline](modules/update-pipeline.md) | How one changed file becomes changes to nodes and links |
| [Name resolution](modules/name-resolution.md) | How a name a parser reports becomes a link to one node |
| [Graph and data model](modules/graph-model.md) | The graph in memory, its indexes and searches, and the records modules pass around |
| [Python extraction](modules/python-extraction.md) | Python text to entities, with hashes and local type inference |
| [Tree-sitter and regex extractors](modules/language-extractors.md) | The extractors that run inside the Python process, and the registry that picks one |
| [Native parser processes](modules/native-parsers.md) | The helper processes for TypeScript and JavaScript, Rust, C and C++, and Java |
| [Saved state](modules/storage.md) | The JSON file per project that a restarted daemon loads |
| [Hooks and context](modules/hooks-context.md) | The Claude Code hook scripts and the code that builds text for the agent |
| [Versioning, zones, propagation and debouncing](modules/v2-engine.md) | The six files in `v2/` |
| [Terminal dashboard](modules/dashboard.md) | The screen behind `streamrag tui` |
| [Install, launcher and command line](modules/launch-cli.md) | `install.sh`, `scripts/launch.py` and the `streamrag` commands |
| [Tests, benchmarks and CI](modules/quality.md) | The pytest suite, the benchmark scripts and the two workflows |

## Overview

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/system-dark.webp">
  <img alt="Claude Code, Codex and Antigravity CLI each talk to their own MCP server. Those servers and the dashboard connect to one daemon per project, which reads the project from disk, uses parsers for TypeScript, Rust, C, C++ and Java, and saves its graph." src="figures/system-light.webp">
</picture>

**One daemon per project owns the graph.** The other processes are clients, so agents working in the same project
share one index.

| Process | Lives as long as | Job |
|---|---|---|
| MCP server, `mcp_server.py` | the agent's session | Offers 16 tools and passes each call to the daemon (`mcp_server.py:259-264`) |
| Daemon, `daemon.py` | an hour after the last request (`daemon.py:75,670-678`) | Holds the graph, follows file changes, runs the tools |
| Native parsers, `parsers/` | until a daemon exits and finds no other live daemon socket (`daemon.py:680-689`) | Parse TypeScript, JavaScript, Rust, C, C++ and Java |
| Dashboard, `tui/` | while it is open | Draws what the daemon tells it |

Clients and daemon exchange one line of JSON each way over a Unix socket in `~/.claude/streamrag/`. The socket's name
contains a hash of the project path (`daemon.py:191,210`). The daemon sets the socket's mode to `0600`
(`daemon.py:1843`).

Agents start `scripts/launch.py` (`.mcp.json:4-8`), which uses only the standard library (`scripts/launch.py:12-17`).
When the private environment in `~/.claude/streamrag/venv` is not ready, it installs the dependencies there, then
hands over to `streamrag.cli` (`scripts/launch.py:99-110`).

## What happens when an agent asks

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/question-dark.webp">
  <img alt="Six steps. The agent asks who calls send, the MCP server passes it to the daemon, the daemon looks for changed files on disk, reads only those, runs the tool next to the graph, and returns callers with file and line." src="figures/question-light.webp">
</picture>

**Step 3 keeps answers current.** Before every tool call, the daemon lists the project's files and compares each
modification time with the one it has indexed (`daemon.py:761-778,1796`). An agent writes a file and asks about it
straight away, and no hook has to report the write. The check is skipped while the first index runs
(`daemon.py:767`).

- **A large change.** If a change such as a branch switch takes longer than 10 seconds to read, the daemon answers
  anyway. The answer starts with the number of files it is still reading (`daemon.py:116,770-777,1798-1800`).
- **The first index.** The MCP server waits up to 20 seconds for it, then asks anyway and adds a notice after the
  answer (`mcp_server.py:33,146-152,168-170,263-264`).
- **No result from the daemon.** The MCP server then runs the tool itself (`mcp_server.py:156-163,260-262`). This
  happens when the daemon cannot be reached, when it does not reply within 60 seconds, and when the tool raised
  inside the daemon. The MCP server reads the daemon's snapshot of the graph, else the saved file whatever its age,
  else an empty graph (`mcp_server.py:179-221`). The answer does not say that this happened. Decision D-07 removes
  this path.

Details: [modules/mcp-server.md](modules/mcp-server.md), [modules/daemon.md](modules/daemon.md).

## What happens when a file changes

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/edit-dark.webp">
  <img alt="Six steps. A file is saved, both versions are parsed, a gate asks whether the meaning changed, the versions are compared, nodes are updated, the file's names are linked, and other files that mention a changed name are linked again." src="figures/edit-light.webp">
</picture>

`DeltaGraphBridge.process_change` in `bridge/_original.py` does this for one file. Line numbers in the list are in
that file.

1. **Parse** the old and the new text into functions, classes, variables and imports (`:373-374`). The old text is
   the last text the bridge saw for the file (`daemon.py:539`).
2. **Stop early** if the set of names and signature hashes is the same (`:384-386,482-492`). Only line numbers are
   refreshed. Two cases need care:
   - *Comments.* A comment in a Python file does not change a hash, because the hash is taken from the syntax tree
     (`extractor.py:55-69`). A docstring is part of the tree, so a docstring edit is a change. The regex extractors
     hash the text of a declaration, comments included, so there a comment edit is a change
     (`languages/regex_base.py:188-190,416-417`).
   - *A file that no longer parses.* The new text gives no entities, the gate answers "no change", and the nodes stay
     (`:381-382`). The broken text is stored as the previous version (`:484`). If the next valid save deletes a
     function, the comparison runs against the broken text and the function's node stays in the graph (`:479`).
     Decisions D-28 and D-29 fix this.
3. **Compare** by name and kind (`:409-414`). An entity of the same kind, with overlapping lines and an equal
   structure hash but another name, is a rename (`:426-440`).
4. **Update nodes**, removals first (`:500-524`). A removed entity that nodes in other files linked to carries their
   names in `had_callers`.
5. **Link** the names used by what was added or changed (`:566,714-717`).
6. **Link other files again** if they mention a name that changed (`:733-735,865-885`). This is why adding a function
   connects callers that were written before it existed.

**The `BREAKING` note** is built from `had_callers`, and only on the hook path (`daemon.py:808-865,951-962`). The
hook prints it as a `systemMessage` (`hooks/scripts/on_file_change.py:186-200`). The reply is empty when the watcher
or the check before a question applied the edit first (`daemon.py:835-837`). A rename produces no note:
only `remove_node` operations are read (`daemon.py:957-958`). Agents without the hook get no note.

Three things report a change: the check before each tool call (`daemon.py:1796`), a file watcher
(`daemon.py:1546-1563`), and in Claude Code a hook that runs after each edit (`hooks/hooks.json:4-14`). The watcher
looks every 2 seconds, or less often in a large project so that listing stays near 2% of one core
(`daemon.py:87,1552-1553`).

The first index takes a shorter route. It adds every node with no links, then `resolve_steps` sorts the nodes and
links everything in one pass (`daemon.py:492-499`; `bridge/_original.py:526-527,1169-1184`). A restart that finds one
changed file runs the same pass, which clears and rebuilds every link in the project (`daemon.py:498-499`;
`bridge/_original.py:1172-1173`).

Details: [modules/update-pipeline.md](modules/update-pipeline.md).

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

A node's id is a hash of its file, kind and name (`bridge/_original.py:61-64`). Moving a function within its file
keeps its id and its links. Renaming it creates a new node. Two definitions with the same name and kind in one file
share one id.

`graph.py` also indexes nodes by file, by type, by name and by the names they mention (`graph.py:34-46`), so most
questions are a few lookups, not a search.

**On disk** the graph is one JSON file per project, `~/.claude/streamrag/graph_<project id>.json`
(`storage/memory.py:196-221`). The daemon saves it once a minute if it changed, and again on exit
(`daemon.py:84,670-675,802`). The file includes a hash of each file's content (`storage/memory.py:53`), so a restart
parses only files whose content is different (`daemon.py:517`).

Details: [modules/graph-model.md](modules/graph-model.md), [modules/storage.md](modules/storage.md).

## How names become links

A parser sees `client.send()`. The graph has to decide which `send` that is, and this step decides how accurate the
answers are.

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/resolution-dark.webp">
  <img alt="Six descending steps, each tried when the one before fails. Follow the import or class, use the type, look in the same or imported files, take a single candidate, take the closest match, or make no link. Confidence falls from high to none." src="figures/resolution-light.webp">
</picture>

The figure shows the general order. Each link records how sure it is, as `high`, `medium` or `low`
(`bridge/_original.py:1793-1810`). No MCP tool shows that label: `streamrag/mcp_tools/` does not contain the word
`confidence`.

- **JavaScript and TypeScript** follow imports to files in `bridge/js_modules.py`. A relative specifier is tried with
  each extension and with `/index` (`:50-62`). `@/` and `~/` are looked up as a path suffix in the module index of the
  whole project (`:46-48`). Any other specifier is not a project file (`:49-50`). When a module does not export the
  imported name, the link goes to its default export (`:106`; `bridge/_original.py:1317`).
- **Python** works out types first, in `extractor.py`: local and module-level types, attributes set on `self`,
  constructor calls and `super()` (`:748-756,776-788`). `client.send` then becomes `Client.send` before anything is
  looked up.
- **Every language** then goes through one ladder in `_find_target_node` (`bridge/_original.py:1524`). An exact name
  is taken from an imported file, else from the same file, else from any other file (`:1793-1801`). The last step
  links a bare name to any node of that name that is not an import, labelled `low` (`:1854-1871`).

Names in fixed lists of builtins, standard-library modules and known packages are not linked
(`bridge/_original.py:1320-1350,1458-1468`). The Python builtin list is tested for files of every language
(`:1461`). An import from a package that the lists do not know is linked to a project definition of the same name,
labelled `high` (`:898,1372-1388`). Decision D-33 replaces these rules: a link needs evidence.

[The accuracy benchmark](../../benchmarks/accuracy) measures the result against independent tools.

Details: [modules/name-resolution.md](modules/name-resolution.md),
[modules/python-extraction.md](modules/python-extraction.md).

## Parsers

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/parsing-dark.webp">
  <img alt="Python uses its own ast module. TypeScript and JavaScript use the TypeScript compiler, Rust, C and C++ use syn and libclang, and Java uses JavaParser. If a parser is missing, tree-sitter or regular expressions take over." src="figures/parsing-light.webp">
</picture>

Native parsers are separate processes. The daemon starts one only if the project contains its language, and tries
each one once (`daemon.py:566-580`). Their sockets are in `~/.claude/streamrag/parsers`, shared between projects
(`languages/registry.py:100`). `parsers/wrapper.py` asks the native parser first and calls the fallback when there is
no answer (`parsers/wrapper.py:134-159`), so a file is still indexed when a parser is missing.

| Language | Native parser | What it needs | Fallback |
|---|---|---|---|
| Python | none, uses `ast` | nothing | none needed |
| TypeScript, JavaScript | `parsers/typescript` | Node.js; `dist/server.js` is in the repository | tree-sitter for TSX and JSX, regex for the rest |
| Rust, C, C++ | `parsers/rust` | building with `cargo`; libclang (`parsers/rust/Cargo.toml:9`) | tree-sitter for Rust, regex for C and C++ |
| Java | `parsers/java` | Java; `target/parser.jar` is in the repository | regex |

The commands are in `parsers/manager.py:26-30`. Tree-sitter is used when its package and grammar import, else the
regex class is used (`languages/registry.py:68-97`).

**To add a language**, subclass `LanguageExtractor` in `languages/base.py` and register it in
`create_default_registry` (`languages/registry.py:216-233`).

Details: [modules/native-parsers.md](modules/native-parsers.md),
[modules/language-extractors.md](modules/language-extractors.md).

## The life of a daemon

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/lifecycle-dark.webp">
  <img alt="Six stages. Take a lock, load the saved graph, start listening, index changed files, serve requests, then save and exit after an hour without requests." src="figures/lifecycle-light.webp">
</picture>

- **Only one runs per project.** Several agents start a daemon at the same moment. The operating system's file lock
  lets one through (`daemon.py:1869-1887`), and the system releases the lock when that process ends, a crash included.
- **It listens before it indexes** (`daemon.py:1838-1844`). Clients see progress instead of timing out. Indexing runs
  in slices of 20 milliseconds so that requests are answered in between (`daemon.py:74,553-561`).
- **A saved graph more than 24 hours old is ignored** and the project is indexed from the beginning
  (`daemon.py:309-310`; `storage/memory.py:247-257`).
- **It exits after an hour without a request** (`daemon.py:75,676-678`). Every request counts, a dashboard poll
  included (`daemon.py:1794`).

While serving, it watches files, saves the graph every minute if it changed, and runs two more loops for queued
updates (`daemon.py:1844-1848`).

Details: [modules/daemon.md](modules/daemon.md).

## Dashboard

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/dashboard-dark.webp">
  <img alt="Five stages. Data arrives from the daemon, layout pulls linked files together, scene draws them with Sculta or a built-in renderer, picture turns the image into characters, and views and app draw the terminal screen." src="figures/dashboard-light.webp">
</picture>

`streamrag tui` holds no graph. It asks the daemon for its state every second (`tui/app.py:25,87-101`). The daemon
sends the large part, the files and links, only when the graph has changed and no index is running
(`daemon.py:749-758`). The map is drawn on its own thread so the keyboard stays responsive (`tui/app.py:31-32`).

The map uses [Sculta](https://www.npmjs.com/package/sculta-3d) if it is installed, and otherwise draws the same scene
itself (`tui/scene.py:128-137`).

Details: [modules/dashboard.md](modules/dashboard.md).

## Limits and failures

| Situation | What happens today |
|---|---|
| More than 20,000 files | The first index stops at the cap, and the MCP server adds a notice to answers (`daemon.py:72,477-482`; `mcp_server.py:174-176`). The watcher and the check before a question list files with no cap and add the rest; ping keeps the old count (`daemon.py:720,1599-1611,1618-1622`). Change the cap with `STREAMRAG_MAX_FILES`. D-19 makes it a hard limit |
| A file over 1 MB | Skipped by the index and the watcher (`daemon.py:76,526-527`). The hook path reads it whole (`daemon.py:878-888`) |
| A file git ignores | Left out of the listing in a git repository (`daemon.py:140-151,452-459`). The hook path does not check (`daemon.py:813-814`) |
| Started in your home folder | Not indexed, and answers say so (`daemon.py:444-446`; `mcp_server.py:171-173`) |
| A Python file with a syntax error | Its nodes stay, with the limit described under step 2 above. A file that has never parsed has no node, and nothing reports it (`bridge/_original.py:381-386`) |
| A file that makes the pipeline raise | Logged on the index and watcher path. The file's hash is stored anyway, so it is not tried again until its content changes (`daemon.py:542-545`). The hook path has no handler (`daemon.py:915-928`). D-30 fixes this |
| The daemon has stopped | The next tool call starts it again (`mcp_server.py:132-143`). Until it answers, the MCP server answers itself, as described above |

Each module page has a full table under "Failure behaviour".

## Code that nothing uses yet

These parts exist and are tested, but do not affect what you get today. Knowing this saves time when reading the
source. Decision [D-22](decisions.md#d-22-subsystems-that-deliver-nothing-are-removed) removes this code; the
`PreCompact` hook goes with D-25 and the bridge wrapper with D-27.

- **The `PreCompact` hook** runs and prints a summary (`hooks/hooks.json:16-26`; `hooks/scripts/pre_compact.py:82-88`),
  but Claude Code discards its output, so nothing is added to the summary.
- **Three hook scripts** are not registered in `hooks/hooks.json`: `pre_read_context.py`, `pre_explore_redirect.py`
  and `pre_user_prompt.py`. The daemon commands they send, `get_read_context`, `classify_query` and
  `classify_user_prompt` (`daemon.py:1742-1744`), and the injection gate behind them (`daemon.py:50,1018`), have no
  other caller.
- **Embeddings** in `embeddings/`, an optional extra (`pyproject.toml:36`), are built only by those same commands
  (`daemon.py:1260,1287`).
- **AI sessions** in `v2/versioned_graph.py:231` detect edits made while an agent was working. No client sends
  `start_session` or `complete_session`; only the helpers in `daemon_client.py:156,166` name them.
- **`bridge/processor.py`** is the class other modules import, but it passes everything to `bridge/_original.py`
  (`bridge/processor.py:60-66`). It builds four helpers "for future use" (`bridge/processor.py:74-78`): the modules
  beside it, such as `node_finder.py` and `edge_resolver.py`, are an unfinished split of that file.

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

Each figure is one file in [`figures/scenes/`](figures/scenes/), drawn by [`figures/build.py`](figures/build.py). To
change a figure, edit its scene and run the build again. [`figures/README.md`](figures/README.md) explains how.
