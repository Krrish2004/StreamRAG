# Phase 2: deletions

Decisions: D-22 (part 1, without the items live code reads, plus `rescan`), D-12, the deletions in D-42, and the guide
duties of D-43 that follow from them. Text: `docs/architecture/decisions.md`, "Order of work" item 2.

An agent sees two changes and no other: the tool `ask_graph` is gone, and `find_path` prints no "call site" line.

Gate before phase 3: the suite is green with no test importing a deleted module; every name in the daemon's command
table except `shutdown` has a sender; `find_path` on a pair with a path returns text and raises nothing; the proxy lists
15 tools.

Three packages, built at the same time in one working copy. No file is in two packages.

| Package | Owns |
|---|---|
| P02-a | The daemon, its client, the bridge, `streamrag/v2`, `gating`, `embeddings`, `agent`, and the edit hook |
| P02-b | The tools, the old query stack, the unregistered hook scripts, the two prompt files |
| P02-c | `rust/`, the older benchmarks, `pyproject.toml`, `conftest.py`, two timing tests, and every document |

P02-c finishes last: its guide test and its line references need P02-a and P02-b in place.

## What stays, and until when

Do not delete these in this phase, even where D-22 lists them. Each leaves with its reader.

| Stays | Until |
|---|---|
| `streamrag/v2/__init__.py`, `debouncer.py`, `semantic_path.py`, `shadow_ast.py`, `versioned_graph.py` (whole file, `AISessionManager` included) | see below; the directory in phase 9 |
| `shadow_ast.py`, `_shadow_extract`, the `shadow_fallback` argument | phase 7 (D-29) |
| `semantic_path.py`, `_semantic_paths`, `take_tree`, the node property `renamed_from` | phase 8 (D-31, D-24) |
| `streamrag/workspace.py`, `WORKSPACE_MANIFEST_FILES`, `tests/test_workspace.py` | phase 8 (D-32), although nothing in the product imports the module after this phase |
| `_versioned`, the `versioned` parameter, the `version` property, the saved keys `graph_version` and `version_vector` | phase 9 (D-18) |
| All debouncing in the daemon: `_classify_change_tier`, `_should_debounce_change`, `_debounce_buffers`, `_debounce_task`, `_flush_buffered_change`, `_debounce_flush_loop`, `DEBOUNCE_DELAY_SECONDS` | phase 9 (D-18) |
| Commands `get_graph_snapshot`; `process_change`, `get_session_changes`; `get_compact_summary` | phase 4; 9; 10 |
| `hooks/scripts/pre_compact.py`, the `PreCompact` entry, all of `hooks/hooks.json` | phase 10 (D-25) |
| `save_state`, `load_state` | phase 11 (D-39) |
| `tests/performance/`, `.github/workflows/benchmark.yml`, the `benchmark` marker they use | phase 16 (rest of D-41) |
| `STREAMRAG_PROACTIVE`, `_collect_proactive_warnings` | phase 3 (D-02) |
| The rest of `mcp_tools/native.py` | phase 5 (D-14) |

So `streamrag/bridge/processor.py`, `streamrag/extractor.py` and `streamrag/storage/memory.py` do not change in this phase.

## Facts for every package

- Line numbers are of commit `43eb0841`. Phase 1 changed tests, configuration and documents. Find things by name.
- `python` is not on PATH and the system `python3` lacks `mcp`. Use
  `$PY = .venv/bin/python`. That environment has no `ruff`; a `ruff` is on PATH
  in `~/.local/bin`.
- Never run `git stash`, `git checkout`, `git clean`, `git reset` or `git restore`: other people's work is uncommitted in
  the same copy. Delete with plain `rm`, not `git rm`.
- **Remove folders with `rm -rf`, `__pycache__` included.** A folder left with only `__pycache__` still exists for `ls`,
  and Python imports it as an empty namespace package.
- Run every "Done when" grep with `-I --exclude-dir=__pycache__`, or stale `.pyc` files match.
- **Edit the importers first, delete the modules second.** `daemon.py` imports `gating` and `agent` at the top of the
  file, so deleting those first breaks everybody's tests.
