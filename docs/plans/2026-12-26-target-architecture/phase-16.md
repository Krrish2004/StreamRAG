# Phase 16: Measurement (the rest of D-41, plus the `summary_ms` line of D-10)

Order of work, item 16: "The rest of D-41. Before the next phase: `scale.json` and `agent.json` are committed, README
numbers are checked against the three files, and the agent run reports tool-use rate per model."

Four packages, built at the same time in one working copy. No file is in two of them.

| Package | Owns |
|---|---|
| P16-a Accuracy run finished, nightly workflow | `benchmarks/accuracy/*`, `benchmarks/results/accuracy.json`, `.github/workflows/benchmark.yml` |
| P16-b Scale and the smoke limit | `benchmarks/scale.py`, `benchmarks/results/scale.json`, `tests/test_scale_smoke.py`, `tests/performance/` (deleted), `pyproject.toml`, `.github/workflows/correctness.yml` |
| P16-c Agent harness | `benchmarks/agent/run.py`, `benchmarks/agent/questions.py`, `benchmarks/results/agent.json` |
| P16-d Published numbers | `README.md`, `CLAUDE.md`, `CHANGELOG.md`, launch text, two guide pages, `assets/gallery/7-accuracy.png` (deleted) |

Order inside the phase: all four start at once against the frozen interface below. P16-a lands `projects.py` FIRST (it
is small), because b and c import it. P16-d codes against sample JSON and edits the README numbers last, when the three
files are final. **The real scale run is alone on the machine**: after a's and c's runs, before P16-d's last step.

## What is already built, and by whom (not work for this phase)

| Phase | Part of D-41 |
|---|---|
| 1 | `--write`, `--check`, `--language` in `run.py`; `accuracy.json`; removal of `.gitignore:16-17` |
| 2 | the older benchmark code is deleted (D-42) |
| 3, 4 | `scale.py` moved from `daemon_client` to `streamrag.ipc`, and to `state` in ping |
| 8 | the accuracy baseline is recorded again, difference reviewed |
| 9 | the accuracy run builds with `index_project(root, files)` from `streamrag/daemon/ingest.py` |
| 10 | `benchmarks/agent/hook_note_check.py`, `benchmarks/results/hook_note.json` (D-23). **Do not edit either** |
| 12 | `ParserDaemonManager` is gone; a stored tier per file; `index_project` closes the parser child |
| 13 | extras merged: `pip install -e ".[dev]"`; `streamrag stop --all`; `STREAMRAG_STATE_DIR` |
| 14 | the `dashboard` reply carries `summary_revision` and `summary`; the builder is `streamrag/overview.py` |
| 15 | the when-to-call sentence is final. This phase measures that text and must not change it (D-13) |

**Read the current files first.** Check each row with one grep. Line numbers below are those of 3.0.0. If a small piece
of a benchmark file is missing, build it in the owning package here; if product code is missing, report it.

Ground rules: `python` is not on PATH on this machine; use the project's test virtual environment (written `$PY`).
Never `git stash`, `checkout`, `clean` or `restore` in the shared copy. Do not edit `decisions.md`.

## Frozen interface

```python
# benchmarks/accuracy/projects.py  (P16-a). Standard library only; no work at import.
class Project(NamedTuple):
    name: str; language: str; source: str; version: str; folder: str; tuned: bool
    wheel_python: str = ""        # "3.13": fetch that wheel when the running Python has none
PROJECTS: list[Project]           # the ten of today, unchanged
def by_name(name: str) -> Project # KeyError that names the known projects
def fetch(p: Project) -> str      # source folder; downloads once
def truth(p: Project) -> dict     # {"files": [...], "calls": [[file, name, caller file, caller], ...]}; fetches itself
```

Import as `from benchmarks.accuracy.projects import ...` with the repository root on `sys.path` (`benchmarks` is a
namespace package; add no `__init__.py`). Importing any benchmark module starts nothing and does not change `HOME`.

