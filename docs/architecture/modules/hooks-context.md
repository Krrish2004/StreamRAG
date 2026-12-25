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
  <img alt="The target design, which is not built, in six steps. The agent edits a file, the edit hook sends notify_change and waits 2 seconds at most, the daemon reads the file from disk, the journal supplies the newest entry for that file when it is at most 5 seconds old, a note of at most 600 characters is returned, and the model reads it with the edit result once the check of D-23 passed. Above the row, three empty blocks next to a cross stand for what is deleted: four hook scripts, gating, embeddings and AI sessions." src="../figures/m-hooks-context-light.webp">
</picture>

The figure shows the target design of D-22 and D-23. None of it is built. The last step exists only when the ship
gate of D-23 passed; when it failed, the hook is deleted and the notice of D-26 is the only channel. What runs today
is described next.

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
   `{"systemMessage": "StreamRAG import error: ..."}` and exits 0 (`hooks/scripts/on_file_change.py:18-24`).
3. It reads the hook payload from standard input and exits 0 when the payload is not JSON, when the tool is not one
   of the three, or when there is no `file_path` (`hooks/scripts/on_file_change.py:141-155`).
4. It exits 0 when no extractor handles the file (`hooks/scripts/on_file_change.py:158-165`).
5. It picks the project path: the payload's `project_path`, else `CLAUDE_PROJECT_DIR`, else the payload's `cwd`, else
   the working directory (`hooks/scripts/on_file_change.py:168-169`).
6. It exits 0 when the real path of the file is outside the real path of the project (`hooks/scripts/on_file_change.py:180-181`).
7. **Daemon path.** It calls `ensure_daemon` (`hooks/scripts/on_file_change.py:186`). That starts a daemon when none is alive and
   waits up to `START_WAIT_SECONDS`, 15 seconds, for its socket (`streamrag/daemon_client.py:30,86-104`). It then
   sends `process_change` with a timeout of 8 seconds (`hooks/scripts/on_file_change.py:187-193`). When the start fails,
   `ensure_daemon` returns false and the script continues to the fallback (`hooks/scripts/on_file_change.py:186,206`).
8. It prints the daemon's reply only when the reply's `systemMessage` contains the text `BREAKING`. Otherwise it
   prints `{}` (`hooks/scripts/on_file_change.py:194-201`).
9. Any exception on the daemon path is discarded, and so is a missing reply; both continue to the fallback
   (`hooks/scripts/on_file_change.py:194,202-206`). `send_request` returns `None` on a socket error or timeout
   (`streamrag/daemon_client.py:148-149`).
10. **Fallback path.** `_fallback_process_change` loads the saved project graph when it is not stale, else a
    per-session graph, else an empty bridge (`hooks/scripts/on_file_change.py:43-48`). It sets three private fields of the bridge
    (`hooks/scripts/on_file_change.py:51-67`).
    When the graph is empty it indexes up to `STREAMRAG_MAX_FILES` files, default 200 and never more than 2000, for
    at most 7 seconds (`hooks/scripts/on_file_change.py:71-102`). It applies the edit (`hooks/scripts/on_file_change.py:114-115`) and writes the
    project state file (`hooks/scripts/on_file_change.py:119`). That is the file `~/.claude/streamrag/graph_<id>.json`, the same
    file the daemon saves (`streamrag/storage/memory.py:196-221`).
11. The fallback returns a `systemMessage` that starts with `StreamRAG: BREAKING` when a removed node had callers
    (`hooks/scripts/on_file_change.py:127-135`). Otherwise it returns `{}` (`hooks/scripts/on_file_change.py:123-124,137`).

### The daemon's side: `handle_process_change`

1. The handler returns `{}` when no extractor handles the file (`streamrag/daemon.py:814-815`).
2. It runs `_cleanup_deleted_files`, which checks for deleted files on calls 1, 11, 21 and so on
   (`streamrag/daemon.py:822,597-601`; `CLEANUP_MODULO` at `streamrag/daemon.py:106`).
3. It reads the new text from disk with no size check (`streamrag/daemon.py:826,878-888`). The reader used by the other paths
   skips files over `MAX_FILE_BYTES` (`streamrag/daemon.py:523-531`).
4. It classifies the edit by comparing the new text with the text the daemon holds. Text that is equal is tier
   `BUFFER_ONLY` (`streamrag/daemon.py:629-630`). An edit that changes at most one line and changes the length of the file by
   at most one character is tier `TOKEN` (`streamrag/daemon.py:637,652-657`). A rename to a name of the same length is such an
   edit. Both tiers are put in a buffer and the handler returns `{}` (`streamrag/daemon.py:831-832,900-910`). A loop applies
   the buffer later through `_apply_content`, and skips it when the file's hash is already current
   (`streamrag/daemon.py:1706-1731`). `_apply_content` builds no message (`streamrag/daemon.py:533-547`).
5. The file watcher and the catch-up before a tool call apply edits through `_apply_content` as well
   (`streamrag/daemon.py:1644-1648,761-778,1796`). When one of them ran first, the daemon already holds the new text, so the
   hook's request is tier `BUFFER_ONLY` and returns `{}` at step 4. A test in a temporary home confirmed this: a
   deletion of a called function applied by the watcher scan first gave `{}` and no `session_changes` entry.
