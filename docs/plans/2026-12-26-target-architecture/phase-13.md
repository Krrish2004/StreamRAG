# Phase 13: Launch (D-03, D-45, D-04, D-05)

Read those four decisions in `docs/architecture/decisions.md` first; they win over this page. D-02, D-06, D-20, D-37 and D-39
say what already exists. Background: `docs/architecture/modules/launch-cli.md` ("Target design", "How to check").
Line numbers are version 3.0.0 (commit 43eb0841). Phases 1 to 12 have moved code: find things by name.

Gate to phase 14: `install.sh` passes in a temporary home, and the first release tag exists. The tag is the maintainer's:
**nobody here creates or pushes one.** That half of the gate stays open and is reported as open.

Three packages, built at the same time in one working copy. No file is in two of them.

| Package | Owns |
|---|---|
| **P13-a** | The lock, `scripts/launch.py`, `bin/streamrag`, one MCP library version, version number, CI |
| **P13-b** | `install.sh`, `cli.py`, `setup`, `stop`, `uninstall`, `reindex`, README, SETUP, changelog |
| **P13-c** | `status`, `doctor`, the architecture guide, `CLAUDE.md` |

Edit only the files of your package. If you need a change elsewhere, report it.

## State relied on (check first; if a name differs use the real one, if a thing is missing stop and report)

- Phases 3 and 9: `streamrag/paths.py` with `resolve_project`, `project_id`, the state directory (`STREAMRAG_STATE_DIR`, mode 0700),
  `daemon_ids()`, and the names `daemon_<id>.sock`, `daemon_<id>.lock`, `daemon_<id>.log`, `daemon_<id>.log.1`, `graph_<id>.json`,
  `graph_<id>.json.tmp`. No PID file, no parser log. `scripts/launch.py` holds the one other literal of the state rule.
- Phases 3 and 4: `streamrag/ipc.py` with `request(project, cmd, fields, deadline)`, `request_id(id, cmd, fields, deadline)`,
  `ensure_daemon(project, deadline)` and the outcomes `Ok`, `DaemonError`, `Unreachable`, `Timeout`. `cmd_mcp` holds
  `logging.basicConfig`. `.mcp.json` runs `bin/streamrag mcp`; `[project.scripts]` is gone. `ensure_daemon` starts the daemon with
  `sys.executable`.
- Phase 4: a fake daemon for tests (expected `tests/fake_daemon.py`). Import it; do not edit it.
- Ping has the fifteen fields of D-06. `dashboard` takes `since` and `summary_revision`.
- Phase 10: `hooks/hooks.json` holds one `PostToolUse` entry, or an empty `hooks` object when the gate of D-23 failed.
- Phase 11: `graph_<id>.json` is written by the daemon only. **No client reads it**, not even its stamp. Two commands delete it, and only
  while they hold the instance lock.
- Phase 12: `languages/table.py` has the grammar column; `parsers/node.py` has `NodeParser`; `parsers/rust` and `parsers/java` are gone.
- Test files written by earlier phases, names expected: `tests/test_launch_paths.py` (phase 1), `tests/test_entry_point.py`,
  `tests/test_paths.py`, `tests/test_ipc.py` (phase 3). They and `tests/test_end_to_end.py` seed the 3.0.0 environment
  (`venv/.requirements`), which stops working here. Run `grep -rln "\.requirements\|launch\.VENV\|environment_ready\|_dashboard_data" tests`
  first; a hit that no package lists goes to the coordinator.

## Interfaces fixed now (all three code against these)

**`scripts/launch.py`** (P13-a). Standard library only, no effect at import, and it must *parse* on Python 3.8: no `X | Y` annotations and no
`match`, or an old interpreter shows a syntax error in place of the message. It is not in the package; tests load it with
`importlib.util.spec_from_file_location`.

```python
ROOT: str; STATE: str; LOCK_FILE: str          # LOCK_FILE = ROOT/requirements.lock
def top_level_packages() -> list               # import names, read from the lock
def fingerprint() -> str
def environment(fp=None) -> str                # <STATE>/venvs/<fingerprint>
def environment_ready() -> bool                # the marker .ready exists, nothing else
def build_environment() -> None                # under <STATE>/venvs.lock; raises on failure
def main() -> int
```

**One rule for every command** (`--version` and `--help` included): no ready environment means build it in a detached child, wait, then run
the command; a failed build ends the run with exit 1 and the command does not run. So `streamrag.cli` always runs inside a ready
environment. No command has a rule of its own.

