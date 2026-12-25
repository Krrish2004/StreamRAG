# Phase 11: Storage (D-39)

Order of work, item 11: "**Storage.** D-39. Before the next phase: the round-trip test passes and the three greps of D-39 are
empty." D-22 adds one item to this phase: the per-session state files (`save_state`, `load_state`).

This phase was phase 10 before the plan was amended. What reaches the agent (D-23, D-25, D-26) is now phase 10 and is built.

| Package | Builds | Starts |
|---|---|---|
| P11-a | File IO for one record, and the daemon code that decides when and what to save and load | At once |
| P11-b | The two parts of the record (graph, journal) and their round trip; the last users of the old functions; the guide | At once |

No file is in two packages. They meet at the frozen interface below. Test first, files under 800 lines, no mutation of shared
records, no emojis, no commit unless told to. Use your own temporary home and `STREAMRAG_STATE_DIR`, and stop your own daemons.

## Read first

- `docs/architecture/decisions.md`: D-39 in full. Then D-10 (what leaves the loop), D-18 (journal, epoch), D-20 (listen first,
  states, `save_failing`), D-21 (`save.py`, four triggers, shutdown), D-27 (`export_state` raises), D-34 (loader, `dropped_links`).
- `docs/architecture/modules/storage.md`: "Target design" and "How to check".

## State this phase starts from (phases 1 to 10)

Line numbers in this file are of commit 43eb0841 (the code is the same at 9099f922). The code has moved since: find things by
name. Check each line at the start. Phase 9 (D-21, D-18) already built part of this work. Extend it, do not build it twice.

- Phase 3: `streamrag/paths.py` owns `graph_<id>.json` and `graph_<id>.json.tmp`. `streamrag/storage/memory.py` hashes nothing.
- Phase 4 and 9: the daemon listens first and loads in a pool thread; `state` is `loading` until the swap; ping has
  `last_save_error` and `dropped_links`; `save_failing` is one of the `reasons`; replies carry `revision` and `epoch`.
- Phase 6: frozen `GraphNode` and `GraphEdge`, `add_edge` returns `False` for a missing end.
- Phase 8: `bridge.export_state()`, `DeltaGraphBridge.from_state(state, registry)`, `pending_relinks`; no source text and no module
  index in the bridge's state.
- Phase 9: package `streamrag/daemon/`; `save.py` with a dirty flag, a threaded write and the shutdown sequence; `journal.py` with
  `export_state()`, `Journal.from_state()` and `dropped_through`; `streamrag/v2/`, `graph_version` and `version_vector` are gone.
- Phase 10: the hook is a thin notifier or is gone. It neither loads nor saves. `mcp_server.py` holds no graph (phase 4).
- Still there, and removed here: whatever is left in `streamrag/storage/memory.py` of `save_project_state`, `load_project_state`,
  `serialize_graph`, `deserialize_graph`, `is_state_stale`, `_get_project_id`, `_get_project_state_path`, `save_state`, `load_state`,
  `CURRENT_FORMAT_VERSION` (today lines 17 to 259), and its imports of the bridge, the graph and the models.

Report anything else that is missing. Do not build it in a file that is not yours.

## Frozen interface (neither engineer changes it alone)

```python
# streamrag/storage/memory.py  (P11-a)
MAX_STATE_BYTES = 1 << 30                       # 1 GiB
def read_record(path: str, expected_stamp: dict) -> tuple[dict | None, str]: ...
    # reason: "ok" | "missing" | "unreadable" | "too_large" | "corrupt" | "other_version" | "wrong_project". No side effect.
def write_record(path: str, data: bytes) -> None: ...          # raises on failure

# streamrag/daemon/save.py  (P11-a)
STATE_FORMAT = 4
# the record on disk, one JSON object:
{"format": 4, "streamrag_version": str, "project_path": str,   # the stamp
 "saved_at": float, "final": bool,
 "graph": <bridge.export_state()>, "journal": <journal.export_state()>}

# streamrag/bridge/update.py  (P11-b)
bridge.export_state() -> dict        # keys exactly {"nodes", "links", "files", "revision", "epoch"}
                                     # files: {rel_path: {"hash": str, "tier": str}}; RuntimeError while pending_relinks > 0
DeltaGraphBridge.from_state(state, registry) -> DeltaGraphBridge
    # ValueError, and no other exception, on a malformed part. "epoch" may be absent: then a new one is taken.

# streamrag/daemon/journal.py  (P11-b)
journal.export_state() -> dict       # keys exactly {"entries", "dropped_through"}
Journal.from_state(state) -> Journal # ValueError, and no other exception, on a malformed part
```

