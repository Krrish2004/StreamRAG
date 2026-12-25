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
  <img alt="Target design. Four steps: the accuracy, scale and agent benchmarks write three committed result files; every figure in the README comes from those files; pytest on every pull request holds the README equal to them. Figures copied by hand are removed, and each row of the limits table names its contract test." src="../figures/m-quality-light.webp">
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
  embeddings (`tests/test_embedding_model.py:6`).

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
Rust binary, so the Rust, C and C++ native tests are skipped in CI. Neither workflow sets up Java, so the Java native
tests run only when the runner image itself exports `JAVA_HOME`.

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
| `python benchmarks/accuracy/run.py` is run after a change to extraction or resolution | Contributors; the architecture guide links to it | `CLAUDE.md:23`, `docs/architecture/README.md:120` |
| The reference format is `{"files": [...], "calls": [[file, name, caller file, caller], ...]}` | `run.py` | `benchmarks/accuracy/truth_python.py:4`, `benchmarks/accuracy/truth_typescript.js:3`, `benchmarks/accuracy/run.py:139` |
| `run.py` uses `DeltaGraphBridge.process_change`, `resolve_all_edges`, graph accessors and `ParserDaemonManager` | The accuracy benchmark | `benchmarks/accuracy/run.py:80-87,92-109,157-167` |
| `scale.py` uses `ensure_daemon` and `send_request`, the ping fields `indexing`, `total` and `edges`, the `result` field of `call_tool`, and `shutdown` | The scale benchmark | `benchmarks/scale.py:29,36-37,42-43,47,60` |
| Tests set the private field `bridge._bulk_loading` and call the private method `server._ensure_graph_loaded` | The suite; these names cannot change without changing tests | `tests/test_graph_accuracy.py:15-18`, `tests/test_live_mcp_integration.py:33` |

## Failure behaviour

| Situation | Today | Target |
|---|---|---|
| A change lowers accuracy | Nothing fails. `run.py` prints rows and CI does not run it (`benchmarks/accuracy/run.py:162-164`) | `run.py --check` fails on an F1 drop of more than .01 or on a precision drop against the committed baseline (D-41) |
| A native parser is not available in CI | Its tests are skipped and the run is reported as passed (`tests/test_rust_native.py:22-24`) | The Rust binary and the JVM parser are removed (D-37). `STREAMRAG_REQUIRE_NATIVE=1` turns a skipped native-TypeScript or tree-sitter test into a failure (D-42) |
| A timing test runs on a busy machine | It fails for a reason unrelated to the change (`tests/test_bridge.py:121`) | The timing assertions of the default suite move under `benchmark`, and CI keeps one loose limit: 1,000 generated files that contain calls indexed in under 60 s, a design constant (D-41, D-42) |
| A number in the README differs from what the scripts produce | Nothing fails. The tables are copied by hand (`README.md:89-98`) | A test parses the README tables and compares each number with the committed JSON (D-41) |
| A row of the guide's "Limits and failures" table stops being true | Nothing fails. A grep for "breaking" and for `STREAMRAG_MAX_FILES` in `tests/` finds nothing | Each row has one named test in `tests/test_contracts.py` (new), and a doc test asserts that each row names a collected test (D-42) |
| A test writes under `~/.claude/streamrag/models` | The write lands in the developer's real folder through the link (`tests/conftest.py:13-15`) | The link is deleted with embeddings; tests never read the real home (D-42) |
| The reference cache is older than the pinned version or the truth script | The old data is reused, because only the name is checked (`benchmarks/accuracy/run.py:57,72`) | The cache is keyed by project name, pinned version and the hash of the truth script (D-41) |
| The daemon restarts slower than expected in the end-to-end test | The test waits a fixed 10 s and then asserts (`tests/test_end_to_end.py:84`) | The fixed sleep becomes polling (D-42) |
| An agent-benchmark run ends with an error | No harness exists on `main` to define it | A run that errors counts as a failure (D-41) |
| A feature is deleted | Its tests stay until someone removes them | Every test of deleted code is deleted in the same change (D-42) |

## Problems

