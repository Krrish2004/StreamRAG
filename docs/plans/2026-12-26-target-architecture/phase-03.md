# Phase 3: paths and client (D-02, D-01, the `ipc.py` part of D-06)

Three packages, built at the same time in one working copy. No file is in two packages.

| Package | Owns |
|---|---|
| P03-a | `streamrag/paths.py`, the bare `streamrag/__init__.py`, and everything on the daemon side that names a path |
| P03-b | `streamrag/ipc.py` with the version rule, every client of the daemon, removal of `daemon_client.py` |
| P03-c | How StreamRAG is started: `.mcp.json`, `pyproject.toml`, `launch.py`, `SETUP.md`, the guide, the end-to-end test |

**Gate before phase 4** (decisions.md, "Order of work", item 3): every client reaches one socket from a subfolder and from a
symlink.

Read first: `docs/architecture/decisions.md`, D-01, D-02 and D-06 in full. Where this plan and that text differ, the text
wins; report the difference.

Rules: tests first; files under 800 lines; no emojis; stop every daemon you start. Never touch the real `~/.claude`.

## State this phase starts from (phases 1 and 2)

Line numbers below are of commit `43eb0841`. Phases 1 and 2 moved the code: find things by name.

- `tests/test_contracts.py`, `tests/contract_kit.py`, `tests/test_guide.py` (settings, link and table tests),
  `tests/test_launch_paths.py` and `docs/architecture/register.py` exist. `pytest.ini` is gone; the default run leaves out
  `benchmark`. The end-to-end test polls instead of sleeping 10 s.
- `tests/test_live_mcp_integration.py` keeps its name (D-42). If it was renamed all the same, edit it under the new name.
- Gone: `scripts/query_graph.py`, `init_graph.py`, `dump_graph.py`; `hooks/scripts/pre_*.py` except `pre_compact.py`; embeddings,
  gating, agent, sessions; `ask_graph`. 15 tools. In `daemon_client.py`: `_is_process_alive`, `start_session`, `complete_session`.
- **Still there and staying in this phase:** `streamrag/v2/` (four modules, until phase 9), `hooks/scripts/pre_compact.py` with
  its `PreCompact` entry and `get_compact_summary` (phase 10), `save_state` and `load_state` (phase 11), `parsers/` daemons
  (phase 12), `STREAMRAG_SCULTA` (phase 14).
- The daemon speaks the old replies (`{"alive": ...}`, `{"result": ...}`, `{"error": ...}`).

First thing in every package, to catch files that phases 1 and 2 added:

```bash
grep -rnE "daemon_client|get_socket_path|get_pid_path|_get_state_dir|_project_hash|_get_project_id|_get_project_state_path|streamrag\.mcp_server|project\.scripts" \
  --include=*.py --include=*.yml --include=*.sh --include=*.toml streamrag tests hooks scripts benchmarks .github pyproject.toml
```

A hit in a file no package lists: tell the coordinator, do not edit it on your own. A listed file that is already gone: skip it.

**Not in this phase.** Phase 4: protocol 1 replies, the daemon's own version check, `version_skew`, `state`, notices, the proxy
without a fallback, the full ping. Phase 9: log append and rotation, permissions, `CLAUDE_PLUGIN_ROOT` in `daemon.py`,
`notify_change`. Phase 10: the thin hook. Phase 11: age rule and deletion of corrupt state files. Phase 13: `stop`, `venvs/`,
the 120 s wait, `doctor`.

## The interface between the packages (fixed; write to it before the other side exists)

P03-a writes `paths.py` and P03-b writes `ipc.py` as their first act. If the other module is not there yet, code against this
text. Do not create the other package's module.

### `streamrag/paths.py` (standard library only; imports nothing from streamrag)

