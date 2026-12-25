# launch-cli: Install, launcher and command line (notes)

Repo: <repo>, branch docs/architecture, v3.0.0. Read only; nothing was run except
read-only greps and a tool-name count. No daemon started, ~/.claude untouched.

## 1. How it works today

### Three ways in, one launcher
- install.sh:4-6 picks home (`STREAMRAG_HOME`, default ~/.local/share/streamrag), source (`STREAMRAG_SOURCE`), bin ~/.local/bin.
- install.sh:8-12 requires git, python3, Python >= 3.10.
- install.sh:14-20 `git pull --ff-only` if a clone exists, else `git clone --depth 1` of the default branch (no tag, no checksum).
- install.sh:21-22 symlinks ~/.local/bin/streamrag -> $home/bin/streamrag.
- install.sh:23 runs `streamrag setup || true` (every failure swallowed). install.sh:24 PATH hint.
- bin/streamrag:3-4 resolves its own symlink (readlink -f, python3 fallback) and execs `python3 scripts/launch.py "$@"`.
- .mcp.json:4-8 Claude Code starts `python3 ${CLAUDE_PLUGIN_ROOT:-.}/scripts/launch.py mcp` (not bin/streamrag).
- pyproject.toml:26-27 a third entry: console script `streamrag = streamrag.cli:main` (skips the launcher).
- streamrag/mcp_server.py:306-330 a fourth: `python -m streamrag.mcp_server --project-path`; no caller outside
  docs/plans (grep), duplicates cli.cmd_mcp with a different argument convention and no CLAUDE_PROJECT_DIR.

### scripts/launch.py (stdlib only, 115 lines)
- :19-22 ROOT = repo copy it lives in; STATE=~/.claude/streamrag; VENV=STATE/venv; VENV_PYTHON=venv/bin/python.
- :23-31 REQUIREMENTS: mcp>=1.2,<3; rich>=13; psutil>=5.9; msgpack>=1.0; tree-sitter, -typescript, -rust. Ranges, no lock.
- :40-41 fingerprint = sha256 of the requirement strings only (not Python version, not resolved versions, not ROOT).
- :44-53 environment_ready: venv/.requirements equals fingerprint AND `venv/bin/python -c "import msgpack, rich"`
  exits 0. One extra interpreter start on every launch. Does not import mcp, psutil or tree_sitter.
- :60-78 build_environment: flock on venv.lock, re-check, `uv venv --clear` + `uv pip install` if uv is on PATH,
  else `python -m venv --clear` + pip. Writes .requirements last (so an interrupted build is retried).
- :81-88 install(): runs itself with --install-dependencies in a new session so a killed launcher does not kill the build.
- :91-111 main: Python >= 3.10 check (of the launching interpreter, even if the venv is fine); build if not ready;
  PYTHONPATH = ROOT + inherited entries without "$"; os.execve venv python -m streamrag.cli args.
- All output on stderr (:36-37, :57) because stdout is the MCP channel (:9).

### streamrag/cli.py (167 lines)
- :15-17 ROOT, LAUNCHER=ROOT/bin/streamrag, INDEX_WAIT_SECONDS=120.
- :20-22 _project: named path or cwd.
- :25-29 mcp: project = positional path, else $CLAUDE_PROJECT_DIR, else cwd; create_mcp_app(...).run(stdio).
- :32-35 tui; :38-47 split (tmux split-window -h -d -l 45%, else prints the command and returns 1).
- :50-60 _dashboard_data: ensure_daemon, then poll {"cmd":"dashboard"} every 0.1 s (20 s request timeout) until the
  reply has "summary", up to 120 s.
- :63-85 status (text or --json of data["summary"]). :68 any failure says "The StreamRAG daemon did not start".
- :88-111 setup: claude -> `claude plugin marketplace add ROOT` + `claude plugin install streamrag@streamrag`;
  codex -> `codex mcp add streamrag -- LAUNCHER mcp`; antigravity -> `agy mcp add streamrag -- LAUNCHER mcp`.
  Skips agents not on PATH; exit 0 if at least one succeeded.
- :114-142 doctor: Python, MCP library (imports private mcp_server._load_mcp_class), Index (same 120 s wait),
  node, java, parsers/rust/target/release/streamrag-parser (labelled "C/C++"), Sculta. Only MCP + Index are required.
- :145-163 main: six subcommands; no command means tui.

### Claude Code plugin surface
- .claude-plugin/marketplace.json:13 source "./": the whole repository is the plugin. Tracked files: 433, 34 MB
  (paper 19 MB, parsers 5.3 MB, assets 4.2 MB, docs 1.7 MB, tests 1.2 MB, streamrag 1.1 MB) (git ls-files | du).