- **Leave no unused import.** D-42's lint is `ruff check --select E9,F streamrag hooks scripts tests benchmarks`. If phase 1
  made it clean, it is clean after your change. If not, your files show no finding they did not have before.
- If a listed file or line is already gone because phase 1 did it, skip it and say so.
- Prove your own files first. The full suite is green only with all three packages in; whoever finishes last runs it.
- A contract test (`tests/test_contracts.py`, `tests/contract_kit.py`) that now fails is a regression. Do not edit it.

---

## P02-a The daemon, the bridge and `v2/` without unreached subsystems

Decisions: D-22; D-12 for `streamrag/agent/`.

**What the decision asks.** The five commands `get_read_context`, `classify_query`, `classify_user_prompt`,
`start_session`, `complete_session` and the command `rescan` go with their helpers; so do the embedding index, the
operation log, zones, propagation, the context stabilizer, the session manager and the constants nothing reads. "After
phase 2 the directory `streamrag/v2/` holds exactly these four files and its `__init__.py`, which stops importing the
deleted modules."

### Tests to write first

`tests/test_daemon_commands.py`:

1. `test_every_command_has_a_sender`: for each name in `StreamRAGDaemon.HANDLERS` except `{"shutdown"}`, some `.py` file
   under `streamrag`, `hooks` or `scripts` holds `"cmd": "<name>"`. Match with a regex that allows either quote and
   spaces. Skip `streamrag/daemon.py`: its docstring examples of `dispatch` would count as senders. Keep the exemption in
   a named constant with the reason: its only sender, `scripts/query_graph.py:1040`, goes in this phase, and the new ones
   arrive in phases 3 and 4. Phase 4 empties it.
2. `test_every_command_has_a_handler`: each value in `HANDLERS` is a method of the class.
3. `test_removed_commands_are_unknown`: `dispatch` of the six removed names gives the same reply as an unknown name.
4. `test_removed_modules_are_gone`: `importlib.util.find_spec` is `None` for `streamrag.gating`, `streamrag.embeddings`,
   `streamrag.agent` and `streamrag.v2.{operations,hierarchical_graph,bounded_propagator,context_stabilizer}`.
5. `test_v2_holds_what_live_code_reads`: the `.py` files in `streamrag/v2` are the five named above.
6. `test_operations_carry_no_propagation`: two files, `b.py` calling a function of `a.py`; after an edit of `a.py`
   through `process_change`, no returned operation has a `propagation` type, and `b.py`'s link is still right.

### Steps

1. **`streamrag/bridge/_original.py`.**
   - `__init__`: delete `_op_log`, `_last_batch`, `_op_log_mark` (129-132), `_hierarchical`, `_propagator`, `_propagating`
     (140-143) and `project_root` (113-114), whose only reader is `_re_parse_file`. **Keep** `_versioned` (134-138),
     `_semantic_paths` (145) and the `version` property (167-170).
   - `process_change`: delete each `try: from streamrag.v2.operations ...` block (511-515, 558-562, 628-634, 658-666), the
     batch (737-750), the propagation (757-776) and the zone tracking (778-780). **Keep** the versioned record (752-755),
     `had_callers` (504-519, the `BREAKING` note reads it) and both `renamed_from` writes (612, 702). Correct the step
     comments and the docstring.
   - Delete `_re_parse_file` (935-946).
