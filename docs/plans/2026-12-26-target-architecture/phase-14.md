# Phase 14: Dashboard (D-40)

Repository: <repo>. Decision text: `docs/architecture/decisions.md`, D-40. Read it in full first;
where this plan and D-40 differ, D-40 wins. Field and failure tables: `docs/architecture/modules/dashboard.md`, "Target design"
and "How to check". Line numbers are from version 3.0.0 (commit 43eb0841). Phases 1 to 13 have moved much of this code; find
it by name.

Order of work, item 14: "**Dashboard.** D-40. Before the next phase: `status --json` prints schema 1 with a summary built by
`overview.py`, and `streamrag/tui` holds client code only."

Not in this phase: D-14 (`get_architecture` already prints `ctx.overview()` since phase 5; here it only follows renamed fields),
D-10 (summary cache and `summary_revision`, phase 9), D-05 (the `status --json` envelope and the state lines, phase 13),
redrawing figures (phase 17), `summary_ms` in `scale.json` (phase 16).

Two packages, built at the same time in one working copy:

- **P14-a** daemon side: `overview.py`, the `dashboard` reply, the feed, the tool that reads the summary.
- **P14-b** client side: `streamrag/tui/`, the text of `status`, user documentation and the guide.

They meet only at the contract below. It is frozen: neither side changes it alone. Neither edits a file of the other.

## State relied on (check before starting; use the real name if one differs, report it if one is missing)

- Phase 3/4: `streamrag/ipc.py` with `request(project, cmd, fields, deadline)`, `ensure_daemon(project, deadline)` and the outcomes
  `Ok(result, notices, revision, epoch)`, `DaemonError(code, message, notices, revision, epoch)`, `Unreachable`, `Timeout`.
  Ping has fifteen fields and no `instance`, `indexing`, `alive` or `revision`; `revision` and `epoch` are in the reply envelope.
  Header warnings for `too_broad` and `skipped_by_cap`, and error replies drawn as they are, may already exist from here.
- Phase 5: `ToolContext.overview()`; `get_architecture` prints fields of the summary through it.
- Phase 6: `streamrag/analysis.py`: `find_cycles(graph)` gives `Cycle(files, example)`; `find_dead_code(graph)` results carry a
  reason; both are kept per `graph.generation`. The summary still lives in `streamrag/tui/data.py`, adapted to these.
- Phase 9: `streamrag/daemon/{server,ingest,journal,notices,save}.py`. The feed ring of 100 is in `journal.py`, fed by tool calls and
  by each journal append, silent while the graph is built from nothing. The summary cache holds the revision it was built at, rebuilds at
  most once per 5 s, and the `dashboard` request and result already carry `summary_revision` (D-10).
  Sequence numbers may exist already (D-18 states them): then keep and test them.
- Phase 12: ping `parsers: {typescript: "not_started" | "running" | "restarting" | "fallback(<reason>)"}`.
- Phase 13: `status --json` prints `{schema: 1, state, reasons, indexed, total, summary}` and passes the summary through. Its code is
  expected in `streamrag/status.py`; if phase 13 kept it in `streamrag/cli.py`, edit it there. Both files belong to P14-b.

## The contract (frozen)

Request: `{cmd: "dashboard", protocol: 1, version, since, summary_revision}`. `since` is an integer, 0 at first; `summary_revision` is an
integer or null.

`result` of an ok reply, exactly these keys, with `summary` left out when it is not sent:

| Key | Value |
|---|---|
| `instance` | 8 random hexadecimal characters, made once at process start |
| `status` | the fifteen ping fields, equal to the result of `ping` |
| `events` | feed events with `seq` > `since`, oldest first |
| `next` | the `since` of the next request: the `seq` of the newest event, 0 when there never was one |
| `summary_revision` | the revision the cached summary was built at; null when none was built |
| `summary` | only when the state is `ready` or `degraded` and the request's `summary_revision` differs from the result's |

There is no `schema` key in the result and none in the summary. The keys `activity` and `revision` are gone from it.

Summary, exactly these keys:

| Key | Value |
|---|---|
| `project` | base name of the project folder |
| `files` | at most 160 `{path, dependents, group}`: files with a link to or from another file, by `dependents` descending, then path |
| `links` | at most 260 `[i, j]`, `i < j`, indexes into `files`; unique undirected pairs; by `files[i].dependents + files[j].dependents` descending, then the two paths |
| `hubs` | at most 60 `{name, file, line, callers, files}` |
| `cycles` | at most 60 `{files, example}`: sorted member paths; one shortest cycle, its first path repeated at the end |
| `unused` | at most 60 `{name, file, line, reason}` |
| `counts` | `{files, symbols, symbol_links}`, whole project; `symbol_links` is every link in the graph |
| `totals` | `{files, links, hubs, cycles, unused}`: size of each list before its limit; `links` counts unique undirected file pairs of the project |
| `languages` | at most 5 `[extension, files]`, as today |

`totals.files` is the number of linked files, `counts.files` every file with a node. The panel prints
"showing N of M files" with N = `len(files)` and M = `totals.files`.

Events. Every event has `seq`, `time` (epoch seconds), `kind` and `about` (at most 200 characters). `seq` starts at 1 in each daemon process.

| `kind` | More fields |
|---|---|
| `query` | `tool`, `ms` (whole request, catch-up included) |
| `edit` | `added`, `removed`, `changed` (integers) |
| `delete` | `removed` (integer) |

`call_tool` with `source: "dashboard"` leaves no event.

---

## P14-a: Summary, dashboard command and feed on the daemon side

### Files

| | |
|---|---|
| create | `streamrag/overview.py`, `tests/test_summary.py`, `tests/test_dashboard_command.py` |
| delete | `streamrag/tui/data.py` |
| modify | `streamrag/daemon/server.py`, `streamrag/daemon/journal.py`, `streamrag/daemon/ingest.py`, `streamrag/mcp_tools/host.py`, `streamrag/mcp_tools/overview.py`, `streamrag/mcp_tools/formatting.py` |
| docs | `docs/architecture/modules/daemon.md`, `docs/architecture/modules/mcp-tools.md`, `docs/architecture/modules/graph-model.md` |
| tests | `tests/test_daemon.py`, `tests/test_daemon_loop.py`, `tests/test_journal.py`, `tests/test_mcp_tools/test_overview.py`, `tests/test_mcp_tools/test_formatting.py`, `tests/test_mcp_tools/test_integration.py` |

Before coding run
`grep -rnE "tui\.data|tui/data|summarize|activity|handle_dashboard|symbol_links|counts\[|\"links\"" streamrag/daemon streamrag/mcp_tools tests benchmarks`.
`test_daemon_loop.py` and `test_journal.py` are where phase 9 planned its summary-cache and feed tests; if they landed elsewhere, that file
is yours. Never edit `tests/test_tui.py`, `tests/test_cli.py`, `tests/test_status.py`, `streamrag/cli.py`, `streamrag/status.py`, or anything
in `streamrag/tui/` except deleting `data.py`.

### Steps

1. **Tests first**, `tests/test_summary.py`, graphs built through the public bridge API (`reconcile`, `bulk`, `relink_pending`):
   - the exact key set of the summary, of each row, of `counts` and of `totals`; no `schema` key anywhere.
   - 200 linked files in a chain plus one unlinked file: 160 `files`, `totals.files == 200`, `counts.files == 201`, every index below 160.
   - more than 260 linked pairs: 260 `links` and `totals.links` equal to the real number of pairs.
   - `a` imports `b` and `b` imports `a`: one link with `i < j`, `totals.links == 1`. The order of `links` equals a sort written out in the test.
   - 70 unused functions: 60 rows and `totals.unused == 70`; each row has a non-empty `reason`.
   - one cycle of three files: one entry, three sorted `files`, `example` with first equal to last.
   - `counts.symbol_links == graph.edge_count`; two builds are equal; `json.loads(json.dumps(s)) == s` (lists, not tuples).
   - an empty graph: empty lists, zero counts and totals.
