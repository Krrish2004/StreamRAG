# Phase 9: Daemon ingestion (D-21, D-18, D-19, D-10, D-47, and the last part of D-22)

Four packages in one shared working copy. No file is in two packages.

| Package | What | Start |
|---|---|---|
| P09-a | The package split: `server.py`, `notices.py`, `__main__.py`; socket limits, idle clock, log, summary cache | first, step 1 at once |
| P09-b | `ingest.py`: discovery, listings, `ingest`, index pass, watcher, catch-up, relink drain, `index_project` | with a and c |
| P09-c | `journal.py`, `save.py`, the state file's journal part, tool host, `session_changes` | with a and b |
| P09-d | The old engine leaves (`streamrag/v2/`, `_versioned`, `version`); hook, accuracy run, contract tests and guide move over | deletions at once, gate steps after a, b, c |

**Gate to phase 10** (order of work): `ls streamrag/v2` fails, one ingestion function, a hard cap, one revision with an epoch, and a
journal. Here also: the suite is green and `python benchmarks/accuracy/run.py --check` passes through `index_project`.

`docs/architecture/decisions.md` wins over this file. Read D-10, D-18, D-19, D-20, D-21, D-22 (Order), D-27, D-47 in full before starting.
Evidence line numbers there are of commit 43eb0841; phases 1 to 8 moved the code, so find things by name.
Tests first. No emojis. No file over 800 lines. No `git stash`, `checkout`, `reset` or `clean` in the shared copy.
Use a short temporary home under `/tmp` for anything that opens a socket (path limit about 104 bytes).

## Not in this phase

| Item | Phase |
|---|---|
| `broken_callers` notice; the general proxy rule for a new epoch; the edit hook as a 40-line notifier, `additionalContext`, the 600-character text, the 5 s "newest entry" rule (D-26, D-23) | 10 |
| `get_compact_summary`, `pre_compact.py` (D-25) | 10 |
| `read_record` / `write_record`, load reasons, no age rule, no deletion on load, `fsync`, `MAX_STATE_BYTES`, the 10 s limit on the last save, per-session state files, format 4 stamp (D-39) | 11 |
| `build_registry`, `NodeParser`, `parsers/node.py`, `fallback_parser` (D-37) | 12 |
| `streamrag reindex`, `stop` (D-04) | 13 |
| `overview.py`, feed kind `delete`, `since` / `events` / `next` in the dashboard result, `ms` over the whole request (D-40) | 14 |
| `scale.py`, `scale.json` with `summary_ms`, the other flags of the accuracy run (D-41) | 16 |

## State relied on (check first; report what is missing, do not build it in a file that is not yours)

- Phase 1: `tests/test_contracts.py`, `tests/contract_kit.py`; `run.py` has `--write`, `--check`, `--language`; `accuracy.json` is committed.
- Phase 2: `streamrag/v2/` holds `__init__.py`, `debouncer.py`, `versioned_graph.py` and until phases 7 and 8 also `shadow_ast.py`,
  `semantic_path.py`. Sender test for the command table exists (planned name `tests/test_daemon_commands.py`). `rescan` is gone.
- Phase 3 and 4: `paths.py` (all names, no PID file), `ipc.py` (`request`, `request_id`, `ensure_daemon`, `Ok/DaemonError/Unreachable/Timeout`),
  protocol 1, envelopes with `notices`, `revision`, `epoch`; ping with fifteen fields; the notice builder; deadlines; the states of D-20 with
  listen-first loading and retries after 5/30/120 s, all inside `streamrag/daemon.py`. The proxy sends `epoch`, `base_revision`,
  `seen_revision` and pings once at start (D-44). `get_graph_snapshot` is gone; `get_session_changes` and `process_change` are still there.
- Phase 5: `mcp_tools/table.py`, `ToolHost`, `ToolContext` (`project_path`, `graph`, `bridge`, `journal`, `base_revision`, `deadline`,
  `overview()`, `file_status()`, `notice()`), perhaps with stand-ins for `journal` and `file_status`.
- Phase 7: `registry.extract(file_path, source)` with its own pool of 4 threads and 5 s budget; `MAX_SOURCE_BYTES` in `languages/registry.py`.
- Phase 8: `content_hash(data: bytes)`, `extract`, `apply(rel, hash, result)`, `reconcile` (tests only), `remove`, `bulk()`,
  `relink_pending(max_nodes)`, `pending_relinks`, `is_current`, `tracked_files()`, `failed_files()`, `link_failures()`, `affected_files`,
  `exports`, `revision`, `epoch`, `export_state()`, `from_state(state, registry)`,
  `ChangeSet(file, revision, status, reason, added, changed, removed, breaking, warnings, deferred)`, `RELINK_SLICE = 200`.
