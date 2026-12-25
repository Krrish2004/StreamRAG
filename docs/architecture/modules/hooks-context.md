# Hooks and context delivered to the agent

A hook is a command that Claude Code runs when a named event happens, such as after an edit. This module holds the
hook scripts and the code that builds text meant to reach the agent without the agent asking for it: the gate that
decided when to add text, the embedding index, the text formatters and the AI session commands. The daemon depends
on it for the edit report that feeds `session_changes` and the `BREAKING` note; nothing else depends on it.

The target design is in [decisions.md](../decisions.md). Sections below named "Today" and "Contracts" describe
version 3.0.0 as it is in the repository. The section "Target design" describes what is decided and not yet built.

| File | What it is today |
|---|---|
| `hooks/hooks.json` | Registers two hooks for Claude Code: `PostToolUse` and `PreCompact` |
| `hooks/scripts/on_file_change.py` | Runs after an edit; reports the file to the daemon, or indexes by itself |
| `hooks/scripts/pre_compact.py` | Runs before compaction; prints a summary of the graph |
| `hooks/scripts/pre_read_context.py` | Not registered. Added context before a file read |
| `hooks/scripts/pre_explore_redirect.py` | Not registered. Answered a search from the graph |
| `hooks/scripts/pre_user_prompt.py` | Not registered. Added context to a user prompt |
| `hooks/hooks.json.v3.bak`, `hooks/scripts/on_file_change.py.v3.bak` | Older copies, tracked by git, read by nothing |
| `streamrag/gating/injection_gate.py`, `feedback.py` | Decided whether and how much context to add |
| `streamrag/embeddings/` (`model.py`, `index.py`, `scorer.py`, `cluster.py`) | Vector index of nodes, an optional extra |
| `streamrag/agent/context_builder.py` | Formats context text |
| `streamrag/daemon.py` (handlers named below) | Daemon side of each hook, and the AI session commands |
| `streamrag/daemon_client.py` | The socket client the hooks use |
| `rust/crates/streamrag-hooks/src/` | A Rust port of the five hook scripts that nothing runs |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-hooks-context-dark.webp">
  <img alt="The target design, which is not built, in six steps. The agent edits a file, the edit hook sends notify_change and waits 2 seconds at most, the daemon reads the file from disk, the journal supplies the broken callers of that file, a note of at most 600 characters is returned, and the model reads it with the edit result. Above the row, three empty blocks next to a cross stand for what is deleted: four hook scripts, gating, embeddings and AI sessions." src="../figures/m-hooks-context-light.webp">
</picture>

The figure shows the target design of D-22 and D-23. None of it is built. What runs today is described next.

## Today

### What is registered

1. `hooks/hooks.json:4-15` registers `PostToolUse` for the tools `Edit`, `Write` and `MultiEdit`. It runs
   `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/on_file_change.py"` with a timeout of 30 seconds.
2. `hooks/hooks.json:16-26` registers `PreCompact`. It runs `pre_compact.py` with a timeout of 20 seconds.
3. No other hook is registered. The three other scripts in `hooks/scripts/` have no entry in `hooks/hooks.json:1-28`.
4. The registration is for Claude Code only. The repository tracks no hook configuration for Codex or Antigravity
   (`git ls-files hooks` lists eight files, and `git grep -l PostToolUse` finds no registration outside `hooks/`).
5. CI byte-compiles `hooks/scripts` and checks that `hooks/hooks.json` parses as JSON
   (`.github/workflows/correctness.yml:35,39`). It checks nothing else about the registration.

### An edit: `on_file_change.py`

1. The script adds `CLAUDE_PLUGIN_ROOT` to the import path when that variable is set
   (`hooks/scripts/on_file_change.py:13-16`).
2. It imports `streamrag.models` and the extractor registry. When the import fails it prints
   `{"systemMessage": "StreamRAG import error: ..."}` and exits 0 (`on_file_change.py:18-24`).
