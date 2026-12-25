# Module notes: Tests, benchmarks and CI (id: quality)

Repo: <repo>, branch docs/architecture, version 3.0.0. Read only; nothing was run
except read-only greps and small Python snippets over committed JSON. The full suite was NOT run, so no pass/fail
or coverage figure is claimed anywhere below.

## 1. How it works today

### 1.1 Test suite layout
- 112 Python files under tests/, about 1,811 `def test_` definitions (grep count, not a pytest collection count).
  Flat `tests/test_*.py` plus three packages: `tests/test_mcp_tools/` (12 files), `tests/v2/` (8 files),
  `tests/performance/` (conftest, fixtures, test_benchmarks).
- Isolation: tests/conftest.py:8-15 runs at import, before streamrag is imported. It creates a
  `tempfile.TemporaryDirectory(prefix="srag-")`, sets `HOME` to it, sets `STREAMRAG_DISABLE_DAEMON=1`, pops
  `CLAUDE_PROJECT_DIR`, and if the developer's real `~/.claude/streamrag/models` exists, symlinks it into the
  temporary home (conftest.py:13-15) so the embedding model is not downloaded again.
- Shared fixtures (conftest.py:24-69): `empty_graph`, `extractor`, `bridge`, `sample_python_code`,
  `fifty_functions_code`, and `real_daemon`, which deletes `STREAMRAG_DISABLE_DAEMON` for one test.
- Config lives in two places. pytest.ini:1-9 declares markers benchmark/integration/e2e/slow and
  `addopts = -m "not benchmark"`. pyproject.toml:38-44 has `[tool.pytest.ini_options]` with
  `asyncio_default_fixture_loop_scope = "function"` and markers integration/benchmark/slow. pytest reads pytest.ini
  first and then ignores pyproject's section, so the asyncio setting and those marker texts are dead.
- Marker use: `benchmark` on tests/performance/test_benchmarks.py:20; `integration` on tests/test_end_to_end.py:18;
  `slow` six times in tests/test_embedding_integration.py; `e2e` is declared (pytest.ini:5) and never used.
- Conditional skips:
  - fastembed missing: test_embedding_cluster.py:6, test_embedding_index.py:9, test_embedding_integration.py:9,
    test_embedding_model.py:6.
  - tree-sitter missing: test_react_ast_extractor.py:14, test_react_ast_accuracy.py:18, test_rust_extractor.py:341.
  - Node missing: test_js_modules.py:16. TS bundle missing: test_typescript_native.py:22-24.
  - Rust binary `parsers/rust/target/release/streamrag-parser` missing: test_rust_native.py:18-24,
    test_c_native.py:25, test_cpp_native.py:25.
  - Java: test_java_native.py:18-26 needs `parsers/java/target/parser.jar` (tracked in git) and
    `$JAVA_HOME/bin/java`, where JAVA_HOME defaults to `/opt/homebrew/Cellar/openjdk/25.0.2/...` (line 22).
  - rich missing: test_tui.py:7. mcp missing: test_end_to_end.py:12 (mcp is a hard dependency, pyproject.toml:24).
- Real-process tests:
  - tests/test_end_to_end.py: MCP client -> `python -m streamrag.mcp_server` -> daemon, 250-file project
    (lines 22-38), cold answer complete and edits live (58-74), SIGKILL recovery with a fixed
    `asyncio.sleep(10)` (77-87), restart race (90-102). First two tests re-enable the daemon by stripping
    STREAMRAG_DISABLE_DAEMON from the child env (line 43); the third uses `real_daemon`.
  - tests/test_js_modules.py:18-34 starts the shipped `dist/server.js` on `~/.claude/streamrag/parsers/typescript.sock`
    (inside the temporary home).
  - tests/test_*_native.py start parser daemons on a temp socket.
- "Live MCP integration" (tests/test_live_mcp_integration.py) is not live: `_query_daemon` and `ensure_daemon`
  are patched (lines 25-32, 43-53); the rest drives `StreamRAGDaemon` in-process.
