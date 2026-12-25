# Phase 4: Protocol 1 and the proxy (D-06, D-08, D-09, D-07, D-44, D-20; the phase 4 part of D-22)

Source of truth: `docs/architecture/decisions.md` as amended (48 decisions, 17 phases). Where this file and a decision differ, the
decision wins, except for the entries under "Interim values", which say what a later phase finishes.

Gate to phase 5: fake-socket tests cover every outcome and the proxy contains no graph code.

| Package | Owns |
|---|---|
| P04-a | `ipc.py`, `daemon.py`, the tool host, deadline checks in the tools: envelope, version rule, notices, states, retried index |
| P04-b | `mcp_server.py`, everything that used the proxy as a graph holder, end-to-end and contract tests, the guide |
| P04-c | The other clients: CLI, dashboard, the two registered hooks, `scale.py`, SETUP.md |

No file is in two packages. All three start together against the contract below. **P04-a's first act is to put `streamrag/ipc.py` and
`tests/fake_daemon.py` in place with exactly these signatures**; B and C write tests and code against them meanwhile. Never edit another
package's file; send its owner a message. Tests first. No emojis. Do not commit unless told to.
Line numbers are of commit f7d68f3a (3.0.0 before phase 1). Phases 1 to 3 moved the code: find things by name.

## State this phase starts from (check first, report what is missing)

- **Phase 1.** `tests/test_contracts.py` with `tests/contract_kit.py` (all private names and wire details of the contract tests sit in the
  kit; if phase 1 chose no kit, they are in `test_contracts.py` itself). `tests/test_guide.py` checks the tool, limits, settings and "Contract
  tests" tables of `docs/architecture/README.md` and the settings table of SETUP.md. One marker, `integration`. No `pytest.ini`.
- **Phase 2.** Command table: `ping`, `get_graph_snapshot`, `shutdown`, `call_tool`, `dashboard`, `process_change`, `get_compact_summary`,
  `get_session_changes`. The sender test (planned name `tests/test_daemon_commands.py`) exempts `shutdown`. 15 tools. `streamrag/v2/` still
  holds `debouncer.py`, `semantic_path.py`, `shadow_ast.py`, `versioned_graph.py`. `mcp_tools/native.py` stays until phase 5;
  `smart.py`, `subprocess_search.py`, `tool_search` and `enrich_path_with_call_sites` are gone.
- **Phase 3.** `streamrag/paths.py` (`resolve_project`, `project_id`, `daemon_ids`, the socket, lock, log and state names; there is no PID
  file). `streamrag/ipc.py` replaces `daemon_client.py`. `streamrag/__init__.py` is a docstring and `__version__`. `tests/test_ipc.py`, and
  perhaps `tests/test_one_daemon.py`, exist. `mcp_server.main` is gone. If phase 3 left another signature in `ipc.py` (its first
  plan had `request(project, payload, timeout)` and a bool from `ensure_daemon`), **change it to the one below; no wrapper stays**.
- `tests/test_live_mcp_integration.py` was **not** renamed.

## Not in this phase

| Item | Phase |
|---|---|
| Tool table, `ToolContext`, `NotFound`/`Ambiguous`, deletion of the `register()` closures and `native.py`; sources of `stale_snippet` and `truncated` | 5 |
| Source of `dropped_links` | 6 |
| `failed_files` from failed parses, with the reasons of D-29 | 7 |
| Relink queue, `relink_pending` | 8 |
| `process_change` to `notify_change`, `get_session_changes` out, journal, `journal_truncated`, `listing_failed`, daemon package, `daemon/notices.py`, request limit, umask and `busy` (D-47), revision and epoch owned by the bridge | 9 |
| `broken_callers`, the daemon's use of `seen_revision` and `epoch`, the hook rewrite, `get_compact_summary` out | 10 |
| `fallback_parser`, killing the Node child (that check of D-20 is due there) | 12 |
| `status` redesign, `stop`, `reindex`, `_load_mcp_class` out, `mcp` range | 13 |
| Dashboard `events`/`since`/`next`/`instance` | 14 |
| The instructions string and tool descriptions | 15 |

Leave each of these alone; do not add names for them beyond what the contract below lists.

---

## Contract between the packages (frozen; nobody changes it alone)

### Wire

One newline-ended JSON request and one reply per connection. Every request carries `cmd`, `protocol: 1`, `version`.

