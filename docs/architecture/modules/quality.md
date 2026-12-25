# Tests, benchmarks and CI

This module is everything that checks StreamRAG: the pytest suite in `tests/`, the benchmark scripts in
`benchmarks/`, and the two GitHub Actions workflows. Every other module depends on it to learn that a change broke
something. The README copies its accuracy and speed tables from the output of the benchmark scripts.

| Path | What |
|---|---|
| `tests/conftest.py` | Moves the home folder to a temporary one and switches daemons off before the suite starts |
| `tests/test_*.py`, `tests/test_mcp_tools/`, `tests/v2/` | Unit and integration tests |
| `tests/test_end_to_end.py` | Client, MCP server and daemon as real processes |
| `tests/performance/` | Timing and memory tests, marked `benchmark` |
| `pytest.ini`, `pyproject.toml` | Two pytest configurations |
| `benchmarks/accuracy/` | Compares call links with a type checker on ten pinned projects |
| `benchmarks/scale.py` | Times a real daemon on a copy of one project |
| `benchmarks/agent/` | Two result files of agent runs; no script |
| `benchmarks/benchmark_real.py`, `benchmarks/compare_with_without.py`, `benchmarks/generate_report.py`, `benchmarks/real_claude_benchmark.py`, `benchmarks/real_claude_benchmark.sh`, `benchmarks/analysis/`, `benchmarks/visualization/`, `benchmarks/test_suites/`, `benchmarks/BENCHMARK_REPORT.md` | Older benchmark code and its report |
| `.github/workflows/correctness.yml` | The pytest run on each push and pull request to `main` |
| `.github/workflows/benchmark.yml` | The timing tests on each push and pull request to `main` |

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../figures/m-quality-dark.webp">
  <img alt="Target design. Four steps: a person runs the accuracy, scale and agent benchmarks and commits three result files; every number in the README is checked against those files; pytest on every pull request holds the README equal to them. Numbers copied by hand are removed, and each row of the Contract tests table names its test." src="../figures/m-quality-light.webp">
</picture>

## Today

Terms used here. A **marker** is a pytest label on a test; a run selects or leaves out tests by marker. A **skip** is a
test that pytest does not run and reports as not failed. The **reference** is the list of calls that an independent
tool (jedi for Python, the TypeScript type checker for TypeScript) finds in a project. **Precision** is the share of
StreamRAG's call links that the reference also has; **recall** is the share of the reference's calls that StreamRAG
found; **F1** combines the two.

### The suite starts

1. `tests/conftest.py` runs before `streamrag` is imported. It creates a temporary folder, sets `HOME` to it, sets
   `STREAMRAG_DISABLE_DAEMON=1` and removes `CLAUDE_PROJECT_DIR` (`tests/conftest.py:9-12`).
2. When the developer's real `~/.claude/streamrag/models` exists, it links that folder into the temporary home
   (`tests/conftest.py:8,13-15`).
3. It offers six fixtures. `real_daemon` removes `STREAMRAG_DISABLE_DAEMON` for one test
   (`tests/conftest.py:24-69`).
4. pytest reads `pytest.ini`, which declares the markers `benchmark`, `integration`, `e2e` and `slow` and adds
   `-m "not benchmark"` to every run (`pytest.ini:1-9`). `pyproject.toml` holds a second configuration with an asyncio
   setting and three markers (`pyproject.toml:38-44`). pytest uses `pytest.ini` when both exist, so the second one has
   no effect. A collect-only run made for this page printed
   `configfile: pytest.ini (WARNING: ignoring pytest config in pyproject.toml!)`.

`git ls-files` lists 112 Python files under `tests/`. A grep for lines that begin, after indentation, with
`def test_` or `async def test_` finds 1,811 definitions in them. The suite was not run for this page, so no pass
count is given.

### What the tests cover

- **Real processes.** `tests/test_end_to_end.py` starts `python -m streamrag.mcp_server` through an MCP client on a
  project of 250 files (`tests/test_end_to_end.py:22-55`). It checks a complete first answer and a live edit
  (`:58-74`), recovery after the daemon is killed, with a fixed wait of 10 s (`:77-87`), and three restarts in a row
  (`:90-102`). The file is marked `integration` (`:18`), and no configuration leaves that marker out, so the default run
  starts real daemons inside the temporary home.
- **The shipped TypeScript parser.** `tests/test_js_modules.py:19-35` starts `parsers/typescript/dist/server.js` on a
  socket under the temporary home. The file is skipped when Node is missing (`tests/test_js_modules.py:16`).
- **Regressions.** `tests/test_launch_regressions.py:29-115` holds nine test functions for faults fixed in 3.0;
  the last one runs twice with different parameters (`:102`).
  `tests/test_graph_accuracy.py:163` applies random edits and compares the graph with a fresh index.
- **Release consistency.** `tests/test_cli.py:58-66` checks that the version is equal in `streamrag/__init__.py`, both
  plugin files and `pyproject.toml`. `tests/test_cli.py:69-74` checks that the shipped files exist.
- **A mocked proxy.** `tests/test_live_mcp_integration.py:25-32,43-53` replaces `ensure_daemon` and `_query_daemon`
  with mocks. No process is started, although the file name says "live".
- **Code that nothing reaches.** Tests exist for hooks that are not registered (`tests/test_hooks.py:115,357`), the
  injection gate (`tests/test_injection_gate.py:8`), sessions that no client starts
  (`tests/v2/test_versioned_graph.py:4`, `tests/test_daemon_sessions.py:45-47`), the unfinished bridge split
  (`tests/test_bridge_node_finder.py:5`) and
  embeddings (`tests/test_embedding_model.py:6`). The session manager is reached only by the commands
  `start_session` and `complete_session` (`streamrag/daemon.py:1493-1511`). The one sender of `start_session` is a
  client helper (`streamrag/daemon_client.py:154-156`), and a grep for both names in `hooks`, `scripts`,
  `streamrag/cli.py`, `streamrag/mcp_server.py`, `streamrag/mcp_tools` and `streamrag/tui` finds no caller. The tool
  `session_changes` sends `get_session_changes` (`streamrag/mcp_tools/tracking.py:32`), whose handler returns a plain
  list and does not touch the session manager (`streamrag/daemon.py:1456-1458`).