6. Otherwise it applies the change through the bridge (`streamrag/daemon.py:835,915-928`). When the bridge returns no
   operations the handler returns `{}` (`streamrag/daemon.py:836-837`).
7. It builds the message `StreamRAG: N ops`. When removed nodes had callers it adds ` | BREAKING: ` and one item
   `name removed (used by a, b, c)` per node, joined by `; `, with at most three callers each. It adds
   ` | WARNINGS: ...` only when `STREAMRAG_PROACTIVE` is set in the daemon's environment
   (`streamrag/daemon.py:930-963`; `MAX_CALLERS_DISPLAY` at `streamrag/daemon.py:99`).
8. It appends `{file, ops, type}` to `self._session_changes` (`streamrag/daemon.py:851-859`). This is the only place that list
   grows (`grep -rn "_session_changes" streamrag` finds one `append`, at `streamrag/daemon.py:855`). The MCP tool
   `session_changes` reads the list through the command `get_session_changes`
   (`streamrag/mcp_tools/tracking.py:32-36`; `streamrag/daemon.py:1456-1458`).
9. It returns `{"systemMessage": msg}` (`streamrag/daemon.py:865`).

A rename produces no `BREAKING` text: the text is built only for `remove_node` operations that carry `had_callers`
(`streamrag/daemon.py:958`; `hooks/scripts/on_file_change.py:129`; `docs/architecture/README.md`, "What happens when a file changes").

### Compaction: `pre_compact.py`

1. The script picks the project path the same way as the edit hook (`hooks/scripts/pre_compact.py:75-76`).
2. When a daemon is alive it sends `get_compact_summary` with a timeout of 8 seconds and prints a reply that has a
   `systemMessage` (`hooks/scripts/pre_compact.py:79-90`). It does not start a daemon.
3. Otherwise it loads the saved graph and builds the same summary itself (`hooks/scripts/pre_compact.py:23-65,96-98`).
4. The daemon's handler writes node, edge and file counts, a count per node type, and the first ten links between
   files in iteration order (`streamrag/daemon.py:1416-1454`; `MAX_CROSS_FILE_DEPS_DISPLAY` at `streamrag/daemon.py:97`).
5. Claude Code discards this output (`docs/architecture/README.md`, "Code that nothing uses yet").
6. The script's docstring describes a `Stop` hook that shuts the daemon down (`hooks/scripts/pre_compact.py:2-5`). The script is
   registered as `PreCompact` and sends no shutdown (`hooks/scripts/pre_compact.py:89`).

### Scripts and commands that nothing runs

Commit `d46e0d4e` (2026-02-21, "remove push-based injection hooks, keep silent graph update + context survival")
removed three registrations and kept the scripts.

| Script | Daemon command it sends | Daemon handler |
|---|---|---|
| `hooks/scripts/pre_read_context.py:207-215` | `get_read_context` | `streamrag/daemon.py:986-1042` |
| `hooks/scripts/pre_explore_redirect.py:160-168` | `classify_query` | `streamrag/daemon.py:1109-1124` |
| `hooks/scripts/pre_user_prompt.py:304-311` | `classify_user_prompt` | `streamrag/daemon.py:1204-1248` |

The handlers are still in the daemon's command table (`streamrag/daemon.py:1742-1744`). `pre_read_context.py` also writes one
state file per session under `~/.claude/streamrag/session_state/`, named with the session id as received
(`hooks/scripts/pre_read_context.py:46-51,62-67`). `pre_user_prompt.py` uses the same folder and the same naming
(`hooks/scripts/pre_user_prompt.py:44-54`).

- **Gating.** `InjectionGate` scores a file by its links to other files and picks `hub`, `mini` or silence
  (`streamrag/gating/injection_gate.py:100-156`). It classifies a prompt by embeddings, then by regular expressions
  (`streamrag/gating/injection_gate.py:158-178`). The daemon imports it at load (`streamrag/daemon.py:50`) and uses it only in the two handlers
  above (`streamrag/daemon.py:1018,1223`). `FeedbackTracker.check_usage` is documented as a placeholder that no hook calls
  (`streamrag/gating/feedback.py:30-37`).
- **Embeddings.** `streamrag/embeddings/model.py:18-20` names the model, its 768 dimensions and a cache folder under
  `~/.claude/streamrag/models`. The package is an optional extra (`pyproject.toml:36`). The launcher's dependency
  list does not contain it (`scripts/launch.py:23-31`), so `HAS_EMBEDDINGS` is false in the environment the launcher
  builds (`streamrag/daemon.py:54-63`). The index is requested only from `_try_impact_context` and `_try_cluster_context`
  (`streamrag/daemon.py:1260,1287`), which only `handle_classify_user_prompt` calls (`streamrag/daemon.py:1231,1237`).
- **Context builder.** `streamrag/agent/context_builder.py` has seven public functions
  (`streamrag/agent/context_builder.py:12,57,119,267,286,378,452`). One has a caller outside this module: `format_graph_summary`
  (`streamrag/smart_query.py:367-368`). The others are called from the handlers above and the unregistered scripts
  (`streamrag/daemon.py:51,1100`; `hooks/scripts/pre_read_context.py:134,138`; `hooks/scripts/pre_user_prompt.py:194,241,262`).