| Command | Other request fields | `result` |
|---|---|---|
| `ping`, `shutdown` | none | the ping record; `{}` |
| `call_tool` | `tool`, `arguments`, `deadline_ms`; from the proxy also `epoch`, `base_revision`, `seen_revision`; from the dashboard also `source: "dashboard"` | the answer text |
| `dashboard` | `summary_revision` (replaces today's request field `revision`) | `{status: <ping record>, activity, summary?}` |
| `process_change` | as today | the dict the handler returns today |
| `get_compact_summary`, `get_session_changes` | as today | as today |

- A proxy `call_tool` has **exactly nine keys**: `protocol, version, cmd, tool, arguments, deadline_ms, epoch, base_revision, seen_revision`.
  The three last are always present; before any reply was received they are `null`, and the daemon treats `null` like missing: its own
  current values.
- `deadline_ms`: whole milliseconds LEFT at the moment of sending. Missing, not a number, or not positive: `bad_request`.

Replies, both shapes always complete:

    {"ok": true,  "result": ..., "notices": [{"code": "...", "message": "..."}], "revision": 12, "epoch": "a1b2..."}
    {"ok": false, "error": {"code": "...", "message": "..."}, "notices": [...], "revision": 12, "epoch": "a1b2..."}

`revision` and `epoch` are both `null` while `state` is `loading`. `revision` is the value after the request was handled.

Ping record, **exactly 15 fields**: `version, protocol, code_root, state, reasons, nodes, edges, indexed, total, skipped_by_cap, too_broad,
parsers, failed_files, last_save_error, dropped_links`. `alive`, `indexing`, `instance` are gone; `revision` is in the envelope. There is no
`pid`.

Codes the daemon sends: `bad_request, unknown_command, unknown_tool, not_found, ambiguous, tool_error, timeout, not_indexed,
version_mismatch, busy`. Made by `ipc`: `bad_reply`. Made by the proxy: `not_running`.

Notice codes, in reply order: `indexing, catch_up_pending, file_cap, too_broad, failed_files, relink_pending, fallback_parser,
stale_snippet, truncated, version_skew, degraded, broken_callers, journal_truncated`. At most one per code. A message is one line of at most
200 characters with no code or bracket in it. Clients print `[streamrag <code>] <message>`.

### `streamrag/ipc.py` (standard library, `streamrag.paths` and `streamrag.__version__` only)

```python
PROTOCOL = 1
MAX_REPLY_BYTES = 16 * 1024 * 1024
START_WAIT_SECONDS = 15.0
ERROR_CODES: Tuple[str, ...]            # the ten daemon codes, order above
NOTICE_CODES: Tuple[str, ...]           # the thirteen, order above

@dataclass(frozen=True)
class Ok:          result: Any; notices: Tuple[dict, ...] = (); revision: Optional[int] = None; epoch: Optional[str] = None
@dataclass(frozen=True)
class DaemonError: code: str; message: str; notices: Tuple[dict, ...] = (); revision: Optional[int] = None; epoch: Optional[str] = None
@dataclass(frozen=True)
class Unreachable: pass
@dataclass(frozen=True)
class Timeout: pass
Outcome = Union[Ok, DaemonError, Unreachable, Timeout]

# `deadline` is always an instant on time.monotonic(), never a number of seconds.
def request(project: str, cmd: str, fields: dict, deadline: float) -> Outcome
def request_id(project_id: str, cmd: str, fields: dict, deadline: float) -> Outcome
def ensure_daemon(project: str, deadline: float) -> Outcome      # Ok whose result is a ping record with state != "loading"
def _start_daemon(project: str, deadline: float) -> None         # the starter; tests patch streamrag.ipc._start_daemon
def notice_lines(notices) -> list[str]                           # "[streamrag <code>] <message>", used by proxy, CLI and dashboard
def describe(outcome) -> str                                     # one line for a person: CLI and dashboard only
```

`request` adds `protocol` and `version`. **It adds no `deadline_ms`**: whoever sends `call_tool` puts it in `fields`, computed right before the
call, and passes `deadline + 1.0` as the socket deadline (D-09). Callers write `from streamrag import ipc` and `ipc.request(...)`, so tests
patch one place.

**Outcomes are always truthy, and `ensure_daemon` returned a bool before.** A left-over `if ensure_daemon(...)` or `return_value=False` is a
silent bug. Test `isinstance(outcome, ipc.Ok)`.

### `tests/fake_daemon.py` (P04-a writes it; all three import it; extend phase 3's fake if there is one)

```python
class FakeDaemon:                        # context manager on the project's real socket path (from streamrag.paths)
    """replies: cmd -> dict | bytes | None (never answer) | function(request) -> one of these. ping has a default."""
    def __init__(self, project, replies=None, *, ping=None, delay=0.0, project_id=None): ...
    requests: list                       # decoded, in order of arrival, each with "_opened" and "_replied" monotonic times beside it
    def count(self, cmd) -> int
    def reset(self) -> None              # counters to zero
def ping_record(**changes) -> dict       # all 15 fields, state "ready"
def ok(result, notices=(), revision=1, epoch="e1") -> dict
def error(code, message="", notices=(), revision=1, epoch="e1") -> dict
def daemon_pids(project) -> list[int]    # psutil: processes of `streamrag.daemon` started for this project
```

One thread per connection, so a sleeping reply does not block the next one. `shutdown` stops the fake (socket removed, lock released)
unless told to ignore it. Socket paths are limited to about 104 bytes: use the short temporary home of `conftest.py`, not a long `tmp_path`.
`STREAMRAG_DISABLE_DAEMON=1`, set for the whole suite, only stops *starting*; a fake socket works with it set.

### Interim values (state them in a code comment only where the reader would be misled)

| Value | In phase 4 | Finished by |
|---|---|---|
| `epoch` | 12 random hex characters, made when the daemon's graph becomes available, so it differs per daemon process. Correct today because the revision counter also restarts per process | 9 (bridge owns both and saves them) |
| `dropped_links` | `0` | 6 |
| `parsers` | `{"typescript": "not_started" \| "running" \| "fallback(node_missing)" \| "fallback(start_failed)"}`, from the return value of `ensure_running`, which `_start_parsers_for` ignores today | 12 |
| `failed_files` | `{path: "parser_error"}` for files whose `process_change` raised in `_apply_content`; removed when the file is applied well or goes away | 7 |
| `reasons` | `index_failed`, `save_failing`. `listing_failed` is declared, never produced | 9 |

Notice cases marked `xfail` (rule of D-42): `relink_pending` (8), `fallback_parser` (12), `broken_callers` (10), `journal_truncated` (9), as the
order of work says, **and also** `stale_snippet` and `truncated` (5), whose tools do not report them before the tool table exists.

---

## P04-a: Envelope, daemon states, notices and deadlines

Decisions: D-06, D-08, D-09, D-20, D-07 (daemon part), D-22 (`get_graph_snapshot`, the sender test).

**Modify:** `streamrag/ipc.py`, `streamrag/daemon.py`, `streamrag/mcp_tools/__init__.py`, `streamrag/mcp_tools/host.py`,
`streamrag/mcp_tools/tracking.py`, `streamrag/mcp_tools/analysis.py`, `streamrag/mcp_tools/navigation.py`, `streamrag/mcp_tools/overview.py`,
`streamrag/mcp_tools/visualization.py`, `docs/architecture/modules/daemon.md`, `docs/architecture/modules/mcp-tools.md`.
**Create:** `streamrag/mcp_tools/errors.py`.
**Tests, new:** `tests/fake_daemon.py`, `tests/daemon_kit.py`, `tests/test_daemon_protocol.py`, `tests/test_daemon_states.py`,
`tests/test_daemon_notices.py`, `tests/test_tool_deadline.py`.
**Tests, edit:** `tests/test_ipc.py`, `tests/test_daemon.py`, `tests/test_daemon_commands.py`, `tests/test_auto_init.py`,
`tests/test_file_watcher.py`, `tests/test_launch_regressions.py`, `tests/test_mcp_tools/test_tracking.py`.

### Steps

1. **`ipc.py`, `fake_daemon.py`.** One read loop with one overall deadline.
   - `Unreachable`: only when no connection was made (socket missing or refusing). `Timeout`: connected, no full reply in time.
   - `DaemonError("bad_reply", ...)`, no notices, `revision` and `epoch` None: more than `MAX_REPLY_BYTES`, not a JSON object with `ok`, or
     closed before a newline. A 3.0.0 daemon's `call_tool` reply has no `ok` and is `bad_reply` too; the version rule sees that daemon
     through **ping**. So `ensure_daemon` must recognise a 3.0.0 ping, an object with `alive` and no `ok`: decode it in one private
     function that `ensure_daemon` uses, as a ping record with no `version`. Same for its `shutdown` reply `{"ok": true}` with no `result`.
   - `ensure_daemon`: ping. `Unreachable`: start once with the caller's `sys.executable` (never with `STREAMRAG_DISABLE_DAEMON`: return
     `Unreachable`), then ping until `state` is not `loading`. `Timeout`: return it, never start a second daemon next to a busy one.
     Version rule on the first ping, versions as tuples of integers: equal, use; client newer, or ping without `version`: one `shutdown`, wait
     for the instance lock, start once, `version_mismatch` when still different; client older with equal protocol, use; client older with
     another protocol: `DaemonError("version_mismatch", "... update StreamRAG")`, no `shutdown`. Everything ends in `Timeout` at the deadline.
   - **Trap:** waiting for the lock means taking it with `LOCK_EX | LOCK_NB`. Release it before starting the child, or you lock it out.
   - **Trap:** today's daemon and this one both say 3.0.0. Only the missing `version` in its ping tells them apart.