Result files: UTF-8, `indent=1`, `sort_keys=True`, final newline, written to a temporary file then `os.replace`.

```jsonc
// accuracy.json: the shape phase 1 committed. KEEP its keys; D-41 fixes the content per project:
// version, tuned, calls, precision, recall, f1, grep F1 (Python only), tier. Do not add run time.

// scale.json (P16-b). Exactly two cases.
{"cases": {"scipy": {"pin": "scipy==X.Y.Z", "symbol": "...", "file": "...", "files": 1002, "links": 46700,
     "cpus": 24, "python": "3.14.0", "system": "Linux", "first_index_s": 18.0,
     "question_ms": {"median": 10, "max": 20}, "edit_ms": {"median": 90, "max": 1500},
     "restart_s": 1.5, "rss_mb": 320, "summary_ms": 65},
  "generated-100": { /* same keys; "pin": "generated-100@<first 12 hex of the sha256 of the files>" */ }}}

// agent.json (P16-c). One entry per run file and arm. null = the run did not record it.
{"edit_channel": "hook",                 // or "notice"; see P16-c step 6
 "units": {"tool_result_tokens": "estimate: characters / 4, mean per tool call"},
 "entries": [{"file": "2026-12-25-random.json", "arm": "tools", "model": "sonnet", "set": "callers",
   "config": "default", "projects": ["aiohttp", "jinja2", "typer", "werkzeug"], "questions": 8, "runs": 16, "errors": 0,
   "tool_use_rate": 0.0, "score": 1.0, "input_tokens": null, "tool_result_tokens": null, "total_tokens": 53282,
   "cost_usd": 0.0327}]}
```

`total_tokens` (input, cache and output together) is what the old runs stored and what the README table shows, so it
must be in the file for the README check to have a source.

---

## P16-a Accuracy run finished, and the nightly workflow

**Decision text (D-41).** "The reference cache is keyed by project name, pinned version and the hash of the truth
script. Every run moves `HOME` to a temporary directory and removes it at exit." "`--write` and `--check` exit 2 when a
TypeScript project was parsed by any tier other than `native`, or when Node or jedi is missing; a project is never
skipped." "`.github/workflows/benchmark.yml` has two triggers, a nightly schedule and `workflow_dispatch`, and one job:
`python benchmarks/accuracy/run.py --check`." "CI commits nothing."

| | |
|---|---|
| create | `benchmarks/accuracy/projects.py`, `tests/test_benchmark_accuracy.py` (extend it, or the file phase 1 made for the flags: `grep -rln "accuracy" tests`) |
| modify | `benchmarks/accuracy/run.py`, `benchmarks/accuracy/truth_python.py`, `benchmarks/results/accuracy.json`, `.github/workflows/benchmark.yml` |

`truth_typescript.js` does not change: its `require` (line 6) still finds `parsers/typescript/node_modules`.

### Tests first (no download, no jedi, no Node)

1. The comparison: equal passes; F1 lower by exactly .01 passes and by .0101 fails; precision lower by .0001 fails;
   recall lower alone within the F1 limit passes; a project not chosen is ignored; a chosen project with no baseline entry
   fails and is named.
2. With `measure` patched to return the committed numbers and the result path patched to a scratch copy: `main(["--check"])`
   returns 0, and 1 after one F1 in the copy is raised by .02. `--check` changes no file.
3. Exit 2, not 1 and not a skip: `shutil.which("node")` patched to `None`; `jedi` not importable; a measured TypeScript
   entry whose tiers include `tree-sitter`. Same for `--write`, which then leaves `accuracy.json` unchanged.
4. `--language python` chooses five projects, no names and no language ten; `--write` for one project keeps the others.
5. Cache keys: another version, or one changed byte in a copy of the truth script, gives another reference path;
   neither changed gives the same path. `fetch` interrupted midway (patched `subprocess.run` that creates files and
   raises) leaves nothing a later `fetch` accepts.
