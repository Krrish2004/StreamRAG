# Phase 1: contract tests first

Decisions: D-42 (contract tests, one pytest configuration, lint, CI, launch-path tests), D-43 (the guide is held to the
code by tests) and part of D-41 (`--write`, `--check`, `--language`, `accuracy.json`, `.gitignore`).

**Gate before phase 2:** the suite is green, the register script prints 150 ids, and
`python benchmarks/accuracy/run.py --check` passes against the committed baseline.

Four packages, built at the same time in one working copy. No file is in two packages.

| Package | Owns |
|---|---|
| P01-a Contract tests | `tests/test_contracts.py`, `tests/contract_kit.py` |
| P01-b Guide checks | `tests/test_guide.py`, `docs/architecture/register.py`, `docs/architecture/README.md`, `SETUP.md`, `CLAUDE.md` |
| P01-c Configuration, lint, CI | `pyproject.toml`, `pytest.ini`, `tests/conftest.py`, `.github/workflows/correctness.yml`, `docs/architecture/modules/quality.md`, `tests/test_pytest_config.py`, `tests/test_end_to_end.py`, `tests/test_integration.py`, and the 93 files of its lint list |
| P01-d Accuracy gate, launch-path tests | `benchmarks/accuracy/run.py`, `benchmarks/accuracy/truth_python.py`, `benchmarks/results/accuracy.json`, `.gitignore`, `tests/test_benchmark_accuracy.py`, `tests/test_launch_paths.py` |

**No product behaviour changes in this phase.** The only edits under `streamrag/`, `hooks/` and `scripts/` are P01-c's
removal of unused names. If a contract test fails today for a reason not listed below, report it; do not fix the product.

Already built, no work left: the seven corrections and the navigation fixes of D-43.

Not in this phase:

| Item | Phase |
|---|---|
| The older benchmark code, `BENCHMARK_REPORT.md`, tests of code that D-22 and D-12 delete, the `conftest.py` symlink | 2 |
| `tests/performance/`, `benchmark.yml`, the `benchmark` marker and its `addopts` filter, `scale.json`, `agent.json`, README numbers, `accuracy` chart | 16 |
| `index_project` in the accuracy run | 9 |
| The timing test in `tests/test_similarity.py`: it goes with `similarity.py` | 8 |

## Facts for every package

- `python` is not on PATH, and the system `python3` lacks `mcp`. Use
  `.venv/bin/python` (3.14), below `$PY`. It lacks `pip`, `jedi` and
  `pytest-cov`: `uv pip install --python $PY pip jedi==0.20.2 pytest-cov`. `ruff` is on PATH. Node 26 is on PATH.
- Run your own test files while working. The whole suite is run once, after all four packages are in.
- The working copy has uncommitted work of others. Never run `git stash`, `git checkout`, `git clean`, `git reset` or
  `git restore`. Use plain `mv` and `rm`. Do not commit; the gate does. Do not edit `docs/architecture/decisions.md`.
- `tests/` is a package, so a helper is imported as `from .contract_kit import ...`.
- `tests/conftest.py` sets `HOME` to a temporary folder and `STREAMRAG_DISABLE_DAEMON=1` before anything is imported.
- A Unix socket path may be at most 107 bytes on Linux and 103 on macOS. `<home>/.claude/streamrag/daemon_<12 hex>.sock`
  uses 43 bytes after the home, so **a home folder must never be a `tmp_path`**. Use a short folder under `/tmp`.
- Every `STREAMRAG_` name written under `tests` or `benchmarks` must be a row of SETUP.md's settings table (D-43). Invent
  no variable.

### Names agreed between P01-a and P01-b

P01-a creates these exact names in `tests/test_contracts.py`; P01-b writes them into the guide's "Contract tests" table.
The table has 18 rows: 7 limits, 6 steps, 3 bullets, 2 paragraphs.

| Row of "Limits and failures" | Test |
|---|---|
| More than 20,000 files | `test_files_over_the_cap_are_announced`, `test_the_cap_holds_after_questions` |
| A file over 1 MB | `test_a_file_over_one_megabyte_is_skipped` |
| A file git ignores | `test_a_file_git_ignores_is_skipped` |
| Started in your home folder | `test_a_home_folder_is_not_indexed` |
| A Python file with a syntax error | `test_a_broken_file_keeps_its_last_good_version`, `test_a_never_parsed_file_is_left_out_until_it_parses`, `test_a_function_deleted_after_a_broken_save_is_gone` |
| A file that makes the pipeline raise | `test_a_file_that_breaks_the_parser_does_not_stop_the_index`, `test_a_failed_parse_is_announced` |
| The daemon has stopped | `test_the_next_question_restarts_a_stopped_daemon`, `test_the_proxy_never_answers_from_a_saved_graph` |

| Numbered step of "What happens when a file changes" | Test |
|---|---|
| 1 | `test_edit_step_1_every_kind_of_definition_is_found` |
| 2 | `test_edit_step_2_a_comment_only_moves_lines` |
| 3 | `test_edit_step_3_a_rename_replaces_the_name` |
| 4 | `test_edit_step_4_deleting_a_called_function_is_breaking` |
| 5 | `test_edit_step_5_names_in_a_change_are_linked` |
| 6 | `test_edit_step_6_files_written_earlier_are_linked_again` |

| Bullet or paragraph | Test |
|---|---|
| "How names become links": JavaScript and TypeScript | `test_a_missing_javascript_import_makes_no_link` |
| "How names become links": Python | `test_python_types_choose_the_method` |
| "How names become links": Every language | `test_an_imported_name_goes_to_the_imported_file` |
| The paragraph after those bullets ("Names in fixed lists...") | `test_a_name_from_an_unknown_package_is_not_linked` |
| The paragraph "The `BREAKING` note" | `test_renaming_a_called_function_is_breaking`, `test_removing_the_file_of_a_called_function_is_breaking` |

---

## P01-a Contract tests