D-39 names the two parts but not their keys in the record; `graph` and `journal` are fixed here. If phase 8 or 9 used other key
names inside a part, P11-b renames them to the names above. If `from_state` has an extra optional argument, keep it.

---

## P11-a: File IO and the saver

**Decision text to satisfy (D-39).**

- "`streamrag/storage/memory.py` does file IO for one record and nothing else. It has two functions, `read_record(path,
  expected_stamp) -> (record or None, reason)` and `write_record(path, data: bytes)`, and it imports neither the bridge nor the
  graph, nor any other module of the package." "`streamrag/daemon/save.py` is the only caller of both functions."
- "`read_record` has no side effects: it never deletes, renames or writes a file." "The failing reasons are tested in this order."
- "`save.py` joins the two parts and encodes them with `json.dumps` on the loop. The worker thread receives bytes only."
- "`save.py` passes the epoch on only from a record with `final: true` ... A record with `final: false` was followed by a crash:
  `save.py` removes the epoch from the graph part before the call ... and the journal starts empty. After a load, `save.py` writes the
  record once with `final: false` before the index pass starts."
- "`save.py` has four triggers and no other code saves": end of a load; a timer every 60 s when dirty; the end of an index run;
  shutdown. "One write is in flight at a time. A trigger that arrives during a write starts no second write." "The dirty flag is
  cleared when the record is encoded and set again when the write fails."
- "Shutdown waits for the write in flight, then encodes and writes once more with `final: true`, whether or not the flag is set, and
  waits at most 10 s (design constant) for that write before it releases the instance lock; after 10 s it logs `save_abandoned` and
  exits."
- "a fixed name beside the state file, calls `os.fsync` on it, then moves it into place with `os.replace`; on failure it removes the
  temporary file and raises." "nothing sweeps temporary files."
- "No record is encoded while `bridge.pending_relinks` is above 0". "A record over `MAX_STATE_BYTES` is not written and counts as a
  failed save with `last_save_error: state_too_large`." "Three failed saves in a row (design constant) set state `degraded` with
  `save_failing` (D-20); one successful save clears both."
- D-22: "the per-session state files in phase 11".

**Files.** Modify `streamrag/storage/memory.py` (rewrite, about 80 lines), `streamrag/daemon/save.py`, `streamrag/daemon/server.py`,
`streamrag/daemon/ingest.py`. Tests: create `tests/test_state_saving.py`; rewrite `tests/test_storage.py`; delete
`tests/test_storage_memory.py`; edit `tests/test_daemon.py`, `tests/test_daemon_loop.py`, `tests/test_saver.py`.

`test_daemon_loop.py` and `test_saver.py` come from phase 9 under those names in its plan. If phase 9 named them otherwise, the test
files that patch the write or the read of the state file, or that test the saver, are yours.

**Tests first.**

`tests/test_storage.py` (no bridge, no graph, no daemon in this file):
1. `read_record(path, {"format": 4, "streamrag_version": "9.9.9", "project_path": "/p"})` on eight paths: no file, a directory at the
   path, a file over a patched `MAX_STATE_BYTES`, a file holding `[]`, a file with format 99, a file with version `"9.9.8"`, a file with
   project `"/q"`, a file whose stamp equals the argument. Reasons: `missing`, `unreadable`, `too_large`, `corrupt`, `other_version`,
   `other_version`, `wrong_project`, `ok`. The directory listing and every file's bytes are equal before and after.
2. More `corrupt` cases: broken JSON, bytes that are not UTF-8, `null`, JSON nested deeper than the recursion limit, and each of the
   three stamp keys missing in turn. A 3.0.0 file (`format_version: 3`, no `format`) is `corrupt` for that reason.
3. A record that differs in version and in project gives `other_version`. The `ok` record is returned whole, equal to what was written.
4. `write_record`: `os.fsync` is called before `os.replace` (patch both and record the order); the temporary path is `path + ".tmp"` and
   equals the name `paths.py` gives; a failing `fsync` leaves the old file byte for byte, leaves no temporary file and raises.
5. A leftover `graph_<id>.json.tmp` is overwritten by the next write; `graph_<other>.json.tmp` is still there with its bytes.

`tests/test_state_saving.py` (daemon in process with an injected clock and exit function, or `real_daemon`):
1. The argument `write_record` receives is `bytes`; `export_state()` runs on the loop thread and `write_record` on another.
2. `write_record` stubbed to take 1 s: two triggers 10 ms apart, each after a change, call it once; the next timer tick calls it again.
   A shutdown requested during that write leaves a file that holds the last revision and `final: true`, and the instance lock is free
   only after that.
3. `write_record` stubbed to raise: `last_save_error` is in ping after the first failure; state is `degraded` with `save_failing` after
   the third and not before; one success clears both. With another reason also set, the success leaves that one in place.
4. A record over a patched `MAX_STATE_BYTES`: `write_record` is not called, `last_save_error == "state_too_large"`, the count grows.
5. One node on the relink queue: a timer tick and a shutdown call neither `export_state()` nor `write_record`, and the daemon stays dirty.
6. Load `final: true`: `final: false` is on disk before the first `apply`, also when a `notify_change` and a `call_tool` arrived during
   the load. Epoch, revision and journal are those of the file.
7. Load `final: false`: graph, hashes, tiers and revision are loaded, the epoch is new, the journal is empty.
8. Real daemon: SIGKILL after an edit, start again: another epoch and an empty journal. `shutdown`, start again: the same epoch and the
   same `session_changes` answer.
9. State file with a modification time 3 days old and unchanged sources: a parse counter stays at 0. One file changed: it is 1.
10. Each reason other than `ok`, and a record whose graph part or journal part makes `from_state` raise `ValueError`: the daemon logs
    the reason, indexes from nothing, and the file is untouched until the first save, which then holds format 4.
11. Shutdown while `state` is `loading`, and shutdown in the middle of a build from nothing, write nothing.
12. A final write that takes longer than the limit (inject 0.1 s): `save_abandoned` is in the log, the socket is gone, the exit function
    was called, and the lock was not released by hand.
13. A state file with one dangling link: ping `dropped_links == 1`.

**Steps.**

1. `memory.py`: replace the file. Standard library only. `missing` from `FileNotFoundError` on `os.path.getsize`; other `OSError` there or
   on open or read is `unreadable`; then the size; then `json.loads` of the bytes (`ValueError`, `RecursionError` are `corrupt`); not a
   dict or a stamp key missing is `corrupt`; `format` or `streamrag_version` differs; `project_path` differs. Read `MAX_STATE_BYTES` at
   call time so that tests can patch it.
2. `save.py`, load: build the stamp from `STATE_FORMAT`, `streamrag.__version__` and the resolved project. In the pool: `read_record`,
   then `from_state` for both parts on an object no other code holds. For `final` other than `true`, pass
   `{k: v for k, v in graph.items() if k != "epoch"}` and a new `Journal()`, without reading the saved journal. A `ValueError` is `corrupt`.
   Log every reason but `ok` and `missing` at warning, with the path.
3. `save.py`, save: one function for all triggers. In this order: a write in flight means return; not saveable means return and stay
   dirty; clear the flag; encode on the loop with `json.dumps(record).encode("utf-8")`; compare the length with `memory.MAX_STATE_BYTES`;
   run `write_record` in the pool; on failure set the flag again, count, keep the error text. The timer calls it only when dirty. The other
   three triggers do not ask the flag.
4. Not saveable means one of: no bridge yet (`loading`), `bridge.pending_relinks > 0`, or a build from nothing that has not completed once.
   The third is not spelled out in D-39 and matters: see the first trap.
5. `server.py`: the order at start is lock, socket, load, first write, swap, then open the `loading` gate, then the index pass. `call_tool`
   and `notify_change` wait at that gate (D-20), so no `apply` can come before `final: false` is on disk. A failed first write is a counted
   failure and does not stop the start. All four ways to stop run the one shutdown path of D-21.
6. `ingest.py`: only the calls into the saver. "Index run completed" is a trigger and also marks the graph complete. Every `apply`, `remove`
   and `relink_pending` slice that changed something marks dirty, and so does an `apply` that only recorded a new hash (status `unchanged`
   after a comment edit): without that the file is parsed at every restart.
7. Delete the old functions and their tests. `tests/test_daemon.py`: `TestStorageQuickWins` (498 to 525) goes whole; `test_shutdown` (288)
   and `test_save_if_dirty` (324) patch `save_project_state`: drop them, `test_state_saving.py` covers both.
8. Tests that patched the old names now patch `write_record` or `read_record` where `save.py` looks them up. Keep the two D-10 tests
   (ping under 200 ms with the write, and with the read, stubbed to sleep 3 s) green.

**Traps.**

- **A half-linked file is the worst outcome.** Inside `bridge.bulk()` nodes and hashes are stored, no link exists, and the queue is filled
  only at the exit, so `pending_relinks` is 0 and `export_state()` does not raise. A save at that moment gives a file where every hash is
  current and every link is missing, and no restart repairs it. The same rule stops a shutdown before the first build from writing an empty
  record: the next start would take it as valid, skip `bulk()`, and journal every file of the project as an edit.
- An index run from a usable saved state is not a build from nothing: timer saves go on during it. Do not use `state == "indexing"` as the test.
- **After `save_abandoned` the process must end at once.** Python joins pool threads at exit, and `asyncio.run` waits for its executor, so a
  plain return hangs. If the lock were released first, the abandoned thread could still replace the successor's file. So: remove the socket,
  flush the log, stop the parser processes, then `os._exit`. The lock and the thread end together with the process.
- D-39 puts no limit on the wait for the write already in flight. Apply the same 10 s to it, with the same end. Otherwise a stuck disk leaves
  a daemon that only SIGKILL stops.
- Cancelling a task that awaits `run_in_executor` does not stop the thread. Keep the future of the write and wait on it with `asyncio.wait`;
  `asyncio.wait_for` cancels it.
- The write at shutdown runs even when not dirty: `final` changes from false to true.
- Keep the default `ensure_ascii`: a lone surrogate in a name makes `.encode("utf-8")` raise otherwise, on every save.
- `STREAMRAG_IDLE_SECONDS` below 60 must still end the daemon in time; the save tick must not delay the idle check.
- A daemon that lost the race for the instance lock reads nothing and writes nothing.
- `read_record` and `write_record` must not appear in any other file under `streamrag`, `hooks` or `scripts`, comments included: a check counts them.
  `memory.py` must not contain the words "from streamrag" or "import streamrag" in its docstring either.
- Do not build here: the tier rule "parse again when the Node parser runs" (phase 12); `reindex` and `stop --all`, which delete the file
  (phase 13); `status` lines (phase 6 printed `dropped_links`).

**Done when.**

- `python -m pytest tests/test_storage.py tests/test_state_saving.py tests/test_saver.py tests/test_daemon.py tests/test_daemon_loop.py -q` passes.
- `grep -rl "read_record\|write_record" streamrag hooks scripts --include="*.py"` prints exactly `streamrag/daemon/save.py` and
  `streamrag/storage/memory.py`. (D-39 has no `--include`; without it `__pycache__` files match too.)
- `grep -n "import streamrag\|from streamrag" streamrag/storage/memory.py` is empty.
- `ls tests/test_storage_memory.py` fails.
- `grep -rnE "mkstemp|os\.remove|expanduser|sha256|streamrag_graph_" streamrag/storage` with `--include="*.py"` is empty.
- `wc -l streamrag/daemon/*.py` shows no file over 800 lines.

---

## P11-b: The two parts, the round trip and the guide

**Decision text to satisfy (D-39).**

- "The graph part is the return value of `bridge.export_state()`: nodes, links with `via`, per file `{hash, tier}`, the revision and the
  epoch. The journal part is the return value of `journal.export_state()` ...: the entries and `dropped_through`. The bridge never holds the
  journal." "Not in the file: source text, the module index, the dependency index, resolution stats, a version vector."
- "Each raises `ValueError` on a malformed part." "`from_state` adds nodes with `add_node` and links with `add_edge` (D-34) ... a link that
  `add_edge` refuses is dropped and counted. There is no separate bulk path."
- "`from_state` restores the epoch its argument holds and takes a new one when the argument holds none."
- "the saved record shares no object with the live graph or the live journal" (P11-a encodes at once; your part is to return JSON-safe data).
- D-43: `README.md` and `modules/` describe the code as built.

**Files.** Modify `streamrag/bridge/update.py`, `streamrag/daemon/journal.py`, `docs/architecture/README.md`,
`docs/architecture/modules/storage.md`, `docs/architecture/modules/daemon.md`, `CHANGELOG.md`. Tests: create `tests/test_state_parts.py`;
edit `tests/test_bridge.py`, `tests/test_graph_accuracy.py`, `tests/test_journal.py`, `tests/test_contracts.py`.

`update.py` and `journal.py` may already do all of this. Then the tests are the work, and the diff there is small or empty.
`test_journal.py` is phase 9's name for the journal tests; if it has another name, that file is yours.

**Tests first**, `tests/test_state_parts.py`:

1. Round trip through real JSON. Build a fixture with a Python import, a star import, inheritance, a type use, a name defined twice in one file, a
   file with no definitions, a file that failed after a good version, and one TypeScript file; edit one, remove one, drain the queue. Then
   `from_state(json.loads(json.dumps(b.export_state())), registry)` has equal nodes, links with `via`, `files` (hashes and tiers), revision
   and epoch, equal `graph.compute_hash()`, and `check_invariants()` passes.
2. `Journal.from_state(json.loads(json.dumps(j.export_state())))` has equal entries and `dropped_through`, for an empty journal, 3 entries and
   600 appends (500 left). After loading, one more append still drops the oldest and moves `dropped_through`.
3. `set(b.export_state())` equals the literal `{"nodes", "links", "files", "revision", "epoch"}` and `set(j.export_state())` equals
   `{"entries", "dropped_through"}`. Compare the keys of one node and one link with literal sets too.
4. One-sided fields: for each key, removing it raises `ValueError`, except the epoch, whose absence gives a new 12-character hexadecimal
   epoch. An unknown key raises `ValueError`. Same for the journal part.
5. Malformed parts raise `ValueError` and nothing else: a list, `None`, `nodes` not a list, a node without `id`, an unknown node type, a link with
   an unknown `via`, a revision that is a string, an entry that is not an object.
6. One link to a missing node: the rest loads and the dropped count is 1.
7. Neither exported JSON contains a source line of the fixture. Use lines that are not themselves names, such as `return value + 41`.
8. After loading, more edits and a removal give the same graph as a fresh bulk build: the module index was rebuilt from the tracked files.
9. `export_state()` raises `RuntimeError` with one node on the queue (phase 8 has this test; do not repeat it if it is there).

**Steps.**

1. `update.py`: take the node and link dictionaries from `dataclasses.fields`, so that a new field is saved without a second edit; restore with
   the same conversion to tuples that phase 6 gave the loader. Do not use `dataclasses.asdict`: it deep-copies on the loop. Check the key set
   first. Convert `KeyError`, `TypeError`, `AttributeError` to `ValueError` with the key or index in the message.
2. `journal.py`: `export_state()` returns a new list of entries. `from_state` checks keys and types and rebuilds the ring with its limit.
3. Last users of the old functions. After phases 8 and 10 these can be left: `tests/test_bridge.py` (462 to 494: module index and old format;
   695 to 725: statistics and confidence) and `tests/test_graph_accuracy.py` (10 and 185: the restart inside the random edits). Delete the first two
   groups where `test_state_parts.py` covers them; turn the restart into `from_state(json.loads(json.dumps(b.export_state())), registry)`.
   Then run the first grep under "Done when". A test file it still names that is not in P11-a is yours; expected none (`test_hooks.py`,
   `test_live_mcp_integration.py`, `test_mcp_tools/test_mcp_server.py` and `test_operations_integration.py` lost theirs in earlier phases).
4. `modules/storage.md`: "Today", "Contracts" and "Failure behaviour" become the built state; drop finished rows of "Problems". The row "State
   file written by older code" says `other_version`; for a 3.0.0 file the reason is `corrupt`, because its key is `format_version` and D-39
   gives a missing stamp key that reason. Name functions, not line numbers. State the three rules P11-a adds to D-39's text: nothing is saved
   before a build from nothing has completed; the wait for a write in flight at shutdown is also limited to 10 s; the process ends at once after
   `save_abandoned`.
5. `modules/daemon.md`: the parts on loading, saving, shutdown and the 24-hour rule (today lines 57-58, 146-154, 247-249, 262, 284).
6. `docs/architecture/README.md`: "On disk" (159-162); the bullet "A saved graph more than 24 hours old is ignored" (240-241) becomes the stamp rule;
   the last paragraph of "The life of a daemon". Add two rows to "Limits and failures": a state file from another version, and three failed saves.
   Each limits row needs a row in the "Contract tests" table and a named test in `tests/test_contracts.py` (D-42, D-43 tests check that), so add both.
7. `tests/test_contracts.py`: those two tests. Remove an expected-failure mark only for a behaviour that this phase built.
8. `CHANGELOG.md`, under the heading earlier phases use: projects are indexed once more after the update; the state file holds no source code; an
   idle project is no longer indexed again after a day.

**Traps.**

- JSON turns tuples into lists. A node read back must equal the node saved (D-34), so `imports` is a tuple of pairs and `definitions` a tuple of pairs.
- A set anywhere in a journal entry makes every save raise.
- A file with no nodes must be in `files`, or it is parsed at every restart. A failed file keeps its old hash there; the hash of the failed attempt
  is in memory only (D-29).
- Python's `bool` is an `int`: a revision of `true` is malformed.
- `from_state` runs in a pool thread. It must not touch module-level state or the live bridge.
- Do not put the journal into the bridge or the stamp into a part. The old plan had both.
- `decisions.md` is not in this package. If its text and the code differ, report it.
- `figures/scenes/m-storage.py` already draws the target. The figures of `README.md` are phase 17.

**Done when.**

- `python -m pytest tests/test_state_parts.py tests/test_bridge.py tests/test_graph_accuracy.py tests/test_journal.py tests/test_contracts.py -q` passes.
- With P11-a in: `grep -rn "save_project_state\|load_project_state\|serialize_graph\|deserialize_graph\|is_state_stale\|def save_state\|def load_state"
  streamrag hooks scripts benchmarks tests --include="*.py"` is empty.
- `grep -rnE "module_file_index|dependency_index|resolution_stats|version_vector|file_contents" streamrag --include="*.py"` is empty.
- `grep -n "24 hours\|24-hour" docs/architecture/README.md` is empty.
- The table and link tests of the guide (D-43, written in phase 1) pass.

---

## Phase gate (run by whoever finishes second)

1. `python -m pytest tests/ -q` passes, with expected failures only for later phases, and no daemon is left running.
2. The three greps of D-39: old names (P11-b), the two callers and the empty import grep (P11-a).
3. `python benchmarks/accuracy/run.py --check` passes: linking did not change.
4. By hand, in a temporary home: index a project, edit a file, `shutdown`, start again. `session_changes` still shows the edit and nothing is parsed again.