```python
STATE_DIR_VARIABLE = "STREAMRAG_STATE_DIR"

def resolve_project(explicit: Optional[str] = None) -> str
    # start = explicit, else CLAUDE_PROJECT_DIR, else os.getcwd(); empty counts as not given; expanduser, then realpath.
    # Result: nearest ancestor of start, itself included, that contains ".git"; else start. For EVERY source.
def project_id(project: str) -> str          # sha256(os.path.realpath(project))[:12]; does not walk up
def state_dir() -> str                       # absolute; the environment is read on every call
def ensure_state_dir() -> str                # makedirs(exist_ok=True); returns state_dir()
def daemon_ids() -> List[str]                # ids of <state>/daemon_*.sock, sorted; [] when the folder is missing

# Names in the state folder. All take a project ID, not a path. All are pure: none creates anything.
def socket_path(project_id: str) -> str      # daemon_<id>.sock
def lock_path(project_id: str) -> str        # daemon_<id>.lock
def log_path(project_id: str) -> str         # daemon_<id>.log
def old_log_path(project_id: str) -> str     # daemon_<id>.log.1        (used from phase 9)
def state_file(project_id: str) -> str       # graph_<id>.json
def state_file_tmp(project_id: str) -> str   # graph_<id>.json.tmp      (used from phase 11)
def venvs_dir() -> str                       # venvs/                   (used from phase 13)
def venvs_lock() -> str                      # venvs.lock               (used from phase 13)

# Temporary; each carries a comment with the phase that deletes it.
def legacy_lock_path(project_id: str) -> str # daemon_<id>.pid.lock, the lock of a 3.0.0 daemon      (phase 13)
def environment_python() -> str              # venv/bin/python                                       (phase 13)
def parsers_dir() -> str                     # parsers/                                              (phase 12)
def session_state_file(session_id: str) -> str  # ~/.claude/streamrag_graph_<session>.json, not in the state folder (phase 11)
```

### `streamrag/ipc.py` (standard library, `streamrag.paths` and `streamrag.__version__` only)

```python
PROTOCOL = 1
MAX_REPLY_BYTES = 16 * 1024 * 1024
START_WAIT_SECONDS = 15.0

@dataclass(frozen=True)
class Ok:           result: Any; notices: tuple = (); revision: Optional[int] = None; epoch: Optional[str] = None
@dataclass(frozen=True)
class DaemonError:  code: str; message: str; notices: tuple = (); revision: Optional[int] = None; epoch: Optional[str] = None
@dataclass(frozen=True)
class Unreachable:  reason: str = ""       # no connection was made
@dataclass(frozen=True)
class Timeout:      seconds: float = 0.0   # connected, no full reply by the deadline
Outcome = Union[Ok, DaemonError, Unreachable, Timeout]

def request(project: str, cmd: str, fields: Optional[dict], deadline: float) -> Outcome
def request_id(project_id: str, cmd: str, fields: Optional[dict], deadline: float) -> Outcome
def ensure_daemon(project: str, deadline: float) -> Outcome    # Ok(ping result) of a usable daemon, or a failing outcome
def is_socket_live(sock_path: str, timeout: float = 0.5) -> bool   # for the daemon's lock and parser shutdown
```

`deadline` is the number of seconds the caller gives, counted from the call and covering connect, send and read together.
Callers write `from streamrag import ipc` and `ipc.request(...)`, so tests patch `streamrag.ipc.request`.

**Every outcome is truthy, `Unreachable()` included.** `if ipc.ensure_daemon(...)` is a bug; write `isinstance(outcome, ipc.Ok)`.

### What P03-a adds to today's ping, for P03-b

Two keys: `"version": __version__` and `"protocol": 1`. Without them every client would take the new daemon for a 3.0.0 one
and restart it without end. Nothing else of the ping changes; `alive`, `instance` and `revision` stay until phase 4.

### Traps that concern everyone

1. **The lock is renamed**, from `daemon_<id>.pid.lock` to `daemon_<id>.lock`. A 3.0.0 daemon may still be running, usually
   with the same id, and holds the old name. Two guards: the client's version rule waits for both locks, and the daemon,
   once it has its own lock, leaves when the socket is live (P03-a step 3). Without them a new daemon unlinks a live socket.
2. **Everything is a real path now.** Whatever is compared with the daemon's `project_path` must go through `realpath`: the
   home folder, absolute file paths, `str(tmp_path)` in tests (on macOS `/var` is a link to `/private/var`).
3. **`.git` can be a file** (worktrees, submodules). Use `os.path.exists`, not `isdir`.
4. **Socket paths have a limit** of about 104 bytes. Tests that set `STREAMRAG_STATE_DIR` use
   `tempfile.mkdtemp(prefix="srag-", dir="/tmp")`, not `tmp_path`.
5. **A relative `STREAMRAG_STATE_DIR`** means another folder to a daemon started with `cwd=<code root>`. The starter passes the
   absolute value on.
6. A home folder that is itself a git repository makes every project without its own `.git` resolve to the home folder, which
   is then "too broad". That follows from D-02. Leave it and mention it in your report.
7. Files under the old id of a symlinked or subfolder project are orphaned once. `streamrag stop --all` removes them in phase
   13. Do not add clean-up code.
8. **The Done-when greps read comments, docstrings and `.pyc` files.** Do not write `daemon_client` anywhere under `tests` (a
   test that checks the file is gone builds the name from two parts), nor `~/.claude/streamrag` in a docstring, nor a sentence
   that ends in "socket." in `mcp_server.py`, `cli.py` or `tui/`. Remove `__pycache__` before running them.

