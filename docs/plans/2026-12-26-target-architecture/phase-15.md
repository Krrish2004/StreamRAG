# Phase 15: Prompts (D-13)

One package, P15-a. The server text, tool descriptions, generated skill table and manifests are held by one test
file and share one wording, so splitting them would only create a race on that wording. The code change is small.

"Order of work", item 15: "**Prompts.** D-13. Before the next phase: the generated tool table and the
static-instructions test pass." Nothing else is in this phase.

Read D-13 in `docs/architecture/decisions.md` first; it wins over this page. Line numbers are version 3.0.0. Phases 1
to 14 have moved code: find things by name.

## P15-a One positioning, static text, generated tool table

### Decision text to satisfy (D-13, shortened)

- One positioning everywhere: StreamRAG is a live map for questions about the whole project (what breaks when X
  changes, what depends on a file, cycles, unused code, paths between symbols, which files a task touches, what
  changed since the session began); grep is right for finding one name.
- Server instructions: one fixed string with a single when-to-call sentence for those questions.
- Instructions and descriptions contain nothing live: no counts, timestamps, versions or project paths.
- "instead of grep", "Use instead of Grep", "replace grep", "RECOMMENDED" and "answered in milliseconds" are removed
  from `mcp_server.py`, the tool modules, `plugin.json`, `marketplace.json` and `SKILL.md`.
- The tool table in `SKILL.md` is generated from `mcp_tools/table.py` by a contributor script,
  `python scripts/write_skill_table.py`, which rewrites the table between two marker comments and changes nothing
  else. A test calls the same function and fails when the file differs.
- `streamrag doctor` gains no flag for this (D-05 fixes its two forms: `doctor` and `doctor --json`).
- Skill and agent names become kebab-case. The version string in `SKILL.md` is removed.
- The wording of the when-to-call sentence changes only together with an agent-benchmark run (D-41).

### Files

| | Files |
|---|---|
| create | `scripts/write_skill_table.py`, `tests/test_prompts.py` |
| modify, code | `streamrag/mcp_server.py`, `streamrag/mcp_tools/table.py`, `streamrag/mcp_tools/navigation.py`, `streamrag/mcp_tools/overview.py` (docstrings only in the last two) |
| modify, prompts | `skills/streamrag-context/SKILL.md`, `agents/graph-analyzer.md`, `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json` |
| modify, docs | `CLAUDE.md`, `CHANGELOG.md`, `docs/architecture/modules/launch-cli.md`, `mcp-server.md`, `mcp-tools.md`, `quality.md` (same folder) |
| delete | none |

Not in this package: `streamrag/cli.py` and the `doctor` code, `commands/*.md`, `README.md`, `SETUP.md`, `decisions.md`.

### State you start from

| What | Version 3.0.0 | When you start |
|---|---|---|
| Instructions | `streamrag/mcp_server.py:289-293`, inline in `create_mcp_app` | Same function; stubs registered from `TOOLS` with `name=` and `description=`; `FastMCP` imported directly from `mcp.server.fastmcp`, version 1.x only (D-45) |
| Descriptions | Docstrings of the `register()` closures: `navigation.py:474-506`, `analysis.py:271-295`, `overview.py:508-532`, `tracking.py:81`, `visualization.py:420` | Third item of each entry of `TOOLS` in `streamrag/mcp_tools/table.py` (phase 5). The closures are gone. Phase 5 left plain provisional sentences |
| Module docstrings | `navigation.py:3` "These 5 tools replace grep", `overview.py:6` "THE KILLER FEATURE" | Perhaps already fixed by phase 5: look, then change only what is left |
| Skill | `:2` name with a space, `:4` version, `:10` "instead of grepping", `:12-24` table by question, `:26-31` three habits | Same without the `ask_graph` row (D-12, phase 2). `session_changes` is missing |
| Agent | `agents/graph-analyzer.md:2` `name: Graph Analyzer` | Same |
| Commands | `streamrag-ask.md:6`, `streamrag-context.md:6-7` | `ask_graph` removed from the first by phase 2. Already in line with the positioning |
| Manifests | `plugin.json:4`, `marketplace.json:4,11` | Same text; phase 13 may have raised `version` |