### What is skipped

| Condition | Files skipped | Evidence |
|---|---|---|
| `fastembed` is not installed | Four embedding test files | `tests/test_embedding_model.py:6`, `tests/test_embedding_cluster.py:6`, `tests/test_embedding_index.py:9`, `tests/test_embedding_integration.py:9` |
| tree-sitter is not installed | React and Rust tree-sitter tests | `tests/test_react_ast_extractor.py:14`, `tests/test_react_ast_accuracy.py:18`, `tests/test_rust_extractor.py:341` |
| The Rust binary is not built | Rust, C and C++ native tests | `tests/test_rust_native.py:18-24`, `tests/test_c_native.py:25`, `tests/test_cpp_native.py:25` |
| The jar or `$JAVA_HOME/bin/java` is missing | Java native tests | `tests/test_java_native.py:18-26` |
| The TypeScript bundle is missing | TypeScript native tests | `tests/test_typescript_native.py:18-24` |

The default `JAVA_HOME` in the Java test is a macOS Homebrew path (`tests/test_java_native.py:22`).

### Timing tests

`tests/performance/conftest.py:6-27` defines its own `benchmark` fixture, a timer with one assertion.
`tests/performance/test_benchmarks.py` is marked `benchmark` (`:20`) and asserts fixed limits: 100 files in under 3 s
(`:44`), 1,000 files in under 30 s (`:67`), one update in under 0.1 s (`:131`), a lookup in under 0.1 s (`:208`), and a
`tracemalloc` peak under 100 MB for 1,000 files (`:306`). Every test calls `bridge.process_change` in the test process
(`:42`); none starts a daemon. The generated files hold functions that call nothing
(`tests/performance/fixtures.py:8-24`).

Three more timing assertions run in the default suite: under 10 ms (`tests/test_bridge.py:121`), under 500 ms
(`tests/test_integration.py:90`) and under 50 ms (`tests/test_similarity.py:199`).

### Benchmarks

**Accuracy.** `benchmarks/accuracy/run.py` works in this order:

1. It lists ten projects: five Python packages pinned by version and five TypeScript repositories pinned by commit.
   Two are flagged `tuned`, which means they were looked at while the resolver was improved
   (`benchmarks/accuracy/run.py:34,37-51`).
2. `fetch` downloads a project into `benchmarks/accuracy/.cache/<name>` when that folder is absent (`:54-66`).
3. `truth` runs `truth_python.py` or `truth_typescript.js` and stores the reference as `<name>.json`, when that file
   is absent (`:69-76`).
4. `build` feeds the reference's files to a `DeltaGraphBridge` and calls `resolve_all_edges` (`:79-87`).
5. `score` computes precision, recall and F1 over the definitions the reference saw called (`:127-133`). A grep
   baseline is scored for Python only (`:146-148`).
6. `main` prints one row per project (`:162-164`). It writes no file, compares with no stored value and returns the
   same exit code whatever the scores are.

**Scale.** `benchmarks/scale.py` copies a project into a temporary home (`benchmarks/scale.py:27-31`), starts a real
daemon and prints four lines: the first index (`:46-47`), 30 repeats of `get_callers` (`:48-50`), ten rounds of edit
then `find_symbol` (`:51-59`), and a restart (`:60-62`). It measures no memory.

**Agent.** `benchmarks/agent/` holds two JSON files with 72 and 48 runs. Each file has the keys `model`, `seed` and
`runs`; the model is `sonnet`. The runs split evenly over three arms named `grep`, `tools` and `define`, 40 runs each.
They cover four projects: aiohttp (63 runs), werkzeug (30), typer (15) and jinja2 (12). These counts were read from
`benchmarks/agent/2026-12-25-frequent-names.json` and `benchmarks/agent/2026-12-25-random.json`. The script that wrote
them, `benchmarks/agent/run.py`, exists only on the branch `experiment/define-grep`, together with
`hooks/scripts/define_grep.py` (`git ls-tree -r experiment/define-grep`).

**Older code.** Under `benchmarks/`, the files `benchmark_real.py`, `compare_with_without.py`, `generate_report.py`,
`real_claude_benchmark.py` and `real_claude_benchmark.sh` and the tracked files of `analysis/` and `visualization/`
hold 4,749 lines by `wc -l`. `benchmarks/test_suites/incredible_voice.json` holds 131 more.
`benchmarks/BENCHMARK_REPORT.md:3-4` calls itself an anecdote made with an older version.

### CI

`.github/workflows/correctness.yml` runs on pushes and pull requests to `main` and on a manual start, on
`ubuntu-latest` with Python 3.10
and 3.14 and Node 20 (`.github/workflows/correctness.yml:3-24`). Its steps, in order:

1. Rebuild the TypeScript bundle and fail when `dist` differs from the tracked copy (`:25-26`).
2. Run `bin/streamrag doctor` with a new temporary home (`:27-28`).
3. Install `.[dev,ast,parsers]` (`:29-32`).
4. Compile every Python file and parse four JSON files (`:33-41`).
5. Run `tests/test_live_mcp_integration.py` (`:42-43`).
6. Run the whole suite without `benchmark` tests, which runs step 5's file a second time (`:44-45`).

