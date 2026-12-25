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
  <img alt="Target design. Agents and a person both start through bin/streamrag, the only entry point. It picks an environment named by a fingerprint, the hash of requirements.lock, the Python version and the base interpreter's location, with one environment per fingerprint and none cleared in place, and then streamrag.cli runs the command. The pip script, python -m streamrag.mcp_server and the ':-.' default in .mcp.json are removed." src="../figures/m-launch-cli-light.webp">
</picture>

## Today

**Install.** `install.sh` reads the install folder from `STREAMRAG_HOME` (default `~/.local/share/streamrag`) and
the source from `STREAMRAG_SOURCE` (`install.sh:4-5`). It requires `git`, `python3` and Python 3.10 or newer
(`install.sh:8-12`). When a clone exists it runs `git pull --ff-only`; otherwise it runs `git clone --depth 1` of the
default branch (`install.sh:14-20`). It links `~/.local/bin/streamrag` to the clone's `bin/streamrag`
(`install.sh:21-22`) and runs `streamrag setup || true` (`install.sh:23`), so a failed setup does not change the
exit code. The repository has no tag: `git tag` prints nothing. `README.md` documents a second route for Claude
Code, `/plugin marketplace add Krrish2004/StreamRAG` and `/plugin install streamrag@streamrag`, which does not run
`install.sh` (`README.md:29-30`).

**Four ways in.**

1. `bin/streamrag` resolves its own symlink and runs `python3 scripts/launch.py` with the same arguments
   (`bin/streamrag:3-4`). The interpreter is the `python3` first on PATH (`bin/streamrag:4`, `.mcp.json:4`).
2. `.mcp.json` does not use `bin/streamrag`. It runs `python3 ${CLAUDE_PLUGIN_ROOT:-.}/scripts/launch.py mcp`
   (`.mcp.json:4-8`).
3. `pyproject.toml` declares a console script `streamrag = "streamrag.cli:main"` (`pyproject.toml:26-27`). It skips
   the launcher.
4. `python -m streamrag.mcp_server --project-path` has its own `main` (`streamrag/mcp_server.py:306-330`). Its
   default project is the working directory (`streamrag/mcp_server.py:319`).

**The launcher.** The steps of `scripts/launch.py`, in order:

1. It fixes four paths: the repository it lives in, the state directory `~/.claude/streamrag`, the environment
   `venv` inside it, and `venv/bin/python` (`scripts/launch.py:19-22`).
2. It refuses to run when the Python that started it is older than 3.10 (`scripts/launch.py:92-95`). The check
   comes before the environment is looked at (`scripts/launch.py:99`).
3. It checks the environment. The fingerprint is the SHA-256 of seven requirement strings
   (`scripts/launch.py:23-31,40-41`). The environment is ready when the file `venv/.requirements` holds that
   fingerprint and `venv/bin/python -c "import msgpack, rich"` exits 0 (`scripts/launch.py:44-53`). This starts one
   extra interpreter on every launch whose fingerprint file matches.
4. When the environment is not ready, it runs itself again with `--install-dependencies` in a new session
   (`scripts/launch.py:81-88,99-101`) and waits for it. That child takes a file lock on `venv.lock`, checks again,
   then builds: `uv venv --clear` and `uv pip install` when `uv` is on PATH, else `python -m venv --clear` and
   `pip install` (`scripts/launch.py:60-75`). It writes `.requirements` last (`scripts/launch.py:76-77`).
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
  again and again, 0.1 s apart, until a reply contains `summary`, for at most 120 s
  (`streamrag/cli.py:17,50-60`). The daemon leaves `summary` out while it is indexing (`streamrag/daemon.py:753`).
- `status` prints the summary as text, or with `--json` the bare summary object with no envelope
  (`streamrag/cli.py:63-85`, `streamrag/cli.py:71`). With no data it prints
  "The StreamRAG daemon did not start" and returns 1 (`streamrag/cli.py:67-69`).
- `setup` registers StreamRAG with each agent found on PATH. For Claude Code it adds the repository as a
  marketplace and installs the plugin. For Codex and Antigravity it runs `mcp add streamrag -- <bin/streamrag> mcp`
  (`streamrag/cli.py:90-95`). It returns 0 when at least one agent succeeded (`streamrag/cli.py:96-111`).
- `doctor` prints seven lines: Python, the MCP library, the index, Node, Java, the Rust parser binary and Sculta
  (`streamrag/cli.py:124-141`). Only the MCP library and the index are required
  (`streamrag/cli.py:127,129,131-132`). For the MCP line it imports `streamrag.mcp_server`
  (`streamrag/cli.py:126`), and that import configures the root logger (`streamrag/mcp_server.py:22-26`).