6. `HOME` equals its old value after `main` returns and after it raises, and the temporary folder is gone.
7. `from benchmarks.accuracy.truth_python import scopes, enclosing` works with `jedi` blocked in `sys.modules`.
8. Workflow, read as text (PyYAML is not a dependency): it holds `schedule:`, `workflow_dispatch:` and
   `benchmarks/accuracy/run.py --check`, and none of `pull_request`, `push:`, `tests/performance`, `git push`, `git commit`.

### Steps

1. **`projects.py` first.** Move `Project`, `PROJECTS`, `fetch`, `truth` out of `run.py` (28-76 in 3.0.0). It has three
   users: accuracy, scale (SciPy) and agent (questions). Sources go to `<CACHE>/<name>-<version[:12]>/`, the reference to
   `<CACHE>/<name>-<version[:12]>-<sha256(truth script)[:8]>.json`. Download into a temporary sibling folder and rename
   it; write the reference the same way. `wheel_python` adds `--python-version X --only-binary=:all:` to
   `pip install --no-deps --target`.
2. `truth_python.py:13`: import jedi inside `main`, so the grep baseline's helpers import without it.
3. `run.py`: finish what phases 1, 9 and 12 left against the text above. Check Node and jedi before any download, for
   the languages chosen. The three flags are `--write`, `--check`, `--language`; add no fourth.
4. Move `HOME` for every run, Python included, in a `TemporaryDirectory`, and restore it. Drop `STREAMRAG_STATE_DIR` from
   the environment for the run, or the user's own state directory is used in place of the temporary one.
5. Tiers: read them from `bridge.export_state()` (per file `{hash, tier}`, D-27, D-39) after `index_project` is ready.
   Use no underscore attribute.
6. `benchmark.yml`, rewritten: `on: schedule` (one nightly cron) and `workflow_dispatch`; one job on `ubuntu-latest`,
   one Python, Node 20, `npm ci` in `parsers/typescript`, `pip install -e . jedi==<the version the baseline was made
   with>`, `python benchmarks/accuracy/run.py --check`. No matrix, no artifacts, no scale job, no agent job. `permissions:
   contents: read`. Pin jedi: its version changes the reference as much as the script does.
7. Docstring: how to run; a baseline change is a reviewed commit of the result file in the same change; a project
   someone debugs the resolver with becomes `tuned=True` for good and leaves the README table.
8. Run all ten with `--check`. If it fails, find the cause: a regression is reported, not overwritten. Run `--write` only
   when the entries changed for a reason you state in the report (for example the new truth script, or a missing `tier`).

### Traps

- Five TypeScript entries of the present `.cache` are symlinks into another session's scratch folder, and all ten have
  the old names. The new names ignore them. Do not delete the old cache; report that it can be deleted.
- With `HOME` moved, a child interpreter no longer sees packages in the user's site folder, jedi included. Use a virtual
  environment, and set `PYTHONUSERBASE` to `site.getuserbase()` before moving `HOME`.
- `ProcessPoolExecutor` uses forkserver on Python 3.14+: patches made in a test do not reach workers. Run a single
  project in the same process, and test through that path.
- `run.py` maps node names to the reference's names. An F1 change may be a mapping error: read the disagreeing pairs.
- Every `STREAMRAG_` name used under `benchmarks/` or `tests/` must be a row of SETUP.md's settings table (D-43).

### Done when

- `$PY -m pytest tests/test_benchmark_accuracy.py -q` passes without jedi, Node or network.
- `$PY benchmarks/accuracy/run.py --check` exits 0; `--check --language python` prints five projects.
- In a scratch copy of the repository (`cp -a . "$T/w"`) with one baseline F1 raised by .02, `--check` exits 1.
- `--check` with `node` off PATH exits 2.
- `grep -n "daemon_client\|ParserDaemonManager\|process_change\|resolve_all_edges" benchmarks/accuracy/run.py` is empty.
- `git check-ignore -q benchmarks/results/accuracy.json` exits 1 and the file holds ten projects, each with a `tier`.

