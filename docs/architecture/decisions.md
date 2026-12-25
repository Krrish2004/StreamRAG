# Design and decisions

This page is the target design of StreamRAG. The code as it is today is described in [README.md](README.md) and in
`modules/`. Nothing on this page is built unless a decision says "Built".

Three proposals were merged here: one that put simplicity first, one that put reliability first, and one that put
value to the agent first. Where they agreed, the shared choice was adopted. Where they differed, the simplest option
that keeps answers correct and keeps the product worth installing was chosen, and the record says why the others lost.

Evidence lines refer to version 3.0.0 at commit `43eb0841`. A number is a measurement only when its evidence names a
file or a result. Every other number is marked "design constant" or "existing value".

Terms used on this page:

- **Daemon**: the one background process per project that holds the graph.
- **Proxy**: the MCP server process an agent starts. In the target it holds no graph and only forwards calls.
- **Revision**: one whole number owned by the graph. It grows by 1 each time a change is applied.
- **Journal**: a bounded list of applied changes, each stamped with its revision.
- **Notice**: a short line the daemon attaches to an answer to say the answer is incomplete or that something broke.
- **Tier**: the parser that produced a file's nodes (`ast`, `native` or `tree-sitter`).
- **Via**: the rule that created a link, stored on the link.

## Principles

1. **One owner.** The daemon is the only place where the graph lives, tools run and state is written. Two owners of
   the same data are the source of the stale answers and overwritten files found in the module reports.
2. **Omit, never invent.** A parser or a resolver leaves a node or a link out when it has no evidence. A missing link
   costs recall; a wrong link makes an impact answer false while it looks certain.
3. **Same graph however reached.** A graph updated edit by edit equals a graph built from nothing from the same
   files. An answer that depends on the order of past edits cannot be trusted or tested.
4. **Fail by name.** Every failure has a code and reaches the reader; no failure turns into an answer from other
   data. "No callers" from an empty graph reads as "safe to delete".
5. **Do not rely on the model choosing a tool.** What must reach the model travels in a hook result or in an answer
   the model already asked for, and prompt text never changes between starts. In the project's own benchmark agents
   called the tools in 0 of 40 runs (`README.md:110`).
6. **Code that nothing reaches is deleted.** It is loaded, tested and documented as if it worked, and git history
   keeps the copy.

## Target architecture

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/target-dark.webp">
  <img alt="The target design. Claude Code, Codex, Antigravity CLI and the dashboard all start through one launcher. Each agent has a proxy that holds no graph and forwards calls to the one daemon per project. The daemon owns the graph, the journal and the state file, and runs the TypeScript parser as its child. Claude Code's edit hook tells the daemon directly that one file changed." src="figures/target-light.webp">
</picture>

**Processes.**

| Process | Target | Changes from today |
|---|---|---|
| Launcher, `bin/streamrag` | The only entry point. Builds or finds the private environment, then runs the command | `.mcp.json`, the pip script and `python -m streamrag.mcp_server` stop being entry points (D-01) |
| Proxy, `streamrag mcp` | Lists 15 tools from one table and forwards each call. Holds two numbers: the revision when it connected and the last revision it saw | No graph, no saved-file reading, no local run of a tool (D-07) |
| Daemon, `streamrag/daemon/` | One per project. Owns graph, journal, state file, tool execution and notices | One ingestion function, one revision, five commands, a state machine (D-18, D-20, D-22) |
| TypeScript parser | A child process of the daemon, over pipes | No sockets, no PID files, not shared between projects. The Rust binary and the JVM parser are removed (D-37) |
| Edit hook | About 40 lines. Tells the daemon one file changed and prints the reply | No fallback indexing, no writing of state, no daemon start (D-23) |
| Dashboard, `streamrag tui` | A client that polls with a cursor | Summary code moves to the daemon side; one renderer (D-40) |

**State.**

| State | Owner | Where |
|---|---|---|
| Graph, per-file hash and tier, revision, journal | Daemon | Memory; saved to `graph_<id>.json` at most 60 s behind |
| Project id | `streamrag/paths.py` | `sha256(realpath(project))[:12]` |
| Private environments | Launcher | `<state>/venvs/<fingerprint>/` |
| `base_revision`, `seen_revision` | Proxy | Process memory, outside the agent's context |

**Contracts.**

- **Wire protocol 1.** One JSON line each way per connection. Replies are `{ok: true, result, notices, revision}` or
  `{ok: false, error: {code, message}}`. Commands: `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`.
- **Ping** carries `version`, `protocol`, `code_root`, `state` (`loading`, `indexing`, `ready`, `degraded`), counts,
  progress, `skipped_by_cap`, `too_broad`, `parsers`, `failed_files`, `last_save_error`.
- **Bridge surface.** `reconcile(path, text) -> ChangeSet`, `remove(path) -> ChangeSet`, `bulk()`, `is_current`,
  `tracked_files`, `affected_files`, `revision`, `export_state`, `from_state`.
- **Extraction.** Every extractor returns `ExtractionResult(status, entities, reason, tier)`.
- **Links.** Every link stores `via`; confidence is derived from it.
- **What reaches the agent unasked.** Two channels: the edit hook's note in Claude Code (D-23) and a notice on tool
  answers in every agent (D-26). Nothing is added at compaction (D-25).

## Decisions

Each record has the same eight fields. "Affects" uses the module ids of this guide.

### Launch and project identity

#### D-01 One entry point

- **Question.** Which way of starting StreamRAG is real, and how does the plugin find it?
- **Decision.** `bin/streamrag` is the only entry point. `.mcp.json` becomes `"command": "${CLAUDE_PLUGIN_ROOT}/bin/streamrag", "args": ["mcp"]` with no `:-.` default; it is a plugin file only. `streamrag setup` registers the absolute path of `bin/streamrag` for Codex and Antigravity. `mcp_server.main`, its `__main__` block and `[project.scripts]` are deleted. `pyproject.toml` stays for `pip install -e` by contributors, and SETUP.md states that a wheel install is unsupported. Contributors register with `bin/streamrag setup` like users.
- **Why.** The `:-.` default makes the server fail to start from a subfolder. Four start paths have four behaviours, and the pip script registers paths that do not exist in a wheel.
- **Rejected.** A self-contained wheel: parsers and hooks are addressed by repository paths and are not packaged. Keeping the default and documenting "start at the root": a documented failure is still a missing server. A second MCP declaration in `plugin.json`: two declarations to keep equal.
- **Affects.** launch-cli, mcp-server, hooks-context.
- **Evidence.** `.mcp.json:6`; `pyproject.toml:26-27,46-48`; `streamrag/cli.py:15-16`; `streamrag/mcp_server.py:306-330`.
- **From the paper.** Nothing.
- **Done when.** A test parses `.mcp.json`, asserts it contains no `:-` and that the command exists under the repository root and is executable. `grep -n "__main__\|def main" streamrag/mcp_server.py` and `grep -n "project.scripts" pyproject.toml` are empty. The end-to-end test starts `bin/streamrag mcp` from a subfolder and lists 15 tools.

#### D-02 One project resolver and one owner of paths

- **Question.** What identifies a project, who computes it, and where does state live?
- **Decision.** A new standard-library-only module `streamrag/paths.py` owns `resolve_project(explicit=None)`: the explicit path, else `CLAUDE_PROJECT_DIR`, else the nearest ancestor of the working directory that contains `.git` (found by walking up, with no subprocess), else the working directory; the result goes through `os.path.realpath`. The project id is `sha256(realpath)[:12]`. The same module owns the state directory (`~/.claude/streamrag`, override `STREAMRAG_STATE_DIR`) and the names of the socket, lock, log, state file and environments. The CLI, proxy, hook, dashboard, daemon and storage import it; nothing else computes a hash or a path. `scripts/launch.py` keeps one literal copy of the state-directory rule because it runs before the package is importable; a test holds the two equal. The state file stores `project_path` and loading rejects a mismatch. Files named with the old hash are orphaned once and removed by `streamrag stop --all`. SETUP.md lists every environment variable the code reads; `STREAMRAG_PROACTIVE` and `STREAMRAG_CONTEXT_BUDGET` are deleted with their code.
- **Why.** The id is the absolute path of whatever directory the caller had, computed in four places, and three callers use three rules. A subfolder or symlink start gives one project two daemons and two indexes, and the hook then talks to a different daemon than the proxy.
- **Rejected.** Working directory as today: splits a project. An explicit path at registration: Codex and Antigravity are registered once per machine. `git rev-parse --show-toplevel`: a subprocess in every hook run, and a failure when git is missing. Moving state to `~/.local/state`: a migration with no gain for the user in 3.x.
- **Affects.** launch-cli, mcp-server, daemon, storage, hooks-context, dashboard.
- **Evidence.** `streamrag/daemon.py:191,392`; `streamrag/storage/memory.py:193`; `streamrag/mcp_server.py:56-66`; `streamrag/cli.py:20-28`; `streamrag/parsers/manager.py:53`; `scripts/launch.py:20`.
- **From the paper.** Nothing.
- **Done when.** A test calls `resolve_project` from `repo/`, `repo/sub` and a symlink to `repo`, and from a hook payload, and gets one id. `grep -rn "sha256\|\.claude/streamrag" streamrag hooks scripts` matches only `paths.py`, `models.node_id` and the guarded literal in `launch.py`. A test greps the source for `STREAMRAG_[A-Z_]+` and finds each name in SETUP.md.

#### D-03 Locked dependencies and one environment per fingerprint

- **Question.** Who owns the dependency list, and how is the private environment built and replaced?
- **Decision.** `pyproject.toml` is the source. `mcp`, `rich`, `psutil`, `msgpack`, `tree-sitter` and the grammars for TypeScript, JavaScript, Rust, C, C++ and Java are base dependencies; the `ast` and `parsers` extras are merged into base and the `embeddings` extra is deleted. A committed, hashed `requirements.lock` generated from it is what the launcher installs. The fingerprint is `sha256(lock bytes + Python major.minor)`. Environments live in `<state>/venvs/<fingerprint>/`. One is built under the existing file lock in a temporary directory and renamed into place; an existing one is never cleared. A marker file written last, after importing every top-level package in the lock, means "ready". The daemon starter uses the interpreter the launcher ran with, not a fixed path. `streamrag setup` builds the environment in the foreground and exits non-zero on failure. When `streamrag mcp` finds no ready environment it waits for the build, writes progress to stderr, and exits non-zero with "run streamrag doctor" when the build fails. `streamrag doctor` removes environments that no live daemon's interpreter path points into.
- **Why.** The launcher clears the one shared environment in place while daemons run from it. The two dependency lists disagree and nothing is pinned, so first runs differ between machines and days.
- **Rejected.** `launch.py` as the source with a mirror test: two lists remain. One environment rebuilt in place: the verified failure. A stand-in MCP server that says "installing": the `mcp` library is not installed yet, so it needs a second, hand-written MCP implementation. Dependencies kept in the repository: compiled wheels per platform.
- **Affects.** launch-cli, quality.
- **Evidence.** `scripts/launch.py:23-31,40-53,70,73`; `pyproject.toml:24,34-36`; `streamrag/daemon_client.py:53-56`; `.gitignore:42`.
- **From the paper.** Nothing.
- **Done when.** A test regenerates the lock from `pyproject.toml` and fails on a difference. A test runs the build with two lock files in a temporary home and finds two directories, the first unchanged byte for byte. A test kills a build midway and asserts no directory without the marker is executed. `grep -n -- "--clear" scripts/launch.py` is empty.

#### D-04 Install, update and removal

- **Question.** What does `install.sh` install, and how are stop, update and removal done?
- **Decision.** `install.sh` checks out the latest `v*` release tag (override `STREAMRAG_REF`), runs `streamrag stop --all`, then `streamrag setup`, and exits non-zero when the environment build or a registration fails; `|| true` is removed. Running `install.sh` again is the update. `setup` is add-or-replace, registers every agent against the one clone, and verifies by listing each agent's servers, printing one line per agent. The CLI gains three commands: `stop [--all]` (sends `shutdown`), `uninstall` (removes registrations, stops daemons, deletes the state directory and the `~/.local/bin/streamrag` link, and prints what it left behind) and `reindex` (stops the daemon, deletes the state file, starts the daemon). There is no `restart` and no `update` command. The release process creates the first `v3.x.y` tag.
- **Why.** Setup errors are swallowed, users run the default branch head, and removal leaves a link and running daemons. Three commands cover every case the reports raised.
- **Rejected.** Tracking `main`: users run unreleased code. PyPI or `uvx`: the package is not self-contained (D-01). Separate `restart` and `update` commands: `stop` plus the next client, and `install.sh`, already do both.
- **Affects.** launch-cli.
- **Evidence.** `install.sh:14-23`; `README.md:163-164`; `git tag` prints nothing; `streamrag/daemon.py:1738` (`shutdown` exists, no sender in `cli.py`).
- **From the paper.** Nothing.
- **Done when.** CI runs `install.sh` in a temporary home with fake `claude`, `codex` and `agy` on PATH and gets exit 0 and three registrations; with a failing installer it gets a non-zero exit. Running `setup` twice gives identical listings. After `streamrag uninstall` the temporary home holds no socket, link or state directory.

#### D-05 Status, doctor, payload and platforms

- **Question.** What do `status` and `doctor` say while the index is being built, what does `doctor` check, what is shipped, and where is it supported?
- **Decision.** `status` and `doctor` read `state` from ping and print one of: not running (only when starting the daemon fails, with the log tail), `indexing n of m` (polling once per second with no failure deadline; Ctrl-C exits), or the summary. The summary stays withheld while indexing. `status --json` returns at once with `{schema: 1, state, indexed, total, summary}` where `summary` is null until `ready`. `doctor [--json]` checks what `setup` claims to have done, one fix per failing line: Python version, a ready environment for the current fingerprint, lock equals `pyproject.toml`, each agent on PATH lists the server, the hook is registered, daemon version and protocol equal the code, the state directory is writable, Node is present and the TypeScript parser answers `hello`, each tree-sitter grammar parses one fixture. Exit 1 on a failed required check. The plugin payload stays the whole repository (`source: "./"`). Supported platforms are macOS, Linux and WSL; `launch.py` exits with one clear message elsewhere.
- **Why.** A slow first index is reported as a dead daemon after 120 s, and `doctor` only checks that binaries exist. The project rule is that the plugin runs straight from the repository with no second copy.
- **Rejected.** Waiting 120 s then reporting failure: the false message. A partial summary during indexing: partial hubs and cycles read as facts. A shipped subset without `paper/`, `tests/` and `benchmarks/`: a second layout to keep in step, which the project rule forbids. Claiming Windows: `fcntl` and `venv/bin/python` are POSIX only.
- **Affects.** launch-cli, dashboard, daemon.
- **Evidence.** `streamrag/cli.py:54-68,131-141`; `streamrag/daemon.py:753`; `.claude-plugin/marketplace.json:13`; `CLAUDE.md` ("there is no second copy").
- **From the paper.** Nothing.
- **Done when.** With a fake daemon in state `indexing` (3 of 10), `status` prints `indexing 3 of 10` and `status --json` returns within 1 s with `state == "indexing"` and a null summary. The not-running message appears only when the start fails. `HOME=$(mktemp -d) bin/streamrag doctor --json` in CI parses as one object per check.