**Starting the daemon.** `cli.py` holds no code that starts a daemon. It calls `ensure_daemon`
(`streamrag/cli.py:52`), which starts one when no socket answers (`streamrag/daemon_client.py:99-104`). The starter
prefers `~/.claude/streamrag/venv/bin/python` and falls back to the current interpreter
(`streamrag/daemon_client.py:53-56`). It runs the daemon from the client's own copy of the code
(`streamrag/daemon_client.py:64-68,74`) and opens the daemon log for writing, which empties it
(`streamrag/daemon_client.py:72`). The launcher creates the state directory with `os.makedirs` and no mode
argument (`scripts/launch.py:62`).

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
| An agent starts in `repo/sub`, or the project is named through a symlink (a path argument or `CLAUDE_PROJECT_DIR`) | A second project identity, so a second daemon and index: the id hashes `abspath`, which keeps symlinks (`streamrag/cli.py:20-22,28`, `streamrag/daemon.py:191`). A working directory entered through a symlink is not affected, because `os.getcwd()` returns the real path | `resolve_project` applies `realpath` to the start directory and walks up to the nearest ancestor that contains `.git`, whichever way the path arrived; one id (D-02) |
| The `python3` first on PATH is older than 3.10 | The launcher prints the version and returns 1, also when a ready environment exists (`scripts/launch.py:92-95`); no setting names another interpreter (`bin/streamrag:4`) | The launcher prints that interpreter's path and "put Python 3.10 or newer first on PATH, or set STREAMRAG_PYTHON" and exits 1; `bin/streamrag` runs `${STREAMRAG_PYTHON:-python3}` (D-03) |
| No ready environment when a command starts | The build runs in a detached child; progress is on stderr only (`scripts/launch.py:67,81-88`) | One rule for every command: the launcher builds in a detached child, waits, writes progress to stderr, then runs the command. A failed build prints the installer's output and one fix line and exits 1, and the command does not run (D-03) |
| The build fails and the command is `doctor` | Two lines on stderr and exit 1 (`scripts/launch.py:102-106`) | The launcher prints the failed check as a `doctor` line, or as the JSON array for `--json`, and exits 1 (D-05) |
| The requirement list changes, or another copy has another list | The one shared environment is rebuilt with `--clear` while daemons run from it (`scripts/launch.py:70,73`, `streamrag/daemon_client.py:55`) | A new directory `<state>/venvs/<fingerprint>/`; an existing one is never cleared. Old ones are removed by `streamrag stop --all` (D-03) |
| A build is interrupted | `.requirements` is not written, so the next launch builds again in the same folder (`scripts/launch.py:76-77`) | The build happens in `<state>/venvs/.build-<pid>/` and is renamed into place; the next build removes leftover `.build-*` directories; a directory without the `.ready` marker is never executed (D-03) |
| An environment exists but lacks `mcp`, `psutil` or `tree_sitter` | Accepted: only `msgpack` and `rich` are imported (`scripts/launch.py:50`) | The `.ready` marker is written only after every top-level package in the lock was imported (D-03) |
| The base interpreter of an environment is upgraded or moved | Found by an import check that starts one interpreter on every launch (`scripts/launch.py:49-51`) | The fingerprint holds `realpath(sys.base_prefix)`, so the old environment is never selected and a new one is built; no interpreter is started to check (D-03) |
| `setup` fails during `install.sh` | Exit code 0 (`install.sh:23`) | `install.sh` exits non-zero when the environment build, the stop or a registration fails (D-04) |
| `install.sh` updates an existing shallow clone | `git pull --ff-only` on a `--depth 1` clone of the default branch (`install.sh:16,19`) | `git fetch --depth 1 origin "$ref"` and `git checkout --detach FETCH_HEAD`; local changes that block the checkout fail with git's message (D-04) |
| No release tag is found | The default branch head is installed (`install.sh:19`) | `install.sh` exits non-zero with "no release found" unless `STREAMRAG_REF` is set (D-04) |
| `setup` runs when nothing needs registering again | It runs `marketplace add` and `plugin install` again and trusts the exit codes (`streamrag/cli.py:91-92,103-106`) | `setup` removes the existing registration, adds one, and verifies by listing each agent's servers, one line per agent. A failed remove is ignored; a failed add is an error (D-04) |
| The first index takes longer than 120 s | `status` says "The StreamRAG daemon did not start"; `doctor` says "daemon did not answer" (`streamrag/cli.py:54-60,68,132`) | `status` prints `loading saved index` or `indexing n of m`, once per second, with no failure deadline; Ctrl-C exits (D-05) |
| The daemon is `degraded` | No such state: ping has no `state` field (`streamrag/daemon.py:711-722`) | `status` prints one header line per reason, then the summary of what the graph holds (D-05, D-20) |
| The daemon cannot be started | The same message as a slow index (`streamrag/cli.py:52-53,68`) | "not running" with the log tail, printed only in this case; `status --json` prints nothing and exits 1 (D-05) |
| Node is missing | `doctor` prints a line that is not required (`streamrag/cli.py:133-134`) | The same: the Node check is not required, `doctor` exits 0, and `parsers` shows `fallback(node_missing)` (D-05, D-37) |
| The code was updated while an older daemon runs | Nothing checks: ping carries no version (`streamrag/daemon.py:711-722`) and no command sends `shutdown` (`streamrag/cli.py:150-151`). The daemon lives until an hour idle (`streamrag/daemon.py:75`) | A newer client sends `shutdown`, waits for the instance lock and starts its own daemon once; `install.sh` runs `streamrag stop --all` before `setup` (D-06, D-04) |
| A daemon keeps its instance lock during `stop --all` | No stop command exists (`streamrag/cli.py:150-151`) | After 10 s (design constant) `stop --all` removes nothing, names the socket and exits 1 (D-04) |
| The user removes StreamRAG | Manual steps; `~/.local/bin/streamrag` and running daemons stay (`README.md:163-164`, `install.sh:22`) | `streamrag uninstall` removes the registrations, does what `stop --all` does, deletes the state directory and the link, and prints what it left behind (D-04) |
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
| The settings table lists four variables; the code reads more | `SETUP.md:21-24`, `install.sh:4-5`, `streamrag/daemon_client.py:61`, `streamrag/daemon.py:944,1096`, `streamrag/formatting.py:43` | Low | D-02 |
| Two dependency lists that disagree | `scripts/launch.py:23-31`, `pyproject.toml:24,34-35` | Medium | D-03 |
| Dependencies are ranges with no lock and no hashes; `uv.lock` is ignored | `scripts/launch.py:23-31`, `.gitignore:42` | Medium | D-03 |
| The one environment is cleared in place while daemons run from it | `scripts/launch.py:70,73`, `streamrag/daemon_client.py:55` | High | D-03 |
| The readiness check imports two of seven packages, and the fingerprint leaves out the Python version | `scripts/launch.py:40-41,50` | Medium | D-03 |
| The first start builds the environment inside the MCP start, and only stderr says so | `scripts/launch.py:67,81-88`, `README.md:39` | Medium | D-03 |
| The daemon's interpreter is a fixed path, a second owner of the environment's location | `streamrag/daemon_client.py:53-56` | Medium | D-03 |
| The launcher refuses a `python3` older than 3.10 before it looks at the environment, and nothing names another interpreter | `scripts/launch.py:92-95,99`, `bin/streamrag:4`, `.mcp.json:4` | Medium | D-03 |
| Every launch, each MCP start included, starts one extra interpreter to import-check the environment | `scripts/launch.py:50` | Low | D-03 |
| The requirement `mcp>=1.2,<3` allows two major versions, and `doctor` has a line that imports the library | `pyproject.toml:24`, `scripts/launch.py:24`, `streamrag/cli.py:125-129` | Low | D-45 |
| `install.sh` hides every `setup` failure | `install.sh:23` | High | D-04 |
| Users get the default branch head; there is no release tag | `install.sh:16,19` | Medium | D-04 |
| The `/plugin` route from GitHub installs the default branch head and never runs `install.sh` or `setup` | `README.md:29-30` | Medium | D-04 |
| An update is `git pull --ff-only` on a shallow clone that tracks a branch; it cannot move the clone to a tag | `install.sh:16,19` | Medium | D-04 |
| No stop, uninstall or reindex command; removal leaves a link and running daemons | `streamrag/cli.py:150-151`, `README.md:163-164`, `install.sh:22` | Medium | D-04 |
| `setup` does not verify what it registered | `streamrag/cli.py:103-109`, `tests/test_cli.py:32-49` | Medium | D-04 |
| Claude Code and Codex run two copies of the code for one project when the plugin comes from the GitHub marketplace and Codex from the `install.sh` clone; each client starts the daemon from its own copy | `README.md:29-30,36`, `install.sh:19`, `streamrag/cli.py:93`, `streamrag/daemon_client.py:64-68` | Medium | D-04, D-06 |
| A slow first index is reported as a dead daemon, with no progress shown | `streamrag/cli.py:17,54-60,68,132`, `streamrag/daemon.py:753` | High | D-05 |
| `doctor` checks that binaries exist, not what `setup` claims; it labels the Rust binary "C/C++" and imports a private function | `streamrag/cli.py:124,126,133-141` | Medium | D-05 |
| `status --json` prints the bare summary: no state, no reasons, no schema number | `streamrag/cli.py:71` | Medium | D-05 |
| `tui`, `split` and the bare command take the project from the argument or the working directory, with no walk-up and no `realpath` | `streamrag/cli.py:20-22,35,40,161-162` | Medium | D-02, D-04 |
| `doctor` imports `streamrag.mcp_server`, and that import configures the root logger | `streamrag/cli.py:126`, `streamrag/mcp_server.py:22-26` | Low | D-44 |
| The state directory and the daemon log are created with default permissions | `scripts/launch.py:62`, `streamrag/daemon_client.py:72` | Medium | D-47 |
| No version check between code and a running daemon | `streamrag/daemon.py:711-722`, `streamrag/daemon.py:75` | High | D-06 |
| An older command line sits beside the real one | `scripts/query_graph.py` (1,128 lines by `wc -l`), `scripts/init_graph.py`, `scripts/dump_graph.py` | Low | D-12 |
| Prompt files say "instead of grep" and "answered in milliseconds" | `skills/streamrag-context/SKILL.md:10`, `.claude-plugin/plugin.json:4`, `.claude-plugin/marketplace.json:11`, `streamrag/mcp_server.py:291` | Medium | D-13 |
| The skill's tool table has no `session_changes` row, carries its own version string, and its `name` has a space | `skills/streamrag-context/SKILL.md:2,4,12-24`, `streamrag/mcp_tools/tracking.py:80`, `agents/graph-analyzer.md:2` | Low | D-13 |
| `doctor` checks for a Java runtime, a Rust binary and Sculta | `streamrag/cli.py:135-141` | Low | D-37, D-40 |
| `launch.main`, the build, the symlink resolution, `install.sh` and the content of `.mcp.json` have no test | `tests/test_launch_regressions.py:102-115`, `.github/workflows/correctness.yml:28,39-40` | Medium | D-42, D-01 |

