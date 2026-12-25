# Install, launcher and command line

This module puts StreamRAG on a machine, builds the private Python environment it runs in, and turns
`streamrag <command>` into a running process. Every agent reaches the MCP server through it, and the plugin files
(`.mcp.json`, commands, skill, agent prompt) tell Claude Code where to find it. The daemon is started by clients with
the interpreter this module builds.

Two terms are used throughout. The **launcher** is `scripts/launch.py`, a script that uses only the standard library
and runs before any dependency exists. The **environment** is the private virtual environment the launcher builds
and then runs the command line in.

| File | What it is |
|---|---|
| `install.sh` | Clones the repository, links `streamrag` onto PATH, runs `setup` |
| `bin/streamrag` | Shell wrapper: finds its own repository and runs the launcher |
| `scripts/launch.py` | The launcher: builds the environment, then runs `streamrag.cli` in it |
| `streamrag/cli.py` | The commands: `tui`, `status`, `mcp`, `split`, `setup`, `doctor` |
| `.mcp.json` | Tells Claude Code how to start the MCP server |
| `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Plugin name, version, description and source |
| `commands/*.md`, `skills/streamrag-context/SKILL.md`, `agents/graph-analyzer.md` | Prompt files Claude Code loads |
| `pyproject.toml` | Package metadata, a dependency list and a console script |
| `SETUP.md` | Troubleshooting and the settings table |
| `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py` | An older command line beside the real one |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-launch-cli-dark.webp">
  <img alt="Target design. Agents and a person both start through bin/streamrag, the only entry point. It picks an environment named by a fingerprint, the hash of requirements.lock and the Python version, with one environment per fingerprint and none cleared in place, and then streamrag.cli runs the command. The pip script, python -m streamrag.mcp_server and the ':-.' default in .mcp.json are removed." src="../figures/m-launch-cli-light.webp">
</picture>

## Today

**Install.** `install.sh` reads the install folder from `STREAMRAG_HOME` (default `~/.local/share/streamrag`) and
the source from `STREAMRAG_SOURCE` (`install.sh:4-5`). It requires `git`, `python3` and Python 3.10 or newer
(`install.sh:8-12`). When a clone exists it runs `git pull --ff-only`; otherwise it runs `git clone --depth 1` of the
default branch (`install.sh:14-20`). It links `~/.local/bin/streamrag` to the clone's `bin/streamrag`
(`install.sh:21-22`) and runs `streamrag setup || true` (`install.sh:23`), so a failed setup does not change the
exit code. The repository has no tag: `git tag` prints nothing.

**Four ways in.**

1. `bin/streamrag` resolves its own symlink and runs `python3 scripts/launch.py` with the same arguments
   (`bin/streamrag:3-4`).
2. `.mcp.json` does not use `bin/streamrag`. It runs `python3 ${CLAUDE_PLUGIN_ROOT:-.}/scripts/launch.py mcp`
   (`.mcp.json:4-8`).
3. `pyproject.toml` declares a console script `streamrag = "streamrag.cli:main"` (`pyproject.toml:26-27`). It skips
   the launcher.
4. `python -m streamrag.mcp_server --project-path` has its own `main` (`streamrag/mcp_server.py:306-330`). Its
   default project is the working directory (`streamrag/mcp_server.py:319`).

**The launcher.** The steps of `scripts/launch.py`, in order:

1. It fixes four paths: the repository it lives in, the state directory `~/.claude/streamrag`, the environment
   `venv` inside it, and `venv/bin/python` (`scripts/launch.py:19-22`).
2. It refuses to run when the Python that started it is older than 3.10 (`scripts/launch.py:92-95`).
3. It checks the environment. The fingerprint is the SHA-256 of seven requirement strings
   (`scripts/launch.py:23-31,40-41`). The environment is ready when the file `venv/.requirements` holds that
   fingerprint and `venv/bin/python -c "import msgpack, rich"` exits 0 (`scripts/launch.py:44-53`). This starts one
   extra interpreter on every launch whose fingerprint file matches.
4. When the environment is not ready, it runs itself again with `--install-dependencies` in a new session
   (`scripts/launch.py:81-88,99-101`) and waits for it. That child takes a file lock on `venv.lock`, checks again, then builds:
   `uv venv --clear` and `uv pip install` when `uv` is on PATH, else `python -m venv --clear` and `pip install`
   (`scripts/launch.py:60-75`). It writes `.requirements` last (`scripts/launch.py:76-77`).
5. A failed build prints two lines on stderr and returns 1 (`scripts/launch.py:102-106`).
6. It puts the repository first on `PYTHONPATH`, drops inherited entries that contain `$`, and replaces itself
   with `venv/bin/python -m streamrag.cli <arguments>` (`scripts/launch.py:107-110`).

Everything the launcher prints goes to stderr, because stdout carries MCP (`scripts/launch.py:9,36-37,56-57`).

**The commands.** `streamrag/cli.py` registers six commands, and no command means `tui`
(`streamrag/cli.py:150-151,161-162`).

- The project is the path given, else the working directory (`streamrag/cli.py:20-22`). Only `mcp` also reads
  `CLAUDE_PROJECT_DIR` (`streamrag/cli.py:28`). A test holds the other commands to the working directory
  (`tests/test_launch_regressions.py:96-99`).
- `mcp` builds the MCP app and serves it over stdio (`streamrag/cli.py:25-29`).
- `tui` opens the dashboard (`streamrag/cli.py:32-35`). `split` opens it in a tmux pane, or prints the command and
  returns 1 outside tmux (`streamrag/cli.py:38-47`).
- `status` and `doctor` share `_dashboard_data`. It starts the daemon when needed, then sends `{"cmd": "dashboard"}`
  again and again, 0.1 s apart, until a reply contains `summary`, for at most 120 s (`streamrag/cli.py:17,50-60`). The daemon leaves
  `summary` out while it is indexing (`streamrag/daemon.py:753`).
- `status` prints the summary as text, or as JSON with `--json` (`streamrag/cli.py:63-85`). With no data it prints
  "The StreamRAG daemon did not start" and returns 1 (`streamrag/cli.py:67-69`).
- `setup` registers StreamRAG with each agent found on PATH. For Claude Code it adds the repository as a
  marketplace and installs the plugin. For Codex and Antigravity it runs `mcp add streamrag -- <bin/streamrag> mcp`
  (`streamrag/cli.py:90-95`). It returns 0 when at least one agent succeeded (`streamrag/cli.py:96-111`).
- `doctor` prints seven lines: Python, the MCP library, the index, Node, Java, the Rust parser binary and Sculta
  (`streamrag/cli.py:124-141`). Only the MCP library and the index are required (`streamrag/cli.py:127,129,131-132`).

**Starting the daemon.** `cli.py` holds no code that starts a daemon. It calls `ensure_daemon`
(`streamrag/cli.py:52`), which starts one when no socket answers (`streamrag/daemon_client.py:99-104`). The starter
prefers `~/.claude/streamrag/venv/bin/python` and falls back to the current interpreter
(`streamrag/daemon_client.py:53-56`). It runs the daemon from the client's own copy of the code
(`streamrag/daemon_client.py:64-68,74`) and opens the daemon log for writing, which empties it
(`streamrag/daemon_client.py:72`).

**The plugin files.** The marketplace entry has `"source": "./"`, so the whole repository is the plugin
(`.claude-plugin/marketplace.json:13`). `/streamrag` runs `bin/streamrag status` and `/streamrag-dashboard` runs
`bin/streamrag split` (`commands/streamrag.md:9`, `commands/streamrag-dashboard.md:9`). `/streamrag-ask` and
`/streamrag-context` are prompts that name MCP tools (`commands/streamrag-ask.md:6-7`,
`commands/streamrag-context.md:6-7`). The skill is a tool table and three habits
(`skills/streamrag-context/SKILL.md:12-31`). The hook commands run `python3` from PATH, not the launcher
(`hooks/hooks.json:10,21`).

**What tests reach.** CI runs `HOME=$(mktemp -d) bin/streamrag doctor` once per Python version, on Linux
(`.github/workflows/correctness.yml:12,16,27-28`). Unit tests cover `status`, `setup` with a mocked `subprocess`,
`split`, the version strings and `environment_ready` (`tests/test_cli.py:18-66`,
`tests/test_launch_regressions.py:102-115`).

## Contracts

What other modules and users rely on today.

| Contract | Where |
|---|---|
| `launch.py <args>` runs `streamrag.cli <args>` inside the environment, with the repository first on `PYTHONPATH` | `scripts/launch.py:107-110` |
| stdout of `streamrag mcp` carries only MCP; the launcher writes to stderr | `scripts/launch.py:9,36-37,57` |
| The environment's interpreter is `~/.claude/streamrag/venv/bin/python`. The path is written in two files | `scripts/launch.py:20-22`, `streamrag/daemon_client.py:55` |
| The environment contains `mcp`, `rich`, `psutil`, `msgpack`, `tree-sitter`, `tree-sitter-typescript`, `tree-sitter-rust` | `scripts/launch.py:23-31` |
| `streamrag mcp [path]`: the project is the path, else `CLAUDE_PROJECT_DIR`, else the working directory | `streamrag/cli.py:28` |
| The project's identity is the first 12 hexadecimal characters of the SHA-256 of its absolute path | `streamrag/daemon.py:191` |
| `status --json` prints the daemon's `summary` object unchanged. Text mode reads `project`, `counts`, `languages`, `files`, `hubs`, `cycles` | `streamrag/cli.py:70-84` |
| The `dashboard` command returns `summary` only when the daemon is not indexing and the request's `revision` differs from the daemon's. The command line sends no `revision` | `streamrag/daemon.py:753`, `streamrag/cli.py:56` |
| Exit codes: `status` 1 with no data; `setup` 1 when nothing was registered; `doctor` 1 when a required check fails; `split` 1 outside tmux | `streamrag/cli.py:69,111,142,43` |
| The version is equal in `streamrag/__init__.py`, `pyproject.toml`, `plugin.json` and `marketplace.json` | `tests/test_cli.py:58-66` |
| `bin/streamrag`, `install.sh` and `scripts/launch.py` are executable; the TypeScript bundle and the Java jar are present | `tests/test_cli.py:69-74` |
| Hooks run under the `python3` on PATH, not the environment. The extractor registry the edit hook imports loads without `msgpack` | `hooks/hooks.json:10,21`, `hooks/scripts/on_file_change.py:20`, `tests/test_launch_regressions.py:39-43` |
| `setup` accepts the agent names `claude`, `codex`, `antigravity`; the Antigravity binary is `agy` | `streamrag/cli.py:91-94,155` |

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| Claude Code starts the server with `CLAUDE_PLUGIN_ROOT` unset, from a subfolder | The path becomes `./scripts/launch.py`, which does not exist there; the server does not start (`.mcp.json:6`) | `.mcp.json` has no `:-.` default and names `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` (D-01) |
| An agent starts in `repo/sub`, or the project is named through a symlink (a path argument or `CLAUDE_PROJECT_DIR`) | A second project identity, so a second daemon and index: the id hashes `abspath`, which keeps symlinks (`streamrag/cli.py:20-22,28`, `streamrag/daemon.py:191`). A working directory entered through a symlink is not affected, because `os.getcwd()` returns the real path | `resolve_project` walks up to the folder that contains `.git` and applies `realpath`; one id (D-02) |
| No ready environment when `streamrag mcp` starts | The build runs inside the MCP start in a detached child; progress is on stderr only (`scripts/launch.py:67,81-88`) | `mcp` waits for the build, writes progress to stderr, and exits non-zero with "run streamrag doctor" when the build fails (D-03) |
| The requirement list changes, or another copy has another list | The one shared environment is rebuilt with `--clear` while daemons run from it (`scripts/launch.py:70,73`, `streamrag/daemon_client.py:55`) | A new directory `<state>/venvs/<fingerprint>/`; an existing one is never cleared (D-03) |
| A build is interrupted | `.requirements` is not written, so the next launch builds again in the same folder (`scripts/launch.py:76-77`) | The build happens in a temporary directory and is renamed into place; a directory without the marker file is never executed (D-03) |
| An environment exists but lacks `mcp`, `psutil` or `tree_sitter` | Accepted: only `msgpack` and `rich` are imported (`scripts/launch.py:50`) | The marker is written only after every top-level package in the lock was imported (D-03) |
| `setup` fails during `install.sh` | Exit code 0 (`install.sh:23`) | `install.sh` exits non-zero when the build or a registration fails (D-04) |
| `setup` runs when nothing needs registering again | It runs `marketplace add` and `plugin install` again and trusts the exit codes (`streamrag/cli.py:91-92,103-106`) | `setup` is add-or-replace and verifies by listing each agent's servers, one line per agent (D-04) |
| The first index takes longer than 120 s | `status` says "The StreamRAG daemon did not start"; `doctor` says "daemon did not answer" (`streamrag/cli.py:54-60,68,132`) | `status` and `doctor` print `indexing n of m`, once per second, with no failure deadline (D-05) |
| The daemon cannot be started | The same message as a slow index (`streamrag/cli.py:52-53,68`) | "not running" with the log tail, printed only in this case (D-05) |
| The code was updated while an older daemon runs | Nothing checks: ping carries no version (`streamrag/daemon.py:711-722`) and no command sends `shutdown` (`streamrag/cli.py:150-151`). The daemon lives until an hour idle (`streamrag/daemon.py:75`) | A newer client sends `shutdown` and starts its own daemon once; `install.sh` runs `streamrag stop --all` first (D-06, D-04) |
| The user removes StreamRAG | Manual steps; `~/.local/bin/streamrag` and running daemons stay (`README.md:163-164`, `install.sh:22`) | `streamrag uninstall` removes registrations, stops daemons, deletes the state directory and the link (D-04) |
| An unsupported platform | `import fcntl` raises at the top of the launcher (`scripts/launch.py:12`) | `launch.py` exits with one clear message outside macOS, Linux and WSL (D-05) |
| A wheel install (`pip install streamrag`) | `setup` registers `<site-packages>/bin/streamrag`, which a wheel does not contain (`streamrag/cli.py:15-16,93-94`, `pyproject.toml:46-48`) | `[project.scripts]` is deleted and SETUP.md states that a wheel install is unsupported (D-01) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| The `:-.` default makes the server fail to start from a subfolder | `.mcp.json:6` | High | D-01 |
| Four entry points with four behaviours | `bin/streamrag:4`, `.mcp.json:4-8`, `pyproject.toml:26-27`, `streamrag/mcp_server.py:306-330` | Medium | D-01 |
| The pip path registers a launcher that a wheel does not ship | `streamrag/cli.py:15-16,91-94`, `pyproject.toml:46-48` | Medium | D-01 |
| The project is whatever directory the caller had; `mcp` and the other commands use two rules | `streamrag/cli.py:20-22,28`, `streamrag/daemon.py:191`, `tests/test_launch_regressions.py:96-99` | High | D-02 |
| The state directory is spelled out in several files | `scripts/launch.py:20`, `streamrag/daemon.py:169`, `streamrag/daemon_client.py:55`, `streamrag/mcp_server.py:55,63`, `streamrag/parsers/manager.py:53` | Medium | D-02 |
| The settings table lists four variables; the code reads more | `SETUP.md:21-24`, `install.sh:4-5`, `streamrag/daemon_client.py:61`, `streamrag/daemon.py:944,1096` | Low | D-02 |
| Two dependency lists that disagree | `scripts/launch.py:23-31`, `pyproject.toml:24,34-35` | Medium | D-03 |
| Dependencies are ranges with no lock and no hashes; `uv.lock` is ignored | `scripts/launch.py:23-31`, `.gitignore:42` | Medium | D-03 |
| The one environment is cleared in place while daemons run from it | `scripts/launch.py:70,73`, `streamrag/daemon_client.py:55` | High | D-03 |
| The readiness check imports two of seven packages, and the fingerprint leaves out the Python version | `scripts/launch.py:40-41,50` | Medium | D-03 |
| The first start builds the environment inside the MCP start, and only stderr says so | `scripts/launch.py:67,81-88`, `README.md:39` | Medium | D-03 |
| The daemon's interpreter is a fixed path, a second owner of the environment's location | `streamrag/daemon_client.py:53-56` | Medium | D-03 |
| `install.sh` hides every `setup` failure | `install.sh:23` | High | D-04 |
| Users get the default branch head; there is no release tag | `install.sh:16,19` | Medium | D-04 |
| No stop, uninstall or reindex command; removal leaves a link and running daemons | `streamrag/cli.py:150-151`, `README.md:163-164`, `install.sh:22` | Medium | D-04 |
| `setup` does not verify what it registered | `streamrag/cli.py:103-109`, `tests/test_cli.py:32-49` | Medium | D-04 |
| Claude Code and Codex run two copies of the code for one project when the plugin comes from the GitHub marketplace and Codex from the `install.sh` clone; each client starts the daemon from its own copy | `README.md:29-30,36`, `install.sh:19`, `streamrag/cli.py:93`, `streamrag/daemon_client.py:64-68` | Medium | D-04 |
| A slow first index is reported as a dead daemon, with no progress shown | `streamrag/cli.py:17,54-60,68,132`, `streamrag/daemon.py:753` | High | D-05 |
| `doctor` checks that binaries exist, not what `setup` claims; it labels the Rust binary "C/C++" and imports a private function | `streamrag/cli.py:124,126,133-141` | Medium | D-05 |
| No version check between code and a running daemon | `streamrag/daemon.py:711-722`, `streamrag/daemon.py:75` | High | D-06 |
| An older command line sits beside the real one | `scripts/query_graph.py` (1,128 lines by `wc -l`), `scripts/init_graph.py`, `scripts/dump_graph.py` | Low | D-12 |
| Prompt files say "instead of grep" and "answered in milliseconds" | `skills/streamrag-context/SKILL.md:10`, `.claude-plugin/plugin.json:4`, `.claude-plugin/marketplace.json:11`, `streamrag/mcp_server.py:291` | Medium | D-13 |
| The skill's tool table has no `session_changes` row, carries its own version string, and its `name` has a space | `skills/streamrag-context/SKILL.md:2,4,12-24`, `streamrag/mcp_tools/tracking.py:80`, `agents/graph-analyzer.md:2` | Low | D-13 |
| `doctor` checks for a Java runtime, a Rust binary and Sculta | `streamrag/cli.py:135-141` | Low | D-37, D-40 |
| `launch.main`, the build, the symlink resolution, `install.sh` and the content of `.mcp.json` have no test | `tests/test_launch_regressions.py:102-115`, `.github/workflows/correctness.yml:28,39-40` | Medium | D-42, D-01 |

## Target design

Nothing in this section is built.

**Entry point.** `bin/streamrag` is the only entry point (D-01). `.mcp.json` becomes
`"command": "${CLAUDE_PLUGIN_ROOT}/bin/streamrag", "args": ["mcp"]` with no `:-.` default, and it is a plugin file
only (D-01). `streamrag setup` registers the absolute path of `bin/streamrag` for Codex and Antigravity (D-01).
Contributors register with `bin/streamrag setup` like users (D-01).

**Files.**

| File | Target |
|---|---|
| `bin/streamrag` | The only entry point (D-01) |
| `scripts/launch.py` | Builds or finds the environment for the current fingerprint, then runs the command (D-03). Keeps one literal copy of the state-directory rule, held equal to `paths.py` by a test (D-02). Exits with one clear message outside macOS, Linux and WSL (D-05) |
| `requirements.lock` | New. Committed, hashed, generated from `pyproject.toml`; it is what the launcher installs (D-03) |
| `pyproject.toml` | The source of the dependency list. Stays for `pip install -e` by contributors. `[project.scripts]` is deleted. The `ast` and `parsers` extras are merged into the base list and the `embeddings` extra is deleted (D-01, D-03) |
| `streamrag/paths.py` | New, standard library only. Owns `resolve_project`, the project id, the state directory and the names of socket, lock, log, state file and environments. `cli.py` imports it (D-02) |
| `streamrag/ipc.py` | New, standard library only. The one daemon client; replaces `daemon_client.py`. `cli.py` contains no socket code (D-06) |
| `streamrag/cli.py` | Today's six commands plus `stop [--all]`, `uninstall` and `reindex`. There is no `restart` and no `update` command (D-04) |
| `install.sh` | Checks out the latest `v*` release tag, runs `streamrag stop --all`, then `streamrag setup`, and exits non-zero on a failed build or registration (D-04) |
| `SETUP.md` | States that a wheel install is unsupported, and lists every environment variable the code reads (D-01, D-02) |
| `skills/streamrag-context/SKILL.md`, `commands/streamrag-ask.md`, `agents/graph-analyzer.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | Rewritten to one positioning; the skill's tool table is generated from `streamrag/mcp_tools/table.py`, a new file (D-11, D-12, D-13) |

**The project.** `resolve_project(explicit=None)` returns the explicit path, else `CLAUDE_PROJECT_DIR`, else the
nearest ancestor of the working directory that contains `.git`, else the working directory; the result goes through
`os.path.realpath` (D-02). The walk upward uses no subprocess (D-02). The project id is `sha256(realpath)[:12]`
(D-02). Every command uses this one rule, so the test that holds commands to the working directory
(`tests/test_launch_regressions.py:96-99`) is replaced by the test of D-02.

**State this module owns.** The private environments, in `<state>/venvs/<fingerprint>/` (D-03). The state directory
is `~/.claude/streamrag`, with the override `STREAMRAG_STATE_DIR` (D-02). The fingerprint is
`sha256(lock bytes + Python major.minor)` (D-03).

**Building an environment.** A build runs under the existing file lock, in a temporary directory, and is renamed
into place (D-03). An existing environment is never cleared (D-03). A marker file, written last and only after
every top-level package in the lock was imported, means "ready" (D-03). `streamrag setup` builds the environment in
the foreground and exits non-zero on failure (D-03). When `streamrag mcp` finds no ready environment it waits for
the build, writes progress to stderr, and exits non-zero with "run streamrag doctor" when the build fails (D-03).
The daemon starter uses the interpreter the launcher ran with, not a fixed path (D-03). `streamrag doctor` removes
environments that no live daemon's interpreter path points into (D-03).

**Base dependencies.** `mcp`, `rich`, `psutil`, `msgpack`, `tree-sitter`, and the grammars for TypeScript,
JavaScript, Rust, C, C++ and Java (D-03).

**Commands.**

| Command | Target behaviour |
|---|---|
| `setup [agent]` | Add-or-replace. Registers every agent against the one clone. Verifies by listing each agent's servers and prints one line per agent (D-04) |
| `stop [--all]` | Sends `shutdown`. With `--all` it also removes files named with the old project hash (D-04, D-02) |
| `uninstall` | Removes registrations, stops daemons, deletes the state directory and the `~/.local/bin/streamrag` link, and prints what it left behind (D-04) |
| `reindex` | Stops the daemon, deletes the state file, starts the daemon (D-04) |
| `status` | Reads `state` from ping. Prints "not running" with the log tail only when starting the daemon fails; prints `indexing n of m` once per second with no failure deadline, and Ctrl-C exits; else prints the summary. The summary stays withheld while indexing (D-05). An error reply is printed as it is, and `too_broad` and `skipped_by_cap` are header warnings (D-06) |
| `status --json` | Returns at once with `{schema: 1, state, indexed, total, summary}`; `summary` is null until the state is `ready` (D-05). The summary is the public format `schema: 1` (D-40) |
| `doctor [--json]` | One line and one fix per failing check: Python version; a ready environment for the current fingerprint; the lock equals `pyproject.toml`; each agent on PATH lists the server; the hook is registered; daemon version and protocol equal the code; the state directory is writable; Node is present and the TypeScript parser answers `hello`; each tree-sitter grammar parses one fixture. Exit 1 on a failed required check (D-05). It shows `parsers` from ping (D-37) |
| `doctor --write-docs` | Generates the tool table in `SKILL.md` from the new `streamrag/mcp_tools/table.py` (D-13) |
| `mcp` | Starts the proxy, which lists 15 tools from one table and forwards each call (D-07, D-11, D-12) |

**Versions.** `ipc.ensure_daemon` applies one rule for every client, the command line included. Equal versions: use
the daemon. Client newer: send `shutdown`, wait for the instance lock, start its own daemon once, and report
`version_mismatch` when they still differ. Client older with equal protocol: use the daemon; the reply carries a
`version_skew` notice. Client older with a different protocol: report `version_mismatch` with "update StreamRAG"
and send no shutdown (D-06).

**Update and release.** Running `install.sh` again is the update (D-04). `STREAMRAG_REF` overrides the tag (D-04).
The release process creates the first `v3.x.y` tag (D-04).

**Payload and platforms.** The plugin payload stays the whole repository, `source: "./"` (D-05). Supported
platforms are macOS, Linux and WSL (D-05).

**Prompts and manifests.** One positioning everywhere: StreamRAG is a live map for questions about the whole
project, and grep is right for finding one name (D-13). "instead of grep", "Use instead of Grep", "RECOMMENDED" and
"answered in milliseconds" are removed from `mcp_server.py`, the tool descriptions, `plugin.json`,
`marketplace.json` and `SKILL.md` (D-13). Skill and agent names become kebab-case, and the version string in
`SKILL.md` is removed (D-13). `commands/streamrag-ask.md` is rewritten to name the tools (D-12).

**The hook does not use the launcher.** The edit hook keeps running `python3` directly and imports only
`streamrag.paths` and `streamrag.ipc` (D-23). It never starts a daemon (D-23).

**Deleted.**

| What | Decision |
|---|---|
| `mcp_server.main`, its `__main__` block, `[project.scripts]` | D-01 |
| The `:-.` default in `.mcp.json` | D-01 |
| `--clear` in `scripts/launch.py`, the single `venv` folder, the fixed interpreter path in the daemon starter | D-03 |
| The `embeddings` extra | D-03 |
| `\|\| true` in `install.sh` | D-04 |
| `daemon_client.py` | D-06 |
| `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py` | D-12 |
| `STREAMRAG_PROACTIVE`, `STREAMRAG_CONTEXT_BUDGET` | D-02 |
| The Java, Rust-binary and Sculta lines of `doctor`; `STREAMRAG_SCULTA` | D-37, D-40 |

**Tests this module gains.** Launch-path tests cover `launch.main`, the environment build, the symlink resolution
of `bin/streamrag` and `install.sh` in a temporary home (D-42). CI gains one macOS job (D-42). The settings table
is checked by a test in both directions (D-43).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| launch-cli-A1 | Which entry point is real | `bin/streamrag` is the only entry point; the pip script and `python -m streamrag.mcp_server` are deleted | D-01 |
| launch-cli-A2 | What "the project" is with no path | `CLAUDE_PROJECT_DIR`, else the nearest ancestor of the working directory that contains `.git`, else the working directory, through `realpath` | D-02 |
| launch-cli-A3 | Role of `.mcp.json` | A plugin file only, with the command `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` and no `:-.` default | D-01 |
| launch-cli-A4 | Owner of the dependency list | `pyproject.toml` is the source, and the launcher installs a committed, hashed `requirements.lock` generated from it | D-03 |
| launch-cli-A5 | One environment or one per fingerprint | One per fingerprint, in `<state>/venvs/<fingerprint>/`, never cleared in place | D-03 |
| launch-cli-A6 | Code and daemon versions differ | Only a newer client restarts the daemon, once; an older client with an equal protocol uses it with a `version_skew` notice; a different protocol is `version_mismatch` | D-06 |
| launch-cli-A7 | Install, update, removal | `install.sh` installs the latest `v*` tag and fails on error; running it again is the update; `streamrag uninstall` removes everything it created | D-04 |
| launch-cli-A8 | Where state lives, who owns the path | `~/.claude/streamrag` with the override `STREAMRAG_STATE_DIR`, owned by `streamrag/paths.py` | D-02 |
| launch-cli-A9 | Status and doctor while indexing; payload; platforms | They print `indexing n of m` with no failure deadline; the payload stays the whole repository; macOS, Linux and WSL are supported | D-05 |
| launch-cli-A10 | What prompts and manifests say | One positioning: a live map for whole-project questions, with nothing live in the text and the "instead of grep" claims removed | D-13 |

## How to check

Each item comes from the "Done when" of the decision named.

- A test parses `.mcp.json`, asserts it contains no `:-`, and asserts the command exists under the repository root
  and is executable (D-01).
- `grep -n "__main__\|def main" streamrag/mcp_server.py` and `grep -n "project.scripts" pyproject.toml` print
  nothing (D-01).
- The end-to-end test starts `bin/streamrag mcp` from a subfolder and lists 15 tools (D-01).
- A test calls `resolve_project` from `repo/`, `repo/sub`, a symlink to `repo` and a hook payload, and gets one id
  (D-02).
- `grep -rn "sha256\|\.claude/streamrag" streamrag hooks scripts` matches only `paths.py`, `models.node_id` and the
  guarded literal in `launch.py` (D-02).
- A test greps the source for `STREAMRAG_[A-Z_]+` and finds each name in SETUP.md (D-02).
- A test regenerates the lock from `pyproject.toml` and fails on a difference (D-03).
- A test runs the build with two lock files in a temporary home and finds two directories, the first unchanged byte
  for byte (D-03).
- A test kills a build midway and asserts no directory without the marker is executed (D-03).
- `grep -n -- "--clear" scripts/launch.py` prints nothing (D-03).
- CI runs `install.sh` in a temporary home with fake `claude`, `codex` and `agy` on PATH and gets exit 0 and three
  registrations; with a failing installer it gets a non-zero exit (D-04).
- Running `setup` twice gives identical listings (D-04).
- After `streamrag uninstall` the temporary home holds no socket, link or state directory (D-04).
- With a fake daemon in state `indexing` (3 of 10), `status` prints `indexing 3 of 10`, and `status --json` returns
  within 1 s with `state == "indexing"` and a null summary (D-05).
- The not-running message appears only when the start fails (D-05).
- `HOME=$(mktemp -d) bin/streamrag doctor --json` in CI parses as one object per check (D-05).
- A fake daemon with an older version receives exactly one shutdown and one start; a fake daemon with a newer
  protocol produces `version_mismatch` and receives no shutdown (D-06).
- `grep -n "socket\." streamrag/cli.py` prints nothing (D-06).
- `ls scripts/query_graph.py scripts/init_graph.py scripts/dump_graph.py` fails for every path, and
  `grep -rn "ask_graph\|query_graph\|execute_query" streamrag hooks commands skills agents` prints nothing (D-12).
- `grep -rniE "instead of grep|RECOMMENDED|in milliseconds" streamrag skills commands agents .claude-plugin` prints
  nothing, and a test asserts the tool names in `SKILL.md` equal the table keys (D-13).
- `grep -rni sculta streamrag` prints nothing (D-40).
- The launch-path tests exist and pass: `launch.main`, the environment build, the symlink resolution of
  `bin/streamrag`, and `install.sh` in a temporary home (D-42).
- The CI run on `main` shows a macOS job (D-42).
- The settings-table test passes: each row is a variable some file reads, and the reverse (D-43).