3. It reads the hook payload from standard input and exits 0 when the payload is not JSON, when the tool is not one
   of the three, or when there is no `file_path` (`on_file_change.py:141-155`).
4. It exits 0 when no extractor handles the file (`on_file_change.py:158-165`).
5. It picks the project path: the payload's `project_path`, else `CLAUDE_PROJECT_DIR`, else the payload's `cwd`, else
   the working directory (`on_file_change.py:168-169`).
6. It exits 0 when the real path of the file is outside the real path of the project (`on_file_change.py:180-181`).
7. **Daemon path.** It calls `ensure_daemon` (`on_file_change.py:186`). That starts a daemon when none is alive and
   waits up to `START_WAIT_SECONDS`, 15 seconds, for its socket (`streamrag/daemon_client.py:30,86-104`). It then
   sends `process_change` with a timeout of 8 seconds (`on_file_change.py:187-193`). When the start fails,
   `ensure_daemon` returns false and the script continues to the fallback (`on_file_change.py:186,206`).
8. It prints the daemon's reply only when the reply's `systemMessage` contains the text `BREAKING`. Otherwise it
   prints `{}` (`on_file_change.py:194-201`).
9. Any exception on the daemon path is discarded, and so is a missing reply; both continue to the fallback
   (`on_file_change.py:194,202-206`). `send_request` returns `None` on a socket error or timeout
   (`streamrag/daemon_client.py:148-149`).
10. **Fallback path.** `_fallback_process_change` loads the saved project graph when it is not stale, else a
    per-session graph, else an empty bridge (`on_file_change.py:43-48`). It sets three private fields of the bridge
    (`on_file_change.py:51-67`).
    When the graph is empty it indexes up to `STREAMRAG_MAX_FILES` files, default 200 and never more than 2000, for
    at most 7 seconds (`on_file_change.py:71-102`). It applies the edit (`on_file_change.py:114-115`) and writes the
    project state file (`on_file_change.py:119`). That is the file `~/.claude/streamrag/graph_<id>.json`, the same
    file the daemon saves (`streamrag/storage/memory.py:196-221`).
11. The fallback returns a `systemMessage` that starts with `StreamRAG: BREAKING` when a removed node had callers
    (`on_file_change.py:127-135`). Otherwise it returns `{}` (`on_file_change.py:123-124,137`).

### The daemon's side: `handle_process_change`

1. The handler returns `{}` when no extractor handles the file (`streamrag/daemon.py:814-815`).
2. It runs `_cleanup_deleted_files`, which checks for deleted files on calls 1, 11, 21 and so on
   (`daemon.py:822,597-601`; `CLEANUP_MODULO` at `daemon.py:106`).
3. It reads the new text from disk with no size check (`daemon.py:826,878-888`). The reader used by the other paths
   skips files over `MAX_FILE_BYTES` (`daemon.py:523-531`).
4. It classifies the edit by comparing the new text with the text the daemon holds. Text that is equal is tier
   `BUFFER_ONLY` (`daemon.py:629-630`). An edit that changes at most one line and changes the length of the file by
   at most one character is tier `TOKEN` (`daemon.py:637,652-657`). A rename to a name of the same length is such an
   edit. Both tiers are put in a buffer and the handler returns `{}` (`daemon.py:831-832,900-910`). A loop applies
   the buffer later through `_apply_content`, and skips it when the file's hash is already current
   (`daemon.py:1706-1731`). `_apply_content` builds no message (`daemon.py:533-547`).
5. The file watcher and the catch-up before a tool call apply edits through `_apply_content` as well
   (`daemon.py:1644-1648,761-778,1796`). When one of them ran first, the daemon already holds the new text, so the
   hook's request is tier `BUFFER_ONLY` and returns `{}` at step 4. A test in a temporary home confirmed this: a
   deletion of a called function applied by the watcher scan first gave `{}` and no `session_changes` entry.
6. Otherwise it applies the change through the bridge (`daemon.py:835,915-928`). When the bridge returns no
   operations the handler returns `{}` (`daemon.py:836-837`).