**Decision text (D-42).** "`tests/test_contracts.py` holds one named test for every row of the guide's 'Limits and
failures' table, every numbered step of the guide, and every bullet of 'How names become links'. ... At phase 1 the tests
are: BREAKING on delete, on rename and on file removal; the cap and its notice; the size-limit skip; a file git ignores is
skipped; a project that is the home folder is not indexed and answers say so; a never-parsed file; the failed-parse notice
for a file that makes a parser fail; idle exit; a stopped daemon is started by the next call; the instance lock; the
retried index; the version rule; the proxy never answering locally; a comment-only edit changes nothing; a JavaScript named
import missing from its module makes no link; and the hook's output shape."

**Files.** Create `tests/test_contracts.py`, `tests/contract_kit.py`. Modify nothing.

### Design

Later phases replace the wire protocol, `daemon_client.py`, `daemon.py` and the hook command. The contracts must outlive
that. So `tests/test_contracts.py` says only what a user or agent sees, and **every import from `streamrag` and every
private name sits in `tests/contract_kit.py`**. A later phase changes the kit, not the contracts.

`tests/contract_kit.py` (under about 250 lines), suggested surface:

- `write(folder, {name: source})`.
- `Answer(text, error, notices)`, a frozen dataclass. Today `error` comes from a reply's `error` key or MCP `isError`,
  and `notices` is always `()`.
- `Project(path)`: a daemon inside the test process with no background loops, so nothing races the test.
  `StreamRAGDaemon(str(path))`, then `_maybe_auto_init()`.
  - `ask(tool, **arguments) -> Answer`: `asyncio.run(daemon._catch_up_with_disk())`, then
    `dispatch({"cmd": "call_tool", ...})`. That is what `_handle_client` does (`streamrag/daemon.py`, `_handle_client`).
  - `report_edit(name) -> str`: `dispatch({"cmd": "process_change", "file_path": name, "abs_file_path": ...,
    "project_path": ...})`, returning `systemMessage` or `""`.
  - `ping()`.
  - `close()`: stops any parser the daemon started (`_parser_manager.stop_all()` today). A project with a `.ts` file starts a
    real Node process, and without this it outlives the suite. Make `Project` a context manager or a fixture that closes it.
- `start_daemon(project, **env)`: `Popen([sys.executable, "-m", "streamrag.daemon", "--project-path", ...])` with
  `PYTHONPATH=ROOT`, `cwd=ROOT`, `start_new_session=True`; waits until ping says `indexing` is false. Used as a context
  manager or fixture that always stops whatever daemon serves the project at the end, **including one that a proxy
  started**: send `shutdown`, wait for exit, and kill by the ping's `instance` if needed.
- `ask_proxy(project, calls, env=None, between=None) -> [Answer]`: one stdio MCP session with
  `[sys.executable, "-m", "streamrag.cli", "mcp", str(project)]`. Use `streamrag.cli`, not `streamrag.mcp_server`:
  D-01 deletes the latter's `__main__` in phase 3. Read `isError` or `is_error` (mcp 1.x and 2.x differ). Bound it with
  `asyncio.wait_for(..., 60)`, as `tests/test_end_to_end.py` does.
- `FakeDaemon(project, reply)`: a thread listening on `get_socket_path(project)`, recording each request and answering
  with `reply(request)`. A client may connect and send nothing (`is_socket_live`); an empty read is not a request.
  Closing it removes the socket file.
- `run_hook(project, file) -> CompletedProcess`: `hooks/scripts/on_file_change.py` as a subprocess with the payload
  `{"session_id", "cwd", "hook_event_name": "PostToolUse", "tool_name": "Edit", "tool_input": {"file_path"}}` and
  `CLAUDE_PLUGIN_ROOT=ROOT` and `CLAUDE_PROJECT_DIR=project`: the target hook (D-23) reads only that variable.
- `client_connects(project)`: today `daemon_client.ensure_daemon`.
- `first_index_fails_once(project) -> ping`: patch `_index_steps` to raise once, `asyncio.run(_index_in_background())`,
  return the ping.

### Marking expected failures

```python
def later(decision, phase):
    return pytest.mark.xfail(raises=AssertionError, strict=False, reason=f"{decision}, built in phase {phase}")
```

`raises=AssertionError` matters: a broken kit must fail the suite, not hide as an expected failure. So the kit must
return values for today's behaviour (`ping.get("state")`, not `ping["state"]`), and the test must assert. `strict=False`
because a mark may start to pass one phase early. The phase that builds the behaviour removes its mark; phase 17
removes what is left.

### Tests, with today's result (probed against the real code)

Must pass today:

| Test | Situation and assertion |
|---|---|
| `test_files_over_the_cap_are_announced` | 6 files, real daemon with `STREAMRAG_MAX_FILES=3`, asked through the proxy: the answer contains `3` and `STREAMRAG_MAX_FILES`. The notice is added by the proxy today, so an in-process daemon does not show it |
| `test_a_file_over_one_megabyte_is_skipped` | `big.py` over 1,000,000 bytes is not found; `ok.py` beside it is |
| `test_a_file_git_ignores_is_skipped` | `git init`, `.gitignore`; the ignored function is not found |
| `test_a_home_folder_is_not_indexed` | The project is `HOME`. Real daemon and proxy with `HOME` set to a short folder under `/tmp`; the answer contains `home folder`. Set `HOME` with `monkeypatch` in the test process too, because the kit computes the socket path from it, and create `<home>/.claude/streamrag` first |
| `test_a_broken_file_keeps_its_last_good_version` | `def work(:` saved over a good file; `get_callers("work")` still names `go` |
| `test_a_never_parsed_file_is_left_out_until_it_parses` | not found, then the file is fixed, then found |
| `test_a_file_that_breaks_the_parser_does_not_stop_the_index` | `"x = " + "+".join(["1"] * 60000)`; the other file is found |
| `test_the_next_question_restarts_a_stopped_daemon` | Daemon started by the kit, one question through the proxy, SIGKILL, edit the file, ask again: new line number, and ping shows another `instance`. The proxy's environment must **not** contain `STREAMRAG_DISABLE_DAEMON`. Start the daemon from the kit, not from the proxy: the proxy limits its own start attempts to one per 10 s |
| `test_edit_step_1_...` | `import os`, `LIMIT = 3`, `class Box` with `open`, `def free`: each of `os`, `LIMIT`, `Box`, `Box.open`, `free` is found |
| `test_edit_step_2_...` | Python. A comment inside `work` changes nothing: the note is empty and `session_changes` reports no change. Then two comment lines added above `work`: found at `lib.py:3`, and `get_callers` still names `go` |
| `test_edit_step_3_...` | `work` renamed to `perform_work`: the new name is found in `lib.py`, the old one is no longer defined there. The import line in `app.py` still makes `find_symbol("work")` answer `work (imp, app.py:1)`, so assert on `lib.py`, not on "not found" |
| `test_edit_step_4_...` | `lib.py` becomes `X = 1`: the note contains `BREAKING`, `work` and `go` |
| `test_edit_step_5_...` | An edit adds a call; `get_callers` of its target names the new caller |
| `test_edit_step_6_...` | `app.py` written first, calling `work`; `lib.py` is added later; `get_callers("work")` names `go` |
| `test_python_types_choose_the_method` | `Client.send` and `Other.send` in one file, `go` makes a `Client` and calls `send`: `Client.send` names `go`, `Other.send` does not |
| `test_an_imported_name_goes_to_the_imported_file` | `helper` in `x/util.py` and `y/util.py`, `app.py` imports from `x.util`: `get_callees("go")` names `x/util.py` and not `y/util.py` |
| `test_an_idle_daemon_exits` | `STREAMRAG_IDLE_SECONDS=1`: the process exits with 0 (about 1.7 s when probed; allow 20) and its socket is gone. Do not ping it: every request resets the timer |
| `test_one_daemon_serves_a_project` | Start a second one: it exits with 0 (allow 20 s) and ping still shows the first process |