**`doctor` items.** Always the five keys `{name, ok, required, detail, fix}`; `fix` is `""` when there is nothing to fix. Names, in order:
`python`, `platform`, `state directory`, `environment` (launcher); `agents`, `claude`, `codex`, `antigravity`, `edit hook`, `daemon`,
`grammars`, `typescript parser` (`doctor.py`). Text form: `✓ name: detail`; a failure is `✗ name: detail` when required, `– name: detail` when
not, followed by `  fix: ...`.

**`streamrag/status.py`, `streamrag/doctor.py`** (P13-c): `run(project: str, as_json: bool) -> int`. `cli.py` (P13-b) parses and calls them.

**`streamrag/agents.py`** (P13-b), standard library only:

```python
ROOT: str; LAUNCHER: str                       # LAUNCHER = ROOT/bin/streamrag
NAMES = ("claude", "codex", "antigravity")
@dataclass(frozen=True)
class Listing: ok: bool; detail: str
def installed(name) -> bool                    # its command is on PATH: claude, codex, agy
def listing(name) -> Listing                   # asks the agent; ok only when it points at THIS clone
def register(name) -> Listing                  # remove, add, then listing()
def unregister(name) -> Optional[str]          # None when gone or never there, else the error
```

**`tests/launch_fakes.py`** (P13-a writes this FIRST):

- `fake_uv(bin_dir, *, fail=False, sleep=0.0)`: an executable `uv`. `uv venv ... DIR` makes a real one (`python -m venv --without-pip DIR`);
  `uv pip install ...` puts an empty module per `top_level_packages()` name in its site-packages. Each call is logged to a file.
- `seed_environment(state_dir) -> str`: `venvs/<fingerprint>/bin/python` as a script `exec "<sys.executable>" "$@"`, plus `.ready`. Not a
  symlink: Python would look for its packages beside the link. For tests that need a launch without a build.

Every test that starts `bin/streamrag` sets `STREAMRAG_PYTHON=sys.executable`; otherwise the `python3` on PATH gives another fingerprint.

## Verified on this machine while planning

- `uv pip compile --universal --generate-hashes --quiet pyproject.toml -o requirements.lock` with the base list below resolves for Python 3.10+
  (`mcp` 1.30.0). uv writes that command as the file's header and marks each direct dependency `# via streamrag (pyproject.toml)`, also inside
  a multi-line `# via` list. So the lock itself says which packages are top level and how to regenerate it: **no generator script is needed.** A
  second run onto the existing file gives identical bytes, because uv keeps the pins it finds.
- `uv venv --relocatable`, `uv pip install --require-hashes -r requirements.lock`, then renaming the directory: all eleven imports and
  `from mcp.server.fastmcp import FastMCP` work. (An earlier check: `python -m venv` with pip works too through `bin/python -m ...`.)
- `git clone --depth 1 /local/path` ignores the depth; tests need a `file://` URL to get a shallow clone.
- Agent commands (earlier check, real formats): `codex mcp list --json` puts JSON on stdout and warnings on stderr, the entry has
  `transport.command` and `transport.args`; `codex mcp remove` of a missing name exits 0. `agy mcp list` is a text table `NAME TYPE STATUS
  COMMAND/URL`, long paths not cut; `agy mcp remove` of a missing name exits 1. `claude plugin list --json` is an array of `{id: "streamrag@streamrag",
  enabled, installPath, version, ...}` mixed with other plugins; `claude plugin marketplace list --json` gives `{name, source, path}`;
  `claude plugin uninstall` and `marketplace remove` of something missing exit 1.
- **Never run a real agent command against the real home.** Use a temporary `HOME`, unset `CODEX_HOME`, `CLAUDE_CONFIG_DIR` and `CLAUDE_PLUGIN_ROOT`, and
  build PATH from the fake folder plus `/usr/bin:/bin` only, or the real `claude`, `codex` and `agy` are found.

---

## P13-a  Locked dependencies, one environment per fingerprint, one MCP version

**Decisions.** D-03, D-45, the four launcher checks and the platform rule of D-05.