7. It builds the message `StreamRAG: N ops`. When removed nodes had callers it adds ` | BREAKING: ` and one item
   `name removed (used by a, b, c)` per node, joined by `; `, with at most three callers each. It adds
   ` | WARNINGS: ...` only when `STREAMRAG_PROACTIVE` is set in the daemon's environment
   (`daemon.py:930-963`; `MAX_CALLERS_DISPLAY` at `daemon.py:99`).
8. It appends `{file, ops, type}` to `self._session_changes` (`daemon.py:851-859`). This is the only place that list
   grows (`grep -rn "_session_changes" streamrag` finds one `append`, at `daemon.py:855`). The MCP tool
   `session_changes` reads the list through the command `get_session_changes`
   (`streamrag/mcp_tools/tracking.py:32-36`; `daemon.py:1456-1458`).
9. It returns `{"systemMessage": msg}` (`daemon.py:865`).

A rename produces no `BREAKING` text: the text is built only for `remove_node` operations that carry `had_callers`
(`daemon.py:958`; `on_file_change.py:129`; `docs/architecture/README.md:62-63`).

### Compaction: `pre_compact.py`

1. The script picks the project path the same way as the edit hook (`hooks/scripts/pre_compact.py:75-76`).
2. When a daemon is alive it sends `get_compact_summary` with a timeout of 8 seconds and prints a reply that has a
   `systemMessage` (`pre_compact.py:79-90`). It does not start a daemon.
3. Otherwise it loads the saved graph and builds the same summary itself (`pre_compact.py:23-65,96-98`).
4. The daemon's handler writes node, edge and file counts, a count per node type, and the first ten links between
   files in iteration order (`daemon.py:1416-1454`; `MAX_CROSS_FILE_DEPS_DISPLAY` at `daemon.py:97`).
5. Claude Code discards this output (`docs/architecture/README.md:186`).
6. The script's docstring describes a `Stop` hook that shuts the daemon down (`pre_compact.py:2-5`). The script is
   registered as `PreCompact` and sends no shutdown (`pre_compact.py:89`).

### Scripts and commands that nothing runs

Commit `d46e0d4e` (2026-02-21, "remove push-based injection hooks, keep silent graph update + context survival")
removed three registrations and kept the scripts.

| Script | Daemon command it sends | Daemon handler |
|---|---|---|
| `pre_read_context.py:207-215` | `get_read_context` | `daemon.py:986-1042` |
| `pre_explore_redirect.py:160-168` | `classify_query` | `daemon.py:1109-1124` |
| `pre_user_prompt.py:304-311` | `classify_user_prompt` | `daemon.py:1204-1248` |

The handlers are still in the daemon's command table (`daemon.py:1742-1744`). `pre_read_context.py` also writes one
state file per session under `~/.claude/streamrag/session_state/`, named with the session id as received
(`pre_read_context.py:46-51,62-67`). `pre_user_prompt.py` uses the same folder and the same naming
(`pre_user_prompt.py:44-54`).

- **Gating.** `InjectionGate` scores a file by its links to other files and picks `hub`, `mini` or silence
  (`streamrag/gating/injection_gate.py:100-156`). It classifies a prompt by embeddings, then by regular expressions
  (`injection_gate.py:158-178`). The daemon imports it at load (`daemon.py:50`) and uses it only in the two handlers
  above (`daemon.py:1018,1223`). `FeedbackTracker.check_usage` is documented as a placeholder that no hook calls
  (`streamrag/gating/feedback.py:30-37`).
- **Embeddings.** `streamrag/embeddings/model.py:18-20` names the model, its 768 dimensions and a cache folder under
  `~/.claude/streamrag/models`. The package is an optional extra (`pyproject.toml:36`). The launcher's dependency
  list does not contain it (`scripts/launch.py:23-31`), so `HAS_EMBEDDINGS` is false in the environment the launcher
  builds (`daemon.py:54-63`). The index is requested only from `_try_impact_context` and `_try_cluster_context`
  (`daemon.py:1260,1287`), which only `handle_classify_user_prompt` calls (`daemon.py:1231,1237`).