## Target design

Nothing in this section is built. Order of work in `decisions.md`: D-02 and D-01 land in phase 3, and D-03, D-45,
D-04 and D-05 land in phase 13.

**Entry point.** `bin/streamrag` is the only entry point for every command and for the MCP server (D-01).
`.mcp.json` becomes `"command": "${CLAUDE_PLUGIN_ROOT}/bin/streamrag", "args": ["mcp"]` with no `:-.` default. It
is a plugin file only and no longer calls `scripts/launch.py` itself (D-01). `streamrag setup` registers the
absolute path of `bin/streamrag` for Codex and Antigravity (D-01). Contributors register with `bin/streamrag setup`
like users (D-01).

**Files.**

| File | Target |
|---|---|
| `bin/streamrag` | The only entry point (D-01). Runs `scripts/launch.py` with `${STREAMRAG_PYTHON:-python3}` (D-03) |
| `scripts/launch.py` | Not an entry point (D-01). Makes four checks, builds or finds the environment for the current fingerprint, then replaces itself with the environment's interpreter (D-03, D-05). Keeps one literal copy of the state-directory rule, default and override, held equal to `paths.py` by a test (D-02) |
| `requirements.lock` | New. Committed, hashed, generated from `pyproject.toml`; it is what the launcher installs. It pins one exact 1.x version of `mcp` (D-03, D-45) |
| `pyproject.toml` | The source of the dependency list. Requires `mcp>=1.2,<2` (D-45). Stays for `pip install -e` by contributors. `[project.scripts]` is deleted. The `ast` and `parsers` extras are merged into the base list and the `embeddings` extra is deleted (D-01, D-03) |
| `streamrag/paths.py` | New, standard library only. Owns `resolve_project`, `project_id`, the state directory and every name in it. It creates the state directory with mode 0700 and sets 0700 on an existing one (D-02, D-47) |
| `streamrag/ipc.py` | New, standard library only. The one daemon client; replaces `daemon_client.py`. `cli.py` contains no socket code (D-06) |
| `streamrag/cli.py` | Nine commands: `tui`, `status [--json]`, `mcp`, `split`, `setup [agent]`, `doctor [--json]`, `stop [--all]`, `uninstall`, `reindex`. There is no `restart` and no `update` command (D-04). `cmd_mcp` holds the `logging.basicConfig` call and the only import of `streamrag.mcp_server` (D-44, D-45) |
| `install.sh` | Checks out a release tag, links `~/.local/bin/streamrag`, runs `streamrag stop --all`, then `streamrag setup`, and exits non-zero when the build, the stop or a registration fails (D-04) |
| `README.md` | Documents `install.sh` only; the two `/plugin` lines are removed (D-04) |
| `SETUP.md` | States that a wheel install is unsupported, and lists the nine settings (D-01, D-02) |
| `scripts/write_skill_table.py` | New. A contributor script that rewrites the tool table of `SKILL.md` between two marker comments (D-13) |
| `skills/streamrag-context/SKILL.md`, `commands/streamrag-ask.md`, `agents/graph-analyzer.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` | One positioning; the skill's tool table is generated from `streamrag/mcp_tools/table.py`, a new file. In `commands/streamrag-ask.md` only the name `ask_graph` is deleted (D-11, D-12, D-13) |