Exact hits of the D-13 grep in 3.0.0: both manifests, `mcp_server.py:291`, `navigation.py:3,474`, `overview.py:532`.
`SKILL.md:10` says "instead of grepping" and is a hit too. After phase 5 the hits in `overview.py` and at
`navigation.py:474` should be gone.

### Tests to write first: `tests/test_prompts.py` (new)

`ROOT` = repository root. Parse frontmatter with a few lines of string code; do not add a YAML dependency. Import the
script as `from scripts import write_skill_table` (`scripts/` has no `__init__.py` and works as a namespace package,
as `tests/test_query_script.py` did in 3.0.0).

1. `test_instructions_are_one_fixed_string`: import `INSTRUCTIONS` from `streamrag.mcp_server`; it equals a literal in
   the test. Comment beside the literal: changing the sentence needs an agent-benchmark run (D-13, D-41).
2. `test_instructions_and_descriptions_are_static`: for `INSTRUCTIONS` and every description in `TOOLS`: non-empty, no
   `re.search(r"\d{3,}")`, no `ROOT`, no home folder, no `__version__`.
3. `test_listing_is_the_same_for_every_project`: `create_mcp_app` for two `tmp_path` projects; the instructions and
   each listed tool's name and description are equal between them, and the descriptions equal the table's. Go through
   the real `mcp` library, which is a base dependency (D-03): no `importorskip`. `create_mcp_app` starts a background
   thread that calls `ipc.ensure_daemon` (D-44); `tests/conftest.py` sets `STREAMRAG_DISABLE_DAEMON`, so no daemon
   starts. Join the start thread the way the phase 4 proxy tests do.
4. `test_no_prompt_competes_with_grep`: case-insensitive
   `instead of grep|replace grep|RECOMMENDED|answered in milliseconds` finds nothing in the text files of `streamrag`,
   `skills`, `commands`, `agents`, `.claude-plugin`. Skip `__pycache__` and undecodable files.
5. `test_skill_tool_names_equal_the_table`: first column of the marked block of `SKILL.md`, in order, equals
   `[t[0] for t in TOOLS]`.
6. `test_skill_table_is_generated`: the text of `SKILL.md` equals `rewrite(text, TOOLS)`. Failure text: "run python
   scripts/write_skill_table.py".
7. `test_writer_changes_only_the_block`: on a temporary copy, damage the table, run `write(path)`: the block is
   restored, the bytes outside it are untouched, a second run returns False. A file with a missing, doubled or
   reversed marker raises `ValueError` and is left unchanged. A description holding `|` or a newline raises `ValueError`.
8. `test_writer_runs_from_any_folder` (subprocess): run the script with `cwd=tmp_path`; exit 0, output "already
   current", `SKILL.md` unchanged byte for byte.
9. `test_names_are_kebab_case`: skill and agent `name` match `^[a-z0-9]+(-[a-z0-9]+)*$`; the skill frontmatter has no
   `version`; the skill name is not the stem of a file in `commands/` (trap 1).
10. `test_prompts_name_only_real_tools`: every identifier in `skills/`, `commands/` and `agents/` that starts with
    `get_`, `find_`, `analyze_`, `scope_`, `session_`, `visualize_` or `ask_` is a table key.
11. `test_manifests_share_one_description`: the plugin description in `plugin.json` equals the one in
    `marketplace.json`.

### Steps

1. **`streamrag/mcp_server.py`.** Move the text to a module constant and pass it to `FastMCP`:

   ```python
   INSTRUCTIONS = (
       "StreamRAG is a live map of the project's code. Call it for questions about the whole project: what breaks "
       "when something changes, what depends on a file, import cycles, unused code, the path between two symbols, "
       "which files a task touches, or what changed since this session began. To find one name, use grep."
   )
   ```

   No f-string, no formatting, exactly one "Call it" sentence. Importing the module keeps its phase 4 properties: no
   logging set-up, no graph code in `sys.modules`.