- **AI sessions.** The daemon has `start_session` and `complete_session` (`streamrag/daemon.py:1493-1529,1747-1748`) and the
  client has helpers for both (`streamrag/daemon_client.py:154-169`). No other file under `streamrag/`, `scripts/` or
  `hooks/` calls the helpers. The client sends `proposed_changes` (`streamrag/daemon_client.py:167-168`); the handler passes
  only the session id (`streamrag/daemon.py:1511`), so the conflict check never runs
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
| Hook input | JSON on standard input with `tool_name`, `tool_input.file_path`, `session_id`, `cwd` | `hooks/scripts/on_file_change.py:142-153,168-169,192` |
| Hook output | Standard output is empty on an early exit, else one JSON object: `{}` or `{"systemMessage": text}`. The exit code is 0 in every case | `hooks/scripts/on_file_change.py:22-24,145-181,196-208` |
| Daemon command `process_change` | Request fields `file_path`, `abs_file_path`, `project_path`, `session_id`; reply `{}` or `{"systemMessage": text}` | `hooks/scripts/on_file_change.py:187-193`; `streamrag/daemon.py:808-865` |
| Note text | Contains the word `BREAKING`; the hook filters on that word | `streamrag/daemon.py:941`; `hooks/scripts/on_file_change.py:197` |
| Source of `session_changes` | Only `process_change` requests add entries `{file, ops, type}` | `streamrag/daemon.py:855-859`; `streamrag/mcp_tools/tracking.py:32-36` |
| Daemon command `get_compact_summary` | Reply `{}` or `{"systemMessage": text}` | `streamrag/daemon.py:1416-1454` |
| State file | The fallback writes `~/.claude/streamrag/graph_<id>.json`, where the id is `sha256(abspath)[:12]` | `streamrag/storage/memory.py:191-221`; `hooks/scripts/on_file_change.py:119` |
| Project identity | The hook's project path must hash to the same id as the MCP server's, which uses `--path`, else `CLAUDE_PROJECT_DIR`, else the working directory | `hooks/scripts/on_file_change.py:168-169`; `streamrag/cli.py:20-28`; `streamrag/daemon.py:191` |
| Client functions | `ensure_daemon`, `send_request`, `_is_daemon_alive` | `streamrag/daemon_client.py:44,99,107` |

## Failure behaviour