- Decisions disagree on when the bridge's own `process_change` and `resolve_all_edges` leave: D-27 lists them for phase 8, the order of work
  keeps the accuracy run on them until phase 9. Whatever is left of them goes here (P09-d), after `run.py` is moved.

## Interface between the packages (frozen; nobody changes it alone)

```python
# streamrag/daemon/server.py  (P09-a). __init__.py holds no logic: import from the submodules, tests too.
class StreamRAGDaemon:
    project_path: str
    bridge: DeltaGraphBridge | None      # None while state is "loading"
    ingest: Ingestor ; journal: Journal ; feed: Feed ; saver: Saver
    state: str ; reasons: list[str]      # derived: ingest.reasons + saver.reasons
    def overview(self) -> dict           # the cached summary
def run(project_path: str) -> None       # called by __main__.main

# streamrag/daemon/notices.py  (P09-a)
def build(daemon, request: dict, reported: Sequence[dict]) -> list[dict]   # D-08 order, one per code, message <= 200 characters

# streamrag/daemon/ingest.py  (P09-b)
@dataclass(frozen=True)
class Listing:
    number: int
    files: Mapping[str, tuple[int, int]]     # rel_path -> (size, mtime_ns)
    skipped: Mapping[str, str]               # rel_path -> "too_large" | "over_cap" | "submodule" (a submodule by its root)
@dataclass(frozen=True)
class IngestResult:
    status: str                              # "applied" | "current" | "removed" | "not_admitted" | "failed"
    change_set: ChangeSet | None
class Ingestor:
    def __init__(self, project_path: str, *, max_files: int | None = None): ...      # builds the one registry (self.registry)
    def attach(self, bridge, journal, feed, on_change: Callable[[], None]) -> None    # after loading, on the loop
    async def ingest(self, rel_path: str) -> IngestResult
    def relative(self, path: str) -> str     # absolute path -> rel_path; BadArguments for a relative or outside path
    async def catch_up(self, deadline: float) -> int           # files still pending; at most CATCH_UP_SECONDS
    async def run_forever(self) -> None      # index pass with retries, then watcher; the relink drain
    async def stop(self) -> None             # cancel the tasks, stop the parser processes this daemon started
    def skip_reason(self, rel_path: str) -> str | None
    listing: Listing | None ; indexing: bool ; building: bool ; indexed: int ; total: int
    skipped_by_cap: int ; too_broad: bool ; reasons: list[str] ; parsers: dict[str, str]
@contextmanager
def index_project(root, files=None) -> Iterator[DeltaGraphBridge]     # synchronous; first-index path, closes the parser on exit

# streamrag/daemon/journal.py  (P09-c)
JOURNAL_LIMIT = 500 ; FEED_LIMIT = 100
class Journal:
    dropped_through: int                                             # 0 when nothing was dropped
    def append(self, change: ChangeSet) -> dict | None               # None when the five lists are all empty
    def since(self, revision: int) -> tuple[list[dict], bool]        # oldest first; True when revision < dropped_through
    def export_state(self) -> dict                                   # {"entries": [...], "dropped_through": n}
    @classmethod
    def from_state(cls, state: dict) -> "Journal"                    # ValueError on a malformed part
class Feed:                                                          # memory only
    def query(self, tool: str, about: str, ms: float) -> None
    def edit(self, entry: dict) -> None
    def events(self) -> list[dict]                                   # each has "seq", from 1 in each process
def note_for(change: ChangeSet | None) -> str | None                 # interim text for the hook, None without breaking items; phase 10 replaces it

# streamrag/daemon/save.py  (P09-c)
@dataclass(frozen=True)
class Loaded: bridge: DeltaGraphBridge; journal: Journal; from_disk: bool
def load(project_path: str, registry) -> Loaded                      # safe in a pool thread, shares nothing
class Saver:
    def __init__(self, project_path, may_save: Callable[[], bool]): ...
    def attach(self, bridge, journal) -> None
    def mark_dirty(self) -> None
    async def save(self) -> bool                                     # writes when dirty and allowed; never two at a time
    async def mark_running(self) -> None                             # after a load: one write with final false
    async def close(self) -> None                                    # waits for a running write, writes final true
    last_save_error: str | None ; reasons: list[str]                 # ["save_failing"] after three failures in a row
```

