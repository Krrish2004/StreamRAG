# Phase 17: Guide

Repository: <repo>. Order of work, item 17: "**Guide.** D-48. Redraw the Sculta figures
(`target`, `compaction`, and the figures of README that changed), remove the expected-failure marks, and run every 'Done
when' check on this page." Governing decisions: D-48 (the `paper/` folder), D-43 (guide), D-42 (contract tests), and every
"Done when" of D-01 to D-48. Read `docs/architecture/decisions.md` first; where this plan and it differ, it wins.

Three packages, built at the same time in one working copy. No file is in two of them.

- **P17-a** figures: `docs/architecture/figures/` only.
- **P17-b** text: the guide pages, root README, SETUP, CLAUDE, CHANGELOG, and D-48 (`paper/README.md` with its test).
- **P17-c** audit: expected-failure marks, `tests/test_decisions.py`, `decisions.md`, and every repair in code or tests.

Ownership rules, because the audit cannot know its repairs in advance:

- Everything under `streamrag/ hooks/ scripts/ bin/ tests/ benchmarks/ commands/ skills/ agents/ parsers/ .github/
  .claude-plugin/`, plus `install.sh`, `.mcp.json`, `pyproject.toml`, `requirements.lock`, `docs/architecture/decisions.md`
  and `docs/architecture/register.py`, belongs to P17-c. One exception: `tests/test_paper_record.py` (new) is P17-b's.
  P17-a and P17-b report a problem in that area; they do not edit it.
- P17-c never edits a guide page, README, SETUP, CLAUDE, CHANGELOG, `paper/` or a figure. It reports a wrong sentence to P17-b.
- The figure names and picture descriptions under "Frozen descriptions" are the contract between P17-a and P17-b.
- While the three are at work, link and figure tests fail for short moments. Judge the whole suite after all three landed.

State relied on (find things by name; no line number here is meant for the code of phase 16):

- `tests/test_contracts.py` and `tests/contract_kit.py`; `tests/test_guide.py` (tool, limits, settings and "Contract tests"
  tables, links, figure files, notes files); `docs/architecture/register.py` (prints `150 unique ids`).
- Phase 10 wrote `benchmarks/results/hook_note.json` and linked it from D-23. **Read its `passed` first: it decides the
  hook wording in all three packages.** A missing file means the check was not run; it does not mean `passed: false`.
- Phase 14 described the summary format in `modules/dashboard.md`; there is no `modules/summary-format.md` and no
  `docs/architecture/checks/`.
- Phase 16 wrote `tests/test_published_numbers.py`. The paid agent run was not made; `agent.json` was built from old runs.
- Earlier phases removed marks and moved parts of the module pages from "Target design" to "Today". Expect leftovers.

`python` is not on PATH here. Use the project's test environment, written `$PY`
(`.venv/bin/python` during planning; it also has Pillow). Never install into the
system Python. Never run `git stash`, `checkout`, `clean` or `restore` in the shared copy.

---

## P17-a: Figures of the design as built

**Decision text.** D-43: "Figures are modelled in Sculta, one file per figure in `docs/architecture/figures/scenes/`, and
built by `docs/architecture/figures/build.py`, light and dark per figure." "`README.md` and `modules/` describe the code as
built." Done when: "`python docs/architecture/figures/build.py` regenerates every figure the guide references", and
"`python docs/architecture/figures/build.py m-daemon system` [...] exits 0".

**Drafts.** `docs/plans/2026-12-26-target-architecture/figure-drafts/` holds drafts from before the
decisions were amended. They are safe for `system question edit parsing dashboard`, usable with a correction for
`resolution` and `lifecycle` (below), and **stale for every `m-*` scene: start those from the repository's file.**

**Files**, all under `docs/architecture/figures/`. Each scene also means `<name>-dark.webp` and `<name>-light.webp`.

| Action | Scenes |
|---|---|
| Rewrite from the draft | `system question edit resolution parsing lifecycle dashboard` |
| Remove the "deleted" part, fix the docstring | `m-dashboard m-hooks-context m-language-extractors m-launch-cli m-mcp-tools m-native-parsers m-python-extraction m-quality` |
| Docstring only ("Target ..." goes), rebuild | `m-daemon m-graph-model m-mcp-server m-name-resolution m-storage m-update-pipeline` |
| Redraw from the built code (item 17) | `target compaction` |
| Rebuild only | `model shapes` |
| Delete with both pictures | `m-v2-engine` |

`build.py`, `kit.py` and `README.md` there change only if a step below needs it.

**Steps.**

1. **Read the code behind each figure before drawing it.** The picture follows the code. Check: the order of the rules in
   `streamrag/bridge/resolve.py`; `RELINK_BUDGET`, the journal size, the idle time and the save interval where a note
   prints them; the limits in `streamrag/overview.py` (160 files, 260 links); `passed` in `hook_note.json`.