---

## P03-a Paths: the module, the daemon, storage and the parsers

**Decision text (D-02).** "The walk-up applies to every source, so a start in `repo/sub` gives `repo` whichever way the path
arrived." "`paths.project_id` is the only function that computes it." "There is no PID file: `get_pid_path` and both uses of the
file are deleted." "The daemon holds the instance lock for its whole life and removes its socket before it releases the lock, so
the socket it removes is always its own." "The state file stores `project_path` and loading rejects a mismatch."
**D-06.** "`streamrag/__init__.py` keeps its docstring and `__version__` and nothing else. Its re-exports [...] are deleted, and
importers name the submodule."

**Files.** Create `streamrag/paths.py`, `tests/test_paths.py`. Modify `streamrag/__init__.py`, `streamrag/daemon.py`,
`streamrag/storage/memory.py`, `streamrag/parsers/manager.py`, `streamrag/languages/registry.py`, `tests/conftest.py`,
`tests/test_daemon.py`, `tests/test_storage.py`, `tests/test_storage_memory.py`, `tests/contract_kit.py`,
`tests/test_contracts.py`.

### Tests first: `tests/test_paths.py`

- The six calls of D-02 give one id: working directory `repo`; working directory `repo/sub`; `explicit="link"`;
  `explicit="repo/sub"`; `CLAUDE_PROJECT_DIR=link`; `CLAUDE_PROJECT_DIR=repo/sub`. `.git` made with `mkdir`; one more case with
  `.git` as a file.
- Order: explicit beats the variable, the variable beats the working directory. Empty strings are ignored. No `.git` anywhere
  above: the start folder itself, resolved.
- `subprocess.Popen` patched to raise: resolving still works.
- `state_dir()`: default, absolute, `~` and relative override. Every name above, literally, following the override.
- `daemon_ids()`: two sockets, a `.log` and a `.lock` beside them, a missing folder.
- `python3 -c "import sys, streamrag.paths; ..."` in a fresh interpreter loads only `streamrag` and `streamrag.paths`; `vars(streamrag)`
  holds no other public name than `paths`.
- Ownership: the three greps of D-02 as one test over `streamrag`, `hooks`, `scripts` (`*.py`): the id hash only in `paths.py`,
  `.claude/streamrag` only in `paths.py` and once in `scripts/launch.py`, no `get_pid_path`. Green once P03-b and P03-c are in.

In `tests/test_daemon.py`: a daemon run as a subprocess in a temporary state folder leaves no `*.pid`, while running and after
`SIGTERM`; it holds `daemon_<id>.lock`; after exit the socket is gone. A daemon started while something else listens on the
socket and nobody holds the new lock (the 3.0.0 case) exits and leaves that socket in place. `handle_ping` has `version` and
`protocol`.

### Steps

1. `paths.py` as above. Walk from the realpath of the start until `dirname` stops changing. `state_dir()` is
   `abspath(expanduser(os.environ.get(STATE_DIR_VARIABLE) or "~/.claude/streamrag"))`.
2. `streamrag/__init__.py`: docstring and `__version__`. No lazy `__getattr__`, no `__all__`. A search at `43eb0841` found no
   importer of the re-exports; repeat it (`from streamrag import` and `streamrag\.(CodeChange|DeltaGraphBridge|...)`).
3. `streamrag/daemon.py`:
   - delete `_get_state_dir` (155-171), `_project_hash` (174-191), `get_socket_path` (194-210), `get_pid_path` (213-231), and
     `import hashlib` when unused;
   - `__init__` (254): `self.project_path = paths.resolve_project(project_path)`, and keep `paths.project_id(...)` once as an
     attribute;
   - `_too_broad` (446): compare with `os.path.realpath(os.path.expanduser("~"))`;
   - `_normalize_file_path` (867-876) is given absolute paths by the old hook; make both sides real before `relpath`;
   - `handle_ping` (693-722): `version` and `protocol`;
   - `_stop_parsers_if_unused` (680-689): loop over `paths.daemon_ids()` and `ipc.is_socket_live(paths.socket_path(id))`;
   - `run` (1821-1866): `paths.ensure_state_dir()` first, because the old getter created the folder; `lock_path`; no PID file.
     In `finally`: cleanup, which removes the socket, then `lock.close()`. That order is the ownership rule; say so in a comment;
   - `_acquire_instance_lock` (1868-1887): after the lock is taken, close it and return `None` when `ipc.is_socket_live(sock_path)`.
     The holder of the lock is the only daemon of this version, so a live socket is a 3.0.0 daemon. Keep the waiting loop;
   - `_cleanup` (1896-1927): without `pid_path` and without the ownership check;
   - delete `STREAMRAG_PROACTIVE` (943-947) and `_collect_proactive_warnings` (965-984) if phase 2 left them. D-22 now deletes
     them, but the older phase 2 plan passed them on. Leave the bridge methods behind them alone (phase 8);
   - docstrings that spell out the folder (7-8, 158-164, 208, 229) name `streamrag/paths.py` instead.
