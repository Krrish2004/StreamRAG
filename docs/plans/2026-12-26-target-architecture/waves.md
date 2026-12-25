# Waves

19 waves, 53 packages. This file replaces the earlier waves.md, and its rulings replace all earlier ones.
Where a phase plan and a ruling here differ, the ruling wins. decisions.md wins over the plans, except where a ruling says otherwise.

Why not fewer: P01-b, P02-c, P03-c, P04-b, P05-a, P06-a, P07-c, P08-b, P08-d, P09-d, P10-a, P10-c, P11-b, P12-d, P13-c, P14-b, P15-a, P16-d, P17-b
is a chain of 19 packages in which each one shares a file with, or needs, the one before it.

## Owner's approval of paid runs

Given on 26 December 2026, after the plans were written. It replaces every statement in this file, the phase plans and
`packages.json` that the paid agent run is not made or that the owner has not agreed. The limits are in
[HANDOVER.md](HANDOVER.md), "Decided by the owner". Release tags and publishing still need a separate yes.

## Every gate

1. `$PY -m pytest tests/ -q --require-native` is green (`$PY` = `.venv` in the repository; Node on PATH). Expected failures only for later phases. From wave 7 on the tree-sitter tests must run, not skip.
2. `ruff check --select E9,F streamrag hooks scripts tests benchmarks` exits 0.
3. `$PY docs/architecture/register.py` prints `150 unique ids`, and `tests/test_guide.py` passes.
4. The "Done when" checks of the wave's packages, with everything in. Remove `__pycache__` before greps and `ls` checks.
5. No daemon or parser child is left running, and the user's `~/.claude` is untouched.
6. Commit the wave. Then run the checks that need tracked files (`git ls-files`, `git diff --exit-code`). No push, no tag.

"Accuracy" below is `$PY benchmarks/accuracy/run.py --check`, run by the gate alone on the machine, after the suite.

| Wave | Packages | Extra gate checks | Accuracy |
|---|---|---|---|
| 1 | P01-a, P01-b, P01-c, P01-d | contract tests 18 passed, 14 xfailed, three times in a row | yes, twice; the baseline is committed here |
| 2 | P02-a, P02-b, P02-c | 15 tools; 8 daemon commands, each but `shutdown` with a sender; `find_path` returns text; no import of a deleted module | yes |
| 3 | P03-a, P03-b, P03-c | every client reaches one socket from root, subfolder and symlink (`test_one_daemon.py`) | yes (parser and registry paths moved) |
| 4 | P04-a, P04-b, P04-c | fake-socket tests for every outcome; no graph code in the proxy; a 3.0.0 daemon is replaced once | not needed: no linking change |
| 5 | P05-a, P05-b, P05-c | `len(TOOLS) == 15`; no subprocess or tree walk in `mcp_tools` | yes, unchanged |
| 6 | P06-a, P06-b, P06-c, P06-d | lint test on private graph access; `check_invariants()` exists | yes, unchanged |
| 7 | P07-a, P07-b, P07-c | every extractor returns `ExtractionResult`; failed-parse tests | `--language python` must exit 0; also run all ten and explain any TypeScript difference. Baseline not rewritten |
| 8 | P08-a, P08-b, P08-c | seven files in `streamrag/bridge`; restart with one changed file does no bulk build | **skipped: cannot run.** `run.py` calls `CodeChange` and `process_change`, which P08-b deletes; P08-d ports it |
| 9 | P08-d | incremental equals bulk; the nine probes | yes: first against the old baseline (no lower precision), then the new baseline is written, reviewed, and `--check` exits 0 |
| 10 | P09-a, P09-b, P09-c, P09-d | `ls streamrag/v2` fails; one ingestion function; hard cap; revision, epoch and journal survive a clean restart | yes, through `index_project`; `accuracy.json` unchanged |
| 11 | P10-a, P10-b | hook subprocess tests; `broken_callers` delivered; `hook_note_check.py` tested with a fake `claude` only | not needed |
| 12 | P10-c | live hook check run or reported as not run; `hooks.json` agrees with the result; no `PreCompact` | not needed |
| 13 | P11-a, P11-b | state round trip; the three greps of D-39 are empty; edit, shutdown, start: the edit is still listed and nothing is parsed again | yes |
| 14 | P12-a, P12-b, P12-c, P12-d | conformance on every tier with no skip; second Node build is byte-identical; child health tests | yes, all ten; any baseline change is explained |
| 15 | P13-a, P13-b, P13-c | `install.sh` in a temporary home from a tagged scratch clone; `doctor --json` parses; lock test with `CI=1` | not needed |
| 16 | P14-a, P14-b, P16-a | `status --json` has schema 1; `streamrag/tui` is client code; dashboard opened once by hand | yes; exit 1 on a raised baseline in a scratch copy; exit 2 without Node |
| 17 | P15-a, P16-b | static prompt tests; generated tool table has no diff; smoke test. Then the real scale run, alone, and `scale.json` committed | not needed |
| 18 | P16-c, P16-d | harness tests with a fake `claude`; `--summarize` gives no diff; `test_published_numbers.py` | not needed |
| 19 | P17-a, P17-b, P17-c | no xfail left; `test_decisions.py`; 48 Built or Partly built lines; all figures build | yes |