`daemon.py` and the package `daemon/` cannot exist together. **P09-a's first act, within minutes:** `git mv streamrag/daemon.py
streamrag/daemon/server.py`, add `__init__.py` (docstring only) and `__main__.py`, fix the imports of tests to `streamrag.daemon.server`,
tell the others. Then P09-b and P09-c create their files and land the signatures above early. P09-a deletes the old
ingestion, session and save code from `server.py` when theirs is in. Daemon tests are red in between; that is expected.

---

## P09-a: Server, notices, socket limits and the summary

**Decisions.** D-21 (all but `ingest.py`, `journal.py`, `save.py`), D-47, the summary, loading and "daemon busy" parts of D-10, the commands of D-18.

**Files.**
Create `streamrag/daemon/__init__.py`, `streamrag/daemon/__main__.py`, `streamrag/daemon/server.py`, `streamrag/daemon/notices.py`,
`tests/test_daemon_socket.py`, `tests/test_daemon_loop.py`. Delete `streamrag/daemon.py`.
Modify `streamrag/ipc.py`, `streamrag/paths.py`, `streamrag/tui/app.py`, `tests/test_daemon.py`, `tests/test_daemon_protocol.py`,
`tests/test_daemon_states.py`, `tests/test_tool_deadline.py`, `tests/test_ipc.py`, `tests/test_one_daemon.py`, `tests/test_tui.py`.
(The five protocol and state test files are named by the phase 3 and 4 plans; if those phases used other names, the files with that content.)

**Tests first.**

`tests/test_daemon_socket.py` (D-47):
1. Real daemon in a temporary home with umask 022: mode 0600 on socket, lock, log and state file, 0700 on the state directory; also 0700
   when the directory existed before with 0755.
2. A request line of 70,000 bytes gets `bad_request`; the client reads that reply, not a broken pipe.
3. A connection that sends nothing is closed after `CLIENT_READ_TIMEOUT` (patched small; the constant is asserted to be 10) with no reply.
4. 64 idle connections open: the 65th gets `{ok: false, error.code: "busy", notices: []}`; after one closes, a request is served.
5. `time.time` patched two hours forward: the daemon keeps running. `STREAMRAG_IDLE_SECONDS=1` and no request: exit within 3 s.
6. A second client start leaves the earlier log lines; a log grown over 1 MB becomes `daemon_<id>.log.1` after one tick and the log is under 1 MB.
7. `shutdown` while a write is stubbed to sleep 1 s: afterwards a complete state file and a free lock.

`tests/test_daemon_loop.py` (D-10):
1. Ping in under 200 ms in each of three cases: state write stubbed to sleep 3 s; state read stubbed to sleep 3 s (ping says `loading`, a
   `call_tool` sent meanwhile is answered after it); extractor stubbed to sleep 3 s during an ingestion.
2. `bridge.apply` patched to record its thread: always the loop's; a parse counter inside it stays 0.
3. Two dashboard requests 1 s apart after two revision bumps build the summary once; the second result has `summary_revision` below the
   envelope `revision`; sending that value back gives no `summary`; after 5 s (injected clock) it is rebuilt and sent.
4. A fake daemon that accepts and never answers gives outcome `Timeout`; the dashboard shows "daemon busy".
5. `notify_change`: a relative path and an absolute path outside the project give `bad_request`; an applied edit that breaks a caller gives
   `{note: <text>}`, every other case `{note: null}`; the revision in the envelope is the one after the edit.
6. A tool call with another epoch and `seen_revision: 900` is answered with the daemon's epoch and `base_revision` 0 in the context.

**Steps.**

1. The move described above. `__main__.py`: `argparse` with `--project-path`, logging to stderr at INFO, recursion limit 5,000, `server.run`.
   `python -m streamrag.daemon` in `ipc.py` stays the start command. Remove the `sys.path` edits and `CLAUDE_PLUGIN_ROOT`: the code root is
   three `dirname` calls above `server.py` now, not two.
2. Start-up order in `run`: `os.umask(0o077)` before anything is created; instance lock; socket with `limit=MAX_REQUEST_BYTES`; only then
   `save.load(...)` in the pool, swapped in by one assignment on the loop; `await saver.mark_running()`; `ingest.attach(...)`;
   `ingest.run_forever()`. Without a usable file the journal and bridge are empty and nothing is written before the first index completes.
3. Command table: exactly `ping`, `shutdown`, `call_tool`, `dashboard`, `notify_change`, plus `get_compact_summary` until phase 10. Delete
   `process_change` and `get_session_changes` with their handlers and helpers. Handlers may be coroutines. `notify_change`:
   `rel = ingest.relative(path)`, `result = await ingest.ingest(rel)`, `{note: note_for(result.change_set)}`.
4. Limits of D-47: `MAX_REQUEST_BYTES = 65_536`, `MAX_CONNECTIONS = 64`, `CLIENT_READ_TIMEOUT = 10.0`, idle time from `time.monotonic()`, read when
   a request line arrives and at each tick; tick length `min(60, idle limit)`.
5. `paths.py`: create the state directory with 0700 and set 0700 on an existing one. No `os.chmod` in `streamrag/daemon`.
6. `ipc.py`: open the log in append mode with mode 0600 (`os.open(..., O_APPEND | O_CREAT, 0o600)`) for the child's stdout and stderr.
   `busy` is a `DaemonError`, never retried.
7. Log size check at start (after the lock) and at each tick: over 1,000,000 bytes, copy to `daemon_<id>.log.1` and truncate to zero. No
   `RotatingFileHandler`. Log each parser start and git failure.
8. Summary cache: `(revision, summary, built_at)`, rebuild at most once per `SUMMARY_MIN_SECONDS = 5.0`, first built on the first request in
   `ready` or `degraded`. Request field `summary_revision`, result field always `summary_revision`, `summary` only when they differ. Phase 14
   changes the rest of this reply; keep `status` and `activity` (= `feed.events()`) and add nothing else. In `tui/app.py`, `poll` stores the
   result's `summary_revision`, never the envelope revision, and sends it back; it goes back to `None` when the daemon was unreachable.
9. `notices.py`: move the builder out. `relink_pending` counts `bridge.pending_relinks` plus `len(bridge.link_failures())`. Remove the
   expected-failure marks of the `relink_pending` and `journal_truncated` cases; `fallback_parser` (12) and `broken_callers` (10) keep theirs.
10. Shutdown (command, SIGTERM, SIGINT, idle exit) is one path: stop accepting, `ingest.stop()`, `saver.close()`, remove the socket, release the lock.

**Traps.**

- A client that is still sending when the server answers `busy` or `bad_request` gets EPIPE before it reads. The server drains a bounded amount
  of input before it closes, and `ipc` still tries to read a reply after a failed send.
- `busy` has to be answered before the request is read, and must not count as activity for the idle clock.
- `get_compact_summary` must keep working until phase 10 removes it; use public bridge methods.
- `summarize` is still in `streamrag/tui/data.py` until phase 14. The import stays; do not move it.
- Cancelling a task that awaits `run_in_executor` does not stop the thread. The old `_cleanup` cancelled the save and saved again: two writers.
- `revision` and `epoch` are `null` while `loading`.

**Done when.**

- `python -m pytest tests/test_daemon_socket.py tests/test_daemon_loop.py tests/test_daemon.py tests/test_daemon_protocol.py tests/test_daemon_states.py tests/test_tool_deadline.py tests/test_ipc.py tests/test_one_daemon.py tests/test_tui.py -q` passes.
- `(cd streamrag/daemon && ls *.py)` prints exactly `__init__.py __main__.py ingest.py journal.py notices.py save.py server.py`; `ls streamrag/daemon.py` fails.
- `wc -l streamrag/daemon/*.py` shows no file over 800 lines.
- `grep -n "time.time()" streamrag/daemon/server.py`, `grep -rn --include=*.py "os.chmod" streamrag/daemon` and
  `grep -rn --include=*.py "CLAUDE_PLUGIN_ROOT" streamrag/daemon` are empty.
- `grep -rnE --include=*.py "_apply_content|_process_file_change|_graph_revision|\._session_changes|get_session_changes|DebounceTier|_debounce_" streamrag/daemon` is empty.

---

## P09-b: One ingestion path, a hard cap and numbered listings

**Decisions.** D-18 (argument, admission, steps, result, in-process index), D-19 whole, the index pass, retry and "requests never index" of D-20,
the ingestion split of D-10, the drain of D-31.

**Files.** Create `streamrag/daemon/ingest.py`, `tests/test_ingest.py`, `tests/test_listing.py`, `tests/test_index_project.py`.
Modify `tests/test_file_watcher.py`, `tests/test_auto_init.py`, `tests/test_launch_regressions.py`.
Delete `tests/test_live_mcp_integration.py` (its last test, the watcher one, goes with D-18; if an earlier phase renamed it, that file).

**Tests first.**

`tests/test_ingest.py`:
1. One edit delivered by watcher, catch-up and `ingest` in each of the six orders: one journal entry, revision +1.
2. A file removal: revision +1, one entry. A docstring-only edit that moves lines: revision +1, no entry. Same bytes again: neither.
3. An ignored file and a file of 2,000,000 bytes given to `ingest`: `not_admitted`; `graph.compute_hash()` and revision unchanged.
4. An indexed file that grows past the limit loses its nodes, entry warning `too_large`; newly ignored gives `ignored`; pushed out by a file that
   sorts earlier gives `over_cap`. A deleted file has no warning.
5. First index of a six-file fixture: journal and feed empty, revision above 0, state `ready` only when the relink queue is empty.
6. Restart with two files changed on disk: two entries; only those two are parsed.
7. Two `ingest` calls for one path with the first read held: the second waits, compares the hash again and answers `current`; `apply` ran once.
8. Bytes that are not UTF-8: `failed` with reason `parser_error`, old nodes kept, and the same bytes are not parsed twice.
9. A first index made to raise once: `index_failed`, then clear after the retry. One that always raises is attempted four times and no more.
10. `apply` raising nothing but returning `failed` for one file does not stop the pass (keep `test_one_unreadable_file_does_not_stop_indexing`).
11. 60 changed files are all read by one `catch_up` with a long deadline; a short deadline returns the pending count.

`tests/test_listing.py`:
1. Cap 3 and 6 files: 3 tracked after the index, one catch-up, one watcher pass and a restart; `skipped_by_cap == 3` each time.
2. Listing 1 applied after listing 2 changes nothing. A file created and ingested after a listing started survives that listing.
3. git made to fail (a fake `git` first on PATH): reason `listing_failed`, file set unchanged, `os.walk` not called; git restored: reason gone.
4. Five `call_tool` requests together run the listing function at most twice. A call sent after a write, while an older listing runs, sees the file.
5. A submodule holding `a.py`: not in the graph, `skip_reason("sub/a.py") == "submodule"`. An untracked nested repository behaves the same.
6. A 2,000,000 byte file is never opened (patched `open`) and is in `skipped` with `too_large`.
7. No `.git`: walk, decided once; a `.git` that appears later does not change it.
8. Keep `test_source_folders_named_like_build_output`.

`tests/test_index_project.py`: the graph equals the daemon's first index on the six-file fixture (nodes with spans, links with `via`); with `files=` only
those are indexed, also when git ignores their folder; the parser process it started is gone after the block, also after an exception.

**Steps.**

1. **Discovery**, one function in the pool, rules in the order of D-19: inside the project (`realpath` for symbolic links only), extension, listed by
   `git ls-files -co --exclude-standard -z`, not in a submodule, one `os.stat` for size and `mtime_ns`, cap over the sorted list. Recognise a submodule
   BEFORE the extension rule: its path has no extension; it is a real directory, not a symbolic link, and an untracked nested repository is
   printed with a trailing slash. Keep today's `GIT_SKIP_DIRS`, `SKIP_DIRS` and dot-folder rules; D-19 does not name them, so say so in your report.
   git or walk is decided once: `.git` at the project root, found without a subprocess as `paths.resolve_project` does.
2. **Sharing.** One listing at a time. A caller uses only a listing that started after it asked; callers that arrive during one share the next.
   The number is taken on the loop before the pool starts. The watcher skips its pass when a listing started within the current interval.
3. **`ingest(rel)`**: per-path serialisation. Path in the held listing: go on. Not in it: take a new listing first; still not in it: if
   tracked, `bridge.remove` and an entry with the rule as warning when the file still exists (`dataclasses.replace(change, warnings=...)`), else
   `not_admitted`. Admitted: in the pool `os.stat`, read, `content_hash`; on the loop `is_current` ends it; in the pool decode and `bridge.extract`;
   on the loop `bridge.apply`, then in the same turn `journal.append`, `feed.edit`, `on_change`. A read that fails with another `OSError` keeps the
   nodes, is logged, and does not record the `(size, mtime_ns)` pair. A file that grew over the limit between listing and read is `too_large`.
4. **Watcher and catch-up** share one function: paths whose pair differs from the pair last applied, newest first, 20 per slice, then
   tracked paths the listing lost. Removals only from the newest listing. Both start after the first pass.
5. **Index pass.** Empty bridge: `building = True`, inside `bridge.bulk()`, no journal, no feed, done when `pending_relinks == 0`. Otherwise plain
   `ingest` per file. `indexing` is true for the whole pass. Retries 5, 30, 120 s, then no more. No listing yet because git fails: keep
   `listing_failed`, try again at the watcher interval, and do not count it as a failed pass. `CancelledError` passes through.
6. **Drain.** One task: while `bridge.pending_relinks`, `relink_pending(RELINK_SLICE)`, `on_change()`, `await asyncio.sleep(0)`. It sleeps on an
   `asyncio.Event`, not on a timer.
7. **Registry and parsers.** The only `create_default_registry()` call outside tests moves here (phase 12 turns it into `build_registry`). Start native
   parsers in the pool on the first file that needs one; `stop()` keeps today's rule not to stop parsers another project's daemon uses.
8. **`index_project(root, files=None)`** runs the same coroutine with `asyncio.run`, an in-memory journal and feed, and no socket or state file. `files`
   replaces the git listing (the accuracy cache lies in a git-ignored folder); extension and size rules still hold.
9. Rewrite the three modified test files on `Ingestor`; drop the rescan, buffered-edit and `_maybe_auto_init` tests. Leave the launcher tests in
   `test_launch_regressions.py` as they are.

**Traps.**

- `notify_change` can arrive while `bulk()` is open: the file is applied inside it and gives no entry and no note. Do not hold one lock for the whole index.
- The registry guard has its own pool, so waiting for it from the loop's pool cannot deadlock. Do not submit ingestion to the guard's pool.
- A client that gives up closes its socket; an `ingest` that started must finish (`asyncio.shield`).
- Stat before read, so a write between the two is seen on the next pass.
- `on_change` also after status `unchanged`: a hash was recorded, and without a save the file is parsed again at each restart.
- `ingest` never changes the revision. The bridge does.
- The home folder and `/` are `too_broad`: an empty listing, no git call.

**Done when.**

- `python -m pytest tests/test_ingest.py tests/test_listing.py tests/test_index_project.py tests/test_file_watcher.py tests/test_auto_init.py tests/test_launch_regressions.py -q` passes.
- `grep -rnE --include=*.py "bridge\.(apply|remove|extract)\(" streamrag/daemon` matches only `ingest.py`; `bridge.reconcile` is not called under `streamrag/daemon`.
- `grep -rnE --include=*.py "_maybe_auto_init|MAX_FILE_BYTES|_cleanup_deleted_files" streamrag` is empty.
- `grep -rn --include=*.py "os.walk\|ls-files" streamrag` matches only `streamrag/daemon/ingest.py`.
- `ls tests/test_live_mcp_integration.py` fails.

---

## P09-c: Journal, saver and what "session" means

**Decisions.** D-18 (journal, saved state, session, feed), `journal.py` and `save.py` of D-21 with its four save triggers, saves off the loop (D-10), the state
keys `graph_version` and `version_vector` of D-22, `file_status` over the listing (D-19, D-11).

**Files.** Create `streamrag/daemon/journal.py`, `streamrag/daemon/save.py`, `tests/test_journal.py`, `tests/test_saver.py`,
`tests/test_mcp_tools/test_session_context.py`. Modify `streamrag/storage/memory.py`, `streamrag/mcp_tools/host.py`,
`streamrag/mcp_tools/tracking.py`, `streamrag/mcp_tools/table.py`, `tests/test_storage.py`, `tests/test_storage_memory.py`,
`tests/test_mcp_tools/test_tracking.py`, `tests/test_mcp_tools/fakes.py`.

**Tests first.**

`tests/test_journal.py`: 600 appends leave 500, `dropped_through` is the revision of the newest dropped entry, `since(0)` is truncated and
`since(dropped_through)` is not; three entries and `since(0)` are not truncated, whatever their revisions; an entry has exactly the eight keys
`revision, time, file, added, changed, removed, breaking, warnings` and survives JSON; a change set with five empty lists appends nothing, one with only a
warning appends; `from_state(export_state())` is equal, also through JSON, and keeps the ring's limit; a malformed part raises `ValueError`; the feed holds
100, has `seq` from 1, and is in no saved record; `note_for` names the removed or renamed name and its callers, and is `None` without breaking items.
`tests/test_saver.py`: two triggers 10 ms apart during a 1 s write call the write once, the next tick writes again; a change after the encode stays dirty; a
failing write keeps dirty and sets `last_save_error`, the third gives `save_failing`, one success clears both; the write receives `bytes` on another thread
while the record is built on the caller's; nothing is written, and `export_state` is not called, with a node on the relink queue or with `may_save()` false;
`close()` waits for the running write and leaves `final: true` with the last revision; after a load the file says `final: false` before the first `apply`;
loading `final: true` gives equal revision, epoch and journal; loading `final: false` gives the same graph and revision, a new epoch and an empty journal; a
record without a `graph` or `journal` part loads as nothing; no key `graph_version` or `version_vector`; the temporary file is `graph_<id>.json.tmp`.
`tests/test_mcp_tools/test_tracking.py` (rewrite): entries after the revision merged per file; added then removed is listed in neither, removed then added is
changed; breaking items with each caller's file and line; `since_revision=3` and no argument (`base_revision`) give their own answers; no fallback attribute.
`tests/test_mcp_tools/test_session_context.py`: a truncated journal and a request with another epoch each give one `journal_truncated` notice; with another epoch
`base_revision` is 0; `file_status` returns `too_large`, `over_cap`, `submodule`, `failed`, `unsupported`, `indexed` and `unknown`.

**Steps.**

1. `journal.py`. `append` copies tuples to lists once and gives that one dict to the caller and the feed. The entry's revision is
   `change.revision`. `dropped_through` moves when the ring drops. Gaps between revisions are normal: never infer loss from one.
2. `Feed.edit` keeps `kind: "edit"` and counts, also for a removal: `tui/views.py` raises `KeyError` on another kind until phase 14.
3. `save.py`. Record: `{<stamp as today>, saved_at, final, graph: bridge.export_state(), journal: journal.export_state()}`, encoded with `json.dumps` on the loop; the
   worker gets bytes. Triggers: after a load (`mark_running`), every 60 s when dirty (P09-a's tick), once when an index pass completes, and `close`. Clear
   dirty at the encode, set it again on failure. `load` drops the epoch from the graph part and the journal when `final` is not true.
4. `storage/memory.py`, smallest change that serves this: `save_project_state(data: bytes, project_path)` writes `graph_<id>.json.tmp` (name from `paths.py`)
   and `os.replace`s it; `load_project_state(project_path)` returns the decoded record or `None` and no longer builds a bridge. Remove both version keys and the
   `VersionedGraph` import. Keep the age rule, the deletion of a corrupt file and the per-session functions: phase 11 replaces the file. An older record has no
   `graph` part and is unusable, which costs one index.
5. `host.py`: `journal`, `base_revision` and `deadline` from the request. When the request's epoch differs from the bridge's, `base_revision` is 0 and any tool that
   reads `ctx.journal` gets the `journal_truncated` notice. `file_status` asks `daemon.ingest.skip_reason`, `bridge.failed_files()`, `bridge.tracked_files()` and
   the registry, and never the disk.
6. `tracking.py`: `session_changes(ctx, since_revision=None, limit=...)`; `None` means `ctx.base_revision`; report truncation with `ctx.notice`. `table.py`:
   the description names "since this agent session began" and holds nothing live.

**Traps.**

- Inside `bulk()` the relink queue is empty although no link exists. A save there stores hashes that are current and links that are missing, and no restart
  repairs it. That is what `may_save` is for: P09-a passes `lambda: not ingest.building`. A shutdown in that state writes nothing, `close()` included.
- `mark_running` runs even though nothing is dirty; without it a crash right after a clean start would keep the old epoch.
- 0 is a valid `since_revision` and `base_revision`: test `is None`.
- A set or tuple in an entry makes the saved journal differ after a restart, or makes every save raise.
- The bridge holds no journal, and `export_state()` of the bridge gains no key.
- Do not add a mark for what a hook received, and do not build `broken_callers`.
- Shield the write from cancellation.

**Done when.**

- `python -m pytest tests/test_journal.py tests/test_saver.py tests/test_storage.py tests/test_storage_memory.py tests/test_mcp_tools -q` passes.
- `grep -rnE --include=*.py "graph_version|version_vector|_versioned|streamrag\.v2" streamrag/storage` is empty.
- `grep -rnE --include=*.py "\._session_changes|get_session_changes|_query_daemon|dispatch\(" streamrag/mcp_tools` is empty.
- `grep -rn --include=*.py "save_project_state\|load_project_state" streamrag` shows callers only in `streamrag/daemon/save.py`.
- `grep -rln --include=*.py "json.dump\b" streamrag/daemon streamrag/storage` prints nothing (the record is encoded with `json.dumps` in `save.py`).

---

## P09-d: The old engine leaves; hook, accuracy run, contracts and guide move over

**Decisions.** D-22 Order for phase 9, the hook side of `process_change` to `notify_change`, D-18 and D-41 on `index_project`, D-42 contract marks, D-43 guide.

**Files.**
Delete `streamrag/v2/__init__.py`, `streamrag/v2/debouncer.py`, `streamrag/v2/versioned_graph.py`, `tests/v2/__init__.py`, `tests/v2/test_debouncer.py`,
`tests/v2/test_versioned_graph.py`, `tests/test_daemon_debouncer.py`, `tests/test_operations_integration.py`.
Create `tests/test_edit_to_session.py`.
Modify `streamrag/bridge/update.py`, `hooks/scripts/on_file_change.py`, `benchmarks/accuracy/run.py`, `tests/test_bridge.py`, `tests/test_hooks.py`,
`tests/test_daemon_commands.py`, `tests/contract_kit.py`, `tests/test_contracts.py`, `CLAUDE.md`, `SETUP.md`, `docs/architecture/README.md`,
`docs/architecture/modules/daemon.md`, `docs/architecture/modules/v2-engine.md`, `docs/architecture/modules/storage.md`.
A file on the delete list that an earlier phase already removed is skipped.

**Tests first.**

- `tests/test_edit_to_session.py` (marker `integration`, fixture `real_daemon`): edit a file with no hook, call `session_changes` through a proxy: the edit is
  there. A second proxy started after it sees nothing, nor does one that pinged during the first index. `shutdown`, start again: revision, epoch and entry are equal. Delete the state file and start: new epoch,
  empty journal, and a `call_tool` with the old epoch and `seen_revision: 900` is answered with the new epoch.
- `tests/test_hooks.py`: against `FakeDaemon` the hook sends exactly one `notify_change` with an absolute `path` and no `process_change`; a reply with a note is
  printed in today's shape; `{note: null}`, an error reply and no daemon print `{}` and exit 0 with the state directory unchanged.
- `tests/test_daemon_commands.py`: the table is the five names plus `get_compact_summary`, and each has a sender.
- `tests/test_bridge.py`: the bridge has no `version` and no `_versioned`; `revision` grows on a removal.

**Steps.**

1. `bridge/update.py`: remove `_versioned`, `version`, and the leftovers of `process_change` and `resolve_all_edges` if phase 8 kept them for the accuracy run. Check
   that `epoch` is 12 random hexadecimal characters taken when the bridge is created empty, restored by `from_state`, and new when the argument holds none;
   add it here when phase 8 did not. Touch nothing else in this file.
2. Delete the v2 files once P09-a (debouncer reader) and P09-c (`memory.py`) are in. `rmdir` both folders; a left `__pycache__` keeps `streamrag/v2` importable
   as an empty namespace package.
3. `on_file_change.py`: request `{"cmd": "notify_change", "path": <absolute realpath>}`; read `result["note"]`; keep today's output field. Remove
   the lines that name `_versioned`, and the whole fallback if it is still there: it calls a bridge method that no longer exists. Everything else of D-23
   is phase 10: it replaces the script.
4. `benchmarks/accuracy/run.py`: `build()` becomes `with index_project(folder, files) as bridge:` around the use of `bridge.graph`. Remove `CodeChange`,
   `ParserDaemonManager` and the bridge's old calls. Four worker processes run at once and today's parser is shared through one socket folder, so
   one worker's exit would stop another's parser and its files would fall back silently: give each project its own short `STREAMRAG_STATE_DIR` inside the
   run's temporary home, and fail when a TypeScript project has a file whose tier is not `native`. Do not add the rest of D-41.
   `accuracy.json` must not need a change: ingestion does not alter linking. A difference is a defect to find, not a new baseline.
5. `contract_kit.py`: the in-process project uses `Ingestor`; `report_edit` goes through `notify_change`. `test_contracts.py`: remove the marks this phase makes
   pass (`test_the_cap_holds_after_questions`, and any other whose reason names phase 9); leave phase 10 and later.
6. Guide, as built: `CLAUDE.md` layout row for `streamrag/daemon/`; `SETUP.md` states that files in a git submodule are not indexed (D-19); in `docs/architecture/README.md` the process table, "What happens when a file changes",
   "The life of a daemon", the source map, and limits rows for the cap, the journal, the request size and the connections, each naming its test; `modules/daemon.md`;
   `modules/v2-engine.md` says the engine is gone and where its duties went; the record's shape in `modules/storage.md`. Name module and
   function in place of `daemon.py:<line>`. Do not edit `decisions.md`.
7. Run the joint check below and give defects back to the owning package.

**Done when.**

- `ls streamrag/v2 tests/v2` fails for both.
- `python -m pytest tests/test_edit_to_session.py tests/test_hooks.py tests/test_daemon_commands.py tests/test_bridge.py tests/test_contracts.py tests/test_guide.py -q` passes.
- `grep -rnE --include=*.py "_propagat|\"propagation\"|_op_log|_last_batch|_versioned|_hierarchical|_re_parse_file|renamed_from|_context_stabilizer|_session_manager|_enable_v2|_embedding_index|_is_process_alive|MAX_BATCH_SIZE|LARGE_GRAPH_" streamrag` is empty.
- `grep -rn --include=*.py "streamrag\.v2\|streamrag\.gating\|streamrag\.embeddings" streamrag hooks scripts tests` is empty.
- `grep -rn --include=*.py --exclude-dir=.cache "process_change\|resolve_all_edges" streamrag hooks scripts benchmarks` is empty, and so is
  `grep -n "ParserDaemonManager\|CodeChange" benchmarks/accuracy/run.py`.
- `python benchmarks/accuracy/run.py --check` exits 0 and `git diff --exit-code benchmarks/results/accuracy.json` is clean.

---

## Joint check at the end

1. `python -m pytest tests/ -q` is green, with expected failures for later phases only; no daemon is left running.
2. `grep -rnE --include=*.py "_apply_content|_process_file_change|_graph_revision|\._session_changes|get_session_changes|DebounceTier|_debounce_" streamrag` is empty (D-18).
3. `grep -rn --include=*.py "subprocess\|os.walk" streamrag/mcp_tools` is empty (D-10).
4. `python benchmarks/accuracy/run.py --check`, alone on the machine. Without jedi, Node or network report it as not run, never as passed.
5. Open part of D-10: `summary_ms` in `scale.json` is written in phase 16.