`.github/workflows/benchmark.yml` runs `pytest tests/performance/ -m benchmark` on Python 3.11
(`.github/workflows/benchmark.yml:15,30-32`) and then prints a list of limits (`:34-42`). Neither workflow builds the
Rust binary, so the Rust, C and C++ native tests are skipped in CI. Neither workflow sets up Java. The Java test
skips unless `$JAVA_HOME/bin/java` exists (`tests/test_java_native.py:22-26`), so the Java native tests run only when
the runner image itself exports `JAVA_HOME`. No CI log was read for this page, so it does not state which case holds.

## Contracts

What other modules and documents rely on today.

| Contract | Relied on by | Evidence |
|---|---|---|
| `python -m pytest tests/ -q` is the documented check before a change | Contributors | `CLAUDE.md:22`, `README.md:170` |
| The suite never touches the real `~/.claude`, because `HOME` is moved first | Every test | `tests/conftest.py:9-10` |
| `STREAMRAG_DISABLE_DAEMON` makes the daemon starter return `False` | Every test that must not start a daemon | `streamrag/daemon_client.py:61-62`, `tests/test_launch_regressions.py:34` |
| `parsers/typescript/dist/server.js` equals a fresh build of its source | Users, who have no build step | `.github/workflows/correctness.yml:25-26` |
| The version is equal in four files | Release | `tests/test_cli.py:58-66` |
| `bin/streamrag`, `install.sh` and `scripts/launch.py` are executable; the TypeScript bundle and the Java jar exist | Install | `tests/test_cli.py:69-74` |
| `python benchmarks/accuracy/run.py` is run after a change to extraction or resolution | Contributors; the architecture guide links to it | `CLAUDE.md:23`; `docs/architecture/README.md`, "How names become links" |
| The reference format is `{"files": [...], "calls": [[file, name, caller file, caller], ...]}` | `run.py` | `benchmarks/accuracy/truth_python.py:4`, `benchmarks/accuracy/truth_typescript.js:3`, `benchmarks/accuracy/run.py:139` |
| `run.py` uses `DeltaGraphBridge.process_change`, `resolve_all_edges`, graph accessors and `ParserDaemonManager` | The accuracy benchmark | `benchmarks/accuracy/run.py:80-87,92-109,157-167` |
| `scale.py` uses `ensure_daemon` and `send_request`, the ping fields `indexing`, `total` and `edges`, the `result` field of `call_tool`, and `shutdown` | The scale benchmark | `benchmarks/scale.py:29,36-37,42-43,47,60` |
| Tests set the private field `bridge._bulk_loading` and call the private method `server._ensure_graph_loaded` | The suite; these names cannot change without changing tests | `tests/test_graph_accuracy.py:15-18`, `tests/test_live_mcp_integration.py:33` |

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| A change lowers accuracy | Nothing fails. `run.py` prints rows and CI does not run it (`benchmarks/accuracy/run.py:162-164`) | `python benchmarks/accuracy/run.py --check` exits 1 on an F1 drop of more than .01 or on any precision drop, per project, against the committed `benchmarks/results/accuracy.json` (D-41) |
| The TypeScript parser stops during an accuracy run | The start is checked once (`benchmarks/accuracy/run.py:159-160`). Nothing checks which parser answered a file | Each entry records the tiers that parsed its files. `--write` and `--check` exit 2 when a TypeScript project was parsed by any tier other than `native`, or when Node or jedi is missing. A project is never skipped (D-41, D-37) |
| `scale.py` is started with fewer than three arguments | `main(*sys.argv[1:4])` raises `TypeError` (`benchmarks/scale.py:26,69`) | With no arguments it runs its two pinned cases. `--project`, `--symbol` and `--file` go together; one without the others exits 2 with a usage line (D-41) |
| A native parser is not available in CI | Its tests are skipped and the run is reported as passed (`tests/test_rust_native.py:22-24`) | The Rust binary and the JVM parser are removed (D-37). The pytest option `--require-native` turns a skipped native-TypeScript or tree-sitter test into a failure, and CI passes it (D-42) |
| A timing test runs on a busy machine | It fails for a reason unrelated to the change (`tests/test_bridge.py:121`) | No test asserts a time except one loose limit: `tests/test_scale_smoke.py` (new) asserts state `ready` in under 60 s, a design constant, for 1,000 generated files that contain calls (D-41, D-42) |
| A number in the README differs from what the scripts produce | Nothing fails. The tables are copied by hand (`README.md:89-98`) | A test parses the README tables and compares each number with the three committed result files (D-41) |
| A row of the guide's "Limits and failures" table stops being true | Nothing fails. A grep for "breaking" and for `STREAMRAG_MAX_FILES` in `tests/` finds nothing | Each row has one named test in `tests/test_contracts.py` (new). The guide's "Contract tests" table (new) maps each row to its test, and a doc test asserts that each row of that table names a collected test (D-42, D-43) |
| A test writes under `~/.claude/streamrag/models` | The write lands in the developer's real folder through the link (`tests/conftest.py:13-15`) | The link is deleted with embeddings; tests never read the real home (D-42) |
| The reference cache is older than the pinned version or the truth script | The old data is reused, because only the name is checked (`benchmarks/accuracy/run.py:57,72`) | The cache is keyed by project name, pinned version and the hash of the truth script (D-41) |
| The daemon restarts slower than expected in the end-to-end test | The test waits a fixed 10 s and then asserts (`tests/test_end_to_end.py:84`) | The fixed sleep becomes polling (D-42) |
| An agent-benchmark run ends with an error | No harness exists on `main` to define it | A run that errors counts as a failure (D-41) |
| The hook's note does not reach the model's context | No test or record shows whether it does | `benchmarks/agent/hook_note_check.py` (new) writes `benchmarks/results/hook_note.json` (new). With `passed: false`, the hook script, the `notify_change` command and their tests are deleted in one change (D-23) |
| A feature is deleted | Its tests stay until someone removes them | Every test of deleted code is deleted in the same change (D-42) |
| A deletion leaves an undefined name or an unused import | Nothing fails. CI compiles the files and parses four JSON files (`.github/workflows/correctness.yml:33-41`) | `ruff check --select E9,F streamrag hooks scripts tests benchmarks` fails the CI run (D-42) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| The README says the agent benchmark used five Python projects; the data holds four | `README.md:103`; project counts in `benchmarks/agent/*.json` | High | D-41 |
| The agent benchmark cannot be run from `main`: the result files are there, the script is not | `README.md:111-112`; `git ls-files benchmarks/agent` lists two JSON files only | High | D-41 |
| Three published numbers have no script that produces them: "33 s with the machine busy", "about 320 MB", "about two seconds" | `README.md:119,123,125`; `benchmarks/scale.py:46-62` measures no memory | High | D-41 |
| Accuracy has no gate: no result file, no baseline, no exit code, no CI run | `benchmarks/accuracy/run.py:162-164` | High | D-41 |
| The folder for committed results is ignored by git | `.gitignore:16-17` | Medium | D-41 |
| The accuracy run moves `HOME` only when a TypeScript project is chosen and never removes the folder. It checks the parser once at the start and never checks which tier parsed a file | `benchmarks/accuracy/run.py:156,159-160` | Medium | D-41, D-37 |
| `scale.py` handles no arguments: it raises `TypeError` with fewer than three, reads `reply["indexing"]` with no check, takes the project from the command line with no pin, and its edit round writes Python source into the chosen file | `benchmarks/scale.py:26,37,53-54,69` | Medium | D-41 |
| The benchmarks and one test file use internals that the target deletes: the parser socket path, `ParserDaemonManager`, `daemon_client`, `process_change` and `resolve_all_edges` | `tests/test_js_modules.py:18-34`, `benchmarks/accuracy/run.py:80-87,157-167`, `benchmarks/scale.py:29` | Medium | D-41, D-42, D-06, D-27 |
| The README embeds an accuracy chart that no script draws | `README.md:87`; a grep for `7-accuracy` in the repository's `.py`, `.sh` and `.js` files finds nothing | Low | D-41 |
| Behaviours the guide states have no test: the BREAKING note, the `STREAMRAG_MAX_FILES` setting and the notice of the file cap, the 1 MB skip, the idle exit. The cap itself is tested only through the `max_files` argument (`tests/test_auto_init.py:48-60`) | `streamrag/daemon.py:941,478-481,526,672-677`; greps for "breaking", `STREAMRAG_MAX_FILES`, `MAX_FILE_BYTES` and "idle" in `tests/` find nothing | High | D-42, D-43 |
| Rust, C and C++ native tests never run in CI, Java native tests run only when the runner image exports `JAVA_HOME`, and a skip is reported as success | `tests/test_rust_native.py:22-24`, `tests/test_java_native.py:22-26`, `.github/workflows/correctness.yml:17-45` | Medium | D-37, D-42 |
| Two pytest configurations; the one in `pyproject.toml` has no effect | `pytest.ini:1-9`, `pyproject.toml:38-44` | Medium | D-42 |
| `benchmark.yml` asserts fixed limits on a shared runner, prints "Parse 1000 files: <15s" while the test allows 30 s, and times files with no calls | `.github/workflows/benchmark.yml:39`, `tests/performance/test_benchmarks.py:67`, `tests/performance/fixtures.py:8-24` | Medium | D-41 |
| The 100 MB assertion measures a `tracemalloc` peak of the bridge, a different quantity from the daemon memory the README states | `tests/performance/test_benchmarks.py:300-306`, `README.md:123` | Medium | D-41 |
| Three timing assertions sit in the default suite | `tests/test_bridge.py:121`, `tests/test_integration.py:90`, `tests/test_similarity.py:199` | Medium | D-42, D-33 |
| Tests of code that nothing reaches are part of a green run and are not marked | `tests/test_hooks.py:115,357`, `tests/test_injection_gate.py:8`, `tests/v2/test_versioned_graph.py:4`, `tests/test_bridge_node_finder.py:5` | Medium | D-22, D-42 |
| `test_live_mcp_integration.py` is mocked, is named "live", and runs twice in CI | `tests/test_live_mcp_integration.py:25-32`, `.github/workflows/correctness.yml:42-45` | Medium | D-42, D-07 |
| The link to the real model folder lets a test write into the real home | `tests/conftest.py:13-15` | Medium | D-42 |
| The accuracy cache is keyed by project name only | `benchmarks/accuracy/run.py:57,72` | Medium | D-41 |
| CI runs no linter and no type checker: it compiles the files and parses four JSON files | `.github/workflows/correctness.yml:33-41` | Medium | D-42 |
| CI installs from `pyproject.toml` extras while users get the launcher's own list, and neither is pinned to exact versions | `pyproject.toml:24,33-36`, `scripts/launch.py:23-31`, `.github/workflows/correctness.yml:32` | Medium | D-03 |
| The older benchmark code has paths of one machine, needs `matplotlib` that no extra installs, and its report embeds images from an ignored folder | `benchmarks/real_claude_benchmark.py:29`, `benchmarks/BENCHMARK_REPORT.md:7-9,15`, `benchmarks/visualization/charts.py:16`, `.gitignore:17` | Low | D-42 |
| The native tests carry macOS-only settings while CI runs Linux only and the README claims macOS | `tests/test_rust_native.py:33`, `tests/test_c_native.py:34`, `README.md:42`, `.github/workflows/correctness.yml:12` | Low | D-37, D-42 |
| No coverage measurement | `pyproject.toml:33` has no `pytest-cov` | Low | D-42 |
| The end-to-end test sleeps a fixed 10 s; the marker `e2e` is declared and never used | `tests/test_end_to_end.py:84`, `pytest.ini:5` | Low | D-42 |
| The agent sample is small: one model, one seed, one shape of question | `model` and `seed` in `benchmarks/agent/*.json`; `README.md:113` | Low | D-41 |
| Two `.v3.bak` files are tracked | `git ls-files` lists `hooks/hooks.json.v3.bak` and `hooks/scripts/on_file_change.py.v3.bak` | Low | D-22 |
| At commit `2085e5f3` the guide's figure instructions named a scene that does not exist and said the figures live in `build.py`. Corrected in commit `9099f922`; no test binds the example command yet | `git show 2085e5f3:docs/architecture/figures/README.md` line 9 (`build.py daemon system`) and `git show 2085e5f3:docs/architecture/README.md` line 208; today the example is `build.py m-daemon system` and `ls docs/architecture/figures/scenes` shows `m-daemon.py` and `system.py` | Low | D-43 |
| `paper/` describes StreamRAG 2 with no label that says so: its diagram draws context injection, and its README lists a 26.1× speedup and "48/48" tests with no producing script | `paper/README.md:30,37,61-65`, `paper/diagram_exports/generate_dfd.py:184-185` | Low | D-48 |