- **Context builder.** `streamrag/agent/context_builder.py` has seven public functions
  (`context_builder.py:12,57,119,267,286,378,452`). One has a caller outside this module: `format_graph_summary`
  (`streamrag/smart_query.py:367-368`). The others are called from the handlers above and the unregistered scripts
  (`daemon.py:51,1100`; `pre_read_context.py:134,138`; `pre_user_prompt.py:194,241,262`).
- **AI sessions.** The daemon has `start_session` and `complete_session` (`daemon.py:1493-1529,1747-1748`) and the
  client has helpers for both (`streamrag/daemon_client.py:154-169`). No other file under `streamrag/`, `scripts/` or
  `hooks/` calls the helpers. The client sends `proposed_changes` (`daemon_client.py:167-168`); the handler passes
  only the session id (`daemon.py:1511`), so the conflict check never runs
  (`streamrag/v2/versioned_graph.py:292-293`).
- **Old copies.** `hooks/hooks.json.v3.bak:10` runs `${CLAUDE_PLUGIN_ROOT}/bin/streamrag hook pre-read-context`.
  `bin/streamrag:4` starts `scripts/launch.py`, and `streamrag/cli.py` has no `hook` command. The Rust port is
  `rust/crates/streamrag-hooks/src/` (one `.rs` file per hook, and `lib.rs`); `hooks/hooks.json:10,21` runs the Python
  scripts.

## Contracts

What other modules rely on today.

| Contract | Detail | Where |
|---|---|---|
| Hook registration | Two events; the command line is `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/<name>.py"` | `hooks/hooks.json:4-26` |
| Hook input | JSON on standard input with `tool_name`, `tool_input.file_path`, `session_id`, `cwd` | `on_file_change.py:142-153,168-169,192` |
| Hook output | Standard output is empty on an early exit, else one JSON object: `{}` or `{"systemMessage": text}`. The exit code is 0 in every case | `on_file_change.py:22-24,145-181,196-208` |
| Daemon command `process_change` | Request fields `file_path`, `abs_file_path`, `project_path`, `session_id`; reply `{}` or `{"systemMessage": text}` | `on_file_change.py:187-193`; `daemon.py:808-865` |
| Note text | Contains the word `BREAKING`; the hook filters on that word | `daemon.py:941`; `on_file_change.py:197` |
| Source of `session_changes` | Only `process_change` requests add entries `{file, ops, type}` | `daemon.py:855-859`; `mcp_tools/tracking.py:32-36` |
| Daemon command `get_compact_summary` | Reply `{}` or `{"systemMessage": text}` | `daemon.py:1416-1454` |
| State file | The fallback writes `~/.claude/streamrag/graph_<id>.json`, where the id is `sha256(abspath)[:12]` | `storage/memory.py:191-221`; `on_file_change.py:119` |
| Project identity | The hook's project path must hash to the same id as the MCP server's, which uses `--path`, else `CLAUDE_PROJECT_DIR`, else the working directory | `on_file_change.py:168-169`; `streamrag/cli.py:20-28`; `daemon.py:191` |
| Client functions | `ensure_daemon`, `send_request`, `_is_daemon_alive` | `daemon_client.py:44,99,107` |

## Failure behaviour