---

## P16-b Scale and the smoke limit

**Decision text (D-41).** "With no arguments it runs two cases and writes `scale.json`: a SciPy release pinned in the
script with `==`, fetched into the cache the way the accuracy projects are, with the symbol and the file pinned beside
it; and 100 generated Python files. `--project PATH --symbol NAME --file REL` runs another Python project and writes
nothing; one of the three without the others is an error with a usage line. Each case records the pin, the file count,
the CPU count, the Python version, first index, question time, edit-then-answer time, restart time, the daemon's
resident memory from psutil, and `summary_ms`." "`tests/test_scale_smoke.py` starts a real daemon on 1,000 generated
files that contain calls and asserts state `ready` in under 60 s (design constant). It is marked `integration` and runs
in the default suite. `tests/performance/` is deleted whole."
**(D-10)** "`benchmarks/results/scale.json` contains `summary_ms` for the pinned SciPy case of D-41 (target: under 100 ms)."

| | |
|---|---|
| create | `benchmarks/results/scale.json`, `tests/test_scale_smoke.py`, `tests/test_benchmark_scale.py` |
| modify | `benchmarks/scale.py`; `pyproject.toml` and `.github/workflows/correctness.yml` only if step 7 finds something |
| delete | `tests/performance/__init__.py`, `tests/performance/conftest.py`, `tests/performance/fixtures.py`, `tests/performance/test_benchmarks.py` |

Nothing outside `tests/performance/` imports it (grepped at 3.0.0; grep again). Skip what an earlier phase deleted.

### Tests first

`tests/test_benchmark_scale.py`:
1. `generate(folder, count)` writes `count` files that parse, is identical in two runs, and its `calls` cross files
   (index 20 files with `index_project` and find a `calls` link with its ends in two files).
2. `main(["--symbol", "x"])`, and each other incomplete combination, exits 2 with a usage line and starts nothing.
3. `integration`, `real_daemon` fixture: one case on 5 generated files returns every key of the contract with
   `files == 5`, `rss_mb > 0`, `summary_ms > 0`, and leaves no daemon running. `HOME` is restored.
4. `--project` with all three writes no file; with no arguments (`measure` patched) `scale.json` holds exactly the two cases.

`tests/test_scale_smoke.py`: `pytestmark = pytest.mark.integration`, `real_daemon`, `READY_LIMIT_S = 60`, 1,000 files from
`benchmarks.scale.generate`, `ipc.ensure_daemon`, then ping until `state == "ready"` against a `time.monotonic()`
deadline; stop the daemon in `finally`. Assert `total == 1000` too.

### Steps

1. `scale.py`: argparse with the three options and nothing else.
2. SciPy: a `Project` with `wheel_python`, fetched with `projects.fetch`, because the Python here is newer than SciPy's
   wheels. README says 1,002 files; prefer the release whose wheel has that count, else the newest, and README follows the
   JSON. Pin symbol and file as constants; the file must import or define the symbol, and the symbol must have callers.
3. Protocol: `ipc.ensure_daemon(project, 15)` returns the ping of a daemon past `loading`; then ping until `ready`.
   `degraded` ends the run with its `reasons`. Every `call_tool` needs `deadline_ms`. An outcome other than `Ok` ends the
   run with its code. The first-index clock starts before `ensure_daemon`.
4. Process and memory: ping has no process id. Find the daemon once with psutil by its command line, which holds the
   temporary project path. `rss_mb` is `memory_info().rss` of the daemon alone, after the 30 questions. Say "resident memory".
5. Restart: send `shutdown`, `process.wait()`, start again (this replaces `time.sleep(1)`). Do it three times;
   `restart_s` is the median.