## Target design

Nothing in this section is built. Paths named here that do not exist today are marked (new) where they first appear.

**The release gate.**

- pytest runs on every pull request: unit tests plus real-daemon integration in a temporary home. CI runs
  `python -m pytest tests/ -q` with no `-m` filter (D-41, D-42).
- `.github/workflows/benchmark.yml` has two triggers, a nightly schedule and `workflow_dispatch`, and one job:
  `python benchmarks/accuracy/run.py --check` (D-41).
- The release gate is two green checks on the commit to be tagged: the pull-request workflow and a
  `workflow_dispatch` run of `benchmark.yml`. The nightly run on `main` is an early warning and blocks no merge
  (D-41).
- The scale and agent benchmarks run on demand only. One depends on the machine and the other needs a paid model
  (D-41).
- CI has no tight performance gate. One loose smoke limit stays: `tests/test_scale_smoke.py` (new) starts a real
  daemon on 1,000 generated files that contain calls and asserts state `ready` in under 60 s, a design constant. It
  is marked `integration` and runs in the default suite (D-41).

**State this module owns.**

- `.gitignore` stops ignoring `benchmarks/results/`; its lines 16-17 are removed (D-41).
- Three committed result files, all new, are the source of every published number:
  `benchmarks/results/accuracy.json`, `benchmarks/results/scale.json` and `benchmarks/results/agent.json` (D-41).
