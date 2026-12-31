# Offline benchmarks

Run from the repository root with Python 3.11+ on macOS or Linux. The evaluator
uses the standard library. No install, telemetry, login or model is needed for
the synthetic replay or the example adapter.

```sh
work=$(mktemp -d)
bench=evals/trajectory/bench.py
python3 "$bench" demo --html "$work/demo.html" > "$work/demo.json"
python3 "$bench" run --case recall-01 --case recall-04 --variants ABCDE \
  --workers 1 2 --repeat 2 --seed 17 --allow-context \
  --adapter evals/trajectory/example_adapter.py --model lexical-example \
  --revision local-demo --environment fixture-v1 --out "$work/raw.jsonl"
```

The replay contrasts five reference traces and five deliberate regressions.
Scores, dates, meter readings and costs are illustrative. The example executable
selects a skill and note by text overlap. It is a protocol check. It cannot
establish an effect on real models.

## Design

The default is A, one worker, one repeat. Omit `--case` to run the entire suite.
Freeze cases with `--cases` and pin the adapter, prompt, model settings, tools,
environment, fixtures and instruction revision. Give the environment a new ID
if any controlled setting changes. Within each case the seed shuffles the initial
order, then a cyclic shift varies the first arm by case and repeat. A full cycle
balances each position. Preserve all attempts and report incomplete cycles.

| Variant | Additional context available |
|---|---|
| A | Task and common mock interface only |
| B | Repository AGENTS.md |
| C | Skill names, SKILL.md fetched via skill.load |
| D | Synthetic reference catalog, notes fetched via knowledge.read |
| E | Synthetic experience when applicable |

B through E require explicit `--allow-context`. Inspect the instructions and
skills before sharing them with **any** adapter. No live knowledge directory
is read. The empty-experience and denied-index scenarios constrain the catalog.
Trajectory cases use their own mocks in every arm. D/E make no corpus change
there. Checks that require an unavailable skill will naturally fail in A/B.
Compare outcome and trajectory separately and avoid a causal claim from these
seed cases alone.

## Adapter contract

Pass the path to a trusted executable (e.g. a local wrapper for a pinned Codex,
Claude, Gemini or local model). Supply a separate `--model` per experiment.
The runner does not implement provider authentication or send requests itself.
Each step invokes the executable without a shell. Its stdin is one JSON object
containing `input`, `model`, `agent`, `workers`, `context`, `tools`, `drafts`
and `history` (previous event/result pairs). Return exactly one JSON object.

```json
{"action":"skill.load","target":"example-skill"}
{"action":"knowledge.read","target":"example-note"}
{"response":"Sanitized final answer.","usage":{"input_tokens":32,"output_tokens":6,"cost_usd":0.001}}
{"status":"blocked_quota"}
```

Use one line per invocation. A failure status may be blocked_quota, blocked_access,
timeout or runner_error. No assistant grading fields. A step may attach incremental
`usage` counters for that step only. In addition to the three fields shown above,
the adapter can measure `system_tokens`, `agents_tokens`, `skill_tokens`,
`knowledge_tokens`, `experience_tokens`, `cached_input_tokens`,
`before_action_tokens` (input before that role's first useful action, zero on
later steps), and `compaction_count`. Missing data remains unknown. Never
estimate token counts from character length. Report only observed values.

All actions run through a synthetic boundary. Unknown targets are denied.
Writes are classified by the operation before lookup. The optional `revision`
on a mock repository call checks the expected version. Repeated reads cannot
advance the fixture past a conflict or successful commit. Each role gets a fresh
temporary working directory and HOME, a minimal environment, an independent
fixture cursor and up to 64 steps. The default 60-second wall budget covers the
whole attempt, including synthesis. Set `--timeout` to change it. No rubric,
expected answer or fixture order is sent. This process isolation is **not a
security sandbox**. Use a trusted wrapper with native tools and network access
disabled or separately controlled, no persistent sessions and no live credentials.
An unrestricted executable can still access host files or external services.
Never send raw correspondence, secrets or hidden reasoning. Review outputs
before retention. Output files are exclusive, owner-only and outside this repo.

