# Phase 10: What reaches the agent (D-26, D-23, D-25)

Three packages, no shared file. `get_compact_summary` leaves the command table in this phase.

| Package | Builds | Starts |
|---|---|---|
| P10-a | Daemon and proxy side of both channels: the note in the `notify_change` reply, the `broken_callers` notice, the epoch rule; deletes `get_compact_summary` | At once |
| P10-b | The hook script as a thin notifier, its subprocess test, and `hook_note_check.py` | At once, against a fake socket |
| P10-c | The ship gate: runs the check, commits its record, registers the hook or not; deletes the PreCompact hook; guide | After P10-a and P10-b |

**Gate before phase 11** (decisions.md, "Order of work", item 10): the hook's subprocess contract test passes,
`benchmarks/results/hook_note.json` is committed, the hook is registered only when it holds `passed: true`, and the
command table holds five names in that case and four otherwise.

Read first: `docs/architecture/decisions.md`, D-23, D-25 and D-26 in full; D-06, D-08, D-18, D-21, D-22 ("Order" and "Done
when") and D-44 for the parts used here. `docs/architecture/modules/hooks-context.md`, "Target design" and "How to check".

Rules: tests first; files under 800 lines; no mutation of shared records; no emojis. Use a private temporary home and
state directory, and stop your own daemons. Unix socket paths are limited to about 104 bytes: use a short temporary
directory for `STREAMRAG_STATE_DIR`, not `tmp_path`.

## State this phase starts from (phases 1 to 9)

Line numbers below are of commit 43eb0841; the code has moved, so find things by name. Check this list first. Earlier
phases may already have built part of a step (phase 4 the proxy's numbers, phase 9 the journal): test it, keep it, move on.
Report what is missing when it belongs in a file that is not yours.

- Phase 3: `streamrag/paths.py` and `streamrag/ipc.py`; `ipc.request(project, cmd, fields, deadline)` never starts or stops
  a daemon. `streamrag/__init__.py` is its docstring and `__version__`.
- Phase 4: protocol 1. Every reply, ok or error, carries `notices`, `revision`, `epoch`. The proxy is `create_mcp_app`,
  `forward` and one state object with `base_revision`, `seen_revision`, `epoch` and one lock (D-44). It pings once at start.
  The table-driven notice test has a `broken_callers` case marked as an expected failure. A scripted fake daemon exists
  for tests (planned as `tests/fake_daemon.py`).
- Phase 5: `mcp_tools/table.py`, one `ToolHost`, `ToolContext.journal`, `.base_revision`, `.notice(code, message)`.
- Phase 8: `ChangeSet.breaking = [{name, kind, reason: removed|renamed|file_removed, new_name, file, callers: [{name, file,
  line}], importers}]`. The bridge owns `revision` and `epoch`.
- Phase 9: package `streamrag/daemon/` with `__init__.py __main__.py ingest.py journal.py notices.py save.py server.py`.
  `ingest(rel_path)` returns `IngestResult(status, change_set)` with status `applied`, `current`, `removed`, `not_admitted`
  or `failed`. Journal entries are `{revision, time, file, added, changed, removed, breaking, warnings}`. `notify_change`
  exists and `process_change` is gone. `session_changes` takes `since_revision` and lists breaking items.
- Still there and deleted here: the daemon command `get_compact_summary`, `hooks/scripts/pre_compact.py`, the `PreCompact`
  entry, and the fallback inside `hooks/scripts/on_file_change.py`. Between phase 9 and P10-b the hook may do nothing useful.
- Storage is phase 11 (D-39). Do not touch `streamrag/storage/` or `streamrag/daemon/save.py`.

## Contract between the packages (fixed; do not change alone)

    request  {"protocol": 1, "version": "<__version__>", "cmd": "notify_change", "path": "<absolute path>"}
    reply    {"ok": true, "result": {"note": "<text>" or null}, "notices": [...], "revision": N, "epoch": "<id>"}
    printed  {"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": "<note>"}}

- The daemon writes the whole text and guarantees at most 600 characters. The hook holds no copy of the text.
- The hook prints for a `note` that is a non-empty string, and prints nothing for every other reply and every failure.

`benchmarks/results/hook_note.json`, written by P10-b's script and read by P10-c's tests:

    {"passed": bool, "claude_code_version": str, "model": str, "date": "YYYY-MM-DD", "transcript": {...}}

---

## P10-a: The daemon and proxy side of both channels

**Decision text to satisfy.**

- D-23: "When `ingest` applied a change, `note` is built from the breaking items of the journal entry it appended. When the
  file's hash was already current, because the watcher or the catch-up applied the edit first, `note` is built from the newest
  journal entry for that file, and only when that entry was appended at most 5 s earlier (design constant, equal to the hook
  timeout). In every other case `note` is null. The daemon keeps no record of what a hook received and the journal entry of
  D-18 gains no field." "a relative `path` or a path outside the project root gets `bad_request`, and a path that `ingest` does
  not admit changes nothing." "At most 600 characters (design constant): up to three callers with file and line per item, then
  'and N more: session_changes'."
- D-26: "For each `call_tool`, `daemon/notices.py` asks `daemon/journal.py` for the entries after `seen_revision` that have
  breaking items. When there are any, the reply carries one `broken_callers` notice: 'N callers reference names removed or
  renamed since revision R: session_changes'. N counts the callers in those entries and R is `seen_revision`." "an entry whose
  note a hook printed is still counted." "A request without `epoch`, `base_revision` or `seen_revision` is answered as if it
  carried the daemon's current values. When the request's `epoch` differs from the daemon's [...] the daemon uses revision 0 for
  both numbers, and `session_changes` carries the `journal_truncated` notice. On a reply with a new `epoch` the proxy stores that
  epoch, sets `base_revision` to 0 and sets `seen_revision` to the reply's `revision`."
- D-26: a proxy's `call_tool` has exactly the fields `protocol`, `version`, `cmd`, `tool`, `arguments`, `deadline_ms`,
  `epoch`, `base_revision`, `seen_revision`.
- D-25: `get_compact_summary` is deleted. `session_changes` with no argument uses `ToolContext.base_revision`, "so it means
  'since this agent session began' before and after compaction".

**Files.**

- Modify `streamrag/daemon/journal.py`, `streamrag/daemon/notices.py`, `streamrag/daemon/server.py`, `streamrag/mcp_server.py`,
  `streamrag/mcp_tools/host.py`, `streamrag/mcp_tools/tracking.py`, `docs/architecture/modules/daemon.md`,
  `docs/architecture/modules/mcp-server.md`, `docs/architecture/modules/mcp-tools.md`.
- Create `tests/test_broken_callers.py`, `tests/test_notify_note.py`, `tests/test_proxy_revisions.py`.
- Edit `tests/test_daemon.py`, `tests/test_daemon_commands.py`, `tests/test_daemon_protocol.py`,
  `tests/test_mcp_tools/test_tracking.py`.

The last two daemon test names come from the plans of phases 2 and 4. If they were named otherwise, find them with
`grep -rln "broken_callers\|get_compact_summary" tests` (skip `test_hooks.py`, which is P10-b's, and `test_contracts.py` and
`contract_kit.py`, which are P10-c's).

**Code today, for reference.** Note text: `streamrag/daemon.py:930-963`. Compact summary: `:97`, `:1416-1454`, `:1745`, with
tests at `tests/test_daemon.py:141-159,481-495`. Proxy call: `streamrag/mcp_server.py:154-163`.
`session_changes`: `streamrag/mcp_tools/tracking.py:18-66`.

**Tests first.**

`tests/test_notify_note.py`:
1. Delete a called function, let the watcher path ingest it, then send `notify_change` for the file: the reply holds the
   note. The same request again within 5 s holds it again. With a fake clock moved 6 s on it returns `note: null`. The
   journal has one entry throughout, with exactly the eight keys of D-18.
2. `notify_change` applies the edit itself: the note comes from the entry just appended.
3. The newest entry for the file has no breaking items and an older one within 5 s has: `null`. An entry of another file
   never supplies the note.
4. Five callers of one item: three shown as `name (file:line)`, then `and 2 more: session_changes`. A rename names the new
   name. A file removal gives a note. An item with importers and no callers names the importers.
5. Thirty broken names with long paths: at most 600 characters, cut only between whole callers or items, and the tail is
   still there with the right count.
6. A relative `path`, `/tmp/proj-secret/x.py` for project `/tmp/proj`, and an absolute path outside: `bad_request`, no
   ingest. An ignored file and an unsupported extension: `ok` with `note: null`, revision and `compute_hash()` unchanged.
7. During the first index, an applied file with no journal entry of its own gives `null`, also when a restored journal holds
   an older entry for that file.

`tests/test_broken_callers.py`:
1. Delete a called function through the watcher path. The next `call_tool` for an unrelated tool (`find_symbol`) with the
   earlier `seen_revision` carries `broken_callers` once. A second call with the first reply's `revision` carries none.
2. The deletion is applied by the catch-up of that very call: the notice is on that reply.
3. `notify_change` returned a note for the entry first: the notice still counts it.
4. Two breaking entries give one notice with the summed count and R equal to the request's `seen_revision`; the message is one
   line of at most 200 characters. Entries with no breaking items give none.
5. A request with another `epoch` and `seen_revision` 900, journal with one breaking entry at revision 3: the reply carries
   `broken_callers` with R 0, the daemon's epoch, and for `session_changes` also `journal_truncated`.
6. A request without the three fields (the dashboard) gives no notice.
7. An `{ok: false}` reply (`not_found`) carries the notice too.

`tests/test_proxy_revisions.py` (fake daemon that records requests; skip what phase 4 already tests):
1. The keys of a `call_tool` request equal the nine names above. `seen_revision` of the second request equals the
   `revision` of the first reply. The fake receives no `ping` between the two.
2. The start ping has revision 7: one `ping` before any tool call. After the fake moves to 12, `session_changes` with no
   argument arrives with `base_revision` 7 and no `ping` before it.
3. The fake changes its `epoch`: the next request carries the new `epoch`, `base_revision` 0 and `seen_revision` equal to that
   reply's `revision`. The same when the reply was an error reply.
4. `Timeout`, and a reply with `revision: null`, change nothing.

`tests/test_mcp_tools/test_tracking.py`: `since_revision=3` and no argument give the entries after 3 and after
`base_revision`; each breaking item is listed with its reason and each caller's file and line.

`tests/test_daemon_commands.py`: `get_compact_summary` is not in the table; the table is the four names `ping`, `shutdown`,
`call_tool`, `dashboard`, plus `notify_change` or not. The exact five-or-four check is P10-c's.

**Steps.**

1. `journal.py`: plain functions over entries, or methods of the journal class phase 9 left:
   - `NOTE_CHAR_LIMIT = 600`, `NOTE_CALLERS_PER_ITEM = 3`, `NOTE_MAX_AGE_SECONDS = 5`.
   - `breaking_note(entry) -> str | None`. Suggested text, one item per line:

         StreamRAG BREAKING:
         foo removed from lib.py, still used by run (app.py:4), go (b.py:9), it (c.py:2)
         old renamed to new in lib.py, still used by main (cli.py:12)
         and 3 more: session_changes

     N is the number of callers not shown, over the whole note. Reserve room for the tail before adding a caller. When one
     name alone does not fit, print the heading and the tail.
   - `newest_for(file)`, and an age test with an injectable clock over the entry's own `time`; a negative age is not recent.
   - `breaking_after(revision)` and `count_broken_callers(entries)`: distinct `(name, file)` over `callers`. When the total is 0
     because the items have importers only, count the importers, so the notice never says "0 callers".
2. `server.py`, `notify_change`: check the path, `ingest`, then by status. `applied` or `removed`: the entry with
   `change_set.revision` for that file, if one was appended. `current`: `newest_for(file)` when recent. Else `null`.
3. `server.py` or `host.py`, `call_tool`: resolve `epoch`, `base_revision` and `seen_revision` once, after the load and the
   catch-up and before the tool runs (missing: current values; other epoch: 0 and 0), and hand the result to `ToolContext`
   and to `notices.py`. No other place compares epochs.
4. `notices.py`: add the `broken_callers` condition at its place in the fixed order of D-08. Build the notices and stamp
   `revision` and `epoch` with no `await` between them. Remove the expected-failure mark of the `broken_callers` case.
5. `mcp_server.py`: finish the epoch rule in the one place that stores a reply, under the lock.
6. Delete `get_compact_summary`: its table row, `handle_get_compact_summary`, its limit constant, and its three tests.
7. Update the three module pages for what is now built.

**Traps.**

- Revision 0 is a valid number: test `is None`, never truthiness.
- `seen_revision` is assigned, never maximised (D-44).
- A notice stamped with a revision newer than the entries it looked at loses that breakage for good.
- The hook gives up after 2 s and closes the socket. An ingest that has started must finish.
- A call that waited for the watcher's ingest of the same path gets status `current`, not `applied`: that is test 1.
- `notify_change` during `loading` waits inside its deadline (D-20); it never starts an index pass.
- Do not mark entries as "returned to a hook", and add no key to an entry.
- `hooks/`, `tests/test_contracts.py` and `docs/architecture/README.md` belong to the others.

**When the gate fails** (P10-c reports `passed: false`): this package deletes `notify_change` from the table with its handler,
`breaking_note`, `newest_for`, the three `NOTE_` constants, `tests/test_notify_note.py`, and the `notify_change` cases in other
daemon tests (`grep -rln notify_change tests`; the ingest tests keep their watcher and catch-up cases). `broken_callers` stays.

**Done when.**

- `python -m pytest tests/test_broken_callers.py tests/test_notify_note.py tests/test_proxy_revisions.py tests/test_daemon.py tests/test_daemon_commands.py tests/test_daemon_protocol.py tests/test_mcp_tools/test_tracking.py -q` passes with no expected failure for `broken_callers`.
- `grep -rn "get_compact_summary\|systemMessage" streamrag --include="*.py"` is empty.
- `wc -l streamrag/daemon/*.py` shows no file over 800 lines, and `ls streamrag/daemon` still shows the seven files.

---

## P10-b: The edit hook and the check that it works

**Decision text to satisfy (D-23).** "The script is about 40 lines. It puts `CLAUDE_PLUGIN_ROOT` on `sys.path` and imports only
`streamrag.paths` and `streamrag.ipc`." "It reads the payload and uses one field, `tool_input.file_path`. It calls
`resolve_project()` with no argument [...] it reads no project field from the payload. It turns the file path into an absolute
path with `os.path.realpath` and exits when the path is outside the project. It sends one request [...] through `ipc.request` with
a 2 s budget (design constant). It does not call `ipc.ensure_daemon`: it sends no `ping` and no `shutdown`, never starts a daemon
and never applies the version rule of D-06. It exits 0 with empty output on every failure: no socket, a refused connection, a
timeout, an error reply of any code including `version_mismatch`, a payload it cannot parse, an import error. It never loads or
saves a graph and has no fallback."

Ship gate: `hook_note_check.py` "builds a temporary project and a temporary plugin directory that holds
`.claude-plugin/plugin.json`, `hooks/hooks.json` with the entry above, `hooks/scripts/on_file_change.py`, `streamrag/__init__.py`,
`streamrag/paths.py` and `streamrag/ipc.py`. It sets `STREAMRAG_STATE_DIR` to a temporary directory and listens there, on the
project's socket, as a fake daemon that answers `notify_change` with a note containing a random word. It runs `claude -p
--output-format json --no-session-persistence --plugin-dir <temporary plugin>` with a prompt that asks for one edit and then for
the text of any note that followed it. The check passes when the model's answer contains the random word."

**Files.** Modify (rewrite) `hooks/scripts/on_file_change.py`. Create `benchmarks/agent/hook_note_check.py`. Tests: rewrite
`tests/test_hooks.py`; create `tests/test_hook_note_check.py`, `tests/fixtures/post_tool_use_edit.json`.

**Tests first**, `tests/test_hooks.py`. Each runs the script as a subprocess with the system-style command
`python3 <script>`, `CLAUDE_PLUGIN_ROOT` set to the repository and `STREAMRAG_STATE_DIR` to a short temporary directory:

1. No socket: exit 0, empty stdout, under 3 s, every file of the state directory unchanged byte for byte, no daemon started.
2. A reply with a note of 600 characters: stdout parses to exactly the printed shape above. The fake got exactly one request:
   `notify_change`, with `protocol` 1, `version`, and an absolute `path`; no `ping` and no `shutdown`.
3. `version_mismatch`: exit 0, empty stdout, exactly one request.
4. `note: null`, an empty note, a note that is not a string, another error code, invalid JSON, a connection closed early,
   and a reply that never comes: exit 0, empty stdout; the last one in under 3 s.
5. Payload that is not JSON, empty input, `{}`, a JSON list, no `tool_input`, no or empty `file_path`: exit 0, empty stdout,
   no connection.
6. `CLAUDE_PROJECT_DIR` set to a subfolder, and to a symbolic link, of a git repository: the request arrives on the socket of
   the repository root. A payload `cwd` or `project_path` that names another project changes nothing.
7. A file outside the project, `<project>-secret/x.py` included: no connection.
8. `CLAUDE_PLUGIN_ROOT` that names a folder without `streamrag`: exit 0, empty stdout. Run it from another folder.
9. The two imports load only `streamrag`, `streamrag.ipc` and `streamrag.paths` (the assertion of D-23, in a fresh process).
10. The script has under 60 lines, and by `ast` it imports only `paths` and `ipc` from `streamrag`.

`tests/test_hook_note_check.py`, with a fake `claude` executable first on `PATH` and `--out` pointed at a temporary file (the
committed file is never written by a test):

1. A fake that edits the file, runs the plugin's registered hook command with a payload, and answers with the
   `additionalContext` it got: `passed: true`, exactly the five keys, exit 0.
2. The same fake answering NONE: `passed: false`, exit 0, file written.
3. No `claude` on `PATH`, a non-zero exit, a result with `is_error`, a timeout, or no edit made: exit 2, a message on stderr, and
   **no file written**. A session that did not happen is not a failed gate.
4. The random word is in neither the prompt nor any file of the temporary project, plugin or state directory.
5. The record holds no home path and no session id.

**Steps.**

1. Fixture: the payload as Claude Code sends it (`session_id`, `transcript_path`, `cwd`, `hook_event_name`, `tool_name`,
   `tool_input`, `tool_response`), with placeholder paths the test fills in.
2. Rewrite the script. Wrap the whole body, imports included, in one handler that ends with exit 0 and no output. Compare paths
   with `os.path.commonpath`. Do not filter by tool name or extension: the registration and the daemon own those.
3. `tests/test_hooks.py`: delete what is left of the old file. `TestOnFileChangeLogic` (`:308-352`) tests the bridge and
   `TestPreCompact` (`:237-303`) rebuilds the summary inside the test; neither runs a script.
4. `hook_note_check.py`: standard library plus `streamrag.paths`; its own small listener, nothing from `tests/`. Keep the
   entry it writes in one constant: P10-c compares `hooks/hooks.json` with it. Options: `--out` (default
   `benchmarks/results/hook_note.json`) and `--model`.
   - Project: `lib.py` with a function; the prompt asks to change it with the Edit tool, to use no other tool except reading that
     file, and then to repeat word for word any note that followed the edit, or to say NONE. It names neither StreamRAG nor the
     word. Pass the prompt on stdin.
   - Added flags: `--permission-mode acceptEdits` (without it `-p` refuses the edit), `--setting-sources project` (keeps an
     installed StreamRAG plugin and its old hook out) and `--max-budget-usd`. Remove `CLAUDECODE`, `CLAUDE_PLUGIN_ROOT` and
     `CLAUDE_PROJECT_DIR` from the environment.
   - `transcript`: the prompt, the note sent, the requests the fake daemon received, and the result object of `claude`, with home
     paths and session ids removed.
   - Remove the temporary folders and close the socket in every case.

**Traps.**

- `except Exception` does not catch `SystemExit`; that is fine. Do not catch `BaseException`.
- Check how `ipc.request` takes its deadline (a duration or a point on the monotonic clock) and that it bounds connect, send and
  read together. The hook's own limit is 5 s.
- `tests/conftest.py` sets `STREAMRAG_DISABLE_DAEMON=1`. It only stops a daemon start; a fake socket still answers.
- The script runs on the system `python3`: no third-party import and no syntax newer than 3.10.
- Do not run the real check here: that is P10-c. Do not touch `hooks/hooks.json` or `hooks/scripts/pre_compact.py`.

**When the gate fails:** this package deletes `hooks/scripts/on_file_change.py`, `tests/test_hooks.py`,
`tests/fixtures/post_tool_use_edit.json` and `tests/test_hook_note_check.py` (its fake runs the deleted script).
`hook_note_check.py` stays (D-41 lists it), and its docstring says which commit holds the hook it tested.

**Done when.**

- `python -m pytest tests/test_hooks.py tests/test_hook_note_check.py -q` passes.
- `wc -l hooks/scripts/on_file_change.py` prints a number under 60.
- `echo '{}' | CLAUDE_PLUGIN_ROOT=$PWD python3 hooks/scripts/on_file_change.py` prints nothing and exits 0.
- `python3 -c "import sys, streamrag.paths, streamrag.ipc; assert sorted(m for m in sys.modules if m.startswith('streamrag')) == ['streamrag', 'streamrag.ipc', 'streamrag.paths']"` passes with the system interpreter.
- `grep -nE "systemMessage|ensure_daemon|load_|save_|storage|bridge" hooks/scripts/on_file_change.py` is empty.

---

## P10-c: The ship gate, the registration and the guide

Starts when P10-a and P10-b are finished.

**Decision text to satisfy.**

- D-23: "`hooks/hooks.json` registers the hook exactly when that file holds `passed: true`. With `passed: false`, one change
  sets `hooks` in `hooks/hooks.json` to `{}`, deletes `on_file_change.py` and the `notify_change` command with their tests, leaves
  the daemon's command table with four names, and D-26 is the only channel." "`benchmarks/results/hook_note.json` is linked from
  this page."
- D-25: "Nothing is injected at compaction and nothing is restored after it. The `PreCompact` entry, `pre_compact.py` and
  `get_compact_summary` are deleted, and no `SessionStart` hook is added. `hooks/hooks.json` never holds an event other than
  `PostToolUse` [...] Its `description` becomes 'StreamRAG: tells the daemon which file an edit changed' in the first case and
  'StreamRAG registers no hooks' in the second."
- D-22: "At the end of phase 10, a test asserts the command table equals the five names when `benchmarks/results/hook_note.json`
  holds `passed: true`, and the four names without `notify_change` otherwise."

**Files.** Modify `hooks/hooks.json`, `docs/architecture/decisions.md` (the link in D-23 only), `docs/architecture/README.md`,
`docs/architecture/modules/hooks-context.md`, `docs/architecture/modules/quality.md`, `CHANGELOG.md`. Create
`benchmarks/results/hook_note.json` (written by the script, never by hand). Delete `hooks/scripts/pre_compact.py`. Tests: create
`tests/test_hook_registration.py`; edit `tests/test_contracts.py`, `tests/contract_kit.py`.

**Tests first**, `tests/test_hook_registration.py`. `passed` is true only when the file exists and holds `passed: true`:

1. `('PostToolUse' in hooks) == passed`, and no other event is ever present.
2. When registered: one matcher `Edit|Write|MultiEdit`, one command
   `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/on_file_change.py"`, timeout 5, equal to the entry the check tested, and the
   script exists. The description is the one D-25 gives for the case.
3. The daemon's command table equals the five names when `passed`, else the four. While the file is missing this test ends in
   `pytest.xfail("hook gate not run")`: visible, and the phase stays open.
4. The file has exactly the five keys, and `decisions.md` links to it.
5. `hooks/scripts` holds only `on_file_change.py` when registered (ignore `__pycache__`), and nothing after a failed gate.

**Steps.**

1. Delete `pre_compact.py` and the `PreCompact` entry; correct the description and the timeout (30 today).
2. Run `python benchmarks/agent/hook_note_check.py`. This is a paid model call on the user's account. `waves.md`,
   "Rulings", allows at most 3 short runs that change no Claude Code setting or installed plugin. If your own instructions do
   not cover it, do not run it. Confirm in the record that the fake daemon got exactly one `notify_change`: when it got none, the
   temporary plugin was not loaded, so look for a fault in the check before you accept `passed: false`.
3. Act on the result:

   | Result | `hooks.json` | Script and `notify_change` | Command table |
   |---|---|---|---|
   | `passed: true` | the one entry | stay | five names |
   | `passed: false` | `"hooks": {}` | deleted by P10-b and P10-a, by their "When the gate fails" lists, in one change with this package | four names |
   | Not run (exit 2, or no permission) | `"hooks": {}` | stay until the check has run | five names, test 3 is an expected failure |

   In the third case write no file and report the phase gate as **not met**: "`hook_note.json` is committed" is false.
4. Link the file from D-23 in `decisions.md`; change nothing else there.
5. `tests/test_contracts.py`: remove the expected-failure marks of the hook's output shape and of the silent hook without a daemon.
   After a failed gate delete those tests and their rows in the guide's "Contract tests" table. `contract_kit.py`: its hook
   runner sets `CLAUDE_PLUGIN_ROOT` and `CLAUDE_PROJECT_DIR`, and its fake reply is the envelope above with `result.note`.
6. Guide, `docs/architecture/README.md`: the paragraph "The `BREAKING` note" (built from the journal, two channels, deletion,
   rename and file removal alike), the paragraph "Three things report a change", and the `PreCompact` item with its sentence in
   "Code that nothing uses yet". Keep each row of "Contract tests" naming a test that exists. Rewrite
   `modules/hooks-context.md` to the built hook. In `modules/quality.md` the hook gate and its row under "Failure behaviour" are
   now built. Two lines in `CHANGELOG.md`. The figures wait for phase 17.

**Traps.**

- Never write or edit a record of a session that did not happen. Do not repeat runs until one passes: every completed run counts,
  and the record states the last result with the number of runs in your report.
- A missing record is not `passed: false`: it does not delete the hook.
- Do not use a flag that skips permissions, and do not use `--bare`, which skips hooks.
- `tests/test_guide.py` (phase 1) reads the guide's tables and links: run it after each guide edit.
- `.github/workflows/correctness.yml` parses `hooks.json` and compiles `hooks/scripts`; both still work with an empty `hooks` object
  and a missing folder.

**Done when.**

- `git ls-files --error-unmatch benchmarks/results/hook_note.json` succeeds after the commit of the gate.
- `python -m pytest tests/test_hook_registration.py tests/test_contracts.py tests/test_guide.py -q` passes with no expected failure
  for the hook.
- `python3 -c "import json;d=json.load(open('hooks/hooks.json'));h=d['hooks'];assert 'PreCompact' not in h and set(h)<={'PostToolUse'};assert 'compaction' not in d['description']"` passes.
- `ls hooks/scripts/pre_compact.py` fails, and
  `grep -rn "get_compact_summary\|PreCompact\|SessionStart" streamrag hooks --include="*.py" --include="*.json"` is empty.
- `ls streamrag/v2 streamrag/gating streamrag/embeddings rust hooks/scripts/pre_read_context.py hooks/scripts/pre_explore_redirect.py hooks/scripts/pre_user_prompt.py hooks/scripts/pre_compact.py` fails for every path (D-22, due now).
- `grep -c "hook_note.json" docs/architecture/decisions.md` is above 0 and D-23 holds a working relative link to the file.
- `python -m pytest tests/ -q` passes: the phase gate.