2. **README figures.** Two corrections to the drafts:
   - `lifecycle`: D-20 and D-10 open the socket **before** the saved state is read. The order is Take the lock, Listen,
     Load, Index, Serve, Save and exit. The draft (and today's picture) has Load before Listen.
   - `resolution`: station "Only one" says "one candidate,\nsame family" (D-33, D-38: C and C++ are one family). Its order
     (same file, import, base class, type, convention, only one, no link) must equal `m-name-resolution`.
3. **`m-*` figures with a deleted part.** Remove the `ghost`, its `cross` and its label, then the free space:
   - `m-dashboard`: the "Removed" group at `(4.5, 5.2)`. Keep "at most 160 files, 260 links".
   - `m-hooks-context`: the three ghosts, the cross and "Deleted"; `{"height": 430, "scale": 0.86, "shift": (0, -55)}`.
     "once the D-23 check passed" becomes "with the edit result". Keep "newest entry, 5 s old at most".
   - `m-language-extractors`: the "Regex tier" group; height 600.
   - `m-launch-cli`: the "Removed" group; `{"height": 560, "shift": (10, 0)}`. Keep the note with the interpreter location.
   - `m-mcp-tools`: the "Removed" group; `{"height": 640, "shift": (20, 10)}`. Shorten the two table arrows as in the draft.
   - `m-native-parsers`: the back row of three; height 520. Keep "when the child is not running".
   - `m-python-extraction`: the "Deleted" group only. Keep the `unsupported` branch and `extract_python`.
   - `m-quality`: the cross and "Hand-copied numbers". Keep "Contract tests table" and "run and committed by a person".
   Heights are starting values from the drafts, not tested with today's labels.
4. **`target` and `compaction`.** Compare each object and note with the built code and redraw what differs; a figure that
   is already true is only rebuilt. `target`: "The target: every process" in the docstring becomes "Every process". Both
   descriptions stand in `decisions.md`: if a picture changes what its description says, tell P17-c, who edits that text.
   `compaction` should show `epoch` beside `base_revision` and `seen_revision` when it fits; the table under it lists all three.
5. **When `hook_note.json` says `passed: false`** (hook, script and `notify_change` are deleted): remove "Edit hook" from
   `target` and `m-daemon`, "hook notes" from `compaction`, and draw `m-hooks-context` as four stations: a file changes on
   disk, daemon ingests it, journal holds the breaking entry, the next answer carries `broken_callers`. Tell P17-b and P17-c.
6. Build everything. Move a refused label; never raise `OVERLAP` in `kit.py`.
7. **Open every rebuilt picture in both themes and look**: arrows point at what they mean, nothing hides, text is
   readable at half size. The build cannot check this.
8. `figures/README.md`: `ghost` stays in the object table (`shapes` draws it). Remove the `__pycache__` folders that
   `build.py` leaves in `figures/`.

**Traps.** Pictures change by a few bytes on every build; do not change the Sculta (0.4.8-dev) or Pillow version in between.
`system-*.webp` is also shown in the root README. In `row()` figures a note is at most two lines of about 20 characters.

**Done when.**

- `$PY docs/architecture/figures/build.py` exits 0 with no `FAILED` line, and so does `build.py m-daemon system`.
- `ls docs/architecture/figures/m-v2-engine-*.webp docs/architecture/figures/scenes/m-v2-engine.py` fails for each path.
- `grep -rniE "target:|target design|the target|Rust binary|JVM|deleted|removed|Sculta" docs/architecture/figures/scenes` is empty.
- `grep -rln "ghost(" docs/architecture/figures/scenes` prints only `shapes.py`.
- after P17-b landed, `$PY -m pytest tests/test_guide.py -q` passes.

### Frozen descriptions (`alt` text; P17-b pastes these)

If the code differs from one of these, P17-a tells P17-b and both change together. Words in [brackets] go when the hook check failed.

Guide `README.md`:

| Figure | alt |
|---|---|
| system | Claude Code, Codex and Antigravity CLI each talk to their own proxy, which holds no graph. The proxies and the dashboard connect to one daemon per project. The daemon reads the project from disk, runs the TypeScript parser as its child process and saves its graph. |
| question | Six steps. The agent asks who calls send, the proxy passes it to the daemon, the daemon looks for changed files on disk, reads only those, runs the tool next to the graph, and answers with any notices first, then callers with file and line. |
| edit | Six steps. A file is saved and only the new text is parsed, the result is compared with the nodes the graph holds, a gate asks whether the meaning changed, the change is applied in one step with a new revision, the file's names are linked, and other files that mention a changed name are linked again. |
| model | unchanged |
| resolution | Seven descending steps, each tried when the one before fails: same file, import, base class, type, convention, a single candidate in the same language family, and no link. Confidence falls from high to medium to low to none. |
| parsing | Python uses its own ast module. TypeScript and JavaScript use the TypeScript compiler, with tree-sitter when Node.js is not available. Rust, C, C++ and Java use tree-sitter. |
| lifecycle | Six stages. Take a lock, start listening, load the saved graph if this version wrote it, index files whose hash is different, serve requests, then save and exit after an hour without requests. |
| dashboard | Five stages. A summary arrives from the daemon, layout pulls linked files together, scene draws them in 3D with the built-in renderer, picture turns the image into characters, and views and app draw the terminal screen. |

Root `README.md`, `system`: "Each agent talks to its own proxy. The proxies and the dashboard share one daemon per
project, which holds the live graph."

Module pages keep the present text with these edits:

| Page | Edit |
|---|---|
| all fourteen | drop the opening "Target design." / "The target design." and its variants (", not today's code", ", which is not built") |
| dashboard | drop the last sentence ("A crossed-out box ...") |
| hooks-context | starts "Six steps."; ends "and the model reads it with the edit result." |
| language-extractors | drop the last sentence (regex tier) |
| launch-cli | drop the last sentence (pip script, `python -m`, `:-.`) |
| mcp-tools | drop the last sentence ("Running tools in the proxy ...") |
| native-parsers | drop the last sentence (sockets, Rust binary, JVM parser) |
| python-extraction | drop the last sentence (ShadowAST, SemanticPath) |
| quality | "Numbers copied by hand are removed, and each row" becomes "Each row" |
| daemon | [", the catch-up before a question and the edit hook"] becomes "and the catch-up before a question", and "Four" becomes "Three", when the hook check failed |

---

## P17-b: The guide describes the code as built, and `paper/` is labelled

**Decision text (D-48).** "`paper/` is the research paper written for StreamRAG 2 and is kept unchanged as a dated record. No
file under `paper/` is edited when the code changes, and its diagram scripts are not run by any test or build.
`paper/README.md` gets one first paragraph: the folder describes StreamRAG 2 as of commit `6970194f` (21 February 2026), the
design it shows (hook-injected context, the v2 engine, adaptive debouncing) was removed by D-22, D-23 and D-25, its numbers
are not maintained, and `docs/architecture/` describes the current code. Nothing in `README.md`, `SETUP.md`, `CLAUDE.md`, the
prompts or the manifests cites a figure or a number from `paper/`."

**Decision text (D-43).** "`README.md` and `modules/` describe the code as built [...]; the README section 'Code that nothing
uses yet' is deleted once D-22 is built. [...] Four tables in the guide are checked by tests: the tool table; the limits table;
the settings table; and a new 'Contract tests' table in `docs/architecture/README.md` with one row for every limits row, every
numbered step and every bullet of 'How names become links'. [...] two more rows, one for the paragraph after the bullets [...]
and one for the paragraph 'The `BREAKING` note'." "`CLAUDE.md`'s layout table is updated to the new module names."

**Files.** Create `tests/test_paper_record.py`. Modify `paper/README.md`, `docs/architecture/README.md`,
`docs/architecture/modules/{daemon,dashboard,graph-model,hooks-context,language-extractors,launch-cli,mcp-server,mcp-tools,
name-resolution,native-parsers,python-extraction,quality,storage,update-pipeline,v2-engine}.md`, `README.md`, `SETUP.md`,
`CLAUDE.md`, `CHANGELOG.md`. No other file under `paper/`. Not `decisions.md` and nothing under `figures/`.

**Test first: `tests/test_paper_record.py`.**

1. The first paragraph after the title of `paper/README.md` contains `6970194f`, `21 February 2026`, `StreamRAG 2`, `D-22`,
   `D-23`, `D-25` and `docs/architecture`.
2. No text file among `README.md`, `SETUP.md`, `CLAUDE.md`, `skills/`, `commands/`, `agents/`, `.claude-plugin/` contains `paper/`.
3. No file under `tests/`, `scripts/`, `.github/` or `docs/architecture/figures/` other than this test names
   `diagram_exports`.

Do not compare with commit `2085e5f3` in the test: CI checks out one commit only. That check is a command under "Done when".

**Steps.**

1. **`paper/README.md`.** Insert the paragraph between the title and "## Paper Details". Change nothing else, also where the
   file is out of date (it names files that do not exist): it is a record.
2. **Read the code, not the old text.** For each page open the modules it names and correct every statement.
3. **Module pages, one shape.** What it is and the figure; "How it works" (was "Today"); "Contracts"; "Failure behaviour" as
   `Situation | What happens`; "Limits"; "Questions settled" (keep: it maps the register ids to decisions); "How to check".
   Delete "Target design" and "Problems". A problem that is still true moves into the behaviour or limits text as a plain
   fact; report it if it contradicts a decision. Replace line numbers of 3.0.0 by a file and a function. In "How to check"
   drop "All of them fail today" and the check boxes: keep the list as the commands a reader runs. Pages get shorter.
   Keep a measured number together with the command that repeats it (D-43).
4. **`v2-engine.md` stays as a record of about 15 lines, without a figure.** The register and the "Affects" lists use the id
   `v2-engine`, `register.py` requires a page per id, and D-43 counts fifteen pages. It says: the package was removed (D-22);
   the revision and the journal, relinking, `ingest` and `ChangeSet` do the four jobs that remained, with links to
   `daemon.md` and `update-pipeline.md`; zones and the stabilizer have no successor. Keep "Questions settled".
5. **`docs/architecture/README.md`**, section by section (names as at version 3.0.0):
   - Introduction: not "as it is today, in version 3.0.0"; name the current version. Drop the promise of a line number per statement.
   - "How this guide is organised": fifteen rows, with new descriptions where the module changed (15 tools, no regex, one
     helper process, one hook, the `v2-engine` page is a record). Keep the link to `decisions.md` and the sentence
     "Nothing in it is built unless a decision says "Built"."; call that page "the design record", not "the target design".
   - "Overview": Launcher, Proxy, Daemon, TypeScript parser, Edit hook, Dashboard, with real module names; protocol 1,
     `paths.py`, `ipc.py`; `bin/streamrag` is the entry point and the hook the one exception (D-01).
   - "What happens when an agent asks": the proxy connects at start and forwards one call at a time (D-44), one 60 s
     deadline, notices first, partial answers. No fallback bullet.
   - "What happens when a file changes": **keep six numbered steps with the meaning they have now**, because the tests
     `test_edit_step_<n>_*` are bound to the numbers. Describe extract, compare with stored nodes, plan then apply, link,
     relink with its budget. One `ingest` for every source. "The `BREAKING` note": deletion, rename and file removal alike
     (D-24), the hook [when registered] and the `broken_callers` notice. An updated graph equals a rebuilt one (D-31).
   - "The graph": `via` on each link; one node per file, kind and name with `definitions`; the state file is the daemon's cache
     with a stamp and an epoch.
   - "How names become links": the ordered rules of D-33 with `via` and confidence; what is external; the end of the search
     at an import. Every bullet keeps a row in "Contract tests".
   - "Parsers": D-37's table; adding a language is a row in `languages/table.py` plus an extractor.
   - "The life of a daemon": lock, listen, load, index; the four states and the retries of D-20. Delete "more than 24 hours".
   - "Dashboard": the built-in renderer; an open dashboard keeps its daemon alive (D-40).
   - "Limits and failures" and "Contract tests": keep the format their tests parse; read `tests/test_guide.py` first.
   - Delete "Code that nothing uses yet" and its entry in the contents line. "Source map": every path exists.
6. **Pictures.** Paste the frozen descriptions. Remove the picture block of `m-v2-engine`.
7. **Root `README.md`.** The `system` description; environments are in `~/.claude/streamrag/venvs/`; only `install.sh` as the
   install route (D-04); 15 tools, no `ask_graph`; no Sculta anywhere in the file; C, C++, Rust and Java use tree-sitter;
   `streamrag uninstall`, `stop`, `reindex`; `pip install -e ".[dev]"`; the hook sentence true to `hook_note.json`. Earlier
   phases should have done most of these: verify. Never change a benchmark number: a test compares them with the JSON files.
8. **`SETUP.md`.** The settings table holds exactly the nine variables of D-02: `STREAMRAG_STATE_DIR`, `STREAMRAG_MAX_FILES`,
   `STREAMRAG_IDLE_SECONDS`, `STREAMRAG_DISABLE_DAEMON`, `STREAMRAG_TOOL_TIMEOUT`, `STREAMRAG_PYTHON`, `STREAMRAG_HOME`,
   `STREAMRAG_SOURCE`, `STREAMRAG_REF`. A wheel install is unsupported (D-01); submodules are not indexed (D-19); "Building the
   parsers" is TypeScript only.
9. **`CLAUDE.md`.** Layout table with the built module names; replace the whole part "Architecture: Language Extractors" by
   D-37's table in a few lines. Keep the lines on testing, version equality and `npm run build`.
10. **`CHANGELOG.md`.** One readable entry that says what a user notices, not a list of phases. Do not raise the version.
11. Leftovers: `grep -rnE "daemon_client|_original|processor\.py|query_graph|ask_graph|PreCompact|pre_compact|embeddings|gating|shadow|regex|parsers/(rust|java)|\.sock|16 tools|Target design|not built" docs/architecture/README.md docs/architecture/modules README.md SETUP.md CLAUDE.md`.
    Each hit is wrong or a deliberate statement about what does not exist. `daemon_<id>.sock` is the real socket.

**Traps.**

- In "Failure behaviour" the "Today" column is false now, and the "Target design" column is a plan. Check each row in the code.
- `docs/internal`, `docs/plans`, `docs/launch`, `docs/company.md` and the rest of `paper/` are dated records. Leave them.
- Do not reintroduce the four sentences D-43 forbids: "no guessing between files", "only moves line numbers", "keeps its last
  good version", "falls back to the last saved graph", even where they are now true.
- Write no claim that agents use the tools more unless `benchmarks/results/agent.json` shows it, and no benchmark number in the
  guide (`tests/test_published_numbers.py`).
- If a table must change shape, tell P17-c, who owns `tests/test_guide.py`.
- `assets/gallery/*.png` and the demo video show the old dashboard. Not in this phase; report it.

**Done when.**

- `$PY -m pytest tests/test_paper_record.py tests/test_guide.py tests/test_published_numbers.py -q` passes (after P17-a landed).
- `grep -c "docs/architecture" paper/README.md` prints at least 1; `git diff --stat 2085e5f3 -- paper` lists `paper/README.md` only;
  `grep -rn "paper/" README.md SETUP.md CLAUDE.md skills commands agents .claude-plugin` is empty.
- `grep -rnE "Target design|target design|not built" docs/architecture/README.md docs/architecture/modules` is empty.
- `grep -n "Code that nothing uses yet\|no guessing between files\|only moves line numbers\|keeps its last good version\|falls back to the last saved graph" docs/architecture/README.md` is empty.
- `grep -rn "m-v2-engine" docs/architecture/README.md docs/architecture/modules` is empty; `$PY docs/architecture/register.py` prints `150 unique ids`.
- `grep -ni sculta README.md SETUP.md` is empty, and every path in the README source map and the `CLAUDE.md` layout table exists.

---

## P17-c: Expected-failure marks and every "Done when" check

**Decision text.** Order of work 17: "remove the expected-failure marks, and run every 'Done when' check on this page." D-42:
"Every test of deleted code is deleted in the same change"; "`python -m pytest tests/test_contracts.py -q` passes"; "No
collected test imports a deleted module." The page itself: "Nothing on this page is built unless a decision says 'Built'."

**Files.** Create `tests/test_decisions.py` and `docs/architecture/done_when.json`. Modify `tests/test_contracts.py` and
`docs/architecture/decisions.md`. Marks may also be left in other test files (for example `tests/test_launch_paths.py` and
the notice table test of D-08), and repairs may touch any file of the area at the top. List each one in your report.

**Steps.**

1. **Marks.** `grep -rnE "mark\.xfail|xfail\(|expectedFailure" tests`. The phase 1 marks are not strict, so a passing test is not reported:
   run each with `--runxfail`. If it passes, remove the mark, and the helper `later(...)` with the last one. If it fails,
   the behaviour is missing: repair the code, then remove the mark. Never delete the test, weaken it or turn it into a skip.
2. **`tests/test_decisions.py`, first.** It holds the static checks, so they stay true after this phase. One parametrised case
   per row, the id starts with the decision, a failure prints `file:line`. The rows live in
   `docs/architecture/done_when.json`, **not in the test**: several greps (D-06, D-12, D-22, D-39, D-42) also search `tests/`
   and would find their own patterns. Search with `pathlib` and `re` over
   `git ls-files --cached --others --exclude-standard`, so stale `__pycache__` files do not match. Do not import
   `streamrag`. Leave out a row an earlier phase already has as a test, and name that test in the row's `held_by` field.

   Paths that must not exist (a folder: no listed file under it):

   ```text
   D-06  streamrag/daemon_client.py
   D-12  scripts/{query_graph,init_graph,dump_graph}.py  streamrag/{smart_query,formatting,classify,errors}.py
         streamrag/mcp_tools/{smart,subprocess_search}.py  streamrag/agent
   D-14  streamrag/mcp_tools/native.py
   D-21  streamrag/daemon.py
   D-22  streamrag/{v2,gating,embeddings}  rust  *.bak  hooks/scripts/pre_{read_context,explore_redirect,user_prompt,compact}.py
   D-32  streamrag/workspace.py  tests/test_workspace.py
   D-33  streamrag/similarity.py  streamrag/convention_resolvers.py
   D-36  streamrag/extractor.py
   D-37  streamrag/languages/{regex_base,typescript,javascript,react,rust,c,cpp,java}.py  parsers/rust  parsers/java
         streamrag/parsers/{manager,bridge,wrapper}.py
   D-40  streamrag/tui/{png,data}.py
   D-41  tests/performance  assets/gallery/7-accuracy.png
   D-42  pytest.ini  tests/test_live_mcp_integration.py  benchmarks/{benchmark_real,compare_with_without,generate_report}.py
         benchmarks/real_claude_benchmark.{py,sh}  benchmarks/BENCHMARK_REPORT.md  benchmarks/{analysis,visualization,test_suites}
   ```

   Exact contents: `streamrag/daemon` holds the seven files of D-21, `streamrag/bridge` the seven of D-27. Line limits: 800 in
   both folders, `streamrag/graph.py` under 400 (D-35), the hook script under 60 when it exists (D-23).

   Patterns that must not match, as `decision :: where :: regex :: only allowed in`:

   ```text
   D-01 :: streamrag/mcp_server.py :: __main__|def main
   D-01 :: pyproject.toml :: project\.scripts
   D-01 :: .mcp.json :: :-
   D-02 :: streamrag hooks scripts *.py :: hexdigest\(\)\[:12\] :: streamrag/paths.py
   D-02 :: streamrag hooks scripts *.py :: \.claude/streamrag :: streamrag/paths.py scripts/launch.py
   D-02 :: streamrag hooks scripts *.py :: get_pid_path
   D-03 :: scripts/launch.py :: --clear
   D-03 :: streamrag *.py :: _daemon_python|venv/bin/python
   D-04 :: install.sh :: git.*pull|\|\| true
   D-04 :: README.md :: plugin marketplace add Krrish2004
   D-06 :: streamrag hooks scripts benchmarks tests :: daemon_client
   D-06 :: streamrag/mcp_server.py streamrag/tui streamrag/cli.py :: socket\.
   D-07 :: streamrag/mcp_server.py :: load_project_state|deserialize_graph|DeltaGraphBridge|StreamRAGMCPServer|_StatusAwareApp
   D-07 :: streamrag :: get_graph_snapshot
   D-08 :: streamrag :: status_notice|_last_ping
   D-09 :: streamrag/mcp_server.py :: time\.sleep
   D-10 :: streamrag/mcp_tools :: subprocess|os\.walk
   D-10 :: streamrag/mcp_tools :: open\(|os\.stat|os\.listdir|os\.scandir :: streamrag/mcp_tools/snippets.py
   D-11 :: streamrag/mcp_tools :: _ensure_graph_loaded|_query_daemon|Error in |graph\._|bridge\._|dispatch\(
   D-11 :: streamrag :: register_all_tools|_Collector|call_in_daemon|_ping_daemon
   D-12 :: streamrag hooks scripts commands skills agents :: ask_graph|query_graph|execute_query|tool_search|native_code_search
   D-12 :: streamrag hooks scripts tests :: streamrag.classify|streamrag.smart_query|streamrag.formatting|streamrag.errors|streamrag.agent
   D-13 :: streamrag skills commands agents .claude-plugin (any case) :: instead of grep|replace grep|RECOMMENDED|answered in milliseconds
   D-13 :: streamrag bin scripts :: write-docs
   D-14 :: streamrag/mcp_tools :: call site|_file_cache|clear_cache|os\.path\.isfile
   D-15 :: streamrag/mcp_tools/{analysis,navigation}.py :: \(none\)" not in|\[:10\]|\[:5\]|min\(matches
   D-16 :: streamrag/mcp_tools :: \[:30\]|\[:50\]|\[:20\]|max_files
   D-18 :: streamrag :: _apply_content|_process_file_change|_graph_revision|\._session_changes|get_session_changes|DebounceTier|_debounce_
   D-20 :: streamrag :: _maybe_auto_init|parser_off
   D-21 :: streamrag/daemon :: CLAUDE_PLUGIN_ROOT
   D-22 :: streamrag :: _propagat|"propagation"|_op_log|_last_batch|_versioned|_hierarchical|_re_parse_file|renamed_from|_context_stabilizer|_session_manager|_enable_v2|_embedding_index|_is_process_alive|MAX_BATCH_SIZE|LARGE_GRAPH_
   D-22 :: streamrag hooks scripts tests :: streamrag\.v2|streamrag\.gating|streamrag\.embeddings
   D-24 :: streamrag hooks :: renamed_from|had_callers
   D-25 :: streamrag hooks :: get_compact_summary|PreCompact|SessionStart
   D-27 :: streamrag benchmarks :: get_affected_files|get_module_exports|note_local_package|process_change|resolve_all_edges
   D-27 :: streamrag :: bridge\._[a-z] :: streamrag/bridge/
   D-28 :: streamrag :: old_content|file_contents|_refresh_line_numbers|_generate_node_id
   D-29 :: streamrag :: MAX_FILE_BYTES|ShadowAST|shadow_fallback
   D-32 :: streamrag :: workspace import|WORKSPACE_MANIFEST_FILES
   D-33 :: streamrag :: STDLIB_MODULES|KNOWN_EXTERNAL_PACKAGES|local_packages|_last_confidence
   D-34 :: streamrag/graph.py :: def get_node_by_name|def query\(|def traverse|def is_reachable|def get_callers_of|def snapshot|def clear_edges|def find_
   D-34 :: streamrag :: graph\._[a-z] :: streamrag/graph.py
   D-35 :: streamrag/graph.py :: tsx|React|is_test_file
   D-35 :: streamrag :: workspace_map|_is_test_file|find_path_with_edges
   D-35 :: streamrag/models.py :: ^[A-Z_]* *[:=]
   D-36 :: streamrag :: take_tree|type_context|ExtractContext|ASTExtractor
   D-37 :: tests/test_cli.py :: parser\.jar
   D-37 :: parsers/typescript/src/*.ts :: getScriptKind|'ping'|'shutdown'
   D-38 :: parsers/typescript/src/*.ts :: substring\(0, 12\)
   D-38 :: streamrag *.py :: ["']\.(py|pyi|ts|tsx|js|jsx|mjs|cjs|mts|cts|rs|c|cc|cpp|cxx|h|hh|hpp|hxx|java)["'] :: streamrag/languages/table.py
   D-39 :: streamrag hooks scripts benchmarks tests :: save_project_state|load_project_state|serialize_graph|is_state_stale|def save_state|def load_state
   D-39 :: streamrag hooks scripts :: read_record|write_record :: streamrag/daemon/save.py streamrag/storage/memory.py
   D-39 :: streamrag/storage/memory.py :: import streamrag|from streamrag
   D-40 :: streamrag/daemon streamrag/overview.py :: streamrag\.tui
   D-40 :: streamrag README.md SETUP.md (any case) :: sculta
   D-40 :: streamrag/tui/*.py :: MAX_
   D-41 :: benchmarks/scale.py benchmarks/accuracy/run.py :: ParserDaemonManager
   D-41 :: README.md :: five Python projects|7-accuracy
   D-42 :: tests/conftest.py :: symlink
   D-42 :: tests :: mark\.(slow|e2e|benchmark)|perf_counter
   D-42 :: pyproject.toml :: slow|e2e|benchmark
   D-43 :: docs/architecture/README.md :: no guessing between files|only moves line numbers|keeps its last good version|falls back to the last saved graph
   D-44 :: streamrag/mcp_server.py :: basicConfig
   D-45 :: streamrag :: _load_mcp_class|mcp\.server\.mcpserver
   D-46 :: streamrag/mcp_tools :: _manual_impact_traversal|except Exception :: streamrag/mcp_tools/host.py
   D-47 :: streamrag/daemon/server.py :: time\.time\(\)
   D-47 :: streamrag/daemon :: os\.chmod
   ```

   Three counts: `build_registry(` under `streamrag hooks scripts` is one definition and one call, in `streamrag/daemon/` (D-37);
   `mcp_server` in `streamrag/cli.py` is one line (D-45); every picture named in the guide and the root README has a scene and
   two files, and every scene except `shapes` is used outside `figures/README.md`. Compare this list once more with
   `decisions.md` before you write it: the page wins.
3. **Behaviour checks.** Walk through D-01 to D-48. For each clause of "Done when" that is not in step 2, name the test that
   proves it; a clause with no test gets one in the test file of its module. The "How to check" lists of the module pages
   are a second reading of the same clauses. Easy to miss: D-06 and D-07 (exact counts of requests and starts), D-15 (one call in
   three processes), D-24 and D-34 (20 `PYTHONHASHSEED` values), D-18 (six orders of three sources, one entry), D-19 (five
   calls, two listings), D-20 (four index attempts), D-29 (10 s stub under 6 s), D-31 (nine probes on two routes, 2,000
   referrers), D-37 (four threads, protocol 2, killed child, no child after exit), D-39 (eight load reasons, SIGKILL against
   `shutdown`), D-44 (revisions 7, 9, 8), D-47 (65th connection, wall clock jump).
4. **Checks outside pytest.** Run and record, each with a temporary `HOME` and `STREAMRAG_STATE_DIR`, never the user's
   `~/.claude`:
   - `$PY benchmarks/accuracy/run.py --check`, `--check --language python`, exit 1 on a baseline raised by .02 in a scratch
     copy, exit 2 with `node` off `PATH`; `$PY benchmarks/scale.py --symbol x` exits 2 (D-41).
   - `git check-ignore -q benchmarks/results/accuracy.json` exits 1; the two `git ls-files benchmarks/...` lists (D-41).
   - `HOME=$(mktemp -d) bin/streamrag doctor --json` (D-05); `install.sh` and `uninstall` with fake agents (D-04).
   - the `python3 -c` lines of D-06, D-23 and D-25; `$PY scripts/write_skill_table.py` with no diff (D-13).
   - `ruff check --select E9,F streamrag hooks scripts tests benchmarks` (D-42); `$PY docs/architecture/register.py` (D-43).
   - `grep -n "Evidence\.\|Done when\." docs/architecture/decisions.md | grep -c "[a-z] notes[,;) (]"` prints 0 (D-43).
   - after the others landed: `build.py` (D-43) and the three commands of D-48.
5. **Checks you cannot settle.** The CI run on `main` with a macOS job and no skipped test (D-42), the `workflow_dispatch` run
   of `benchmark.yml` (D-41), the release tag and the transcript of the four Claude Code commands of `setup` (D-04), a paid
   agent run with the new question sets (D-41), and, if it was not made, the live hook session (D-23). Do not push, tag, start
   a paid run or touch the user's Claude Code. Mark the decision "Partly built" and say what is open.
6. **`decisions.md`.** After "Done when" of each of the 48 decisions add one line: `- **Built.** <date>. Checked by <test file
   or command>.` or `- **Partly built.** <what is open and why>.`, only from a check you ran. "Each record has the same eight
   fields" gains "and, once checked, a line that says Built or Partly built". In the process table "Changes from today" becomes
   "Changed from 3.0.0". One sentence says that the module id `v2-engine` names the package removed by D-22. D-23 links
   `../../benchmarks/results/hook_note.json`. Do not rewrite a decision, its reasons, its evidence or the register. Change the
   descriptions of `target` and `compaction` only when P17-a says that the picture changed. Keep the word "notes" out of the
   new lines and use no bare D-number that does not exist: `register.py` and the notes test read this file.
7. Full suite, then the suite again after P17-a and P17-b landed.

**Conflicts between checks. Settle them in the open; do not loosen a check silently.**

- D-21 says `ls streamrag/daemon` prints exactly seven names, and D-12, D-22 and D-37 say that `ls` fails. A run leaves
  `__pycache__`, and an old machine can keep build output in a deleted folder. Judge by the listed files. Then remove only
  `__pycache__` and ignored `target/` output; anything else there is the user's: report it.
- The greps of D-06, D-08, D-13 and D-40 also match comments and docstrings. Reword the comment.
- When `hook_note.json` holds `passed: false`, the command table has four names, `hooks` is empty, and the subprocess checks of
  D-23 and the hook case of D-42 do not apply. The "Built" lines of D-22, D-23 and D-25 say so.
- When `hook_note.json` is missing, D-23, D-22 (command table) and D-41 (file list) are "Partly built". Do not create the file.
- `git diff --stat` for the change of D-12 is history: `git log -p -- commands/streamrag-ask.md` answers it.

**Traps.**

- A repair here is a small fix of something missed. If a whole decision is unbuilt, mark it "Partly built" and report it; do
  not design it in this phase.
- `tests/test_guide.py` requires every `STREAMRAG_` name under `tests` and `benchmarks` to be a row of `SETUP.md`: never write a
  deleted variable name into a test, not even to say it is gone.
- Two suites in one working copy can meet on a state directory. Each run gets its own temporary home, short enough for a socket
  path (107 bytes on Linux, 103 on macOS). Run the accuracy check with nothing else on the machine.
- The register rows and "Affects" lists contain `v2-engine`; they are not links.

**Done when.**

- `grep -rnE "mark\.xfail|xfail\(|expectedFailure" tests` is empty (`wasxfail` in `tests/conftest.py` is not a mark).
- `$PY -m pytest tests/test_contracts.py tests/test_decisions.py -q` passes with no xfail and no skip.
- `$PY -m pytest tests/ -q` passes, and `$PY -m pytest tests/ --collect-only -q` has no import error.
- `$PY benchmarks/accuracy/run.py --check` exits 0, or the reason it could not run is reported.
- `grep -cE "^- \*\*(Built|Partly built)\.\*\*" docs/architecture/decisions.md` prints 48, and
  `$PY docs/architecture/register.py` prints `150 unique ids`.
- `ruff check --select E9,F streamrag hooks scripts tests benchmarks` exits 0.

---

## End of phase

All three landed: `$PY -m pytest tests/ -q` is green, `$PY docs/architecture/figures/build.py` exits 0, no daemon is left
running, and the report lists each "Partly built" decision with what is open and who can close it.