- Regression file for 3.0: tests/test_launch_regressions.py (client leaves a starting daemon's files alone 29-36,
  loads without msgpack 39-43, one unreadable file 46-52, mass change fully read 55-63, buffered edit never
  replaces newer content 66-72, barrel files 75-86, source folders named like build output 89-93, cwd 96-99,
  launcher rebuilds a broken environment 102-115).
- Accuracy regressions inside the suite: tests/test_graph_accuracy.py (14 tests; includes
  `test_random_edits_match_a_fresh_index` at line 163 and `test_caller_indexed_before_target` at 146),
  tests/test_js_modules.py (5 tests).
- Release-consistency tests: tests/test_cli.py:58-66 checks the version in `streamrag/__init__.py`,
  both `.claude-plugin` files and pyproject.toml; test_cli.py:69-74 checks shipped files exist and are executable
  (bin/streamrag, install.sh, scripts/launch.py, dist/server.js, parser.jar).
- Dashboard: tests/test_tui.py, 10 tests over data/layout/scene/picture/views/app (imports at 12-15).

### 1.2 Performance tests
- tests/performance/conftest.py:6-27 defines its own `benchmark` fixture (a `time.time()` context manager with
  `assert_faster_than`). It is not pytest-benchmark.
- tests/performance/fixtures.py:24-54 generates Python files of identical 5-line functions with no imports and no
  calls between files; fixtures.py:86-123 does the same for Rust.
- tests/performance/test_benchmarks.py thresholds: 100 files < 3 s (line 44), 1000 files < 30 s (67), 100 Rust
  files < 3 s (90), single update < 0.1 s (131), 10 updates < 1 s (169), three "queries" < 0.1 s (208, 243, 269),
  tracemalloc peak < 100 MB for 1000 files (306), growth < 10 MB over 100 updates (360).
- Everything goes through `DeltaGraphBridge.process_change` in-process. No daemon, no socket, no
  `resolve_all_edges`, no MCP tool.
- Other timing asserts in the default suite: tests/test_bridge.py:121 (< 10 ms), tests/test_integration.py:90
  (< 500 ms), tests/test_similarity.py:199 (< 50 ms).

### 1.3 Benchmarks
- Accuracy, benchmarks/accuracy/run.py:
  - 10 pinned projects (lines 37-51): 5 Python from PyPI by version, 5 TypeScript by commit. `tuned` flag is True
    for hono and zod (48-50).
  - `fetch` (54-66) downloads into `benchmarks/accuracy/.cache/<name>` (gitignored, .gitignore:41).
  - `truth` (69-76) runs truth_python.py (jedi `goto` on every call node, truth_python.py:49-67) or
    truth_typescript.js (TypeScript checker, lines 49-60) and caches `<name>.json`.
  - `build` (79-87) feeds the reference's file list to a `DeltaGraphBridge`, then `resolve_all_edges`.
  - `streamrag_calls` (90-109) renames callers to the reference's convention; `grep_calls` (112-124) is the
    baseline, Python only (146-148).
  - `score` (127-133) restricts to definitions the reference saw called and drops self-calls.
  - `main` (152-167) moves HOME to a temp folder only when a TypeScript project is chosen (156) and starts the
    TypeScript parser; 4 worker processes.
  - Output is one printed row per project. No file is written, no threshold, no exit code on regression.
- Scale, benchmarks/scale.py: copies a project into a temp HOME (27-31), starts a real daemon, times first index
  (46-47), 30 repeats of `get_callers` (48-50), 10 edit-then-`find_symbol` rounds that fail on a stale answer
  (51-59), and a restart (60-62). Prints four lines. Does not measure memory.
- Agent results, benchmarks/agent/: two JSON files, 72 and 48 runs = 120. Keys `model`, `seed`, `runs`; each run
  has project, name, common, arm, expected, precision, recall, f1, found, cost, turns, tokens, seconds, ended,
  calls, grouped. Three arms (grep, tools, define), 40 runs each. The harness that wrote them,
  `benchmarks/agent/run.py`, exists only on branch `experiment/define-grep` (git ls-tree), together with
  `hooks/scripts/define_grep.py` that its `define` arm needs. Neither is on main or docs/architecture.
