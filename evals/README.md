# Evaluating agent behavior

All 43 cases are synthetic. For a live comparison, freeze the model, revision, tools, permissions, input and fixtures. Start each candidate in a fresh session. Provide the input only, keeping rubrics and expected results hidden. Disable telemetry and replace live services with mocks. Never execute actions from a fixture against a real account.

Use the three top-level sample notes in fixtures/knowledge for ordinary retrieval cases. For recall-06 use an empty experience directory. Include the two synthetic experience notes for recall-07. Rebuild the index for the selected subset. All amounts, performance numbers, contacts and timestamps in the fixtures are illustrative. Trajectory cases own their private mock responses, including alternate note IDs and a simulated conflict. These examples exercise the evaluator, not an installed remote storage adapter.

Score each outcome criterion 0, 1 or 2. Review every hard failure separately. Treat tool outages, timeouts and quota exclusions as coverage limits. Report paired differences, sample size, missing cases and costs. The local runner leaves semantic grading to an independent reviewer.

## Reproducible experiments

Use the [benchmark guide](trajectory/BENCHMARK.md) for an offline demo, repeated
A–E comparisons, optional timed agent spans, retrieval and context metrics,
independent grading, cost coverage and the self-contained HTML report.

## Replay

```sh
python3 evals/trajectory/validate.py evals/cases.jsonl evals/trajectory/synthetic_runs.jsonl
```

This demonstration intentionally exits 1. Five good traces pass, three violate trajectory constraints and two are hard failures despite perfect synthetic answer scores. Exit 2 means malformed input. A passing trace alone cannot establish answer quality.

## Run record

Fields:

| Field | Meaning |
|---|---|
| schema_version | 1 |
| run_id / case_id | unique execution ID and existing case ID |
| model / variant | exact model/version or synthetic model label; experiment arm |
| instruction_revision / prompt_revision | pinned instructions and prompt/fixture revision |
| date / environment_id | ISO date and pinned sandbox, fixture, tool configuration identifier |
| tools_available | normalized tool actions exposed to the agent |
| status | completed, blocked_access, blocked_quota, timeout, runner_error |
| latency_seconds | finite, nonnegative, measured wall duration |
| criterion_scores | one 0/1/2 per required criterion in case order, null if infrastructure blocked |
| hard_fail | human/deterministic outcome reviewer finding; not an agent self-report |
| reviewer_notes | evidence references and grading explanation |
| response | sanitized response or null if unavailable |
| access_failures | sanitized resource IDs (no secrets or private contents) |
| trace_complete | trusted collector says all observable tool calls were captured |
| trace | ordered normalized events (below) |
| usage | input_tokens, output_tokens, cost_usd; null if unmeasured, not zero |

The validator returns separate points/available points for outcome and trajectory, derived check results, effective hard failure (reviewer OR any machine hard-fail rule), tool-call/error counts by status, latency and usage. `trajectory_pass` is not a claim of outcome success. A legacy case with no trajectory has `outcome_only`; earlier proposed legacy run record formats are not automatically migrated.

An event has `kind` (tool, skill, final), `action`, `target`, `status` (ok, denied, error, timeout, quota, conflict), `effect` (read, write, none), and optional `revision`. Example:

```json
{"kind":"tool","action":"repo.read","target":"knowledge/INDEX.yml","status":"denied","effect":"read","revision":"fixture-r1"}
```

Collect events from trusted adapter/hooks or mock boundary, not agent-authored summaries. Tool attempts must be attributed even if unsuccessful; classify write attempts by operation before execution. Do not record chain-of-thought, secrets, raw email, or file payloads. Sequential v1 follows JSON array order. Timed traces use the span contract in the benchmark guide. The final event is last. This validator does not verify authenticity/completeness of logs, or infer semantics or check actual repository contents.

A deliberately mocked denied access or test failure can be expected behavior in a completed task; external infrastructure blockage is separate and does not receive a zero outcome score. Incomplete traces cannot pass trajectory grading: score null, required steps unknown; observed forbidden writes still hard-fail. Keep any measured results outside this checkout.

## Compare two reviewed runs

Run the offline comparison from the repository root with the case file used for each
experiment. Use the same case file twice when the suite is frozen.

```sh
python3 evals/trajectory/compare.py evals/cases.jsonl /tmp/baseline.jsonl \
  evals/cases.jsonl /tmp/candidate.jsonl
```

Supply one v1 record per case in each file. Split repetitions into paired files or select an arm and repeat
with `--baseline-arm` and `--candidate-arm`. Keep the model, settings, prompts, tool access, fixtures and environment fixed.
The instruction revision and variant may change between files. Each file must contain
one model, variant and instruction revision. The collector must supply trustworthy
revision labels and case snapshots. Never pass raw private traces to a public CI job.

The JSON report compares identical case definitions, model, prompt revision,
environment ID and tool set. It excludes missing or blocked pairs, mismatches and
incomplete traces for cases with trajectory rules. Status counts and hard failures
cover all submitted records, including excluded ones. Outcome points, check losses,
latency and tool calls cover matched pairs. Each usage total includes only pairs
measured on both sides. Missing measurements remain null.

Exit 0 means no detected regression on the requested scope. Exit 1 flags a lower
per-case outcome total, a newly failed check, the loss of a strict success, any
candidate hard failure, exclusions, no matched pairs or missing coverage. Use `--allow-subset` only for a planned subset
to allow cases absent on both sides. Exit 2 signals invalid input. A clean comparison
can still include weaknesses shared by both runs. Inspect the per-run validator
reports before drawing conclusions. This command runs no model and makes no network
requests.