2. **`streamrag/daemon.py`.**
   - Imports: the gating, agent and embedding block with `HAS_EMBEDDINGS` (49-63), `SUPPORTED_EXTENSIONS`, `Counter`,
     `deserialize_graph`.
   - Constants: `DEFAULT_CONTEXT_BUDGET`, `MAX_OUTPUT_LENGTH`, `MAX_USER_PROMPT_CONTEXT`, `PROPAGATION_LOOP_INTERVAL`,
     `MAX_BATCH_SIZE`, `LARGE_GRAPH_NODE_COUNT`, `LARGE_GRAPH_EDGE_COUNT`, `MAX_CROSS_FILE_DEPS_DISPLAY`,
     `MAX_AFFECTED_FILES_DISPLAY`, `MAX_ENTITY_MATCHES`, `CLEANUP_MODULO`. `MAX_CROSS_FILE_DEPS_DISPLAY` is still read by
     `handle_get_compact_summary` (1446), which stays: write the literal `10` there.
   - `__init__`: `_cleanup_counter`, `_context_stabilizer`, `_session_manager`, `_propagation_task`, `_embedding_index`,
     `_clusterer`, `_last_read_context`. **Keep** `_session_changes`, `_graph_revision`, `_debounce_buffers`,
     `_debounce_task`.
   - Merge `_load_or_create_base_bridge` into `_load_or_create_bridge` and drop the `project_root` assignment. Delete
     `_enable_v2_features` and the four `_enable_*` (318-366), but keep the one effect live code needs, inline: when
     `bridge._versioned is None`, set it to `VersionedGraph(bridge.graph)`. Without it a fresh graph would save no
     `graph_version`. `VersionedGraph` is imported directly, with no `try`.
   - Delete `_ensure_embedding_index` (374-431), `_remove_file_from_embedding_index` (582-595) and its calls in
     `_cleanup_deleted_files` and `_process_file_deletions` (1653-1666, with the docstring line that mentions it).
   - `_cleanup_deleted_files`: without the counter it runs on every `process_change`. The graph is the same, sooner.
   - `_record_edit` (743) and `_build_change_summary` (935): drop the `"propagation"` filters.
   - `handle_process_change`: delete the embedding block (839-846) and the stabilizer lines (861-863). The debounce check
     stays.
   - Delete 985-1414 (`handle_get_read_context` to the last classify helper), 1460-1544 (`_execute_command`, the two
     session handlers, `_periodic_propagation_loop`) and `handle_rescan` (1683-1704). **Keep**
     `handle_get_compact_summary` and `handle_get_session_changes` (1416-1458), which sit between two deleted blocks.
   - `HANDLERS`: exactly `ping`, `get_graph_snapshot`, `shutdown`, `call_tool`, `dashboard`, `process_change`,
     `get_compact_summary`, `get_session_changes`. `run()` and `_cleanup()`: drop the propagation task only.
3. **`streamrag/daemon_client.py`.** Delete `_is_process_alive`, `start_session`, `complete_session`. Keep the import of
   `get_pid_path`: `tests/test_daemon_client.py` patches it there and phase 3 removes it. If the lint is on, mark that
   line `# noqa: F401` as phase 1 left it.
4. **`streamrag/v2/__init__.py`.** Import and export only from `debouncer`, `shadow_ast`, `semantic_path` and
   `versioned_graph`. None of the four imports a deleted module.
5. **`hooks/scripts/on_file_change.py`.** Delete only the block "Enable hierarchical graph + propagator" (58-67). The lines
   that set `_versioned` (50-56) stay until phase 9; `load_state` stays until phase 11. The script runs under the system
   `python3`.
6. Delete the four `v2` modules, `streamrag/gating/`, `streamrag/embeddings/`, `streamrag/agent/`.
7. **Tests.** Delete the files in the list below. Edit:
   - `tests/test_daemon.py`: delete the three `get_read_context` tests (106-139), the `classify_*` tests (161-281), both
     `_is_process_alive` tests and that import. In `test_server_multiple_requests` drop the `get_read_context` request: 3
     replies then, last index 2. Rewrite `test_cleanup_deleted_files_every_10th` as "a deleted file leaves the graph on
     the next call, every time". **Keep** the three `get_compact_summary` tests.
   - `tests/test_daemon_client.py`: delete `TestIsProcessAlive`, `test_pid_file_with_dead_process` (it patches the deleted
     name), `TestConvenienceWrappers` and the three imports.
   - `tests/test_file_watcher.py`: delete the two rescan tests (115-150).
   - `tests/test_operations_integration.py`: delete `test_op_log_empty_initially`, `test_last_batch_none_initially` and
     the class `TestPropagationIntegration`. Keep the rest, `TestVersionedIntegration` included.