### Protocol and the proxy

#### D-06 Wire protocol 1, one client module, one version rule

- **Question.** What is the contract between clients and the daemon, who owns the client code, and what happens when versions differ?
- **Decision.** A new standard-library-only module `streamrag/ipc.py`, built on `paths.py`, owns framing, timeouts and a typed outcome: `Ok`, `DaemonError(code, message)`, `Unreachable`, `Timeout`. It replaces `daemon_client.py` and the copy in `mcp_server.py`. One newline-ended JSON request and one reply per connection stay; the client refuses a reply over 16 MiB. Requests carry `protocol: 1`. Replies are `{ok: true, result, notices, revision}` or `{ok: false, error: {code, message}}` with codes `bad_request`, `unknown_command`, `unknown_tool`, `tool_error`, `timeout`, `not_indexed`, `version_mismatch`. Ping returns the fields listed under Target architecture. The version rule, applied by `ipc.ensure_daemon` for every client: equal versions, use the daemon; client newer, send `shutdown`, wait for the instance lock, start its own daemon once, and report `version_mismatch` when they still differ; client older with equal protocol, use the daemon and the reply carries a `version_skew` notice; client older with a different protocol, report `version_mismatch` with "update StreamRAG" and send no shutdown. The dashboard and `status` print an error reply as it is, and show `too_broad` and `skipped_by_cap` as header warnings.
- **Why.** Ping has no version while a daemon outlives sessions by an hour, every failure is `None` to the caller, and an error reply leaves the dashboard on "connecting". Only a newer client restarts, so two installs cannot stop each other in turn.
- **Rejected.** A persistent connection with request ids: more state for no stated need. A warning only: an old daemon without a tool becomes a wrong answer path. Restart on every difference: two installs restart each other without end.
- **Affects.** daemon, mcp-server, launch-cli, dashboard, hooks-context.
- **Evidence.** `streamrag/daemon.py:711-722,1752-1783`; `streamrag/daemon_client.py:107-150`; `streamrag/mcp_server.py:53-117,163`; `streamrag/tui/app.py:93-95`.
- **From the paper.** Nothing.
- **Done when.** Fake-socket tests cover each outcome and each error code, and an oversize reply. A fake daemon with an older version receives exactly one shutdown and one start. A fake daemon with a newer protocol produces `version_mismatch` and receives no shutdown. `grep -n "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` is empty.

#### D-07 The proxy never answers by itself

- **Question.** Is a tool ever run outside the daemon, and what does the proxy do on each failure?
- **Decision.** Never. The proxy holds no graph, loads no file and re-runs nothing. `_ensure_graph_loaded`, `_get_bridge`, `_get_state_path`, the snapshot cache, `_last_ping`, `_session_changes`, the local branch of `_StatusAwareApp` and the daemon command `get_graph_snapshot` are deleted. No client reads the state file. Per outcome: `Unreachable`, start the daemon once inside the call's deadline, retry once, then an MCP error "StreamRAG daemon is not running; run `streamrag doctor`" with the log path. `DaemonError`, an MCP `isError` result with the daemon's code and message. `Timeout`, an MCP `isError` result that names the deadline and the last known state; the call is not sent again. `unknown_tool`, apply the version rule of D-06, then report. `STREAMRAG_DISABLE_DAEMON` makes every tool return the not-running error; tests use a fake socket or the `real_daemon` fixture.
- **Why.** Today a daemon error, a timeout and a missing daemon all become a silent local run, on a file of any age or on an empty graph. An honest error is safer than "no callers" from an empty graph, and the daemon restarts on the next call anyway.
- **Rejected.** A saved-graph fallback with an age notice, which three module reports recommended: it keeps a second place where tools run and a second reader of the state file, and gives an answer whose completeness nobody can state; it helps only when the daemon cannot start, where `doctor` is the right next step. The snapshot path: it ships the whole graph over the socket. Fallback only for an unreachable socket: the same path is taken when the daemon is busy.
- **Affects.** mcp-server, mcp-tools, daemon, storage.
- **Evidence.** `streamrag/mcp_server.py:108-115,163,179-221,260-262`; `streamrag/daemon.py:780-784,1777-1783`; `streamrag/mcp_tools/host.py:3-4`.
- **From the paper.** Nothing.
- **Done when.** `grep -rn "load_project_state\|deserialize_graph\|DeltaGraphBridge" streamrag/mcp_server.py` and `grep -rn "get_graph_snapshot" streamrag` are empty. Fake-socket tests for socket missing, refused, `{ok:false}`, no reply before the deadline and unknown tool assert `isError`, the documented text, and that no second request was sent and no tool function ran in the proxy.

#### D-08 The daemon owns every notice

- **Question.** Who writes the notices that say an answer is incomplete, and where do they appear?
- **Decision.** The daemon. A reply carries `notices: [{code, message}]` with codes `indexing`, `catch_up_pending`, `file_cap`, `too_broad`, `failed_files`, `relink_pending`, `fallback_parser`, `truncated`, `version_skew`, `degraded`, `broken_callers`, `journal_truncated`. The proxy renders them first, one line each, above the result, and adds none of its own. A project with no indexed file answers with error `not_indexed`, never with "not found".
- **Why.** Notices come from two processes in two positions today, and a failed ping erases them. A notice placed first survives when a client cuts a long answer.
- **Rejected.** Notices split between two processes: no single place to test. The proxy deriving notices from ping: it races with the call it describes. Notices last: a cut answer loses them.
- **Affects.** daemon, mcp-server, mcp-tools.
- **Evidence.** `streamrag/daemon.py:1796-1800`; `streamrag/mcp_server.py:165-177,263-264`.
- **From the paper.** Nothing.
- **Done when.** A daemon test forces each condition and finds the matching code. A proxy test finds the notices on the first lines. `grep -rn "status_notice\|_last_ping" streamrag` is empty.

#### D-09 One deadline per tool call

- **Question.** What is the time budget of one tool call, and what happens when it runs out?
- **Decision.** One deadline per call: 60 s, the existing value of `TOOL_TIMEOUT_SECONDS`, override `STREAMRAG_TOOL_TIMEOUT`. The proxy computes it once and sends `deadline_ms`. Daemon start, the catch-up with disk (at most 10 s, the existing value, and never more than what remains) and execution all draw from it. The proxy does not wait for indexing: a tool answers from the partial graph with the `indexing` notice. Tools check the deadline at the boundaries of their traversal loops and stop; the daemon then replies `timeout` with state and progress. The proxy's socket timeout is the deadline plus 1 s. No stage has its own timeout and the proxy contains no sleep.
- **Why.** Today the stages stack to 15 + 5 + 5 + 20 + 10 + 60 s with no overall bound, and expiry leads to a second run.
- **Rejected.** Independent timeouts per stage: an unbounded sum. Waiting for the index: the measured first index is 18 s on 1,002 files (`README.md:119`), and the notice already marks a partial answer. A new 30 s value: it has no more evidence than the existing 60 s.
- **Affects.** mcp-server, daemon, mcp-tools.
- **Evidence.** `streamrag/mcp_server.py:30-33,149-152,162`; `streamrag/daemon_client.py:30`; `streamrag/daemon.py:116`.
- **From the paper.** Nothing.
- **Done when.** With the deadline set to 2 s and a fake daemon that sleeps 5 s, the proxy returns a timeout error in under 3.5 s and sends no second request. A daemon test with a looping tool ends within one check after the deadline. `grep -n "time.sleep" streamrag/mcp_server.py` is empty.

#### D-10 What runs on the daemon's event loop

- **Question.** What is allowed to block the event loop, and where is the dashboard summary computed?
- **Decision.** The event loop stays the single reader and writer of the graph: applying a change, running a tool and building the summary run on it, so no lock exists. What blocks for other reasons leaves the loop: file listing, file reading and hashing, extraction (parsing), state-file writes and starting the parser child run in a worker pool and never touch the graph. Tools start no subprocess and walk no directory tree (D-12, D-14). The summary is built on the loop, cached by revision, and rebuilt at most once per 5 s (design constant); the previous summary with its revision is served meanwhile. It reuses the cycle and unused-code results memoised by revision (D-35). A client whose connection is accepted but not answered by its deadline reports `timeout` with "daemon busy", never "not running".
- **Why.** Saves, parser start and subprocess searches block the loop today, so another agent's ping times out and becomes a silent local run. Measured answers take about 10 ms (`README.md:120`) and the summary took 27 ms at 2,080 nodes (dashboard notes), so graph work is not what blocks.
- **Rejected.** A dedicated graph thread with queued jobs: every graph access becomes a queued job and needs a thread check. Tools in worker threads behind a read/write lock: a locking duty on every graph method. Ping answered from a second thread: a second reader of changing state. Counters kept up to date step by step: no measurement asks for it.
- **Affects.** daemon, mcp-tools, dashboard, storage.
- **Evidence.** `streamrag/daemon.py:535,675,757,1780,1797`; `streamrag/mcp_tools/subprocess_search.py:104-230`; `streamrag/mcp_tools/native.py:346`.
- **From the paper.** Nothing.
- **Done when.** `grep -rn "subprocess\|os.walk" streamrag/mcp_tools` is empty. A test with a state write stubbed to sleep 3 s gets a ping answer in under 200 ms (target). Two dashboard requests 1 s apart after two revision bumps call the summary builder once. `benchmarks/results/scale.json` contains `summary_ms` for the 1,002-file project (target: under 100 ms).

### Tools

#### D-11 One tool table and one host contract

- **Question.** Where does the tool list live, and what is the contract between a tool and its host?
- **Decision.** One table `streamrag/mcp_tools/table.py`: `TOOLS = [(name, function, description)]`, 15 entries. The proxy registers each entry with FastMCP as a forwarding stub (the function signature supplies the schema). The daemon's `ToolHost` dispatches by the table key. Names are table keys, never `fn.__name__`. Tool functions take a `ToolContext` Protocol with public members only: `project_path`, `graph`, `bridge`, `journal`, `base_revision`, `deadline`, `overview()`. It is implemented once, in `host.py`. Tools use only public graph methods and raise typed errors from `mcp_tools/errors.py` (`NotFound`, `Ambiguous`, `BadArguments`, `ToolTimeout`); the host turns an exception into `{ok: false, error}`. The six `register()` closures, the private names `_ensure_graph_loaded` and `_query_daemon`, and every "Error in X" string are deleted. `tool_search` is deleted with content search (D-12).
- **Why.** The list is six hand-ordered imports run in two processes, with two unrelated classes implementing an unwritten interface. One table makes drift impossible and gives the docs a correct count.
- **Rejected.** Duck typing as today: the two hosts already differ. One ABC over two implementations: D-07 leaves one. Registration only in the daemon with schemas fetched at run time: the proxy must list tools before a daemon exists. Errors as strings: a client cannot tell a failure from an answer.
- **Affects.** mcp-tools, mcp-server, daemon.
- **Evidence.** `streamrag/mcp_tools/__init__.py:20-65`; `streamrag/mcp_tools/host.py:18,23-43`; `streamrag/mcp_server.py:36,260`; `streamrag/mcp_tools/tracking.py:32-36`; `streamrag/mcp_tools/navigation.py:475-478`.
- **From the paper.** Nothing.
- **Done when.** A test asserts the proxy's tool names equal `ToolHost`'s and equal `[t[0] for t in TOOLS]`, and `len(TOOLS) == 15`. `grep -rn "_ensure_graph_loaded\|_query_daemon\|Error in \|graph\._\|bridge\._" streamrag/mcp_tools` is empty. An unknown tool through a fake daemon returns `isError`.

#### D-12 Fifteen tools; the old query stack and content search are removed

- **Question.** What is the tool surface, does `ask_graph` stay, and is the old query stack finished or removed?
- **Decision.** Fifteen tools: `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`, `analyze_impact`, `find_path`, `find_dead_code`, `find_cycles`, `get_file_structure`, `get_exports`, `get_architecture`, `scope_task`, `session_changes`, `visualize_deps`. `ask_graph` is removed; `commands/streamrag-ask.md` is rewritten to name the tools. Content search is removed: `subprocess_search.py`, `tool_search` and the ripgrep fallback. The old query stack is removed with its tests: `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py`, `streamrag/smart_query.py`, `streamrag/formatting.py`, `streamrag/classify.py`, `streamrag/errors.py`, `streamrag/mcp_tools/smart.py` and `streamrag/agent/`. The MCP tools and `streamrag status --json` are the only query paths. Tool descriptions follow D-13.
- **Why.** `ask_graph` sends real questions to the wrong tool ("how does the daemon lifecycle work" goes to cycles) and its fallback is ripgrep, which the agent already has. Nothing shipped calls the old stack, and it answers the same questions with different output. Search patterns reach `rg` without `-e` or `--`, which lets a pattern act as an option; that path goes away with the feature.
- **Rejected.** `ask_graph` kept for anchored phrases that route to `scope_task`: a router in front of tools the model can already choose, kept alive by one slash-command prompt. `query_graph.py` as a supported CLI: a second implementation of the tools. A new `streamrag ask` CLI: no reported need. Content search with `-e --` fixes: it repeats the agent's own grep.
- **Affects.** mcp-tools, launch-cli, mcp-server.
- **Evidence.** `streamrag/smart_query.py:66,161`; `streamrag/mcp_tools/smart.py:141-148,221-223`; `streamrag/mcp_tools/subprocess_search.py:132,163,221`; `streamrag/smart_query.py:135-148` (imports the script back); `tests/test_errors.py:3` (only importer of `errors.py`).
- **From the paper.** Nothing.
- **Done when.** `ls` fails for every removed path. `grep -rn "ask_graph\|query_graph\|execute_query" streamrag hooks commands skills agents` is empty. `len(TOOLS) == 15`.

#### D-13 What the prompts tell the model