4. `streamrag/storage/memory.py`:
   - delete `_get_project_id` and `_get_project_state_path` (191-200) and `import hashlib`; use
     `paths.state_file(paths.project_id(project_path))`. `save_project_state` calls `ensure_state_dir()` and stores
     `os.path.realpath(project_path)`;
   - `load_project_state` returns `None` when the stored `project_path` is missing or differs from the realpath of its argument,
     after `deserialize_graph` succeeded (corrupt files are handled as today), and does **not** delete that file;
   - do not call `resolve_project` here: callers pass a resolved project, and tests pass plain folders;
   - `save_state` and `load_state` (148-185) stay and take their name from `paths.session_state_file`. Their literal
     `~/.claude/streamrag_graph_` matches D-02's grep, which is why it moves.
5. `parsers/manager.py` (38, 47-53): `_default_socket_dir` returns `paths.parsers_dir()`; `languages/registry.py:100`:
   `_SOCKET_DIR = paths.parsers_dir()`. Keep both names: `tests/test_parser_manager.py` and `tests/test_native_wiring.py` use them
   and need no edit.
6. `tests/conftest.py`: also pop `STREAMRAG_STATE_DIR` before anything imports `streamrag`.
7. `tests/test_daemon.py`: `get_socket_path` and `get_pid_path` (42, 384-398) become `paths.socket_path(paths.project_id(...))`; call
   `paths.ensure_state_dir()` before a test binds a socket itself; delete `TestDaemonClient` (338-370), its import (43-46) and
   `test_get_project_state_path_helper` (517-524).
8. `tests/test_storage.py` (14, 42-52, 114-116) and `tests/test_storage_memory.py` (16-17, 502-640): the id tests go; patches of
   `_get_project_state_path` become `streamrag.storage.memory.paths.state_file`. Keep the `save_state`/`load_state` tests. Add: a
   file that names another project loads as `None` and is still on disk.
9. `tests/contract_kit.py`: `paths` and `ipc` in place of the removed names; `client_connects` tests `isinstance(..., ipc.Ok)`; the
   default ping of `FakeDaemon` gains `version` and `protocol`, or the proxy sends the fake a `shutdown`.
   `tests/test_contracts.py`: edit only if a private name leaked into it. The version-rule contract may now pass early: its mark
   is not strict. Remove a mark only when the test passes because of this phase, and say which in your report. If the test
   makes the proxy start a real daemon, the kit must stop it.

### Done when

- `python -m pytest tests/test_paths.py tests/test_daemon.py tests/test_storage.py tests/test_storage_memory.py tests/test_parser_manager.py tests/test_native_wiring.py tests/test_contracts.py -q` passes (with P03-b in).
- `python3 -c "import sys, streamrag.paths; print(sorted(m for m in sys.modules if m.startswith('streamrag')))"` prints
  `['streamrag', 'streamrag.paths']`.
- `grep -rn "hexdigest()\[:12\]" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py`.
- `grep -rn "\.claude/streamrag" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py` and one line of
  `scripts/launch.py` (with P03-b and P03-c in).
- `grep -rn "get_pid_path" streamrag hooks scripts --include="*.py"` is empty.
- `grep -rn "STREAMRAG_PROACTIVE" streamrag hooks scripts` is empty.

---

## P03-b One client module, the version rule, and every caller

**Decision text (D-06).** "`Unreachable` means no connection was made (the socket is missing or refuses), so the request was not
delivered. `Timeout` means the connection was made and no full reply arrived by the deadline. A reply over the size limit, a
reply that is not a JSON object with `ok`, and a connection closed before a full line are all `DaemonError("bad_reply", ...)` with
no notices and no revision." "`ipc.request` [...] never starts or stops a daemon." "Equal versions: use the daemon. Client newer:
send `shutdown`, wait for the instance lock, start its own daemon once, and return `version_mismatch` when the versions still
differ. Client older with equal protocol: use the daemon. Client older with a different protocol: return `version_mismatch` with
"update StreamRAG" and send no shutdown. A ping reply with no `version` field comes from a 3.0.0 daemon and counts as older with a
different protocol."
**D-02.** "the hook passes nothing, so its project comes from `CLAUDE_PROJECT_DIR`, and it reads no project field from its payload".
**D-01.** "`mcp_server.main`, its `__main__` block [...] are deleted."