Files deleted: `streamrag/v2/{operations,hierarchical_graph,bounded_propagator,context_stabilizer}.py`;
`streamrag/gating/`; `streamrag/embeddings/`; `streamrag/agent/`;
`tests/v2/test_{operations,hierarchical_graph,bounded_propagator,context_stabilizer}.py`;
`tests/test_{bridge_op_batch,daemon_propagation,daemon_sessions,daemon_stabilizer,embedding_cluster,embedding_index,embedding_integration,embedding_model,embedding_scorer,feedback_tracker,injection_gate,gated_prompt_hook,gated_read_hook,context_builder,context_formats}.py`.

**Not deleted:** `tests/v2/__init__.py`, `tests/v2/test_{debouncer,semantic_path,shadow_ast,versioned_graph}.py`,
`tests/test_bridge_semantic.py`, `tests/test_shadow_integration.py`, `tests/test_daemon_debouncer.py`,
`tests/test_workspace.py`, `tests/test_storage.py`, `tests/test_storage_memory.py`. They test kept code and pass unedited.

### Traps

- `except (ImportError, Exception): pass` hides a block you forgot: once the module is gone it goes silent instead of
  failing. The first grep below finds it.
- `get_affected_files` loses its daemon callers and stays (phase 8 replaces it); `get_affected_files_structured` is used
  by `mcp_tools/analysis.py:107`.
- `scripts/query_graph.py` and `streamrag/classify.py` are imported by the daemon only inside functions deleted here, so
  the order between P02-a and P02-b does not matter.

### Done when

- `ls -d streamrag/gating streamrag/embeddings streamrag/agent` fails for every path, and `ls streamrag/v2/*.py` prints
  `__init__.py`, `debouncer.py`, `semantic_path.py`, `shadow_ast.py`, `versioned_graph.py` and nothing else.
- `grep -rnIE --exclude-dir=__pycache__ "_propagat|\"propagation\"|_op_log|_last_batch|_versioned|_hierarchical|_re_parse_file|renamed_from|_context_stabilizer|_session_manager|_enable_v2|_embedding_index|_is_process_alive|MAX_BATCH_SIZE|LARGE_GRAPH_" streamrag | grep -vE "_versioned|renamed_from"`
  is empty.
- `grep -rnI --exclude-dir=__pycache__ "streamrag\.v2\|streamrag\.gating\|streamrag\.embeddings" streamrag hooks scripts tests | grep -vE "debouncer|semantic_path|shadow_ast|versioned_graph"`
  is empty with P02-b in, apart from lines of `tests/test_daemon_commands.py`, which names the deleted modules on purpose.
  Build those names there from parts (`"streamrag." + name`) so that the grep is empty without an exception.
- `$PY -c "from streamrag.daemon import StreamRAGDaemon as D; print(len(D.HANDLERS))"` prints 8.
- `$PY -m pytest tests/test_daemon_commands.py tests/test_daemon.py tests/test_daemon_client.py tests/test_daemon_debouncer.py tests/test_file_watcher.py tests/test_operations_integration.py tests/test_bridge.py tests/test_bridge_semantic.py tests/test_shadow_integration.py tests/test_storage.py tests/test_storage_memory.py tests/v2 tests/test_contracts.py -q`
  passes, with the same expected failures as after phase 1. `test_every_command_has_a_sender` holds before and after
  P02-b.
- `$PY benchmarks/accuracy/run.py --check` passes against the baseline phase 1 committed. Report it if the cache in
  `benchmarks/accuracy/.cache` is missing and there is no network.

---

## P02-b Fifteen tools, no old query stack, no unregistered hooks

Decisions: D-12; D-22 for the hook scripts and the `.bak` files.