- A fourth committed file in the same folder, `benchmarks/results/hook_note.json` (new), records the ship gate of
  D-23 and holds no published number (D-41, D-23).
- A person writes the files by running the benchmark and commits them in a reviewed pull request. CI commits nothing
  (D-41).
- Every number in `README.md` and in the architecture guide is checked against the three files by a test. A number
  with no producing script is produced by `scale.py` or deleted in the same change (D-41).
- The chart `assets/gallery/7-accuracy.png` and its line in `README.md` are deleted. The table under it carries the
  same numbers (D-41).
- The recall change caused by the stricter linking rules is recorded in `accuracy.json` in the same change (D-33).
  The baseline is recorded again at the end of phase 8, with its difference reviewed (Order of work, phase 8).
- The accuracy cache, keyed by project name, pinned version and the hash of the truth script (D-41).

**The accuracy run.**

- `benchmarks/accuracy/run.py` gains three flags (D-41):
  - `--write` writes `accuracy.json` with one entry per project: pinned version, `tuned`, calls, precision, recall,
    F1, grep F1 for Python, and `tier`.
  - `--check` compares a fresh run with the committed file and exits 1 on an F1 drop of more than .01 or on any
    precision drop, per project.
  - `--language python|typescript` limits a run to one language.
- With no names and no language, all ten projects run (D-41).
- `--write` and `--check` exit 2 when a TypeScript project was parsed by any tier other than `native`, or when Node
  or jedi is missing. A project is never skipped (D-41).
- A deliberate change of the baseline is a reviewed commit of the result file in the same change (D-41).
- Every run moves `HOME` to a temporary directory and removes it at exit (D-41).
- The run builds each graph with `index_project(root, files)` from `daemon/ingest.py` (new), the daemon's own
  first-index path run in-process (D-41, D-18). It uses no socket, no `ParserDaemonManager`, no `process_change` and
  no `resolve_all_edges`, and it reads the graph through its public methods (D-41, D-27).
- The flags, `accuracy.json` and the `.gitignore` change land in phase 1. The run uses today's bridge calls until
  phase 9, when it moves to `index_project` (Order of work, phases 1 and 9).

**The scale run.**

- `benchmarks/scale.py` talks to the daemon through `streamrag.ipc` (new) and reads `state` from ping (D-41, D-06,
  D-20).
- With no arguments it runs two cases and writes `scale.json`: a SciPy release pinned in the script with `==`, with
  the symbol and the file pinned beside it, and 100 generated Python files (D-41).
- `--project PATH --symbol NAME --file REL` runs another Python project and writes nothing. One of the three without
  the others is an error with a usage line and exit code 2 (D-41).
- Each case records the pin, the file count, the CPU count, the Python version, first index, question time,
  edit-then-answer time, restart time, the daemon's resident memory from psutil as `rss_mb`, and `summary_ms`
  (D-41).
- `summary_ms` for the pinned SciPy case has a target of under 100 ms (D-10).
- The README's scale table is regenerated from the first pinned run (D-41).

**The agent benchmark.**

- `benchmarks/agent/run.py` (new on `main`) comes to `main` with the `grep` and `tools` arms. The `define` arm and
  its hook stay off `main` (D-41).
