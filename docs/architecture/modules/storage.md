# Saved state

This module writes the code graph to one JSON file per project and reads it back, so that a restarted daemon does not
parse every file again. The daemon depends on it for load and save. Today the MCP server, two registered hooks, three
unregistered hooks and three scripts also call it directly.

"Today" on this page means version 3.0.0 at commit `43eb0841`. "Target" means the design in
[decisions.md](../decisions.md); none of it is built.

Terms used on this page:

- **Daemon**: the one background process per project that holds the graph.
- **Bridge**: the object (`DeltaGraphBridge`) that turns file changes into graph changes and owns the graph.
- **State file**: the JSON file `~/.claude/streamrag/graph_<id>.json` that holds a saved graph.
- **Project id**: the 12 hexadecimal characters in the state file's name, a hash of the project path.
- **Stamp**: the fields at the top of a state file that say which code wrote it and for which project.
- **Record**: the one JSON object a state file holds in the target design.
- **Epoch**: 12 random hexadecimal characters the bridge takes each time it is created empty (target, D-18).

| File | What it holds |
|---|---|
| `streamrag/storage/memory.py` | Turns a bridge into a dictionary and back; writes and reads the project state file and the older per-session file; the 24-hour age check |
| `streamrag/storage/__init__.py` | A docstring only |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-storage-dark.webp">
  <img alt="The target design. The daemon, holding its instance lock, is the only writer and reader of the state file. It saves through a worker thread that writes a temporary file, syncs it and replaces the old file. It loads through a stamp check on format 4, version and project path. Source text is not saved, and the hook, the proxy and the scripts have no access to the file." src="../figures/m-storage-light.webp">
</picture>

The figure shows the target. Today the daemon saves on its event loop with no sync, the MCP server, hooks and scripts
also read the file, a hook and a script also write it, and source text is saved, as the next section describes.
The figure leaves out one exception: the CLI deletes the file in `reindex` and `stop --all` while it holds the
instance lock, and never reads it (D-04).

## Today

**Saving.**

1. The daemon sets a dirty flag when the graph changes (`streamrag/daemon.py:550`, `:612`, `:1541`, `:1664`).
2. `_save_if_dirty` calls `save_project_state` when the flag is set. It clears the flag on success. On any exception it
   logs a warning and leaves the flag set (`streamrag/daemon.py:661-668`).
3. `_save_if_dirty` runs after the background index (`streamrag/daemon.py:563`), in a loop that sleeps
   `min(SAVE_INTERVAL_S, idle_limit)` seconds (`streamrag/daemon.py:670-675`; the interval is 60 s at
   `streamrag/daemon.py:84`, and `SAVE_INTERVAL_S` is an alias for it at `streamrag/daemon.py:108`), on the `shutdown` command (`streamrag/daemon.py:802`), and on exit
   (`streamrag/daemon.py:1891`, `:1914`). Every call is a plain function call with no worker thread, so the daemon's
   event loop waits for the write.
4. `save_project_state` calls `serialize_graph`, adds `project_path` and `saved_at`, writes a temporary file in the
   same folder with `json.dump`, and moves it into place with `os.replace`
   (`streamrag/storage/memory.py:203-221`). It does not sync the file to disk before the move, and it takes no lock.
   When the write raises, it removes the temporary file and raises again (`streamrag/storage/memory.py:217-219`).
5. `serialize_graph` reads private attributes of the bridge and the graph. It writes: `format_version` (3), nodes,
   edges, `file_contents_keys`, `file_contents` (the full source text the bridge has cached, at most 500 files:
   `streamrag/bridge/_original.py:32`, `:487-491`), `content_hashes`,
   `dependency_index`, `module_file_index`, `module_file_collisions`, `resolution_stats`, and, when the bridge has a
   versioned graph, `graph_version` and `version_vector` (`streamrag/storage/memory.py:20-65`).
6. The path is `~/.claude/streamrag/graph_<id>.json`, where the id is `sha256(abspath(project))[:12]`
   (`streamrag/storage/memory.py:191-200`).

**Loading in the daemon.**

1. `_load_or_create_base_bridge` calls `is_state_stale`. A missing file, or a file whose modification time is more
   than 24 hours old, counts as stale (`streamrag/daemon.py:309`; `streamrag/storage/memory.py:247-259`).
2. When the file is not stale it calls `load_project_state` (`streamrag/daemon.py:310`). That function returns `None`
   when the file is missing. On `JSONDecodeError`, `KeyError`, `TypeError`, `ValueError` or `IOError` it logs a
   warning, deletes the file and returns `None` (`streamrag/storage/memory.py:224-244`). No other exception type is
   caught.
3. `deserialize_graph` raises `ValueError` when `format_version` is greater than 3
   (`streamrag/storage/memory.py:73-78`). Step 2 catches it, so a file written by newer code is deleted.
4. `deserialize_graph` rebuilds the graph with `add_node` and `add_edge` (`streamrag/storage/memory.py:81-98`).
   `add_edge` scans the source node's existing edges for a duplicate on every call (`streamrag/graph.py:164-168`).
