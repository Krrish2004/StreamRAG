# hooks-context — notes (module: hooks and context delivered to the agent)

Repo: <repo>, branch docs/architecture, v3.0.0. Read-only review.
All paths relative to the repo root. "external" marks a claim about Claude Code itself that the repo cannot prove.

## 1. What is registered

- hooks/hooks.json:4-15 PostToolUse, matcher `Edit|Write|MultiEdit`, runs `python3 "${CLAUDE_PLUGIN_ROOT}/hooks/scripts/on_file_change.py"`, timeout 30.
- hooks/hooks.json:16-26 PreCompact, runs pre_compact.py, timeout 20.
- Nothing else. pre_read_context.py, pre_explore_redirect.py, pre_user_prompt.py are on disk and tracked (git ls-files hooks) but unregistered.
- Hooks exist only for Claude Code. No hook config for Codex or Antigravity is tracked (git ls-files shows none).
- .claude-plugin/plugin.json has no hooks key; hooks/hooks.json is found by convention.
- .github/workflows/correctness.yml:39 only checks that hooks/hooks.json parses as JSON.

## 2. on_file_change.py (live)

- 13-16: adds CLAUDE_PLUGIN_ROOT to sys.path; if the variable is unset nothing is added.
- 18-24: imports streamrag.models, languages.registry; on ImportError prints {"systemMessage": "StreamRAG import error: ..."}.
- 140-155: reads stdin JSON; requires tool_name in Edit/Write/MultiEdit and tool_input.file_path.
- 158-165: registry.can_handle(file_path) else exit 0.
- 168-169: project_path = input.project_path or $CLAUDE_PROJECT_DIR or input.cwd or os.getcwd(). (`project_path` is not a field I can find Claude Code sending; external.)
- 170-177: abs path, and relative path if inside the project.
- 180-181: paths outside the project (realpath commonpath) are ignored.
- 184-203 fast path: daemon_client.ensure_daemon(project_path) (may spawn the daemon and wait up to 15 s: daemon_client.py:30, 86-96), then send_request cmd=process_change with file_path, abs_file_path, project_path, session_id, timeout 8.0.
  - 196-200: prints the daemon response only if its systemMessage contains the substring "BREAKING"; otherwise prints {}.
  - 202-203: any exception is swallowed (`except Exception: pass`) and falls through.
- 206 fallback `_fallback_process_change` (27-137): loads the saved project graph (load_project_state, else per-session load_state, else an empty DeltaGraphBridge() with NO extractor registry: line 48), enables v2 features by poking private fields (51-67), indexes up to STREAMRAG_MAX_FILES default 200, cap 2000, 7 s budget (73-102), processes the change (114-115), then **save_project_state** (119) — the same file the daemon owns (storage/memory.py:196-221, ~/.claude/streamrag/graph_{hash}.json). Returns a BREAKING systemMessage for remove_node ops with had_callers (127-135).
- Worst-case time: 15 s daemon start + 8 s request + JSON load + 7 s index + save vs hook timeout 30 (hooks.json:11).
- Measured here (read-only snippet, STREAMRAG_DISABLE_DAEMON=1): importing models+registry 0.24 s, daemon_client 0.10 s; no third-party module is imported, so system python3 is enough.

Daemon side, handle_process_change (daemon.py:808-865):
- 814 can_handle, 818 normalise path, 821 _maybe_auto_init (no-op while background indexing: 439-440), 822 _cleanup_deleted_files every 10th call (597-612, CLEANUP_MODULO line 106).
- 825-828 old content from bridge._file_contents, new content read from disk (878-888; no MAX_FILE_BYTES check here, unlike _read_source 523-531).
- 831 debounce: _classify_change_tier (615-659) returns TOKEN when one line changed and length differs by <=1 char; such a change is buffered (890-913) and the handler returns {} — so no BREAKING and no session_changes entry. It is applied later by _debounce_flush_loop (1716-1731) through _apply_content, which does not build a summary.
- 835 _process_file_change (915-928) -> bridge.process_change.
- 836-837: no ops -> {}. This also happens when the watcher or the pre-question catch-up (761-778, 1796) already applied the file, so whether a BREAKING note appears depends on who gets there first.
- 840-846: updates the embedding index if one exists.
- 849 _build_change_summary (930-949): "StreamRAG: N ops", + " | BREAKING: name removed (used by a, b, c)" (951-963, MAX_CALLERS_DISPLAY=3 line 99), + " | WARNINGS: ..." only if env STREAMRAG_PROACTIVE is set in the daemon's environment (944; 965-984).
- 852-859: appends to self._session_changes (unbounded list, daemon.py:293). **This is the only place it is appended** (grep: daemon.py:855 only). The MCP tool session_changes reads it (mcp_tools/tracking.py:32-36). So edits seen only by the watcher/catch-up (all Codex and Antigravity edits; Bash-made edits in Claude Code) never appear in session_changes.
- 862-863 invalidates the context stabilizer. 865 returns {"systemMessage": msg}.
- Rename: BREAKING is generated only for remove_node with had_callers (daemon.py:958; on_file_change.py:129). Renames do not produce it (matches the verified finding).