| Situation | Today | Target design |
|---|---|---|
| No daemon is running when an edit happens | The hook starts one and waits up to 15 s; when the start fails it indexes by itself (`hooks/scripts/on_file_change.py:186,206`; `streamrag/daemon_client.py:30,86-104`) | The hook never starts a daemon and sends no `ping`. It exits 0 with empty output (D-23). The proxy starts the daemon when the agent session starts (D-44). With no daemon the edit is ingested by the catch-up when a daemon next runs (D-23) |
| The daemon does not reply in time | After 8 s the hook indexes by itself and writes the state file (`hooks/scripts/on_file_change.py:193,206,119`) | One request with a 2 s budget, a design constant; then exit 0 with empty output. No fallback exists. The breaking entry reaches the agent through the `broken_callers` notice and `session_changes` (D-23, D-26) |
| `streamrag` cannot be imported | The hook prints a `systemMessage` with the import error (`hooks/scripts/on_file_change.py:21-24`) | Exit 0 with empty output on every failure, an import error included (D-23) |
| The payload is not JSON | Exit 0, no output (`hooks/scripts/on_file_change.py:141-145`) | Exit 0 with empty output (D-23) |
| The daemon has another version than the hook | Ping carries no version and no request names one (`streamrag/daemon.py:711-722`; `hooks/scripts/on_file_change.py:187-193`) | The hook sends its `version` and treats a `version_mismatch` reply like every other failure: exit 0 with empty output. It sends no `shutdown` (D-06, D-23) |
| The file is outside the project | The hook exits 0 (`hooks/scripts/on_file_change.py:180-181`); the daemon handler has no such check (`streamrag/daemon.py:808-837`) | The hook exits before it sends (D-23). The daemon answers `bad_request` for a relative path or a path outside the project root and changes nothing (D-18) |
| Claude Code was started in a subfolder of the repository | The project is the path as given, so its id differs from the id of the repository root (`hooks/scripts/on_file_change.py:168-169`; `streamrag/daemon.py:191`) | `resolve_project()` walks up to the nearest `.git` ancestor, so the request arrives on the socket of the repository root (D-02, D-23) |
| The file is larger than 1 MB | The hook path reads it whole (`streamrag/daemon.py:878-888`) | `ingest` admits a file of at most `MAX_SOURCE_BYTES` = 1,000,000 bytes (existing value) on every path. A tracked file that grew past the limit is removed and the journal entry's `warnings` names `too_large` (D-18, D-19) |
| The edit changes at most one line and the file's length by at most one character | Buffered; no note and no `session_changes` entry (`streamrag/daemon.py:831-832,652-657`) | Debouncing is deleted; the edit is ingested like any other (D-18) |
| The watcher or the catch-up applied the edit first | The text is equal, so the request is buffered: no note and no entry (`streamrag/daemon.py:629-630,831-832`) | The note is built from the newest journal entry for that file when that entry was appended at most 5 s earlier, a design constant. An older entry gives `note: null` and reaches the agent through D-26 (D-23) |
| A called function is renamed | No note (`streamrag/daemon.py:958`) | A breaking entry with reason `renamed` and `new_name` (D-24) |
| A file with called functions is removed | No note; the daemon removes the file's nodes and builds no message (`streamrag/daemon.py:609-613,1661-1665`) | A breaking entry with reason `file_removed` (D-24) |
| The agent has no hooks (Codex, Antigravity) | No note, and `session_changes` stays empty (`hooks/hooks.json:4-26`; `streamrag/daemon.py:855`) | Journal entries are written on every path (D-18); a `broken_callers` notice rides on the next tool answer (D-26) |
| The context is compacted | The summary is printed and Claude Code discards it (`hooks/scripts/pre_compact.py:87-88`; `docs/architecture/README.md`, "Code that nothing uses yet") | Nothing is added at compaction. The graph and the journal stay in the daemon; the proxy keeps `base_revision` and `epoch` in its process memory (D-25, D-44) |
| The graph is rebuilt from nothing during a session | `_session_changes` is a list in the daemon's memory and is not saved (`streamrag/daemon.py:293,855`) | The reply carries a new `epoch`. The proxy stores it and sets `base_revision` to 0, and `session_changes` carries the `journal_truncated` notice (D-18, D-26) |
| The note does not reach the model in a live Claude Code session | No test or record in the repository shows the note in the model's context (`tests/test_hooks.py:308-309` tests the bridge, not the script) | `benchmarks/agent/hook_note_check.py` (new) writes `benchmarks/results/hook_note.json` (new). With `passed: false`, `hooks` in `hooks/hooks.json` is `{}`, the script and `notify_change` are deleted, and D-26 is the only channel (D-23) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| The note is printed as top-level `systemMessage`, the same field whose `PreCompact` output is discarded | `hooks/scripts/on_file_change.py:135,196-198`; `streamrag/daemon.py:865`; `docs/architecture/README.md`, "Code that nothing uses yet" | High | D-23 |
| No test or record in the repository shows that the note reaches the model's context | `tests/test_hooks.py:308-309`; `hooks/scripts/on_file_change.py:196-198` | High | D-23, D-41 |
| The fallback is a second writer of the daemon's state file, with a graph of at most 200 files by default | `hooks/scripts/on_file_change.py:73-74,119`; `streamrag/storage/memory.py:196-221` | High | D-23 |
| The hook's waits add up to its own limit: 15 s to start a daemon, 8 s for the reply, 7 s of indexing, against a timeout of 30 s, before loading and saving are counted | `streamrag/daemon_client.py:30`; `hooks/scripts/on_file_change.py:193,91`; `hooks/hooks.json:11` | Medium | D-23 |
| A daemon is started only by the hook or inside a tool call, so a hook that stops starting one has no daemon before the agent's first question | `hooks/scripts/on_file_change.py:185-186`; `streamrag/mcp_server.py:135-143,156-163` | High | D-44 |
| The hook imports the whole package on every edit: the package import loads `models`, `graph`, `extractor` and `bridge` | `streamrag/__init__.py:5-8`; `hooks/scripts/on_file_change.py:19-20` | Medium | D-06, D-23 |
| The hook runs on the system `python3`, outside the launcher's environment, and imports the extractor registry there | `hooks/hooks.json:10`; `hooks/scripts/on_file_change.py:19-20` | Low | D-01, D-23 |
| The fallback sets private fields of the bridge | `hooks/scripts/on_file_change.py:51-67` | Low | D-23 |
| An import error is shown to the user as a `systemMessage` on every edit | `hooks/scripts/on_file_change.py:21-24` | Low | D-23 |
| The hook and the daemon exchange no version; ping has none | `streamrag/daemon.py:711-722`; `hooks/scripts/on_file_change.py:187-193` | Medium | D-06 |
| Notes and `session_changes` entries exist only on the hook path; edits applied by the watcher or the catch-up record nothing | `streamrag/daemon.py:855,533-547` | High | D-18 |
| Whether a note appears depends on which path applied the edit first | `streamrag/daemon.py:629-630,831-832,1644-1648,761-778` | High | D-18, D-23 |
| An edit of at most one line that changes the file's length by at most one character is debounced and loses its note and its entry | `streamrag/daemon.py:831-832,652-657,1706-1714` | Medium | D-18 |
| The hook path has no size limit, no ignore check and no containment check in the daemon | `streamrag/daemon.py:814,878-888` against `streamrag/daemon.py:523-531` | Medium | D-18, D-19 |
| `_session_changes` is an unbounded list held only in memory | `streamrag/daemon.py:293,855` | Low | D-18 |
| A rename of a called function gives no note | `streamrag/daemon.py:958`; `hooks/scripts/on_file_change.py:129` | High | D-24 |
| Agents other than Claude Code have no channel for the note | `hooks/hooks.json:4-26` | High | D-26 |
| The `PreCompact` hook has no effect, its summary logic exists twice, and its docstring describes another hook | `hooks/hooks.json:16-26`; `hooks/scripts/pre_compact.py:2-5,23-65`; `streamrag/daemon.py:1416-1454` | Medium | D-25 |
| The `description` in `hooks/hooks.json` promises "structural context at compaction", which is not delivered | `hooks/hooks.json:2`; `docs/architecture/README.md`, "Code that nothing uses yet" | Low | D-25 |
| Three hook scripts and three daemon commands have no registered caller | `hooks/hooks.json:4-26`; `streamrag/daemon.py:1742-1744` | Medium | D-22 |
| `get_read_context` matches paths by substring and returns the first hit in set order | `streamrag/daemon.py:1054-1057` | Low | D-22 |
| `_execute_command` redirects the process-wide standard output inside the daemon | `streamrag/daemon.py:1479-1481` | Low | D-22, D-12 |
| The gate is imported at daemon load and used only by unreached handlers | `streamrag/daemon.py:50,1018,1223` | Low | D-22 |
| Embeddings are never installed by the launcher and are reached only from an unreached handler | `scripts/launch.py:23-31`; `pyproject.toml:36`; `streamrag/daemon.py:1260,1287` | Medium | D-22, D-17 |
| A cached embedding file is loaded without a check that it matches the graph, and the index is built on the event loop | `streamrag/daemon.py:399-410` | Low | D-22 |
| AI session commands have no caller, and `proposed_changes` is sent and ignored | `streamrag/daemon_client.py:154-169`; `streamrag/daemon.py:1511` | Low | D-22 |
| Per-session state files are named with an unchecked session id, and no code under `hooks/`, `streamrag/` or `scripts/` removes them | `hooks/scripts/pre_read_context.py:46-51,62-67`; `hooks/scripts/pre_user_prompt.py:44-54` | Low | D-22 |
| Two `.bak` files are tracked and name commands that no longer exist | `hooks/hooks.json.v3.bak:10`; `bin/streamrag:4` | Low | D-22 |
| A Rust port of all five hooks is tracked and nothing runs it | `rust/crates/streamrag-hooks/src/`; `hooks/hooks.json:10,21` | Low | D-22 |
| `streamrag/agent/context_builder.py` has one live caller, in the old query stack | `streamrag/smart_query.py:367-368` | Low | D-12 |
| The live hooks, the unregistered hooks and the MCP server pick the project by three rules, and the id hashes `abspath` | `hooks/scripts/on_file_change.py:168-169`; `hooks/scripts/pre_read_context.py:205`; `streamrag/cli.py:20-28`; `streamrag/daemon.py:191` | High | D-02 |
| The `WARNINGS` part of the message depends on `STREAMRAG_PROACTIVE` in the daemon's environment, and the hook prints the message only when it contains `BREAKING` | `streamrag/daemon.py:944`; `hooks/scripts/on_file_change.py:197` | Low | D-02, D-22 |
| No test runs either registered script; the `PreCompact` test rebuilds the summary inside the test | `tests/test_hooks.py:240-241,308-309` | Medium | D-23, D-42 |
| CI checks only that the hook scripts compile and that `hooks.json` parses | `.github/workflows/correctness.yml:35,39` | Low | D-25, D-42 |
| A diagram script under `paper/` still draws "systemMessage (context injection)" from StreamRAG to Claude Code | `paper/diagram_exports/generate_dfd.py:184-185` | Low | D-48 |

