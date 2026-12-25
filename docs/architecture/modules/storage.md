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
| State file missing | `load_project_state` returns `None`; the daemon indexes from nothing (`streamrag/storage/memory.py:228-229`; `streamrag/daemon.py:311-312`) | Loading returns `(None, missing)`; the daemon indexes from nothing (D-39) |
| State file holds valid JSON that is not an object, for example `[]` | `deserialize_graph` raises `AttributeError` at `data.get` (`streamrag/storage/memory.py:73`). The error is not in the caught list (`streamrag/storage/memory.py:235`), so `load_project_state` raises and the file stays. The daemon's call has no handler (`streamrag/daemon.py:309-310`). Checked by running `load_project_state` on such a file in a temporary home | Loading returns `(None, corrupt)` and leaves the file; the daemon logs it and overwrites it at its next save (D-39) |
| State file is not valid JSON or lacks a required key | Any reader logs a warning and deletes it (`streamrag/storage/memory.py:235-243`) | Loading returns `(None, corrupt)` and leaves the file; the daemon logs it and overwrites it at its next save (D-39) |
| State file written by newer code | `ValueError`, then the reader deletes it (`streamrag/storage/memory.py:74-78`, `:235-243`); a test asserts the deletion (`tests/test_storage_memory.py:561-570`) | Loading returns `(None, other_version)` and leaves the file on disk; the daemon indexes from nothing and overwrites it at its next save (D-39) |
| State file written by older code | Loaded; the layout is guessed from which keys exist (`streamrag/storage/memory.py:102-110`) | Same as newer code: reason `other_version`, index from nothing, no migration (D-39) |
| State file cannot be read (`IOError`) | The reader tries to delete it and ignores a failed delete (`streamrag/storage/memory.py:235-243`) | Loading never deletes or renames a file (D-39) |
| State file belongs to another project path | Not detected: `project_path` is written and never read (`streamrag/storage/memory.py:209`) | Loading returns `(None, wrong_project)` (D-39, D-02) |
| State file older than 24 hours | Ignored by the daemon and the hook fallback; the project is indexed from nothing (`streamrag/daemon.py:309-312`). The MCP server, `pre_compact.py` and the scripts load it at any age (`streamrag/mcp_server.py:215`) | No age rule. A file with a matching stamp is used, and content hashes decide which files are parsed again (D-39) |
| A save raises | Warning in the log; the dirty flag stays set and the save is tried again on the next pass (`streamrag/daemon.py:664-668`) | Ping carries `last_save_error`; three failed saves in a row set state `degraded` with reason `save_failing` (D-39, D-20) |
| The process is killed during a save | The `*.tmp` file stays; only a Python exception removes it (`streamrag/storage/memory.py:212-219`) | Leftover `*.tmp` files are removed at daemon start (D-39) |
| The machine loses power after a save | No sync before `os.replace` (`streamrag/storage/memory.py:214-216`) | The temporary file is synced to disk before `os.replace` (D-39) |
| The daemon crashes between saves | Changes since the last save are lost; at restart the hash check parses the changed files again (`streamrag/daemon.py:517`) | The same promise, stated: a cache at most 60 s behind; a crash costs parsing again the files whose hashes differ (D-39) |
| The daemon does not answer the hook in 8 s | The hook builds its own graph and overwrites the state file (`hooks/scripts/on_file_change.py:193`, `:206`, `:119`) | The hook exits 0 with empty output; it never loads or saves a graph (D-23) |
| The daemon is unreachable for the MCP server | The server loads the state file, or a daemon snapshot, and runs the tool locally (`streamrag/mcp_server.py:179-221`, `:260-262`) | The proxy holds no graph and returns an MCP error; no client reads the state file (D-07) |
| A saved link names a node that is not in the file | `add_edge` stores it (`streamrag/graph.py:164-170`) | The loader drops and counts such links, and `status` reports the count (D-34) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| A reader deletes a state file written by newer code | `streamrag/storage/memory.py:74-78`, `:235-243`; `tests/test_storage_memory.py:561-570` | High | D-39 |
| A state file whose JSON is not an object raises `AttributeError` out of the loader, and the daemon's call has no handler | `streamrag/storage/memory.py:73`, `:235`; `streamrag/daemon.py:309-310` | Medium | D-39 |
| Every reader deletes a file it cannot use, and most readers do not own the file | `streamrag/storage/memory.py:177-185`, `:235-243`; `streamrag/mcp_server.py:215`; `hooks/scripts/pre_compact.py:29`; `scripts/query_graph.py:45` | High | D-39 |
| Three writers replace the same file with no lock; the hook fallback writes a graph of at most 200 files over the daemon's | `streamrag/daemon.py:665`; `hooks/scripts/on_file_change.py:73`, `:119`; `scripts/init_graph.py:54` | High | D-39, D-23, D-12 |
| The 24-hour rule discards a valid file although per-file hashes already say which files are current | `streamrag/storage/memory.py:247-259`; `streamrag/daemon.py:309-312`, `:517` | Medium | D-39 |
| The file records no StreamRAG version and no parser tier, so unchanged files are never parsed again after an upgrade or after a better parser becomes available | `streamrag/storage/memory.py:44-58` | Medium | D-39, D-37 |
| The age rule is applied by two callers and skipped by the rest | `streamrag/daemon.py:309`; `hooks/scripts/on_file_change.py:43`; `streamrag/mcp_server.py:215`; `hooks/scripts/pre_compact.py:29`; `scripts/dump_graph.py:22` | Medium | D-39, D-07 |
| Save and load run on the daemon's event loop | `streamrag/daemon.py:310`, `:670-675`; `streamrag/storage/memory.py:208-216` | Medium | D-10, D-39 |
| Full source text is copied into the home folder, although the bridge already works without it | `streamrag/storage/memory.py:49-52`; `streamrag/bridge/_original.py:32`, `:474-479`, `:487-491` | Medium | D-28, D-39 |
| Three sets say which files are indexed | `streamrag/storage/memory.py:48-53`, `:102-112`; `streamrag/daemon.py:604`; `hooks/scripts/on_file_change.py:70` | Medium | D-39, D-27 |
| The project id is computed in four places from `abspath` or the raw path, so a symlinked project gets a second state file | `streamrag/storage/memory.py:193`; `streamrag/daemon.py:191`, `:392`; `streamrag/mcp_server.py:56-66` | Medium | D-02 |
| `project_path` and `saved_at` are written and never read | `streamrag/storage/memory.py:209-210` | Low | D-02, D-39 |
| Per-session files have one writer, a script, and nothing deletes a readable one; the session id enters the file name unchecked | `streamrag/storage/memory.py:148-185`; `scripts/init_graph.py:52` | Low | D-39, D-22 |
| Temporary files leak when the process is killed, and nothing syncs before the move | `streamrag/storage/memory.py:212-219` | Low | D-39 |
| A save that always fails is retried each pass and reported only in the log | `streamrag/daemon.py:664-668` | Low | D-39 |
| The format number is never used to choose a layout; no code says what versions 1, 2 and 3 mean | `streamrag/storage/memory.py:17`, `:73`, `:102-110` | Low | D-39 |
| The module reads and writes private attributes of the bridge, the graph and the versioned graph, and returns live references | `streamrag/storage/memory.py:23`, `:35`, `:48-63`, `:103-143` | Low | D-27, D-34 |
| A loaded bridge carries no registry; the daemon adds its own and every other caller gets a default one built on first use | `streamrag/storage/memory.py:100`; `streamrag/daemon.py:313-314`; `streamrag/bridge/_original.py:172-182` | Low | D-37, D-39 |
| Loading scans for a duplicate on every link | `streamrag/storage/memory.py:92-98`; `streamrag/graph.py:164-168` | Low | D-39, D-34 |
| The disk format is also the wire format of `get_graph_snapshot` | `streamrag/daemon.py:780-784`; `streamrag/mcp_server.py:191-195` | Low | D-07 |
| The module docstring says "hook state persistence" | `streamrag/storage/memory.py:1` | Low | D-43 |