| Situation | Today | Target design |
|---|---|---|
| No daemon is running when an edit happens | The hook starts one and waits up to 15 s; when the start fails it indexes by itself (`on_file_change.py:186,206`; `daemon_client.py:30,86-104`) | The hook never starts a daemon. It exits 0 with empty output (D-23). The next daemon ingests the file through its first index, its watcher or its catch-up (D-18) |
| The daemon does not reply in time | After 8 s the hook indexes by itself and writes the state file (`on_file_change.py:193,206,119`) | One request with a 2 s budget, a design constant; then exit 0 with empty output. No fallback exists (D-23) |
| `streamrag` cannot be imported | The hook prints a `systemMessage` with the import error (`on_file_change.py:21-24`) | Exit 0 with empty output on every failure (D-23) |
| The payload is not JSON | Exit 0, no output (`on_file_change.py:141-145`) | Exit 0 with empty output (D-23) |
| The file is outside the project | The hook exits 0 (`on_file_change.py:180-181`); the daemon handler has no such check (`daemon.py:808-837`) | The hook skips it (D-23) and `ingest` refuses it (D-18) |
| The file is larger than 1 MB | The hook path reads it whole (`daemon.py:878-888`) | `ingest` skips it on every path (D-18) |
| The edit changes at most one line and the file's length by at most one character | Buffered; no note and no `session_changes` entry (`daemon.py:831-832,652-657`) | Debouncing is deleted; the edit is ingested like any other (D-18) |
| The watcher or the catch-up applied the edit first | The text is equal, so the request is buffered: no note and no entry (`daemon.py:629-630,831-832`) | The daemon returns the journal entries for that file with breaking items not yet returned to a hook, whoever applied the edit (D-23) |
| A called function is renamed | No note (`daemon.py:958`) | A breaking entry with reason `renamed` (D-24) |
| A file with called functions is removed | No note; the daemon removes the file's nodes and builds no message (`daemon.py:609-613,1661-1665`) | A breaking entry with reason `file_removed` (D-24) |
| The agent has no hooks (Codex, Antigravity) | No note, and `session_changes` stays empty (`hooks/hooks.json:4-26`; `daemon.py:855`) | Journal entries are written on every path (D-18); a `broken_callers` notice rides on the next tool answer (D-26) |
| The context is compacted | The summary is printed and Claude Code discards it (`pre_compact.py:87-88`; `docs/architecture/README.md:186`) | Nothing is added at compaction. The graph and the journal stay in the daemon; the proxy keeps `base_revision` (D-25) |
| The note does not reach the model in a live Claude Code session | No test or record in the repository shows the note in the model's context (`tests/test_hooks.py:308-309` tests the bridge, not the script) | The hook is registered only with a recorded live session that shows the note. When that check fails the hook is removed from `hooks.json` and D-26 is the only channel (D-23) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| The note is printed as top-level `systemMessage`, the same field whose `PreCompact` output is discarded | `on_file_change.py:135,196-198`; `daemon.py:865`; `docs/architecture/README.md:186` | High | D-23 |
| The fallback is a second writer of the daemon's state file, with a graph of at most 200 files by default | `on_file_change.py:73-74,119`; `storage/memory.py:196-221` | High | D-23 |
| The hook's waits add up to its own limit: 15 s to start a daemon, 8 s for the reply, 7 s of indexing, against a timeout of 30 s, before loading and saving are counted | `daemon_client.py:30`; `on_file_change.py:193,91`; `hooks/hooks.json:11` | Medium | D-23 |
| The fallback sets private fields of the bridge | `on_file_change.py:51-67` | Low | D-23 |
| An import error is shown to the user as a `systemMessage` on every edit | `on_file_change.py:21-24` | Low | D-23 |
| Notes and `session_changes` entries exist only on the hook path; edits applied by the watcher or the catch-up record nothing | `daemon.py:855,533-547` | High | D-18 |
| Whether a note appears depends on which path applied the edit first | `daemon.py:629-630,831-832,1644-1648,761-778` | High | D-23 |
| An edit of at most one line that changes the file's length by at most one character is debounced and loses its note and its entry | `daemon.py:831-832,652-657,1706-1714` | Medium | D-18 |
| The hook path has no size limit, no ignore check and no containment check in the daemon | `daemon.py:814,878-888` against `daemon.py:523-531` | Medium | D-18 |
| `_session_changes` is an unbounded list held only in memory | `daemon.py:293,855` | Low | D-18 |
| A rename of a called function gives no note | `daemon.py:958`; `on_file_change.py:129` | High | D-24 |
| Agents other than Claude Code have no channel for the note | `hooks/hooks.json:4-26` | High | D-26 |
| The `PreCompact` hook has no effect, its summary logic exists twice, and its docstring describes another hook | `hooks/hooks.json:16-26`; `pre_compact.py:2-5,23-65`; `daemon.py:1416-1454` | Medium | D-25 |
| Three hook scripts and three daemon commands have no registered caller | `hooks/hooks.json:4-26`; `daemon.py:1742-1744` | Medium | D-22 |
| `get_read_context` matches paths by substring and returns the first hit in set order | `daemon.py:1054-1057` | Low | D-22 |
| `_execute_command` redirects the process-wide standard output inside the daemon | `daemon.py:1479-1481` | Low | D-22 |
| The gate is imported at daemon load and used only by unreached handlers | `daemon.py:50,1018,1223` | Low | D-22 |
| Embeddings are never installed by the launcher and are reached only from an unreached handler | `scripts/launch.py:23-31`; `pyproject.toml:36`; `daemon.py:1260,1287` | Medium | D-22 |
| A cached embedding file is loaded without a check that it matches the graph, and the index is built on the event loop | `daemon.py:399-410` | Low | D-22 |
| AI session commands have no caller, and `proposed_changes` is sent and ignored | `daemon_client.py:154-169`; `daemon.py:1511` | Low | D-22 |
| Per-session state files are named with an unchecked session id, and no code under `hooks/`, `streamrag/` or `scripts/` removes them | `pre_read_context.py:46-51,62-67`; `pre_user_prompt.py:44-54` | Low | D-22 |
| Two `.bak` files are tracked and name commands that no longer exist | `hooks/hooks.json.v3.bak:10`; `bin/streamrag:4` | Low | D-22 |
| A Rust port of all five hooks is tracked and nothing runs it | `rust/crates/streamrag-hooks/src/`; `hooks/hooks.json:10,21` | Low | D-22 |
| `context_builder.py` has one live caller, in the old query stack | `streamrag/smart_query.py:367-368` | Low | D-12 |
| The live hooks, the unregistered hooks and the MCP server pick the project by three rules, and the id hashes `abspath` | `on_file_change.py:168-169`; `pre_read_context.py:205`; `streamrag/cli.py:20-28`; `daemon.py:191` | High | D-02 |
| The `WARNINGS` part of the message depends on `STREAMRAG_PROACTIVE` in the daemon's environment, and the hook prints the message only when it contains `BREAKING` | `daemon.py:944`; `on_file_change.py:197` | Low | D-02 |
| No test runs either registered script; the `PreCompact` test rebuilds the summary inside the test | `tests/test_hooks.py:240-241,308-309` | Medium | D-23, D-42 |
| CI checks only that the hook scripts compile and that `hooks.json` parses | `.github/workflows/correctness.yml:35,39` | Low | D-25, D-42 |