**Files.** Create `streamrag/ipc.py`, `tests/test_ipc.py`, `tests/test_one_daemon.py`. Delete `streamrag/daemon_client.py`,
`tests/test_daemon_client.py`. Modify `streamrag/mcp_server.py`, `streamrag/cli.py`, `streamrag/tui/app.py`,
`hooks/scripts/on_file_change.py`, `hooks/scripts/pre_compact.py`, `benchmarks/scale.py`, `tests/test_cli.py`, `tests/test_tui.py`,
`tests/test_hooks.py`, `tests/test_launch_regressions.py`, `tests/test_live_mcp_integration.py`,
`tests/test_mcp_tools/test_mcp_server.py`.

### Tests first: `tests/test_ipc.py`

A real listening socket in a thread, in a short `STREAMRAG_STATE_DIR` (trap 4). No mocks of `socket.socket`.

`request`:
- `Ok` for a protocol 1 reply, whole and in two chunks, with `notices`, `revision` and `epoch`; `Ok(<whole dict>)` for an old reply.
- `DaemonError` for `{ok: false, error: {code, message}, notices, revision, epoch}` with each of the ten daemon codes:
  `bad_request`, `unknown_command`, `unknown_tool`, `not_found`, `ambiguous`, `tool_error`, `timeout`, `not_indexed`,
  `version_mismatch`, `busy`. Notices and revision are kept. An old `{"error": "text"}` gives `tool_error`.
- `bad_reply` for an oversize reply (patch `MAX_REPLY_BYTES` small), for text that is not JSON, for JSON that is not an object, and
  for a connection closed before a newline, with and without some bytes.
- `Unreachable`: no file, a plain file, a socket nobody listens on.
- `Timeout`: a server that never answers; one that sends a byte every 0.1 s (total time stays near the deadline).
- The request is one line with `cmd`, `protocol: 1`, `version` and the fields; the caller's dict is unchanged.
- `request(project, ...)` and `request_id(paths.project_id(project), ...)` reach the same fake.
- Two fakes in one state folder: `daemon_ids()` gives both ids and `request_id(..., "shutdown", ...)` delivers one to each.

`ensure_daemon`, with the starter (one module function, `_start`) replaced by a stub, and `STREAMRAG_DISABLE_DAEMON` removed
(conftest sets it). The fakes hold `daemon_<id>.lock`, as a daemon does:
- live and equal version: starter not called, returns the ping;
- an older version: exactly one `shutdown`, starter called once; the same for a ping with no `version` that holds
  `daemon_<id>.pid.lock`; still different after the start: `version_mismatch`, no second start;
- newer with `protocol: 2`: `version_mismatch`, message holds "update StreamRAG", no `shutdown`; newer with protocol 1: used;
- ignores `shutdown`, 2 s deadline: `Timeout` in under 3 s;
- `state: "loading"` twice, then `ready`: returns the third ping; no `state` key: returned at once;
- `STREAMRAG_DISABLE_DAEMON` set: a dead socket gives `Unreachable` and no start; an older daemon gets no `shutdown` and the answer is
  `version_mismatch` (stopping what we may not replace helps nobody);
- the real starter with `Popen` patched: interpreter, the client's code root first on `PYTHONPATH`, resolved project path, absolute
  `STREAMRAG_STATE_DIR`; a failing `Popen` and a child that exits with an error both give `Unreachable` well before the deadline.

### Gate test: `tests/test_one_daemon.py` (marker `integration`, fixture `real_daemon`)

A git repository with `sub/`, a symlink to it, a fresh state folder. Reach the daemon with: `ipc.ensure_daemon` on
`resolve_project()` from the root, `sub` and the link; `python -m streamrag.cli status --json` in `sub`, and with the link as path
argument; `StreamRAGMCPServer(<link>)._ping_daemon()`; the edit hook as a subprocess with `CLAUDE_PROJECT_DIR` = `sub`, then = the
link, and a payload whose `cwd` names an unrelated folder (it must have no effect). Assert one `instance` everywhere,
`paths.daemon_ids() == [paths.project_id(repo)]`, the edit is found by `find_symbol`, and the files in the state folder that carry
an id are exactly the socket, lock, log and state-file names of `paths.py`. Subprocesses must not inherit
`STREAMRAG_DISABLE_DAEMON` and need `PYTHONPATH=<repo>`. Send `shutdown` in teardown.

### Steps