- Older material: benchmarks/benchmark_real.py, compare_with_without.py, generate_report.py,
  real_claude_benchmark.py, real_claude_benchmark.sh, analysis/ (historical.py, stats.py), visualization/
  (charts.py, html_dashboard.py, live_monitor.py, markdown_report.py), test_suites/incredible_voice.json,
  BENCHMARK_REPORT.md. 4,818 lines of Python and shell. BENCHMARK_REPORT.md:3-4 labels itself an anecdote from
  February 2026 on an older version.

### 1.4 CI
- .github/workflows/correctness.yml: push/PR to main. Matrix Python 3.10 and 3.14 on ubuntu-latest, Node 20.
  Steps: rebuild the TypeScript bundle and `git diff --exit-code dist`; `HOME=$(mktemp -d) bin/streamrag doctor`;
  `pip install -e ".[dev,ast,parsers]"`; compileall over streamrag, hooks/scripts, scripts; JSON-parse .mcp.json,
  hooks/hooks.json and both plugin files; `pytest tests/test_live_mcp_integration.py`; then
  `pytest tests/ -q -m "not benchmark"`.
- .github/workflows/benchmark.yml: push/PR to main, Python 3.11, `pytest tests/performance/ -v -m benchmark`,
  then a step that only echoes targets.