6. `summary_ms`: after each of the three restarts, ask one question, then time the first `dashboard` request with
   `summary_revision: null`: D-10 builds the first summary on that request. Record the median. The docstring says it includes
   one socket round trip. Never time a second request on the same daemon: it is served from the cache.
7. Delete `tests/performance/`. Then `grep -n "benchmark" pyproject.toml .github/workflows/correctness.yml tests/*.py`:
   when a `benchmark` marker, an `addopts` filter or a `-m "not benchmark"` was kept for that folder, remove it (D-42: one
   marker, `integration`, and no `-m` filter in CI), with the assertion of any test that expects it.
8. Run it alone on the machine and commit `scale.json`.

### Traps

- `grep -rn "perf_counter" tests` must stay empty (D-42). Use `time.monotonic()` in tests.
- Make the temporary home with `dir="/tmp"`: the macOS default makes the socket path too long.
- Unset `STREAMRAG_STATE_DIR` and `STREAMRAG_DISABLE_DAEMON` for a real run, or the user's daemon directory is used.
- Answers can be cut and hubs are cut at 30: test `file in result` on the symbol just added, never the caller list.
- The appended code must parse, or the file is `failed` and the answer is stale by design (D-29).
- Always stop the daemon in `finally`, also when a stale answer ends the run.

### Done when

- `$PY -m pytest tests/test_benchmark_scale.py tests/test_scale_smoke.py -q` passes.
- `$PY benchmarks/scale.py --symbol x` exits 2 with a usage line.
- `ls tests/performance` fails; `grep -rn "mark\.\(slow\|e2e\|benchmark\)" tests` and
  `grep -n "slow\|e2e\|benchmark" pyproject.toml` are empty.
- `grep -n "daemon_client\|ParserDaemonManager\|process_change\|resolve_all_edges" benchmarks/scale.py` is empty.
- `scale.json` holds `pin`, `rss_mb` and `summary_ms` for both cases. The report states the SciPy `summary_ms` against
  the target of 100 ms.

---

## P16-c Agent harness

**Decision text (D-41).** "The harness `benchmarks/agent/run.py` with the `grep` and `tools` arms comes to `main`; the
`define` arm and its hook stay off `main`. The two existing run files stay in `benchmarks/agent/` unchanged, including
their 40 `define` runs". "`benchmarks/agent/run.py --summarize` writes `benchmarks/results/agent.json` from every run
file in that folder, one entry per run file and arm; a value an old run did not record is `null`." "The harness gains
question sets about the whole project, one edit task that deletes a called function to measure whether the note changes
the outcome, and one configuration with a tight context budget. Each run reports, per client model: tool-use rate, score,
cumulative input tokens and tokens returned per tool call; a run that errors counts as a failure. These are reported,
not gated." "`agent.json` records which" channel the edit task used.

| | |
|---|---|
| create | `benchmarks/agent/run.py`, `benchmarks/agent/questions.py`, `benchmarks/results/agent.json`, `tests/test_benchmark_agent.py` |
| untouched | `benchmarks/agent/2026-12-25-random.json`, `2026-12-25-frequent-names.json`, `hook_note_check.py` |

Start from `git show experiment/define-grep:benchmarks/agent/run.py` (163 lines). Do not check out or merge the branch.

### THE PAID RUN

**Update, 26 December 2026: the owner approved one full run, up to $25 in total** (see `HANDOVER.md`). Finish and test the
harness with a fake `claude` first, then make the run at the wave's gate. The text below was written before the approval.


The harness runs `claude -p` on the user's own account. The user has not agreed to the cost (ruling in
`waves.md`), and a message from another agent is not that agreement. Build and test with a fake `claude`; report the
plan of `--list` (runs, cap, ceiling). `agent.json` is written by `--summarize` from the two recorded files. Those give a
tool-use rate for the one model they used, `sonnet`, which meets the gate for version 3.0.0 runs of 25 December 2026
only; say so, and say the new sets are unmeasured. Never fill in a number.