## Target design

Nothing in this section is built.

**Files.**

- `hooks/hooks.json` never holds an event other than `PostToolUse` (D-25). When `benchmarks/results/hook_note.json`
  holds `passed: true` it holds one entry: `PostToolUse` on `Edit|Write|MultiEdit`, timeout 5 s, running
  `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/on_file_change.py"`, and its `description` is "StreamRAG: tells the
  daemon which file an edit changed". With `passed: false` its `hooks` object is `{}` and its `description` is
  "StreamRAG registers no hooks" (D-23, D-25).
- `hooks/scripts/on_file_change.py` is rewritten to about 40 lines (D-23). It runs on the system interpreter and is
  the one process that does not start through `bin/streamrag` (D-01). It puts `CLAUDE_PLUGIN_ROOT` on `sys.path` and
  imports only `streamrag.paths` and `streamrag.ipc` (D-23). Both are new, standard-library-only modules:
  `streamrag/paths.py` (new, D-02) and `streamrag/ipc.py` (new, D-06).
- `streamrag/__init__.py` keeps its docstring and `__version__` and nothing else, so importing those two modules loads
  no other module of the package (D-06).
- `benchmarks/agent/hook_note_check.py` (new) is the ship gate and writes `benchmarks/results/hook_note.json` (new)
  (D-23, D-41).
- The module has no other file. The daemon side is the command `notify_change`, which calls `ingest(rel_path)` in
  `streamrag/daemon/ingest.py` (new) and reads the journal in `streamrag/daemon/journal.py` (new) (D-18, D-21, D-23).

**What the hook does.**

1. It reads the payload and uses one field, `tool_input.file_path` (D-23).
2. It calls `resolve_project()` with no argument. The start directory is `CLAUDE_PROJECT_DIR`, else the working
   directory, and the project is the nearest ancestor that contains `.git`. It reads no project field from the
   payload (D-02, D-23).