- **Question.** What do the server instructions, tool descriptions, skill, commands, agent prompt and manifests say?
- **Decision.** One positioning everywhere: StreamRAG is a live map for questions about the whole project (what breaks when X changes, what depends on a file, cycles, unused code, paths between symbols, which files a task touches, what changed since the session began); grep is right for finding one name. The server instructions are one fixed string with a single when-to-call sentence for those questions. Instructions and descriptions contain nothing live: no counts, timestamps, versions or project paths. Live data appears only in tool results. "instead of grep", "Use instead of Grep", "RECOMMENDED" and "answered in milliseconds" are removed from `mcp_server.py`, the tool descriptions, `plugin.json`, `marketplace.json` and `SKILL.md`. The tool table in `SKILL.md` is generated from `mcp_tools/table.py` by `streamrag doctor --write-docs` and checked by a test. Skill and agent names become kebab-case. The version string in `SKILL.md` is removed. The wording of the when-to-call sentence changes only together with an agent-benchmark run that reports tool-use rate per model (D-41).
- **Why.** The prompts claim what the project's own benchmark refutes, and `SKILL.md` lists 15 of the 16 tools registered today.
- **Rejected.** Keeping "use instead of grep": the measurement contradicts it. Dropping the skill and agent prompt: the skill is the one trigger that needs no typed command. Index size or freshness in the instructions: the start of the prompt would change on every start.
- **Affects.** launch-cli, mcp-server, mcp-tools, quality.
- **Evidence.** `streamrag/mcp_server.py:289-293`; `skills/streamrag-context/SKILL.md:2,4,10`; `.claude-plugin/plugin.json:4`; `README.md:103-113`.
- **From the paper.** Three findings, used by analogy. A capable model can ignore an API it is offered: the context API was used in 4% of tasks by one model and in 42 to 53% by the others under the same instructions (Section 5, Figure 5). One timing sentence moved behaviour a lot and differently per model, and overshot for some (Section 6). An edit early in the prompt invalidates the cache for everything after it (Section 7).
- **Done when.** `grep -rniE "instead of grep|RECOMMENDED|in milliseconds" streamrag skills commands agents .claude-plugin` is empty. A test asserts the tool names in `SKILL.md` equal the table keys. A test asserts the instructions and every description contain no run of three or more digits and no project path.

#### D-14 Structure, exports and architecture come from the graph

- **Question.** Which source do `get_file_structure`, `get_exports` and `get_architecture` read?
- **Decision.** The graph. `mcp_tools/native.py` is deleted. File structure and exports come from the file's nodes (for Python, `__all__` when present). Signature lines are read from disk at node line ranges through `snippets.read_snippet`, which checks the file's hash against the indexed hash and leaves the line out with a notice when they differ. `get_architecture` is built from the daemon's cached summary (D-40). A file on disk that is not in the graph answers "not indexed" with the reason: unsupported, over 1 MB, over the cap, or never parsed.
- **Why.** The three tools always take the regex path for files on disk. It lists only classes, interfaces and enums for Java and nothing for C and C++, ignores `__all__`, and walks the whole tree on each call, while the graph already holds parsed nodes.
- **Rejected.** Keeping the regex path and deleting the graph formatters: a third and weakest extractor inside the tool layer. Merging both outputs: two sources that disagree in one answer.
- **Affects.** mcp-tools, daemon.
- **Evidence.** `streamrag/mcp_tools/overview.py:255-278,313-320,358-360`; `streamrag/mcp_tools/native.py:104-120,224-235,346`.
- **From the paper.** Nothing.
- **Done when.** `ls streamrag/mcp_tools/native.py` fails. A Java file with two methods and a C file with one function appear in `get_file_structure`. A file edited on disk without ingestion gives no snippet and a notice.

#### D-15 One resolver for symbols and files

- **Question.** How are symbol and file arguments resolved, and what happens when several match?
- **Decision.** One module `mcp_tools/resolve.py` used by every tool. Symbols: exact name, then dotted suffix; there is no implicit regex step (`find_symbol` takes an explicit `pattern` argument of at most 200 characters, and a bad pattern is `bad_request`). Files: absolute and `./` forms are converted to project-relative POSIX after `realpath`; containment is checked with `os.path.commonpath` and a path outside the project is `bad_request`; then exact key, then suffix. Listing tools (`find_symbol`, `get_callers`, `get_callees`) act on all matches, grouped by definition with file and line. Single-target tools (`analyze_impact`, `find_path`, `visualize_deps`, `get_file_structure`) return "ambiguous: N candidates" with file and line and act on nothing. Type filters accept raw and abbreviated names. Candidate order is fixed (D-34).
- **Why.** Single-target tools take the first element of a set, which differs per run; file matches pick the shortest silently; absolute paths never match; and containment by `startswith` accepts `/tmp/proj-secret` for `/tmp/proj`.
- **Rejected.** First or shortest match wins: a silently wrong target for an impact answer. Always requiring a qualified name: unusable for listing tools.
- **Affects.** mcp-tools, graph-model.
- **Evidence.** `streamrag/mcp_tools/analysis.py:127`; `streamrag/mcp_tools/visualization.py:396`; `streamrag/mcp_tools/navigation.py:69-77,104-120`; `streamrag/mcp_tools/overview.py:258,316`.
- **From the paper.** Nothing.
- **Done when.** Two functions named `run` in two files: `analyze_impact("run")` returns "ambiguous: 2 candidates" and `get_callers("run")` shows two groups. `/abs/project/a.py`, `./a.py` and `a.py` resolve to one file. `/tmp/proj-secret/x.py` for project `/tmp/proj` is `bad_request`. One call in three fresh processes returns identical text.

#### D-16 One output budget

- **Question.** How are answers cut, and what does a link line show?
- **Decision.** One module `mcp_tools/budget.py`. Every list is counted before it is cut and prints "showing N of M". `ITEM_LIMIT = 30` (existing value) with a `limit` argument on listing tools. `RESULT_CHAR_LIMIT = 12,000` (design constant) enforced once, in the host, with a `truncated` notice. `get_callers` and `get_callees` group by link kind (`calls`, `imports`, `inherits`, `uses_type`, `decorated_by`) and print each link's `via` when it is not `import`; links with low confidence are shown and marked. Every item carries file and line. Diagrams key nodes by node id, escape labels, enforce the node cap inside the loop and print "cut at N nodes". Depth and limit constants live in this module.
- **Why.** Caps cut before counting, so the printed total is the cap; one diagram id serves both `a/b.py` and `a_b.py`; an `inherits` link prints as a caller; and confidence is never shown, although the kind of a link and how it was made are what grep cannot give.
- **Rejected.** Hard-coded caps per tool: totals are lost. No caps: an answer of any size lands in the agent's context. A filter argument that hides low links: one more argument for one via value (D-33).
- **Affects.** mcp-tools, name-resolution.
- **Evidence.** `streamrag/mcp_tools/analysis.py:239-241,256-257`; `streamrag/mcp_tools/formatting.py:86-99,365-368,461-464`; `streamrag/mcp_tools/visualization.py:68-69,139-140`.
- **From the paper.** By analogy with archive and retrieval by tag (Section 2): an answer stays small and carries stable handles (file and line, node name) so detail is fetched again on request. The paper gives no size number, so 30 and 12,000 are design constants.
- **Done when.** 80 unused symbols print "showing 30 of 80". A hub with 200 neighbours gives a diagram with exactly the cap and a "cut at" line. An `inherits` link appears under `inherits`. No rendered answer on the fixture exceeds the character limit.

#### D-17 How `scope_task` ranks files

- **Question.** How does `scope_task` rank files, and does it use embeddings?
- **Decision.** Keywords only. Each file's score is its best entity score plus a damped sum of the rest, with one boost per neighbouring file. Embeddings are not used; the package is deleted (D-22).
- **Why.** Summing over all entities favours large files, and the neighbour boost is applied per link, against its stated intent. No install has embeddings.
- **Rejected.** The current sum with per-link boosts: the bug. Embeddings as a rerank step when the extra is installed: the launcher never installs it and the daemon code around it is wrong for live use.
- **Affects.** mcp-tools.
- **Evidence.** `streamrag/mcp_tools/overview.py:435-477`; `scripts/launch.py:23-31`.
- **From the paper.** Nothing.
- **Done when.** A test with one large file with many weak matches and one small file with one exact match ranks the small file first.

### Daemon

#### D-18 One ingestion path, one revision, one journal

- **Question.** Which change source is authoritative, what is the graph's version, who records what changed, and what does "session" mean?
- **Decision.** Disk is authoritative. One function `ingest(rel_path)` in `daemon/ingest.py` is the only way a file enters or leaves the graph. The first index, the watcher, the catch-up before a question and the hook's `notify_change` all call it with the same rules: inside the project, a supported extension, not ignored by git, at most 1 MB, under the cap. It reads and hashes the file off the loop, calls `bridge.reconcile` or `bridge.remove`, and on success bumps the revision and appends to the journal. The bridge owns the one revision: +1 per applied change set (an edit, a file removal, one per index batch); it is saved with the graph. The journal is a ring of 500 entries (design constant) `{revision, time, file, added, changed, removed, breaking, warnings}`, saved with the graph. `session_changes` returns journal entries after a revision, merged per file with added, changed and removed entities; the default is the revision the proxy saw at its first successful ping (`base_revision`), so "session" means the agent's session. When that revision is older than the oldest entry, the answer carries a `journal_truncated` notice. The dashboard feed keeps its in-memory ring of 100 events (existing value) fed by tool calls and by each journal append. Deleted: `_process_file_change`, `_apply_content`, `_cleanup_deleted_files`, `_session_changes`, `daemon._graph_revision`, `VersionedGraph`, and all hook-path debouncing (tier classifier, buffer, flush loop, `debouncer.py`).
- **Why.** Three paths apply different rules: the hook path has no size limit, no ignore check and no containment check. Notes and session changes exist only on the hook path, so Codex and Antigravity always see none, and a small edit is debounced and loses its note. Two counters disagree and the saved one skips deletions.
- **Rejected.** The hook as the authority: two of three agents have no hook. Three paths with documented differences: the differences are the bugs. A journal held only in memory: an idle exit after an hour would erase what the agent did earlier in its session. Change lists in each proxy: the proxy sees no edits. Removing `session_changes` in favour of `git diff`: it has no entity view, no broken-caller view and no "since I started" anchor. Debouncing with a flush: hook edits are whole saves, and the debounce is what drops the note.
- **Affects.** daemon, update-pipeline, v2-engine, hooks-context, mcp-tools, dashboard, storage.
- **Evidence.** `streamrag/daemon.py:533-547,831-832,855,867-888,915-928`; `streamrag/daemon.py:258,293,715`; `streamrag/daemon.py:260` (ring of 100); `streamrag/mcp_tools/tracking.py:27,32-36`.
- **From the paper.** By analogy with archive and retrieval by tag (Section 2): the journal is the archive of what changed and the revision is the tag the proxy keeps outside the context.
- **Done when.** One edit delivered by watcher, catch-up and hook in every order gives one journal entry. An edit applied by the watcher appears in `session_changes` for a client with no hook. A file removal bumps the revision. Revision and journal survive a daemon restart. 600 edits leave 500 entries and a query from revision 0 carries `journal_truncated`. A hook request for `../outside.py`, an ignored file or a 2 MB file changes nothing. `grep -rn "_apply_content\|_process_file_change\|_graph_revision\|_session_changes\|DebounceTier" streamrag` is empty.

#### D-19 The file cap is a hard limit and listings are numbered

- **Question.** Is `STREAMRAG_MAX_FILES` a hard limit, and how are file listings kept consistent?
- **Decision.** Hard limit. The cap is applied inside the one discovery function over a sorted path list, so the index, the watcher and the catch-up see the same set and `skipped_by_cap` in ping is exact. Each listing gets a sequence number when it starts; a listing older than the last one applied is dropped, and removals come only from the newest listing. When `git ls-files` fails or times out, the daemon keeps the previous listing, sets state `degraded` with reason `listing_failed` and retries. `os.walk` is used only when the project is not a git repository, decided once at start.
- **Why.** The cap is applied only in the first index: with a cap of 3 and 6 files, 3 were tracked after the index and 6 after one catch-up, while ping still said 3 were skipped. A listing taken earlier and applied later deleted a newly indexed file. A git error silently changes the file set.
- **Rejected.** A cap on the first index only: the notice becomes false and each tool call spends up to 10 s adding files. Unnumbered listings: the verified race stays.
- **Affects.** daemon.
- **Evidence.** `streamrag/daemon.py:478-483,1605,1619-1622,1633,1661-1666,145-151`; daemon notes (in-process probes with cap 3).
- **From the paper.** Nothing.
- **Done when.** With cap 3 and 6 files, 3 are tracked after the index, after one catch-up, after one watcher pass and after a restart, and `skipped_by_cap` is 3 each time. Applying listing 1 after listing 2 changes nothing. A failing fake git gives state `degraded` and an unchanged file set.

#### D-20 A daemon state machine and a retried index

- **Question.** What happens when the first index fails or is still running, and is a request ever allowed to index?
- **Decision.** Ping carries `state`: `loading` (reading saved state), `indexing` (with `indexed` and `total`), `ready`, or `degraded` with a list of reasons from `index_failed`, `listing_failed`, `save_failing`, `parser_off`. A failed index is retried in the background after 5 s, 30 s and 120 s (design constants) and then stays `degraded`; every answer meanwhile carries a `degraded` notice. No request handler ever indexes: `_maybe_auto_init` leaves the handlers. A tool call before the first index completes answers from what exists with the `indexing` notice, or with `not_indexed` when nothing exists.
- **Why.** A failed first index is only logged; the daemon then reports `indexing: false` over a partial graph and the next hook request runs the whole index inside a request.
- **Rejected.** Staying partial and silent: incomplete answers with no notice. Exiting so the next client restarts it: a loop on a failure that repeats.
- **Affects.** daemon.
- **Evidence.** `streamrag/daemon.py:433-442,505-506,564-565,767,821`.
- **From the paper.** Nothing.
- **Done when.** A first index made to raise once gives state `degraded` with `index_failed`, a notice on a tool reply, then `ready` after the retry. A patched index function that fails when called from a request handler is never triggered by the suite.

#### D-21 The daemon becomes a small package

- **Question.** How is `daemon.py` organised after the deletions?
- **Decision.** `streamrag/daemon.py` becomes the package `streamrag/daemon/` with four files: `server.py` (instance lock, socket, the table of five commands, idle exit, state machine), `ingest.py` (discovery, cap, numbered listings, `ingest`, watcher, catch-up, relink queue), `journal.py` (the journal, the dashboard feed, lookup of breaking entries) and `save.py` (dirty flag, write in a worker thread). The split happens after the deletions of D-22. The log is opened in append mode at INFO with rotation at 1 MB (design constant). Each parser start and each git failure is logged. The daemon no longer reads `CLAUDE_PLUGIN_ROOT`: the code root is the directory the daemon module was imported from.
- **Why.** The file has 1,950 lines and four owners, and every start attempt truncates the running daemon's log.
- **Rejected.** One file: over the project's 800-line limit after the deletions. Splitting before deleting: dead code moves into new files.
- **Affects.** daemon.
- **Evidence.** `wc -l streamrag/daemon.py` gives 1,950; `streamrag/daemon_client.py:72`; `streamrag/daemon.py:26-34`.
- **From the paper.** Nothing.
- **Done when.** `wc -l streamrag/daemon/*.py` shows no file over 800 lines. A test starts a second client against a running daemon and finds the earlier log lines intact.