2. **`errors.py`**: `ToolError(Exception)` with class attribute `code = "tool_error"`; `BadArguments` (`bad_request`); `ToolTimeout`
   (`timeout`); and `check_deadline(server)`, which reads `getattr(server, "deadline", None)` and raises `ToolTimeout` once `time.monotonic()`
   has passed it. The `getattr` keeps the small fake servers of the tool tests working. Phase 5 extends this file.
3. **`check_deadline` once per turn** of every traversal loop: `analysis.py` `_manual_impact_traversal` (no `server` parameter: add one, default
   `None`) and around the graph calls of `find_path`, `find_dead_code`, `find_cycles`; `navigation.py` the callers loop and the reverse
   dependency loop of `get_file_rdeps`; `overview.py` the scoring and neighbour loops of `tool_scope_task`; `visualization.py` both searches.
   Let `ToolTimeout` through the inner `except Exception` at `analysis.py:112,137` and `overview.py:354`. Do not touch `graph.py`.
4. **`host.py`.** `call(name, arguments, *, deadline, base_revision)` sets public `deadline` and `base_revision` for the call and clears
   them after it. Arguments that do not bind (`inspect.signature(fn).bind`): `BadArguments`. A `has_tool(name)` lets the daemon answer
   `unknown_tool` before anything runs. **Trap:** the `register()` closures catch every `Exception` and return `"Error in <tool>: ..."`, so
   a raised `ToolTimeout` comes back as text. Until phase 5 deletes them, translate that prefix after the call: past the deadline
   `ToolTimeout`, otherwise `ToolError` with the text after the prefix.
   In the five tool files and `__init__.py` replace the type-checking import and annotations of `StreamRAGMCPServer` by `ToolHost`.