**Files.** Modify `scripts/launch.py`, `bin/streamrag`, `pyproject.toml`, `streamrag/mcp_server.py`, `streamrag/__init__.py`,
`.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, `.github/workflows/correctness.yml`, `.github/workflows/benchmark.yml`.
Create `requirements.lock`, `tests/launch_fakes.py`, `tests/test_launch.py`. Edit tests `tests/test_launch_paths.py`,
`tests/test_launch_regressions.py` (delete `test_launcher_rebuilds_a_broken_environment`, 102-115), `tests/test_entry_point.py`, `tests/test_end_to_end.py`.

**Tests first** (`tests/test_launch.py`; temporary `HOME` and `STREAMRAG_STATE_DIR`, `fake_uv` on PATH).

1. Regenerate the lock and compare: copy `pyproject.toml` and the committed lock to a temporary folder, run the header's command there, bytes equal. Marked
   `integration`; skipped only when `uv` is missing and `CI` is not set. This is the one test that needs the network. Copying the lock matters:
   without it every upstream release fails the test.
2. Without network: every `[project].dependencies` name is pinned with `==` and has a hash; `top_level_packages()` equals the
   list in `pyproject.toml`; the pinned `mcp` starts with `1.`.
3. Two lock files, two builds: two directories, and a digest of every file of the first is unchanged.
4. Fingerprint: changes with the lock bytes, with `major.minor`, and with `sys.base_prefix`; equal inside and outside a virtual environment of one base.
5. Kill a build midway (`fake_uv(sleep=...)`, kill the process group): nothing without `.ready` is executed; the next launch builds and removes the
   leftover `.build-*`.
6. Two launches at once build once. A package that does not import means no `.ready`.
7. `launch.main` with a marked environment and a `subprocess.run` that raises reaches `os.execve`: no interpreter is started to check it.
8. `launch.main` for `status`, `stop --all` and `doctor`, each in a new home with no environment: one build before each command.
9. Reported version 3.9 with a marked environment: exit 1, and the message has the interpreter's path and `STREAMRAG_PYTHON`.
10. `sys.platform = "win32"`: one message, exit 1, no traceback, `fcntl` not imported.
11. `fake_uv(fail=True)`: `mcp` exits 1 with empty stdout and one fix line on stderr; `doctor` prints `✗ environment: ...`; `doctor --json` prints a JSON array whose
    `environment` item has `ok == false`, exit 1. A state directory that is not writable gives the `state directory` item.
12. `bin/streamrag` uses `STREAMRAG_PYTHON` when set, also through a symlink to a symlink.

**Steps.**

1. `tests/launch_fakes.py`.
2. `pyproject.toml`: `dependencies` = `mcp>=1.2,<2`, `rich`, `psutil`, `msgpack`, `tree-sitter` and `tree-sitter-{typescript,javascript,rust,c,cpp,java}`. Phase 12 did part of
   it: keep its lower bounds. Delete the `ast` and `parsers` extras (`embeddings` went in phase 2). `dev` keeps what it has and gains `uv`, so
   contributors and CI can run test 1.
3. Generate `requirements.lock` with the command above, from the repository root. Check `git check-ignore requirements.lock` prints nothing.
4. `launch.py`. Delete `VENV`, `VENV_PYTHON`, `REQUIREMENTS`, `--clear` and the import check at 50. `top_level_packages()` splits the lock at lines
   that start with a name, keeps blocks whose `via` names `streamrag (pyproject.toml)`, and turns `-` into `_`.
   Fingerprint: `sha256(lock bytes + "major.minor" + realpath(sys.base_prefix))`.
5. Build, holding `<STATE>/venvs.lock`: return when ready; remove every `.build-*`; make `venvs/.build-<pid>` with `uv venv --quiet --relocatable --python sys.executable`, or
   `python -m venv`; install with `--require-hashes -r requirements.lock`; import all top-level packages in one run of the new interpreter; write `.ready`;
   `os.rename`. A directory at the final name without `.ready` is renamed to a `.build-*` name, never edited in place.
6. `main`: the four checks in the order of the names above, before anything else and for every command, then build when needed, then `os.execve`. `import fcntl` moves into the
   build. The state directory is created with mode 0700. A failure is printed on stderr; for `doctor` it is printed on stdout as an item (JSON: an array
   with that one item) and the exit code is 1. Keep the PYTHONPATH filter (108-109) and the detached child (81-88).
7. The installer's output goes to stderr as it comes. stdout belongs to MCP: only the failed `doctor` item is ever written there.
8. `bin/streamrag`: `${STREAMRAG_PYTHON:-python3}` in both places that name `python3`.
9. D-45, `mcp_server.py`: delete `_load_mcp_class` with its `MCPServer` branch and the `pip install` advice; `create_mcp_app` imports `FastMCP` from `mcp.server.fastmcp`.
   Port or delete tests that patch the function (`grep -rn _load_mcp_class tests`; none at 3.0.0). `cli.py`'s use of it is removed by P13-b.
10. Version 3.1.0 in the four files, unless an earlier phase raised it. 3.0.0 is on users' machines from `main`, and the version rule of D-06, the state stamp of D-39 and Claude
    Code's plugin update all need another number. Leave the descriptions: phase 15.
11. CI, `correctness.yml`: install with `pip install -e ".[dev]"`; the clean-machine step becomes `HOME=$(mktemp -d) bin/streamrag doctor --json` piped to a Python check that parses
    one array, finds the five keys in each item, and finds that the only required item with `ok == false` is `agents`. CI has no agent on PATH and D-05 makes that
    check required, so `doctor` exits 1 there: do not let the step depend on its exit code. Keep the matrix, macOS, ruff, coverage and bundle steps of
    phase 1. `benchmark.yml`: only the install line, if it still names the extras; phase 16 rewrites that file.
12. Move the seeding in `test_entry_point.py` and `test_end_to_end.py` to `seed_environment`. In `test_launch_paths.py` replace the checks of the old
    build commands, delete what `test_launch.py` now covers, and remove the expected-failure mark of `test_install_fails_when_setup_fails`
    when P13-b has landed.

**Traps.**

- An agent that gives up closes the build child's stderr. A `log()` that raises `BrokenPipeError` must not end the build: ignore `OSError` there.
- A virtual environment is not relocatable in general: always `bin/python -m ...`, never its console scripts.
- `os.makedirs(mode=)` applies to the last folder only, and the umask cuts it; that is fine for 0700.
- The settings test (phases 1 and 3) sees `STREAMRAG_PYTHON` in `bin/` and `launch.py` and wants the row in SETUP.md: that is P13-b's file.
- The D-02 grep allows one `.claude/streamrag` literal in `launch.py`. The docstring must not add a second.

**Done when.** See the package list; all commands run from the repository root.

---

## P13-b  Install, update, removal and the command line

**Decisions.** D-04, and from D-03 "Removal" and "The daemon starter".

**Files.** Modify `install.sh`, `streamrag/cli.py`, `streamrag/paths.py`, `streamrag/ipc.py`, `README.md`, `SETUP.md`, `CHANGELOG.md`.
Create `streamrag/agents.py`, `streamrag/lifecycle.py`, `tests/agent_fakes.py`, `tests/test_agents.py`, `tests/test_lifecycle.py`, `tests/test_install.py`.
Edit tests `tests/test_cli.py`, `tests/test_paths.py`, `tests/test_ipc.py`.

**Tests first.**

- `agent_fakes.py`: executables `claude`, `codex`, `agy` that keep registrations in a file under the temporary home, print the real formats above
  with the exit codes for a missing name, and log their arguments. One switch makes `add` fail, another makes it succeed without registering.
- `test_agents.py`: `register` for Claude Code runs exactly the four commands of D-04 in order; twice gives equal listings; another clone's registration is replaced; a failed
  remove is ignored, a failed add is an error; `add` that registers nothing gives `ok=False`; JSON parses with warnings on stderr.
- `test_cli.py`: rewrite the setup tests. Exit codes of `setup`: 0 when at least one agent is on PATH and every agent on PATH is registered; 1 with none on PATH; 1 when one
  fails, the others still registered. `cli.main([])` runs `tui`. The command list is exactly the nine of D-04; `restart` and `update` are unknown.
  `status` and `doctor` pass `(project, as_json)` through. Remove the status and doctor tests: P13-c ports them from git. Keep the version and shipped-file tests.
- `test_lifecycle.py`:
  - D-04's fixture: a dead `daemon_aaaaaaaaaaaa.sock`, `graph_aaaaaaaaaaaa.json`, one fake daemon, two environment directories with `sys.prefix` patched to one of
    them. `stop --all` sends one `shutdown`, leaves no `daemon_*` or `graph_*` file, `venvs/` holds one directory, `venv` and `venv.lock` of 3.0.0 are gone, exit 0.
  - The same with a daemon that keeps its lock (wait patched short): exit 1, the socket is named, every file is still there.
  - A 3.0.0 daemon: lock `daemon_<id>.pid.lock`, a reply without `ok`. It is stopped all the same.
  - A daemon that is saving: its socket is gone and its lock is held. `stop --all` waits for it.
  - `stop` with nothing running exits 0 and touches no other project.
  - `reindex` (`real_daemon`): new epoch, only this project's state file was deleted, one daemon runs.
  - `uninstall`: no socket, link or state directory; a link to another clone stays; with `STREAMRAG_STATE_DIR` naming a folder that holds a foreign file, that file stays
    and is named; a daemon that keeps its lock means exit 1 and state kept; twice in a row exits 0.
- `test_install.py` (`integration`): a git repository from copies of `bin`, `scripts`, `streamrag`, `hooks`, `parsers/typescript/dist`, `pyproject.toml`, `requirements.lock`, `.mcp.json`,
  `.claude-plugin`, reached as `file://`, with `v3.0.1` on one commit, `v3.0.10` and `v3.1.0-rc1` on the next, and one more commit after them; `fake_uv`, fake agents, temporary home.
  - New install: exit 0, three registrations, HEAD is `v3.0.10`. Again: equal listings. After a new tag `v3.0.11`: updated.
  - `STREAMRAG_HOME` is a `--depth 1` clone of the branch head: HEAD becomes `v3.0.10`.
  - `STREAMRAG_REF` set to a branch, then to a tag. No tag at all: non-zero with "no release found". Failing installer: non-zero. One agent failing: non-zero, the
    others registered. A local edit that blocks the checkout: git's message, non-zero, the edit is still there.