**What the decision asks.** "`ask_graph` is removed. Its name is deleted from the tool list in
`commands/streamrag-ask.md` and its row is deleted from `skills/streamrag-context/SKILL.md`; nothing else in the command
file changes." Content search goes: `subprocess_search.py`, `tool_search`, `native_code_search`. "`enrich_path_with_call_sites`
[...] and its call in `find_path` are deleted in the same change [...]; from then on `find_path` returns `fmt_path(...)`."

### Tests to write first

1. `tests/test_mcp_tools/test_tool_names.py`: `ToolHost(types.SimpleNamespace(project_path="/x"))._tools` has exactly the
   15 names `find_symbol`, `get_callers`, `get_callees`, `get_file_deps`, `get_file_rdeps`, `analyze_impact`, `find_path`,
   `find_dead_code`, `find_cycles`, `get_file_structure`, `get_exports`, `get_architecture`, `scope_task`,
   `session_changes`, `visualize_deps`. Phase 5 points it at the table.
2. `tests/test_mcp_tools/test_native.py`: replace `TestNativeCallPath` and `test_path_includes_call_sites` with one test.
   Server with a real `project_path` (the call-site branch ran only then), two linked nodes in files that exist:
   `tool_find_path` returns text with both names, `(1 hops)` and `-[calls]->`, and no "call site".
3. `tests/test_end_to_end.py:60`: `== 15` in place of `>= 15`. This is the check that the proxy lists 15 tools.

### Steps

1. **`streamrag/mcp_tools/__init__.py`**: remove the block "Smart tools (ask_graph)" (49-53). Then delete `smart.py`.
2. **`streamrag/mcp_tools/analysis.py`**: delete 203-209, from the comment "Try native enrichment" to the end of that
   `if`. The line after it, `return fmt_path(source, target, path_nodes, edge_types=edge_types)`, does the job.
3. **`streamrag/mcp_tools/navigation.py`**: delete `tool_search` (213-248) and the import of `fmt_search_results`. Remove
   the local `import re` in `_resolve_nodes` (56): the module-level import is then the one used at 73.
4. **`streamrag/mcp_tools/formatting.py`**: delete `fmt_search_results` (269-288).
5. **`streamrag/mcp_tools/native.py`**: delete `native_code_search` (48-86) and `enrich_path_with_call_sites` (415-462)
   with their section comments and docstring lines 4 and 8, and the imports they leave unused (`GraphNode`; check
   `defaultdict`, `Tuple`, `Optional`). The rest stays. Then delete `subprocess_search.py`.
6. Delete `scripts/query_graph.py`, `scripts/init_graph.py`, `scripts/dump_graph.py`, `streamrag/smart_query.py`,
   `streamrag/classify.py`, `streamrag/formatting.py`, `streamrag/errors.py`. `scripts/launch.py` stays.
7. Delete `hooks/scripts/pre_read_context.py`, `pre_explore_redirect.py`, `pre_user_prompt.py`, `hooks/hooks.json.v3.bak`,
   `hooks/scripts/on_file_change.py.v3.bak`. `hooks/hooks.json` and `pre_compact.py` do not change.
8. **`commands/streamrag-ask.md:6`**: delete `ask_graph, ` from the list. One line changes, nothing else.
9. **`skills/streamrag-context/SKILL.md:24`**: delete the row. Add nothing in its place (D-13, phase 15).
10. **Tests.** Delete the files in the list below. `tests/test_llm_resolution.py` tests the bridge: keep it. Edit:
    - `tests/test_hooks.py`: delete `TestPreReadContext`, `TestPreExploreRedirect`, everything after it that tests a
      deleted script, `_capture_hook_output`, the `scripts/` path set-up (24-29) and the imports left over. Keep
      `TestPreCompact`, `TestOnFileChangeLogic` and the two bridge helpers. Correct the module docstring.
    - `tests/test_cycle_confidence.py`: delete `TestCmdCyclesFlags` (128-189) and the `io` and `contextlib` imports.
    - `tests/test_impact_structured.py`: delete `TestCmdImpactFlags` (87-138) and lines 3-6 and 13-18 as far as they
      served `query_graph`.
    - `tests/test_mcp_tools/test_native.py`: also delete `TestNativeCodeSearch` and `TestToolSearchIntegration`.
    - `tests/test_mcp_tools/test_integration.py`: the import at 40 and `TestAskGraphRealCode` with its banner.