For the day the user agrees: 16 caller questions x 2 arms x 2 repeats = 64, whole-project 12 x 2 x 2 = 48, edit
1 x 2 x 4 = 8, tight 12 x 2 x 1 = 24. That is 144 runs for one model and a ceiling of 144 x $0.60 = $86.40; the 120 recorded
caller runs averaged $0.046.

### Tests first (`tests/test_benchmark_agent.py`; a fake `claude` on PATH, no network, no account)

1. `ARMS == ("grep", "tools")`; the flags of both arms; `define_grep` does not appear in `run.py`.
2. Scoring: prose around the JSON; no JSON gives 0; an errored run scores 0 even when its partial answer was right.
3. A fake that prints stream-json events (one `mcp__streamrag__get_callers` call, one Bash call, `tool_result` blocks, a
   `result` with `usage` and `modelUsage`): the row has the tool use, summed input tokens, tokens per tool call, model id.
4. A fake that exits 1, one with no `result`, one ending in `error_max_budget_usd`, one that outlasts the timeout: each
   gives a row with its error and score 0, and the other runs finish and are written.
5. `--summarize` on the two recorded files gives six entries. Checked by hand from the data: random: grep, tools and define
   all score 1.0000 over 16 runs with total tokens 49,072, 53,282 and 48,638; frequent: .9821, .9821 and .9405 over 24 runs
   with 70,437, 69,102 and 77,448. `tool_use_rate` is 0.0, `questions` 8, `input_tokens` and `tool_result_tokens` null in
   all six. The recorded files are unchanged byte for byte. `hook_note_check.py` and other non-JSON files are ignored.
6. Whole-project questions on a small hand-written reference, expected answers worked out by hand.
7. The edit scorer: every former caller changed gives 1, untouched callers 0, half .5, a file that no longer parses counts
   as not fixed, the function still defined gives 0.
8. `edit_channel` is `hook` when `hooks/hooks.json` registers `PostToolUse`, else `notice` (both cases with copies).
9. `--list` starts no process and prints runs and ceiling. A run without `--yes` prints the same and exits 2.

### Steps

1. `questions.py`: everything is derived from `projects.truth()`, so the reference never comes from StreamRAG. Same
   seeded draw for every arm and model. Sets, chosen with `--set`:
   - `callers`: today's question with today's draw, `--min-matches` included, so results compare with the recorded ones.
   - `project`: 4 each of `impact` (every file holding a function that reaches X in at most two call steps), `hubs` (the
     five functions with the most distinct callers; skip a project with a tie at place five) and `dependents` (every
     file that calls into file F). Answers are JSON arrays, scored by F1.
   - `edit`: **one** pinned task: delete function X from file F and leave the project working; X has 3 to 10 callers in at
     least two files. Score: the share of former callers that no longer mention X, judged with `ast`; 0 when X is still
     defined.
   - Projects: the five held-out Python ones. Record which were drawn; the old data has four because requests never was.
2. `run.py`: **one run file per invocation**, so "one entry per run file and arm" stays exact: one set, one configuration
   (`--tight` or default), one `--model`. `--out` defaults to `benchmarks/agent/<date>-<set>[-tight].json`; keep `model`,
   `seed` and `runs`, and add `set`, `config`, client version and the resolved model id. An old file has no `set`: read it as
   `callers`, `default`.
3. `tools` arm: `--plugin-dir ROOT` (hook, skill, commands) and `--mcp-config` with
   `{"command": "<ROOT>/bin/streamrag", "args": ["mcp"]}`; `--strict-mcp-config` ignores the plugin's own `.mcp.json`. Accept
   both prefixes, `mcp__streamrag__` and `mcp__plugin_streamrag_streamrag__`.