## Target design

None of this section is built.

**Role.** The state file becomes the daemon's cache (D-39). The daemon is the only writer and holds its instance lock for
as long as it owns the file (D-39). No hook, script or client reads or writes it (D-39, D-07, D-23).

**Files.**

| File | Role | Decision |
|---|---|---|
| `streamrag/storage/memory.py` | Kept. File IO only, for one record | D-39 |
| `streamrag/paths.py` (new) | Owns the state directory (`~/.claude/streamrag`, override `STREAMRAG_STATE_DIR`), the project id `sha256(realpath)[:12]` and the name of the state file | D-02 |
| `streamrag/daemon/save.py` (new; `streamrag/daemon.py` becomes a package) | The dirty flag and the write in a worker thread | D-21 |
| `streamrag/bridge/` | New methods: `export_state()` produces the record; `DeltaGraphBridge.from_state()` reads it | D-27, D-39 |

**Public surface.**

- Saving takes the record from `bridge.export_state()` (D-39). The record is built on the event loop and written in a
  worker thread: a temporary file, a sync to disk, then `os.replace` (D-39, D-10).
- Loading has no side effects and returns `(bridge or None, reason)`. The reason is `missing`, `corrupt`,
  `other_version` or `wrong_project`. Loading never deletes or renames a file (D-39).