Files deleted besides those in steps 1, 5, 6 and 7:
`tests/test_{classify,errors,formatting,llm_query,query_script,smart_query,visualization}.py`,
`tests/test_mcp_tools/test_{smart,subprocess_search}.py`.

### Traps

- **Names that look alike.** Delete `streamrag/formatting.py` and `tests/test_formatting.py`, not
  `streamrag/mcp_tools/formatting.py` and `tests/test_mcp_tools/test_formatting.py`. Delete `tests/test_visualization.py`,
  not `tests/test_mcp_tools/test_visualization.py`.
- `tests/test_guide.py` compares the guide's tool table with the registered tools, so it is red until P02-c removes the
  `ask_graph` row. Agreed.
- `hooks/scripts/on_file_change.py` is P02-a's. `rich` stays a dependency: the dashboard uses it.

### Done when

- `ls` fails for every path deleted here, and `ls hooks/scripts/*.py` prints `on_file_change.py` and `pre_compact.py`.
- `find hooks -name "*.bak"` prints nothing. (`git ls-files | grep -c "\.bak$"` prints 0 once the deletion is staged.)
- `grep -rnI --exclude-dir=__pycache__ "ask_graph\|query_graph\|execute_query\|tool_search\|native_code_search" streamrag hooks scripts commands skills agents`
  is empty with P02-a in.
- `grep -rnI --exclude-dir=__pycache__ "streamrag.classify\|streamrag.smart_query\|streamrag.formatting\|streamrag.errors\|streamrag.agent" streamrag hooks scripts tests`
  is empty with P02-a in.
- `git diff --numstat commands/streamrag-ask.md` prints `1 1`; for `skills/streamrag-context/SKILL.md` it prints `0 1`.
- `grep -rnI --include=*.py "subprocess\|call site" streamrag/mcp_tools` is empty.
- `$PY -m pytest tests/test_mcp_tools tests/test_hooks.py tests/test_cycle_confidence.py tests/test_impact_structured.py tests/test_end_to_end.py -q`
  passes.

---

## P02-c The Rust port, the older benchmarks, configuration and the guide

Decisions: D-22 (`rust/`, the embeddings extra), D-42 (its deletions), D-43 (documents follow the code), D-02 (settings
rows without a reader).

### Tests to write first

In `tests/test_guide.py`, which phase 1 creates:

- Take the settings that lose their reader out of any exception set (`LEAVING` in the first draft of phase 1), so the
  table test demands that they are neither read nor documented: `STREAMRAG_CONTEXT_BUDGET`, `STREAMRAG_NO_COLOR`,
  `STREAMRAG_LLM_MODEL`. `STREAMRAG_PROACTIVE` keeps whatever treatment phase 1 gave it until phase 3.
- Add `test_no_document_names_deleted_code`: `README.md`, `SETUP.md`, `CLAUDE.md` and `docs/architecture/README.md` hold
  none of `ask_graph`, `query_graph`, `embeddings/`, `BENCHMARK_REPORT`, `pre_read_context`.

### Steps

1. Delete `rust/` and, in `.gitignore`, the line `/rust/target/`. **`parsers/rust/` is another thing and stays** until
   phase 12, with its own `.gitignore` line.
2. Delete the older benchmarks: `benchmarks/benchmark_real.py`, `compare_with_without.py`, `real_claude_benchmark.py`,
   `real_claude_benchmark.sh`, `generate_report.py`, `BENCHMARK_REPORT.md`, `analysis/`, `visualization/`,
   `test_suites/`. `benchmarks/accuracy/`, `agent/`, `scale.py` and what phase 1 added under `results/` stay.