- The two existing run files stay in `benchmarks/agent/` unchanged, including their 40 `define` runs (D-41).
- `benchmarks/agent/run.py --summarize` writes `agent.json` from every run file in that folder, one entry per run
  file and arm. A value an old run did not record is `null` (D-41).
- The harness gains question sets about the whole project, one edit task that deletes a called function, and one
  configuration with a tight context budget (D-41).
- Each run reports, per client model: tool-use rate, score, cumulative input tokens and tokens returned per tool
  call. In `agent.json` the fields are `tool_use_rate`, `score`, `input_tokens` and `tool_result_tokens`. A run that
  errors counts as a failure. These values are reported, not gated (D-41).
- The wording of the when-to-call sentence in the server instructions changes only together with an agent-benchmark
  run that reports tool-use rate per model (D-13).
- The README is corrected to four projects and to 8 questions repeated (D-41).

**The hook gate.**

- `benchmarks/agent/hook_note_check.py` (new) is run by hand before the release that registers the hook. It is not a
  CI job, because it needs Claude Code and an account (D-23).
- It writes `hook_note.json` with `passed`, the Claude Code version, the model, the date and the transcript (D-23).
- `hooks/hooks.json` registers the hook exactly when that file holds `passed: true`. A test reads both files and
  asserts it (D-23).
- With `passed: false`, the hook script, the `notify_change` command and their tests are deleted in one change, and
  the daemon's command table holds four names (D-23, D-22).
- The edit task of the agent benchmark is not this gate. It runs after the gate has an outcome, and `agent.json`
  records which channel it used (D-41).

**Tests.**

- Tests follow their code: every test of deleted code is deleted in the same change. There is no `dormant` marker
  (D-42). The deletions of D-22, D-32, D-33 and D-37 take their tests with them, among them
  `tests/test_embedding_integration.py`, `tests/test_workspace.py`, the tests of `similarity.py` and the jar
  assertion at `tests/test_cli.py:74` (D-22, D-32, D-33, D-37).
- No test starts `node` or opens a parser socket itself. A test reaches a parser through `index_project` or the
  `real_daemon` fixture (D-42).
- `tests/test_contracts.py` (new) holds one named test for every row of the guide's "Limits and failures" table,
  every numbered step of the guide, and every bullet of "How names become links" (D-42).
- At phase 1 the contract tests are: BREAKING on delete, on rename and on file removal; the cap and its notice; the
  size-limit skip; a file git ignores is skipped; a project that is the home folder is not indexed and answers say
  so; a never-parsed file; the failed-parse notice; idle exit; a stopped daemon is started by the next call; the
  instance lock; the retried index; the version rule; the proxy never answering locally; a comment-only edit changes
  nothing; a JavaScript named import missing from its module makes no link; and the hook's output shape (D-42).
- Contract tests whose behaviour changes in a later phase are marked as expected failures in phase 1. The marks are
  removed in phase 17 (D-42, Order of work).
- The hook test exists while `hooks/hooks.json` registers the hook. When the gate of D-23 fails, the script and this
  test are deleted together (D-42).
- Launch-path tests cover `launch.main`, the environment build, the symlink resolution of `bin/streamrag` and
  `install.sh` in a temporary home (D-42).
- A test regenerates the hashed `requirements.lock` (new) from `pyproject.toml` and fails on a difference (D-03).
- `python scripts/write_skill_table.py` (new) writes the tool table of `skills/streamrag-context/SKILL.md`. A test
  asserts that the tool names in that file equal the keys of `mcp_tools/table.py` (new) (D-13).
- Four tables in the guide are checked by tests: the tool table, the limits table, the settings table and the new
  "Contract tests" table. A test checks that every relative link and figure path in the guide exists (D-43).
- The settings test reads `STREAMRAG_[A-Z_]+` from `streamrag`, `hooks`, `scripts`, `bin` and `install.sh` and holds
  the set equal to the `SETUP.md` table in both directions. A second assertion requires every `STREAMRAG_` name
  under `tests` and `benchmarks` to be in that table (D-02, D-43).
- A test at the end of phase 2 asserts that every name in the daemon's command table except `shutdown` has a sender;
  at the end of phase 4 it runs with no exemption, because `ipc.ensure_daemon` then sends `shutdown`. A test at the end
  of phase 10 asserts the table equals the five names when `hook_note.json` holds `passed: true`, and the four names
  without `notify_change` otherwise (D-22).
- The property test that compares an edited graph with a fresh bulk build runs for a fixed seed set in CI.
  `tests/test_resolution_probes.py` (new) holds nine named tests (D-31).
- `tests/conformance/` (new) holds one fixture and one `expected.json` per language, run through every tier that
  language has (D-38).
- The fake-socket tests of the proxy are written in `tests/test_mcp_proxy.py` (new) (D-42, D-07).
- `test_live_mcp_integration.py` is not renamed. Each of its five tests is deleted with the code it exercises: the
  two `_ensure_graph_loaded` tests and the `get_graph_snapshot` test with D-07, the watcher test with D-18, and the
  saved-source test with D-28 (D-42).
- The fixed 10 s sleep becomes polling (D-42).
- The three timing assertions leave the default suite. `tests/test_similarity.py:199` goes with `similarity.py`
  (D-33). `test_all_changes_under_10ms` in `tests/test_bridge.py` is deleted. In `tests/test_integration.py` the
  timing assertion at line 90 is removed and the node-count assertion at line 89 stays (D-42).
- Tests never read the real home (D-42).
- Coverage runs with pytest-cov as a report only. The floor is set from the first measured value (D-42).

**Configuration.**

- `pyproject.toml` is the only pytest configuration (D-42).
- One marker stays, `integration`. It runs in the default suite and only names the tests that start real processes.
  `benchmark`, `e2e` and `slow` are dropped (D-42).
- `--require-native` is a pytest option defined in `tests/conftest.py`. It is not an environment variable, so the
  settings table has no row for it (D-42).