3. It turns the file path into an absolute path with `os.path.realpath` and exits when the path is outside the project
   (D-23).
4. It sends one request `{protocol: 1, version, cmd: "notify_change", path: <absolute path>}` through `ipc.request`
   with a 2 s budget, a design constant (D-06, D-23).
5. It does not call `ipc.ensure_daemon`. It sends no `ping` and no `shutdown`, never starts a daemon and never applies
   the version rule of D-06 (D-23).
6. It exits 0 with empty output on every failure: no socket, a refused connection, a timeout, an error reply of any
   code including `version_mismatch`, a payload it cannot parse, an import error (D-23).
7. It never loads or saves a graph and has no fallback (D-23).

**Who starts the daemon.** The proxy. When the proxy process starts, one background thread runs
`ipc.ensure_daemon(project, 15 s)`, an existing value, so the daemon runs from the start of the agent's session
(D-44). With no daemon the edit is ingested by the catch-up when a daemon next runs (D-23).

**What the daemon does with `notify_change`.**

1. It turns `path` into a project-relative path. A relative `path` or a path outside the project root gets
   `bad_request` and changes nothing (D-18, D-23).
2. It calls `ingest`, the one function through which a file enters or leaves the graph. `ingest` admits a path that is
   inside the project, has a supported extension, is not ignored by git, is not inside a submodule, has at most
   `MAX_SOURCE_BYTES` = 1,000,000 bytes (existing value) and is under the cap (D-18, D-19). A path that `ingest` does
   not admit changes nothing (D-23).
3. Calls for one path are serialised and a call that waited compares the hash again, so one edit seen by the watcher,
   the catch-up and the hook gives one `apply` (D-18).
4. When `ingest` applied a change, `note` is built from the breaking items of the journal entry it appended (D-23).
5. When the file's hash was already current, `note` is built from the newest journal entry for that file, and only
   when that entry was appended at most 5 s earlier, a design constant equal to the hook timeout (D-23).
6. In every other case `note` is null (D-23).
7. The daemon keeps no record of what a hook received, and a journal entry carries no such mark (D-18, D-23).

**Public surface.**

- Request: `{protocol: 1, version, cmd: "notify_change", path: <absolute path>}` (D-06, D-23).
- Reply: `{ok: true, result: {note: <text or null>}, notices, revision, epoch}` (D-23).
- Hook output for a reply whose `note` is a non-empty string, exactly:
  `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": <note>}}` (D-23).
- The note is at most 600 characters, a design constant. It lists up to three callers with file and line per item,
  then "and N more: session_changes" (D-23). The daemon writes the text; the hook holds no copy of it (D-23).
- Any other reply, and every failure, gives empty output and exit code 0 (D-23).
- What counts as breaking: after the change is applied, a link from another definition points at a name that no
  longer exists. Deleting an entity, renaming it and removing its file are treated alike (D-24).
- The breaking record is `{name, kind, reason: removed|renamed|file_removed, new_name, file, callers: [{name, file,
  line}], importers}`, with import nodes listed apart from callers (D-24).
- Rename detection applies to functions and classes only. It needs exactly one candidate with an equal
  `structure_hash` in the same parent scope, with candidates visited in sorted order. Anything else is a delete plus
  an add (D-24).
- The request uses wire protocol 1 through `streamrag/ipc.py` (new), which replaces `streamrag/daemon_client.py`
  (D-06).

**State it owns.** None. The hook writes no file (D-23). The change record is the daemon's journal: a ring of 500
entries, a design constant, each `{revision, time, file, added, changed, removed, breaking, warnings}`, saved in the
same record as the graph (D-18). `base_revision`, `seen_revision` and `epoch` live in the proxy's process memory
(D-44).

**Limits.** Hook timeout 5 s; request budget 2 s; note age 5 s; note at most 600 characters; up to three callers per
item; script under 60 lines by the check in D-23. The 2 s, the 5 s of the note age and the 600 characters are design
constants (D-23).

**Ship gate.** `benchmarks/agent/hook_note_check.py` is run by hand before the release that registers the hook. It is
not a CI job because it needs Claude Code and an account (D-23). It builds a temporary project and a temporary plugin
directory that holds `.claude-plugin/plugin.json`, `hooks/hooks.json` with the entry above,
`hooks/scripts/on_file_change.py`, `streamrag/__init__.py`, `streamrag/paths.py` and `streamrag/ipc.py`. It sets
`STREAMRAG_STATE_DIR` to a temporary directory and listens there, on the project's socket, as a fake daemon that
answers `notify_change` with a note containing a random word. It runs
`claude -p --output-format json --no-session-persistence --plugin-dir <temporary plugin>` with a prompt that asks for
one edit and then for the text of any note that followed it. The check passes when the model's answer contains the
random word (D-23). The script writes `benchmarks/results/hook_note.json` with `passed`, the Claude Code version, the
model, the date and the transcript, and the file is committed (D-23, D-41). `hooks/hooks.json` registers the hook
exactly when that file holds `passed: true`. With `passed: false`, one change sets `hooks` in `hooks/hooks.json` to
`{}`, deletes `on_file_change.py` and the `notify_change` command with their tests, and leaves the daemon's command
table with four names; D-26 is then the only channel (D-22, D-23). The edit task of the agent benchmark is a separate
measurement and is not this gate (D-41).