**Steps.**

1. `paths.py`: add what is missing of `environments_dir()` (`venvs/`), `environments_lock()` (`venvs.lock`), the 3.0.0 names `venv`, `venv.lock` and `daemon_<id>.pid.lock`, and
   a function that lists every `daemon_*` and `graph_*` file of the state directory. No other module spells a path. Delete `environment_python()` if phase 3 left it.
2. `ipc.py`: only if something of the fixed interpreter path is left (`grep -rn "_daemon_python\|venv/bin/python\|environment_python" streamrag`). The starter uses `sys.executable`. If phase 4 has a helper
   that waits for an instance lock, use it; else write one in `lifecycle.py`.
3. `lifecycle.py`: `stop(project)`, `stop_all()`, `reindex(project)`, `uninstall()`. No socket code: `ipc.request` and `ipc.request_id` with ids from `paths.daemon_ids()`. Ignore the reply and
   judge by the lock, at most `STOP_WAIT_SECONDS = 10`.
   - `stop_all` takes **every** `daemon_*.lock` in the state directory, not only those with a socket: a daemon on its way out has closed its socket and is still saving. Delete
     only when all are held: state files, sockets, logs, environments, and the lock files last. Remove environments under `venvs.lock`: every directory of
     `venvs/`, `.build-*` included, whose real path is not that of `sys.prefix`; then 3.0.0's `venv` and `venv.lock`.
   - `stop` waits for the lock too, so that the next command does not meet a daemon that is leaving; it exits 1 when the lock stays held.
   - `reindex`: shutdown, lock, delete the state file and its `.tmp`, release, `ipc.ensure_daemon(project, 15)`. A `Timeout` there means "still loading" and is fine.
   - `uninstall`: unregister, `stop_all`, delete the state directory and the link, print what is left (the clone folder, foreign files, a registration that failed), end with "restart
     your agents". Delete the default state directory whole; in an overridden one only the entries StreamRAG makes, then `rmdir`: the variable could name a home folder. It
     deletes the environment it runs from, so import everything first.