| Problem | Evidence | Severity | Fixed by |
|---|---|---|---|
| The README says the agent benchmark used five Python projects; the data holds four | `README.md:103`; project counts in `benchmarks/agent/*.json` | High | D-41 |
| The agent benchmark cannot be run from `main`: the result files are there, the script is not | `README.md:111-112`; `git ls-files benchmarks/agent` lists two JSON files only | High | D-41 |
| Three published numbers have no script that produces them: "33 s with the machine busy", "about 320 MB", "about two seconds" | `README.md:119,123,125`; `benchmarks/scale.py:46-62` measures no memory | High | D-41 |
| Accuracy has no gate: no result file, no baseline, no exit code, no CI run | `benchmarks/accuracy/run.py:162-164` | High | D-41 |
| Behaviours the guide states have no test: the BREAKING note, the `STREAMRAG_MAX_FILES` setting and the notice of the file cap, the 1 MB skip, the idle exit. The cap itself is tested only through the `max_files` argument (`tests/test_auto_init.py:48-60`) | `streamrag/daemon.py:941,478-481,526,672-677`; greps for "breaking", `STREAMRAG_MAX_FILES`, `MAX_FILE_BYTES` and "idle" in `tests/` find nothing | High | D-42 |
| Rust, C and C++ native tests never run in CI, Java native tests run only when the runner image exports `JAVA_HOME`, and a skip is reported as success | `tests/test_rust_native.py:22-24`, `tests/test_java_native.py:22-26`, `.github/workflows/correctness.yml:17-45` | Medium | D-37, D-42 |
| Two pytest configurations; the one in `pyproject.toml` has no effect | `pytest.ini:1-9`, `pyproject.toml:38-44` | Medium | D-42 |
| `benchmark.yml` asserts fixed limits on a shared runner, prints "Parse 1000 files: <15s" while the test allows 30 s, and times files with no calls | `.github/workflows/benchmark.yml:39`, `tests/performance/test_benchmarks.py:67`, `tests/performance/fixtures.py:8-24` | Medium | D-41 |
| The 100 MB assertion measures a `tracemalloc` peak of the bridge, a different quantity from the daemon memory the README states | `tests/performance/test_benchmarks.py:300-306`, `README.md:123` | Medium | D-41 |
| Three timing assertions sit in the default suite | `tests/test_bridge.py:121`, `tests/test_integration.py:90`, `tests/test_similarity.py:199` | Medium | D-42 |
| Tests of code that nothing reaches are part of a green run and are not marked | `tests/test_hooks.py:115,357`, `tests/test_injection_gate.py:8`, `tests/v2/test_versioned_graph.py:4`, `tests/test_bridge_node_finder.py:5` | Medium | D-22, D-42 |
| `test_live_mcp_integration.py` is mocked, is named "live", and runs twice in CI | `tests/test_live_mcp_integration.py:25-32`, `.github/workflows/correctness.yml:42-45` | Medium | D-42 |
| The link to the real model folder lets a test write into the real home | `tests/conftest.py:13-15` | Medium | D-42 |
| The accuracy cache is keyed by project name only | `benchmarks/accuracy/run.py:57,72` | Medium | D-41 |
| The older benchmark code has paths of one machine, needs `matplotlib` that no extra installs, and its report embeds images from an ignored folder | `benchmarks/real_claude_benchmark.py:29`, `benchmarks/BENCHMARK_REPORT.md:7-9,15`, `benchmarks/visualization/charts.py:16`, `.gitignore:17` | Low | D-42 |
| The native tests carry macOS-only settings while CI runs Linux only and the README claims macOS | `tests/test_rust_native.py:33`, `tests/test_c_native.py:34`, `README.md:42`, `.github/workflows/correctness.yml:12` | Low | D-37, D-42 |
| No coverage measurement | `pyproject.toml:33` has no `pytest-cov` | Low | D-42 |
| The end-to-end test sleeps a fixed 10 s; the marker `e2e` is declared and never used | `tests/test_end_to_end.py:84`, `pytest.ini:5` | Low | D-42 |
| The agent sample is small: one model, one seed, one shape of question | `model` and `seed` in `benchmarks/agent/*.json`; `README.md:113` | Low | D-41 |
| Two `.v3.bak` files are tracked | `git ls-files` lists `hooks/hooks.json.v3.bak` and `hooks/scripts/on_file_change.py.v3.bak` | Low | D-22 |
| CI installs from `pyproject.toml` extras while users get the launcher's own list, and neither is pinned to exact versions | `pyproject.toml:24,33-36`, `scripts/launch.py:23-31`, `.github/workflows/correctness.yml:32` | Medium | D-03 |

## Target design

Nothing in this section is built. Paths named here that do not exist today are marked (new) where they first appear.

**The release gate.**

- pytest runs on every pull request: unit tests plus real-daemon integration in a temporary home (D-41).
- The accuracy, scale and agent benchmarks run on demand and nightly. They are not part of the pull-request run (D-41).
- `benchmarks/accuracy/run.py --check` fails on an F1 drop of more than .01 or on a precision drop against the
  committed baseline. A deliberate change of the baseline is a reviewed commit of the result file in the same change
  (D-41).
- CI has no tight performance gate. One loose smoke limit stays: index 1,000 generated files that contain calls in
  under 60 s, a design constant (D-41).

**State this module owns.**

