# Paper brief: arXiv 2611.34147 and StreamRAG

Read in full: PDF v1 (the only version), converted with pdftotext. 14 pages, sections 1 to 10 plus references.
Raw text: https://arxiv.org/pdf/2611.34147

- Title: "Letting Models Manage Their Own Context: Where We Stand"
- Authors: Alessio Devoto, Avinash Vem, Tara Safavi, Sanjay Kariyappa, Yu-Hsuan Tseng, Paul Furgale, Ricardo Silveira Cabral
- NVIDIA Technical Report, arXiv:2611.34147v1 [cs.AI], 25 Nov 2026

## Verdict

The paper is not about code graphs, retrieval, or restoring anything after compaction. It compares who decides
when and what to compact: the harness, or the model through a context API. Its three mechanisms (a collapse API,
a usage indicator with a timing instruction, suffix KV cache reuse) all live in the harness or the inference
engine. StreamRAG is neither: it is an MCP server plus hooks. None of the three can be built in StreamRAG.

The earlier quick read said "the usable idea is restoring code facts after context compaction". The first half
is right (the main method does not transfer). The second half is NOT in the paper. The paper never proposes
re-injecting facts after a compaction. What it does contain is the opposite design: do not re-inject, keep the
originals outside the context and let the model fetch them by a stable tag when it needs them. That is the
part that maps onto StreamRAG, and it argues for removing the PreCompact summary, not for repairing it.

What the paper gives StreamRAG is therefore evidence for design decisions, not a method:

1. Keep facts outside the context, addressable by stable handle (archive by tag).
2. A capable model may simply not call an optional API (Opus 5.5: 4% of tasks). Same shape as StreamRAG's
   own benchmark (tools used in 0 of 40 runs).
3. One line of instruction moves behaviour a lot, and differently per model. Measure per model.
4. Anything inserted mid-history costs prefix cache. Keep server instructions and tool descriptions static.
5. Context is the scarce resource at tight budgets; long tool results are what fill it.

## Method (as the paper states it)

Two strategies in NOOA, NVIDIA's agent harness:

- Harness-driven: "at 80% of the context budget, the harness summarizes the earlier history, preserving the
  initial instructions and the 10 most recent events." (Section 3)
- Model-driven: "the model receives NOOA's context API, a live context-usage indicator, an instruction to
  consider compacting only once usage reaches 85%, and a context-pressure warning added to the request when
  the context approaches its limit." (Section 3)

Benchmarks: OfficeQA Pro v2 (90 questions) and MLE-bench Lite (22 Kaggle competitions). Budgets 8K to 512K
tokens. "Each budget is a hard limit on request size. If a request exceeds it, a fallback removes the oldest
events and retries; after three failures, the run counts as a wrong answer." (Section 3)
Models: GPT-6.1 Sol, Kimi K3, DeepSeek V4 Pro, Claude Opus 5.5.
KV part: suffix KV reuse prototype in SGLang with Qwen3.6-27B on MLE-bench Lite, OfficeQA Pro and DeepSWE.

## Mechanisms, with quotes

### M1. Collapse a range of events into a model-written summary
"In NOOA, the model can inspect its history and replace a range of events with a summary through its context
API (the collapse call)." (Section 2)
Listing 2: `summary_tag = self.events.collapse("3", "17", summary_text="Explored the repo layout; tests live in tests/unit.")`

### M2. Archive, retrieve by original tag
"Compacted events are archived, so the model can retrieve the originals by tag." (Section 2)
Listing 2 comment: "The originals are archived, not deleted: retrieve any event by its original tag"
`original = self.events["9"]`

### M3. Usage indicator, timing instruction, pressure warning
Quote as in Method above (Section 3). Figure 1 shows "usage indicator: 85%".

### M4. Harness baseline and why it is lossy
"The harness' heuristic policy decides when compaction happens and which parts of the history it covers, while
the model only generates the summary. While simple, this approach can be lossy and lead to loss of key
task-relevant information in the model's context." (Section 2)

### M5. Suffix KV cache reuse
"Editing the context, for example replacing part of the history with a summary, keeps that cache valid up to
the edit but invalidates everything after it, even text that didn't change (Figure 12), so a shorter context
isn't automatically cheaper." (Section 7)
"propose to reuse the KV cache of unchanged suffix text after an edit instead of recomputing it, which is an
approximation aimed at preserving useful model state while reducing serving compute work." (Section 7)

### M6. Hard-limit fallback
"If a request exceeds it, a fallback removes the oldest events and retries; after three failures, the run
counts as a wrong answer." (Section 3)

## Results, numbers as printed