## Target design

Nothing in this section is built.

**Files.**

- `hooks/hooks.json` keeps one entry: `PostToolUse` on `Edit|Write|MultiEdit`, timeout 5 s, running
  `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/on_file_change.py"` (D-23, D-25).
- `hooks/scripts/on_file_change.py` is rewritten to about 40 lines and imports only `streamrag.paths` and
  `streamrag.ipc` (D-23). Both are new modules: `streamrag/paths.py` (new, D-02) and `streamrag/ipc.py` (new, D-06).
- The module has no other file. The daemon side is the command `notify_change`, which calls `ingest(rel_path)` in
  `streamrag/daemon/ingest.py` (new) (D-18, D-21, D-22).

**What the hook does.** It resolves the project with `resolve_project` from `streamrag/paths.py` (new) (D-02, D-23). It
skips a path outside the project (D-23). It sends one `notify_change {path}` with a 2 s budget, a design constant
(D-23). It exits 0 with empty output on every failure (D-23). It never starts a daemon, never loads or saves a graph,
and has no fallback (D-23).

**What the daemon does with `notify_change`.** It ingests the file when its hash differs (D-23), under the same
rules as every other path: inside the project, a supported extension, not ignored by git, at most 1 MB, under the cap
(D-18). It then returns every journal entry for that file that has breaking items not yet returned to a hook, so the
note does not depend on who applied the edit first (D-23). The journal is a list of applied changes, each stamped
with the graph's revision; it is a ring of 500 entries, a design constant, saved with the graph (D-18).