#### D-22 Subsystems with no live caller are removed

- **Question.** Which unreached features are finished and which are deleted?
- **Decision.** All are deleted with their tests; none is finished and none is kept behind a setting.
  - Hooks: `pre_read_context.py`, `pre_explore_redirect.py`, `pre_user_prompt.py`, `pre_compact.py`, both `.v3.bak` files.
  - Daemon commands: `get_read_context`, `classify_query`, `classify_user_prompt`, `get_compact_summary`, `get_session_changes`, `start_session`, `complete_session`, `rescan`, `get_graph_snapshot`, `_execute_command`, the embedding index code, and the client helpers for sessions.
  - Packages: `streamrag/gating/`, `streamrag/embeddings/` and its extra, and all of `streamrag/v2/` (`operations.py`, `versioned_graph.py`, `hierarchical_graph.py`, `bounded_propagator.py`, `debouncer.py`, `context_stabilizer.py`, `shadow_ast.py`, `semantic_path.py`).
  - Bridge fields `_versioned`, `_hierarchical`, `_propagator`, `_op_log`, `_last_batch` and the fake `propagation` operations.
  - The `rust/` workspace (17,503 lines of Rust by `wc -l`), a port that nothing runs. Per-session state files. Unused names (`MAX_BATCH_SIZE`, `LARGE_GRAPH_*`, `_is_process_alive`).

  What replaces them, one thing each: dependent files are kept correct only by relinking stored references (D-31), and a dependent that changed on disk is the watcher's job; `affected_files(file, depth)` stays as a pure graph query; one change record, the `ChangeSet` of D-27; "what changed while I worked" is the journal of D-18; recency for the dashboard comes from the journal; `rescan` becomes the CLI command `reindex` (D-04). The daemon's command table is exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`.
- **Why.** Commit `d46e0d4e` unregistered the push hooks; its message records token bloat. The launcher never installs embeddings. Sessions never receive proposed changes. The propagator's re-parse returns nothing for unchanged files. Zones never demote and nothing reads them. The operation log is written after the graph was changed, so rollback is empty, and D-30 makes rollback unnecessary.
- **Rejected.** A mode behind a setting: every kept branch must be tested and explained. Finishing sessions: no client is able to supply proposed graph operations. Making the propagator real: relinking already does its job. A recent-files list in place of zones: the journal already shows recency. An archive folder for the `.bak` files and the Rust port: git history is the archive.
- **Affects.** daemon, hooks-context, v2-engine, update-pipeline, mcp-tools, quality.
- **Evidence.** `hooks/hooks.json:4-26`; `streamrag/daemon.py:986-1414,1493-1529,1511,1735-1750`; `streamrag/bridge/_original.py:943-944`; `scripts/launch.py:23-31`; `git log -1 d46e0d4e`; v2-engine notes (probes on zones, version and operation log).
- **From the paper.** Nothing. The removal of the compaction summary is recorded in D-25.
- **Done when.** `ls streamrag/v2 streamrag/gating streamrag/embeddings rust hooks/scripts/pre_*.py` fails for every path and `git ls-files | grep -c "\.bak$"` prints 0. A test asserts the command table equals the five names. `grep -rn "propagation" streamrag` is empty.

### What reaches the agent unasked

#### D-23 The edit hook is a thin notifier

- **Question.** Is the edit hook kept, what does it do when the daemon is slow or absent, and which channel carries the note?
- **Decision.** One hook stays registered: `PostToolUse` on `Edit|Write|MultiEdit`, timeout 5 s, running `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/on_file_change.py"`. The script is about 40 lines and imports only `streamrag.paths` and `streamrag.ipc`. It resolves the project, skips paths outside it, sends one `notify_change {path}` with a 2 s budget (design constant), and exits 0 with empty output on every failure. It never starts a daemon, never loads or saves a graph and has no fallback. The daemon ingests the file when its hash differs, then returns every journal entry for that file that has breaking items not yet returned to a hook, so the note does not depend on who applied the edit first. For a reply with breaking items the hook prints exactly `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": <text>}}`: at most 600 characters (design constant), up to three callers with file and line per item, then "and N more: session_changes". The daemon writes the text; the hook holds no copy of it. Ship gate: the hook is registered only with a recorded live Claude Code session that shows the note in the model's context. When that check fails, the hook is removed from `hooks.json` and D-26 is the only channel.
- **Why.** The note is printed as top-level `systemMessage`, the field whose PreCompact use is discarded. The fallback overwrites the daemon's state file with a graph of at most 200 files. The worst case approaches the 30 s limit. The note is the one signal that needs no choice by the model.
- **Rejected.** `systemMessage`: at most the user sees it. An in-process fallback: a second writer of the state file. The hook starting a daemon: up to 15 s inside an edit. Running the hook through the launcher's environment: environment start-up on every edit, where two standard-library imports are enough. Removing the hook without the check: it gives up the fastest channel untested. Extending it to edits made through Bash: the watcher already covers them.
- **Affects.** hooks-context, daemon, launch-cli.
- **Evidence.** `hooks/scripts/on_file_change.py:48,72-74,119,185-206`; `hooks/hooks.json:10-11`; `streamrag/daemon_client.py:30`. That `additionalContext` reaches the model comes from the Claude Code hook reference, not from this repository; no test here shows it, which is why the gate exists.
- **From the paper.** By analogy with the finding that a capable model can ignore an API it is offered (Section 5, Figure 5): what must reach the model goes through a channel the client forwards without the model choosing.
- **Done when.** A subprocess test runs the script with a recorded payload against a fake socket: exit 0 and empty stdout in under 3 s when no socket exists, and for a breaking reply stdout equal to the shape above with length at most 600. The state directory is unchanged byte for byte after a run with no daemon. `wc -l hooks/scripts/on_file_change.py` is under 60. The recorded live check is linked from this page.

#### D-24 What counts as BREAKING

- **Question.** What do a rename, a deletion and a whole-file removal mean for callers?
- **Decision.** A change is breaking when, after it is applied, a link from another definition points at a name that no longer exists. Deleting an entity, renaming it and removing its file are treated alike. The `ChangeSet` carries `breaking: [{name, kind, reason: removed|renamed|file_removed, new_name, file, callers: [{name, file, line}], importers}]`, with import nodes listed apart from callers. Rename detection applies to functions and classes only and needs exactly one candidate with an equal `structure_hash` in the same parent scope, with candidates visited in sorted order; anything else is a delete plus an add. A rename is a remove plus an add: the id stays `hash(file, kind, name)`. `bridge.remove(file)` is `reconcile(file, no entities)` plus dropping per-file state, so it collects callers the same way. Former callers are resolved again only on import, type, same-file or inheritance evidence; with none they stay unlinked and are never moved to another definition with the same name.
- **Why.** Deleting a function with callers yields a note and renaming one does not, although callers break the same way. File removal records no callers. After a rename, relinking silently moves callers to an unrelated function of the same name and labels the link `high`.
- **Rejected.** A rename as non-breaking: an accident of the code path. Resolving stranded callers through every rule: the verified silent move. Keeping ids across renames: ids derive from the name, and every index would need a move operation.
- **Affects.** update-pipeline, name-resolution, v2-engine, hooks-context, daemon.
- **Evidence.** `streamrag/bridge/_original.py:424-440,504-518,589-634,694-704,865-885,2174-2202`; `streamrag/daemon.py:951-963`; name-resolution notes, probe 6.
- **From the paper.** Nothing.
- **Done when.** Renaming `foo` to `bar` with a caller gives one breaking entry with reason `renamed` naming the caller with file and line, and the caller has no outgoing link to another `foo`. Removing the file of a called function gives reason `file_removed`. Two candidates of the same shape give a delete plus an add, identically in 20 runs with different `PYTHONHASHSEED`. A variable rename gives no rename record.

#### D-25 Nothing is added at compaction

- **Question.** What does the agent know after its context is compacted, and what replaces the PreCompact hook?
- **Decision.** Nothing is injected at compaction and nothing is restored after it. The `PreCompact` entry, `pre_compact.py` and `get_compact_summary` are deleted, and no `SessionStart` hook is added. The daemon's graph and journal are the archive. They are queried again by stable handles: node names, file and line in every answer, and the revision. The proxy keeps `base_revision` in its own process memory, which compaction does not touch, so `session_changes` with no argument still means "since this agent session began". `hooks.json` keeps one entry. The figure under "What the paper contributes" shows what survives.
- **Why.** Claude Code discards the hook's output, and its content is project-wide counts and ten arbitrary links, unrelated to the session. Pushing facts was tried and withdrawn in commit `d46e0d4e`.
- **Rejected.** Keeping PreCompact: no effect. Restoring code facts after compaction: the paper does not propose it and the withdrawn push hooks show the cost. A `SessionStart` pointer line after compaction: it helps only when the model then calls the tool, which the project's benchmark does not show; it ships only after an agent-benchmark run shows tool use rising (D-41).
- **Affects.** hooks-context, daemon, mcp-server.
- **Evidence.** `hooks/hooks.json:16-26`; `hooks/scripts/pre_compact.py:87-88`; `streamrag/daemon.py:1416-1454`; the PreCompact finding in `README.md:186`.
- **From the paper.** Archive with retrieval by the original tag: "Compacted events are archived, so the model can retrieve the originals by tag" (Section 2). The paper keeps originals outside the context and fetches them on demand; it never re-injects. This is an analogy: the paper archives the agent's own events, StreamRAG holds code facts.
- **Done when.** `python3 -c "import json;h=json.load(open('hooks/hooks.json'))['hooks'];assert list(h)==['PostToolUse']"` passes. `ls hooks/scripts/pre_compact.py` fails. A proxy test asserts `session_changes` is sent with the `base_revision` captured at the first ping.

#### D-26 Broken callers are also reported on tool answers

- **Question.** How does the breaking-change signal reach agents with no hooks, and sessions where the hook was missed?
- **Decision.** Each `call_tool` request carries `seen_revision`, the revision of the last reply this proxy received (at first, `base_revision`). When the journal holds entries after that revision with breaking items, the reply carries one `broken_callers` notice: "N callers reference names removed or renamed since revision R: session_changes". The proxy stores the reply's `revision` as the next `seen_revision`, so the notice appears once per new breakage and the daemon keeps no per-client state.
- **Why.** Hooks are registered for Claude Code only, so without this the one unasked signal does not exist for Codex and Antigravity. It rides on a call the agent already chose to make and sits in a tool result.
- **Rejected.** Hooks for the other agents: no such registration exists in this repository. The notice on every call: it wastes context. Nothing for agents without hooks: the positioning would hold for one client only. A daemon-side set of still-unresolved references with per-client tracking: per-client state in the daemon for a line the journal already supplies.
- **Affects.** daemon, mcp-server, mcp-tools.
- **Evidence.** `hooks/hooks.json:4-26` (Claude Code only); `streamrag/daemon.py:855` (notes exist only on the hook path).
- **From the paper.** By analogy with the cache cost of edits early in the prompt (Section 7): live data goes in a tool result at the end of the history, never in the prompt.
- **Done when.** A daemon test deletes a called function through the watcher path; the next `call_tool` for an unrelated tool carries `broken_callers` once and a second call does not.

### Update pipeline

#### D-27 One bridge class with a small public surface

- **Question.** Which class is the bridge, what is its surface, and who owns hashes and the bulk flag?
- **Decision.** One class `DeltaGraphBridge`, importable from `streamrag.bridge`. The package becomes `update.py` (`reconcile`, `remove`, `bulk`), `link.py` (`link_node`), `resolve.py` (the resolver rules), `modules.py` (`ModuleIndex`), `js_modules.py` and `constants.py` (every limit; code imports it). Deleted with their tests: `processor.py`, `_original.py` (its live code moves), `node_finder.py`, `edge_creator.py`, `edge_resolver.py`, `external_detector.py`, the batch API (`process_file_addition`, `process_files_batched`, `process_directory`, `upsert_file`), `memory_limit_mb`, `batch_size`, `get_memory_usage`. Public surface, used by the daemon and storage with no underscore access: `reconcile(rel_path, text) -> ChangeSet`, `remove(rel_path) -> ChangeSet`, `bulk()` context manager, `is_current(rel_path, content_hash)`, `tracked_files()`, `affected_files(file, depth)`, `revision`, `export_state()`, `from_state()`. The bridge owns content hashes and records one only on success. Paths are project-relative POSIX and are validated at entry: an absolute path or `..` raises `ValueError`. The change record is one frozen dataclass `ChangeSet(file, revision, added, changed, removed, breaking, warnings)`; `GraphOperation` and `CodeChange` are deleted. The module docstring states: one writer, not re-entrant, no scratch state on the instance (`_latest_entities`, `_last_extraction`, `_resolve_context`, `_last_confidence` become arguments and return values).
- **Why.** The public class forwards everything to a 2,253-line file and builds four helpers nobody calls; the helpers' APIs do not match the data. Daemon and storage read and write about 14 private attributes, and both sides clear the bulk flag.
- **Rejected.** Finishing the split along the existing helper classes: they model data the pipeline never produces. Exporting the old class unchanged: the large file and the private-field access stay.
- **Affects.** update-pipeline, name-resolution, storage, daemon.
- **Evidence.** `streamrag/bridge/processor.py:60-78,81-237`; `streamrag/bridge/edge_creator.py:71-73`; `streamrag/bridge/node_finder.py:156-157`; `streamrag/bridge/_original.py:583,1224`; `streamrag/daemon.py:503`; `wc -l streamrag/bridge/_original.py` gives 2,253.
- **From the paper.** Nothing.
- **Done when.** `ls streamrag/bridge` prints exactly `__init__.py constants.py js_modules.py link.py modules.py resolve.py update.py`. A lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/`. `reconcile("/abs/x.py", "")` raises `ValueError`. No file under `streamrag/bridge` exceeds 800 lines.

#### D-28 The previous version is the graph's own nodes