2. **`streamrag/overview.py`**: `git mv streamrag/tui/data.py streamrag/overview.py`, then change `summarize(graph, project_path)`
   (`data.py:14-52`) to the contract. Three constants and no other limit: `MAX_FILES = 160`, `MAX_LINKS = 260`, `MAX_ROWS = 60`. Keep
   `_folder_of`, `_groups`, `_hubs` and the selection at `data.py:33-36`. Read the graph through public methods, `streamrag.analysis` for
   cycles and unused code. `_hubs` must report its total before the cut. Functions under 50 lines.
3. **Tests first**, `tests/test_dashboard_command.py`, on a daemon object without a socket where possible:
   - the key set of the result; `status` equals the ping result; `instance` matches `[0-9a-f]{8}`, is equal in two replies and is not in ping.
   - state `loading` and `indexing`: no `summary` key, a `status`; `ready` and `degraded`: a summary; the same `summary_revision` sent back: none.
   - after n events `since=k` gives only events with `seq > k`; `next` equals the last `seq` and stays when nothing new arrived; the first event
     has `seq == 1`; 150 events leave the last 100, with `seq` 51 to 150.
   - a removed file (through `ingest`) gives one `delete` event and no `edit`; an edit gives one `edit`; the first index gives none.
   - `ms` covers the catch-up: stub the catch-up to wait 50 ms and assert `ms >= 50`. A 5,000-character argument gives an `about` of 200.
   - `source: "dashboard"` gives no event; the same call without it gives one.
   - a dashboard request counts as activity: it moves the monotonic idle clock of D-47.
   - `get_architecture` and `dashboard` at one revision build the summary once in total.
   - `integration`, fixture `real_daemon`: `cli.main(["status", "--json", project])` on a small project with a three-file cycle prints
     `schema == 1`, a summary with no `schema` key, `totals`, and one `cycles` entry with three `files`.
4. **`daemon/journal.py`** (feed; today `daemon.py:738-747`): `seq` from 1, `about` cut with `MAX_ABOUT = 200`, a lookup of events after `since`.
   The step from journal entry to event picks `delete` when the file left the graph. The entry of D-18 does not say so, and `reason ==
   "file_removed"` exists only when there were callers: let the caller in `ingest.py`, which knows it called `bridge.remove`, state it as an argument.
   Do not add a key to the journal entry: it is saved, and the round-trip test holds its key set.
5. **`daemon/server.py`** (today `daemon.py:724-759,1787-1797`): the result above; `instance = secrets.token_hex(4)` once at start; start the `ms`
   clock where the request line is read, before the catch-up; build with `streamrag.overview.summarize` through the one cache that `overview()` uses too.
   Delete the reply key `activity` and any request field `revision`. Which failed calls leave an event stays as phase 9 left it.
6. **`mcp_tools/`**: `get_architecture` follows the new shape: `counts` ("links between symbols" for `symbol_links`), `totals.links` as "file links",
   `languages`, groups with their file counts (counted from `files`, so say they cover the shown files when `totals.files` is larger), hubs with file and
   line, `totals.cycles`, `totals.unused`. No entry points, no graph access. The renderer sits in `overview.py` or `formatting.py`; `host.py` changes only if it
   imports the old module. Update fakes and shape literals in the three tool test files. Keep the phase 5 test that its counts equal those of `status --json`.
7. **Docs**: the lines of `daemon.md` (feed, `dashboard` command, the row "the daemon imports the dashboard package"), `mcp-tools.md` (`get_architecture`) and
   `graph-model.md` (lines that name `tui/data.py`, about 98 and 262) that this changes. Link to `dashboard.md` for the field table; do not copy it.

### Traps

- `streamrag/overview.py` and `streamrag/mcp_tools/overview.py` are two modules. Use absolute imports inside `mcp_tools`.
- `tests/test_tui.py` imports `streamrag.tui.data` until P14-b lands; its collection error is expected meanwhile.
- `dependents`, which ranks files and links, counts all files, not only the 160 shown.
- `summary_revision` trails the envelope `revision` for up to 5 s. Never compare the request's value with the envelope's.
- `about` joins only string arguments (`daemon.py:734`); keep that.
- `grep -rn "streamrag.tui"` also matches comments and docstrings.
- `grep -rn "perf_counter" tests` must stay empty (D-42): assert on `ms`, with no timing in the test.
- `bridge.remove` also runs for a file that is still on disk but no longer admitted (ignored, too large). It left the graph: `delete` as well.