4. Isolation: `STREAMRAG_STATE_DIR` under `--work`, never the user's. `HOME` stays, because the login is there. Before
   timing, run `bin/streamrag status` once per copy: it builds the environment and waits for the index. At the end
   `bin/streamrag stop --all` with the same state directory, in `finally`.
5. The edit set allows `Edit` and `Write` and has its own copy per run; other sets share a copy with those tools disallowed.
   Each copy gets `git init` and a commit, so the diff can be stored.
6. The edit task runs after the gate of D-23 has an outcome. Read the channel from `hooks/hooks.json`, store it per edit
   row, and write it as `edit_channel`. With `--include-hook-events` store whether the note was shown, or, in the notice
   case, whether a `broken_callers` line reached the agent.
7. `--tight`: `claude --autocompact` accepts no less than 100k tokens, and these tasks seldom reach that. Look in the
   current Claude Code settings reference for a lower limit; else chain the questions of one project in one session until
   100k is passed. Count compaction events per row; a tight run without one is marked as such. The docstring says a
   small budget is a proxy, as the paper does (Sections 4 and 8). A live check costs money: leave it for the paid run.
8. Tokens: `input_tokens` = input + cache creation + cache read of the final result. The stream gives no count per tool
   result: characters / 4, called an estimate.
9. `tool_use_rate` is the share of ALL runs of the entry with at least one StreamRAG tool call, for every arm.

### Traps

- `subprocess.run(timeout=...)` raises and `pool.map` then loses every other result. Catch per run, write rows as they end.
- Refuse a `--work` inside the repository: without its own `.git`, a copy would resolve to the StreamRAG checkout.
- Rows hold tool inputs with absolute paths. Replace the work folder by `WORK`, as the recorded files have it.
- An installed StreamRAG may load in the `grep` arm in spite of `--setting-sources ""`. Fail when the `init` event of that
  arm lists a streamrag tool.
- Shuffle the jobs with the seed: the first arm pays for the prompt cache.
- Do not touch the server instructions or the skill after seeing results (D-13).

### Done when

- `$PY -m pytest tests/test_benchmark_agent.py -q` passes with no account and no network.
- `$PY benchmarks/agent/run.py --summarize && git diff --exit-code benchmarks/results/agent.json` exits 0 once committed.
- `git ls-files benchmarks/agent` lists `run.py`, `hook_note_check.py` and the two run files, and
  `git diff --stat HEAD -- "benchmarks/agent/2026-12-25-*.json"` is empty.
- `grep -rn "define_grep" benchmarks/agent/*.py hooks` is empty.
- Every entry of `agent.json` has `tool_use_rate`, `score`, `input_tokens` and `tool_result_tokens`, and the file has
  `edit_channel`.

---

## P16-d Published numbers

**Decision text (D-41).** "Every number in `README.md` and in this guide is checked against the three files by a test. A
number with no producing script ("33 s with the machine busy", "about 320 MB", "about two seconds" for 100 files) is
produced by `scale.py` or deleted in the same change. The chart `assets/gallery/7-accuracy.png` and its line in `README.md`
are deleted". "README is corrected to four projects and to 8 questions repeated." "The README's scale table is regenerated
from the first pinned run."

| | |
|---|---|
| create | `tests/test_published_numbers.py` |
| modify | `README.md`, `CLAUDE.md`, `CHANGELOG.md`, `docs/launch/product-hunt.md`, `docs/architecture/README.md`, `docs/architecture/modules/quality.md` |
| delete | `assets/gallery/7-accuracy.png` |

No generator script: the tables are edited by hand from the JSON and the test holds them. (D-41 asks for a check only.)

### Tests first (`tests/test_published_numbers.py`)

1. Accuracy table: every number equals `accuracy.json` at the printed precision (tolerance half a unit of the last place).
   Every project with `tuned: false` has a row and no tuned one has.
2. Agent table and its prose: runs, scores, tokens, number of projects, questions, repeats, "In all 40 runs", each from
   the `callers` entries of `agent.json`.