1. `ipc.py`, `request_id`:
   - outgoing `{**fields, "cmd": cmd, "protocol": PROTOCOL, "version": __version__}`;
   - one monotonic deadline for everything (today each chunk renews it). A connect that never completes (full backlog) is
     `Unreachable`, because nothing was delivered. A start that follows is harmless: the child loses the lock and exits with 0;
   - stop reading once more than `MAX_REPLY_BYTES` arrived;
   - `_decode` is one small function. A reply without `ok` is an old reply: `error` gives `DaemonError("tool_error", ...)`, every
     other object gives `Ok(<whole dict>)`. Mark that branch "until the daemon speaks protocol 1 (phase 4); then only the ping of a
     3.0.0 daemon". An oversize, broken or cut reply is `bad_reply` from the start;
   - `is_socket_live`: a connect that times out counts as live.
2. `ipc.py`, `ensure_daemon`:
   - each ping draws from the remaining time. `Unreachable`: start once, then ping every 0.05 s. `Timeout`, `DaemonError`: return it;
   - version compare on tuples of integers; a version that does not parse counts as older;
   - waiting for the lock: take and release `flock` on `lock_path` and `legacy_lock_path` (open for append, never truncate or
     delete) until both are free. Release before starting, or the child cannot take it. `fcntl` is standard library;
   - a child that exits with 0 found another daemon: keep pinging. A child that exits with an error: `Unreachable` with the log
     path in the reason;
   - `_start` moves from `daemon_client.py:59-82` with its comments: `ensure_state_dir()` first, log still opened with `"w"` (phase 9
     changes it). Interpreter: `paths.environment_python()` when it is executable, else `sys.executable`. D-06 names `sys.executable`;
     for the CLI, dashboard and proxy the two are the same file, but until phase 10 the hook runs on the system `python3` and still
     starts daemons, which would then lack the parsers. Comment: "phase 13 leaves `sys.executable`".
3. `mcp_server.py`:
   - delete `main` and `__main__` (306-330) and the imports only they or the socket code used; docstring and error text (236-238)
     name `bin/streamrag`, not `scripts/launch.py`;
   - `__init__` (49): `paths.resolve_project(project_path)`. Delete `_get_socket_path` and `_get_state_path` (53-67); line 204 uses
     `paths.state_file(...)`;
   - `_query_daemon(request, timeout)` (69-117) stays as a small adapter over `ipc.request`, because `mcp_tools/tracking.py` and the
     fallback call it until phase 4: `outcome.result` for `Ok`, `{"error": message}` for a `DaemonError`, else `None`;
   - `_ping_daemon` (132-154): `ipc.ensure_daemon(project, START_WAIT_SECONDS)` when a start attempt is allowed, else
     `ipc.request(project, "ping", None, PING_TIMEOUT_SECONDS)`. So the version rule runs on first contact. Only a failed attempt sets
     `_next_start_attempt`. The indexing wait stays.
   `get_graph_snapshot` over 16 MiB now falls through to the saved file. Phase 4 deletes both. Accept it.
4. `cli.py`: delete `_project`; every command calls `paths.resolve_project(args.path)`. `cmd_mcp` needs no variable of its own.
   `_dashboard_data` uses `ensure_daemon(path, ipc.START_WAIT_SECONDS)` and `request`. On a `DaemonError` print its message on stderr
   instead of the "did not start" sentence. `cmd_doctor` (132) prints `paths.log_path(...)`. Leave the rest of `doctor`, `setup` and
   the 120 s wait.
5. `tui/app.py`: `poll` calls `ensure_daemon` once before its loop and again after a failure; `search` shows a `DaemonError` message as
   it is; `run` uses `resolve_project`. Header warnings are phase 4.
6. `hooks/scripts/on_file_change.py`: `project = paths.resolve_project()`, no argument, in place of both chains (38-39, 168-169); no
   `project_path` or `cwd` from the payload. `real = realpath(join(project, file_path))`; outside the project: exit 0; relative path =
   `relpath(real, project)`. Send `process_change` with `ipc.request(..., 8.0)`; only on `Unreachable` call `ensure_daemon` and send
   again, so the hook never applies the version rule to a running daemon (D-06). Keep the fallback and the output: phase 10.
7. `hooks/scripts/pre_compact.py`: both chains (26-27, 75-76) become `resolve_project()`; the client becomes `ipc.request`, which starts
   nothing. The file goes in phase 10; change no more.
8. `benchmarks/scale.py` (28-29, 34-36, 42-43, 60, 64): `ipc`. Drop `STREAMRAG_STATE_DIR` where it sets `HOME`. Its copy of the
   project has no `.git`: keep the copy outside any repository, or it resolves to that one.