- .claude-plugin/plugin.json:1-17 name/version/description only; relies on default discovery of .mcp.json,
  hooks/hooks.json, commands/, agents/, skills/.
- commands/streamrag.md:9 `bin/streamrag status ${CLAUDE_PROJECT_DIR:-.}`; :12 doctor on failure.
- commands/streamrag-dashboard.md:9 `bin/streamrag split ...`. commands/streamrag-ask.md:6-7 and
  streamrag-context.md:6-7 are prompts that tell the agent to use the MCP tools.
- skills/streamrag-context/SKILL.md:1-31 tool table + habits; version 3.0.0 at :4.
- agents/graph-analyzer.md:1-28 sub-agent prompt naming get_architecture, find_cycles, find_dead_code, get_callers, get_file_rdeps.
- hooks/hooks.json:10,21 run `python3 .../hooks/scripts/*.py` with the system interpreter, not the launcher or venv;
  hooks/scripts/on_file_change.py:13-24 only adds CLAUDE_PLUGIN_ROOT to sys.path.

### Callers into this module
- .github/workflows/correctness.yml:28 `HOME=$(mktemp -d) bin/streamrag doctor` (only end-to-end launcher test).
- streamrag/daemon_client.py:53-56 hardcodes ~/.claude/streamrag/venv/bin/python (second owner of the venv path);
  :66-68 runs the daemon from the client's own copy, "CLAUDE_PLUGIN_ROOT is not trusted" (:64-65).
- streamrag/daemon.py:26-34 does trust CLAUDE_PLUGIN_ROOT and inserts it and its parent in sys.path.
- tests/test_cli.py:18-74; tests/test_launch_regressions.py:96-115.
- README.md:24-44, 154-164; SETUP.md:1-34; CLAUDE.md layout table.

## 2. Contracts others rely on
1. `launch.py <args>` == `streamrag.cli <args>` in the managed venv with ROOT first on PYTHONPATH (launch.py:107-110).
2. stdout of `mcp` carries only MCP (launch.py:9, :57).
3. Venv at ~/.claude/streamrag/venv/bin/python (launch.py:21-22, daemon_client.py:55).
4. Venv contains REQUIREMENTS (launch.py:23-31): mcp, rich, psutil, msgpack, tree-sitter x3. Not embeddings.
5. `streamrag mcp [path]`; project = path | CLAUDE_PROJECT_DIR | cwd (cli.py:28). The absolute path string is the
   daemon identity (daemon.py:191 `_project_hash`, mcp_server.py:56-58).
6. `status --json` prints the daemon's dashboard "summary" object verbatim (cli.py:70-71); keys used by text mode:
   project, counts{files,symbols,links}, languages, files[path,dependents], hubs[name,callers,file,line], cycles (cli.py:73-84).
7. Daemon command {"cmd":"dashboard"} returns "summary" only when not indexing (daemon.py:749-759).
8. Exit codes: status 1 if no data; setup 1 if nothing registered; doctor 1 if a required check fails; split 1 outside tmux.
9. Version equal in streamrag/__init__.py:3, pyproject.toml:7, plugin.json:3, marketplace.json:12 (tests/test_cli.py:58-66).
10. Executable bits on bin/streamrag, install.sh, scripts/launch.py; parsers/typescript/dist/server.js and
    parsers/java/target/parser.jar present (tests/test_cli.py:69-74; git modes 100755).
11. Hooks need `streamrag` to import with the system python3 and no third-party packages
    (hooks.json:10; tests/test_launch_regressions.py:39-43).
12. Agent names in setup: claude, codex, antigravity (binary agy) (cli.py:91-94, :155).

## 3. Problems (evidence)
P1 .mcp.json:6 fallback "." is relative to the agent's cwd; from a subfolder launch.py is not found. No test reads
   .mcp.json beyond JSON validity (correctness.yml:39-40). Observed in this very session: the harness reported the
   `streamrag` MCP server as "CONNECTION_CLOSED"; cause not investigated (starting it is outside the rules).
P2 Project identity = cwd. Codex/agy are registered with no path (cli.py:93-94) and cmd_mcp falls back to cwd (cli.py:28);
   the hash is of the absolute path (daemon.py:191). An agent started in repo/sub gets a different daemon and index from
   one started in repo/. Nothing resolves a project root (no git toplevel lookup in cli.py). Commands use cwd and ignore
   CLAUDE_PROJECT_DIR (test_launch_regressions.py:96-99) while mcp honours it: two rules.