5. It builds a bridge without passing an extractor registry (`streamrag/storage/memory.py:100`). It decides which of three
   file-content layouts it is reading by which keys exist, not by the format number
   (`streamrag/storage/memory.py:102-110`). It then restores hashes, the dependency index, the module index, the
   resolution statistics and the versioned graph by writing private attributes
   (`streamrag/storage/memory.py:112-143`).
6. When nothing was loaded the daemon creates an empty bridge. It then sets the registry and the project root
   (`streamrag/daemon.py:311-315`).
7. The index that follows removes tracked files that no longer exist (`streamrag/daemon.py:486-488`) and skips a file
   whose stored hash equals the hash of its content on disk (`streamrag/daemon.py:508-520`).

**Other readers and writers.**

- The MCP server runs a tool locally when `call_in_daemon` returns `None` (`streamrag/mcp_server.py:260-262`). Its
  `_ensure_graph_loaded` first pings the daemon, then sends the command `get_graph_snapshot` and passes the reply to
  `deserialize_graph` (`streamrag/mcp_server.py:186-195`). Otherwise it calls `load_project_state` with no age check
  (`streamrag/mcp_server.py:204-215`). It computes the state path with its own copy of the formula
  (`streamrag/mcp_server.py:61-67`).
- The daemon answers `get_graph_snapshot` with `serialize_graph` and an emptied `file_contents`
  (`streamrag/daemon.py:780-784`, registered at `:1737`). The disk format is therefore also a wire format.
- The edit hook `hooks/scripts/on_file_change.py` falls back to in-process work when the daemon cannot be started,
  does not answer within 8 s, or the request raises (`hooks/scripts/on_file_change.py:184-206`). The fallback loads the project file after the age check, then the
  per-session file, then an empty bridge (`hooks/scripts/on_file_change.py:43-48`). On an empty graph it indexes up to
  `STREAMRAG_MAX_FILES` files, default 200, and stops after 7 s (`hooks/scripts/on_file_change.py:71-74`, `:91`). It then writes the project state
  file and ignores any error (`hooks/scripts/on_file_change.py:118-121`).
- `hooks/scripts/pre_compact.py` reads the project file and then the per-session file, with no age check
  (`hooks/scripts/pre_compact.py:29-31`). Three unregistered hooks do the same
  (`hooks/scripts/pre_explore_redirect.py:42-44`, `hooks/scripts/pre_read_context.py:94-96`,
  `hooks/scripts/pre_user_prompt.py:83-85`); `hooks/hooks.json:4-26` registers only the edit hook and the
  compaction hook.
- `scripts/init_graph.py` writes both the per-session file and the project file, and ignores an error from the
  second write (`scripts/init_graph.py:52-56`). `scripts/query_graph.py:45-49` and `scripts/dump_graph.py:22-24` read
  them.

**Per-session files.** `save_state` and `load_state` use `~/.claude/streamrag_graph_<session_id>.json`. The session id
goes into the file name unchanged (`streamrag/storage/memory.py:148-185`). The only caller of `save_state` is
`scripts/init_graph.py:52`; the edit hook imports `save_state` and never calls it
(`hooks/scripts/on_file_change.py:32`). `load_state` deletes a file it cannot use, like `load_project_state`
(`streamrag/storage/memory.py:177-185`).

## Contracts

What other modules rely on today:

| Contract | Where | Who relies on it |
|---|---|---|
| `serialize_graph(bridge) -> dict`, JSON-safe | `streamrag/storage/memory.py:20` | Daemon snapshot command (`streamrag/daemon.py:782`), `scripts/dump_graph.py:77` |
| `deserialize_graph(data) -> DeltaGraphBridge`; raises `ValueError` for a format newer than 3 | `streamrag/storage/memory.py:68-78` | MCP server (`streamrag/mcp_server.py:195`) |
| `save_project_state(bridge, project_path) -> str` (the path); raises on failure | `streamrag/storage/memory.py:203-221` | Daemon (`streamrag/daemon.py:665`), hook fallback (`hooks/scripts/on_file_change.py:119`), `scripts/init_graph.py:54` |
| `load_project_state(project_path) -> bridge or None`; returns `None` and deletes the file for the five caught error types; any other exception reaches the caller | `streamrag/storage/memory.py:224-244` | Daemon, MCP server, five hook scripts, two scripts (listed above) |
| `is_state_stale(project_path, max_age_hours=24.0) -> bool`, from the file's modification time | `streamrag/storage/memory.py:247-259` | Daemon (`streamrag/daemon.py:309`), hook fallback (`hooks/scripts/on_file_change.py:43`) |
| `save_state` / `load_state` for per-session files | `streamrag/storage/memory.py:148-185` | Hook scripts and scripts (listed above) |
| State path `~/.claude/streamrag/graph_<sha256(abspath)[:12]>.json` | `streamrag/storage/memory.py:191-200` | Re-implemented in `streamrag/mcp_server.py:61-67` |
| `CURRENT_FORMAT_VERSION = 3` | `streamrag/storage/memory.py:17` | `deserialize_graph` only |

Invariants a caller gets:

- A reader sees either the old file or the new one, never a partly written one, because the write ends with
  `os.replace` (`streamrag/storage/memory.py:216`). This holds while the machine stays up; nothing syncs the data
  before the move, so it does not hold across a power loss.
- A loaded bridge starts with no extractor registry (`streamrag/storage/memory.py:100`). The daemon sets its own
  (`streamrag/daemon.py:313-314`). For every other caller the bridge builds a default registry the first time it
  needs one (`streamrag/bridge/_original.py:172-182`).
- `content_hashes` are restored as saved (`streamrag/storage/memory.py:112`). The daemon's restart check depends on
  them (`streamrag/daemon.py:517`).
- `serialize_graph` returns the live `properties` dictionaries of nodes and edges, the live `_module_file_index` and
  the live `_resolution_stats`, not copies (`streamrag/storage/memory.py:31`, `:41`, `:55`, `:57`). The version vector
  is also a live reference (`streamrag/storage/memory.py:63`).

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| State file missing | `load_project_state` returns `None`; the daemon indexes from nothing (`streamrag/storage/memory.py:228-229`; `streamrag/daemon.py:311-312`) | `read_record` returns `(None, missing)`; the daemon logs the reason and indexes from nothing (D-39) |
| State file holds valid JSON that is not an object, for example `[]` | `deserialize_graph` raises `AttributeError` at `data.get` (`streamrag/storage/memory.py:73`). The error is not in the caught list (`streamrag/storage/memory.py:235`), so `load_project_state` raises and the file stays. The daemon's call has no handler (`streamrag/daemon.py:309-310`). Checked by running `load_project_state` on such a file in a temporary home | `read_record` returns `(None, corrupt)` and leaves the file; the daemon logs the reason, indexes from nothing and overwrites the file at its next save (D-39) |
| State file is not valid JSON or lacks a required key | Any reader logs a warning and deletes it (`streamrag/storage/memory.py:235-243`) | `read_record` returns `(None, corrupt)` and leaves the file; the daemon logs the reason, indexes from nothing and overwrites the file at its next save (D-39) |
| State file written by newer code | `ValueError`, then the reader deletes it (`streamrag/storage/memory.py:74-78`, `:235-243`); a test asserts the deletion (`tests/test_storage_memory.py:561-570`) | `read_record` returns `(None, other_version)` and leaves the file on disk; the daemon logs the reason, indexes from nothing and overwrites the file at its next save (D-39) |
| State file written by older code | Loaded; the layout is guessed from which keys exist (`streamrag/storage/memory.py:102-110`) | Same as newer code: reason `other_version`, index from nothing, no migration (D-39) |
| State file cannot be read (`IOError`) | The reader tries to delete it and ignores a failed delete (`streamrag/storage/memory.py:235-243`) | `read_record` returns `(None, unreadable)`; it never deletes, renames or writes a file (D-39) |
| State file of any size | The file is read whole with no size check (`streamrag/storage/memory.py:232-233`) | `read_record` checks the size with `os.path.getsize` before reading; over `MAX_STATE_BYTES` = 1 GiB (design constant) it returns `(None, too_large)` (D-39) |
| State file belongs to another project path | Not detected: `project_path` is written and never read (`streamrag/storage/memory.py:209`) | `read_record` returns `(None, wrong_project)` (D-39, D-02) |
| State file older than 24 hours | Ignored by the daemon and the hook fallback; the project is indexed from nothing (`streamrag/daemon.py:309-312`). The MCP server, `pre_compact.py` and the scripts load it at any age (`streamrag/mcp_server.py:215`) | No age rule. A record with a matching stamp is used; content hashes per file and the tier rule of D-37 decide which files are parsed again (D-39) |
| A save raises | Warning in the log; the dirty flag stays set and the save is tried again on the next pass (`streamrag/daemon.py:664-668`) | Ping carries `last_save_error`; three failed saves in a row (design constant) set state `degraded` with reason `save_failing`; one successful save clears both (D-39, D-20) |
| The process is killed during a save | The `*.tmp` file stays; only a Python exception removes it (`streamrag/storage/memory.py:212-219`) | The temporary file has the fixed name `graph_<id>.json.tmp`; the next save overwrites a leftover, and nothing sweeps temporary files (D-39, D-21) |
| The machine loses power after a save | No sync before `os.replace` (`streamrag/storage/memory.py:214-216`) | `write_record` calls `os.fsync` on the temporary file before `os.replace` (D-39) |
| The daemon crashes between saves | Changes since the last save are lost; at restart the hash check parses the changed files again (`streamrag/daemon.py:517`) | A save starts at most 60 s (existing value) after a change. A crash costs parsing again the files whose hashes differ, and the journal of the crashed run: the record on disk has `final: false`, so the next start takes a new epoch and an empty journal (D-39, D-18) |
| The daemon stops on `shutdown` or on exit | `_save_if_dirty` runs once on the event loop (`streamrag/daemon.py:802`, `:1891`, `:1914`) | Shutdown waits for the write in flight, then writes once more with `final: true` and waits at most 10 s (design constant) before it releases the instance lock; after 10 s it logs `save_abandoned` and exits. With nodes on the relink queue it writes nothing, so the next start loads a record that is not final (D-39, D-21) |
| The daemon does not answer the hook in 8 s | The hook builds its own graph and overwrites the state file (`hooks/scripts/on_file_change.py:193`, `:206`, `:119`) | The hook sends one `notify_change` with a 2 s budget (design constant), exits 0 with empty output on every failure, and never loads or saves a graph (D-23) |
| The daemon is unreachable for the MCP server | The server loads the state file, or a daemon snapshot, and runs the tool locally (`streamrag/mcp_server.py:179-221`, `:260-262`) | The proxy holds no graph. It runs `ipc.ensure_daemon` once inside the call's deadline and sends the request once; when the daemon is still unreachable the tool result has `isError: true` and starts with `not_running:`. The proxy, the CLI and the dashboard never read the state file (D-07) |
| A saved link names a node that is not in the file | `add_edge` stores it (`streamrag/graph.py:164-170`) | `from_state` adds each link with `add_edge`; a link that `add_edge` refuses is dropped and counted in the ping field `dropped_links`, which `status` prints when it is not 0 (D-39, D-34, D-05) |
| The state directory is created | `os.makedirs` with no mode argument (`streamrag/storage/memory.py:204`; `streamrag/daemon.py:169-170`) | `streamrag/paths.py` (new) creates the state directory with mode 0700 and sets 0700 on an existing one. The daemon calls `os.umask(0o077)` before it creates anything, so the state file and its temporary file have mode 0600 (D-47) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A reader deletes a state file written by newer code | `streamrag/storage/memory.py:74-78`, `:235-243`; `tests/test_storage_memory.py:561-570` | High | D-39 |
| A state file whose JSON is not an object raises `AttributeError` out of the loader, and the daemon's call has no handler | `streamrag/storage/memory.py:73`, `:235`; `streamrag/daemon.py:309-310` | Medium | D-39 |
| Every reader deletes a file it cannot use, and most readers do not own the file | `streamrag/storage/memory.py:177-185`, `:235-243`; `streamrag/mcp_server.py:215`; `hooks/scripts/pre_compact.py:29`; `scripts/query_graph.py:45` | High | D-39, D-07, D-23 |
| Three writers replace the same file with no lock; the hook fallback writes a graph of at most 200 files over the daemon's | `streamrag/daemon.py:665`; `hooks/scripts/on_file_change.py:73`, `:119`; `scripts/init_graph.py:54` | High | D-39, D-23, D-12 |
| The 24-hour rule discards a valid file although per-file hashes already say which files are current | `streamrag/storage/memory.py:247-259`; `streamrag/daemon.py:309-312`, `:517` | Medium | D-39 |
| The file records no StreamRAG version and no parser tier, so unchanged files are never parsed again after an upgrade or after a better parser becomes available | `streamrag/storage/memory.py:44-58` | Medium | D-39, D-37 |
| The age rule is applied by two callers and skipped by the rest | `streamrag/daemon.py:309`; `hooks/scripts/on_file_change.py:43`; `streamrag/mcp_server.py:215`; `hooks/scripts/pre_compact.py:29`; `scripts/dump_graph.py:22` | Medium | D-39, D-07, D-23, D-12 |
| Save and load run on the daemon's event loop. The load is a plain call made before the socket opens, and the save is a plain call from five places | `streamrag/daemon.py:310`, `:368-372`, `:1838-1842`, `:661-668`, `:563`, `:675`, `:802`, `:1891`, `:1914`; `streamrag/storage/memory.py:208-216` | Medium | D-10, D-20, D-39 |
| Full source text is copied into the home folder, although the bridge already works without it | `streamrag/storage/memory.py:49-52`; `streamrag/bridge/_original.py:32`, `:474-479`, `:487-491` | Medium | D-28, D-39 |
| Three sets say which files are indexed | `streamrag/storage/memory.py:48-53`, `:102-112`; `streamrag/daemon.py:604`; `hooks/scripts/on_file_change.py:70` | Medium | D-39, D-27 |
| The project id is computed in six places in four files from `abspath` or the raw path, so a project named through a symbolic link gets a second state file | `streamrag/storage/memory.py:193`; `streamrag/daemon.py:191`, `:392`; `streamrag/mcp_server.py:58`, `:66`; `hooks/scripts/pre_user_prompt.py:131` | Medium | D-02 |
| `project_path` and `saved_at` are written and never read | `streamrag/storage/memory.py:209-210` | Low | D-02, D-39 |
| Per-session files have one writer, a script, and nothing deletes a readable one; the session id enters the file name unchecked | `streamrag/storage/memory.py:148-185`; `scripts/init_graph.py:52` | Low | D-39, D-22 |
| Temporary files leak when the process is killed, and nothing syncs before the move | `streamrag/storage/memory.py:212-219` | Low | D-39 |
| Temporary files get random names in a directory every project shares, so no rule tells one project's leftover from another daemon's write in flight | `streamrag/storage/memory.py:198`, `:212` | Low | D-39, D-21 |
| The state file is read whole with no size limit | `streamrag/storage/memory.py:232-233` | Medium | D-39 |
| The state directory is created with no mode | `streamrag/storage/memory.py:204`; `streamrag/daemon.py:169-170` | Low | D-47 |
| A save that always fails is retried each pass and reported only in the log | `streamrag/daemon.py:664-668` | Low | D-39, D-20 |
| The format number is never used to choose a layout; no code says what versions 1, 2 and 3 mean | `streamrag/storage/memory.py:17`, `:73`, `:102-110` | Low | D-39 |
| The module imports the bridge and the graph, and reads and writes private attributes of the bridge, the graph and the versioned graph | `streamrag/storage/memory.py:11-13`, `:23`, `:35`, `:48-63`, `:103-143` | Low | D-27, D-34, D-39 |
| The record is built from live objects: node and link `properties`, `_module_file_index` and `_resolution_stats` are passed by reference, so the record is not safe to hand to a worker thread | `streamrag/storage/memory.py:31`, `:41`, `:55`, `:57` | Medium | D-39, D-34 |
| A loaded bridge carries no registry; the daemon adds its own and every other caller gets a default one built on first use | `streamrag/storage/memory.py:100`; `streamrag/daemon.py:313-314`; `streamrag/bridge/_original.py:172-182` | Low | D-37, D-27, D-39 |
| Loading scans for a duplicate on every link | `streamrag/storage/memory.py:92-98`; `streamrag/graph.py:164-168` | Low | D-34, D-39 |
| The disk format is also the wire format of `get_graph_snapshot` | `streamrag/daemon.py:780-784`; `streamrag/mcp_server.py:191-195` | Low | D-07, D-22 |
| The module docstring says "hook state persistence" | `streamrag/storage/memory.py:1` | Low | D-39 |