**The project.** `resolve_project(explicit=None)` picks a start directory: `explicit` when given, else
`CLAUDE_PROJECT_DIR` when set, else the working directory. The start goes through `os.path.realpath` (D-02). The
project is the nearest ancestor of the start directory, itself included, that contains `.git`, else the start
directory (D-02). The walk-up uses no subprocess and applies to every source, so a start in `repo/sub` gives `repo`
whichever way the path arrived (D-02). The command line passes its path argument as `explicit` (D-02). The project
id is `sha256(realpath)[:12]`, and `paths.project_id` is the only function that computes it (D-02). Every command
uses this one rule, so the test that holds commands to the working directory
(`tests/test_launch_regressions.py:96-99`) is replaced by the test of D-02.

**State this module owns.** The private environments, in `<state>/venvs/<fingerprint>/`, and the build lock
`<state>/venvs.lock` (D-02, D-03). The state directory is `~/.claude/streamrag`, with the override
`STREAMRAG_STATE_DIR` (D-02). `paths.py` names every file in it: `daemon_<id>.sock`, `daemon_<id>.lock`,
`daemon_<id>.log`, `daemon_<id>.log.1`, `graph_<id>.json`, `graph_<id>.json.tmp`, `venvs/` and `venvs.lock`
(D-02). There is no PID file and no parser log (D-02).

**Settings.** The settings table of SETUP.md holds exactly nine names (D-02).

| Variable | Decision |
|---|---|
| `STREAMRAG_STATE_DIR` | D-02 |
| `STREAMRAG_MAX_FILES` | D-02 |
| `STREAMRAG_IDLE_SECONDS` | D-47 |
| `STREAMRAG_DISABLE_DAEMON` | D-07 |
| `STREAMRAG_TOOL_TIMEOUT` | D-09 |
| `STREAMRAG_PYTHON` | D-03 |
| `STREAMRAG_HOME`, `STREAMRAG_SOURCE`, `STREAMRAG_REF` | D-04 |