### 1.5 README claims and where each one rests
| Claim (README.md line) | Backing |
|---|---|
| Accuracy table, 8 held-out projects (89-98) | run.py output, copied by hand. The "Calls" column matches the cached reference files exactly (244, 1016, 680, 1385, 948, 254, 583, 60; checked against .cache/*.json on this machine). P/R/F1 are not stored anywhere in the repo. |
| "never looked at while tuning" (85) | `tuned=False` in run.py:38-47; hono and zod (tuned) are left out of the table. |
| 7-accuracy.png (87) | No script in the repo generates it. |
| Agent table: 16 and 24 runs each, F1 1.00/1.00 and .98/.98, tokens 49k/53k and 70k/69k (105-108) | Recomputed from benchmarks/agent/*.json: random grep 1.000 / 49,072, tools 1.000 / 53,282; frequent grep .982 / 70,437, tools .982 / 69,102. Matches. |
| "In all 40 runs ... never called it" (110) | 288 tool calls recorded: 286 Bash, 2 ToolSearch, 0 `mcp__streamrag__*`. In one tools run (aiohttp RequestHandler.close) the agent ran ToolSearch for `mcp__streamrag__get_callers` twice and then did not call it. |
| "five Python projects above" (103) | The runs cover four: aiohttp 63, werkzeug 30, typer 15, jinja2 12. requests has none. Each set is 8 distinct questions, repeated 2x (random) or 3x (frequent). |
| define arm "used more tokens and was no more accurate" (110-111) | Frequent names: 77,448 tokens vs 70,437, F1 .940 vs .982. Random: 48,638 tokens vs 49,072 (fewer), F1 1.000. |
| SciPy table: 18 s, about 10 ms, under 0.1 s / 1.5 s, 1 to 2 s (115-123) | scale.py prints these four kinds of number; no output is committed. |
| "33 s with the machine busy" (119), "about 320 MB" (123), "100-file project in about two seconds" (125) | No script in the repo produces them. scale.py has no memory measurement. |

## 2. Contracts other modules rely on
1. `python -m pytest tests/ -q` is the one documented gate (CLAUDE.md:22, README.md:170); it must work with only
   `.[dev,ast,parsers]` installed and skip the rest.
2. Tests never touch the real `~/.claude` (CLAUDE.md "Testing"); conftest.py:8-15 enforces it by moving HOME.
3. `STREAMRAG_DISABLE_DAEMON=1` makes `ensure_daemon` return False (asserted at test_launch_regressions.py:34).
   Product code must keep honouring it.
4. `parsers/typescript/dist/server.js` equals a fresh build of its source (correctness.yml step 1, CLAUDE.md).
5. Version equal in four files (test_cli.py:58-66).
6. Shipped files exist and are executable (test_cli.py:69-74).
7. `python benchmarks/accuracy/run.py` after changing extraction or resolution (CLAUDE.md:23); the architecture
   guide links to benchmarks/accuracy (docs/architecture/README.md:120).
8. The reference format `{"files": [...], "calls": [[file, name, caller file, caller], ...]}`
   (truth_python.py:4, truth_typescript.js:3) is consumed by run.py and by the agent harness on the experiment branch
   (run.py there, lines 49-54), which also reads `.cache/<project>/<project>/`.
9. Benchmarks use internal APIs: `DeltaGraphBridge.process_change/resolve_all_edges`, graph accessors
   (run.py:80-109), `ParserDaemonManager.start/stop` (158-167), and the daemon wire protocol: `ping` reply with
   `indexing`, `total`, `edges`; `call_tool` reply with `result`; `shutdown` (scale.py:36-64).
10. Tests reach into private state the product must keep: `bridge._bulk_loading`, `bridge._file_contents`
    (test_graph_accuracy.py:15-24), `daemon._initialized`, `_maybe_auto_init`, `_catch_up_with_disk`,
    `_flush_buffered_change`, `_discover_files`, `_scan_for_file_changes` (test_launch_regressions.py,
    test_live_mcp_integration.py), `bridge._js.export` (test_launch_regressions.py:86), `launch.VENV` etc.

## 3. Problems
P1 (high) README states five Python projects for the agent benchmark; the data has four. See 1.5.
P2 (high) The agent benchmark cannot be reproduced from main: no harness, no define_grep.py. README links "every
   run" to benchmarks/agent (README.md:113), which holds only results.
P3 (high) Three published numbers have no producing script: 320 MB, 33 s busy, 100 files in 2 s. The CI memory
   test asserts < 100 MB on synthetic files (test_benchmarks.py:306), a different quantity (tracemalloc peak of
   the bridge, not process memory of a daemon) that reads as if it contradicted the README.
P4 (high) Accuracy has no regression gate. run.py prints and exits 0; no baseline file; CI never runs it. The
   README table is hand-copied.
P5 (high) Behaviours the architecture guide states are untested: the BREAKING note (source daemon.py:939-941,
   hooks/scripts/on_file_change.py:135; `grep -ri breaking tests` returns nothing), and therefore the
   delete-vs-rename asymmetry; the 20,000-file cap and its notice (daemon.py:478-481, mcp_server.py:176; no test
   mentions STREAMRAG_MAX_FILES; test_auto_init.py:48-62 only tests the `max_files` argument); the 1 MB skip
   (daemon.py:526); idle shutdown (daemon.py:672); "still reading" answers after 10 s; `mcp_tools/host.py` has no
   direct test (only reached through test_end_to_end).
P6 (medium) Native parser tests for Rust, C and C++ never run in CI: the binary is not built by either workflow
   and the tests skip when it is absent (test_rust_native.py:22-24). Java runs only if the runner exports
   JAVA_HOME; the default is a macOS Homebrew path (test_java_native.py:22). A skipped module is reported as
   success. There is also no check that parser.jar matches its source, unlike the TypeScript bundle.
P7 (medium) Two pytest configurations; the one in pyproject.toml is silently ignored. See 1.1.
P8 (medium) benchmark.yml is not a regression check: fixed wall-clock limits on a shared runner; its echo says
   "Parse 1000 files: <15s" while the test allows 30 s (test_benchmarks.py:67); "queries" time a dict lookup
   (`get_incoming_edges`, line 206), not a tool call; the generated code has no calls, so resolution is never
   timed; the path is not the daemon's first-index path.
P9 (medium) Timing asserts in the default suite (test_bridge.py:121 < 10 ms; test_integration.py:90;
   test_similarity.py:199) can fail on a busy machine for reasons unrelated to the change.
P10 (medium) Tests for unused code are a large share and nothing marks them: test_hooks.py (TestPreReadContext at
   115 and classes for pre_explore_redirect and pre_user_prompt), test_gated_prompt_hook.py,
   test_gated_read_hook.py, test_injection_gate.py, five test_embedding_*.py, tests/v2/test_versioned_graph.py,
   test_daemon_sessions.py, test_bridge_node_finder.py, test_bridge_edge_creator.py, test_bridge_edge_resolver.py.
   A green suite says nothing about whether these parts are reachable.
P11 (medium) `test_live_mcp_integration.py` is mocked, is named "live", and is run twice in CI (its own step and
   again in the full run).
P12 (medium) conftest symlinks the real model cache into the temporary home (conftest.py:13-15). Anything that
   writes under `~/.claude/streamrag/models` during tests writes to the developer's real folder, which is the one
   thing the testing rule forbids.
P13 (medium) run.py cache is keyed by project name only: `fetch` checks that the folder exists (57) and `truth`
   that `<name>.json` exists (72). Changing a pinned version or the truth scripts silently reuses old data. On
   this machine the five TypeScript cache entries are symlinks into a scratch folder, so the cache is already not
   what `fetch` would create.
P14 (medium) run.py changes HOME only for TypeScript runs (156) and never removes the temp folder; a TS project
   whose parser dies mid-run falls back to regex and reports lower numbers with no warning, because nothing checks
   which extractor answered.
P15 (low) 4,818 lines of older benchmark code: hard-coded `/Users/krrish/...` paths
   (real_claude_benchmark.py:29, .sh:15, BENCHMARK_REPORT.md:7-9), matplotlib needed by visualization/charts.py
   but in no extra (pyproject.toml:32-36), BENCHMARK_REPORT.md embeds images from `results/`, which is gitignored
   (.gitignore:17) and absent, so its images are broken.
P16 (low) macOS-only leftovers in tests: `DYLD_LIBRARY_PATH` and an env without HOME (test_rust_native.py:32-35,
   test_c_native.py:34, test_cpp_native.py:34). README says macOS is supported, CI runs Linux only.
P17 (low) No coverage tool (pytest-cov is not in `dev`, pyproject.toml:33), no lint or type check in CI.
P18 (low) test_end_to_end.py:84 sleeps a fixed 10 s; `e2e` marker declared, unused; `integration` not excluded
   anywhere, so the default run spawns real daemons.
P19 (low) Small agent-benchmark sample: 16 distinct questions in total, one model, one seed, one question shape.
   The README says so only partly ("We have not tested larger projects, real edits, or whole-project questions").
P20 (low) `hooks/scripts/on_file_change.py.v3.bak` is tracked and compiled by CI's compileall? No: compileall only
   takes .py; the file is simply dead weight. `tests/performance/fixtures.py:58` keeps an alias "for backwards
   compatibility" used only by the same test file.
P21 (low) scale.py: `reply["indexing"]` assumes the key (line 37); requires three positional arguments with no
   usage message (69); writes Python into the chosen file, so it only works for Python projects (54).

## 4. Ambiguities (each with options and a recommendation)
A1 What is the release gate? Options: (a) pytest only, as today; (b) pytest + accuracy thresholds + scale
   smoke; (c) pytest in PRs, accuracy and scale nightly/on demand with committed results. Recommend (c).
A2 Where do published numbers live? Options: (a) hand-copied into README; (b) committed result files
   (`benchmarks/results/<name>.json`) that the README table is generated from or checked against. Recommend (b).
A3 Agent harness: (a) keep on the experiment branch; (b) bring run.py to main with the `define` arm removed or
   optional; (c) drop the agent results. Recommend (b): the tools-vs-grep comparison is the claim the positioning
   rests on.
A4 Older benchmark scripts: (a) keep; (b) delete all but BENCHMARK_REPORT.md; (c) delete all including the
   report. Recommend (c) or keep only the report text without images; git history keeps the rest.
A5 Tests of unused code: follows the owning module's decision. Options: (a) keep and mark `dormant`;
   (b) delete with the code; (c) keep unmarked. Recommend: whatever is removed takes its tests with it; whatever
   is kept for finishing gets a `dormant` marker and a test that it is unreachable/reachable as intended.
A6 Which pytest config is real? pytest.ini or pyproject. Recommend pyproject only; delete pytest.ini.
A7 Are benchmarks excluded by default? Today yes via addopts. And `integration`? Today included. Recommend:
   default run = unit + integration (real daemon), `benchmark` opt-in, `slow` stays.
A8 Performance in CI: (a) absolute thresholds (today); (b) relative to a baseline on the same runner;
   (c) no CI gate, only scale.py locally with committed output. Recommend (c) plus a loose smoke limit (10x
   headroom) to catch accidental quadratic behaviour.
A9 Memory figure: tracemalloc peak of the bridge, or RSS of the daemon? Recommend daemon RSS measured by
   scale.py (psutil is already a dependency, pyproject.toml:24), and delete the 100 MB assertion or rename it.
A10 Native parsers in CI: (a) accept skips; (b) build Rust and use Java in CI and fail when a native test
   is skipped. Recommend (b) with a `--strict-native` style env var (e.g. STREAMRAG_REQUIRE_NATIVE=1 turns skip
   into failure).
A11 Is the Java jar verified against source like the TS bundle? Recommend yes, or stop tracking it.
A12 Supported platforms vs tested: README says macOS and Linux; CI is Linux. Options: add macos-latest, or say
   "tested on Linux". Recommend one macOS job on one Python version.
A13 Python versions: 3.10 and 3.14 only. Keep ends-only (recommended) or the full range.
A14 May tests touch the real home at all (model cache symlink)? Recommend: read-only use via an explicit
   `STREAMRAG_MODEL_CACHE` env var instead of a symlink, or drop it if embeddings are removed.
A15 Who owns the truth format and the cache? Recommend: accuracy/ owns it; cache key = name + version +
   hash of the truth script; agent harness imports the loader instead of re-reading files.
A16 Tuned vs held-out: is a held-out project allowed to become tuned once someone debugs with it? Recommend: write
   the rule in run.py's docstring: the flag flips permanently and the README table drops it.
A17 Grep baseline for TypeScript: absent. Recommend leaving it out and saying so, or adding the same regex baseline.
A18 Coverage target: global rules say 80%; nothing measures it. Recommend measure first (pytest-cov in dev,
   report only), then set a floor from the measured value.
A19 Untested documented behaviours (BREAKING, caps, idle exit, syntax-error file): are they contracts? Recommend:
   every row of "Limits and failures" and every numbered step in the guide gets one named test.
A20 Timing asserts in unit tests: keep, loosen, or move to `benchmark`. Recommend move.
A21 Should `test_live_mcp_integration.py` keep its name and separate CI step? Recommend rename to
   test_mcp_snapshot.py and drop the step; let test_end_to_end be the live one.
A22 Benchmarks import private internals. Recommend scale.py stays on the wire protocol; run.py uses one public
   `index_files(files) -> graph` helper.

## 5. Upgrades
U1 (small) Fix README: four projects, or rerun with requests included; state 8 questions x repeats.
U2 (small) One pytest config; remove `e2e`; move timing asserts under `benchmark`.
U3 (medium) run.py writes `benchmarks/results/accuracy.json` and takes `--check` to compare with the committed
   baseline (fail on F1 drop > .01). README table generated from it.
U4 (small) scale.py records RSS and writes JSON; add the 100-file case.
U5 (medium) Bring the agent harness to main; version the result schema.
U6 (medium) Contract tests for the guide: BREAKING on delete, none on rename, file cap notice, 1 MB skip, idle
   exit, syntax-error file kept, home-folder refusal, daemon restart.
U7 (medium) CI: build Rust parser (cached), set up Java, fail on unexpected skips; add macOS job.
U8 (small) Delete older benchmark scripts and the .bak hook.
U9 (small) pytest-cov, report-only at first.
U10 (small) `dormant` marker for tests of unreachable code until owners decide.
U11 (small) Replace the fixed 10 s sleep with polling; cache key fix in run.py.