Expected failures today:

| Test | Assertion | Mark | Today |
|---|---|---|---|
| `test_renaming_a_called_function_is_breaking` | Rename `work` to `perform_work`: the note contains `BREAKING` and `go` | D-24, 8 | No BREAKING |
| `test_removing_the_file_of_a_called_function_is_breaking` | Delete `lib.py`, report the edit: `BREAKING` and `go` | D-24, 8 | Empty reply |
| `test_the_cap_holds_after_questions` | Cap 3, 6 files, one question: the sixth file's function is not found | D-19, 9 | The catch-up adds the rest |
| `test_a_failed_parse_is_announced` | Break a file, ask for callers: `notices` holds the code `failed_files` | D-29, 7 | No notice |
| `test_a_failed_first_index_is_reported` | ping `state` is `degraded` | D-20, 4 | No `state`; only logged |
| `test_a_newer_client_replaces_an_older_daemon` | The fake ping says version `1.0.0`: exactly one `shutdown` is received | D-06, 4 | The old daemon is used |
| `test_the_proxy_reports_a_daemon_error` | The fake answers `call_tool` with an error: the answer has `error` set and `call_tool` was sent once | D-07, 4 | Runs the tool locally |
| `test_the_proxy_never_answers_from_a_saved_graph` | A graph was saved by a daemon that has stopped, daemons disabled: `error` is set | D-07, 4 | Answers from the saved file |
| `test_a_comment_in_javascript_changes_nothing` | `m.ts`, a comment added inside `f`: the note is empty and `session_changes` reports no change | D-38, 12 | "1 ops", `m.ts` is listed as modified |
| `test_a_function_deleted_after_a_broken_save_is_gone` | `f` and `g`; save broken text, ask, save a valid file with `f` only: `g` is not found | D-28, 8 | `g` is still found |
| `test_a_missing_javascript_import_makes_no_link` | `m.ts`: `const main = () => 1` and `export default main`. `use.ts`: `import { gone } from './m'`, `run` calls `gone()`. `get_callees("run")` does not name `m.ts` | D-33, 8 | Links to `main`. With `export default function main() {}` it passes today, so keep the `const` form |
| `test_a_name_from_an_unknown_package_is_not_linked` | `from somepkg.tools import parse` in `pkg/a.py`, `parse` defined in `other/z.py`: `get_callees("use")` does not name `other/z.py` | D-33, 8 | Linked |
| `test_the_hook_prints_additional_context` | The fake replies with a breaking note: stdout is exactly `{"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": <str of at most 600>}}` | D-23, 10 | Prints `systemMessage` |
| `test_the_hook_is_silent_without_a_daemon` | Exit 0, empty stdout, state folder unchanged | D-23, 10 | Prints `{}` and writes the state file |

For the two hook tests, check `stdout.strip()` before `json.loads`, so that today's output ends in an `AssertionError`.
The fake's reply carries both today's `systemMessage` and `{"ok": true, "result": {"note": ...}}` with a note of at most 600 characters.

`test_a_failed_first_index_is_reported` is the "retried index" contract: today it asserts the state; phase 4 adds the retry.

### Traps

- **Debounce.** A one-line edit that changes the length by at most one character is buffered and returns `{}`
  (`streamrag/daemon.py`, `_classify_change_tier`). `work` to `job` is swallowed; `work` to `perform_work` is not.
- **The watcher races the hook.** A real daemon polls every 2 s and may apply an edit first, which loses the note
  today. All note tests use the in-process `Project`.
- A proxy started with `STREAMRAG_DISABLE_DAEMON` still uses a daemon that is already running, which is what the cap
  and home tests want.
- Each proxy start costs about 1 s and a daemon start under 1 s. Keep proxy tests to those listed.
- Mark the tests that start processes `integration`. A test never starts `node` or opens a parser socket itself (D-42).
- `os.environ` has `STREAMRAG_DISABLE_DAEMON=1` in the suite: remove it from the environment of a daemon or proxy that must start one.

### Done when

- `$PY -m pytest tests/test_contracts.py -q` ends with 18 passed, 14 xfailed, nothing else (needs Node on PATH).
- Three runs in a row give the same result. Afterwards `pgrep -f streamrag.daemon` and `pgrep -f "server.js --socket"` find
  no process under a `srag-` or pytest folder.
- `grep -n "^from streamrag\|^import streamrag" tests/test_contracts.py` is empty.
- `ruff check --select E9,F tests/test_contracts.py tests/contract_kit.py` exits 0.

---

## P01-b The guide is checked against the code