Delivery (external): the hook prints top-level {"systemMessage": ...}. In Claude Code that field is a message shown to the user; text reaches the model through hookSpecificOutput.additionalContext or decision/reason. The repo's own verified finding says the same field is discarded for PreCompact. No test or benchmark in the repo shows the agent ever receiving a BREAKING note. To be confirmed against the Claude Code hook reference before the design is frozen.

## 3. pre_compact.py (live, no effect)

- Docstring (2-6) says "Stop hook ... sends shutdown to daemon": stale; it is registered as PreCompact and does not shut anything down (89).
- 17-20: imports storage.memory; exits silently on ImportError.
- 75-76 project path as above.
- 79-93: only if the daemon socket is live (_is_daemon_alive; does not start one), cmd=get_compact_summary, timeout 8; prints the response if it has systemMessage.
- 96-98 fallback _fallback_compact_summary (23-65): loads the whole saved graph JSON and rebuilds the same summary. Duplicate of daemon.py:1416-1454.
- handle_get_compact_summary (daemon.py:1416-1454): entity/edge/file counts, counts per node type, the first 10 cross-file edges in iteration order (MAX_CROSS_FILE_DEPS_DISPLAY line 97). Walks every node twice and every edge once on the event loop.
- Verified upstream: Claude Code discards the output (docs/architecture/README.md:186).
- Tests: tests/test_hooks.py:237-306 re-implement the summary inside the test (`_build_summary`, 240-276) rather than running the script; tests/test_daemon.py:141-160, 481-491 test the handler.

## 4. The three unregistered scripts

History: commit d46e0d4e (2026-02-21) "remove push-based injection hooks": pre-read-context "caused 2.24x token bloat", pre-explore-redirect "confused the model", pre-user-prompt "heavy injection every turn"; "The removed hook scripts are preserved as reference (not deleted). MCP tools ... replace all push-based functionality with pull-based access."

pre_read_context.py (PreToolUse Read):
- 22-24 SIGALRM 2 s self-kill. 46 state dir ~/.claude/streamrag/session_state/{session_id}.json (session_id used in a file name unsanitised: 51, 65). Never cleaned up.
- 187-196 loads state and FeedbackTracker; 205 project_path = input.project_path or cwd (no CLAUDE_PROJECT_DIR, unlike the live hooks).
- 207-225 daemon cmd=get_read_context, timeout 1.5. 222: `state["injected_entities"] = injected_entities[-50:]` — never adds anything, so dedup is a no-op on the daemon path; the daemon ignores the injected_entities field entirely (daemon.py:986-1042 never reads it).
- 199-204 comment: FeedbackTracker only applies to the fallback path; and FeedbackTracker.check_usage is never called anywhere (gating/feedback.py:30-37 says so), so consecutive_ignores never rises above its loaded value and dampening never triggers.
- 88-164 fallback duplicates daemon logic (gate, hub/mini formats, fuzzy path match 104-108).

pre_explore_redirect.py (PreToolUse Task/Grep): 157-174 daemon cmd=classify_query timeout 2.5; 40-143 fallback duplicates daemon.py:1154-1202 and _execute_command (53-86 vs daemon.py:1460-1491).

pre_user_prompt.py (UserPromptSubmit): 293 reads `user_prompt` (external: the Claude Code field is `prompt`; unverified here); 46-76 resets the shared session state; 302-317 daemon cmd=classify_user_prompt timeout 1.5; 205-279 fallback with a different order of steps from the daemon (hook: gate first, then classify_explore_prompt, 215-235; daemon: classify_explore_prompt first, then gate, daemon.py:1216-1239) and a different final fallback (_mentioned_entities_context 192-202 vs daemon word scan 1243-1248). 129-187 builds/loads the embedding cache with the same file name as the daemon (index_{hash}.npz; daemon.py:392-395).