A variable read only under `tests/`, `benchmarks/` or `.github/` is not a setting and stays out of the table
(D-02).

**The interpreter.** The launcher needs Python 3.10 or newer (existing value) at every launch, also when an
environment exists, because the environment is chosen by the launching interpreter (D-03). On an older interpreter
it prints that interpreter's path and "put Python 3.10 or newer first on PATH, or set STREAMRAG_PYTHON" and exits 1
(D-03).

**The fingerprint.** `sha256(lock bytes + Python major.minor + realpath(sys.base_prefix))` of the launching
interpreter (D-03). A changed lock, a changed Python minor version or a moved base interpreter gives a new
fingerprint (D-03).

**Building an environment.** A build runs under the file lock `<state>/venvs.lock`, in the temporary directory
`<state>/venvs/.build-<pid>/`, and is renamed into place (D-03). An existing environment is never cleared (D-03). A
build removes leftover `.build-*` directories while it holds the lock (D-03). The marker file `.ready`, written
last and only after every top-level package in the lock was imported, means "ready" (D-03). Readiness is one test:
the marker exists. The launcher starts no interpreter to check an environment (D-03).

**No ready environment.** One rule for every command: the launcher builds the environment in a detached child
process, waits for it, writes progress to stderr, and then runs the command (D-03). When the build fails it prints
the installer's output and one fix line and exits 1, and the command does not run (D-03). No command has a rule of
its own (D-03). On a first install the build happens in the first command `install.sh` runs, `stop --all` (D-03,
D-04).

**After the build.** The launcher replaces itself with the environment's interpreter, so every client runs inside
the environment (D-03). The daemon starter runs the daemon with the `sys.executable` of the client that starts it
(D-03, D-06). Old environments are removed by `streamrag stop --all` after every daemon has stopped: every
directory under `<state>/venvs/` except the one the command runs from, and the 3.0.0 folder `<state>/venv` with
`venv.lock` (D-03). `doctor` removes nothing (D-03).

**Base dependencies.** `mcp`, `rich`, `psutil`, `msgpack`, `tree-sitter`, and the grammars for TypeScript,
JavaScript, Rust, C, C++ and Java (D-03).

**Commands.**

| Command | Target behaviour |
|---|---|
| `tui`, `split`, no command | Today's behaviour; the bare command still opens `tui`. The project comes from `paths.resolve_project` (D-04, D-02) |
| `setup [agent]` | Add-or-replace: it removes an existing registration, then adds one. Codex and Antigravity: remove the `streamrag` server, add it with the absolute path of the clone's `bin/streamrag`. Claude Code: `claude plugin uninstall streamrag@streamrag`, `claude plugin marketplace remove streamrag`, `claude plugin marketplace add <clone>`, `claude plugin install streamrag@streamrag`. A failed remove is ignored; a failed add is an error. It verifies by listing each agent's servers and prints one line per agent. It exits 0 when at least one agent is on PATH and every agent on PATH is registered (D-04) |
| `stop` | Sends `shutdown` to the daemon of the resolved project and exits 0 when none runs (D-04) |
| `stop --all` | Finds daemons by the sockets `daemon_*.sock` in the state directory, whose ids `paths.daemon_ids()` returns. Sends `shutdown` with `ipc.request_id(id, "shutdown", {}, deadline)` (D-06) to each socket that accepts a connection and waits up to 10 s (design constant) for that daemon's instance lock, `daemon_<id>.lock`, or `daemon_<id>.pid.lock` for a 3.0.0 daemon. Holding every lock, it removes every `daemon_*` and `graph_*` file and every old environment, and exits 0. When a daemon keeps its lock it removes nothing, names the socket and exits 1 (D-04, D-03) |
| `uninstall` | Removes the registrations, does what `stop --all` does, deletes the state directory and the `~/.local/bin/streamrag` link, and prints what it left behind (D-04) |
| `reindex` | Sends `shutdown` to the resolved project's daemon, takes its instance lock, deletes its state file, releases the lock and starts the daemon. The graph is built from nothing and starts a new epoch (D-04, D-18). The command line deletes the state file only while it holds the lock and never reads it (D-39) |
| `status` | Reads `state` from ping and acts on each value; see the table below. It prints `parsers` from ping and, when it is not 0, `dropped_links` (D-05, D-34, D-37). It prints `totals.links` as "file links" and `symbol_links` as "links between symbols" (D-40). An error reply is printed as it is, and `too_broad` and `skipped_by_cap` are header warnings (D-06) |
| `status --json` | Returns at once with `{schema: 1, state, reasons, indexed, total, summary}`. `schema: 1` sits on this envelope and nowhere else; the summary object has no `schema` field (D-05, D-40) |
| `doctor`, `doctor --json` | Two forms and no other flag. `doctor` prints one line per check and one fix per failing line. `doctor --json` prints one JSON array of objects `{name, ok, required, detail, fix}`. Exit 1 when a required check fails, else 0 (D-05) |
| `mcp` | Starts the proxy. The proxy lists 15 tools from one table, starts the daemon once in a background thread with a 15 s deadline (existing value of `START_WAIT_SECONDS`), and forwards one call at a time (D-07, D-11, D-12, D-44) |

**`status` per state (D-05).**