4. `agents.py`. Claude Code: `plugin uninstall streamrag@streamrag`, `plugin marketplace remove streamrag`, `plugin marketplace add ROOT`, `plugin install streamrag@streamrag`; `ok` when the plugin is listed
   and enabled and marketplace `streamrag` has the real path of ROOT. Codex and Antigravity: `mcp remove streamrag`, `mcp add streamrag -- LAUNCHER mcp`; `ok` when the listed command is
   LAUNCHER. Each call has a timeout and `stdin=DEVNULL`. Do not use `claude mcp list`: it starts every server to check it.
5. `cli.py`: arguments and dispatch. `tui`, `split` and `mcp` keep their behaviour. `stop` and `reindex` take the optional project path of the other commands; `stop --all` with a path
   and `uninstall` with a path are usage errors. `doctor` has `--json` and no other flag. Delete `_dashboard_data`, `INDEX_WAIT_SECONDS`, the bodies of `cmd_status` and `cmd_doctor`.
   `mcp_server` appears on one line, the import in `cmd_mcp`.
6. `install.sh`, in the order of D-04: tools check (with `${STREAMRAG_PYTHON:-python3}`), ref, clone or fetch, link, `stop --all`, `setup`. Ref: `STREAMRAG_REF`, else the first name without a hyphen from `git
   ls-remote --tags --refs --sort=-v:refname "$source" 'v[0-9]*'`; an empty result is "no release found" and exit 1, and the message names `STREAMRAG_REF=main`. The clone, fetch and checkout lines are
   those of D-04, word for word. Link with `ln -sfn`. No `|| true`, no `git pull`, no `reset --hard`.