**Public surface.**

- Hook output for a reply with breaking items, exactly:
  `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": <text>}}` (D-23).
- The text is at most 600 characters, a design constant. It lists up to three callers with file and line per item,
  then "and N more: session_changes" (D-23). The daemon writes the text; the hook holds no copy of it (D-23).
- Any other reply, and every failure, gives empty output and exit code 0 (D-23).
- What counts as breaking: after the change is applied, a link from another definition points at a name that no
  longer exists. Deleting an entity, renaming it and removing its file are treated alike, with reasons `removed`,
  `renamed` and `file_removed` (D-24).
- The request uses wire protocol 1 through `streamrag/ipc.py` (new), which replaces `streamrag/daemon_client.py`
  (D-06).

**State it owns.** None. The hook writes no file (D-23). The change record is the daemon's journal (D-18).
`base_revision` and `seen_revision` live in the proxy's process memory (D-25, D-26).

**Limits.** Hook timeout 5 s; request budget 2 s; note at most 600 characters; up to three callers per item; script
under 60 lines by the check in D-23. The 2 s and the 600 characters are design constants (D-23).

**Ship gate.** The hook is registered only with a recorded live Claude Code session that shows the note in the
model's context. When that check fails, the hook is removed from `hooks.json` and D-26 is the only channel (D-23).

**The second channel.** Each `call_tool` request carries `seen_revision`. When the journal holds entries after that
revision with breaking items, the reply carries one `broken_callers` notice: "N callers reference names removed or
renamed since revision R: session_changes" (D-26). This serves agents with no hooks and sessions where the hook was
missed (D-26). It belongs to the daemon and the proxy, not to this module.

**Compaction.** Nothing is injected at compaction and nothing is restored after it. No `SessionStart` hook is added
(D-25). `session_changes` with no argument means "since this agent session began", because the proxy keeps
`base_revision` outside the agent's context (D-18, D-25).

**Deleted.**

| What | Decision |
|---|---|
| `pre_read_context.py`, `pre_explore_redirect.py`, `pre_user_prompt.py`, `pre_compact.py`, both `.v3.bak` files | D-22 |
| The `PreCompact` entry in `hooks.json` and the command `get_compact_summary` | D-25 |
| The fallback in `on_file_change.py` and the daemon start from the hook | D-23 |
| Daemon commands `get_read_context`, `classify_query`, `classify_user_prompt`, `get_session_changes`, `start_session`, `complete_session`, and `_execute_command` | D-22 |
| The command `process_change`; the daemon's command table is exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change` | D-22 |
| `_process_file_change`, `_apply_content`, `_cleanup_deleted_files`, `_session_changes`, and all hook-path debouncing | D-18 |
| `streamrag/gating/`, `streamrag/embeddings/` and its extra, the embedding index code in the daemon | D-22 |
| The client helpers for sessions, and `daemon_client.py` itself | D-22, D-06 |
| `streamrag/agent/`, with `streamrag/classify.py` and `scripts/query_graph.py` | D-12 |
| The `rust/` workspace and per-session state files | D-22 |
| `STREAMRAG_PROACTIVE` and `STREAMRAG_CONTEXT_BUDGET`, with their code | D-02 |
| Every test of deleted code, in the same change | D-42 |

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| hooks-context-A1 | Are the three unregistered push hooks finished or removed? | They are deleted with their tests and the daemon commands they call. | D-22 |
| hooks-context-A2 | Are embeddings kept? | `streamrag/embeddings/` and its extra are deleted. `scope_task` ranks by keywords only (D-17). | D-22 |
| hooks-context-A3 | What replaces the `PreCompact` hook? | Nothing is injected at compaction; the entry, the script and `get_compact_summary` are deleted and no `SessionStart` hook is added. | D-25 |
| hooks-context-A4 | Which channel carries the `BREAKING` note? | `hookSpecificOutput.additionalContext` of the `PostToolUse` hook, with text written by the daemon. | D-23 |
| hooks-context-A5 | Is a rename breaking? | Yes: deleting, renaming and removing a file are treated alike whenever a link from another definition is left pointing at a missing name. | D-24 |
| hooks-context-A6 | What does the hook do when the daemon is slow or absent? | It sends one request with a 2 s budget, never starts a daemon, and exits 0 with empty output. | D-23 |
| hooks-context-A7 | Is the edit hook needed at all? | It stays as a thin notifier only with a recorded live session that shows the note in the model's context; when that check fails it is removed. | D-23 |
| hooks-context-A8 | Who owns the record of what changed? | The daemon's journal, appended by `ingest` on every path and saved with the graph. | D-18 |
| hooks-context-A9 | Are the AI session commands finished or removed? | `start_session`, `complete_session` and their client helpers are deleted. | D-22 |
| hooks-context-A10 | What happens to the `.bak` files, the Rust port and old settings? | They are deleted; git history is the archive. | D-22 |