2. **`streamrag/mcp_tools/table.py`.** Rewrite the 15 descriptions only: one or two plain sentences, what it returns
   and when it fits. D-11 fixes `(name, function, description)`: no fourth field, no change of names or order. Say
   only what the tool really prints: read the function first. Draft, checked against D-14 to D-17, D-35 and D-46:

   | Tool | Description |
   |---|---|
   | `find_symbol` | Where a function, class or variable is defined, with file and line. Useful when a name has several definitions; to find one plain name, grep is enough. |
   | `get_callers` | What uses a function or class, grouped by kind of link. A depth above one follows callers of callers. |
   | `get_callees` | What a function or class calls, imports, inherits or names as a type. |
   | `get_file_deps` | The project files that a file depends on. |
   | `get_file_rdeps` | The project files that depend on a file. |
   | `analyze_impact` | The files a change to a file or symbol can reach, direct and indirect. Use it before changing or removing something shared. |
   | `find_path` | The shortest chain of links between two files or two symbols, with the kind of each link. |
   | `find_dead_code` | Functions and classes that nothing in the project links to, each with the reason it is listed. |
   | `find_cycles` | Groups of files that depend on each other in a circle, each with one example. |
   | `get_file_structure` | The definitions in one file, with signatures and line ranges. |
   | `get_exports` | The names a Python file offers to other files. For other languages, the file's top-level definitions. |
   | `get_architecture` | The shape of the project: size, languages, groups of files, most used definitions, and the number of cycles and unused definitions. |
   | `scope_task` | The files that a task described in words is likely to touch. |
   | `session_changes` | What was added, changed or removed since this agent session began, and which callers broke. |
   | `visualize_deps` | A Mermaid or DOT diagram of what surrounds a file or symbol. |

3. **Tool module docstrings.** Remove "replace grep" from the docstring of `navigation.py` and the sales line in
   `overview.py`, when still there. Then run the D-13 grep over `streamrag`; reword a harmless comment that matches.

4. **`scripts/write_skill_table.py`** (new, about 50 lines, standard library plus `streamrag.mcp_tools.table`). Put the
   repository root first on `sys.path`, because `python scripts/x.py` puts only `scripts/` there. Contents:
   - `START = "<!-- tool table: written by python scripts/write_skill_table.py -->"`, `END = "<!-- /tool table -->"`,
     `SKILL_PATH`;
   - `rewrite(text, tools) -> str`: pure. Replaces what is between the markers by the header
     `| Tool | What it answers |`, the separator and one row per entry, `` | `name` | description | ``, in table order.
     Raises `ValueError` for a missing, repeated or reversed marker and for a description with `|` or a newline;
   - `write(path=SKILL_PATH) -> bool`: reads and writes UTF-8 without newline translation, writes a temporary file
     beside it and calls `os.replace`; True when the file changed;
   - `main()`: prints the path and "updated" or "already current" and returns 0; prints the message to stderr and
     returns 1 on `ValueError` or `OSError`. No arguments. Runs under `if __name__ == "__main__"`.

   Nothing in `streamrag/`, `bin/` or `hooks/` imports or calls this script.

5. **`skills/streamrag-context/SKILL.md`.** Frontmatter: `name: streamrag-map` (trap 1), new description, no
   `version`. Suggested description: "Live map of the whole project's code. Use before changing or removing something
   shared, and for what breaks when X changes, what depends on a file, import cycles, unused code, how two symbols
   connect, which files a task touches, and what changed this session. Not needed to find one name: grep does that."
   Replace the heading and lines 9-10 with two sentences of the positioning, and say that an answer which may be
   incomplete starts with a `[streamrag <code>]` line (D-08). Do not repeat "checks the files on disk before every
   answer": the catch-up is bounded (D-09). Put the two markers in place of the table and run the script. Habits:
   - first one: before changing, renaming or removing something, call `analyze_impact`, then `get_callers`;
   - second one: when a name has several definitions, use `Class.method` or `file:name` (D-15);
   - third one, "No callers is a hint, not proof": keep as it is.

6. **`agents/graph-analyzer.md`.** `name: graph-analyzer`. In the description say that it is for questions about the
   whole project. The file name already matches. Leave the body; it names real tools.

7. **`commands/`.** Read the four files against the positioning and change nothing: the target in
   `modules/launch-cli.md` is that `ask_graph` is the only name removed from `streamrag-ask.md`, which phase 2 did.
   Tests 4 and 10 hold them. If a test fails there, report it before editing.