Moved ahead of their phase: P16-a (needs phases 1, 8, 9, 12, 13; phase 14 changes no extraction or linking) and P16-b (needs P16-a and phase 14;
phase 15 changes only text). This saves no wave. It takes the scale run, which needs an idle machine, out of the wave that publishes its numbers.

## Rulings

1. General: every wave is committed by its gate; engineers never commit, stash, checkout, reset, restore or clean. A file on a package's list that an earlier wave already deleted is skipped and reported. A file listed as 'create' that already exists is extended, not rewritten. Nothing is pushed and no release tag is created; tags in throwaway scratch clones are fine.
2. General: packages in one wave whose 'needs' name each other build against the interface frozen in the phase plan. The named owner lands the interface files first; the others write tests meanwhile and never create a second copy. Checks that need all packages are run by the gate, not waited for by an engineer.
3. General: a package that lists a file only under 'tests' and not under modify, create or delete runs it and does not edit it. So tests/test_bridge.py belongs to P02-c in wave 2 (P02-a only runs it and sends needed edits), and tests/test_conformance.py belongs to P12-a in wave 14 (P12-b and P12-c only add their fixture folders).
4. General: the package that owns tests/test_contracts.py in a wave also owns tests/contract_kit.py. In a wave where nobody owns them, a failing contract test is a regression; the gate may adapt names inside contract_kit.py but never an assertion.
5. Wave 1: P01-a creates the agreed test names, P01-b writes them into the guide. P01-d alone edits benchmarks/accuracy and .gitignore. The committed baseline is the one the gate confirms after P01-c's lint edits are in.
6. Wave 2: P02-a and P02-b edit importers before deleting modules. P02-c deletes at once and does its guide lines last. TestParamsExtraction stays in tests/test_shadow_integration.py; P07-b moves it to tests/test_params_extraction.py (creating the file) before deleting the old one. streamrag/workspace.py stays here.
7. Wave 3: P03-a writes paths.py and P03-b writes ipc.py as their first act.
8. Wave 4: P04-a first lands the final ipc.py signatures, tests/fake_daemon.py and mcp_tools/errors.py.
9. errors.py: P04-a creates streamrag/mcp_tools/errors.py; P05-a extends it.
10. Wave 5: P05-a first lands errors, budget, resolve, the snippets signatures, the host Protocols, the graph and bridge members and tests/test_mcp_tools/fakes.py. P05-b deletes the four shared formatters only after P05-c stops importing them. P05-b owns modules/mcp-tools.md; P05-c sends its lines.
11. Names added by P05-a (affected_files, exports, is_current, tracked_files, content_hash, files, has_file, nodes_by_suffix; MAX_SOURCE_BYTES in languages/registry.py) are final: P06-a, P07-a and P08-b keep or move them and do not add them again.
12. Wave 6: P06-a lands models.py, graph.py, languages/table.py, builtins.py and externals.py first and complete; the tree is broken until all four packages are in. P06-d runs the lint test last.
13. workspace.py: P06-a deletes streamrag/workspace.py and tests/test_workspace.py; P08-a only checks that they are gone. P08-a alone deletes similarity.py and convention_resolvers.py.
14. ASTEntity.typed_calls, ipc_calls and tags are added by P06-a; P07-a only checks them and adds ExtractionResult.
15. State file number: P06-d sets format_version 4, so P07-c uses 5, not the 4 its plan says. P08-c and P09-c raise it by one if they change the record's shape. P11-a starts a new key, format: 4, which is separate from format_version.
16. Wave 7: P07-a's first edit is ExtractionResult, base.py and the registry signatures. P07-b creates languages/hashing.py; P12-a extends it.
17. tests/test_language_table.py is created by P06-a and extended by P12-a. tests/test_benchmark_accuracy.py is created by P01-d and extended by P16-a.
18. Wave 8: P08-a, P08-b and P08-c only. If the contract tests are red because contract_kit.py uses the deleted bridge API, the gate ports just those calls; P08-d starts from that version. Nobody edits benchmarks/accuracy/run.py in this wave.
19. Hook fallback: P08-c deletes _fallback_process_change; P09-d and P10-b only check that it is gone.
20. tests/test_visualization.py and tests/test_bridge_op_batch.py leave in wave 2 (P02-b, P02-a); P08-c and P08-b skip them. tests/test_live_mcp_integration.py: P08-c deletes single tests, P09-b deletes the file if it is still there.
21. The bridge method process_change leaves with P08-b; the daemon command process_change leaves with P09-a.
22. Wave 10: P09-a moves daemon.py to daemon/server.py within minutes, before P09-b and P09-c create files in the package. P09-a creates the command notify_change; P09-d switches the hook to it. P09-d deletes debouncer.py and versioned_graph.py after P09-a and P09-c stop importing them, and moves run.py to index_project after P09-b's function exists. If one is not ready, P09-d says so and the gate finishes the step.
23. accuracy.json is written only by P01-d, P08-d and, with a reason per project, P12-d and P16-a. In every other wave a difference is a defect to fix.
24. Waves 11 and 12: P10-b builds hook_note_check.py and tests it with a fake claude. Only P10-c may run it for real: at most 3 short non-interactive sessions in a temporary project, with a temporary plugin directory holding copies of this repository's hook files, no permission-skipping flag, and no change to the user's settings or installed plugins. Every completed run counts; do not repeat until one passes.
25. Live check passed: P10-c registers the one PostToolUse entry; five commands.
26. Live check completed and failed: P10-c sets hooks to {} and itself carries out the 'When the gate fails' lists of P10-a and P10-b, because those packages are finished by then; four commands.
27. Live check not possible: this overrides the P10-c plan and the wording of D-23 and D-25. The PostToolUse hook STAYS registered (new entry, timeout 5), PreCompact still goes, and the command table has five names. No hook_note.json is written and D-23 gets no link to it. tests/test_hook_registration.py checks that state and marks the open gate as an expected failure. The checks that need the file are reported as not met.
28. In that not-run case P17-c replaces the expected failure with a plain assertion of the state above, marks D-22, D-23, D-25 and D-41 'Partly built', and never creates the record. P16-d and P17-b do not claim that the check passed.
29. Storage: P09-c builds the saver, the journal and the final flag; P11-a and P11-b extend them. P11-a owns save.py, server.py, ingest.py and memory.py; P11-b owns bridge/update.py and journal.py. P10-a does not touch storage or save.py.
30. Wave 14: P12-a lands table.py, hashing.py, the contract in base.py, the build_registry signature and the conformance harness first. P12-b lands treesitter.py first for P12-c. P12-d lands the NodeParser signature early. P12-a deletes the regex sources last, once the fixtures of P12-b and P12-c pass.
31. Doctor and status: P12-d makes only the small parser edit in cli.py. P13-c writes status.py and doctor.py, and P13-b's cli.py calls them. P14-b later edits status.py.
32. Wave 15: P13-a writes tests/launch_fakes.py first. P13-a owns tests/test_launch_paths.py and removes the mark of test_install_fails_when_setup_fails; P13-b makes it pass in install.sh. P13-b owns the STREAMRAG_PYTHON row in SETUP.md. The release tag and the transcript against a real Claude Code stay with the maintainer.
33. Wave 16: P16-a runs beside phase 14 and touches only benchmarks/accuracy, accuracy.json, benchmark.yml and its test. Its accuracy run waits for the gate. Until P16-b deletes tests/performance, P14-b's perf_counter grep leaves that folder out.
34. Wave 17: P16-b builds scale.py and its tests with small inputs. The gate makes the real run after the suite and commits scale.json. P15-a names the skill streamrag-map, because streamrag-context is already a command; report this choice.
35. Wave 18: P16-c lands agent.json first, summarised from the two recorded run files. P16-d changes the README numbers after that. The paid agent benchmark is NOT run: the harness is tested with a fake claude, the real run is reported as not run, and README numbers that depend on it carry the date of the existing data.
36. Wave 19: P17-a owns docs/architecture/figures; P17-b owns the guide, README, SETUP, CLAUDE, CHANGELOG, paper/README.md and tests/test_paper_record.py; P17-c owns decisions.md and all repairs in code and tests. P17-c writes the Built lines of D-43 and D-48 only after P17-a and P17-b are in; otherwise the gate adds them.