## How to check

Each check comes from the "Done when" of a decision. All of them fail today.

1. D-23: a subprocess test runs `hooks/scripts/on_file_change.py` with a recorded payload against a fake socket. With
   no socket it exits 0 with empty standard output in under 3 s.
2. D-23: for a breaking reply, standard output equals
   `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": <text>}}` and the text is at most 600
   characters.
3. D-23: the state directory is unchanged byte for byte after a run with no daemon.
4. D-23: `wc -l hooks/scripts/on_file_change.py` prints a number under 60.
5. D-23: the recorded live Claude Code check is linked from `decisions.md`.
6. D-25: `python3 -c "import json;h=json.load(open('hooks/hooks.json'))['hooks'];assert list(h)==['PostToolUse']"`
   passes.
7. D-25: `ls hooks/scripts/pre_compact.py` fails.
8. D-25: a proxy test asserts `session_changes` is sent with the `base_revision` captured at the first ping.
9. D-22: `ls streamrag/v2 streamrag/gating streamrag/embeddings rust hooks/scripts/pre_*.py` fails for every path.
10. D-22: `git ls-files | grep -c "\.bak$"` prints 0.
11. D-22: a test asserts the daemon's command table equals `ping`, `shutdown`, `call_tool`, `dashboard`,
    `notify_change`.
12. D-18: one edit delivered by the watcher, the catch-up and the hook in every order gives one journal entry.
13. D-18: an edit applied by the watcher appears in `session_changes` for a client with no hook.
14. D-18: a hook request for `../outside.py`, an ignored file or a 2 MB file changes nothing.
15. D-18: `grep -rn "_apply_content\|_process_file_change\|_graph_revision\|_session_changes\|DebounceTier" streamrag`
    is empty.
16. D-24: renaming `foo` to `bar` with a caller gives one breaking entry with reason `renamed` that names the caller
    with file and line.
17. D-24: removing the file of a called function gives reason `file_removed`.
18. D-26: a daemon test deletes a called function through the watcher path; the next `call_tool` for an unrelated
    tool carries `broken_callers` once and a second call does not.
19. D-02: a test calls `resolve_project` from `repo/`, `repo/sub`, a symlink to `repo` and a hook payload, and gets
    one id.
20. D-12: `grep -rn "ask_graph\|query_graph\|execute_query" streamrag hooks commands skills agents` is empty.
21. D-42: `python -m pytest tests/test_contracts.py -q` passes (`tests/test_contracts.py` is new), with one named
    test for the hook's output shape and
    one each for `BREAKING` on delete, rename and file removal.
22. D-42: no collected test imports a deleted module.
23. D-41: `benchmarks/results/agent.json` (new) holds `tool_use_rate`, `score`, `input_tokens` and
    `tool_result_tokens` per
    model, from a harness that includes one edit task that deletes a called function.