- The `ast` and `parsers` extras are merged into the base dependencies, and the `embeddings` extra is deleted
  (D-03). `ruff` joins the `dev` extra (D-42).

**CI.**

- Linux on Python 3.10 and 3.14, and one macOS job on Python 3.14 (D-42).
- Node is set up. CI passes `--require-native`, which turns a skipped native-TypeScript or tree-sitter test into a
  failure (D-42).
- The rebuild-and-diff of the TypeScript bundle stays (D-42).
- CI has no Rust or Java toolchain, because those parsers are removed (D-37, D-42).
- One lint step runs `ruff check --select E9,F streamrag hooks scripts tests benchmarks`: syntax errors, undefined
  names and unused imports. No type checker runs (D-42).
- CI runs `install.sh` in a temporary home with fake `claude`, `codex` and `agy` on `PATH` (D-04).
- CI runs `HOME=$(mktemp -d) bin/streamrag doctor --json` (D-05).

**Deleted.**

- `pytest.ini` and the markers `benchmark`, `e2e` and `slow` (D-42).
- `tests/performance/`, whole, with the fixed limits and the 100 MB `tracemalloc` assertion (D-41).
- The duplicate CI step for the mocked proxy test, in phase 1 (D-42).
- The older benchmark code, whole: `benchmark_real.py`, `compare_with_without.py`, `real_claude_benchmark.py` and
  `.sh`, `generate_report.py`, `analysis/`, `visualization/`, `test_suites/` and `BENCHMARK_REPORT.md` (D-42).
- The link in `conftest.py` to `~/.claude/streamrag/models` (D-42).
- Both `.v3.bak` files (D-22).
- `assets/gallery/7-accuracy.png` (D-41).

**The guide.**

- `docs/architecture/decisions.md` is the one decision record. `README.md` and `modules/` describe the code as built
  and are rewritten as each phase lands (D-43).
- Figures are modelled in Sculta, one file per figure in `docs/architecture/figures/scenes/`, and built by
  `docs/architecture/figures/build.py`, light and dark per figure (D-43).
- Built in commit `9099f922`: seven statements in `docs/architecture/README.md` are corrected, and three navigation
  fixes are made: the figures sentence that ends `docs/architecture/README.md`, the example command in
  `docs/architecture/figures/README.md`, which is now `build.py m-daemon system`, and one table of the fifteen module
  pages with a link to `decisions.md` in the section "How this guide is organised" (D-43).
- A test fails when an Evidence or Done-when field of `decisions.md` cites a notes file. A measured number is given
  with the command that repeats it, in the field itself or on a module page (D-43).
- `paper/` is kept unchanged as a dated record of StreamRAG 2. `paper/README.md` gets one first paragraph that names
  commit `6970194f` and points to `docs/architecture/`. Its diagram scripts are run by no test and no build, and
  D-43 does not bind it (D-48).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| quality-A1 | The release gate | pytest runs on every pull request. The gate is two green checks on the commit to be tagged: the pull-request workflow and a `workflow_dispatch` run of `benchmark.yml`, whose one job is `run.py --check`. The scale and agent benchmarks run on demand only. | D-41 |
| quality-A2 | Source of published numbers | Every number in the README and the guide is checked by a test against the three files `accuracy.json`, `scale.json` and `agent.json` in `benchmarks/results/`. | D-41 |
| quality-A3 | Agent harness on main | `benchmarks/agent/run.py` comes to `main` with the `grep` and `tools` arms; the `define` arm and its hook stay off `main`. | D-41 |
| quality-A4 | Older benchmark scripts | They are deleted whole, including `BENCHMARK_REPORT.md`. | D-42 |
| quality-A5 | Tests of unreached code | Every test of deleted code is deleted in the same change, and there is no `dormant` marker. | D-42 |
| quality-A6 | Which pytest configuration | `pyproject.toml` is the only one; `pytest.ini` is deleted. | D-42 |
| quality-A7 | Performance guard and memory figure | `tests/performance/` is deleted with the 100 MB `tracemalloc` assertion. `tests/test_scale_smoke.py` keeps one loose limit of 60 s for 1,000 generated files with calls. `scale.py` records the daemon's resident memory with psutil. | D-41 |
| quality-A8 | Native parsers in CI; the jar | CI has no Rust or Java toolchain because those parsers and the jar are removed, and the pytest option `--require-native` fails a skipped native-TypeScript or tree-sitter test. | D-42 |
| quality-A9 | Platforms and Python versions | CI runs Linux on Python 3.10 and 3.14 and one macOS job on Python 3.14. | D-42 |
| quality-A10 | Contract tests; the real home | Each limits row, numbered step and name-resolution bullet has one named test in `tests/test_contracts.py` and one row in the guide's "Contract tests" table, and tests never read the real home. | D-42 |

## How to check

Every check below describes the target. Each fails on today's code unless it says otherwise.

From D-41:

- [ ] `python benchmarks/accuracy/run.py --check` exits 1 when a baseline F1 is raised by .02 in a scratch copy, and
      exits 2 with `PATH` stripped of `node`.
- [ ] `python benchmarks/accuracy/run.py --check --language python` runs five projects.
- [ ] `git check-ignore -q benchmarks/results/accuracy.json` exits 1.
- [ ] `git ls-files benchmarks/results` lists `accuracy.json`, `scale.json`, `agent.json` and `hook_note.json`.
- [ ] `git ls-files benchmarks/agent` lists `run.py`, `hook_note_check.py` and the two run files.
- [ ] `ls tests/performance assets/gallery/7-accuracy.png` fails, and `grep -n "7-accuracy" README.md` is empty.
- [ ] `python benchmarks/scale.py --symbol x` exits 2 with a usage line.
- [ ] `grep -n "daemon_client\|ParserDaemonManager\|process_change\|resolve_all_edges" benchmarks/scale.py benchmarks/accuracy/run.py`
      is empty.