8. **Manifests.** Same plugin `description` in both files, for example: "Live map of your code for AI coding agents:
   what breaks when something changes, what depends on a file, import cycles and unused code. Works with Claude Code,
   Codex and Antigravity CLI, with a terminal dashboard." Marketplace description at the top of `marketplace.json`:
   "StreamRAG: live map of your code for AI coding agents". Do not touch `version` or `source`.

9. **Docs (D-43: describe the code as built).**
   - `CLAUDE.md`, "Testing", beside the `dist/server.js` sentence: after changing a tool name or description, run
     `python scripts/write_skill_table.py` and commit `SKILL.md`.
   - `launch-cli.md`: rows of the "Problems" table on prompt files and on the skill table (today `:197-198`), the
     sentence on the skill (`:107-108`), the file table (add the script), the target rows (`:227-228`) and the
     paragraph "Prompts and manifests" (`:364-369`) become today's behaviour.
   - `mcp-server.md`: `:44-45`, `:174`, `:224-226`, `:316`. `mcp-tools.md`: the D-13 half of `:194`, `:221`,
     `:288-291`. `quality.md`: `:344-345` (drop "(new)").
   - Keep the "How to check" items of D-13. Leave the other decisions' lines alone.
   - `CHANGELOG.md`: one line under the current or unreleased version.

10. Run the script, `tests/test_prompts.py`, `tests/test_cli.py`, `tests/test_guide.py`, `tests/test_mcp_proxy.py` and
    `tests/test_mcp_tools/`. If a test of phase 4 or 5 repeats an old description or instruction as a literal, report
    the file: it is outside this package's list and the fix is one line.

### Traps

1. **The obvious kebab name collides with a command.** In a plugin the frontmatter `name` is the last part of the
   command name (https://code.claude.com/docs/en/skills, "How a skill gets its command name", read on 2026-12-25).
   `name: streamrag-context` gives `/streamrag:streamrag-context`, which `commands/streamrag-context.md` already uses.
   Hence `streamrag-map`; the directory keeps its name, because D-13 and the module pages address the file by path.
   D-13 asks for kebab-case and names no name, so this is a choice of this plan: report it.
2. **Order against D-41.** This phase sets the sentence; phase 16 brings the harness and measures this exact text.
   Later changes need a run. Do not claim any effect on tool use in the changelog.
3. A description that states a limit such as the pattern length or the result size breaks the three-digit rule. Put
   limits in the answer or the error, not in the description.
4. `recommended` in any case, in any comment under `streamrag/`, fails the grep. Reword the comment; do not narrow the
   test. A shell grep also matches stale `__pycache__` files of old code ("Binary file matches"): delete the
   `__pycache__` folders under `streamrag` before the check.
5. `FastMCP` takes a description from the docstring unless one is passed. Test 3 catches a stub that forgot it.
6. `git diff --exit-code` compares with the index, so it fails on your own uncommitted edit until the change is
   committed or staged. Before that, "already current" on the second run is the same proof. The gate runs the literal
   command after the wave's commit.
7. No `STREAMRAG_*` name in the script: the settings test (D-02) reads `scripts/` too. The string "write-docs" appears
   nowhere under `streamrag`, `bin` or `scripts`.
8. `README.md` is left out on purpose: phase 16 edits it. If it still names `ask_graph`, report that.

### Done when

- `python -m pytest tests/test_prompts.py tests/test_guide.py tests/test_cli.py -q` passes, and `test_prompts.py` has no skip.
- `grep -rniE "instead of grep|replace grep|RECOMMENDED|answered in milliseconds" streamrag skills commands agents .claude-plugin` prints nothing.
- `python scripts/write_skill_table.py && git diff --exit-code skills/streamrag-context/SKILL.md` exits 0 (after the commit; trap 6).
- `grep -rn "write-docs" streamrag bin scripts` prints nothing.
- `grep -n "^version:" skills/streamrag-context/SKILL.md` prints nothing.
- `ruff check --select E9,F scripts tests/test_prompts.py streamrag/mcp_server.py streamrag/mcp_tools` exits 0.