- Storage uses the bridge's public surface and no underscore attribute (D-27).
- `save_project_state` and `load_project_state` are called only from the daemon package (D-39).

**The record.**

| In the file | Decision |
|---|---|
| Stamp `{format: 4, streamrag_version, project_path}` | D-39, D-02 |
| `saved_at` | D-39 |
| Nodes | D-39 |
| Links, each with `via` (the rule that created the link) | D-39, D-33 |
| Per file `{hash, tier}`, where tier is the parser that produced the file's nodes | D-39, D-37 |
| Revision (one whole number that grows by 1 per applied change) | D-39, D-18 |
| Journal (a ring of 500 applied changes, a design constant) | D-39, D-18 |

| Not in the file | Decision |
|---|---|
| Source text | D-39, D-28 |
| The module index; it is rebuilt from tracked files on load | D-39, D-32 |
| The dependency index | D-39 |
| Resolution statistics; they are counted from links per `via` on demand | D-39, D-33 |
| A version vector | D-39, D-18 |

One file set replaces the three used today (D-39).

**Validity.** The file is used when its stamp matches the running code and the resolved project. Every other stamp,
older or newer, means index from nothing, and the daemon overwrites the file at its next save (D-39). A corrupt file
is logged and overwritten the same way (D-39). There is no age rule, no migration code and no guessing of the format
from its shape (D-39). After a load, content hashes per file decide what is parsed again (D-39). A file whose stored
tier is `tree-sitter` while the Node parser is running is parsed again at start (D-37). Because node names change, the
format number is raised and projects index once more (D-36).

**Loading.** Links are added through a trusted bulk path with no duplicate scan (D-39). A link whose endpoint is
missing is dropped and counted, and `status` reports the count (D-34). A restart reconciles only the files whose hash
differs (D-31).

**State this module owns.** The state file `graph_<id>.json` and its temporary files. Leftover `*.tmp` files are
removed at daemon start (D-39). Files named with the old hash are orphaned once and removed by `streamrag stop --all`
(D-02).

**Limits and promises.**

| Item | Value | Kind | Decision |
|---|---|---|---|
| How far the file lags the graph | At most 60 s | Existing value (`streamrag/daemon.py:84`) | D-39 |
| Cost of a crash | Parsing again the files whose hashes differ | Promise | D-39 |
| Failed saves before state `degraded` with `save_failing` | 3 in a row | Design constant | D-39, D-20 |
| Journal entries saved | 500 | Design constant | D-18 |
| Ping answer while a state write takes 3 s | Under 200 ms | Target | D-10 |
| Format number | 4 | Design constant | D-39 |

**Deleted.**

