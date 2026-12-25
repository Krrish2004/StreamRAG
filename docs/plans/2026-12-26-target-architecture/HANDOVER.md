# Handover: building the target architecture

Written 26 December 2026, when work paused. Start here.

## Status

| Part | State |
|---|---|
| Architecture guide: overview, 15 module pages, 26 Sculta figures | Done |
| Design: 48 decisions that settle all 150 open questions | Done, reviewed twice, last findings fixed |
| Build plan: 53 packages in 19 waves | Done |
| **Building it** | **Not started. No source code has changed** |

`packages.json` lists every package with its wave, files, needs, checks and a `status`. Update `status` as you go.

## Git

- `docs/architecture` holds all of this and is [PR #5](https://github.com/Krrish2004/StreamRAG/pull/5). It is stacked on
  `feat/antigravity`, [PR #4](https://github.com/Krrish2004/StreamRAG/pull/4). Both are open; the owner merges them, #4 first.
- Local `main` is behind `origin/main`.
- Build on a new branch: `git switch -c feat/target-architecture docs/architecture`.

## What to read, in order

1. [`docs/architecture/README.md`](../../architecture/README.md): the system today.
2. [`docs/architecture/decisions.md`](../../architecture/decisions.md): the design to build. **It wins every disagreement**,
   except where a ruling in `waves.md` says otherwise.
3. [`waves.md`](waves.md): what is built in which wave, the check that ends each wave, and rulings where plans overlap.
4. `phase-NN.md`: the work order for each package. `P03-b` is in `phase-03.md`.

For reference: `module-notes/` (the evidence behind the design), `paper-notes.md` (arXiv 2611.34147), `probes/` (scripts that
show some of the defects) and `figure-drafts/` (used by phase 17). They were written before the decisions were amended,
so names in them can be out of date.

## Environment

The repository has a ready `.venv` (Python 3.14, not in git). `$PY` in the plans means `.venv/bin/python`. To rebuild it:

```bash
uv venv --python 3.14 .venv
uv pip install --python .venv/bin/python pytest==9.2.0 pytest-asyncio==1.5.0 jedi==0.20.2 msgpack==1.2.4 mcp==1.30.0 \
  rich==15.0.0 psutil==7.2.2 tree-sitter==0.27.0 tree-sitter-typescript==0.23.2 tree-sitter-rust==0.24.2 \
  pillow==13.0.0 numpy==2.5.5 scikit-learn==1.10.0 ruff
```

Node.js is needed for TypeScript. Phase 12 also needs the tree-sitter grammars for C, C++ and Java, which are not installed.

```bash
docs/plans/2026-12-26-target-architecture/run_tests.sh     # whole suite, in parallel parts
.venv/bin/python benchmarks/accuracy/run.py                # accuracy; run it alone
```

**Baseline before any change**, 26 December 2026: 1,768 tests passed, none failed, 63 skipped (optional `fastembed` is not
installed). Accuracy F1: requests .99, jinja2 .96, typer .95, aiohttp .94, werkzeug .93, ky .99, query-core .96, pinia 1.00,
hono .98, zod .96. The benchmark's test projects are in `benchmarks/accuracy/.cache`, which is not in git.

## How to build a wave

Packages in one wave touch different files, so they can be built at the same time in one working copy. Waves cannot overlap:
19 is the minimum, because one chain of 19 packages each needs the one before it.

1. **Build** each package from its section in `phase-NN.md`: tests first, and only the files it owns.
2. **Review** each package with someone who did not write it, against the decision's text and its "Done when".
3. **Fix** what the review proves.
4. **Gate**: join the packages, run the whole suite, run the wave's checks from `waves.md`, then commit once. Do not start the
   next wave until the gate passes. Never skip or weaken a test to get there.

The suite can be red inside a wave until its last package lands. Builders must use a short temporary `HOME` and stop their
own daemons. The first step is wave 1: `P01-a`, `P01-b`, `P01-c` and `P01-d`, the contract tests.

## Needs the owner

The design panel chose these; the owner has seen the first three and has not confirmed or rejected them:

- The regex parsers, the Rust/C/C++ binary and the Java parser are removed. Those languages move to tree-sitter (D-37).
- `streamrag/v2/`, `gating/`, `embeddings/`, the unregistered hooks and the `rust/` port are deleted (D-22).
- `ask_graph` and content search are removed, leaving 15 tools (D-12).
- The first release tag (D-04).

Ask before spending money or publishing. **Not approved:** the paid agent benchmark (about 152 runs, estimated at $8 to $25).
The edit-hook check in phase 10 also makes up to 3 short paid Claude Code runs. The owner was told and did not object, but
did not approve it either, so ask.

## Known problems today

All are real in the released code and fixed by the plan. The first three matter most to users:

- Renaming a function that is still used gives no `BREAKING` warning (D-24).
- If the daemon fails, the MCP server can answer from an old or empty graph without saying so (D-07).
- Deleting or renaming a function can link its callers to another function of the same name (D-24, D-33).
- `.mcp.json` works only when the agent starts in the repository's top folder (D-01). Plugin installs are not affected.
- The `PreCompact` hook does nothing, because Claude Code discards its output (D-25).
- The README says the agent benchmark used five Python projects. The data has four (D-41).