| State | `status` prints | `summary` in `status --json` |
|---|---|---|
| no daemon | It starts one. "not running" with the log tail appears only when the start fails | no output; exit 1 |
| `loading` | `loading saved index`, polled once per second | null |
| `indexing` | `indexing n of m` from ping's `indexed` and `total`, polled once per second | null |
| `ready` | the summary | the summary |
| `degraded` | one header line per reason, then the summary of what the graph holds | the summary |

Polling has no failure deadline, and Ctrl-C exits (D-05). The reasons are `index_failed`, `listing_failed` and
`save_failing` (D-20). A parser that is switched off does not change `state`; it shows as
`parsers.typescript = fallback(<reason>)` (D-20, D-37).

**`doctor` checks (D-05).**

| Check | Runs in | Required |
|---|---|---|
| Python is 3.10 or newer | launcher | yes |
| The platform is macOS, Linux or WSL | launcher | yes |
| The state directory is writable | launcher | yes |
| The environment for the current fingerprint is ready, or builds now | launcher | yes |
| At least one agent is on PATH, and each agent on PATH lists the server | `streamrag.cli` | yes |
| The hook script named in `hooks/hooks.json` exists and exits 0 on an empty payload | `streamrag.cli` | yes |
| The daemon starts, and its version and protocol equal the code | `streamrag.cli` | yes |
| Each tree-sitter grammar parses one fixture | `streamrag.cli` | yes |
| Node 18 or newer (existing value) is on PATH and the TypeScript parser answers `hello`; the line shows `parsers` from ping | `streamrag.cli` | no |

The four launcher checks run in `scripts/launch.py` before any environment exists, for every command (D-05). A
failure there ends the run with exit 1; when the command is `doctor` the launcher prints the failed check as a
`doctor` line, or as the JSON array for `--json` (D-05). Inside the environment `doctor` reports the four as
passed, with the fingerprint and the environment's path (D-05). The hook line exists only when `hooks/hooks.json`
holds a `PostToolUse` entry and `claude` is on PATH (D-05, D-23). An agent that is not on PATH is a skipped line
(D-05). `doctor` has no "MCP library" line, because the ready marker proves the import (D-45). `doctor` does not
compare the lock with `pyproject.toml`; the test of D-03 holds the two equal (D-05).

**Versions.** Every request carries `cmd`, `protocol: 1` and the sender's `version` (D-06). The command line calls
`ipc.ensure_daemon` with a 15 s deadline (existing value of `START_WAIT_SECONDS`) (D-06). `ipc.ensure_daemon`
applies one rule for every client. Equal versions: use the daemon. Client newer: send `shutdown`, wait for the
instance lock, start its own daemon once, and return `version_mismatch` when the versions still differ. Client
older with equal protocol: use the daemon; the reply carries a `version_skew` notice. Client older with a different
protocol: return `version_mismatch` with "update StreamRAG" and send no shutdown. A ping reply with no `version`
field comes from a 3.0.0 daemon (D-06).

**Install, update and release.** `install.sh` uses `STREAMRAG_REF` when set, a tag or a branch (D-04). Otherwise it
takes the first line of `git ls-remote --tags --refs --sort=-v:refname "$source" 'v[0-9]*'` whose tag name holds
no hyphen, and exits non-zero with "no release found" when there is none (D-04). A new install runs
`git clone --depth 1 --branch "$ref" "$source" "$home"` (D-04). An existing clone is moved with
`git -C "$home" fetch --depth 1 origin "$ref"` and `git -C "$home" checkout --detach FETCH_HEAD`; `git pull` is
removed (D-04). Running `install.sh` again is the update (D-04). The release process creates the first `v3.x.y`
tag (D-04).

**Copies of the code.** Claude Code runs the plugin from the directory it passes as `CLAUDE_PLUGIN_ROOT`. Every
copy starts through its own `bin/streamrag`, all copies share the state directory and, with equal locks, the
environment, and the version rule of D-06 decides which code the daemon runs (D-04).

**Payload and platforms.** The plugin payload stays the whole repository, `source: "./"` (D-05). Supported
platforms are macOS, Linux and WSL; `launch.py` exits with one clear message elsewhere (D-05).

**Prompts and manifests.** One positioning everywhere: StreamRAG is a live map for questions about the whole
project, and grep is right for finding one name (D-13). "instead of grep", "Use instead of Grep", "replace grep",
"RECOMMENDED" and "answered in milliseconds" are removed from `mcp_server.py`, the tool modules, `plugin.json`,
`marketplace.json` and `SKILL.md` (D-13). The tool table in `SKILL.md` is written by
`python scripts/write_skill_table.py`; `streamrag doctor` gains no flag for it (D-13). Skill and agent names become
kebab-case, and the version string in `SKILL.md` is removed (D-13).

**The hook does not use the launcher.** Claude Code runs the edit hook as
`python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/on_file_change.py"` on the system interpreter (D-01, D-23). It is
not an entry point: it takes no command, starts no daemon and imports only `streamrag.paths` and `streamrag.ipc`,
so it needs no environment (D-01). The daemon it talks to is the one the proxy started at session start (D-44).
The hook is registered only when the ship gate of D-23 passed; a failed gate deletes the hook and `notify_change`
(D-23).

**Deleted.**