**The second channel.** Each `call_tool` request from a proxy carries `epoch`, `base_revision` and `seen_revision`.
When the journal holds entries after `seen_revision` with breaking items, the reply carries one `broken_callers`
notice: "N callers reference names removed or renamed since revision R: session_changes" (D-26). The notice is built
in `streamrag/daemon/notices.py` (new) and does not depend on the hook: an entry whose note a hook printed is still
counted (D-26). This serves agents with no hooks and sessions where the hook was missed. It belongs to the daemon and
the proxy, not to this module.

**Compaction.** Nothing is injected at compaction and nothing is restored after it. No `SessionStart` hook is added
(D-25). `session_changes` takes one optional argument, `since_revision`. With no argument it uses `base_revision`,
which the proxy takes from its start ping and keeps outside the agent's context, so it means "since this agent session
began" before and after compaction (D-18, D-25). `base_revision` changes only when the epoch changes (D-26).

**The paper folder.** `paper/` is kept unchanged as a dated record of StreamRAG 2. Its diagram scripts are not
edited. `paper/README.md` gets one first paragraph that says the design it shows was removed by D-22, D-23 and D-25
(D-48).

**Deleted.** Phases are those of "Order of work" in [decisions.md](../decisions.md).

| What | Decision | Phase |
|---|---|---|
| `pre_read_context.py`, `pre_explore_redirect.py`, `pre_user_prompt.py`, both `.v3.bak` files | D-22 | 2 |
| Daemon commands `get_read_context`, `classify_query`, `classify_user_prompt`, `start_session`, `complete_session`, with their helpers and `_execute_command` | D-22 | 2 |
| `streamrag/gating/`, `streamrag/embeddings/` with its extra and `tests/test_embedding_integration.py`, the embedding index code in the daemon | D-22 | 2 |
| The client helpers `start_session` and `complete_session`, and `_is_process_alive` | D-22 | 2 |
| The `rust/` workspace | D-22 | 2 |
| `streamrag/agent/`, with `streamrag/classify.py` and `scripts/query_graph.py` | D-12 | 2 |
| `STREAMRAG_CONTEXT_BUDGET`, with the read-context handlers that read it | D-02, D-22 | 2 |
| The re-exports in `streamrag/__init__.py`, and `streamrag/daemon_client.py` itself | D-06 | 3 |
| The node property `renamed_from` and the operation property `had_callers` | D-24 | 8 |
| The command `process_change`, replaced by `notify_change` | D-18, D-22, D-23 | 9 |
| The command `get_session_changes`, replaced by the journal | D-18, D-22 | 9 |
| `handle_process_change`, `_process_file_change`, `_apply_content`, `_cleanup_deleted_files`, `_session_changes`, and all hook-path debouncing | D-18 | 9 |
| `STREAMRAG_PROACTIVE`, with `handle_process_change`, which reads it | D-02, D-18 | 9 |
| The fallback in `on_file_change.py` and the daemon start from the hook | D-23 | 10 |
| `pre_compact.py`, the `PreCompact` entry in `hooks.json` and the command `get_compact_summary` | D-25, D-22 | 10 |
| Every test of deleted code, in the same change | D-42 | With its code |

The daemon's command table is then exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`. When the
ship gate fails, `notify_change` is deleted too and the table has four names. The check on the whole table is due at
the end of phase 10 (D-22).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| hooks-context-A1 | Are the three unregistered push hooks finished or removed? | They are deleted with their tests and the daemon commands they call. | D-22 |
| hooks-context-A2 | Are embeddings kept? | `streamrag/embeddings/` and its extra are deleted. `scope_task` ranks by keywords only. | D-22, D-17 |
| hooks-context-A3 | What replaces the `PreCompact` hook? | Nothing is injected at compaction; the entry, the script and `get_compact_summary` are deleted and no `SessionStart` hook is added. | D-25 |
| hooks-context-A4 | Which channel carries the `BREAKING` note? | `hookSpecificOutput.additionalContext` of the `PostToolUse` hook, with text written by the daemon. | D-23 |
| hooks-context-A5 | Is a rename breaking? | Yes: deleting, renaming and removing a file are treated alike whenever a link from another definition is left pointing at a missing name. | D-24 |
| hooks-context-A6 | What does the hook do when the daemon is slow or absent? | It sends one `notify_change` through `ipc.request` with a 2 s budget, never starts a daemon, and exits 0 with empty output. The proxy starts the daemon at session start (D-44). | D-23 |
| hooks-context-A7 | Is the edit hook needed at all? | It stays as a thin notifier only when `benchmarks/results/hook_note.json` holds `passed: true`; with `passed: false` the hook and `notify_change` are deleted. | D-23 |
| hooks-context-A8 | Who owns the record of what changed? | The journal in `streamrag/daemon/journal.py`, appended by `ingest` on every path and saved with the graph. | D-18 |
| hooks-context-A9 | Are the AI session commands finished or removed? | `start_session`, `complete_session` and their client helpers are deleted. | D-22 |
| hooks-context-A10 | What happens to the `.bak` files, the Rust port and old settings? | They are deleted; git history is the archive. | D-22, D-02, D-12 |