5. **`get_session_changes` stays** (D-22: phase 9). Its only sender is `tracking.py`, whose request stays too. Keep the host's `_query_daemon`
   and let it return the handler's bare dict through `daemon.dispatch`; do not send it through the envelope.
6. **`daemon.py`, envelope.** `dispatch(request)` stays the synchronous router over bare handler results and now raises coded errors. A new
   `async answer(request, received)` is the only place that builds a reply: checks, deadline, load wait, catch-up, `dispatch`, notices.
   - Order of checks: JSON object with a string `cmd`, else `bad_request`; `ping` and `shutdown` answered for every protocol and version;
     other commands with another or missing `protocol`, or a newer `version`, `version_mismatch` and nothing runs; unknown name,
     `unknown_command`. An older `version` with protocol 1 is served with `version_skew`.
   - `ToolError` gives its own `code`; every other exception `tool_error` with the traceback in the log.
   - An over-long line makes `readline()` raise `ValueError`: answer `bad_request` in an envelope. The named limit is phase 9.
   - Delete `get_graph_snapshot`, its handler, its row and the `serialize_graph` import.
7. **Deadline.** `received = time.monotonic()` when the line arrived; deadline = `received + deadline_ms / 1000`. The load wait, the listing in the
   executor, the catch-up (`min(CATCH_UP_SECONDS, remaining)`) and execution all end at it. The `timeout` message names `state`, `indexed` and
   `total`: `stopped at the deadline; state indexing, 3 of 10 files`. A catch-up that leaves files unread gives `catch_up_pending`.
8. **States.** `state` is derived, first that applies: `loading` (no bridge yet), `indexing`, `degraded` (reasons not empty), `ready`.
   - `run()`: lock, socket, then load in the pool, then one assignment of the bridge on the loop. Parsing the saved state **and** the
     bridge build both run in the pool. No handler may create a bridge: while loading, `ping` and `dashboard` answer at once with zeros and no
     summary; every other command waits for the load inside its deadline, else `timeout` with state `loading`. Commands with no
     `deadline_ms` wait at most 15 s.
   - In-process use (tests, `handle_ping` without `run`) still needs a bridge: keep `_ensure_bridge()` for that, called by nothing in `run`'s
     path before the load ends.
   - Index pass: an exception sets `index_failed`; run again after `INDEX_RETRY_SECONDS = (5.0, 30.0, 120.0)`; after the third retry stop.
     Four attempts in all. A completed pass clears the reason. `CancelledError` passes through. Watcher and catch-up start only when the
     first pass has completed.
   - **Trap, a wrong graph after a retry:** files read before the failure have their hash stored, so the retry skips them, `changed` is 0 and
     `resolve_steps()` never runs: a graph with no links that is then saved and trusted. Keep a flag `_links_pending`, set when a file is
     applied or removed in the pass, cleared after `resolve_steps()` has ended. Resolve when it is set, and `_save_if_dirty` does nothing
     while it is set.
   - Saving: a failure stores `last_save_error` and counts; the third in a row adds `save_failing`; a success clears all three.
   - **`_maybe_auto_init` is deleted**, method and calls. Tests index in process through `tests/daemon_kit.py`: `index_now(daemon,
     max_files=None)`, which drains `daemon._index_steps(max_files)`. `process_change` on an unindexed daemon no longer indexes the project.
9. **Notices.** One pure function `build_notices(facts) -> list[dict]` in `daemon.py`, called from `answer` only, for `ok` and error replies.
   `facts` is a small frozen dataclass with one field per code, so a unit test forces all 13 without a daemon. It orders, keeps one per
   code, flattens newlines and cuts to 200 characters. It stays in `daemon.py`; phase 9 moves it to `daemon/notices.py`.
   A project with no tracked file: `call_tool` answers `not_indexed` with state, `indexed` and `total`; for the home folder add "Start the
   agent inside a project." (SETUP.md quotes the idea). Delete the text that `_handle_client` puts in front of the result.