### Done when

- `python -m pytest tests/test_summary.py tests/test_dashboard_command.py tests/test_daemon.py tests/test_daemon_loop.py tests/test_journal.py tests/test_mcp_tools -q` passes
- `grep -rn "streamrag.tui" streamrag/daemon streamrag/overview.py` is empty; `ls streamrag/tui/data.py` fails
- `grep -n "^MAX_" streamrag/overview.py` prints three lines: 160, 260, 60
- `bin/streamrag status --json . | python3 -c "import json,sys; d=json.load(sys.stdin); s=d['summary']; assert d['schema']==1 and 'schema' not in s and len(s['files'])<=160 and len(s['links'])<=260 and 'totals' in s"` exits 0, run after `bin/streamrag stop` and with the state `ready`
- a request with `since=n` returns only later events, and a file removal produces a `delete` event (both are tests above)

---

## P14-b: The dashboard as a client with one renderer

### Files

| | |
|---|---|
| modify | `streamrag/tui/app.py`, `streamrag/tui/scene.py`, `streamrag/tui/picture.py`, `streamrag/tui/views.py`, `streamrag/status.py`, `streamrag/cli.py` |
| delete | `streamrag/tui/png.py` |
| docs | `README.md`, `SETUP.md`, `CLAUDE.md`, `CHANGELOG.md`, `docs/architecture/README.md`, `docs/architecture/modules/dashboard.md`, `docs/architecture/modules/launch-cli.md` |
| tests | `tests/test_tui.py`, `tests/test_status.py`, `tests/test_cli.py` (edit); `tests/test_tui_client.py`, `tests/test_tui_runtime.py`, `tests/test_summary_format.py` (create) |

`streamrag/tui/layout.py` and `streamrag/tui/__init__.py` need no change. Do not touch `streamrag/tui/data.py` (P14-a deletes it) or anything under
`streamrag/daemon`.

### Steps

1. **Fixture.** In `tests/test_tui.py` replace the bridge-built summary (lines 10-34) by a literal written from the contract, so your tests need no code of
   P14-a. Delete `test_summary_names_hubs_cycles_and_unused` (P14-a covers it). Replace the Sculta-parametrised test (56-63) by one drawing test on
   `render_builtin`. Correct the module docstring.
2. **Tests first**, pure functions, in `tests/test_tui.py`:
   - an event `{"kind": "reindex", "about": "x", "seq": 1, "time": ...}` is drawn with its kind and `about`; a `delete` event is drawn; missing fields do not raise.
   - the panel shows "showing 3 of 9 files" (N from `files`, M from `totals.files`).
   - Risks prints the full relative paths of `example`, then the number of member files; two `__init__.py` differ; a long cycle wraps and is not cut.
     With 3 cycles and 60 unused rows at offset 40 the cycles panel shows its 3 rows. Unused rows show `reason`.
   - header: `loading`, `indexing 3/10`, `ready`, `degraded` with its reasons, `too_broad`, `skipped_by_cap`, the `parsers.typescript` value, an error line, `counts.files`,
     `counts.symbols` and `totals.links` as "file links".
   - `split_keys(b"\x1b[5~a") == ["\x1b[5~", "a"]`; `b"\x1b[3~"`, `b"\x1b[1;5C"` and `b"\x1bOP"` stay whole; typing PageUp into the search box leaves it unchanged; PageUp outside it does nothing.
   - `to_text` on an `Image(size, rows)`.