- "GPT 6.1 nearly triples its score at a 32K budget on OfficeQA Pro v2 (21% -> 56%)" (Abstract; Section 1
  says "GPT 6.1 Sol"; Section 4: "improving accuracy by nearly 3x over harness-driven context management at a
  32K context budget")
- "DeepSeek V4 Pro shows less improvement, and Opus 5.5 rarely uses the context API." (Section 4)
- "GPT and Kimi are ahead of the harness baseline at small budgets, while Opus trails it until the budget is
  large enough that the strategies converge." (Section 4)
- "On MLE-bench Lite the effect is much smaller and limited to the tightest budgets (Figure 4), probably
  because its tasks need far less context." (Section 4)
- "GPT, Kimi, and DeepSeek call it in 42-53% of tasks. Opus rarely reaches for it: it edits its context in
  only 4% of tasks (Figure 5)." Figure 5 bars: DeepSeek V4 Pro 53%, Kimi K3 45%, GPT-6.1 Sol 42%,
  Claude Opus 5.5 4%. (Section 5)
- Compression: "the request shrinks by a median of 3.7x" for GPT; "the median is 2.1x for Kimi, 1.8x for
  DeepSeek, and 1.5x for Opus." (Section 5)
- Re-retrieval: "GPT retrieves the archived content again after 19% of its compaction calls, against 7% for
  Kimi and 3% for DeepSeek (Figure 6, right). Opus is at 14%, but it compacts so rarely that this estimate is
  noisy." Figure 6 labels: 18.6%, 6.9%, 3.5%, 14.1%. Caption: "This is a lower bound." (Section 5)
- Under pressure at 64K: "GPT reads the API docs before compacting in 69% of episodes and DeepSeek inspects
  the event history first in 46%, while Kimi compacts straight away in 49% (Figure 7)." Opus "returns an
  answer in most of its episodes instead of continuing." (Section 5)
- Timing: "Kimi's median first compaction drops from about 84% of the budget to 29% at 128K, and DeepSeek's
  from 83% to 40% at 256K." "Opus almost never compacts with the instruction, but without it, it compacts
  regularly and early, at a median of 16% of the budget at 128K." (Section 6)
- "At a 32K budget, both strategies have the same maximum context size, yet the model-driven agent processes
  41% fewer cumulative input tokens (36M vs. 62M) and scores slightly higher (43% vs. 41%)." (Kimi K3,
  Section 6)
- "At budgets of 128K and above, the variants without the timing instruction score about 8 points below the
  harness baseline for Kimi and DeepSeek. GPT and Opus show no comparable change in accuracy." (Section 6)
- "at a 64K budget, Kimi uses about 11% fewer cumulative input tokens than its harness baseline while scoring
  higher (57% vs. 52%). The effect varies by model: GPT shows no comparable saving" (Section 7)
- KV: "it cut prefill compute by 4-15% per request compared with standard prefix caching, with no measurable
  impact on task accuracy (Figure 13). Savings are largest on OfficeQA Pro because the suffix text that
  survives an edit is large, about 10K tokens or roughly 60% of the prompt on average" (Section 7)

## Limits (Section 8, the paper's own, plus what it does not cover)

- "Small benchmarks. OfficeQA Pro v2 has 90 questions and MLE-bench Lite has 22 competitions, so small
  differences between strategies or models may not be significant."
- "Simulated context pressure. We shrink the context budget to emulate longer tasks. This is a proxy"; "the
  fallback that drops the oldest events at the limit can itself affect scores."
- "Four models, unknown training." "Our explanation for GPT's stronger results is a conjecture, not a tested
  claim."
- "Single open model for KV reuse." "we measured prefill compute, not end-to-end latency or cost."
- Not in the paper at all: code graphs, static analysis, MCP, hooks, Claude Code, re-injection after
  compaction, retrieval quality. The only coding benchmark (DeepSWE) appears only in the KV experiment.
  MLE-bench Lite, the code-writing task, showed the smallest effect.
- Gains are concentrated at 8K to 64K budgets and "shrink as the budget grows". Coding agents on a
  200K-plus window sit where the paper says the strategies converge.

## StreamRAG evidence read for fit

- <repo>/hooks/hooks.json:4-26: only PostToolUse (Edit|Write|MultiEdit ->
  on_file_change.py) and PreCompact (-> pre_compact.py, timeout 20) are registered.
- <repo>/hooks/scripts/pre_compact.py:82-88: asks the daemon for
  get_compact_summary and prints the reply JSON, whose only key is systemMessage. Fallback at 96-98 prints
  the same shape (line 65).
- pre_compact.py:2-5: the docstring still says "Stop hook" and "sends shutdown to daemon". The code does not
  (line 89 comment: "PreCompact does not end the session; keep the daemon alive."). Stale docstring.
- <repo>/streamrag/daemon.py:1416-1454 handle_get_compact_summary: output is
  node count, edge count, file count (1432-1435), a count per node type (1436-1437), and the first
  MAX_CROSS_FILE_DEPS_DISPLAY = 10 (daemon.py:97) cross-file edges in graph iteration order (1441-1452).
  It takes no account of session_id, of which files the agent read or edited, or of the task. So even if
  Claude Code kept the output, it is a whole-project statistic, not the "key task-relevant information" the
  paper says compaction loses.