P3 Dependencies declared twice and they disagree: launch.py:23-31 (7 packages incl. msgpack, tree-sitter) vs
   pyproject.toml:24 (rich, psutil, mcp) + extras :34-35. No test compares them.
P4 The pip path is broken by construction: pyproject.toml:46-48 packages only streamrag*; cli.py:15-16 computes
   ROOT/LAUNCHER from the package's parent, so after a wheel install LAUNCHER = site-packages/bin/streamrag (absent),
   setup registers it with Codex/agy (cli.py:93-94) and adds site-packages as a Claude marketplace (cli.py:91);
   parsers/ (manager.py:27-29 relative paths) and hooks/ are not shipped. Classifier says Production/Stable (pyproject.toml:14).
P5 status/doctor misreport a slow index as a dead daemon: summary is withheld while indexing (daemon.py:753), the
   wait is 120 s (cli.py:17, :54-60), then cli.py:68 "daemon did not start" / cli.py:132 "daemon did not answer".
   The loop also never exits early if the daemon died, and shows no progress though ping has indexed/total (daemon.py:718-719).
P6 No version handshake and no stop/restart command. ping carries no version (daemon.py:711-722); "shutdown" exists
   (daemon.py:1738) but cli.py has no caller. After `install.sh` updates the clone, a running daemon keeps old code until
   it has been idle an hour (daemon.py:75). Two code copies can serve one project (plugin copy for Claude, clone for
   Codex: cli.py:91-94); whichever client starts the daemon decides the code (daemon_client.py:66).
P7 One venv shared by every copy, rebuilt with --clear (launch.py:70, :73) whenever a copy's fingerprint differs
   (launch.py:47). Daemons run from that venv (daemon_client.py:55), so a rebuild pulls packages from under running
   daemons, and two copies with different REQUIREMENTS rebuild it on every alternate start.
P8 environment_ready checks only msgpack and rich (launch.py:50); a venv missing mcp/psutil/tree_sitter with a matching
   fingerprint is accepted. Fingerprint omits the Python version; the comment at :49 covers only the total-loss case.
P9 Unpinned installs at first run (launch.py:23-31: `rich>=13`, `psutil>=5.9`, `msgpack>=1.0` have no upper bound),
   no lock file (.gitignore:42 ignores uv.lock), no hashes. Two machines get different environments; a bad release of
   a dependency breaks every new install with no code change.
P10 First start of a /plugin install builds the venv inside MCP startup ("usually under a minute", launch.py:67). The
   detached build (launch.py:81-88) exists because agents give up waiting; the first session therefore has no tools
   and nothing tells the user except stderr. README.md:39 says "Restart the agent".
P11 install.sh:23 `|| true` hides venv-build and registration failures; exit code is always 0.
P12 install.sh:19 installs the default branch head, not a release; updates are `git pull` of main (install.sh:16).
    No uninstall command: README.md:163-164 lists manual steps and leaves ~/.local/bin/streamrag (install.sh:22)
    dangling and running daemons/parsers alive.
P13 setup has no update or verify step: cli.py:91-92 always runs `marketplace add` + `plugin install`; nothing
    refreshes an already-installed plugin, and nothing checks the result (cli.py:103-109 trusts exit codes). Tests
    mock subprocess (tests/test_cli.py:32-49); no test runs a real agent CLI, so the `agy`/`codex` syntax is unverified.
P14 doctor gaps: labels the Rust binary "C/C++" though it also parses Rust (cli.py:137-139 vs CLAUDE.md daemon table);
    does not check Node/Java versions it recommends (cli.py:133-136), venv health, agent registration, hooks, stale
    daemon, or cargo/libclang; imports a private function (cli.py:126); always passes "Python" (cli.py:124).
P15 Plugin payload is the whole repo, 34 MB incl. 19 MB paper/ and tests, benchmarks, docs/internal (marketplace.json:13).
    CLAUDE.md says "there is no second copy", but install.sh + setup yields a clone that Claude Code installs as a plugin
    from (cli.py:91) alongside the clone Codex runs.
P16 Guidance contradicts the measured positioning: SKILL.md:10 "Use its MCP tools instead of grepping for a name",
    plugin.json:4 / marketplace.json:11 "answered in milliseconds", mcp_server.py:291 "instead of grep"; the agent
    benchmark found 0/40 tool use and no gain over grep (task brief; README.md:103-110).
P17 Drift in the prompt files: SKILL.md omits session_changes (16 tools registered in streamrag/mcp_tools, 15 in the
    table); SKILL.md:4 carries a fifth version string no test checks (tests/test_cli.py:58-66); skill and agent `name`
    fields contain spaces (SKILL.md:2, graph-analyzer.md:2).