## Target design

None of this section is built. D-39 is phase 11 of "Order of work" in [decisions.md](../decisions.md).

**Role.** The state file is the daemon's cache (D-39). The daemon is the only writer and holds its instance lock for
as long as it owns the file (D-39). No hook, script, proxy or CLI reads or writes it (D-39, D-07, D-23). One exception
is deletion: the CLI deletes the file in `reindex` and `stop --all`, only while it holds the instance lock, and never
reads it (D-04).

**Files.**

| File | Role | Decision |
|---|---|---|
| `streamrag/storage/memory.py` | Kept. File IO for one record and nothing else: `read_record` and `write_record`. It imports neither the bridge nor the graph | D-39 |
| `streamrag/paths.py` (new) | Owns the state directory (`~/.claude/streamrag`, override `STREAMRAG_STATE_DIR`), the project id `sha256(realpath)[:12]`, the state file name `graph_<id>.json` and its temporary name `graph_<id>.json.tmp` | D-02 |
| `streamrag/daemon/save.py` (new; `streamrag/daemon.py` becomes a package) | The only caller of `read_record` and `write_record`. It reads the saved state at start, builds the record, turns a loaded record into a bridge and a journal, and owns the dirty flag, every save trigger, the write in a worker thread, `last_save_error` and the `save_failing` count | D-21, D-39 |
| `streamrag/daemon/journal.py` (new) | `journal.export_state()` produces the journal part; `Journal.from_state()` reads it | D-18, D-21, D-39 |
| `streamrag/bridge/` | `bridge.export_state()` produces the graph part; `DeltaGraphBridge.from_state(state, registry)` reads it | D-27, D-39 |