- **Question.** What is a file's previous version, what identifies a node, and what happens to two definitions with the same name and kind in one file?
- **Decision.** The previous version is the set of nodes the graph holds for that file. `reconcile` parses only the new text and compares it with stored nodes by `(kind, name)`, `signature_hash` and `structure_hash`. Old text, `_file_contents`, `_forgotten_entities` and the second parse in `is_semantic_change` are deleted. `models.node_id(file, kind, name)` is the only id function and stays `sha256("file:kind:name")[:16]`. There is one node per `(file, kind, name)`: when a file defines the pair more than once (redefinition, `if`/`else`, overloads, repeated `impl` blocks, an import fallback in `try`/`except`), the last definition supplies span and hashes, `calls`, `uses` and `type_refs` are unioned, and a `definitions` property lists every line range. Imports are de-duplicated per file by bound name and a star import is named `<module>.*`.
- **Why.** A save that does not parse is stored as the previous version, so (f, g), then a syntax error, then (f) leaves g in the graph for good. Saved source text exists only to feed this comparison. The last duplicate wins by dictionary order and the earlier definition's calls are lost.
- **Rejected.** Old text plus cache plus graph fallback: three sources of "previous" that disagree. An ordinal suffix (`name#2`): inserting a definition above renumbers the rest, so ids shift. The parameter list in the id: an edit to parameters becomes a new node and strands its callers.
- **Affects.** update-pipeline, graph-model, python-extraction, storage.
- **Evidence.** `streamrag/bridge/_original.py:61-64,373-374,409-414,476-484`; `streamrag/storage/memory.py:52`; update-pipeline notes (reproduced broken-then-fixed case).
- **From the paper.** Nothing.
- **Done when.** (f, g), then broken, then (f) leaves no g. A restart followed by an edit that removes a function leaves no stale node. A parse counter shows one parse per `reconcile`. `if x: def f(): a()` with `else: def f(): b()` gives one node `f` whose calls contain `a` and `b` and whose `definitions` has two ranges. `grep -rn "old_content\|_file_contents" streamrag` is empty.

#### D-29 An explicit extraction result and one guard

- **Question.** How is "the parser failed" told apart from "the file defines nothing", and where are limits enforced?
- **Decision.** Every extractor returns `ExtractionResult(status, entities, reason, tier)` with status `ok`, `failed` or `unsupported`; `failed` carries reason `syntax`, `too_complex`, `timeout` or `parser_error`. Rules: `ok` with no entities removes the file's nodes. `failed` keeps the last good nodes, does not advance the hash, and lists the file in ping `failed_files` and in a `failed_files` notice on answers. A file that never parsed contributes nothing and is listed the same way. `unsupported` (an unknown extension) yields nothing and is never parsed as Python. One guard, applied by the registry to every tier, runs extraction in the worker pool, enforces `MAX_SOURCE_BYTES = 1 MB` (existing value; the daemon's own check is removed) and a 5 s budget per file (design constant), catches every exception including `RecursionError`, `MemoryError` and `ValueError`, and logs at warning with the path. Building the registry catches an exception from a missing tier and records the tier as unavailable. `ShadowAST`, `IncrementalShadowAST`, the `shadow:` tag and `shadow_fallback` are deleted.
- **Why.** An empty list means blank, broken or empty of definitions, and the bridge guesses: a module replaced by a docstring keeps all its functions. Only `SyntaxError` is caught, so a 3,000-term expression raises through the bridge. `ShadowAST` is unreachable behind the gate and took 2.29 s on a 12,001-line file.
- **Rejected.** Inferring failure from an empty list: the verified stale-node bugs. Typed exceptions in place of a result: every caller needs the same `try`. `ShadowAST` nodes as provisional: links churn on every broken save and need their own replacement rules. Limits only in the daemon: other callers of the bridge stay exposed.
- **Affects.** python-extraction, language-extractors, update-pipeline, daemon, native-parsers.
- **Evidence.** `streamrag/extractor.py:179-185`; `streamrag/bridge/_original.py:381-382,400-404`; `streamrag/daemon.py:526,542`; `streamrag/parsers/wrapper.py:151-159`; python-extraction notes (probes).
- **From the paper.** Nothing.
- **Done when.** A module changed to a docstring only, a comment only, or `pass` loses all its nodes. A module changed to a syntax error keeps its nodes, has status `failed`, adds a `failed_files` notice to `get_callers`, and the next valid save reconciles. A 3,000-term sum returns `failed/too_complex` without raising. A stub extractor that sleeps 10 s returns `failed/timeout` in under 6 s. `x.unknownext` returns `unsupported`.

#### D-30 Plan, then apply

- **Question.** What happens when an update fails midway, including while refreshing dependents?
- **Decision.** `reconcile` computes the complete plan first (parse, compare, the new node set, the breaking list) and touches the graph only when the plan is complete; it then applies the plan in one step on the loop. A failure while parsing or planning leaves the graph untouched and the hash unrecorded, so the file is tried again on its next change or at restart. Once the file's own nodes are applied the change is committed: hash, revision and journal entry. An error while linking one node or relinking one dependent is caught for that node, logged, added to `ChangeSet.warnings`, and the node goes on the relink queue of D-31; it is never raised. No rollback code exists.
- **Why.** The graph is changed step by step, and the daemon catches the exception yet stores the new hash, so a half-applied file is not tried again until its content changes.
- **Rejected.** Leaving partial state: answers from a half-applied file with no notice. Rollback with inverse operations: unnecessary once nothing is applied before the plan is complete. Failing the whole change when one dependent fails: one odd dependent would block the edited file.
- **Affects.** update-pipeline, v2-engine, daemon.
- **Evidence.** `streamrag/bridge/_original.py:500-735,757-776`; `streamrag/daemon.py:542-545,924-927`.
- **From the paper.** Nothing.
- **Done when.** An extractor that raises leaves `graph.compute_hash()` and `is_current` unchanged. A `link_node` patched to raise for one dependent still commits the edited file, bumps the revision, adds a warning to the journal entry, and the dependent is relinked on the next drain. `check_invariants()` passes after each case.

#### D-31 One linker; incremental equals bulk

- **Question.** Which linking routine is real, must an updated graph equal a rebuilt one, and how far does one edit fan out?
- **Decision.** One function `link.link_node(node)` is the only code that creates links. Edits, dependent relinking and the bulk pass use it. `_create_first_pass_edges`, `_resolve_pending_edges` and every reverse sweep over imports by name are deleted. Star imports are expanded on every route. A same-file module-level definition wins over an imported one of the same name, decided from the graph's by-file index; `ScopeAwareExtractor` and `SemanticPath` are deleted. Invariant, held by a property test: for every sequence of edits, removals and restarts, the graph (nodes, links, via) equals a fresh bulk build of the final files, and bulk builds in every file order are equal. A full relink runs only when the graph is built from nothing (first index, discarded state, `reindex`); the daemon is in state `indexing` for all of it, which answers announce. A restart reconciles only the files whose hash differs, like edits. Fan-out: at most `RELINK_BUDGET = 500` dependent nodes (design constant) are relinked inside one `reconcile`; the rest goes on the indexer's sliced work queue and answers carry a `relink_pending` notice with the count until it drains. Referrer entries are exact: replacing a node drops its old references. Imported files are cached per file per revision. Inheritance uses one walk with a visited set.
- **Why.** Three linkers produce different graphs for the same project: star imports give no link and `medium` in bulk but a link and `high` after an edit; an edit adds a second import link to an unrelated function of the same name; and one changed file at restart clears and rebuilds every link. A map the agent is asked to trust must be the same graph however it was reached.
- **Rejected.** Three linkers with best-effort equality: the verified divergence. Always a full relink: work on the scale of the 18 s index for a one-file change. Building new link maps and swapping them: a second copy of the maps for a case that no longer happens while `ready`. Unbounded relinking in the request: editing a method named `get` resolves every mention of `*.get` again. `SemanticPath` as the main model: a second entity model with one reader.
- **Affects.** update-pipeline, name-resolution, python-extraction, graph-model, daemon.
- **Evidence.** `streamrag/bridge/_original.py:569-578,865-885,891,948-1145,1172-1173,1190-1215,1670-1685`; `streamrag/daemon.py:498-500`; `streamrag/graph.py:77-89`; name-resolution notes, probes 3, 6 and 9.
- **From the paper.** Nothing.
- **Done when.** A property test applies random edit, rename, remove and break-then-fix sequences to a fixture that includes `x/util.py`, `y/util.py` and a star import, and asserts the sorted `(source, target, type, via)` links equal a fresh bulk build, for a fixed seed set in CI. The nine probes in the name-resolution notes exist as named tests. With 2,000 referrers of one name, at most 500 are relinked inline, a `relink_pending` notice appears, and the graph equals the bulk build once the queue drains. A restart with one changed file calls `link_node` only for that file's nodes and their referrers.

#### D-32 The module index holds sets

- **Question.** What happens when two files claim one module name, and who owns the index?
- **Decision.** A class `ModuleIndex` in `bridge/modules.py`, owned by the resolver, maps a module name to a set of files. One file resolves. Several resolve to the file that shares the longest directory prefix with the importer; a tie makes no link. Removal deletes the file from its sets. The index is not saved: it is rebuilt from tracked files on load. It reads `tsconfig.json` `paths` and `baseUrl` and `package.json` `workspaces` for JavaScript and TypeScript.
- **Why.** After removing one of `x/util.py` and `y/util.py` the collision flag stays and `util` never resolves, or the key is deleted and the survivor is not registered again. The comment says the first file wins while lookups return nothing.
- **Rejected.** First file wins: it depends on arrival order. Nobody wins on a collision: it drops imports a path prefix settles. Saving the index: a second copy that can disagree with the node set.
- **Affects.** name-resolution, update-pipeline, storage.
- **Evidence.** `streamrag/bridge/_original.py:161-165,2069-2075,2197-2201`; `streamrag/storage/memory.py:54-56`; name-resolution notes, probe 8.
- **From the paper.** Nothing.
- **Done when.** Adding `x/util.py` and `y/util.py` in both orders gives identical lookups. `x/a.py` importing `util` resolves to `x/util.py`; `z/a.py` gets no link; after removing `y`, `z/a.py` resolves to `x`. The saved state has no module index key.

### Name resolution

#### D-33 Links need evidence; every link records its rule

- **Question.** When is a name linked, what is external, what does confidence mean, and which resolution extras survive?
- **Decision.** The resolver is an ordered list of rules that returns `(node, via)` or nothing. `via` is one of `import`, `same-file`, `inheritance`, `type`, `convention`, `unique-name`, and is stored on every link. Confidence is derived and never missing: `import`, `same-file`, `inheritance` are high; `type`, `convention` are medium; `unique-name` is low. Linking by name alone survives in one form, `unique-name`: exactly one definition of that name exists among project files of the same language. Deleted: the closest-path guess, the any-node-of-that-name step, a bare name treated as a method across files, every match across languages, `similarity.py`, the three `_path_similarity` copies, the ambiguity queue with `resolve_ambiguous_edge`, `_resolution_cache`, saved resolution stats (counted from links per `via` on demand), and the Tauri event and barrel resolvers. One convention resolver stays: Tauri `invoke('name')` to a Rust command, the only link across languages. External: an import whose module maps to no project file is external and is never linked to project code; `KNOWN_EXTERNAL_PACKAGES`, `KNOWN_RUST_CRATES`, `JAVA_EXTERNAL_PREFIXES`, `STDLIB_MODULES` and `NODE_STDLIB_MODULES` are deleted. Builtin name sets are per language, and a same-file definition or an explicit import of the name wins over a builtin. JavaScript and TypeScript: aliases resolve through `tsconfig.json` and workspaces with no suffix guess; the default-export fallback applies only to an import written as a default import; a named import missing from its module makes no link; a dotted call whose receiver is a package import or an unknown variable makes no link.
- **Why.** Verified false links: an import from an unknown third-party package linked to project code and labelled high; a Python call linked to a Rust function; a method on an npm object linked to a project class; project functions named `format` or `filter` never linked. Confidence passes through an instance field, is sometimes missing, and no tool shows it.
- **Rejected.** Guessing by name across the project: the verified false links. A `nearest-name` link kept but hidden by default, which two proposals chose: default answers are the same as with the link deleted, and it keeps a scorer, a hidden class of links and a filter argument. Never linking by name: it drops the case with exactly one candidate. Manifests or fixed lists to decide what is external: absence from the project already decides it. Dropping confidence: it is the information grep cannot give. The ambiguity queue as MCP tools: an offered API agents do not call.
- **Affects.** name-resolution, graph-model, mcp-tools, language-extractors.
- **Evidence.** `streamrag/bridge/_original.py:898,1372-1388,1461,1580,1589-1872,1874-1919`; `streamrag/models.py:70-99,197-254`; name-resolution notes, probes 1, 2, 4, 5 and 7. Stated cost: recall falls where the closest-path guess was right; Rust, C, C++ and Java have no measured accuracy today (`benchmarks/accuracy/run.py:37-51` lists Python and TypeScript projects only).
- **From the paper.** Nothing.
- **Done when.** The probes pass as tests: no link from Python to Rust; `from somepkg.tools import parse` makes no link; `def format` plus `format(1)` makes a `same-file` link; a dotted call on a package import makes no link. Every link in the fixture has a `via` from the six values. `python benchmarks/accuracy/run.py --check` passes with precision per project not below the committed baseline; the recall change is recorded in the result file in the same change (D-41). `ls streamrag/similarity.py` fails.

### Graph

#### D-34 The graph store is closed

- **Question.** Who owns the graph's indexes, are nodes values, and what are the rules for links, lookups and unused API?
- **Decision.** `LiquidGraph` alone owns every index; nothing outside `graph.py` touches an underscore attribute. `GraphNode` and `GraphEdge` are frozen dataclasses with slots. There is one node mutation, `add_node(node)`: a full upsert that removes the old node's index entries (names, methods, referrers) and adds the new ones. `index_references`, the hand-kept `_callers_of` code and in-place edits are deleted; `_callers_of` is folded into referrers. Public methods exist for every current private use: `files()`, `has_file()`, `nodes_in_file()`, `nodes_by_method()`, `find_by_suffix()`, `referrers()`, `clear_edges()`. `GraphNode.from_entity()` replaces the four literal constructors. Node and link types are closed sets checked in `add_node` and `add_edge`. `add_edge` refuses a missing endpoint and returns `False`; the loader drops and counts such links and `status` reports the count. For a duplicate `(source, target, type)` the higher confidence replaces the stored properties and equal confidence keeps the first; the check is a set lookup. `get_nodes_by_name` returns a fixed order (non-test, file path, `line_start`, id) and `get_node_by_name` returns its first element. One breadth-first primitive (`traverse` with a parent map) backs `find_path`, `find_path_with_edges` and `find_file_path`; `is_reachable`, `get_callers_of`, `CodeChange.cursor_position`, `CodeChange.change_type` and `ASTEntity.type_context` are deleted. `snapshot()` and `bridge.snapshot` are deleted. `compute_hash()` covers node properties, links and `via`, and `check_invariants()` verifies that every index entry points at a live node, both link maps agree and no link dangles; tests use both. `query_regex` catches `re.error` and caps the pattern at 200 characters.
- **Why.** About 60 production lines read or write private indexes, including the writes where index bugs start. `snapshot()` drops the referrer index and its only callers are sessions and the removed scripts. A duplicate link keeps the first writer's confidence. `get_node_by_name` returned different files in three processes. Dangling links are handled three ways.
- **Rejected.** Shared ownership with documentation: the invariants stay co-owned. Mutable nodes plus `index_references`: stale referrers, confirmed by probe. A separate `update_node`: a second mutation where a full upsert does the same. Last writer wins on duplicate links: still dependent on order. Fixing `snapshot` by re-adding: no caller remains. Removing `get_node_by_name`: three callers need one answer, and a fixed order costs one sort key.
- **Affects.** graph-model, update-pipeline, mcp-tools, storage.
- **Evidence.** `streamrag/graph.py:77-89,164-169,199-202,832-857`; `streamrag/bridge/_original.py:536-554,647-650,1172-1173`; `streamrag/storage/memory.py:23,35,92-98`; graph-model notes (probes).
- **From the paper.** Nothing.
- **Done when.** A lint test fails on `graph\._[a-z]` outside `streamrag/graph.py`. Assigning to a node attribute raises. Low then high and high then low for one triple both leave high. `add_edge` to a missing id returns `False`. `get_node_by_name` gives one node under 20 `PYTHONHASHSEED` values. The property test of D-31 calls `check_invariants()` after every step.