**Decision text (D-43).** "Four tables in the guide are checked by tests: the tool table (equal to `mcp_tools/table.py`);
the limits table; the settings table; and a new 'Contract tests' table in `docs/architecture/README.md` with one row for
every limits row, every numbered step and every bullet of 'How names become links', each naming its test in
`tests/test_contracts.py`. The table has two more rows, one for the paragraph after the bullets of 'How names become links'
and one for the paragraph 'The `BREAKING` note'." "The settings test reads `STREAMRAG_[A-Z_]+` from `streamrag`, `hooks`,
`scripts`, `bin` and `install.sh`: each row of the `SETUP.md` table is a variable one of those files reads, and the
reverse. A second assertion requires every `STREAMRAG_` name under `tests` and `benchmarks` to be in that table." "A test
checks that every relative link and figure path in the guide exists. A test fails when an Evidence or Done-when field of
this file cites a notes file."

**Files.** Create `tests/test_guide.py`, `docs/architecture/register.py`. Modify `docs/architecture/README.md`, `SETUP.md`,
`CLAUDE.md`.

### Steps

1. **`docs/architecture/register.py`.** Standard library only. Reads `decisions.md` next to it, takes the section
   `## Ambiguity register` up to the next `## `, extracts ids matching `[a-z0-9-]+-A[0-9]+` and prints `150 unique ids`.
   Exits 1 and names the problem when an id appears twice, a row names a decision with no `#### D-nn` heading, or a module id
   has no file in `modules/`. Expose `ids(text)`. Checked today: 150 ids, 150 unique.