**Public surface.** The module has two functions (D-39).

- `read_record(path, expected_stamp) -> (record or None, reason)`. It has no side effects: it never deletes, renames
  or writes a file. `expected_stamp` is `{format, streamrag_version, project_path}`, built by
  `streamrag/daemon/save.py` (new) from its format number, `streamrag.__version__` and the resolved project. The
  module imports nothing from the package, so it compares the stored stamp with this argument and knows no version
  and no project of its own.
- `write_record(path, data: bytes)`. It writes the bytes to `graph_<id>.json.tmp`, a fixed name beside the state
  file, calls `os.fsync` on it, then moves it into place with `os.replace`. On failure it removes the temporary file
  and raises.
- The path comes from `streamrag/paths.py` (new) (D-02).
- `streamrag/daemon/save.py` (new) is the only caller of both functions (D-39).
- The bridge's part of the record goes through `export_state()` and `from_state()`; no code outside the bridge
  package reads an underscore attribute of the bridge (D-27).

| Reason from `read_record` | When | Decision |
|---|---|---|
| `ok` | The record is returned | D-39 |
| `missing` | No file at the path | D-39 |
| `unreadable` | `OSError` on open or read | D-39 |
| `too_large` | The file is over `MAX_STATE_BYTES` = 1 GiB (design constant), checked with `os.path.getsize` before reading | D-39 |
| `corrupt` | Not JSON, JSON that is not an object, or a stamp key missing | D-39 |
| `other_version` | The stored `format` or `streamrag_version` differs from the one in `expected_stamp`, older or newer | D-39 |
| `wrong_project` | The stored `project_path` differs from the one in `expected_stamp` | D-39, D-02 |

The failing reasons are tested in the order of the table, so a record that differs in version and in project gives
`other_version` (D-39).

**The record.** One JSON object with a stamp, two flags and two parts with separate owners (D-39).