3. **Tests first**, polling and search, `tests/test_tui_client.py`, with a stubbed `ipc.request`:
   - revision 5 served with `summary_revision` 4, then 5: requests carry null, then 4, and the new summary is taken.
   - `instance` changes: that reply's events and summary are dropped, the next request has `since == 0` and `summary_revision` null. An instance that changes in every reply gives no tight loop.
   - `since` equals the last `next`; events add up to at most the last 100.
   - `DaemonError` shows its code and message and `Timeout` shows "daemon busy", never "not running"; `Unreachable` and `version_mismatch` call `ipc.ensure_daemon` with 15 s.
   - a request that raises publishes one error line, the loop goes on, and the line leaves after the next good reply.
   - search: Enter returns at once while the stub blocks, the screen says it is asking, the answer arrives later; Esc drops a late answer; the latest of two searches wins. The request carries
     `source: "dashboard"` and `deadline_ms` 20000; notices are shown above the answer, an error as `code: message`.
4. **Tests first**, `tests/test_tui_runtime.py`:
   - a painter whose render raises publishes one error line, its thread lives, and it draws again once render works. `show()` does no layout (patch `positions` to raise, call `show`).
   - with the spin paused and the same reply on each poll, `Live.update` is called 0 times in 1 s after the first draw; a key, a changed status, a new frame and a resize each cause a draw; the Live tab draws once per second.
   - in a `pty` subprocess, SIGTERM and SIGHUP restore the saved termios flags and leave the alternate screen (`\x1b[?1049l`).
   - `streamrag tui` and `streamrag` with no command, stdin not a terminal: exit 2 and the one line that names `streamrag status`; no daemon is started.
5. **`picture.py`, `scene.py`, `png.py`.** Move `Pixel` and `Image` (`png.py:7-15`) to `picture.py`; `Image` becomes `Image(size, rows)` and `to_text` (55-72) reads `size`. In `scene.py` delete
   `find_sculta`, `_vec`, `to_sculta`, `_without_background`, `render_with_sculta`, `render`, `MAX_BALLS`, `MAX_TUBES`, `RENDER_TIMEOUT_SECONDS` and the imports they leave behind; keep the name
   `render_builtin`. It draws every file and link it is given. Rewrite the docstring and the comment at line 97: no word "Sculta". Delete `png.py`.
6. **`app.py`, painter.** `show` stores the summary only; the painter thread runs `positions` when it sees a new summary object. Key the frame cache by that object and the area, not by the revision number: after a daemon restart the
   same number can name another graph. One method per step so tests call it directly; `run` wraps each step, publishes the error, waits 1 s and goes on.
7. **`app.py`, poll and search.** The contract above; store the result's `summary_revision`, never the reply's `revision`. The poll thread only fetches. On a new `instance` ask again at once, but wait the normal second when that happens twice in a row.
   `events` in a `deque(maxlen=100)`. Search on a daemon thread with a request counter.
8. **`app.py`, screen loop.** Draw only when something asks for it. Suggested: `os.pipe()` that the threads and a SIGWINCH handler write one byte to, `select` on the keyboard and the pipe, timeout 1 s on the Live tab and none elsewhere. The poll wakes the loop only when status, events,
   summary or error changed; the painter only when it publishes a new frame. `split_keys` (213-220) with one regular expression: `\x1b\[[\x30-\x3f]*[\x20-\x2f]*[\x40-\x7e]`, `\x1bO.`, else one character.
9. **`app.py`, signals.** In `Dashboard.run` install SIGTERM and SIGHUP handlers that raise `SystemExit(128 + n)`, so `Live` and the `finally` block unwind; restore the earlier handlers in `finally`. After SIGHUP the terminal can be gone: catch `termios.error` and `OSError` around the restore and no others.
   Delete the tip (231-232). Keep the line and exit code 2 at 226-229.
10. **`views.py`.** `activity_line` (128-135): three kinds and a generic row. `side_panel` (70-83): the "showing N of M files" line, taken off the row count. `risks` (101-119): each panel clamps the shared offset to its own length; wrap the cycles to the panel width into a flat list of
    lines and scroll that list, so nothing is unreachable. `header` (25-39): states, warnings, parser, error, counts. Text from the daemon goes through `Text`, never markup. `app._body` (153-169) clamps to the longer panel.