9. Delete `daemon_client.py` and `tests/test_daemon_client.py`.
10. Tests: `test_launch_regressions.py` (13, 29-36) uses `paths` and `ipc`, socket file only, and asserts `Unreachable`;
    `test_commands_use_the_current_folder` (96-99) contradicts D-02: replace it with "the variable wins without a path, a given
    path wins over it". `test_hooks.py` (72-76) patches `ipc.request` and `ipc.ensure_daemon` to return `Unreachable()`.
    `test_tui.py:81` patches `ipc.request` and returns `ipc.Ok({"result": ...})`. `test_live_mcp_integration.py` (25, 43) patches
    `streamrag.ipc.ensure_daemon` with the pings and `_query_daemon` with the snapshots only; correct the call count (36).
    `test_mcp_server.py`: delete `_project_hash` and `TestPathGeneration` except the absolute-path case; socket and state paths from
    `paths`; the received request now has `protocol` and `version`.

### Done when

- `python -m pytest tests/test_ipc.py tests/test_one_daemon.py tests/test_cli.py tests/test_tui.py tests/test_hooks.py tests/test_launch_regressions.py tests/test_live_mcp_integration.py tests/test_mcp_tools/test_mcp_server.py -q` passes.
- `python3 -c "import sys, streamrag.ipc, streamrag.paths; print(sorted(m for m in sys.modules if m.startswith('streamrag')))"` prints
  `['streamrag', 'streamrag.ipc', 'streamrag.paths']`.
- `ls streamrag/daemon_client.py` fails; after `find . -name __pycache__ -prune -exec rm -r {} +`,
  `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests` is empty.
- `grep -rn "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` is empty.
- `grep -n "__main__\|def main" streamrag/mcp_server.py` is empty.
- `grep -n "input_data.get(\"\(project_path\|cwd\)\"" hooks/scripts/*.py` is empty.

---

## P03-c One entry point, the launcher's state folder, settings and the guide

**Decision text (D-01).** "`bin/streamrag` is the only entry point for every command and for the MCP server. `.mcp.json` [...]
becomes `"command": "${CLAUDE_PLUGIN_ROOT}/bin/streamrag", "args": ["mcp"]` with no `:-.` default; it no longer calls
`scripts/launch.py` itself." "`[project.scripts]` [is] deleted. `pyproject.toml` stays for `pip install -e` by contributors, and
SETUP.md states that a wheel install is unsupported. Contributors register with `bin/streamrag setup` like users." The edit hook
is the one process that does not start through the launcher.
**D-02.** "`scripts/launch.py` keeps one literal copy of the state-directory rule, default and override [...]; a test holds the two
equal." SETUP.md's table "lists every `STREAMRAG_*` variable that shipped code reads", where shipped code is `streamrag/`,
`hooks/`, `scripts/`, `bin/` and `install.sh`.

**Files.** Create `tests/test_entry_point.py`. Modify `.mcp.json`, `pyproject.toml`, `scripts/launch.py`, `SETUP.md`, `CLAUDE.md`,
`docs/architecture/README.md`, `docs/architecture/modules/launch-cli.md`, `docs/architecture/modules/mcp-server.md`,
`docs/architecture/modules/daemon.md`, `docs/architecture/modules/storage.md`, `docs/architecture/modules/hooks-context.md`,
`docs/architecture/modules/dashboard.md`, `tests/test_end_to_end.py`, `tests/test_guide.py`. `bin/streamrag`, `install.sh` and
`README.md` need no change; `setup` already registers the absolute path.

### Tests first: `tests/test_entry_point.py`

- `.mcp.json` parses, contains no `:-`; its command, with the variable replaced by the repository root, exists and is executable;
  arguments are `["mcp"]`.
- `pyproject.toml` has no `project.scripts` (read as text: Python 3.10 has no `tomllib`); `mcp_server.py` has no entry point.
- `launch.STATE == paths.state_dir()` for no override, an absolute, a `~` and a relative one. `STATE` is computed at import: load the
  file in a subprocess or from a fresh spec per case. `launch.VENV_PYTHON == paths.environment_python()`.
- The settings table: `tests/test_guide.py` has this test since phase 1. Do not write a second one.

### Steps

1. `.mcp.json`. Somebody who opens this repository in Claude Code without the plugin gets no server from it. D-01 accepts that.
2. `pyproject.toml`: delete `[project.scripts]` (26-27). Dependencies are phase 13.
3. `scripts/launch.py:20`: the expression of `paths.state_dir()`, with a comment that names the test. The docstring (7) says "the
   state folder", so that one literal remains. `VENV` stays `<state>/venv`.