10. **Dashboard.** `summary` only when `state` is `ready` or `degraded` and `summary_revision` differs from the current revision.
11. **Module pages** `daemon.md` and `mcp-tools.md` (host part): "Today", "Failure behaviour" and "Problems" describe what is now built.

### Tests to write first

- `test_ipc.py`: the four outcomes; every daemon code round-trips with notices and revision; `bad_reply` three ways; a reply that trickles ends
  at the deadline; `ensure_daemon`: older ping, and a ping with no `version`, one `shutdown` and one start each; newer version with
  `protocol: 2`, `version_mismatch` and no `shutdown`; an older fake that ignores `shutdown` with a 2 s deadline, `Timeout` in under 3 s; a fake
  that stays `loading` twice, then the first other ping is returned; disabled, no start; two fakes, both ids from `paths.daemon_ids()` and
  one `shutdown` to each by `request_id`; the import check in a subprocess.
- `test_daemon_protocol.py`: ping has exactly the 15 names; `ping` with `protocol: 2` is answered; `call_tool` with older `version` served with
  `version_skew`; with newer `version` or `protocol: 2`, `version_mismatch` and the tool spy shows no call; without `deadline_ms`,
  `bad_request`; an error reply carries `notices`, `revision`, `epoch`; `unknown_command`, `unknown_tool`, `tool_error`, `not_indexed`;
  `null` numbers accepted; no `get_graph_snapshot`.
- `test_daemon_states.py`: a state read stubbed to sleep 3 s, ping under 200 ms with `loading` and null revision, a `call_tool` sent meanwhile is
  answered after it; load held 1 s with `deadline_ms: 5000`, an answer that is not `not_indexed`; a deadline shorter than the load, `timeout`
  naming `loading`. An index that raises once: `degraded`, `index_failed`, a `degraded` notice, then `ready`, and **the links equal those of a
  clean index**. One that always raises: exactly four attempts (patch the waits). Three failed saves, `save_failing`; nothing saved while links
  are pending. An index function patched to fail, then every command sent: never called.
- `test_daemon_notices.py`: a table with one case per code; the set of cases equals `ipc.NOTICE_CODES`; the six later codes `xfail`; the
  pure builder with everything forced gives 13, in order, each at most 200 characters on one line; an error reply during indexing carries
  `indexing` (use `tool_error` now; add the `not_found` case as `xfail` for phase 5).
- `test_tool_deadline.py`: `deadline_ms: 500` to a looping tool gives `timeout` within one check, with `state` in the message; the catch-up is cut by a
  short deadline and never exceeds 10 s; `check_deadline` on an object with no `deadline`.
- `test_daemon_commands.py`: the exemption for `shutdown` is gone; `ipc.py` is its sender.
- `test_daemon.py`, `test_auto_init.py`, `test_file_watcher.py`, `test_launch_regressions.py`: `_maybe_auto_init` becomes
  `index_now`; `["alive"]` and `"error" in` become envelope reads; the socket tests send `protocol`, `version` and `deadline_ms`.

### Done when

- `python -m pytest tests/test_ipc.py tests/test_daemon_protocol.py tests/test_daemon_states.py tests/test_daemon_notices.py tests/test_tool_deadline.py tests/test_daemon.py tests/test_daemon_commands.py tests/test_auto_init.py tests/test_file_watcher.py tests/test_launch_regressions.py tests/test_mcp_tools/test_tracking.py -q` passes.
- `python3 -c "import sys, streamrag.ipc, streamrag.paths; print(sorted(m for m in sys.modules if m.startswith('streamrag')))"` prints `['streamrag', 'streamrag.ipc', 'streamrag.paths']`.
- `grep -rn "_maybe_auto_init\|parser_off" streamrag` and `grep -rn "get_graph_snapshot" streamrag/daemon.py` are empty.
- `grep -rn "StreamRAGMCPServer" streamrag/mcp_tools` is empty.
- `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests` is empty (true since phase 3; keep it so).

---

## P04-b: The proxy forwards, one call at a time, and never answers

Decisions: D-07, D-44, D-09 (proxy part), D-08 (rendering), D-06 (request keys); the proxy side of a new `epoch` (D-26).

**Modify:** `streamrag/mcp_server.py`, `docs/architecture/README.md`, `docs/architecture/modules/mcp-server.md`.
**Tests, new:** `tests/test_mcp_proxy.py`.
**Tests, edit:** `tests/test_mcp_tools/test_mcp_server.py` (rewrite), `tests/test_live_mcp_integration.py`,
`tests/test_mcp_tools/test_integration.py`, `tests/test_mcp_tools/test_native.py`, `tests/test_mcp_tools/test_analysis.py`,
`tests/test_mcp_tools/test_navigation.py`, `tests/test_mcp_tools/test_overview.py`, `tests/test_end_to_end.py`, `tests/test_one_daemon.py`,
`tests/contract_kit.py`, `tests/test_contracts.py`.