- [ ] A test parses the README tables and compares each number with the JSON.
- [ ] `grep -n "five Python projects" README.md` is empty.
- [ ] `agent.json` holds `tool_use_rate`, `score`, `input_tokens` and `tool_result_tokens` per run file, arm and
      model, and the channel used by the edit task.
- [ ] `scale.json` holds the pin, `rss_mb` and `summary_ms` for both cases.
- [ ] `python -m pytest tests/test_scale_smoke.py -q` passes.

From D-42:

- [ ] `ls pytest.ini benchmarks/benchmark_real.py benchmarks/BENCHMARK_REPORT.md tests/performance tests/test_live_mcp_integration.py`
      fails for every path.
- [ ] `grep -n symlink tests/conftest.py` is empty.
- [ ] `grep -rn "mark\.\(slow\|e2e\|benchmark\)" tests` is empty, and `grep -n "slow\|e2e\|benchmark" pyproject.toml`
      is empty.
- [ ] `grep -rn "STREAMRAG_REQUIRE_NATIVE" . --include="*.py" --include="*.yml" --include="*.md" --exclude-dir=docs`
      is empty. This one passes today.
- [ ] `grep -rn "perf_counter" tests` is empty.
- [ ] `python -m pytest tests/test_contracts.py -q` passes.
- [ ] A doc test asserts that each row of the guide's "Contract tests" table names a collected test and that every
      limits row, numbered step and name-resolution bullet has a row.
- [ ] `ruff check --select E9,F streamrag hooks scripts tests benchmarks` exits 0 in CI.
- [ ] The CI run on `main` shows a macOS job and no skipped test under `--require-native`.
- [ ] No collected test imports a deleted module.

From D-43:

- [ ] A script extracts ids matching `[a-z0-9-]+-A[0-9]+` from the ambiguity register and prints 150 unique ids.
- [ ] `python docs/architecture/figures/build.py` regenerates every figure the guide references.
- [ ] The four table tests pass: the tool table, the limits table, the settings table and the "Contract tests"
      table.
- [ ] `grep -n "no guessing between files\|only moves line numbers\|keeps its last good version\|falls back to the last saved graph" docs/architecture/README.md`
      is empty, at every commit from `9099f922` on.
- [ ] `grep -n "Evidence\.\|Done when\." docs/architecture/decisions.md | grep -c "[a-z] notes[,;) (]"` prints 0.
- [ ] `python docs/architecture/figures/build.py m-daemon system` exits 0, and
      `grep -c "decisions.md" docs/architecture/README.md` prints at least 1.

From D-48:

- [ ] `grep -c "docs/architecture" paper/README.md` prints at least 1, and a doc test asserts the first paragraph of
      `paper/README.md` contains `6970194f`.
- [ ] `grep -rn "paper/" README.md SETUP.md CLAUDE.md skills commands agents .claude-plugin` is empty. This one
      passes today.
- [ ] `git diff --stat 2085e5f3 -- paper` lists `paper/README.md` only.

From decisions that touch this module in part:

- [ ] D-02: a test collects `STREAMRAG_[A-Z_]+` from `streamrag`, `hooks`, `scripts`, `bin` and `install.sh` and
      asserts the set equals the names in the settings table of `SETUP.md`, in both directions.
- [ ] D-03: a test regenerates the lock from `pyproject.toml` and fails on a difference.
- [ ] D-04: CI runs `install.sh` in a temporary home with fake `claude`, `codex` and `agy` on `PATH` and gets exit 0
      and three registrations; with a failing installer it gets a non-zero exit.
- [ ] D-05: `HOME=$(mktemp -d) bin/streamrag doctor --json` in CI parses as one JSON array whose items each have the
      keys `name`, `ok`, `required`, `detail` and `fix`.
- [ ] D-06: `grep -rn "daemon_client" streamrag hooks scripts benchmarks tests` is empty.
- [ ] D-10: `benchmarks/results/scale.json` contains `summary_ms` for the pinned SciPy case (target: under 100 ms).
- [ ] D-13: `python scripts/write_skill_table.py && git diff --exit-code skills/streamrag-context/SKILL.md` exits 0,
      and a test asserts that the tool names in `SKILL.md` equal the table keys.
- [ ] D-22: `git ls-files | grep -c "\.bak$"` prints 0, and
      `ls streamrag/v2 streamrag/gating streamrag/embeddings rust hooks/scripts/pre_read_context.py hooks/scripts/pre_explore_redirect.py hooks/scripts/pre_user_prompt.py hooks/scripts/pre_compact.py`
      fails for every path.
- [ ] D-22: at the end of phase 10, a test asserts the command table equals the five names when
      `benchmarks/results/hook_note.json` holds `passed: true`, and the four names without `notify_change`
      otherwise.
- [ ] D-23: a test reads `hooks/hooks.json` and `benchmarks/results/hook_note.json` and asserts
      `('PostToolUse' in hooks) == passed`.
- [ ] D-27: `grep -rn "get_affected_files\|get_module_exports\|note_local_package\|process_change\|resolve_all_edges" streamrag benchmarks`
      is empty.
- [ ] D-31: the property test that compares an edited graph with a fresh bulk build runs for a fixed seed set in CI.
- [ ] D-32: `ls streamrag/workspace.py tests/test_workspace.py` fails for both.
- [ ] D-33: `python benchmarks/accuracy/run.py --check` passes with precision per project not below the committed
      baseline, and the recall change is recorded in the result file in the same change.
- [ ] D-36: `python benchmarks/accuracy/run.py --check --language python` passes.
- [ ] D-37: `ls` fails for `parsers/rust` and `parsers/java`, and `grep -n "parser.jar" tests/test_cli.py` is empty.