- daemon.py:986-1042 handle_get_read_context: gate decides silence / hub / mini (1018-1025), default budget
  DEFAULT_CONTEXT_BUDGET = 1000 (daemon.py:79, used 1094-1098), result is again {"systemMessage": msg}
  (1037). Only caller is hooks/scripts/pre_read_context.py:210, which hooks.json does not register.
- daemon.py:293, 855, 1456-1458: the daemon already records every file change of the session in
  _session_changes, served by get_session_changes and used by streamrag/mcp_tools/tracking.py:32. This is
  the task-relevant state that lives outside the context.
- <repo>/streamrag/mcp_server.py:287-294: server instructions are a fixed
  string with no counts or paths. Good for prefix caching; keep it that way.
- docs/architecture/README.md:89: "A node's id is a hash of its file, kind and name." Stable handle.

## Applicable ideas

### A1. Treat the graph as the archive; do not try to put it back into the context
Paper: M2. The model drops detail from context and re-fetches by tag; GPT did so after 19% of compactions.
StreamRAG: decide that after a compaction nothing is injected. The graph and _session_changes survive
compaction because they are in the daemon, not the context. Delete the PreCompact hook and
get_compact_summary (dead today anyway), and document: "facts are re-queried, not restored".
Caveat: the paper's archive holds the agent's own events; StreamRAG holds code facts. Analogy, not a tested
result. And see A2: re-fetch only works if the model actually calls the tool.

### A2. Do not rely on voluntary tool use; record it as a design constraint
Paper: Opus 5.5 used the API in 4% of tasks under the same instructions that got 42-53% from others; under
pressure it "returns an answer in most of its episodes instead of continuing."
StreamRAG: same finding as its own benchmark (0 of 40). The architecture doc should state that discovery by
the model is not assumed, and that any path that must reach the model is either harness-delivered (a
registered hook whose output the client really forwards) or user-invoked.
Caveat: the paper's API edits context; StreamRAG's tools answer questions. The 4% is about a different API.

### A3. One explicit, conditional trigger sentence in the server instructions, tested per model
Paper: the 85% instruction moved Kimi's first compaction from 29% to about 84% (128K) and flipped Opus from
compacting at 16% to almost never. Wording is a control surface, and it can over-shoot (8 points lost when
models compacted too early).
StreamRAG: mcp_server.py:289-293 says "instead of grep", which the benchmark does not support. Replace with
a condition for when to call (whole-project questions: impact, dead code, cycles, scope) and benchmark the
wording per client model, reporting usage rate as the paper does in Figure 5.
Caveat: no evidence the effect transfers from a compaction timing rule to tool choice.

### A4. Cache-safe placement rule
Paper: M5, "keeps that cache valid up to the edit but invalidates everything after it".
StreamRAG: rule for the docs: server instructions and tool descriptions are static (true today,
mcp_server.py:289-293); live data appears only in tool results, which are appended at the end of the
history. Never put node counts, timestamps or project paths in instructions or tool schemas.
Caveat: the paper measured self-hosted SGLang; hosted APIs differ in cache rules. Direction holds, sizes do
not transfer.

### A5. Short answers with handles, detail on request
Paper: "Reading documents fills the context quickly"; gains come where "the window is tight relative to the
task length".
StreamRAG: tool results stay small and carry file:line plus enough to re-ask; the default 1000 budget at
daemon.py:79 is the existing knob. Report tokens returned per tool in the benchmark, the way the paper
reports cumulative input tokens beside score.
Caveat: paper gives no number for tool-result size.

### A6. Evaluation method
Paper: sweep the context budget to create pressure; report usage rate, score and cumulative input tokens
together; exclude nothing silently (errors count as failures).
StreamRAG: rerun the 120-run agent benchmark at one tight budget to see whether a map helps when the agent
cannot hold many files, which is where the paper finds any effect.
Caveat: "Simulated context pressure ... is a proxy".

## Not applicable

- Collapse API (M1): StreamRAG cannot edit the agent's history. Claude Code, Codex and Antigravity do not
  expose it to an MCP server or hook.
- Usage indicator and pressure warning (M3): StreamRAG cannot see context usage.
- Suffix KV reuse (M5): inference-engine change on a self-hosted model.
- Training models for context management (Section 10): out of scope.
- Hard-limit fallback (M6): harness-side.
- "Restore code facts after compaction" via PreCompact: not in the paper, and blocked in practice because
  the hook's only output is systemMessage (pre_compact.py:87-88, daemon.py:1454) and the content is
  project-wide statistics (daemon.py:1432-1452).
- The accuracy numbers (21% -> 56% etc.): document QA under 32K; say nothing about code questions.