P18 Settings are undocumented or scattered: SETUP.md:19-24 lists 4 variables; code also reads STREAMRAG_HOME and
    STREAMRAG_SOURCE (install.sh:4-5), STREAMRAG_DISABLE_DAEMON (daemon_client.py:61), STREAMRAG_CONTEXT_BUDGET and
    STREAMRAG_PROACTIVE (daemon.py), STREAMRAG_NO_COLOR (formatting.py). "~/.claude/streamrag" is spelled out in
    launch.py:20, daemon.py:169, daemon_client.py:55, mcp_server.py:55,63, registry.py:100, manager.py:53, model.py:20.
    Codex/agy-only users get state under ~/.claude.
P19 Legacy CLI beside the real one: scripts/query_graph.py (37.5 KB), init_graph.py, dump_graph.py. Callers are the
    unregistered hooks (pre_explore_redirect.py:66-69, pre_user_prompt.py:104-107), classify.py:106-107 and old
    benchmarks; CHANGELOG.md:21 says agent guidance "pointed at a script that read an outdated graph".
P20 Untested: launch.main, build_environment, install(), the PYTHONPATH filter (launch.py:108-109), bin/streamrag
    symlink resolution, install.sh, cmd_mcp, cmd_doctor, cmd_tui dispatch, .mcp.json content. Only environment_ready
    (test_launch_regressions.py:102-115) and the CI doctor run (correctness.yml:28, Linux only, Python 3.10/3.14).
P21 Two pytest configurations: pytest.ini:1-9 and pyproject.toml:38-44; pytest uses pytest.ini when present, so the
    pyproject block (asyncio_default_fixture_loop_scope, markers) is not what runs.
P22 launch.py:92-95 rejects an old launching interpreter even when the venv is healthy; bin/streamrag:4 and
    .mcp.json:4 take whatever `python3` is first on PATH.

## 4. Ambiguities (each needs a decision)
A1 Which entry point is real: bin/streamrag, `python3 launch.py`, pip console script, `python -m streamrag.mcp_server`.
A2 What is "the project": cwd, CLAUDE_PROJECT_DIR, explicit path, git toplevel.
A3 Who owns the dependency list: launch.py or pyproject.
A4 Is pip/PyPI a supported install.
A5 Where state lives: ~/.claude/streamrag vs neutral dir; who owns the path constant.
A6 What happens when code and running daemon differ in version.
A7 One venv for all copies vs one per copy/fingerprint.
A8 First-run dependency install: inside MCP start, at install time, or shipped lock.
A9 What install.sh installs (main vs tag) and how update/uninstall work.
A10 What the plugin ships (whole repo vs subset) and whether the Claude plugin and the clone are one copy.
A11 What status/doctor say while indexing.
A12 Whether setup is idempotent/updating, and whether it verifies.
A13 Fate of scripts/query_graph.py, init_graph.py, dump_graph.py.
A14 What the skill/commands/agent tell the model given the benchmark result.
A15 Do hooks run through the launcher.
A16 Is .mcp.json a plugin file, a contributor file, or both.
A17 Platform scope (fcntl, venv/bin/python: POSIX only; README.md:42 says macOS, Linux, WSL).
A18 doctor: which checks are required vs optional.

## 5. Upgrades
U1 Single entry: everything calls bin/streamrag; .mcp.json uses ${CLAUDE_PLUGIN_ROOT}/bin/streamrag with no fallback.
U2 resolve_project(): explicit > CLAUDE_PROJECT_DIR > git toplevel of cwd > cwd, one function used by mcp, commands, hooks.
U3 requirements.lock generated from pyproject; launcher fingerprints lock + python version; test that they agree.
U4 Versioned venv dirs (venv-<fingerprint>) with atomic swap; never --clear a venv in use.
U5 Version + code-root in ping; client restarts a daemon whose version differs; `streamrag stop|restart`.
U6 status/doctor show indexing progress; distinct messages for not started / indexing / died.
U7 `streamrag update` and `streamrag uninstall`; install.sh installs the latest tag and fails loudly.
U8 doctor --json with full checks (venv, registration per agent, hook, versions, daemon version).
U9 Plugin subset (exclude paper, assets, tests, benchmarks, docs) via a release branch or packaged dir.
U10 Rewrite skill/commands/agent around whole-project questions; generate tool table from the registry; test it.
U11 paths.py as the single owner of state paths + STREAMRAG_STATE_DIR; document all variables.
U12 Tests for launch.main, install.sh in a temp HOME, bin symlink, .mcp.json content; macOS CI job.
U13 Remove scripts/query_graph.py, init_graph.py, dump_graph.py with the unregistered hooks.