4. `SETUP.md`:
   - settings table after this phase: `STREAMRAG_STATE_DIR` (new), `STREAMRAG_MAX_FILES`, `STREAMRAG_IDLE_SECONDS`,
     `STREAMRAG_DISABLE_DAEMON`, `STREAMRAG_SCULTA` (until phase 14), `STREAMRAG_HOME`, `STREAMRAG_SOURCE`. Not the settings of later
     phases (`TOOL_TIMEOUT`, `PYTHON`, `REF`);
   - how the project is chosen: the path given, else `CLAUDE_PROJECT_DIR`, else the current folder; from there up to the nearest
     folder with `.git`;
   - a wheel install is unsupported; contributors run `pip install -e ".[dev,ast,parsers]"` and register with
     `bin/streamrag setup`.
5. `tests/test_guide.py`: remove `STREAMRAG_PROACTIVE` from its `LEAVING` set if it is still there. Nothing else.
6. `CLAUDE.md`: layout rows for `streamrag/paths.py` and `streamrag/ipc.py` (D-43).
7. Guide (D-43: README and `modules/` describe the code as built). In the listed files correct what this phase made untrue:
   `daemon_client.py`, the copies of the hash, the PID file and the lock name, the four ways to start, the `:-.` default, the
   project rule, the subfolder and symlink rows, settings and source maps. Move finished rows out of "Problems". Do not touch
   "Target design", `decisions.md` or the figures. Refer to functions by name where line numbers moved.
8. `tests/test_end_to_end.py`: `converse` (41-55) starts `bin/streamrag mcp` from a subfolder of the project (the fixture runs
   `git init`) and asserts exactly 15 tools (60: `>=` becomes `==`). `get_pid_path` (16, 35, 80, 97) becomes the `instance` of a ping,
   which is the daemon's process id until phase 4; the client import (92) becomes `ipc`, with `isinstance(..., ipc.Ok)`.
   - **Trap: the launcher would build a real environment** over the network, because the test's state folder is empty. Seed one:
     in `tempfile.mkdtemp(prefix="srag-", dir="/tmp")`, set as `STREAMRAG_STATE_DIR` in the test process and the child, write
     `venv/bin/python` as an executable script `#!/bin/sh` + `exec "<sys.executable>" "$@"`, and `venv/.requirements` with
     `launch.fingerprint()`. Not a symlink: Python would look for its packages beside the link. Use
     `pytest.importorskip("msgpack")`.
   - Child environment without `STREAMRAG_DISABLE_DAEMON` and without `PYTHONPATH`; the launcher sets it.
   - Keep the three scenarios and their assertions. Remove the state folder and stop the daemon in teardown.

### Done when

- `python -m pytest tests/test_entry_point.py tests/test_end_to_end.py tests/test_guide.py tests/test_launch_paths.py -q` passes with
  no network (with P03-a and P03-b in). It includes the start of `bin/streamrag mcp` from a subfolder that lists 15 tools.
- `grep -n ":-" .mcp.json` and `grep -n "project.scripts" pyproject.toml` are empty; `test -x bin/streamrag`.
- `grep -c "\.claude/streamrag" scripts/launch.py` prints 1.
- `python docs/architecture/register.py` prints 150 unique ids.

---

## After all three (coordinator)

```bash
find . -name __pycache__ -not -path "./.git/*" -prune -exec rm -r {} +
python -m pytest tests/ -q
python -m pytest tests/test_one_daemon.py tests/test_ipc.py tests/test_entry_point.py -q      # the gate
```

then every grep above once more.

Handed on:

- **Phase 4.** The signatures above are final. Restrict `_decode`'s old-reply branch to the ping of a 3.0.0 daemon; then a reply
  without `ok` is `bad_reply`. `ensure_daemon` already has the version rule and the `loading` wait; ping already has `version` and
  `protocol`. `revision` moves from the ping result to the envelope. `_query_daemon` goes. Tests that use the ping's `instance` as a
  process id (`test_end_to_end.py`, `test_one_daemon.py`, the kit) need the `dashboard` result's `instance`.
  `STREAMRAG_TOOL_TIMEOUT` needs a row in SETUP.md.
- **Phase 9 and 16.** The walk-up applies to explicit paths. A project under `benchmarks/accuracy/.cache`, inside this repository,
  resolves to StreamRAG itself unless it has its own `.git`. `index_project(root)` must take its root as given.
- **Phase 10.** The hook still starts daemons and falls back; `pre_compact.py` was only ported.
- **Temporary functions in `paths.py`:** `session_state_file` phase 11, `parsers_dir` phase 12, `environment_python` and
  `legacy_lock_path` phase 13. `streamrag stop --all` must wait for the legacy lock too.