7. `README.md`: delete the two `/plugin` lines (25-31) so `install.sh` is the one route; line 40 without a fixed path; the nine commands in "Commands"; removal (163-164) becomes `streamrag uninstall`;
   Contributing: `pip install -e ".[dev]"`, and the lock command after a dependency change.
8. `SETUP.md`: rows `STREAMRAG_PYTHON` and `STREAMRAG_REF` (the table then holds the nine names of D-02, and `STREAMRAG_SCULTA` until phase 14); the symptom "Python older than 3.10" names
   `STREAMRAG_PYTHON`; "Anything else" names `streamrag reindex` and `stop --all`; a short "Releasing" section: both checks of D-41 green on the commit, the four Claude Code commands of `setup`
   run once against a real Claude Code with the transcript linked from `decisions.md`, then the tag.
9. `CHANGELOG.md`: the 3.1.0 section; earlier phases may have started it.

**Traps.**

- `curl ... | sh` reads the script from stdin. Give `</dev/null` to the `streamrag` calls so no child can read the rest of the script.
- Under `set -e` in `sh` a failure inside a pipeline is hidden: test the ref for emptiness.
- An open proxy starts a daemon again on its next call. `stop --all` right before `setup` accepts that; `uninstall` says "restart your agents".
- `stop --all` removes environments that an open proxy or dashboard still runs from. D-03 accepts it, and `install.sh` ends by telling the user to restart the agents.
- Ids of 3.0.0 have the same shape as today's: never guess from a name which rule made it.
- macOS cuts socket paths at 104 bytes: short temporary homes under `/tmp`.
- Until the maintainer tags a release, the published `install.sh` finds none and exits 1. Say so in your report: `main` must not be published before the tag.

---

## P13-c  Status, doctor and the guide

**Decisions.** D-05, and from D-06 "print an error reply as it is, and show `too_broad` and `skipped_by_cap` as header warnings"; D-43 for the guide.

**Files.** Create `streamrag/status.py`, `streamrag/doctor.py`, `tests/test_status.py`, `tests/test_doctor.py`. Modify `CLAUDE.md`, `docs/architecture/README.md` and in
`docs/architecture/modules/` `launch-cli.md`, `mcp-server.md`, `native-parsers.md`, `dashboard.md`, `daemon.md`, `quality.md`. Do not touch `cli.py`, `README.md` or `SETUP.md`.

**Tests first** (fake daemon of phase 4 or a patched `ipc`).

`test_status.py`, with the summary text assertions that earlier phases left in `tests/test_cli.py` (take them from git):

- `indexing` 3 of 10 prints `indexing 3 of 10`, then the summary once the state is `ready`; `loading` prints `loading saved index`.
- `--json` in `indexing` and in `loading` returns within 1 s, null summary, one ping and no more. Its keys are exactly `schema`, `state`, `reasons`, `indexed`, `total`, `summary`; `schema == 1`.
- `degraded` with `index_failed`: a header line with that word, then the summary; JSON has `reasons == ["index_failed"]` and a summary with no `schema` key.
- Only a failed start prints "not running" with the last log lines, exit 1, and with `--json` nothing on stdout. A slow index never prints it (fake clock past 120 s).
- A daemon that accepts and does not answer: "timeout: daemon busy", never "not running". An error reply such as `version_mismatch` prints code and message, exit 1.
- `too_broad` and `skipped_by_cap` come before the summary; `parsers` is printed; `dropped_links` only when it is not 0. Ctrl-C ends without a traceback, exit 130.

`test_doctor.py`:

- `--json` prints one array and nothing else on stdout; five keys per item; the first four items are the launcher's, passed, with the fingerprint and the path of the environment.
- Each check failing alone gives its `fix`; a failed required check exits 1, a failed optional one 0.
- No agent on PATH: `agents` fails and is required. One agent registered: the others are items with `ok == true`, `required == false`, "not on PATH, skipped", exit 0.
- No `node` on PATH, one fake agent registered: exit 0, `typescript parser` has `required == false` and `ok == false`.
- `hooks.json` without `PostToolUse`, or `claude` not on PATH: no `edit hook` item. A hook script that is missing or exits 1 fails.
- `doctor` deletes nothing: the state directory's environments are the same before and after. A check that raises is a failed item, not a traceback.

**Steps.**

1. `status.py`. Ping first with `ipc.request`. `Ok` with an equal version: use its `state` directly, because `ensure_daemon` waits until `loading` is over and would hide that
   state and delay `--json`. `Unreachable` or another version: `ipc.ensure_daemon(project, 15)`; when that gives `Timeout`, ping again, the daemon may still be loading. Poll once per second with no deadline; a daemon that
   disappears goes through the same start again. In `ready` or `degraded` send `dashboard` with `since: 0, summary_revision: null` and print `summary` as `cli.py:73-84` does today. If the reply has no summary, the
   state changed in between: keep polling. Phase 14 changes the summary's fields: pass the object through untouched in JSON.
2. `doctor.py`: small functions that each return a frozen `Check`.

   | Item | Check | Required | Fix |
   |---|---|---|---|
   | the launcher's four | passed; the launcher made them | yes | none |
   | `agents` | at least one agent on PATH | yes | install one, then `streamrag setup` |
   | `claude`, `codex`, `antigravity` | `agents.listing(name).ok` | when on PATH | `streamrag setup <agent>` |
   | `edit hook` | the command of `hooks.json`, with `CLAUDE_PLUGIN_ROOT` set, exits 0 on `{}` within its timeout | yes | run `install.sh` again |
   | `daemon` | `ipc.ensure_daemon` is `Ok`, version and `protocol` equal the code; the line shows `state` | yes | `streamrag stop --all`, and the log path |
   | `grammars` | each grammar of `languages/table.py` parses one snippet without an error node | yes | delete the named environment and run `streamrag doctor` |
   | `typescript parser` | Node 18+ on PATH and a `NodeParser` of its own answers `hello`; the line shows `parsers` from ping | no | install Node.js 18+, restart the agent |

   `doctor` does not wait for the index: it checks an install, and a long first index is not a fault. It has no "MCP library" line, does not compare the lock with `pyproject.toml`, and has no Java, Rust-binary or Sculta line.
   Always close the `NodeParser`. Do not call `build_registry`: D-37 allows one call, in the daemon. A test holds the snippets' keys equal to the table's grammars.
3. Guide, as built: rewrite `launch-cli.md` ("Today", "Contracts", "Failure behaviour"; finished rows leave "Problems"); `docs/architecture/README.md` 62-64 and the source map row; `CLAUDE.md` layout rows for `requirements.lock`,
   `agents.py`, `lifecycle.py`, `status.py`, `doctor.py`; and only the lines this phase made false in the other five pages (`_load_mcp_class`, the fixed interpreter path, the 120 s wait, the `doctor` lines, the CI steps).
   `decisions.md` is not edited and no figure is redrawn (phase 17).

**Traps.**

- a and b land at the same time: patch `agents` and `ipc` through their modules (`ipc.ensure_daemon(...)`), and use only the interfaces above.
- No extension literal such as `".rs"` outside `languages/table.py` (D-38). Key the snippets by grammar name.
- `too_broad` in a home folder is a warning, not a failure.
- The guide's table and link tests must stay green; `docs/architecture/` holds uncommitted edits by the owner, so change only the lines you need.

---

## Joining the three

1. The whole suite once, and `ruff check --select E9,F streamrag hooks scripts tests benchmarks`.
2. `HOME=$(mktemp -d) sh install.sh` with fake agents, the real `uv` and the network, `STREAMRAG_SOURCE` a local `file://` clone tagged in a temporary folder (never tag this repository).
3. `HOME=$(mktemp -d) bin/streamrag doctor --json` parses.

Left to the maintainer, reported and not done: the four Claude Code commands against a real Claude Code with the transcript linked from `decisions.md`, then the first `v3.x.y` tag.