3. **`pyproject.toml`**: delete the `embeddings` extra; `numpy` from `dev` (its only importers are deleted in this phase;
   check with `git grep -nE "^\s*(import|from) numpy" -- '*.py'`, ignoring files already gone); the `slow` marker if it is
   still there. The `benchmark` marker stays while `tests/performance/` does.
4. **`tests/conftest.py`**: delete `_real_model_cache` and the `if os.path.isdir(...)` block with the symlink. Keep the
   isolated home and whatever phase 1 added.
5. **Timing assertions (D-42).** Skip what phase 1 already did.
   - `tests/test_bridge.py`: delete `test_all_changes_under_10ms`, and `import time` if nothing else uses it.
   - `tests/test_integration.py`, `test_performance_cold_start`: delete the timing assertion and the two `perf_counter`
     lines, keep `node_count == 100`, rename it to say what it checks, drop `import time` if unused.
   - `tests/test_similarity.py` keeps its timing test until phase 8 (D-33).
6. **`README.md`**: line 59 loses "and `ask_graph`" (mend the list: "... `get_exports` and `session_changes`."); lines
   128-129 lose the sentence about the older agent report. No number changes (phase 16).
7. **`SETUP.md`**: delete the `STREAMRAG_LLM_MODEL` row, and the rows for `STREAMRAG_CONTEXT_BUDGET` and
   `STREAMRAG_NO_COLOR` if phase 1 added them.
8. **`CHANGELOG.md`**: under the current version add "Removed": the tool `ask_graph` and its optional model setting, the
   "call site" line of `find_path`, `scripts/query_graph.py`, `init_graph.py` and `dump_graph.py`, the unregistered hook
   scripts, the embeddings extra, AI sessions, and the Rust port. Entries of older versions are history: leave them.
9. **`docs/architecture/README.md`**: 16 tools become 15, in the table of processes, the module table and the tool table
   of phase 1 (drop the `ask_graph` row); "the six files in `v2/`" becomes four; "two more loops for queued updates"
   becomes one. **Do not delete the section "Code that nothing uses yet"**: D-22 is complete only at the end of phase 10,
   and D-25 still refers to it. Trim it to what is still true: the `PreCompact` hook whose output is discarded;
   `AISessionManager` in `v2/versioned_graph.py`, with no user left; `streamrag/workspace.py`, which only its test
   imports; `bridge/processor.py`. The three hook scripts, the embeddings and the session commands go from it. Correct
   its first paragraph: part 1 of D-22 is built apart from those items.
10. **`docs/architecture/modules/`**: bring "Today", "Contracts", "Failure behaviour" and "Problems" in line with the code,
    and tick the checks that now hold. Keep "Target design" and "Questions settled" (the register script reads their
    ids). Correct line references into files that shrank, or name the function instead.
    - `v2-engine.md`: four files are left, each with its reader and the phase it leaves in; no operation log, zones,
      propagation, stabilizer or sessions in use.
    - `daemon.md`: 8 commands and what sends each; the debounce loop stays; no embeddings, sessions or propagation loop.
    - `hooks-context.md`: two hook scripts, both registered; no gating, embeddings or context builder.
    - `mcp-tools.md`: 15 tools; no router, content search or old stack; `find_path` has no call-site lines.
    - `update-pipeline.md`: no operation log, batch, propagation or zones; versions, SemanticPath and `renamed_from` stay.
    - `launch-cli.md`: the skill row, the settings and the scripts that are gone. `quality.md`: deleted tests and
      benchmarks, the marker, the symlink, the timing tests.
    - `storage.md`: `init_graph.py` no longer writes per-session files; the functions and the version keys stay.
    - `mcp-server.md`, `graph-model.md`, `name-resolution.md`, `language-extractors.md`, `python-extraction.md`,
      `dashboard.md`: the few lines that name deleted code or the shifted lines of `daemon.py` and `_original.py`.
11. **`docs/architecture/decisions.md`**: the page says nothing is built unless a decision says "Built". Add one line
    `- **Built.**` after "Done when" of D-12, and one `- **Partly built.**` after "Done when" of D-22 that lists what is
    open and its phase. Change nothing else, and no heading.