| What | Decision |
|---|---|
| `save_state`, `load_state` and every read of `~/.claude/streamrag_graph_<session>.json` | D-39, D-22 |
| `is_state_stale` | D-39 |
| Deleting a file from a loader | D-39 |
| `_get_state_path`, `_ensure_graph_loaded`, `_get_bridge` in the MCP server, and the daemon command `get_graph_snapshot` | D-07, D-22 |
| The hook's fallback that loads and saves a graph | D-23 |
| `hooks/scripts/pre_compact.py`, `hooks/scripts/pre_read_context.py`, `hooks/scripts/pre_explore_redirect.py`, `hooks/scripts/pre_user_prompt.py` | D-22, D-25 |
| `scripts/init_graph.py`, `scripts/query_graph.py`, `scripts/dump_graph.py` | D-12 |
| The path formula in `streamrag/storage/memory.py`; only `streamrag/paths.py` (new) computes a hash or a path | D-02 |
| `_file_contents` and saved source text | D-28, D-39 |
| `VersionedGraph`, and with it `graph_version` and `version_vector` | D-18, D-22 |

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| storage-A1 | Who writes the state file? | The daemon is the only writer and holds its instance lock for as long as it owns the file. | D-39 |
| storage-A2 | What happens to a file a reader cannot use? | Loading returns a reason and never deletes or renames the file; the daemon overwrites it at its next save. | D-39 |
| storage-A3 | When is saved state too old? | Never by age: the stamp must match, and content hashes per file decide what is parsed again. | D-39 |
| storage-A4 | Is source text in the file? | No. The previous version of a file is the set of nodes the graph holds for it (D-28), so nothing needs the text. | D-39 |
| storage-A5 | What happens to session-level files? | `save_state`, `load_state` and every read of the per-session file are deleted. | D-39 |
| storage-A6 | What does a client do with no daemon? | It starts the daemon once, retries once, then returns an error; no client reads the state file. | D-07 |
| storage-A7 | Is the disk format also a wire format? | No; `get_graph_snapshot` is deleted and the whole graph never crosses the socket. | D-07 |
| storage-A8 | How is the format versioned and migrated? | One stamp `{format: 4, streamrag_version, project_path}`; any other stamp means index from nothing, with no migration code. | D-39 |
| storage-A9 | What identifies a project for storage? | `sha256(realpath)[:12]`, computed only in `streamrag/paths.py` (new); the file stores `project_path` and loading rejects a mismatch. | D-02 |
| storage-A10 | Does saving run on the loop, and how durable is it? | The record is built on the loop and written in a worker thread with a sync before `os.replace`; the file is a cache at most 60 s behind. | D-39 |

## How to check

From D-39:

- `grep -rn "save_project_state\|load_project_state" streamrag hooks scripts` shows callers only in the daemon package.
- `grep -rn "os.remove\|is_state_stale\|def save_state\|def load_state" streamrag/storage` is empty.
- A file with format 99 is left on disk by loading, with reason `other_version`.
- A state file with a modification time 3 days old and unchanged sources loads with no file parsed again.
- A round-trip test asserts `from_state(export_state(b))` has equal nodes, links, hashes, revision and journal, and
  fails when a field is added on one side only.
- The saved JSON of the fixture contains no source line from it.

From the other decisions that touch this module:

- D-02: a test calls `resolve_project` from `repo/`, `repo/sub` and a symlink to `repo` and gets one id.
  `grep -rn "sha256\|\.claude/streamrag" streamrag hooks scripts` matches only `streamrag/paths.py` (new),
  `models.node_id` (the one id function that D-28 names; target) and the guarded literal in `scripts/launch.py`.
- D-07: `grep -rn "load_project_state\|deserialize_graph\|DeltaGraphBridge" streamrag/mcp_server.py` and
  `grep -rn "get_graph_snapshot" streamrag` are empty.
- D-10: a test with a state write stubbed to sleep 3 s gets a ping answer in under 200 ms (target).
- D-18: revision and journal survive a daemon restart.
- D-23: the state directory is unchanged byte for byte after a hook run with no daemon.
- D-27: a lint test fails on `bridge\._[a-z]` outside `streamrag/bridge/`.
- D-28: a restart followed by an edit that removes a function leaves no stale node.
  `grep -rn "old_content\|_file_contents" streamrag` is empty.
- D-32: the saved state has no module index key.
- D-34: a lint test fails on `graph\._[a-z]` outside `streamrag/graph.py`. `add_edge` to a missing id returns `False`.
- D-31: a restart with one changed file calls `link_node` only for that file's nodes and their referrers.