### Steps

1. **Delete** the whole class `StreamRAGMCPServer`, the whole class `_StatusAwareApp`, `PING_TIMEOUT_SECONDS`, `START_RETRY_SECONDS`,
   `INDEX_WAIT_SECONDS`, the `basicConfig` call (P04-c puts it in `cli.cmd_mcp`), and the imports they leave unused. Keep `_load_mcp_class`
   (`doctor` uses it until phase 13) and `create_mcp_app(project_path)`. Rewrite the module docstring, which promises a fallback.
2. **State object** (one per app): `project`, `base_revision`, `seen_revision`, `epoch`, one `threading.Lock`, the start thread.
   `forward(tool, arguments)` is module level in name; bind the state with a closure or `functools.partial` in `create_mcp_app`, so that two apps
   in one process do not share it.
3. **Start.** `create_mcp_app` starts one daemon thread that runs `ipc.ensure_daemon(project, monotonic() + ipc.START_WAIT_SECONDS)` and
   records its reply under the lock. Building the app and listing tools never wait for it. An exception in the thread is logged.
4. **Recording a reply** with a revision, `ok` or error: first ever, `epoch`, `base_revision` and `seen_revision` from it; same epoch,
   `seen_revision` assigned (never a maximum); new epoch, store it, `base_revision = 0`, `seen_revision` = the reply's revision. A reply without a
   revision changes nothing.
5. **`forward`.** `seconds` = 60 or `STREAMRAG_TOOL_TIMEOUT` (positive number, else ignored); `deadline = monotonic() + seconds`.
   Join the start thread, then take the lock, each with the time left; out of time: the `timeout` result, nothing sent. Send with
   `deadline_ms` computed now and socket deadline `deadline + 1`. Then:

   | Outcome | Action |
   |---|---|
   | `Ok` | notice lines, then the result |
   | `Unreachable` | `ensure_daemon` once with the call's deadline; `Ok`: send once more; `Timeout`: the `timeout` result; `DaemonError`: its code and message; else ``not_running: StreamRAG daemon is not running; run `streamrag doctor` `` and the log path from `paths` |
   | `DaemonError("version_mismatch")` | `ensure_daemon` once; `Ok`: send once more; `Timeout`: the `timeout` result; else the daemon's code and message |
   | any other `DaemonError` | notice lines, then `<code>: <message>`; nothing is sent again |
   | `Timeout` | `timeout: no answer from the StreamRAG daemon within <N> s (daemon busy)`; not sent again |

   At most one resend per call, whatever the second outcome is. No `ping` before a `call_tool`, no sleep, no wait for indexing.
   `ensure_daemon` appears in exactly these three places (start thread, two rows above).
6. **Error results. Trap: do not raise.** In `mcp` 1.x and 2.x a raised `ToolError` gets "Error executing tool X: " in front, and 2.x drops the text
   of other exceptions, so the first line would not be `<code>: <message>`. **Return** a result object instead; both libraries pass a returned
   `CallToolResult` through. Verified with 1.30.0 and 2.4.1 through a real client session, for a stub annotated `-> str`:

       text = "..."; CallToolResult(content=[TextContent(type="text", text=text)], isError=True, structuredContent={"result": text})

   `structuredContent` is needed: 1.x validates it against the output schema derived from `-> str`. The source of 1.26 and later has this path and
   1.9.4 does not; a fresh environment installs the newest 1.x or 2.x. Phase 13 pins the version. Import both names from `mcp.types` inside
   `create_mcp_app`, as `mcp` stays an import of that function. Tests read `isError` or `is_error`.
7. **Stubs.** Until the table of phase 5, pass a small registrar (new name) to `register_all_tools(registrar, None)`. Its `.tool()` registers
   a **synchronous** wrapper made with `functools.wraps`, so name, signature and description stay, which calls `forward`. The original function is
   never called. `mcp_tools` modules import no graph code at run time; the import test below keeps that true.
8. **Tests that used the proxy as a graph holder.** `test_integration.py` (22, 108, 136, 482 to 523) and `test_native.py` (110 to 177): a small local class
   with `project_path`, `_ensure_graph_loaded()` and `_session_changes`. `test_native.py:40,60` outline `mcp_server.py` and expect the class name: expect
   `create_mcp_app`. That file goes in phase 5; do not polish it. `test_analysis.py:116`, `test_navigation.py:66`, `test_overview.py:66`: docstring words only.
9. **`test_live_mcp_integration.py`:** delete the two `_ensure_graph_loaded` tests, the `get_graph_snapshot` test and `_snapshot`. Keep the watcher test
   (phase 9) and the saved-source test (phase 8). Do not rename the file.