| In the file | Owner | Decision |
|---|---|---|
| Stamp `{format: 4, streamrag_version, project_path}` | `streamrag/daemon/save.py` (new) | D-39, D-02 |
| `saved_at` | `streamrag/daemon/save.py` (new) | D-39 |
| `final`: true only for the save made by the shutdown path | `streamrag/daemon/save.py` (new) | D-39 |
| Graph part: nodes | `bridge.export_state()` | D-39, D-34 |
| Graph part: links, each with `via` (the rule that created the link) | `bridge.export_state()` | D-39, D-33 |
| Graph part: per file `{hash, tier}`, where tier is `ast`, `native` or `tree-sitter` | `bridge.export_state()` | D-39, D-37 |
| Graph part: the revision | `bridge.export_state()` | D-39, D-18 |
| Graph part: the epoch | `bridge.export_state()` | D-39, D-18 |
| Journal part: the entries, a ring of 500 (design constant) | `journal.export_state()` | D-39, D-18 |
| Journal part: `dropped_through`, the revision of the newest entry the ring has dropped | `journal.export_state()` | D-39, D-18 |

The bridge never holds the journal (D-39).

| Not in the file | Decision |
|---|---|
| Source text; the graph's own nodes are the previous version of a file | D-39, D-28 |
| The module index; it is rebuilt from tracked files on load | D-39, D-32 |
| The dependency index | D-39 |
| Resolution statistics | D-39 |
| A version vector | D-39, D-18 |
| Link confidence; it is a property derived from `via` | D-34 |

One file set replaces the three used today (D-39).

**Validity.** The record is used when `read_record` returns `ok`: the stored stamp equals `expected_stamp`, which
holds the running code's format and version and the resolved project. Every other reason means index from nothing: the daemon logs the reason and overwrites the file at its next
save (D-39). There is no age rule, no migration code and no guessing of the format from its shape (D-39). After a
load, content hashes per file decide what is parsed again, together with the tier rule (D-39). The tier rule: each
time the Node parser enters `running`, the daemon puts every file whose stored tier is `tree-sitter` and whose
extension is one of the eight JavaScript and TypeScript extensions on the indexer's work queue (D-37). Rust, C, C++
and Java files always have tier `tree-sitter` and are not parsed again by this rule (D-37). An answer that touches a
TypeScript or JavaScript file stored with tier `tree-sitter` carries a `fallback_parser` notice (D-08). Hashes are
compared only within one tier (D-28). Node names change in D-36, so the format number is raised and projects index
once more (D-36, D-39).

**Loading.** The daemon takes the instance lock, opens the socket, and only then reads the saved state (D-20). The
read, the decode and `from_state` run in the loop's thread pool and build a bridge that no other code holds; the loop
swaps it in with one assignment (D-10, D-20). `state` is `loading` until the swap, and ping is answered during the
load (D-10). For `ok`, `streamrag/daemon/save.py` (new) calls `DeltaGraphBridge.from_state(graph part, registry)` and
`Journal.from_state(journal part)` (D-39, D-27). Each raises `ValueError` on a malformed part, and the reason is then
`corrupt` (D-39). `from_state` adds nodes with `add_node` and links with `add_edge`. The duplicate check is a set
lookup. There is no separate bulk path (D-39, D-34). A link that `add_edge` refuses is dropped and counted; the count
is the ping field `dropped_links`, and `status` prints it when it is not 0 (D-34, D-05). The index pass that follows
compares hashes and parses only the files that differ (D-20). A restart with one changed file relinks only the nodes
that the rules of D-31 select (D-31).

**Epoch.** `from_state` restores the epoch its argument holds and takes a new one when the argument holds none
(D-39). `streamrag/daemon/save.py` (new) passes the epoch on only from a record with `final: true`. For a record with
`final: false` it removes the epoch from the graph part before the call: the graph, hashes, tiers and revision are
loaded, the bridge takes a new epoch, and the journal starts empty (D-39). After a load it writes the record once
with `final: false` before the index pass starts, so a record marked final is on disk only while no daemon runs
(D-39). Clients that hold revision numbers compare the epoch (D-26).

**Saving.** Four triggers, all in `streamrag/daemon/save.py` (new), and no other code saves (D-39, D-21):

1. The end of a load: the record is written once with `final: false` before the index pass starts.
2. A timer every 60 s (existing value, `streamrag/daemon.py:84`) when the dirty flag is set.
3. The end of an index run, first or retried.
4. Shutdown. The `shutdown` command, idle exit, SIGTERM and SIGINT run one shutdown path.

The record is encoded with `json.dumps` on the event loop. The worker thread receives bytes only, so the saved record
shares no object with the live graph or the live journal (D-39, D-10). One write is in flight at a time. A trigger
that arrives during a write starts no second write; a change after the encode sets the dirty flag again and the next
timer tick saves it (D-39). The dirty flag is cleared when the record is encoded and set again when the write fails
(D-39). Shutdown waits for the write in flight, then encodes and writes once more with `final: true`, whether or not
the flag is set. It waits at most 10 s (design constant) for that write before it releases the instance lock; after
10 s it logs `save_abandoned` and exits (D-39). No record is encoded while `bridge.pending_relinks` is above 0,
because `export_state()` raises `RuntimeError` then (D-27). A timer tick in that state is skipped. A shutdown in that
state writes nothing, so the next start loads a record that is not final (D-39). A record over `MAX_STATE_BYTES` is
not written and counts as a failed save with `last_save_error: state_too_large` (D-39). Ping carries
`last_save_error`. Three failed saves in a row set state `degraded` with `save_failing`; one successful save clears
both (D-39, D-20).