### Traps

- `docs/internal/`, `docs/plans/` and `paper/` are dated records and mention deleted code. Leave them.
- `docs/architecture/figures/` stays as it is. `figures/scenes/m-mcp-tools.py` still draws `ask_graph`; phase 17 redraws.
- `hooks/hooks.json` describes the `PreCompact` entry, which stays: no document says it is gone.
- `CLAUDE.md` names nothing deleted here; no edit is needed.
- The guide is edited in place by several phases. `git diff` before you start shows what was uncommitted; keep it.

### Done when

- `ls -d rust benchmarks/benchmark_real.py benchmarks/compare_with_without.py benchmarks/real_claude_benchmark.py benchmarks/real_claude_benchmark.sh benchmarks/generate_report.py benchmarks/BENCHMARK_REPORT.md benchmarks/analysis benchmarks/visualization benchmarks/test_suites`
  fails for every path.
- `grep -n symlink tests/conftest.py`, `grep -nE "embeddings|numpy|slow" pyproject.toml` and
  `grep -nE "LLM_MODEL|CONTEXT_BUDGET|NO_COLOR" SETUP.md` are empty.
- `grep -rln perf_counter tests --include=*.py` prints only `tests/test_similarity.py` and files under `tests/performance/`.
- `$PY docs/architecture/register.py` prints `150 unique ids`.
- `$PY -m pytest tests/test_guide.py tests/test_bridge.py tests/test_integration.py -q` passes with P02-a and P02-b in.

---

## After all three packages

- `$PY -m pytest tests/ -q --strict-markers` is green, and `$PY -m pytest tests/ --collect-only -q` has no import error.
- The two greps of P02-a and the two of P02-b, with everything in.
- `ls streamrag/gating streamrag/embeddings rust hooks/scripts/pre_read_context.py hooks/scripts/pre_explore_redirect.py hooks/scripts/pre_user_prompt.py`
  fails for every path; `git ls-files | grep -c "\.bak$"` prints 0 once the deletions are staged.
- `ruff check --select E9,F streamrag hooks scripts tests benchmarks` exits 0 if it did after phase 1.
- `$PY benchmarks/accuracy/run.py --check` passes.
- `bin/streamrag doctor` still runs.

What later phases must know:

- Phase 3: `STREAMRAG_CONTEXT_BUDGET` is gone; `STREAMRAG_PROACTIVE` is not. `daemon_client.py` still imports
  `get_pid_path`.
- Phase 4: remove `get_graph_snapshot`, and empty the `shutdown` exemption in `tests/test_daemon_commands.py`.
- Phase 5: `native.py` has no call-site code and no subprocess; `tests/test_mcp_tools/test_tool_names.py` moves to the table.
- Phase 7: `shadow_ast.py`, with `tests/v2/test_shadow_ast.py` and `tests/test_shadow_integration.py`. That last file
  also holds `TestParamsExtraction`, which tests live behaviour: move it first.
- Phase 8: `semantic_path.py`, `_semantic_paths`, `take_tree`, `renamed_from`, `workspace.py`. SemanticPath is live:
  D-31's rule for same-file definitions must replace it, or links change.
- Phase 9: `debouncer.py`, `versioned_graph.py`, `_versioned`, `version`, the two saved keys, the lines that set
  `_versioned` in the hook and in `_load_or_create_bridge`, all debouncing, `_cleanup_deleted_files`, `process_change`,
  `get_session_changes`, then `streamrag/v2/` and `tests/v2/`. `test_v2_holds_what_live_code_reads` changes in phases 7, 8
  and 9.
- Phase 10: `pre_compact.py`, the `PreCompact` entry, `get_compact_summary`, and the rest of the guide's section "Code
  that nothing uses yet".
- Phase 11: `save_state`, `load_state`.
- Phase 16: `tests/performance/`, `benchmark.yml` and the `benchmark` marker.