| What | Decision |
|---|---|
| `mcp_server.main`, its `__main__` block, `[project.scripts]` | D-01 |
| The `:-.` default and the `scripts/launch.py` call in `.mcp.json` | D-01 |
| `--clear` in `scripts/launch.py`, the single `venv` folder, the import check in `environment_ready`, `_daemon_python` and its fixed path | D-03 |
| The `embeddings` extra | D-03 |
| `\|\| true` and `git pull` in `install.sh`; the two `/plugin` lines in `README.md` | D-04 |
| `daemon_client.py` | D-06 |
| The "MCP library" line of `doctor` and its import of `streamrag.mcp_server`; `_load_mcp_class` | D-45 |
| `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py`; `STREAMRAG_NO_COLOR` | D-12 |
| `STREAMRAG_PROACTIVE`, `STREAMRAG_CONTEXT_BUDGET` | D-22 |
| The Java and Rust-binary lines of `doctor`; the jar assertion at `tests/test_cli.py:74` | D-37 |
| The Sculta line of `doctor`; `STREAMRAG_SCULTA` and its row in `SETUP.md` | D-40 |

**Tests this module gains.** Launch-path tests cover `launch.main`, the environment build, the symlink resolution
of `bin/streamrag` and `install.sh` in a temporary home (D-42). CI runs Linux on Python 3.10 and 3.14 and one macOS
job on Python 3.14 (D-42). The settings table is checked by a test in both directions (D-02, D-43).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| launch-cli-A1 | Which entry point is real | `bin/streamrag` is the only entry point; `.mcp.json` calls it; the pip script and `python -m streamrag.mcp_server` are deleted | D-01 |
| launch-cli-A2 | What "the project" is with no path | The start is `CLAUDE_PROJECT_DIR`, else the working directory, through `realpath`; the project is the nearest ancestor that contains `.git`, else the start. The walk-up applies to an explicit path too | D-02 |
| launch-cli-A3 | Role of `.mcp.json` | A plugin file only, with the command `${CLAUDE_PLUGIN_ROOT}/bin/streamrag` and no `:-.` default | D-01 |
| launch-cli-A4 | Owner of the dependency list | `pyproject.toml` is the source, and the launcher installs a committed, hashed `requirements.lock` generated from it; `mcp` is `>=1.2,<2` | D-03, D-45 |
| launch-cli-A5 | One environment or one per fingerprint | One per fingerprint, in `<state>/venvs/<fingerprint>/`, never cleared in place; `stop --all` removes old ones | D-03 |
| launch-cli-A6 | Code and daemon versions differ | Only a newer client restarts the daemon, once; an older client with an equal protocol uses it with a `version_skew` notice; a different protocol is `version_mismatch` | D-06 |
| launch-cli-A7 | Install, update, removal | `install.sh` is the one install route. It installs the newest `v*` tag without a hyphen and fails on error; running it again is the update; `streamrag uninstall` removes everything it created | D-04 |
| launch-cli-A8 | Where state lives, who owns the path | `~/.claude/streamrag` with the override `STREAMRAG_STATE_DIR`, owned by `streamrag/paths.py` | D-02 |
| launch-cli-A9 | Status and doctor while indexing; payload; platforms | `status` prints `loading saved index` or `indexing n of m` with no failure deadline, and the summary while `degraded`; `doctor` has two forms; the payload stays the whole repository; macOS, Linux and WSL are supported | D-05 |
| launch-cli-A10 | What prompts and manifests say | One positioning: a live map for whole-project questions, with nothing live in the text and the "instead of grep" claims removed; the skill table is written by `python scripts/write_skill_table.py` | D-13 |

## How to check

Each item comes from the "Done when" of the decision named.

- A test parses `.mcp.json`, asserts it contains no `:-`, and asserts the command exists under the repository root
  and is executable (D-01).
- `grep -n "__main__\|def main" streamrag/mcp_server.py` and `grep -n "project.scripts" pyproject.toml` print
  nothing (D-01).
- The end-to-end test starts `bin/streamrag mcp` from a subfolder and lists 15 tools (D-01).
- A test builds `repo/` with a `.git` folder, `repo/sub` and a symbolic link `link -> repo`, and gets one id from
  `resolve_project()` in `repo`, the same in `repo/sub`, `resolve_project(explicit="link")`,
  `resolve_project(explicit="repo/sub")`, and `resolve_project()` with `CLAUDE_PROJECT_DIR=link` and with
  `CLAUDE_PROJECT_DIR=repo/sub` (D-02).
- `grep -rn "hexdigest()\[:12\]" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py`
  (D-02).
- `grep -rn "\.claude/streamrag" streamrag hooks scripts --include="*.py"` matches only `streamrag/paths.py` and
  the one guarded literal in `scripts/launch.py` (D-02).
- A test collects `STREAMRAG_[A-Z_]+` from `streamrag`, `hooks`, `scripts`, `bin` and `install.sh` and asserts the
  set equals the names in SETUP.md's settings table, in both directions (D-02, D-43).
- A test regenerates the lock from `pyproject.toml` and fails on a difference (D-03).
- A test runs the build with two lock files in a temporary home and finds two directories, the first unchanged byte
  for byte (D-03).
- A test kills a build midway and asserts no directory without the marker is executed (D-03).
- `grep -n -- "--clear" scripts/launch.py` prints nothing (D-03).
- A test gives `launch.main` a temporary home with a marked environment and a `subprocess.run` that raises, and
  reaches the exec (D-03).