11. **`status`** (`streamrag/status.py`, today `cli.py:73-84`): text prints `totals.links` as "file links", `counts.symbol_links` as "links between symbols" and `totals.cycles` (not `len(cycles)`, cut at 60). `--json` stays a pass-through. Remove what is left of the Sculta check in `cli.py`
    (116, 140-141) if phase 13 left any. Update the literals in `test_status.py` and `test_cli.py`; test that `doctor` prints no "3D map" line.
12. **Docs.** `dashboard.md`: describe the code as built, with the summary field by field in one table, the event table, and the rule that `schema: 1` of the `status --json` envelope covers envelope and summary. No new page: the guide has fifteen module pages.
    `tests/test_summary_format.py` parses that table and compares its field names with the keys `streamrag.overview.summarize` returns on a small graph (it passes once P14-a has landed).
    `README.md:79-80`: delete the Sculta sentence, say the map is drawn by a built-in renderer. `SETUP.md:23`: delete the row in the same change as `find_sculta`; a test holds that table equal to the variables read. `CLAUDE.md`: the `streamrag/tui/` row without `data`, a row for `streamrag/overview.py`.
    `CHANGELOG.md`, unreleased section: the renderer and `STREAMRAG_SCULTA` removed, the summary's new and dropped fields, `delete` events. `docs/architecture/README.md`: rewrite "Dashboard", say that an open dashboard keeps its daemon alive because each poll counts as a request, no Sculta sentence and no Sculta
    in the picture's alt text, correct the source map. `launch-cli.md`: the Sculta, `_dashboard_data` and `counts.links` lines.

### Traps

- `grep -rni sculta streamrag README.md SETUP.md` ignores case and covers comments. The statement that the guide's figures are modelled in Sculta stays (`docs/`, `CHANGELOG.md`).
- `figures/scenes/dashboard.py:35` still draws the words "Sculta, or a built-in renderer"; phase 17 redraws it. Do not edit scenes.
- `grep -n "MAX_" streamrag/tui/*.py` must be empty: name the ring length and other constants differently.
- `positions` takes 0.5 to 0.8 s for 160 files, so it must not run on the poll or UI thread.
- A painter failure must not become a tight loop, nor leave a stale error after recovery. Painter and poll have an error each; a good poll must not clear the painter's.
- `MapPainter.start` is called in `Dashboard.__init__` and patched out by the fixture (`test_tui.py:41`); keep that seam.
- `signal.signal` works only in the main thread; tests that call `run` in another thread raise.
- `test_any_terminal_size` runs at 20x6: new lines must not push a panel below one row.
- `grep -rn "perf_counter" tests` must stay empty (D-42); use `time.monotonic` and events.
- Tests set `STREAMRAG_DISABLE_DAEMON`; patch `ipc.ensure_daemon` through the module.

### Done when

- `python -m pytest tests/test_tui.py tests/test_tui_client.py tests/test_tui_runtime.py tests/test_status.py tests/test_cli.py -q` passes
- `ls streamrag/tui/png.py` fails; `grep -rni sculta streamrag README.md SETUP.md` is empty; `grep -n "MAX_" streamrag/tui/*.py` is empty
- `grep -rnE "streamrag\.(graph|bridge|daemon|overview|storage|analysis)" streamrag/tui` is empty
- `python3 -c "from streamrag.tui.app import split_keys; assert split_keys(b'\x1b[5~a') == ['\x1b[5~', 'a']"` exits 0
- `bin/streamrag tui < /dev/null; test $? -eq 2` succeeds
- after P14-a: `python -m pytest tests/test_summary_format.py -q` passes, and `bin/streamrag tui` was opened once by hand on this repository: map, Hotspots, Risks, Live, search, quit

---

## After both packages

Whoever finishes last: `python -m pytest tests/ -q`; the greps of both sections; `ruff check --select E9,F streamrag hooks scripts tests benchmarks`;
`bin/streamrag status --json` against a fresh daemon; the settings-table and link tests of the guide.

Notes for other phases: phase 15 writes the description of `get_architecture` from its output here. Phase 16 times `streamrag.overview.summarize(graph, project_path)`.
Phase 17 redraws `dashboard` and `m-dashboard`; there is no `modules/summary-format.md`.