Daemon handlers with no registered caller:
- get_read_context daemon.py:986-1042 (+1044-1107, 1126-1152). Callers: pre_read_context.py:210 and tests only.
  - 989 raw file_path, not normalised; a Read hook sends an absolute path, so it depends on the fuzzy match 1054-1057 (`fp.endswith(file_path) or file_path.endswith(fp) or file_path in fp`), which returns the first hit in set order: "/x/data.py".endswith("a.py") is true, so a wrong file can be chosen.
  - 996-998 message "It will initialize on your first file edit" is no longer true (the daemon indexes at start: 1838-1844).
  - 1010-1012, 1061-1080: cache through AdaptiveContextStabilizer (v2/context_stabilizer.py:108-149, window 100-500 ms, one cached file).
  - 1034-1035 if the gate raised, falls back to full context with STREAMRAG_CONTEXT_BUDGET (1094-1098).
- classify_query 1109-1124, 1154-1202. Caller: pre_explore_redirect.py:163 and tests. The hint text tells the agent to run `python3 ${CLAUDE_PLUGIN_ROOT}/scripts/query_graph.py ...` (classify.py:104-109), a pre-MCP interface.
- classify_user_prompt 1204-1248 (+1250-1414). Caller: pre_user_prompt.py:307 and tests.
- _execute_command 1460-1491 imports scripts/query_graph.py by sys.path and captures stdout with contextlib.redirect_stdout: process-global, inside the daemon.
- HANDLERS table 1735-1750.

## 5. gating/

- injection_gate.py:100-156 should_inject_on_read: score = 0.4*cross-file incoming edges + 0.3*cross-file outgoing edges + 0.3*distinct other files; hub >= 3.0 (budget 1000), mini >= 1.0 (300), else silence. Thresholds are constants 103-106; no evidence in the repo of how they were chosen.
- 158-178 classify_query: embedding centroids (31-72, 191-229; thresholds 185, 189) then regex (77-90, 232-241). 239-241: both branches return "simple" (redundant test).
- _get_centroids 58-72 caches in a module global, no lock.
- Without fastembed every call raises inside _classify_by_embedding and logs a WARNING (225-229) before the regex fallback: one warning per prompt.
- feedback.py: FeedbackTracker; check_usage documented as an unused placeholder (30-37).
- Callers of InjectionGate: daemon.py:1018, 1223; pre_read_context.py:117-118; pre_user_prompt.py:216. All on dead paths. daemon.py:50 imports it at module load.
- Tests: tests/test_injection_gate.py, test_feedback_tracker.py, test_gated_read_hook.py, test_gated_prompt_hook.py.

## 6. embeddings/

- model.py: jinaai/jina-embeddings-v2-base-code via fastembed, 768 dims (18-19), cache dir ~/.claude/streamrag/models (20). model.py:10 imports numpy at module top.
- index.py: dense matrix + id list; build_from_graph embeds every node in one call (39-57); update/remove; save/load npz (194-218).
- scorer.py: 0.5 embedding + 0.3 degree centrality + 0.2 lexical (27-29); loops over all nodes in Python per query (120-123, 150-175).
- cluster.py: KMeans (sklearn imported inside fit, 70), k = min(sqrt(n/3), 20).
- pyproject.toml:36 optional extra `embeddings = ["fastembed>=0.3.0", "scikit-learn>=1.3.0"]`. scripts/launch.py:23-31 REQUIREMENTS does not include it, so the managed environment that runs the daemon never has it; HAS_EMBEDDINGS (daemon.py:54-63) is False for every launcher install. Confirmed False in this checkout's python (numpy, fastembed, sklearn all missing).
- Daemon use: _ensure_embedding_index 374-431 — loads any cached npz with size > 0 without checking it matches the graph (399-408); builds synchronously on the event loop (410); never re-saves after incremental updates (840-846, 582-595). Updates happen only on the hook path (840) and deletions (610, 1662); edits applied by the watcher/catch-up (_apply_content 533-547) do not update it. The clusterer is fitted once (419-426) and never refitted.
- Reached only from _try_impact_context 1250-1275 and _try_cluster_context 1277-1300, i.e. only from classify_user_prompt. Confirms the verified finding.
- Tests: test_embedding_{model,index,scorer,cluster,integration}.py, skipped without fastembed (pytest.importorskip, e.g. test_embedding_model.py:6).