10. **`test_end_to_end.py`:** the first answer may be `not_indexed` or carry `indexing`, because the wait is gone: poll until an answer has neither, then
    assert. After a `SIGKILL` the very next call must recover, so no fixed wait. Find processes with `daemon_pids`, `ensure_daemon` with
    `isinstance(..., Ok)`. `test_one_daemon.py` (if phase 3 made it): the same.
11. **Contracts, last, needs P04-a's code.** `contract_kit.py`: the envelope, `state` in place of `indexing`, `index_now` in place of `_maybe_auto_init`, retry
    waits patched small, its fake on `tests/fake_daemon.py`. In `test_contracts.py` remove the expected-failure marks for the behaviours built here: the
    retried index, the version rule, the proxy never answering locally, a daemon error reported as an error, the cap and its notice, the home
    folder. Remove a mark only when the test passes; leave marks owned by later phases.
12. **Guide.** `docs/architecture/README.md`: "What happens when an agent asks" (no wait for the index, no local run), the process table, "The life of a
    daemon" (listen, then load, then index; states; retries), the "daemon has stopped" and "makes the pipeline raise" rows. Each changed row keeps its
    line in the "Contract tests" table. `modules/mcp-server.md`: "Today", "Contracts", "Failure behaviour", "Problems".

### Tests to write first (`test_mcp_proxy.py`)

Each case builds the app, joins the start thread, sets up its case, resets the counters, then makes one call. A spy on every tool function records
no call in any case.

| Case | `call_tool` delivered | starts | First line |
|---|---|---|---|
| socket missing, start fails | 0 | 1 | `not_running: ...`, with `streamrag doctor` and the log path |
| socket missing, start works | 1 | 1 | the result |
| socket refusing, both variants | 0 / 1 | 1 | as above |
| `tool_error` reply | 1 | 0 | `tool_error: ...` |
| `unknown_tool` reply | 1 | 0 | `unknown_tool: ...` |
| `bad_reply` | 1 | 0 | `bad_reply: ...` |
| no reply before the deadline | 1 | 0 | `timeout: ...(daemon busy)` |
| `version_mismatch` from an older fake | 1 to the new daemon, 1 `shutdown` | 1 | the result |
| `STREAMRAG_DISABLE_DAEMON=1`, no socket | 0 | 0, from the creation of the app | `not_running: ...` |
| the same with a fake socket | 1 | 0 | the result |

Also: the nine keys exactly; notices first, for `ok` and for error; `STREAMRAG_TOOL_TIMEOUT=2` with a 5 s reply, and with an older fake that ignores
`shutdown`, each in under 3.5 s; `=abc` sends `0 < deadline_ms <= 60000`, an integer; one `ping` before any call, and the tool list returned while that ping
is delayed 2 s; revisions 7, 9, 8 are sent back as `seen_revision` 7, 9, 8 with `base_revision` 7; a new `epoch` gives that epoch and base 0 in the
next request; two threads against a fake that sleeps 0.5 s: the second connection opens after the first reply; `=1` with the lock held 2 s: the second
call returns `timeout`, one `call_tool`; zero pings during ten calls; a failing starter is called once at build and once in the first call. Subprocess:
import the module, `logging.getLogger().handlers == []`; build the app, no name in `sys.modules` starts with `streamrag.bridge`, `streamrag.storage`,
`streamrag.daemon`, `streamrag.extractor` or `streamrag.languages`. `test_mcp_server.py` keeps only `register_all_tools` and the missing-`mcp` error.

### Done when

- `python -m pytest tests/test_mcp_proxy.py tests/test_mcp_tools tests/test_live_mcp_integration.py tests/test_end_to_end.py tests/test_one_daemon.py tests/test_contracts.py tests/test_guide.py -q` passes (drop `test_one_daemon.py` if phase 3 made none).
- `grep -n "load_project_state\|deserialize_graph\|DeltaGraphBridge\|StreamRAGMCPServer\|_StatusAwareApp" streamrag/mcp_server.py` is empty.
- `grep -n "time.sleep\|socket\.\|basicConfig" streamrag/mcp_server.py` is empty.
- With P04-a in: `grep -rn "get_graph_snapshot\|status_notice\|_last_ping" streamrag` is empty.

---

## P04-c: CLI, dashboard, hooks and settings on protocol 1