- Three committed result files, all new: `benchmarks/results/accuracy.json`, `benchmarks/results/scale.json` and
  `benchmarks/results/agent.json` (D-41).
- Every figure in the README and in the architecture guide is generated from those files or checked against them by
  a test. A figure with no producing script is produced by `scale.py` or deleted in the same change (D-41).
- `scale.json` contains `summary_ms` for the 1,002-file project, with a target of under 100 ms (D-10).
- The recall change caused by the stricter linking rules is recorded in the result file in the same change (D-33).
- The accuracy cache, keyed by project name, pinned version and the hash of the truth script (D-41).

**Benchmark scripts.**

- `scale.py` records the daemon's resident memory with psutil and the summary time, and gains a 100-file case (D-41).
- `benchmarks/agent/run.py` (new on `main`), with the `grep` and `tools` arms, comes to `main`. The `define` arm
  and its hook stay off
  `main` (D-41).
- The harness gains question sets about the whole project, one edit task that deletes a called function, and one
  configuration with a tight context budget (D-41).
- Each agent run reports, per client model: tool-use rate, score, cumulative input tokens and tokens returned per tool
  call. In `agent.json` the fields are `tool_use_rate`, `score`, `input_tokens` and `tool_result_tokens`. A run that
  errors counts as a failure. These values are reported, not gated (D-41).
- The wording of the when-to-call sentence in the server instructions changes only together with an agent-benchmark
  run that reports tool-use rate per model (D-13).
- The README is corrected to four projects and to 8 questions repeated (D-41).

**Tests.**

- Tests follow their code: every test of deleted code is deleted in the same change. There is no `dormant` marker
  (D-42). The deletions of D-22 and D-37 take their tests with them (D-22, D-37).
- `tests/test_contracts.py` (new) holds one named test for every row of the guide's "Limits and failures" table and for
  every numbered step: BREAKING on delete, rename and file removal; the cap and its notice; the 1 MB skip; idle exit;
  a never-parsed file; the failed-parse notice; the instance lock; the retried index; the version rule; the hook's
  output shape; the proxy never answering locally (D-42).
- Launch-path tests cover `launch.main`, the environment build, the symlink resolution of `bin/streamrag` and
  `install.sh` in a temporary home (D-42).
- A test regenerates `requirements.lock` (new) from `pyproject.toml` and fails on a difference (D-03).
- A test asserts that the tool names in `skills/streamrag-context/SKILL.md` equal the keys of
  `mcp_tools/table.py` (new) (D-13).
- Three tables in the guide are checked by tests: the tool table, the limits table and the settings table. A test
  checks that every relative link and figure path in the guide exists (D-43).
- `test_live_mcp_integration.py` is renamed `test_mcp_proxy_mocked.py` (new name) (D-42).
- The fixed 10 s sleep becomes polling (D-42).
- The three timing assertions in the default suite move under `benchmark` (D-42).
- Tests never read the real home (D-42).
- Coverage runs with pytest-cov as a report only. The floor is set from the first measured value (D-42).

**Configuration.**

- `pyproject.toml` is the only pytest configuration (D-42).
- The markers are `integration` and `benchmark`; `benchmark` tests run on request (D-42).
- The `ast` and `parsers` extras are merged into the base dependencies, and the `embeddings` extra is deleted (D-03).

**CI.**

- Linux on Python 3.10 and 3.14, and one macOS job on one Python (D-42).
- Node is set up. `STREAMRAG_REQUIRE_NATIVE=1` turns a skipped native-TypeScript or tree-sitter test into a failure
  (D-42).
- The rebuild-and-diff of the TypeScript bundle stays (D-42).
- CI has no Rust or Java toolchain, because those parsers are removed (D-37, D-42).
- CI runs `install.sh` in a temporary home with fake `claude`, `codex` and `agy` on `PATH` (D-04).
- CI runs `HOME=$(mktemp -d) bin/streamrag doctor --json` (D-05).

**Deleted.**

- `pytest.ini` and the marker `e2e` (D-42).
- The duplicate CI step for the mocked proxy test (D-42).
- The fixed limits in `benchmark.yml` and the 100 MB `tracemalloc` assertion (D-41).
- The older benchmark code, whole: `benchmark_real.py`, `compare_with_without.py`, `real_claude_benchmark.py` and
  `.sh`, `generate_report.py`, `analysis/`, `visualization/`, `test_suites/` and `BENCHMARK_REPORT.md` (D-42).
- The link in `conftest.py` to `~/.claude/streamrag/models` (D-42).
- Both `.v3.bak` files (D-22).

**The guide.**

- `docs/architecture/decisions.md` is the one decision record. `README.md` and `modules/` describe the code as built
  and are rewritten as each phase lands (D-43).