## Risks

- The suite is red inside most waves until the last package lands (above all 6, 7, 8, 10 and 14). One person must own the joint run and send defects to the owning package.
- Waves 10 and 14 are the largest: four packages each, over daemon, bridge, extractors, Node source and CI. P09-d and P12-d end with steps that need the others, so expect the gate to finish some of them.
- Wave 8 is committed with no accuracy check. A linking error made there shows only in wave 9, whose engineer may then have to repair files of P08-a, P08-b or P08-c.
- P08-d may accept a lower F1 because guessing is gone. That result becomes the bar for every later gate, so a person should read the per-project reasons before wave 10.
- Accuracy needs jedi, Node with npm ci, and the cache or the network. Phase 1 renames cache entries, and five TypeScript entries are links into a scratch folder that can disappear. If it cannot run, report it as not run, never as passed.
- The 5 s extraction guard can time out on a loaded machine and change accuracy or test results. Run accuracy and scale alone.
- Tests skip without tree-sitter, so a green run in the wrong environment proves nothing. Use `.venv`; HANDOVER.md lists its packages.
- The live hook check spends a little of the user's Claude usage. If it is not run, the hook stays registered without proof that Claude Code shows its note, against the text of decisions.md. The owner of decisions.md should confirm that.
- Between waves 10 and 12 the edit hook is in transition, and in wave 11 pre_compact.py asks for a command that no longer exists. It must fail silently. Anyone who runs the plugin from this working copy sees half-built behaviour during all waves.
- The state file is refused after several waves, so projects index again each time. This is intended.
- The first commit would mix the 13 already modified guide files with wave 1. Commit them separately first, so that wave diffs stay readable.
- Parallel engineers share one copy: each needs a short temporary home under /tmp (Unix socket paths are limited to about 104 bytes) and must stop its own daemons.
- These parts stay open at the end: the first release tag, the macOS and nightly CI runs (nothing is pushed), the install transcript against a real Claude Code, and the paid agent run. D-04, D-41 and D-42 will be 'Partly built'.