**State this module owns.** The state file `graph_<id>.json` and its temporary file `graph_<id>.json.tmp`, both named
by `streamrag/paths.py` (new) (D-02). One fixed temporary name is safe because the instance lock allows one writer
per project. A leftover temporary file is overwritten by the next save, and nothing sweeps temporary files (D-39,
D-21). The daemon calls `os.umask(0o077)` before it creates anything, so both files have mode 0600; the state
directory has mode 0700 (D-47). `reindex` sends `shutdown` to the project's daemon, takes its instance lock, deletes
its state file, releases the lock and starts the daemon (D-04). `stop --all` removes every `daemon_*` and `graph_*`
file in the state directory once it holds every daemon's instance lock; files named with the 3.0.0 hash go the same
way (D-04, D-02).

**Limits and promises.**

| Item | Value | Kind | Decision |
|---|---|---|---|
| Time from a change to the start of its save | At most 60 s | Existing value (`streamrag/daemon.py:84`) | D-39 |
| Cost of a crash | Parsing again the files whose hashes differ, and the journal of the crashed run | Promise | D-39 |
| Failed saves before state `degraded` with `save_failing` | 3 in a row | Design constant | D-39, D-20 |
| `MAX_STATE_BYTES`, for reading and for writing | 1 GiB | Design constant | D-39 |
| Wait for the final write at shutdown | 10 s | Design constant | D-39 |
| Journal entries saved | 500 | Design constant | D-18 |
| Epoch | 12 random hexadecimal characters | Design constant | D-18 |
| Ping answer while a state write or a state read takes 3 s | Under 200 ms | Target | D-10 |
| Format number | 4 | Design constant | D-39 |
| Mode of the state file and its temporary file; mode of the state directory | 0600; 0700 | Design constant | D-47 |

**Deleted.**

| What | Decision |
|---|---|
| `save_project_state`, `load_project_state`, `serialize_graph`, `deserialize_graph`, `_get_project_id`, `_get_project_state_path` | D-39 |
| `save_state`, `load_state` and every read of `~/.claude/streamrag_graph_<session>.json` (phase 11) | D-39, D-22 |
| `is_state_stale` | D-39 |
| Deleting a file from a loader | D-39 |
| `_get_state_path`, `_ensure_graph_loaded`, `_get_bridge` in the MCP server, and the daemon command `get_graph_snapshot` with `handle_get_graph_snapshot` (phase 4) | D-07, D-22 |
| The hook's fallback that loads and saves a graph | D-23 |
| `hooks/scripts/pre_read_context.py`, `hooks/scripts/pre_explore_redirect.py`, `hooks/scripts/pre_user_prompt.py` | D-22 |
| `hooks/scripts/pre_compact.py` | D-22, D-25 |
| `scripts/init_graph.py`, `scripts/query_graph.py`, `scripts/dump_graph.py` | D-12 |
| The path formula in `streamrag/storage/memory.py`; only `streamrag/paths.py` (new) computes the project id or builds a path under the state directory | D-02 |
| `_file_contents` and saved source text | D-28, D-39 |
| `VersionedGraph`, and with it `graph_version` and `version_vector` | D-18, D-22 |

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| storage-A1 | Who writes the state file? | The daemon is the only writer and holds its instance lock for as long as it owns the file. The CLI deletes the file in `reindex` and `stop --all` while it holds that lock, and never reads it. | D-39 |
| storage-A2 | What happens to a file a reader cannot use? | `read_record` returns a reason and never deletes, renames or writes a file; the daemon indexes from nothing and overwrites the file at its next save. | D-39 |
| storage-A3 | When is saved state too old? | Never by age: the stamp must match, and content hashes per file with the tier rule of D-37 decide what is parsed again. | D-39 |
| storage-A4 | Is source text in the file? | No. The previous version of a file is the set of nodes the graph holds for it, so nothing reads saved text. | D-28, D-39 |
| storage-A5 | What happens to session-level files? | `save_state`, `load_state` and every read of the per-session file are deleted. | D-39 |
| storage-A6 | What does a client do with no daemon? | The proxy runs `ipc.ensure_daemon` once inside the call's deadline, sends the request once, then returns `not_running`; no client reads the state file. | D-07 |
| storage-A7 | Is the disk format also a wire format? | No; `get_graph_snapshot` is deleted and the whole graph never crosses the socket. | D-07 |
| storage-A8 | How is the format versioned and migrated? | One stamp `{format: 4, streamrag_version, project_path}`; any other stamp gives reason `other_version` or `wrong_project` and means index from nothing, with no migration code. | D-39 |
| storage-A9 | What identifies a project for storage? | `sha256(realpath)[:12]`, computed only by `paths.project_id` in `streamrag/paths.py` (new); the file stores `project_path` and loading rejects a mismatch. | D-02 |
| storage-A10 | Does saving run on the loop, and how durable is it? | The record is encoded on the loop and written as bytes in a worker thread, with `os.fsync` before `os.replace`. The file is a cache: a save starts at most 60 s after a change, and a crash costs parsing again the files whose hashes differ and the journal of the crashed run. | D-39 |