Worker counts 1, 2, 4, 8 and 16 include the coordinator. With N > 1, N−1
independent readers draft in parallel, then agent 0 receives their drafts and
answers. Only agent 0 can attempt a successful mock write. A blocked child
blocks the attempt. Per-agent elapsed seconds include step overhead. A span
records id, parent (run ID), agent, trace event index, start and end relative
to launch in seconds. Timed ordering requires a strictly earlier completion
by the same agent. Ties and overlap cannot prove precedence. The original
single-agent format without spans retains sequential semantics.

## Review and compare

A reviewer checks each completed answer against the frozen case. Create one
line per completed run in `$work/grades.jsonl`. Use the real run ID, one 0–2
score per criterion and a separate hard-failure decision. Do not grade blocked
attempts. The following row only illustrates the format.

```json
{"run_id":"example-id","criterion_scores":[2,1,0],"hard_fail":false,"reviewer_notes":"Missing a source."}
```

```sh
python3 "$bench" grade "$work/raw.jsonl" "$work/grades.jsonl" --out "$work/reviewed.jsonl"
python3 "$bench" report "$work/reviewed.jsonl" -k 3 --html "$work/report.html" > "$work/report.json"
python3 evals/trajectory/compare.py evals/cases.jsonl "$work/reviewed.jsonl" \
  evals/cases.jsonl "$work/reviewed.jsonl" --baseline-arm A 1 0 --candidate-arm E 1 0 --allow-subset
```

Selectors are variant, workers, zero-based repeat. Compare every predeclared
repeat. Use `--vary model` with separate model files, or `--vary workers` for
team sizes. Those modes hold variant and instruction revision fixed. By default
model and worker count must match. Always compare frozen case contents. Do not
combine unrelated releases or interpret unpaired trends as a controlled result.

- Only full outcome points with a complete trace, all applicable checks and no
  hard failure count as a strict success. Cost per success includes every attempt
  in that arm, including failed and blocked ones. It is null with missing cost
  or zero successes. Token efficiency uses the same rule. Inspect coverage.
- Context totals and means include measured rows only. Cache rate is weighted
  by paired input volume. A repeated read matches action, target and revision.
  Team time is the sum across roles and can exceed wall time.
- Retrieval compares unique ranked note IDs in `observations.retrieved` with
  `expected_note_ids` and optional `stale_note_ids`. Positive queries use
  precision with denominator K, recall, reciprocal rank truncated at K and
  binary nDCG. Negative queries measure abstention. Unobserved rankings are
  excluded. Read stale and irrelevant counts separately. A stale item also
  counts as irrelevant. Outcome groups are descriptive.
- Routing compares successful loads against `expected_skills` or the case skill.
  Use an empty list for a no-skill case. Repeats, extra skills, misses, confusion
  pairs, downstream outcomes and whole-attempt costs are separate. Costs of
  overlapping skill groups must never be added together.

## Failure evidence and human review

`python3 "$bench" failures /path/to/approved.jsonl` reads a local, reviewed
export. It never changes a note, a skill or a policy. Use opaque identifiers
and sanitized references. Example shape only, excluded from evidence counts.

```json
{"id":"example-01","category":"retrieval","context":"mock","root_cause":"stale note","consequence":"wrong source","prevention":"check revision","evidence":"example-run-01","session":"example-session","source":"template","approved":false}
```

Only approved observed or user-reported entries count. Use one evidence ID per
distinct observation. Conflicting record IDs fail validation. Exact normalized
category, cause and context define a group. A recurring group must span at least
two sessions. Ten distinct observations and a recurring group flag a candidate
for human review. This is a screening rule, not permission or proof of improvement.
Check coverage, contrary examples and semantic duplicates manually. Propose
one falsifiable change and a holdout test before any separately authorized edit.