#### D-35 Analyses leave the store; cycles are components

- **Question.** What does `find_cycles` promise, and where do analyses and language tables live?
- **Decision.** `find_cycles` returns the strongly connected components of the file graph (Tarjan's algorithm), each with its member files and one shortest example cycle, in a fixed order; an unknown `min_confidence` raises `ValueError`. `find_cycles`, `find_dead_code` and the path functions move to `streamrag/analysis.py` and read the graph only through its public API. Rules per language (React components, TypeScript type files, JavaScript globals, entry decorators) are data in the language table of D-38, and each unused-code result carries the reason it was flagged. An empty set of entry-point names means empty, not "use the defaults". Results are memoised by revision. `graph.py` is a store only. The language tables in `models.py` move to `streamrag/languages/`.
- **Why.** The depth-first search misses real cycles: with three files linked pairwise both ways it reports a to b and b to c but not a to c. A typo in `min_confidence` silently means "none". Both analyses scan everything again for each dashboard summary.
- **Rejected.** Listing every elementary cycle with a cap: output that grows without bound for a question whose useful answer is "which files are tangled". Keeping the search and documenting it as partial: the tool, the dashboard and the new-cycle check all rely on it. Rules left in `graph.py`: language knowledge in the store.
- **Affects.** graph-model, mcp-tools, dashboard.
- **Evidence.** `streamrag/graph.py:362-364,375-403,712,765-810`; `streamrag/models.py:69-310`; `streamrag/tui/data.py:46-48`.
- **From the paper.** Nothing.
- **Done when.** Three files linked pairwise both ways return one component of three files. A brute-force check over random small graphs matches. `find_cycles(min_confidence="hgih")` raises `ValueError`. `grep -n "tsx\|React\|def find_" streamrag/graph.py` is empty and `graph.py` is under 400 lines. Two calls at one revision run the algorithm once.

### Extraction

#### D-36 The Python extractor is a pure function with stated rules

- **Question.** How is the Python extractor called, which constructs become nodes, and how are types and names inferred?
- **Decision.** A pure function `extract(source, ctx) -> ExtractionResult` where `ctx = ExtractContext(file_path, local_packages)`; there is no shared mutable `ASTExtractor`, no `take_tree` and no write to a private attribute. The bridge owns `local_packages`. Variables: one node per bound name at module level, including annotated assignments and nested tuple and starred targets, plus class-level attributes as `Class.attr`; function locals are not nodes. A semantic change is every AST difference except docstrings. Type evidence, one helper for module, function and attribute scope: annotations, capitalised callees and `Cls.from_*` classmethods name a type; conflicting evidence drops the type. Fixed points: a call to a function defined in an enclosing scope emits `f.g`; `except ... as` names, function-local imports and `match` captures are locals; decorators appear only in `decorators`, never in `calls`; `.pyi` files are indexed and the resolver prefers the `.py` definition when both exist; the grammar is that of the daemon's interpreter (3.10 or later) and a file it cannot parse is `failed/syntax`; one hash helper of 16 hexadecimal characters shared by every extractor; `uses` is de-duplicated per entity; string annotations feed `type_refs`. Node names change, so the state format number is raised and projects index once more (D-39).
- **Why.** `a, b = 1, 2` gives one variable named `a, b`; `x: int = 5` gives none; `logger = logging.getLogger(__name__)` yields calls to `getLogger.info`; a nested `def g` is called as `g` while its entity is `f.g`; `@app.route` is listed as a call; and a docstring edit counts as a semantic change.
- **Rejected.** Joined names as today: wrong node names. Every call names a type, last assignment wins: the invented call names. Docstring edits as semantic: relinking for documentation edits. Only calls, bases, decorators, annotations and parameters count: a body edit that removes a call would pass. Module-level variables only: class attributes carry the types method resolution already uses.
- **Affects.** python-extraction, update-pipeline, name-resolution.
- **Evidence.** `streamrag/extractor.py:55-69,118-133,283-297,433-473,732`; `streamrag/bridge/_original.py:326-328,338,342-346`; python-extraction notes (probes and timings).
- **From the paper.** Nothing.
- **Done when.** One unit test per rule: `a, (b, *c) = ...` gives `a`, `b`, `c`; `x: int = 5` gives `x`; a class attribute gives `Class.attr`; a docstring-only edit gives an empty `ChangeSet` and a default-value edit does not; the `getLogger` case emits no `getLogger.info`; a nested call emits `f.g`; `@app.route` is absent from `calls`. Two threads extracting two files give the same entities as serial runs. `grep -rn "take_tree\|type_context" streamrag` is empty. The accuracy check passes on the Python projects.

#### D-37 One parser per language, and one native parser owned by its daemon

- **Question.** How many extraction tiers exist, which native parsers remain, who owns them, and what happens when one fails?
- **Decision.** One parser per language, plus one fallback for one language family.
  - Python: the standard `ast` module.
  - TypeScript, JavaScript, TSX, JSX, MTS, CTS: the Node parser (the TypeScript compiler; the bundle is tracked and rebuilt in CI), with tree-sitter (`react_ast.py` widened to every TypeScript and JavaScript extension) as the only fallback, used only when the Node parser is unavailable.
  - Rust: tree-sitter (`rust_ast.py`). C, C++, Java: new tree-sitter extractors on one shared walker with a node table per language.
  - Deleted: the whole regex tier (`regex_base.py`, `typescript.py`, `javascript.py`, `react.py`, `rust.py`, `c.py`, `cpp.py`, `java.py`), the Rust, C and C++ binary (`parsers/rust`) and the JVM parser (`parsers/java` and its tracked jar). The regex files are deleted in the change in which the tree-sitter extractors pass the conformance suite of D-38.

  Every tier is allowed to omit and never to invent. The Node parser is a child process of the project daemon and speaks the existing length-prefixed msgpack protocol over stdin and stdout: no socket files, no PID files, no sharing between projects, no `ParserDaemonManager`; it exits when its stdin closes. It is started off the loop the first time a matching file is ingested. Start-up ends with a `hello` reply that carries the protocol version and a build id; a mismatch is a start failure with the reason logged. Parser stderr goes to a log beside the daemon log. Health: restart after a failure with waits of 1 s, 5 s and 30 s (design constants); after 3 failures in a row the parser is switched off for the daemon's life and those languages use the fallback. Ping reports `parsers: {typescript: running | fallback(reason)}`, shown by `status`, `doctor` and the dashboard, and answers that touch fallback-parsed files carry a `fallback_parser` notice. A healthy native parser that reports a syntax error gives `failed/syntax` and the file keeps its last good nodes. The tier that produced a file's nodes is stored per file, and a file whose stored tier is `tree-sitter` while the Node parser is running is parsed again at start. The parse cache in the bridge is deleted. msgpack is a base dependency and the registry's `ImportError` branch is deleted. The daemon owns one registry and injects it into the bridge; no other code builds one.
- **Why.** The regex tier invents function nodes from call statements, drops every Rust `fn new`, gives a declaration with no body the next block's span, and took 22 s on 24 KB of C. Parsers shared across the machine are coordinated by a lock inside one process, so two daemons race and one daemon's slow ping kills a parser another project uses; a dead parser is never started again. The Rust binary is not shipped, needs `cargo` and libclang, never runs in CI, and returns `ok: true` with only includes when libclang is missing. Only Python and TypeScript have measured accuracy, so removing the other native parsers gives up no measured number, and tree-sitter extractors for those languages are needed as the fallback in every proposal.
- **Rejected.** Three tiers as today: the tier a user gets depends on the install route. Native then regex: it keeps the tier with structural errors. Regex as a labelled last resort: a labelled wrong node is still a wrong caller. The Rust binary as an opt-in accelerator built in CI: a third tier that changes results per machine, and a toolchain in CI for a benefit nobody measured. Keeping the JVM parser: a second Java tier, a Java 17 requirement and an unchecked jar, with no accuracy measurement. Prebuilt binaries per platform: a release pipeline for unmeasured languages. Tree-sitter for TypeScript too with no Node parser: the measured F1 and exact module following rest on that parser. Shared parsers with locks, leases or idle exit: coordination code for sharing one process. A process-wide registry: hidden global state.
- **Affects.** language-extractors, native-parsers, daemon, launch-cli, storage, quality.
- **Evidence.** `streamrag/languages/typescript.py:88-93`; `streamrag/languages/regex_base.py:25,99-128`; `streamrag/parsers/manager.py:43,53,79-80,171-180,201-207`; `streamrag/daemon.py:574-576,680-689`; `streamrag/parsers/wrapper.py:23-25,52-61,138,178,204-211`; `streamrag/languages/registry.py:100,103-205,228-233`; `.github/workflows/correctness.yml:22-26`; language-extractors notes (executed probes and timings); `benchmarks/accuracy/run.py:37-51`.
- **From the paper.** Nothing.
- **Done when.** `ls` fails for every regex extractor, `parsers/rust` and `parsers/java`. No `*.sock` or `*.pid` file exists under the state directory's `parsers` path after indexing a TypeScript fixture. Killing the Node child three times leaves ping `parsers.typescript` at `fallback(...)` with TypeScript files still indexed. `function outer(){ doThing(1); }` gives exactly one function on both TypeScript tiers. `impl Foo { fn new() -> Foo {..} }` gives `Foo.new`. The 24 KB C input returns inside the 5 s guard. Daemon exit leaves no child process. A second daemon on another project starts its own child.

#### D-38 One entity contract and one language table

- **Question.** What must every extractor emit, who owns the extension list, and what do the hashes mean?
- **Decision.** The contract is written in `languages/base.py` and held by one conformance suite that runs one fixture per language through every tier that language has.
  - Import entity: `name` is the local bound name and `imports = [(module, original exported name)]`, with the fixed values `default`, `*` and `""` (an import for side effects).
  - Scoping: every nested or member entity is named under every enclosing declaration (`outer.inner`, `Type.method`). A Rust `impl` block emits no entity; it scopes its methods as `Type.method`, and `impl Trait for Type` adds `Trait` to the type's `inherits`.
  - React roles (`hook`, `component`, `hoc`) live in a new `tags` field that is never resolved as a name, computed from syntax (a function whose body returns a JSX node) by one shared helper. Class fields are variables.
  - One table `streamrag/languages/table.py` is the only extension list (extension, language id, grammar, native parser, IPC flag, keyword set, builtin set). The registry, the daemon's file gate and `js_modules` derive from it; `SUPPORTED_EXTENSIONS` and the six other copies are deleted. Extensions match without regard to case, except `.C`, which is unsupported. `.mts` and `.cts` are TypeScript. `.h` is always parsed with the C++ grammar, which is today's mapping.
  - `signature_hash` and `structure_hash` are computed from the syntax tree's token stream without comments or whitespace; `structure_hash` leaves out the declaration's name token by position.
  - Every language emits one `module_code` entity per file for top-level calls. Calls come from call nodes in the body only, so a declaration lists itself only when it is recursive, and keywords are never calls; the shared keyword list is deleted.
  - The string-literal IPC rule is a flag per language, on for TypeScript and JavaScript only and only for `invoke('name')`, defined once in the table. Matching of `on()` and `emit()` is deleted with the Tauri event resolver. These references stay `calls` links with `via = convention`.
- **Why.** Four import shapes exist across tiers. Both Rust tiers emit a `class` per `impl` that collides with the struct's node id. Role tags in `decorators` are resolved as names into `decorated_by` lookups. Seven extension lists already disagree on `.mts` and `.cts`. Hashes include comments, against the documented "a comment only moves line numbers".
- **Rejected.** Explicit import fields on the entity: a wider record where the pair and three fixed values carry the same information. `impl` as its own entity kind: a new node type for something that is only a scope. Tags derived in the graph layer: the graph has no syntax tree. `models.SUPPORTED_EXTENSIONS` as the source: the registry is the real gate. `.h` chosen per project by looking for C++ sources: a choice at index time that flips when one `.cpp` file is added. Hashes over raw text: comment edits become semantic changes. A separate link type for IPC references: one more type for one convention that `via` already marks.
- **Affects.** language-extractors, native-parsers, graph-model, name-resolution, update-pipeline.
- **Evidence.** `streamrag/languages/typescript.py:170-172`; `streamrag/languages/react_ast.py:193-201`; `streamrag/languages/rust_ast.py:236-240,303-306,735-744`; `streamrag/languages/react.py:172-200`; `streamrag/bridge/_original.py:1022-1030`; `streamrag/languages/registry.py:172`; `streamrag/models.py:304-310`; `streamrag/bridge/js_modules.py:16`; `streamrag/languages/regex_base.py:25,47-57,416-418`; `streamrag/parsers/wrapper.py:23-25,140`.
- **From the paper.** Nothing.
- **Done when.** The conformance suite asserts, per language fixture, identical entity names, import pairs, tags and scoping across tiers, and that adding a comment leaves every `signature_hash` unchanged. A grep for extension literals in `streamrag/**/*.py` matches only `languages/table.py`. Registry lookups succeed for `a.mts`, `a.cts` and `A.TS`. Three `impl Foo` blocks give exactly one class node `Foo`. `emit("x")` in a Java fixture creates no reference.

### Storage

#### D-39 The state file is the daemon's cache

- **Question.** Who writes the state file, what is in it, when is it valid, and how is it versioned?
- **Decision.** `storage/memory.py` only does file IO for one record produced by `bridge.export_state()` and read by `DeltaGraphBridge.from_state()`. The daemon is the only writer and holds its instance lock for as long as it owns the file. No hook, script or client reads or writes it. Loading has no side effects and returns `(bridge or None, reason)` with reason `missing`, `corrupt`, `other_version` or `wrong_project`; loading never deletes or renames a file. There is no age rule: `is_state_stale` is deleted. The file is used when its stamp `{format: 4, streamrag_version, project_path}` matches the running code and the resolved project; every other stamp, older or newer, means index from nothing, and the daemon overwrites the file at its next save. A corrupt file is logged and overwritten the same way. Content hashes per file then decide what is parsed again, together with the tier rule of D-37. There is no migration code and no guessing of the format from its shape. Contents: stamp, `saved_at`, nodes, links with `via`, per file `{hash, tier}`, revision, journal. Not in the file: source text, the module index, the dependency index, resolution stats, a version vector; one file set replaces three. Saving: the record is built on the loop and written in a worker thread to a temporary file, synced to disk, then moved into place with `os.replace`; leftover `*.tmp` files are removed at daemon start; ping carries `last_save_error`, and three failed saves in a row set state `degraded` with `save_failing`. Loading adds links through a trusted bulk path with no duplicate scan. The promise, as documented: a cache at most 60 s behind; a crash costs parsing again the files whose hashes differ. Deleted: `save_state`, `load_state` and every read of `~/.claude/streamrag_graph_<session>.json`.
- **Why.** Every reader deletes a file it cannot use, including a newer one, from processes that do not own it. Three writers share the file with no lock. The 24-hour rule indexes an idle project from nothing although hashes already validate each file (18 s on the measured 1,002-file project). Source text was 39% of the sample file (1,002,339 of 2,538,152 bytes) and copies project code into the home folder. Saves run on the loop.
- **Rejected.** Every process writing under a file lock: the file is the daemon's cache. Leaving a newer file untouched and running without saving: an older daemon would then index from nothing on every start; with one stamp rule each start costs one index at most, and `setup` registers every agent against one clone. Renaming a corrupt file aside: leftovers nobody reads. A fingerprint of the extractor per file: the version in the stamp covers an upgrade with one rule. Migration functions per version: migration code for a cache that can be rebuilt. A configurable age: age says nothing hashes do not. An append-only change log on disk: durability machinery for a cache.
- **Affects.** storage, daemon, update-pipeline, hooks-context.
- **Evidence.** `streamrag/storage/memory.py:17,44-63,74-78,102-110,148-185,203-221,235-243,247-259`; `streamrag/daemon.py:309-312,517,663-675`; `hooks/scripts/on_file_change.py:119`; storage notes (measured sample file).
- **From the paper.** Nothing.
- **Done when.** `grep -rn "save_project_state\|load_project_state" streamrag hooks scripts` shows callers only in the daemon package. `grep -rn "os.remove\|is_state_stale\|def save_state\|def load_state" streamrag/storage` is empty. A file with format 99 is left on disk by loading, with reason `other_version`. A state file with a modification time 3 days old and unchanged sources loads with no file parsed again. A round-trip test asserts `from_state(export_state(b))` has equal nodes, links, hashes, revision and journal, and fails when a field is added on one side only. The saved JSON of the fixture contains no source line from it.

### Dashboard

#### D-40 The dashboard is a client with one limit and one renderer

- **Question.** Who owns the summary, is it a public format, what are the dashboard's limits, threads, renderer and feed contract?
- **Decision.** The summary code moves from `tui/data.py` to `streamrag/overview.py` on the daemon side; `streamrag/tui/` holds client code only. The summary is a public, versioned format: `schema: 1`, documented field by field in the architecture guide and printed by `status --json`. Fields nothing reads (`files[].symbols`, `files[].imports`, `files[].test`) are deleted. It is computed as D-10 states. One limit owned by `overview.py`: `MAX_FILES = 160`, the number drawn today; the summary carries totals so the panel prints "showing N of M files"; links are unique undirected pairs ranked by the dependents of their endpoints; the legend counts drawn files only. Every client request, polls included, counts as activity, so an open dashboard keeps its daemon alive, and the guide says so. The built-in renderer is the only renderer: the Sculta subprocess path, `png.py`, `_without_background`, `STREAMRAG_SCULTA` and the Sculta check in `doctor` are deleted. The figures of this guide stay modelled in Sculta; that is a documentation tool, not a run-time dependency. The painter thread owns layout and render; the poll thread only fetches. Both loops catch every exception and publish one error line shown in the header. Search runs on a worker thread with an "asking" state. Feed contract: events carry a sequence number and the client polls with `since`; kinds are `query`, `edit` and `delete`; `ms` covers the whole request including catch-up; `about` is capped at 200 characters by the daemon; an unknown kind is drawn generically; `source: "dashboard"` is a named protocol field that keeps the viewer's own searches out of the feed. SIGTERM and SIGHUP restore the terminal.
- **Why.** The daemon imports from a UI package. Layout is quadratic over 400 files although 160 are drawn (4.79 s against 0.82 s measured) and runs on the poll thread. A bad Sculta image raises an exception the map thread does not catch, and the thread ends for good. Sculta costs one subprocess per frame, 72 per revision, and a broken one is tried again for every frame. An unknown event kind raises `KeyError`.
- **Rejected.** The summary left in `tui/`: the daemon imports UI code. An internal summary with a second `--json` shape: two shapes to keep in step. Keeping the unread fields as documented fields: data with no reader. Polls not counting as activity: the daemon would vanish under an open dashboard and the next poll would start it again. Sculta kept as an accelerator that switches off after its first failure, which two proposals chose: two renderers with hand-copied camera constants for the same picture. Two limits with the client choosing: 240 files laid out and never drawn.
- **Affects.** dashboard, daemon, launch-cli.
- **Evidence.** `streamrag/daemon.py:749-759,1794`; `streamrag/tui/data.py:10,39-52`; `streamrag/tui/scene.py:18-19,131-136`; `streamrag/tui/app.py:44,47-65,87-111`; `streamrag/tui/views.py:133-135`; dashboard notes (layout timings).
- **From the paper.** Nothing.
- **Done when.** `grep -rn "streamrag.tui" streamrag/daemon streamrag/overview.py` is empty. `ls streamrag/tui/png.py` fails and `grep -rni sculta streamrag` is empty. The dashboard reply has `schema == 1`, at most 160 files and totals. A request with `since=n` returns only later events, and a file removal produces a `delete` event. An event of an unknown kind and an `{ok: false}` reply are drawn as text. A painter loop whose render raises publishes an error line and keeps running.

### Quality

#### D-41 The release gate and where numbers live

- **Question.** What gates a release, which file is the source of a published number, and how is value to the agent measured?
- **Decision.** pytest (unit tests plus real-daemon integration in a temporary home) runs on every pull request. Accuracy, scale and agent benchmarks run on demand and nightly and write committed files: `benchmarks/results/accuracy.json`, `scale.json` and `agent.json`. `benchmarks/accuracy/run.py --check` fails on an F1 drop of more than .01 or on a precision drop against the committed baseline; a deliberate change of the baseline is a reviewed commit of the result file in the same change. Its cache is keyed by project name, pinned version and the hash of the truth script. `scale.py` records the daemon's resident memory with psutil and the summary time, and gains a 100-file case. Every figure in README and in this guide is generated from those files or checked against them by a test; a figure with no producing script ("33 s with the machine busy", "about 320 MB", "about two seconds" for 100 files) is produced by `scale.py` or deleted in the same change. CI has no tight performance gate: one loose smoke limit (index 1,000 generated files that contain calls in under 60 s, design constant) catches quadratic behaviour; the fixed limits in `benchmark.yml` and the 100 MB `tracemalloc` assertion are removed. The agent harness (`benchmarks/agent/run.py` with the grep and tools arms) comes to `main`; the `define` arm and its hook stay off `main`. README is corrected to four projects and to 8 questions repeated. The harness gains question sets about the whole project, one edit task that deletes a called function to measure whether the note changes the outcome, and one configuration with a tight context budget. Each run reports, per client model: tool-use rate, score, cumulative input tokens and tokens returned per tool call; a run that errors counts as a failure. These are reported, not gated.
- **Why.** The accuracy run prints rows and writes nothing. Three published figures have no script. The benchmark the positioning rests on cannot be run from `main`, and README says five projects where the data has four. The two channels this design bets on, the note and whole-project tools, have never been measured (`README.md:113`).
- **Rejected.** pytest only: accuracy regressions stay invisible. Accuracy on every pull request: it needs downloads and jedi. Absolute or relative timing limits in CI: shared runners. The harness left on the experiment branch, or the results removed: the positioning would rest on data nobody can reproduce.
- **Affects.** quality, hooks-context, mcp-tools.
- **Evidence.** `benchmarks/accuracy/run.py:57,72,144-149`; `benchmarks/scale.py:46-62`; `README.md:103,119,123,125`; `tests/performance/test_benchmarks.py:67,306`; quality notes (run counts per project in `benchmarks/agent/*.json`).
- **From the paper.** The paper's way of evaluating, by analogy: it reports usage rate per model (Figure 5) and cumulative input tokens next to score (Sections 6 and 7), and finds an effect only at tight budgets, calling the shrunken budget "a proxy" (Sections 4 and 8). Its accuracy numbers do not transfer and no gain is assumed.
- **Done when.** `python benchmarks/accuracy/run.py --check` exits non-zero when a baseline F1 is raised by .02 in a scratch copy. `git ls-files benchmarks/results` lists the three JSON files and `benchmarks/agent/run.py` is on `main`. A test parses the README tables and compares each number with the JSON. `grep -n "five Python projects" README.md` is empty. `agent.json` holds `tool_use_rate`, `score`, `input_tokens` and `tool_result_tokens` per model.

#### D-42 Tests, configuration and CI

- **Question.** Which tests, markers, CI jobs and old benchmark code stay, and which behaviours are contracts?
- **Decision.** Tests follow their code: every test of deleted code is deleted in the same change, and there is no `dormant` marker because nothing unreached is kept. `pyproject.toml` is the only pytest configuration; `pytest.ini` is deleted. Markers are `integration` and `benchmark` (run on request); `e2e` is dropped. The three timing assertions in the default suite move under `benchmark`. `test_live_mcp_integration.py` is renamed `test_mcp_proxy_mocked.py` and its duplicate CI step is removed. The fixed 10 s sleep becomes polling. The older benchmark code is deleted whole: `benchmark_real.py`, `compare_with_without.py`, `real_claude_benchmark.py` and `.sh`, `generate_report.py`, `analysis/`, `visualization/`, `test_suites/` and `BENCHMARK_REPORT.md`. CI runs Linux on Python 3.10 and 3.14 and one macOS job on one Python; Node is set up and `STREAMRAG_REQUIRE_NATIVE=1` turns a skipped native-TypeScript or tree-sitter test into a failure; the rebuild-and-diff of the TypeScript bundle stays; CI has no Rust or Java toolchain because those parsers are gone (D-37). Tests never read the real home: the symlink in `conftest.py` to `~/.claude/streamrag/models` is deleted with embeddings. Every row of the guide's "Limits and failures" table and every numbered step has one named test in `tests/test_contracts.py`: BREAKING on delete, rename and file removal; the cap and its notice; the 1 MB skip; idle exit; a never-parsed file; the failed-parse notice; the instance lock; the retried index; the version rule; the hook's output shape; the proxy never answering locally. Launch-path tests cover `launch.main`, the environment build, the symlink resolution of `bin/streamrag` and `install.sh` in a temporary home. Coverage runs with pytest-cov as a report only; the floor is set from the first measured value.
- **Why.** A large share of the suite tests code nothing reaches. Two pytest configurations exist and one is silently ignored. A grep for "breaking" in `tests/` finds nothing. The `conftest.py` symlink lets a test write into the real home. README claims macOS with no macOS job.
- **Rejected.** A `dormant` marker: useful only when unreached code is kept. `BENCHMARK_REPORT.md` kept as an anecdote: README already calls it too small to settle anything. A full matrix of platforms and versions: cost with no known failure it would catch. Linux only while claiming macOS: an untested claim. An 80% coverage floor now: a number nobody has measured here.
- **Affects.** quality, launch-cli, native-parsers, hooks-context, daemon.
- **Evidence.** `pytest.ini:1-9`; `pyproject.toml:38-44`; `tests/conftest.py:8-15`; `.github/workflows/correctness.yml:11-45`; `tests/test_live_mcp_integration.py:25-53`; `tests/test_end_to_end.py:84`; `README.md:128-129`.
- **From the paper.** Nothing.
- **Done when.** `ls pytest.ini benchmarks/benchmark_real.py benchmarks/BENCHMARK_REPORT.md` fails. `grep -n symlink tests/conftest.py` is empty. `python -m pytest tests/test_contracts.py -q` passes with one test per row of the limits table, and a doc test asserts each row names a collected test. The CI run on `main` shows a macOS job and no skipped test under `STREAMRAG_REQUIRE_NATIVE=1`. No collected test imports a deleted module.

#### D-43 How the architecture guide stays true

- **Question.** Where do decisions live, and how do the guide's claims stay equal to the code?
- **Decision.** This file, `docs/architecture/decisions.md`, is the one decision record. `README.md` and `modules/` describe the code as built and are rewritten as each phase lands; the README section "Code that nothing uses yet" is deleted once D-22 is built. Figures are modelled in Sculta by `docs/architecture/figures/build.py`, light and dark per figure. Three tables in the guide are checked by tests: the tool table (equal to `mcp_tools/table.py`), the limits table (each row names its contract test) and the settings table (each row is a variable some file reads, and the reverse). A test checks that every relative link and figure path in the guide exists. `CLAUDE.md`'s layout table is updated to the new module names. Stale docstrings named in the reports are corrected or go with their files.
- **Why.** The guide says JavaScript never guesses between files and that a comment edit only moves line numbers; probes disproved both. Claims drift unless tests bind them.
- **Rejected.** One file per decision: more than forty small files to keep in step with one overview. Decisions inside README: the description of today's code and the target would mix. A guide of prose only: this is how the PreCompact hook with no effect and the "instead of grep" text survived.
- **Affects.** quality, launch-cli, mcp-server.
- **Evidence.** `docs/architecture/README.md:59,110-112,182-192`; name-resolution notes, probe 5; language-extractors notes (hashes include comments).
- **From the paper.** Nothing.
- **Done when.** A script extracts ids matching `[a-z0-9-]+-A[0-9]+` from the ambiguity register below and prints 150 unique ids. `python docs/architecture/figures/build.py` regenerates every figure the guide references. The three table tests pass.

## What the paper contributes

**Paper.** "Letting Models Manage Their Own Context: Where We Stand", Devoto, Vem, Safavi, Kariyappa, Tseng, Furgale and Cabral, NVIDIA Technical Report, arXiv:2611.34147v1, 25 November 2026. It was read in full (14 pages).

The paper compares who decides when an agent's history is compacted: the harness, or the model through a context API. Its mechanisms live in the agent harness or in the inference engine. StreamRAG is an MCP server plus one hook and is neither, so the paper's method cannot be built here. What it gives this design is evidence for choices, each used by analogy and none measured for StreamRAG.

Ideas used:

| Idea from the paper | Section | What it supports here | Decisions |
|---|---|---|---|
| Archive with retrieval by the original tag: compacted events are kept outside the context and fetched again by tag | 2 | Nothing is injected at compaction; the daemon's graph and journal are the archive; the revision and file-and-line handles are the tags | D-25, D-18, D-16 |
| A capable model can ignore an API it is offered: one model used the context API in 4% of tasks, the others in 42 to 53% | 5 (Figure 5) | Discovery of the tools by the model is not assumed; the note travels in a hook result and in tool answers | D-23, D-26, D-13 |
| One timing sentence shifts behaviour strongly, differently per model, and overshoots for some | 6 | One fixed when-to-call sentence, changed only with a per-model benchmark run | D-13, D-41 |
| An edit early in the prompt invalidates the cache for everything after it | 7 | Instructions and descriptions are static; live data appears only in tool results | D-13, D-26 |
| Effects appear only at tight budgets; usage rate and cumulative input tokens are reported next to score | 4, 6, 7, 8 | The agent benchmark reports the same three numbers per model and has one tight-budget configuration | D-41 |

Ideas not used:

| Idea | Why not |
|---|---|
| The model collapsing ranges of its own history (the paper's main method) | It needs a harness that lets the model edit its history. StreamRAG cannot edit the history of Claude Code, Codex or Antigravity |
| A live context-usage indicator and a pressure warning | Only the harness sees the agent's context usage |
| Reuse of the suffix KV cache | A change to the inference engine of a self-hosted model. StreamRAG has no access to the serving layer |
| Training models to manage their context | A model-training direction, outside a code-indexing tool |
| Restoring code facts after compaction | The paper does not propose it; its design is the opposite, fetch on demand. See D-25 |
| Bringing back injection on file reads on the strength of this paper | The paper has no experiment on retrieval injected by a harness. It neither supports nor rejects it |
| The paper's accuracy gains (for example 21% to 56%) as an expected benefit | They are document question-answering scores in another harness at a 32K budget for one model |

What the agent keeps across compaction:

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="figures/compaction-dark.webp">
  <img alt="The client compacts the agent's context to what its own summary keeps. An arrow from the daemon towards the compaction step ends at a cross: nothing is injected. The daemon, with its graph, journal and revision, and the proxy, with base_revision and seen_revision, stay outside the context. After compaction the agent asks again through the proxy by name, file and line, or revision." src="figures/compaction-light.webp">
</picture>

| Where | What | Survives compaction |
|---|---|---|
| The agent's context | Earlier answers with file-and-line handles; the hook's notes | Only what the client's own summary keeps |
| The proxy's process memory | `base_revision`, `seen_revision` | Yes |
| The daemon | Graph, journal, revision | Yes |
| Added by StreamRAG at compaction | Nothing | Not applicable |

## Ambiguity register

| Id | Question in a few words | Decision |
|---|---|---|
| launch-cli-A1 | Which entry point is real | D-01 |
| launch-cli-A2 | What "the project" is with no path | D-02 |
| launch-cli-A3 | Role of `.mcp.json` | D-01 |
| launch-cli-A4 | Owner of the dependency list | D-03 |
| launch-cli-A5 | One environment or one per fingerprint | D-03 |
| launch-cli-A6 | Code and daemon versions differ | D-06 |
| launch-cli-A7 | Install, update, removal | D-04 |
| launch-cli-A8 | Where state lives, who owns the path | D-02 |
| launch-cli-A9 | Status and doctor while indexing; payload; platforms | D-05 |
| launch-cli-A10 | What prompts and manifests say | D-13 |
| mcp-server-A1 | Local run of tools in the proxy | D-07 |
| mcp-server-A2 | Behaviour per named failure | D-07 |
| mcp-server-A3 | Owner and position of notices | D-08 |
| mcp-server-A4 | Which daemon client and path owner | D-06 |
| mcp-server-A5 | Version check with the daemon | D-06 |
| mcp-server-A6 | Time budget of one call | D-09 |
| mcp-server-A7 | Project root and who decides it | D-02 |
| mcp-server-A8 | How `.mcp.json` finds the launcher | D-01 |
| mcp-server-A9 | One server interface for tools | D-11 |
| mcp-server-A10 | Tool list, names, errors, size limit | D-11 |
| mcp-tools-A1 | Daemon error, timeout, other version | D-07 |
| mcp-tools-A2 | Answers with no daemon | D-07 |
| mcp-tools-A3 | Source for structure, exports, architecture | D-14 |
| mcp-tools-A4 | Old query stack | D-12 |
| mcp-tools-A5 | Ambiguous symbols and path forms | D-15 |
| mcp-tools-A6 | `ask_graph` and the tool surface | D-12 |
| mcp-tools-A7 | What `session_changes` is | D-18 |
| mcp-tools-A8 | Caps, totals, link kinds, confidence | D-16 |
| mcp-tools-A9 | Ranking in `scope_task` | D-17 |
| mcp-tools-A10 | Tool and host contract; blocking | D-11 |
| daemon-A1 | What identifies a project | D-02 |
| daemon-A2 | Authoritative change source | D-18 |
| daemon-A3 | Commands with no live caller | D-22 |
| daemon-A4 | Hard file cap | D-19 |
| daemon-A5 | Failed or running first index | D-20 |
| daemon-A6 | What blocks the event loop | D-10 |
| daemon-A7 | Proxy behaviour on daemon failure | D-07 |
| daemon-A8 | Protocol contract after an upgrade | D-06 |
| daemon-A9 | Saved graph older than 24 hours | D-39 |
| daemon-A10 | Owner of native parsers | D-37 |
| update-pipeline-A1 | Which class is the bridge | D-27 |
| update-pipeline-A2 | A file's previous version | D-28 |
| update-pipeline-A3 | Parser failure against empty file | D-29 |
| update-pipeline-A4 | Which linker; incremental equals bulk | D-31 |
| update-pipeline-A5 | Rename and file removal | D-24 |
| update-pipeline-A6 | Failure midway; concurrency contract | D-30 |
| update-pipeline-A7 | Owner of hashes and bulk flag; path form | D-27 |
| update-pipeline-A8 | Change record type; hooks inside the pipeline | D-22 |
| update-pipeline-A9 | Bound on dependent relinking | D-31 |
| update-pipeline-A10 | Module index policy | D-32 |
| name-resolution-A1 | Which resolver is real | D-27 |
| name-resolution-A2 | Linking by name alone | D-33 |
| name-resolution-A3 | What is external | D-33 |
| name-resolution-A4 | Callers of a deleted or renamed target | D-24 |
| name-resolution-A5 | Same links on every route | D-31 |
| name-resolution-A6 | Two files claim one module name | D-32 |
| name-resolution-A7 | Meaning and display of confidence | D-33 |
| name-resolution-A8 | Unused resolution pieces | D-33 |
| name-resolution-A9 | JavaScript aliases, workspaces, dotted calls | D-33 |
| name-resolution-A10 | When a full relink runs; fan-out | D-31 |
| graph-model-A1 | Owner of the indexes | D-34 |
| graph-model-A2 | Nodes as values | D-34 |
| graph-model-A3 | Node identity and where it is computed | D-28 |
| graph-model-A4 | Duplicate link with different properties | D-34 |
| graph-model-A5 | Links to missing nodes | D-34 |
| graph-model-A6 | Lookup by bare name | D-34 |
| graph-model-A7 | What `find_cycles` promises | D-35 |
| graph-model-A8 | Where unused-code rules live | D-35 |
| graph-model-A9 | Unused graph API | D-34 |
| graph-model-A10 | `snapshot` and `compute_hash` | D-34 |
| python-extraction-A1 | Meaning of an empty result | D-29 |
| python-extraction-A2 | ShadowAST | D-29 |
| python-extraction-A3 | SemanticPath | D-31 |
| python-extraction-A4 | Owner of tree, state, local packages | D-36 |
| python-extraction-A5 | Which assignments become variables | D-36 |
| python-extraction-A6 | Same name and kind twice in a file | D-28 |
| python-extraction-A7 | What counts as a semantic change | D-36 |
| python-extraction-A8 | Type evidence and conflicts | D-36 |
| python-extraction-A9 | Size, depth and time limits | D-29 |
| python-extraction-A10 | Small naming and scope rules | D-36 |
| language-extractors-A1 | Number of tiers | D-37 |
| language-extractors-A2 | What a fallback guarantees | D-37 |
| language-extractors-A3 | Shape of an import entity | D-38 |
| language-extractors-A4 | Nested names and `impl` blocks | D-38 |
| language-extractors-A5 | Where React roles live | D-38 |
| language-extractors-A6 | Owner of the extension list | D-38 |
| language-extractors-A7 | Extractor failure or hang | D-29 |
| language-extractors-A8 | Meaning of the hashes | D-38 |
| language-extractors-A9 | Owner of the registry | D-37 |
| language-extractors-A10 | Top-level code, self-references, keywords | D-38 |
| native-parsers-A1 | Owner of a parser process | D-37 |
| native-parsers-A2 | A parser dies or hangs | D-37 |
| native-parsers-A3 | Native syntax error | D-37 |
| native-parsers-A4 | Recording the producing tier | D-37 |
| native-parsers-A5 | Partial native answer | D-37 |
| native-parsers-A6 | Status of the Rust binary | D-37 |
| native-parsers-A7 | The parse cache | D-37 |
| native-parsers-A8 | The registry's ImportError branch | D-37 |
| native-parsers-A9 | Compatibility check and shipped artefacts | D-37 |
| native-parsers-A10 | The IPC string rule | D-38 |
| storage-A1 | Who writes the state file | D-39 |
| storage-A2 | A file a reader cannot use | D-39 |
| storage-A3 | When saved state is too old | D-39 |
| storage-A4 | Source text in the file | D-39 |
| storage-A5 | Session-level files | D-39 |
| storage-A6 | Client behaviour with no daemon | D-07 |
| storage-A7 | Disk format as wire format | D-07 |
| storage-A8 | Format versioning and migration | D-39 |
| storage-A9 | Project identity for storage | D-02 |
| storage-A10 | Saving on the loop; durability | D-39 |
| v2-engine-A1 | Propagator or relinking | D-22 |
| v2-engine-A2 | The graph's version | D-18 |
| v2-engine-A3 | AI sessions | D-22 |
| v2-engine-A4 | Two change vocabularies; rollback | D-22 |
| v2-engine-A5 | Zones | D-22 |
| v2-engine-A6 | Debouncing hook edits | D-18 |
| v2-engine-A7 | The one apply path | D-18 |
| v2-engine-A8 | Dependent refresh fails | D-30 |
| v2-engine-A9 | Context stabilizer | D-22 |
| v2-engine-A10 | Signalling rename and file removal | D-24 |
| hooks-context-A1 | Unregistered push hooks | D-22 |
| hooks-context-A2 | Embeddings | D-22 |
| hooks-context-A3 | PreCompact hook | D-25 |
| hooks-context-A4 | Channel for the BREAKING note | D-23 |
| hooks-context-A5 | Rename as BREAKING | D-24 |
| hooks-context-A6 | Hook with a slow or absent daemon | D-23 |
| hooks-context-A7 | Whether the edit hook is needed | D-23 |
| hooks-context-A8 | Owner of the change record | D-18 |
| hooks-context-A9 | AI session commands | D-22 |
| hooks-context-A10 | Leftovers (`.bak`, Rust port, old settings) | D-22 |
| dashboard-A1 | Owner of the summary code | D-40 |
| dashboard-A2 | Summary as a public format | D-40 |
| dashboard-A3 | Clients while indexing | D-05 |
| dashboard-A4 | Where the summary is computed | D-10 |
| dashboard-A5 | Open dashboard keeps the daemon alive | D-40 |
| dashboard-A6 | Sculta at run time | D-40 |
| dashboard-A7 | Files sent against files drawn | D-40 |
| dashboard-A8 | Thread ownership and failures | D-40 |
| dashboard-A9 | Feed contract | D-40 |
| dashboard-A10 | Version mismatch and warnings in the TUI | D-06 |
| quality-A1 | The release gate | D-41 |
| quality-A2 | Source of published numbers | D-41 |
| quality-A3 | Agent harness on main | D-41 |
| quality-A4 | Older benchmark scripts | D-42 |
| quality-A5 | Tests of unreached code | D-42 |
| quality-A6 | Which pytest configuration | D-42 |
| quality-A7 | Performance guard and memory figure | D-41 |
| quality-A8 | Native parsers in CI; the jar | D-42 |
| quality-A9 | Platforms and Python versions | D-42 |
| quality-A10 | Contract tests; the real home | D-42 |

## Order of work

1. **Contract tests first.** D-42 (`tests/test_contracts.py`, with tests marked as expected failures where behaviour changes later; single pytest configuration), D-43. Before the next phase: the suite is green and the register script prints 150 ids.
2. **Deletions with no behaviour change.** D-22, D-12, the deletions in D-42. Before the next phase: the suite is green with no test importing a deleted module, and the daemon's command table holds only commands with a caller.
3. **Paths and client.** D-02, D-01, the `ipc.py` part of D-06. Before the next phase: every client reaches one socket from a subfolder and from a symlink.
4. **Protocol 1 and the proxy.** D-06, D-08, D-09, D-07, D-20. Before the next phase: fake-socket tests cover every outcome and the proxy contains no graph code.
5. **Tool layer.** D-11, D-15, D-16, D-17, D-14 (the summary part waits for phase 13). Before the next phase: 15 tools from one table, and no subprocess or tree walk in `mcp_tools`.
6. **Graph store.** D-34, D-35. Before the next phase: the lint test on private access passes and `check_invariants()` exists.
7. **Extraction contract.** D-29, D-36. Before the next phase: every extractor returns an `ExtractionResult` and the accuracy check passes on the Python projects.
8. **Bridge.** D-27, D-28, D-30, D-31, D-32, D-33, D-24. Before the next phase: the incremental-equals-bulk property test and the nine probe tests pass, and the accuracy baseline is recorded again with its difference reviewed.
9. **Daemon ingestion.** D-21, D-18, D-19, D-10. Before the next phase: one ingestion function, a hard cap, and a saved revision and journal.
10. **Storage.** D-39. Before the next phase: the round-trip test passes and no client reads the state file.
11. **What reaches the agent.** D-26, D-23, D-25. Before the next phase: the hook's subprocess contract test passes and the live Claude Code check is recorded; the hook is registered only after that.
12. **Languages and the parser.** D-38, D-37. Before the next phase: the conformance suite passes on every tier, the regex tier and two native parsers are gone, and the Node parser runs as a child with health states.
13. **Launch.** D-03, D-04, D-05. Before the next phase: `install.sh` passes in a temporary home, and the first release tag exists.
14. **Dashboard.** D-40, the rest of D-14. Before the next phase: `overview.py` serves schema 1 and `streamrag/tui` holds client code only.
15. **Prompts.** D-13. Before the next phase: the generated tool table and the static-instructions test pass.
16. **Measurement.** D-41. Before the next phase: the three result files are committed, README numbers are checked against them, and the agent run reports tool-use rate per model.
17. **Guide.** Redraw the Sculta figures (`target`, `compaction`, and the figures of README that changed), remove the expected-failure marks, and run every "Done when" check on this page.