## How to check

From D-39:

- `grep -rn "save_project_state\|load_project_state\|serialize_graph\|deserialize_graph\|is_state_stale\|def save_state\|def load_state" streamrag hooks scripts benchmarks tests`
  is empty.
- `grep -rl "read_record\|write_record" streamrag hooks scripts` prints exactly `streamrag/daemon/save.py` and
  `streamrag/storage/memory.py`.
- `grep -n "import streamrag\|from streamrag" streamrag/storage/memory.py` is empty.
- One test calls `read_record(path, {"format": 4, "streamrag_version": "9.9.9", "project_path": "/p"})` on eight
  paths (no file, a directory at the path, a file over a patched `MAX_STATE_BYTES`, a file holding `[]`, a file with
  format 99, a file with `streamrag_version` `"9.9.8"`, a file with `project_path` `"/q"`, a file whose stamp equals
  the argument) and gets `missing`, `unreadable`, `too_large`, `corrupt`, `other_version`, `other_version`,
  `wrong_project` and `ok`. The directory
  listing and every file's bytes are equal before and after.
- A state file with a modification time 3 days old and unchanged sources loads with no file parsed again.
- A round-trip test asserts `from_state(export_state(b))` has equal nodes, links, hashes, tiers, revision and epoch,
  and `Journal.from_state(j.export_state())` has equal entries and `dropped_through`. A second assertion compares the
  key set of each exported part with a literal set in the test, so a field added on one side only fails.
- The saved JSON of the fixture contains no source line from it.
- A test asserts the argument `write_record` receives is `bytes`.
- With `write_record` stubbed to take 1 s, two triggers 10 ms apart call it once, and the next timer tick calls it
  again. A shutdown requested during that stubbed write leaves a file on disk that holds the last revision and
  `final: true`.
- With `write_record` stubbed to raise, the third failure gives ping state `degraded` with `save_failing` and a
  `last_save_error`; one success clears both.
- A `graph_<other>.json.tmp` created before start is still there after a save.
- `export_state()` is not called while one node is on the relink queue.
- A daemon that loads a record with `final: true` leaves a record with `final: false` on disk before its first
  `apply`.
- A daemon killed with SIGKILL after an edit starts again with a different epoch and an empty journal; a daemon
  stopped with `shutdown` starts again with the same epoch and its journal.

From the other decisions that touch this module:

- D-02: `grep -rn "hexdigest()\[:12\]" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py`
  (new). `grep -rn "\.claude/streamrag" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py`
  (new) and the one guarded literal in `scripts/launch.py`. A test asserts that the socket, lock, log and state-file
  names used by the daemon, the CLI, the proxy and the hook equal those of `streamrag/paths.py` (new).
- D-04: a test in a temporary home with a dead `daemon_aaaaaaaaaaaa.sock`, a `graph_aaaaaaaaaaaa.json`, one fake
  daemon and two environment directories runs `stop --all`: no `daemon_*` or `graph_*` file is left. With a fake
  daemon that keeps its lock the exit code is 1 and every file is still there.
- D-07: `grep -n "load_project_state\|deserialize_graph\|DeltaGraphBridge\|StreamRAGMCPServer\|_StatusAwareApp" streamrag/mcp_server.py`
  and `grep -rn "get_graph_snapshot" streamrag` are empty.
- D-10: a test gets a ping answer in under 200 ms (target) with a state write stubbed to sleep 3 s, and another with
  the state-file read stubbed to sleep 3 s, where the ping reports `loading`.
- D-21: a test sends `shutdown` while a write is stubbed to sleep 1 s and finds a complete state file and no held
  lock afterwards.
- D-23: the state directory is unchanged byte for byte after a hook run with no daemon.
- D-27: a lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/`. `export_state()` raises `RuntimeError`
  inside a test that leaves one node on the queue.
- D-28: a restart followed by an edit that removes a function leaves no stale node.
  `grep -rn "old_content\|file_contents\|_refresh_line_numbers\|_generate_node_id" streamrag` is empty.
- D-31: a restart with one changed file calls `link_node` only for the nodes that rules (a) to (d) of D-31 select.
- D-32: the saved state has no module index key.
- D-34: a lint test fails on `graph\._[a-z]` outside `streamrag/graph.py`. `add_edge` to a missing id returns
  `False`, and a state file with one dangling link loads with ping `dropped_links == 1`.
- D-37: killing the Node child once and waiting brings `running` back and parses again every file stored with tier
  `tree-sitter`.
- D-47: a test starts a daemon in a temporary home with umask 022 and finds mode 0600 on the socket, lock, log and
  state file and 0700 on the state directory.