- A test runs `launch.main` for `status`, `stop --all` and `doctor` in a temporary home with no environment and a
  stub installer, and finds one build before each command (D-03).
- A test with a reported version of 3.9 and a marked environment gets exit 1 and the message that names
  `STREAMRAG_PYTHON` (D-03).
- `grep -rn "_daemon_python\|venv/bin/python" streamrag --include="*.py"` prints nothing (D-03).
- `grep -c "STREAMRAG_PYTHON" bin/streamrag SETUP.md` prints a count of at least 1 for each file (D-03).
- CI runs `install.sh` in a temporary home with fake `claude`, `codex` and `agy` on PATH and gets exit 0 and three
  registrations; with a failing installer it gets a non-zero exit (D-04).
- Running `setup` twice gives identical listings (D-04).
- After `streamrag uninstall` the temporary home holds no socket, link or state directory (D-04).
- A test points `STREAMRAG_SOURCE` at a local repository with the tags `v3.0.1`, `v3.0.10` and `v3.1.0-rc1` and
  `STREAMRAG_HOME` at a `--depth 1` clone of its branch head, runs `install.sh`, and finds
  `git -C "$STREAMRAG_HOME" rev-parse HEAD` equal to the commit of `v3.0.10` (D-04).
- `grep -n "git.*pull\||| true" install.sh` and `grep -n "plugin marketplace add Krrish2004" README.md` print
  nothing (D-04).
- A test in a temporary home with a dead `daemon_aaaaaaaaaaaa.sock`, a `graph_aaaaaaaaaaaa.json`, one fake daemon
  and two environment directories runs `stop --all`: the fake daemon receives one `shutdown`, no `daemon_*` or
  `graph_*` file is left, and `venvs/` holds one directory. With a fake daemon that keeps its lock the exit code is
  1 and every file is still there (D-04).
- A test asserts `cli.main([])` runs the `tui` command (D-04).
- With a fake daemon in state `indexing` (3 of 10), `status` prints `indexing 3 of 10`, and `status --json` returns
  within 1 s with `schema == 1`, `state == "indexing"` and a null summary (D-05).
- With a fake daemon in state `loading`, `status` prints `loading saved index` and `status --json` has a null
  summary (D-05).
- With a fake daemon in state `degraded` and reason `index_failed`, `status` prints a header line that contains
  `index_failed` and then the summary, and `status --json` has `state == "degraded"`,
  `reasons == ["index_failed"]` and a summary object with no `schema` key (D-05).
- The not-running message appears only when the start fails (D-05).
- `HOME=$(mktemp -d) bin/streamrag doctor --json` in CI parses as one JSON array whose items each have the keys
  `name`, `ok`, `required`, `detail` and `fix` (D-05).
- With a stub installer that fails, `doctor --json` prints an array whose environment item has `ok == false` and
  exits 1 (D-05).
- With no `node` on PATH, `doctor` exits 0 and the Node item has `required == false` and `ok == false` (D-05).
- With a `hooks.json` that has no `PostToolUse` entry, the `doctor` output has no hook item (D-05).
- A fake daemon whose ping has an older version receives exactly one `shutdown` and the starter runs once; a fake
  daemon whose ping has no `version` field gets the same; a fake daemon with a newer version and `protocol: 2`
  gives `version_mismatch` and receives no `shutdown` (D-06).
- `grep -rn "socket\." streamrag/mcp_server.py streamrag/tui streamrag/cli.py` and
  `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests` print nothing (D-06).
- `ls scripts/query_graph.py scripts/init_graph.py scripts/dump_graph.py` fails for every path, and
  `grep -rn "ask_graph\|query_graph\|execute_query\|tool_search\|native_code_search" streamrag hooks scripts commands skills agents`
  prints nothing (D-12).
- `grep -rniE "instead of grep|replace grep|RECOMMENDED|answered in milliseconds" streamrag skills commands agents .claude-plugin`
  prints nothing (D-13).
- `python scripts/write_skill_table.py && git diff --exit-code skills/streamrag-context/SKILL.md` exits 0, and a
  test asserts the tool names in `SKILL.md` equal the table keys (D-13).
- `grep -rn "write-docs" streamrag bin scripts` prints nothing (D-13).
- `grep -n "parser.jar" tests/test_cli.py` prints nothing, and with `node` removed from PATH `status --json`
  returns a summary and `parsers.typescript` is `fallback(node_missing)` (D-37).
- `grep -rni sculta streamrag README.md SETUP.md` prints nothing (D-40).
- `status --json` has `schema == 1`, and its summary has no `schema` key and has `totals` (D-40).
- The launch-path tests exist and pass: `launch.main`, the environment build, the symlink resolution of
  `bin/streamrag`, and `install.sh` in a temporary home (D-42).
- The CI run on `main` shows a macOS job (D-42).
- `grep -n "basicConfig" streamrag/mcp_server.py` prints nothing (D-44).
- `grep -n '"mcp' pyproject.toml` shows `mcp>=1.2,<2`, and `grep -n "mcp_server" streamrag/cli.py` shows one line,
  the import inside `cmd_mcp` (D-45).
- A test starts a daemon in a temporary home with umask 022 and finds mode 0700 on the state directory and 0600 on
  the log (D-47).