Decisions: D-06 (clients), D-44 (logging), D-09 (the setting, the dashboard's 20 s), D-08 (printing), D-20 (states shown).

**Modify:** `streamrag/cli.py`, `streamrag/tui/app.py`, `streamrag/tui/views.py`, `hooks/scripts/on_file_change.py`, `hooks/scripts/pre_compact.py`,
`benchmarks/scale.py`, `SETUP.md`, `docs/architecture/modules/launch-cli.md`, `docs/architecture/modules/dashboard.md`.
**Tests, edit:** `tests/test_cli.py`, `tests/test_tui.py`, `tests/test_hooks.py`.

### Steps

1. **`SETUP.md` first:** the row for `STREAMRAG_TOOL_TIMEOUT` ("Longest time one question may take, in seconds. 60 by default"); `tests/test_guide.py`
   fails between the moment code reads the variable and your row. Symptom rows for `not_running` (run `streamrag doctor`) and `version_mismatch`
   (restart the agent so it loads the newer copy).
2. **`cli.py`.** `cmd_mcp` calls `logging.basicConfig(...)` with the arguments `mcp_server.py` has today, `stream=sys.stderr` included, before it imports the
   server: stdout belongs to MCP. `_dashboard_data`: `ipc.ensure_daemon`, then poll `dashboard` within its 120 s, which stays until phase 13. Return
   the data or the failing outcome; `status` prints `ipc.describe(outcome)` and exits 1; the text for `Unreachable` still names `doctor`. **Trap:** the loop
   waits for a `summary`: stop at once on an error. A `degraded` daemon does send a summary. Warning lines above the summary for `too_broad`, `skipped_by_cap`
   and `degraded`. `status --json` keeps its shape. `doctor` keeps `_load_mcp_class`.
3. **`tui/app.py`.** `poll` sends `summary_revision` = the envelope's `revision` of the last reply that brought a summary, and keeps the epoch beside it: with
   a new epoch send none. On a `DaemonError` keep the last summary and show `describe(outcome)`; `ensure_daemon` only after `Unreachable` or
   `version_mismatch`; `Timeout` shows "daemon busy" and starts nothing. `search`: `call_tool` with `deadline_ms: 20000`, `source: "dashboard"`, notice lines above
   the answer, an error as it is.
4. **`tui/views.py`** `header`: from `status["state"]`: `loading`, `indexing n/m`, `degraded: <reasons>`, `live`; the error line; the warnings "home folder: not
   indexed" and "N files over the limit". The line is cut at the right edge, so warnings come before the counts. Keep the positional parameters and add
   `error: str = ""`.
5. **Hooks, daemon part only.** `on_file_change.py`: `isinstance(outcome, ipc.Ok)`, then `outcome.result.get("systemMessage", "")`; printed output unchanged; it
   keeps starting a daemon until phase 10. `pre_compact.py` is registered until phase 10 and sends `get_compact_summary`: the same change, otherwise it
   silently falls back on every compaction. Any failure: exit 0, as today.
6. **`benchmarks/scale.py`.** `wait` until `state` is `ready`; exit with a message on `degraded`. `ask` sends `deadline_ms: 60000` and exits on anything but
   `Ok`, so a failed answer is never timed as a good one.
7. **Module pages** `launch-cli.md` and `dashboard.md`: describe what is now built.

### Tests to write first

- `test_cli.py`: an error reply is printed as it is, exit 1, at once; `Unreachable` names `doctor`; three skipped files give a warning line; `cmd_mcp`
  configures logging on stderr (patch `create_mcp_app`).
- `test_tui.py`: header text per state, for an error and for both warnings; an error keeps the old summary; a `Timeout` starts no daemon; the search request
  has `deadline_ms` 20000 and `source`; `summary_revision` is sent. The fixture's status `{"indexing": False}` becomes `ping_record()` from `tests/fake_daemon.py`.
- `test_hooks.py`: one run of `on_file_change.py` against a `FakeDaemon` whose reply holds a BREAKING message, one with an error reply; one run of
  `pre_compact.py` that prints the summary of the envelope.

### Done when

- `python -m pytest tests/test_cli.py tests/test_tui.py tests/test_hooks.py tests/test_guide.py -q` passes.
- `grep -rn "socket\." streamrag/tui streamrag/cli.py` is empty.
- `grep -rnE '"alive"|\["indexing"\]|send_request' streamrag/cli.py streamrag/tui hooks/scripts benchmarks/scale.py` is empty.
- `grep -n "basicConfig" streamrag/cli.py` prints one line, inside `cmd_mcp`; `grep -n "STREAMRAG_TOOL_TIMEOUT" SETUP.md` prints the row.

---

## When all three are done

- `python -m pytest tests/ -q` is green; the only new expected failures are the six notice codes and the `not_found` with `indexing` case.
- `grep -rn "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` is empty.
- By hand, in a temporary home: start a daemon from a checkout of f7d68f3a, then one tool call through `bin/streamrag mcp` of this copy. The old daemon is
  replaced once and the call answers.

## Notes for the scheduler

- P04-b's last steps (end to end, contracts) need P04-a's daemon; everything else runs against `fake_daemon.py`.
- P05-a extends `errors.py` and `host.py`; P09-a splits `daemon.py` and moves `build_notices`; both follow this phase.
- Two points the decisions leave open and this plan fixes: `deadline` in `ipc` is a `time.monotonic()` instant, and unknown proxy numbers travel as `null`.