- Figures are modelled in Sculta by `docs/architecture/figures/build.py`, light and dark per figure (D-43).

## Questions settled

| Id | Question | Answer | Decision |
|---|---|---|---|
| quality-A1 | The release gate | pytest runs on every pull request; the accuracy, scale and agent benchmarks run on demand and nightly and write committed result files. | D-41 |
| quality-A2 | Source of published numbers | Every figure in the README and the guide is generated from, or checked by a test against, the three files in `benchmarks/results/`. | D-41 |
| quality-A3 | Agent harness on main | `benchmarks/agent/run.py` comes to `main` with the `grep` and `tools` arms; the `define` arm and its hook stay off `main`. | D-41 |
| quality-A4 | Older benchmark scripts | They are deleted whole, including `BENCHMARK_REPORT.md`. | D-42 |
| quality-A5 | Tests of unreached code | Every test of deleted code is deleted in the same change, and there is no `dormant` marker. | D-42 |
| quality-A6 | Which pytest configuration | `pyproject.toml` is the only one; `pytest.ini` is deleted. | D-42 |
| quality-A7 | Performance guard and memory figure | CI keeps one loose limit of 60 s for 1,000 generated files with calls; `scale.py` records the daemon's resident memory with psutil; the 100 MB `tracemalloc` assertion is removed. | D-41 |
| quality-A8 | Native parsers in CI; the jar | CI has no Rust or Java toolchain because those parsers and the jar are removed, and `STREAMRAG_REQUIRE_NATIVE=1` fails a skipped native-TypeScript or tree-sitter test. | D-42 |
| quality-A9 | Platforms and Python versions | CI runs Linux on Python 3.10 and 3.14 and one macOS job on one Python. | D-42 |
| quality-A10 | Contract tests; the real home | Each row of the limits table and each numbered step has one named test in `tests/test_contracts.py`, and tests never read the real home. | D-42 |

## How to check

Every check below describes the target. Each fails on today's code unless it says otherwise.

From D-41:

- [ ] `python benchmarks/accuracy/run.py --check` exits non-zero when a baseline F1 is raised by .02 in a scratch
      copy.
- [ ] `git ls-files benchmarks/results` lists `accuracy.json`, `scale.json` and `agent.json`.
- [ ] `git ls-tree -r --name-only main | grep benchmarks/agent/run.py` prints one line.
- [ ] A test parses the README tables and compares each number with the JSON.
- [ ] `grep -n "five Python projects" README.md` is empty.
- [ ] `agent.json` holds `tool_use_rate`, `score`, `input_tokens` and `tool_result_tokens` per model.

From D-42:

- [ ] `ls pytest.ini benchmarks/benchmark_real.py benchmarks/BENCHMARK_REPORT.md` fails for each path.
- [ ] `grep -n symlink tests/conftest.py` is empty.
- [ ] `python -m pytest tests/test_contracts.py -q` passes with one test per row of the limits table.
- [ ] A doc test asserts that each row of the limits table names a collected test.
- [ ] The CI run on `main` shows a macOS job and no skipped test under `STREAMRAG_REQUIRE_NATIVE=1`.
- [ ] No collected test imports a deleted module.

From D-43:

- [ ] A script extracts ids matching `[a-z0-9-]+-A[0-9]+` from the ambiguity register and prints 150 unique ids.
- [ ] `python docs/architecture/figures/build.py` regenerates every figure the guide references.
- [ ] The three table tests pass: the tool table, the limits table and the settings table.

From decisions that touch this module in part:

- [ ] D-03: a test regenerates the lock from `pyproject.toml` and fails on a difference.
- [ ] D-04: CI runs `install.sh` in a temporary home with fake `claude`, `codex` and `agy` on `PATH` and gets exit 0
      and three registrations; with a failing installer it gets a non-zero exit.
- [ ] D-05: `HOME=$(mktemp -d) bin/streamrag doctor --json` in CI parses as one object per check.
- [ ] D-10: `benchmarks/results/scale.json` contains `summary_ms` for the 1,002-file project (target: under 100 ms).
- [ ] D-13: a test asserts that the tool names in `SKILL.md` equal the table keys.
- [ ] D-22: `git ls-files | grep -c "\.bak$"` prints 0, and
      `ls streamrag/v2 streamrag/gating streamrag/embeddings rust hooks/scripts/pre_*.py` fails for every path.
- [ ] D-31: the property test that compares an edited graph with a fresh bulk build runs for a fixed seed set in CI.
- [ ] D-33: `python benchmarks/accuracy/run.py --check` passes with precision per project not below the committed
      baseline, and the recall change is recorded in the result file in the same change.
- [ ] D-36: the accuracy check passes on the Python projects.
- [ ] D-37: `ls` fails for `parsers/rust` and `parsers/java`.