3. Scale table and its prose: files, links, CPUs, every time, memory and the 100-file line, from `scale.json`.
4. Completeness: every number in README's "Benchmarks" section is covered by 1 to 3 or stands in a short list in the test
   with its reason (the "80+" threshold, version numbers). A new number without a source fails.
5. The guide: `docs/architecture/README.md` holds no benchmark number. A match of `F1 of`, or of a duration or size
   (`\d[\d.,]*\s?(ms|MB|s|seconds)\b`), must be in a list of design constants and existing values in the test.
   `decisions.md` and `modules/` are left out: a measured number there carries the command that repeats it (D-43).
6. `docs/launch/product-hunt.md`: "F1 of .93 to 1.00" and "eight" equal the range and the count in `accuracy.json`.
7. Absent from README: `five Python projects`, `machine busy`, `7-accuracy`, `BENCHMARK_REPORT`.
8. The parser itself fails when one digit of a README copy is changed, so the test cannot pass by matching nothing.

### Steps

1. README "Benchmarks" (3.0.0 lines 82 to 129; read it as it is now):
   - Accuracy: delete line 87 and the image file. Update the table from `accuracy.json`.
   - Agent: four projects (aiohttp, jinja2, typer, werkzeug), 8 questions asked 2 times and 8 asked 3 times. Date the
     table: runs of 25 December 2026, version 3.0.0. Correct "it used more tokens and was no more accurate": the `define`
     entries say 48,638 tokens against 49,072 at equal score for any function, and 77,448 against 70,437 with .94 against
     .98 for frequent names. "We have not tested larger projects, real edits, or whole-project questions" stays true.
   - Scale: from `scale.json`. Delete "33 s with the machine busy". Memory and the 100-file line come from the file.
   - "Reproduce": the three commands, and a link to `benchmarks/results/`.
   State results as they are, also when they are worse than before.
2. `CLAUDE.md`, "Testing": `python benchmarks/accuracy/run.py --check` after changing extraction or resolution.
3. `docs/launch/product-hunt.md:29`: the gallery is images 1 to 6 and 8. Lines 39-40 follow the JSON. Line 53 stays.
4. `docs/architecture/modules/quality.md`: move the benchmark, smoke and workflow parts of the target to "Today", drop the
   problems this phase fixed, tick only the checks that hold, and state the release gate: two green checks on the commit to
   be tagged, the pull-request workflow and a `workflow_dispatch` run of `benchmark.yml`.
   `docs/architecture/README.md`: one sentence after the accuracy link on where the numbers live; no numbers.
   `CHANGELOG.md`: one entry under the unreleased heading.
5. When the three files are final: update the README numbers, read the diff, run the test.

### Traps

- README shows shares as `.99` and `1.00`, tokens as `49k`, and "under 0.1 s typical, 1.5 s worst". Print values the
  test can read: replace "about" and "under" with the measured value rounded.
- Do not rewrite old measurements in `decisions.md` or in evidence lines of `modules/*.md`.
- Do not edit README's prompt or install text: phases 13 and 15 settled it.
- Phase 17 redraws figures and edits the same guide pages later; leave figure references alone.

### Done when

- `$PY -m pytest tests/test_published_numbers.py -q` passes against the committed files.
- `grep -n "five Python projects\|7-accuracy\|machine busy" README.md` is empty; `ls assets/gallery/7-accuracy.png` fails.
- `git ls-files benchmarks/results` lists `accuracy.json`, `agent.json`, `scale.json` and `hook_note.json`.

## End of phase

`$PY -m pytest tests/ -q` is green, `run.py --check` exits 0 and the three result files are tracked. The phase report states
accuracy differences and their causes, `summary_ms` against its target, that the paid agent run was not made, and that the
workflow itself has not run on GitHub, because nothing is pushed.
If `hook_note.json` is missing because the live check of phase 10 was not run, report it; do not create it here.