## 7. agent/context_builder.py

- get_context_for_file 12-54, get_entity_signature 57-80 (no caller found outside tests), format_rich_context 119-264, format_graph_summary 267-283, format_hub_context 286-375, format_impact_context 378-449, format_cluster_context 452-477.
- Live caller: only format_graph_summary (smart_query.py:367-368). Everything else is called from the dead handlers/hooks (daemon.py:51, 1023, 1100-1102, 1270, 1295; pre_read_context.py:134-149; pre_user_prompt.py:194, 241, 262).
- Budgets are characters, though daemon.py:79 calls DEFAULT_CONTEXT_BUDGET a "token budget".
- Two prefixes: "[StreamRAG]" (150) and "[SR]" (333, 428; cluster.py:34).
- format_rich_context: comments say 30% for callers, code uses 0.35 (189-190).

## 8. AI sessions

- handle_start_session daemon.py:1493-1501; handle_complete_session 1503-1529; daemon_client.start_session/complete_session daemon_client.py:154-169. No caller outside tests/test_daemon_sessions.py (grep).
- The client sends proposed_changes (daemon_client.py:167-168); the handler never reads it (1511 passes session_id only), so conflict detection (v2/versioned_graph.py:292-300) cannot run: results are only "clean" or "clean_with_drift".
- AISessionManager.complete_session returns SessionResult(status="error") for an unknown id (versioned_graph.py:282-283), never None and never raises, so daemon.py:1512-1515 is dead and an unknown id returns {"status":"error",...} without an "error" key.
- start_session deep-copies the whole graph (versioned_graph.py:268; graph.py:832-850) on the event loop; up to 10 kept for 300 s (238-254, 316-330).
- _enable_session_manager daemon.py:359-366 creates it for every daemon.

## 9. Backup files and other copies

- hooks/hooks.json.v3.bak: the pre-d46e0d4e registration (PreToolUse Read/Task/Grep, PostToolUse incl. NotebookEdit, UserPromptSubmit, Stop) calling `${CLAUDE_PLUGIN_ROOT}/bin/streamrag hook <name>`. bin/streamrag now execs scripts/launch.py (bin/streamrag:4) and streamrag/cli.py has no `hook` subcommand (grep found none), so these commands no longer exist.
- hooks/scripts/on_file_change.py.v3.bak: the earlier, chatty on_file_change (always returns "StreamRAG: N ops", STREAMRAG_PROACTIVE warnings, no outside-project guard, no CLAUDE_PROJECT_DIR). Both .bak files were added by commit d46e0d4e and are tracked. Nothing reads them.
- rust/crates/streamrag-hooks/src/{on_file_change,pre_read_context,pre_explore_redirect,pre_user_prompt,pre_compact}.rs and rust/src/main.rs:87-91: a Rust port of all five hooks (42 tracked files under rust/). Not referenced by hooks.json.
- Legacy per-session graph files ~/.claude/streamrag_graph_{session_id}.json: storage/memory.py:148-185; read by all hook fallbacks (on_file_change.py:46, pre_compact.py:31, etc.) and scripts/{dump_graph,init_graph,query_graph}.py.
- paper/ diagrams still describe systemMessage context injection (paper/diagram_exports/generate_dfd.py:184-185).

## 10. Project identity

- Hooks: input.project_path or CLAUDE_PROJECT_DIR or input.cwd or cwd (on_file_change.py:168-169, pre_compact.py:75-76). Dead hooks: input.project_path or cwd (pre_read_context.py:205 etc.).
- MCP server: --path or CLAUDE_PROJECT_DIR or cwd (cli.py:20-28).
- Socket name: sha256(abspath)[:12] (daemon.py:191); abspath, not realpath, so a symlinked path or a different cwd names a different daemon. The hook's ensure_daemon would then start a second daemon for the same tree.
- The daemon handler takes project_path from the request for normalising (812, 818) but reads from self.project_path (883).

## 11. Tests that matter

- No test runs on_file_change.py main() or pre_compact.py main() end to end; TestOnFileChangeLogic (tests/test_hooks.py:308-355) tests the bridge, TestPreCompact tests a copy of the logic.
- The three unregistered scripts have more tests than the two live ones (test_hooks.py:115-235, 357-707).
- No test asserts the shape of hook stdout against what Claude Code accepts.