2. **`tests/test_guide.py`, written first, then the documents made to pass:**
   - `test_the_register_is_complete`: runs the script, exit 0, output is `150 unique ids`.
   - `test_every_tool_is_in_the_tool_table`: the guide's "Tools" table equals the registered tools. `mcp_tools/table.py`
     does not exist until phase 5; until then the source is `ToolHost(types.SimpleNamespace(project_path="/x"))._tools`
     (16 names, no daemon, no `mcp`). **Keep it in one helper, `registered_tools()`**: phase 5 changes only that.
   - `test_settings_match_the_code`: both directions of the first assertion. Read `.py`, `.sh` and files without extension
     only, so `.pyc` and `.v3.bak` are left out.
   - `test_tests_and_benchmarks_define_no_setting`: the second assertion. Leave out `benchmarks/accuracy/.cache`.
   - `test_each_contract_row_names_a_test`: every row names at least one backticked `test_*`, each defined in
     `tests/test_contracts.py` (read with `ast`, no import).
   - `test_every_limit_step_and_bullet_has_a_contract_row`: compares both ways. Rows are found from the guide itself: first
     cells of "Limits and failures"; numbered items of "What happens when a file changes" only (the numbered list in "How
     this guide is organised" is not steps); bold starts of the bullets of "How names become links"; plus the two
     paragraphs. A stale row fails too.
   - `test_links_and_figures_exist`: every relative Markdown link, `src` and `srcset` in `docs/architecture/**/*.md`;
     `#anchors` are checked against the target file's headings.
   - `test_every_figure_has_a_scene_and_both_themes`: `<name>-dark.webp`, `<name>-light.webp` and
     `figures/scenes/<name>.py` for every figure a document uses.
   - `test_no_evidence_cites_a_notes_file`: lines of `decisions.md` with `Evidence.` or `Done when.` do not match
     `[a-z] notes[,;) (]`. Prints 0 today.
   - `test_corrected_statements_stay_corrected`: `docs/architecture/README.md` matches none of `no guessing between files`,
     `only moves line numbers`, `keeps its last good version`, `falls back to the last saved graph`.
   - **`LEAVING`**, a dict of name to reason, exempt from both settings assertions: `STREAMRAG_CONTEXT_BUDGET`,
     `STREAMRAG_NO_COLOR` (code deleted in phase 2), `STREAMRAG_PREFIX` (`benchmarks/real_claude_benchmark.*`) and
     `STREAMRAG_DIR` (`tests/test_mcp_tools/test_subprocess_search.py`), both deleted in phase 2, and `STREAMRAG_PROACTIVE`
     (phase 3). Do not assert that they are still read, or the deletion breaks this file.
3. **`docs/architecture/README.md`.**
   - A "Tools" section after "What happens when an agent asks": one row per tool, name and what it answers, 16 rows today,
     `ask_graph` included.
   - A "Contract tests" section after "Limits and failures": columns "Statement" and "Test", the 18 rows of "Names agreed".
     Start the first cell with "Limit:", "Edit step n:", "Names:" or "Paragraph:" and the exact words of the row, bullet or
     paragraph, so the test needs no fuzzy match. One sentence above the table: some of these tests are expected failures;
     the mark names the decision and the phase. Do not add a third column to the limits table.
   - Both sections in the contents line at the top. Link to the settings table of `SETUP.md`; add no second one.
   - Keep the section "Code that nothing uses yet" (D-22 is phase 2 to 10). The corrections and the links to `modules/` are built.
4. **`SETUP.md`, Settings table.** Add `STREAMRAG_DISABLE_DAEMON`, `STREAMRAG_HOME` and `STREAMRAG_SOURCE` (the last two are
   read by `install.sh`). Read each use before you describe it. Keep `STREAMRAG_LLM_MODEL` until phase 2.
5. **`CLAUDE.md`, "Testing".** The accuracy line becomes `python benchmarks/accuracy/run.py --check`, with: a changed baseline
   is a reviewed commit of `benchmarks/results/accuracy.json` in the same change. Add
   `python docs/architecture/register.py`, `ruff check --select E9,F streamrag hooks scripts tests benchmarks`, and: a
   contract test changes only together with `docs/architecture/decisions.md`. Leave the layout table: its names change later.

### Traps

- Strip fenced blocks **and inline code** before looking for links. `modules/mcp-tools.md` contains code that looks like the
  link `](**arguments)`, and `figures/README.md` has a sample with `NAME-dark.webp`.
- The name `test_a_broken_file_keeps_its_last_good_version` in the guide does not match the forbidden phrase: it has underscores.
- A broken link in `modules/*.md`: report it. `modules/quality.md` is P01-c's; the others are nobody's in this phase.
- The contract-row test stays red until P01-a's file exists. That is expected.
- GitHub anchors: lower case, spaces to hyphens, punctuation dropped.

### Done when

- `$PY docs/architecture/register.py` prints `150 unique ids` and exits 0.
- `$PY -m pytest tests/test_guide.py -q` passes with P01-a in place.
- Removing one row from any of the four tables makes a test fail (try it, then put it back).
- `grep -n "Evidence\.\|Done when\." docs/architecture/decisions.md | grep -c "[a-z] notes[,;) (]"` prints 0.
- `grep -n "no guessing between files\|only moves line numbers\|keeps its last good version\|falls back to the last saved graph" docs/architecture/README.md`
  is empty.

---

## P01-c One pytest configuration, lint and CI

**Decision text (D-42).** "`pyproject.toml` is the only pytest configuration; `pytest.ini` is deleted. One marker stays,
`integration`, and it runs in the default suite." "`test_all_changes_under_10ms` ... is deleted. In
`tests/test_integration.py` the timing assertion at line 90 is removed and the node-count assertion at line 89 stays."
"[`test_live_mcp_integration.py`'s] duplicate CI step is removed in phase 1. The file is not renamed." "The fixed 10 s sleep
becomes polling." "Linux on Python 3.10 and 3.14 and one macOS job on Python 3.14. Node is set up. The pytest option
`--require-native`, defined in `tests/conftest.py`, turns a skipped native-TypeScript or tree-sitter test into a failure,
and CI passes it." "One lint step runs `ruff check --select E9,F streamrag hooks scripts tests benchmarks`." "`ruff` joins
the `dev` extra. No type checker runs. Coverage runs with pytest-cov as a report only."

**One part waits.** `tests/performance/` and `benchmark.yml` leave in phase 16 and need the `benchmark` marker. So
`integration` and `benchmark` are registered now, `addopts` keeps the filter `not benchmark`, and phase 16 removes both. CI
itself passes no `-m`.

**Files.** Create `tests/test_pytest_config.py`. Delete `pytest.ini`. Modify `pyproject.toml`, `tests/conftest.py`,
`.github/workflows/correctness.yml`, `docs/architecture/modules/quality.md`, `tests/test_end_to_end.py`, `tests/test_integration.py`,
and the lint list:

- Product (28): `hooks/scripts/on_file_change.py`, `scripts/init_graph.py`, `scripts/query_graph.py`, `streamrag/agent/context_builder.py`, `streamrag/bridge/_original.py`, `streamrag/bridge/edge_resolver.py`, `streamrag/bridge/node_finder.py`, `streamrag/bridge/processor.py`, `streamrag/convention_resolvers.py`, `streamrag/daemon.py`, `streamrag/daemon_client.py`, `streamrag/embeddings/scorer.py`, `streamrag/formatting.py`, `streamrag/gating/injection_gate.py`, `streamrag/graph.py`, `streamrag/languages/regex_base.py`, `streamrag/mcp_tools/analysis.py`, `streamrag/mcp_tools/overview.py`, `streamrag/similarity.py`, `streamrag/v2/bounded_propagator.py`, `streamrag/v2/context_stabilizer.py`, `streamrag/v2/debouncer.py`, `streamrag/v2/hierarchical_graph.py`, `streamrag/v2/operations.py`, `streamrag/v2/semantic_path.py`, `streamrag/v2/shadow_ast.py`, `streamrag/v2/versioned_graph.py`, `streamrag/workspace.py`.
- Benchmarks (9): `benchmarks/analysis/historical.py`, `benchmarks/analysis/stats.py`, `benchmarks/benchmark_real.py`, `benchmarks/compare_with_without.py`, `benchmarks/real_claude_benchmark.py`, `benchmarks/visualization/charts.py`, `benchmarks/visualization/html_dashboard.py`, `benchmarks/visualization/live_monitor.py`, `benchmarks/visualization/markdown_report.py`.
- Tests (56): `tests/performance/test_benchmarks.py`, `tests/test_auto_init.py`, `tests/test_bridge.py`, `tests/test_bridge_batching.py`, `tests/test_bridge_edge_creator.py`, `tests/test_bridge_edge_resolver.py`, `tests/test_bridge_external_detector.py`, `tests/test_bridge_memory.py`, `tests/test_bridge_node_finder.py`, `tests/test_bridge_processor.py`, `tests/test_c_extractor.py`, `tests/test_classify.py`, `tests/test_convention_resolvers.py`, `tests/test_cycle_confidence.py`, `tests/test_daemon.py`, `tests/test_daemon_client.py`, `tests/test_daemon_debouncer.py`, `tests/test_daemon_propagation.py`, `tests/test_daemon_stabilizer.py`, `tests/test_dead_code_v3.py`, `tests/test_embedding_cluster.py`, `tests/test_embedding_index.py`, `tests/test_embedding_integration.py`, `tests/test_embedding_scorer.py`, `tests/test_errors.py`, `tests/test_extractor.py`, `tests/test_file_watcher.py`, `tests/test_formatting.py`, `tests/test_gated_prompt_hook.py`, `tests/test_graph.py`, `tests/test_graph_advanced.py`, `tests/test_hooks.py`, `tests/test_impact_structured.py`, `tests/test_injection_gate.py`, `tests/test_languages.py`, `tests/test_llm_query.py`, `tests/test_mcp_tools/test_formatting.py`, `tests/test_mcp_tools/test_integration.py`, `tests/test_mcp_tools/test_mcp_server.py`, `tests/test_mcp_tools/test_native.py`, `tests/test_mcp_tools/test_snippets.py`, `tests/test_mcp_tools/test_subprocess_search.py`, `tests/test_mcp_tools/test_tracking.py`, `tests/test_native_wiring.py`, `tests/test_native_wrapper.py`, `tests/test_parser_bridge.py`, `tests/test_parser_cache.py`, `tests/test_parser_manager.py`, `tests/test_regex_base.py`, `tests/test_rust_extractor.py`, `tests/test_shadow_integration.py`, `tests/test_similarity.py`, `tests/test_storage.py`, `tests/test_storage_memory.py`, `tests/test_workspace.py`, `tests/v2/test_context_stabilizer.py`.

### Steps

1. **`tests/test_pytest_config.py`, first.** With the `pytestconfig` fixture: `inipath` is `pyproject.toml`; the registered
   markers include `integration` and not `slow` or `e2e`. Do not assert that `benchmark` exists: phase 16 removes it. Unit
   tests for the skip rule of step 4. No `tomllib`: Python 3.10 has none.
2. **`pyproject.toml`.** `[tool.pytest.ini_options]`: `addopts = '-m "not benchmark"'`, `asyncio_default_fixture_loop_scope`
   kept, two markers. `dev` extra: add `ruff` and `pytest-cov`; `pytest-asyncio>=0.24`, because that setting does not exist in
   0.23; keep `numpy` (phase 2). Add `[tool.ruff]` with `extend-exclude = ["benchmarks/accuracy/.cache"]`: ruff reads the
   downloaded packages there although git ignores them. Delete `pytest.ini` **in the same step**: without `addopts` the default
   run starts the benchmarks. Leave the `embeddings` extra (phase 2) and `[project.scripts]` (phase 3).
3. **Test files.**
   - `tests/test_embedding_integration.py`: drop the six `@pytest.mark.slow`.
   - `tests/test_bridge.py`: delete `test_all_changes_under_10ms`, and `import time` if nothing else uses it.
   - `tests/test_integration.py`: `test_performance_cold_start` keeps the node count and loses the time and both `perf_counter`
     lines; name it for what it checks; drop `import time` if unused.
   - `tests/test_similarity.py`: lint only. Its timing test stays until phase 8.
   - `tests/test_end_to_end.py`: replace `asyncio.sleep(10)` with polling `find_symbol` every 0.2 s until the answer has
     `lib.py:3`, for at most 30 s (the conversation is limited to 60 s). Until the daemon is back the proxy answers from the
     saved graph with the old line, so poll on the content, not on success.
4. **`tests/conftest.py`.**
   - `pytest_addoption` adds `--require-native`. A `pytest_runtest_makereport` wrapper covers skips in a test or its fixtures,
     a `pytest_make_collect_report` wrapper covers `importorskip` at module level. Both call one function that turns `skipped`
     into `failed` with a clear message when the option is given and the file is one of `test_js_modules.py`,
     `test_typescript_native.py`, `test_react_ast_accuracy.py`, `test_react_ast_extractor.py`, `test_rust_extractor.py`. An
     expected failure also has outcome `skipped`: leave reports with `wasxfail` alone. Rust, C, C++ and Java *native* tests are
     not in the list; those parsers go in phase 12.
   - Create the temporary home with `dir="/tmp"`. On macOS the default folder makes the socket path 105 bytes, over the limit
     of 103, so every real-daemon test would fail there.
   - Leave the model symlink for phase 2.
5. **Lint.** Today 199 findings in 93 files (139 F401, 31 F541, 26 F841, 3 F821). Start with
   `ruff check --select E9,F --fix --unsafe-fixes <the lint list>` and **read the whole diff**. In a scratch copy that left 7
   findings and changed only imports, f-string prefixes and unused assignments. Then by hand:
   - `streamrag/daemon_client.py`: the fix removes `get_pid_path`, which `tests/test_daemon_client.py` patches there and
     `tests/test_launch_regressions.py` imports from there. Keep it with `# noqa: F401`. It is the only removed name that
     another file uses.
   - `streamrag/formatting.py:12-15`: imports in a `try` that test whether `rich` is there. `# noqa: F401`.
   - `streamrag/bridge/_original.py` (`ExtractorRegistry`) and `streamrag/daemon.py` (`StableContext`): import under
     `TYPE_CHECKING`; an import at run time makes a cycle or loads a module too early.
   - **Keep line numbers.** The guide and the module pages cite `daemon.py`, `_original.py` and others by line. In a product file
     the number of lines above the first definition stays the same: a removed import line is balanced with the new
     `TYPE_CHECKING` lines or a blank line, and an added one takes a blank line's place.
   - An unused variable whose right side is a call keeps the call. Where a test computed a value and never checked it, delete
     the variable; do not invent an assertion.
6. **`.github/workflows/correctness.yml`.** Matrix with `include`: `ubuntu-latest` on 3.10 and 3.14, `macos-latest` on 3.14.
   Remove the step "Test live MCP integration". Add the lint step before the tests. The suite is
   `python -m pytest tests/ -q --require-native`, no `-m`. On the Linux 3.14 job add `--cov=streamrag --cov-report=term`; no
   floor. Keep the Node setup, the bundle rebuild and diff, the compile step and the clean-machine doctor. Add no Rust or Java and
   no accuracy run. Do not touch `benchmark.yml`; its `-m benchmark` overrides `addopts`.
7. **`docs/architecture/modules/quality.md`.** It describes the code as built (D-43). Update "Today", "Contracts", "Failure
   behaviour" and "Problems" for this phase: one configuration, lint, polling, the macOS job, `--require-native`, the contract and
   guide tests, the accuracy flags and baseline of P01-d, the launch-path tests. Tick only the "How to check" items that hold now.
   Correct line references that moved. Leave the target design as it is.

### Traps

- `tests/test_cli.py:74` and the Java files stay as they are.
- P01-d's `tests/test_launch_paths.py` and P01-a's files lint themselves; report a finding there to the owner.
- `ruff` changed nothing outside the list in the scratch copy. Give it the list, not the folders, while others are at work.
- Hook wrappers must not change reports when the option is absent.

### Done when

- `ls pytest.ini` fails, and `$PY -m pytest tests/test_pytest_config.py -v` names `pyproject.toml` as its configfile.
- `ruff check --select E9,F streamrag hooks scripts tests benchmarks` exits 0.
- `$PY -m pytest tests/test_pytest_config.py tests/test_end_to_end.py tests/test_integration.py tests/test_bridge.py tests/test_daemon_client.py tests/test_launch_regressions.py -q`
  passes.
- `$PY -m pytest tests/ --collect-only -q --strict-markers` succeeds and lists nothing of `tests/performance`.
- `$PY -m pytest tests/test_js_modules.py -q --require-native` passes with Node on PATH, and fails with
  `PATH=/nonexistent` in front of the same command (`/usr/bin` also holds a Node on this machine).
- `grep -rn "mark\.\(slow\|e2e\)" tests` and `grep -n "slow\|e2e" pyproject.toml` are empty.
- `grep -rn "sleep(10)" tests` is empty, and `grep -rln "perf_counter" tests` prints only `tests/test_similarity.py`.
- `grep -n "test_live_mcp\|not benchmark" .github/workflows/correctness.yml` is empty and `ls tests/test_live_mcp_integration.py`
  succeeds.
- `grep -rn "STREAMRAG_REQUIRE_NATIVE" . --include="*.py" --include="*.yml" --include="*.md" --exclude-dir=docs` is empty.
- `awk 'END{print NR}' streamrag/daemon.py streamrag/bridge/_original.py` still totals 4203 (1950 + 2253).

---

## P01-d The accuracy gate and the launch-path tests

**Decision text (D-41).** "`--write` writes `accuracy.json` with one entry per project: pinned version, `tuned`, calls,
precision, recall, F1, grep F1 for Python, and `tier`. `--check` compares a fresh run with the committed file and exits 1 on
an F1 drop of more than .01 or on any precision drop, per project. `--language python|typescript` limits a run to one
language. With no names and no language, all ten projects run. A deliberate change of the baseline is a reviewed commit of
the result file in the same change. The reference cache is keyed by project name, pinned version and the hash of the truth
script. Every run moves `HOME` to a temporary directory and removes it at exit. ... `--write` and `--check` exit 2 when a
TypeScript project was parsed by any tier other than `native`, or when Node or jedi is missing; a project is never skipped."
Order of work: "The accuracy run uses today's bridge calls until phase 9."

**Decision text (D-42).** "Tests cover `launch.main`, the environment build, the symlink resolution of `bin/streamrag` and
`install.sh` in a temporary home."

**Files.** Create `benchmarks/results/accuracy.json`, `tests/test_benchmark_accuracy.py`, `tests/test_launch_paths.py`. Modify
`benchmarks/accuracy/run.py`, `benchmarks/accuracy/truth_python.py`, `.gitignore`.

### Result file

UTF-8, `indent=1`, `sort_keys=True`, final newline, written to a temporary file and then `os.replace`. Later phases keep
these keys:

```json
{"requests": {"version": "2.34.2", "tuned": false, "calls": 244, "precision": 0.9877, "recall": 0.9836, "f1": 0.9856,
              "grep_f1": 0.0, "tier": ["ast"]},
 "zod": {"version": "43ef18...", "tuned": true, "calls": 2239, "precision": 0.9957, "recall": 0.9343, "f1": 0.9641,
         "tier": ["native"]}}
```

Numbers are rounded to 4 decimals; `grep_f1` only for Python (its value above is a placeholder); `tier` is the sorted list of
tiers that parsed the project's files. No run time in the file.

### Tests first (no download, no jedi, no Node)

1. `compare(baseline, fresh)`: equal passes; F1 lower by exactly .01 passes and by .0101 fails; precision lower by .0001 fails;
   recall lower alone within the F1 limit passes; a project not chosen is ignored; a chosen project with no baseline entry fails
   and is named. Compare rounded integers of 1/10000, not floats.
2. With `measure` patched to return the committed numbers and the result path in a scratch folder: `main(["--check"])` returns
   0, and 1 after one F1 in the copy is raised by .02. `--check` changes no file.
3. Exit 2, not 1 and not a skip: `shutil.which("node")` patched to `None`; jedi not importable; a TypeScript entry whose tiers
   hold anything but `native`. Same for `--write`, which then leaves the file unchanged. Node is needed only when a TypeScript
   project is chosen, jedi only for a Python one.
4. `--language python` chooses five projects, no names and no language ten; an unknown name is an error that lists the known
   ones; `--write` for one project keeps the other entries.
5. Cache keys: another version, or one changed byte in a copy of the truth script, gives another reference path; neither
   changed gives the same path. A `fetch` interrupted midway (patched `subprocess.run` that creates files and raises) leaves
   nothing a later `fetch` accepts.
6. `HOME` equals its old value after `main` returns and after it raises, and the temporary folder is gone.
7. `scopes` and `enclosing` of `truth_python.py` import with `jedi` blocked in `sys.modules`.

### Steps

1. `truth_python.py`: import jedi inside `main`, so the grep baseline's helpers import without it.
2. `run.py`: argparse with names, `--write`, `--check`, `--language`; no fourth flag. `main(argv) -> int`. `measure` returns
   the entry; printing the row is separate and keeps today's text. Check Node and jedi before any download.
3. Sources go to `.cache/<name>-<version[:12]>/`, the reference to `.cache/<name>-<version[:12]>-<sha256(truth script)[:8]>.json`.
   Download into a temporary sibling and rename; write the reference the same way.
4. `HOME`: a `TemporaryDirectory(prefix="srag-", dir="/tmp")` for every run, Python included, restored and removed in `finally`.
   **Move it before the first import of `streamrag`**: `languages/registry.py` computes the socket folder from it at import.
   Set `PYTHONUSERBASE` to `site.getuserbase()` first, or a child no longer sees packages in the user's site folder.
5. Tiers. `NativeExtractor.extract` falls back in silence (`streamrag/parsers/wrapper.py`). Build the registry in `build()`
   with `create_default_registry()`, pass it as `DeltaGraphBridge(extractor_registry=registry)`, and replace the `_fallback` of each
   `NativeExtractor` in `registry._extractors` (a **list**) with a recorder that notes the tier and the file and calls the original.
   A file with no recorded fallback was parsed by `native`; Python is `ast`. Product code does not change. Phase 9 moves the run
   to `index_project`, phase 12 reads the stored tier.
6. Keep today's bridge calls: `process_change`, `resolve_all_edges`, `ParserDaemonManager`.
7. **Fix the hash seed.** The graph differs with `PYTHONHASHSEED`: zod gave P .995716 R .934346 with seeds 0 and 3, and
   P .995240 R .933899 with seeds 1 and 2; the other nine did not change. `--check` fails on any precision drop, so without
   a fixed seed it would fail at random. In the `if __name__ == "__main__":` block only, when `PYTHONHASHSEED` is not `0`, set it
   and `os.execve` the same command. Not in `main()`: the tests call that. A comment gives the reason. Which line causes it was
   not found; D-24, D-33 and D-34 (phases 6 and 8) demand results that do not depend on the seed.
8. `.gitignore`: delete lines 15-17 (the comment, `benchmarks/results/` and a blank line). `benchmarks/accuracy/.cache/` stays.
9. Run all ten, `--write`. Compare with README's table at 2 decimals before you accept it: they agree today for every project.
   A difference is a fault of your change; find it. Never type a number by hand. Note jedi's version in the docstring:
   `jedi==0.20.2` reproduced the cached references of `requests` and `typer` exactly.
10. Docstring: how to run; a baseline change is a reviewed commit of the result file in the same change; a project someone debugs
    the resolver with becomes `tuned=True` for good and leaves the README table.

**`tests/test_launch_paths.py`.** No network, nothing outside the test's folder.

- `launch.main`: `environment_ready` patched to true and `os.execve` recorded. It starts `VENV_PYTHON -m streamrag.cli` with the
  arguments, and `PYTHONPATH` starts with the repository and drops entries containing `$`. A too old Python returns 1; a failed
  `install` returns 1. Patch `sys.argv` too.
- Environment build: patch `launch.STATE`, `VENV`, `VENV_PYTHON`, `run` and `shutil.which`, once with `uv` and once without. The
  commands are the documented ones, `.requirements` is written after the last command, and a `run` that raises leaves no
  `.requirements`. `environment_ready` must be false at first. Do not assert `--clear`: D-03 removes it in phase 13. Import
  `launch` as `tests/test_launch_regressions.py` does (`monkeypatch.syspath_prepend`).
- `bin/streamrag`: copy it to `<tmp>/app/bin/`, with a stub `<tmp>/app/scripts/launch.py` that prints its arguments; call it
  through a symlink in another folder, from a third folder, with a space in one argument.
- `install.sh`: `HOME` in the test's folder and `STREAMRAG_SOURCE` pointing at a local git repository whose `bin/streamrag` is a
  stub that logs its arguments. Commit with `git -c user.name=t -c user.email=t@t` and add the tag `v3.0.0` (phase 13 installs
  from tags). First run: clone, link in `~/.local/bin`, `setup` called. Second run after a new commit: the clone is updated. No
  agent registration is attempted, because the stub does nothing.
- `test_install_fails_when_setup_fails`: `xfail(raises=AssertionError, strict=False, reason="D-04, built in phase 13")`; today
  `|| true` hides it (`install.sh:23`).

### Traps

- The present `.cache` has the old names, and its five TypeScript entries are symlinks into a scratch folder. The new names
  ignore them, so the first run downloads all ten: it needs the network, `pip` in `$PY` and `git`. Do not delete the old cache;
  report that it can be deleted. If a download fails, say so; do not leave a project out.
- `ProcessPoolExecutor` uses forkserver on Python 3.14: patches made in a test do not reach workers. Run a single project in
  the same process, and test through that path.
- Restore the environment in `finally` also for `PYTHONUSERBASE`. Stop the parser even when a worker raises.
- `os.environ["STREAMRAG_DISABLE_DAEMON"]` and other names: see the rule on settings under "Facts".

### Done when

- `$PY -m pytest tests/test_benchmark_accuracy.py tests/test_launch_paths.py -q` passes with one expected failure, without
  jedi, Node or network.
- `$PY benchmarks/accuracy/run.py --check` exits 0, twice in a row; `--check --language python` prints five projects and exits 0.
- In a scratch copy (`cp -a . "$T/w"`) with one baseline F1 raised by .02, `--check` exits 1.
- `PATH=/nonexistent $PY benchmarks/accuracy/run.py --check` exits 2.
- `git check-ignore -q benchmarks/results/accuracy.json` exits 1, and
  `$PY -c "import json; d=json.load(open('benchmarks/results/accuracy.json')); assert len(d)==10 and all(e['tier'] in (['ast'],['native']) for e in d.values())"`
  exits 0.
- `ls -d /tmp/srag-*` prints the same list before and after a run (folders of older runs are there already; leave them).

---

## After all four packages

Run by whoever finishes last, alone on the machine:

1. `$PY -m pytest tests/ -q --require-native` is green (15 expected failures from this phase: 14 contracts, 1 install).
2. `$PY docs/architecture/register.py` prints `150 unique ids`.
3. `$PY benchmarks/accuracy/run.py --check` exits 0. P01-c's lint edits touch the bridge, so this also proves they changed no
   behaviour.
4. `ruff check --select E9,F streamrag hooks scripts tests benchmarks` exits 0.

The macOS job is proved only by a CI run after a push. Say that it was not run; do not push for it.

## What later phases must know

- Behaviour changes are followed in `tests/contract_kit.py`; `tests/test_contracts.py` keeps its names. In each phase one package
  owns both. A phase that changes a limits row, a step or a bullet changes its "Contract tests" row in the same change.
- Marks by phase: 4 (`test_a_failed_first_index_is_reported`, `test_a_newer_client_replaces_an_older_daemon`,
  `test_the_proxy_reports_a_daemon_error`, `test_the_proxy_never_answers_from_a_saved_graph`), 7
  (`test_a_failed_parse_is_announced`), 8 (rename, file removal, broken save, missing import, unknown package), 9
  (`test_the_cap_holds_after_questions`), 10 (two hook tests), 12 (`test_a_comment_in_javascript_changes_nothing`), 13
  (`test_install_fails_when_setup_fails`). Phase 17 removes what is left.
- Phase 2: the `ask_graph` row leaves the Tools table; `STREAMRAG_LLM_MODEL` leaves SETUP.md; `LEAVING` keeps only
  `STREAMRAG_PROACTIVE`, which phase 3 removes; the symlink leaves `conftest.py`. Its timing-test step is done here.
- Phase 5 points `registered_tools()` at `mcp_tools/table.py`.
- Phase 8 records the baseline again; phase 9 moves `run.py` to `index_project`. Whether the fixed hash seed can go is decided
  when phase 8 has made results independent of it.
- Phase 16: only the rest of D-41. The flags, cache keys, `HOME` handling and `tests/test_benchmark_accuracy.py` exist. It also
  deletes `tests/performance/`, the `benchmark` marker and `addopts`.