## How to check

Each check comes from the "Done when" of a decision. All of them fail today.

1. D-23: a subprocess test runs `hooks/scripts/on_file_change.py` with a recorded payload against a fake socket. With
   no socket it exits 0 with empty standard output in under 3 s.
2. D-23: with a fake daemon that replies `version_mismatch`, the script exits 0 with empty standard output. The fake
   received exactly one request, a `notify_change` whose `path` is absolute, and no `ping` or `shutdown`.
3. D-23: for a reply that holds a note, standard output equals
   `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": <note>}}` and the note is at most 600
   characters.
4. D-23: with `CLAUDE_PROJECT_DIR` set to a subfolder of a git repository, the request arrives on the socket of the
   repository root.
5. D-23: the state directory is unchanged byte for byte after a run with no daemon.
6. D-23: a daemon test deletes a called function, lets the watcher path ingest it, then sends `notify_change` for that
   file. The reply holds the note. With a fake clock moved 6 s on, the same request returns `note: null`. The journal
   has one entry in both cases.
7. D-23: `python3 -c "import sys, streamrag.paths, streamrag.ipc; assert sorted(m for m in sys.modules if m.startswith('streamrag')) == ['streamrag', 'streamrag.ipc', 'streamrag.paths']"`
   passes from the repository root with the system interpreter.
8. D-23: `wc -l hooks/scripts/on_file_change.py` prints a number under 60.
9. D-23: a test reads `hooks/hooks.json` and `benchmarks/results/hook_note.json` and asserts
   `('PostToolUse' in hooks) == passed`. `benchmarks/results/hook_note.json` is linked from `decisions.md`.
10. D-25: `python3 -c "import json;d=json.load(open('hooks/hooks.json'));h=d['hooks'];assert 'PreCompact' not in h and set(h)<={'PostToolUse'};assert 'compaction' not in d['description']"`
    passes.
11. D-25: `ls hooks/scripts/pre_compact.py` fails.
12. D-25: `grep -rn "get_compact_summary\|PreCompact\|SessionStart" streamrag hooks` is empty.
13. D-25: a proxy test starts the proxy against a fake daemon whose ping reply has revision 7. The fake receives one
    `ping` before any tool is called. After the fake's revision moves to 12, a `session_changes` call with no argument
    arrives as a `call_tool` with `base_revision` equal to 7, and no `ping` precedes it.
14. D-44: a test builds the app against a fake daemon and finds one `ping` delivered before any tool call.
15. D-22: `ls streamrag/v2 streamrag/gating streamrag/embeddings rust hooks/scripts/pre_read_context.py hooks/scripts/pre_explore_redirect.py hooks/scripts/pre_user_prompt.py hooks/scripts/pre_compact.py`
    fails for every path.
16. D-22: `git ls-files | grep -c "\.bak$"` prints 0.
17. D-22: at the end of phase 10, a test asserts the daemon's command table equals `ping`, `shutdown`, `call_tool`,
    `dashboard`, `notify_change` when `benchmarks/results/hook_note.json` holds `passed: true`, and the four names
    without `notify_change` otherwise.
18. D-22: `grep -rn "streamrag\.v2\|streamrag\.gating\|streamrag\.embeddings" streamrag hooks scripts tests` is empty.
19. D-24: renaming `foo` to `bar` in `pkg/a.py`, with a caller in `pkg/c.py`, gives one breaking entry with reason
    `renamed`, `new_name` equal to `bar`, the caller with file and line, and the import node under `importers`.
20. D-24: removing the file of a called function gives reason `file_removed`.
21. D-24: `grep -rn "renamed_from\|had_callers" streamrag hooks` is empty.
22. D-26: a daemon test deletes a called function through the watcher path. The next `call_tool` for an unrelated
    tool with the earlier `seen_revision` carries `broken_callers` once, and a second call with the first reply's
    `revision` does not.
23. D-02: a test builds `repo/` with a `.git` folder, `repo/sub` and a symbolic link `link -> repo`. It gets one id
    from `resolve_project()` in `repo`, in `repo/sub`, with `explicit="link"`, with `explicit="repo/sub"`, with
    `CLAUDE_PROJECT_DIR=link` and with `CLAUDE_PROJECT_DIR=repo/sub`, the call the hook makes.
24. D-06: `ls streamrag/daemon_client.py` fails, and `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests`
    is empty.
25. D-12: `grep -rn "ask_graph\|query_graph\|execute_query\|tool_search\|native_code_search" streamrag hooks scripts commands skills agents`
    is empty.
26. D-12: `grep -rn "streamrag.classify\|streamrag.smart_query\|streamrag.formatting\|streamrag.errors\|streamrag.agent" streamrag hooks scripts tests`
    is empty.
27. D-42: `python -m pytest tests/test_contracts.py -q` passes (`tests/test_contracts.py` is new), with one named
    test for the hook's output shape and one each for `BREAKING` on delete, rename and file removal. The hook test
    exists while `hooks/hooks.json` registers the hook.
28. D-48: `grep -c "docs/architecture" paper/README.md` prints at least 1, and
    `git diff --stat 2085e5f3 -- paper` lists `paper/README.md` only.
