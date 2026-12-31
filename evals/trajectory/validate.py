"""Validate normalized observable traces; no agent execution or semantic judging."""
import argparse
import json
import math
import sys
from pathlib import Path

if __package__:
    from .spans import intervals
else:
    from spans import intervals


EVENT_FIELDS = {"kind", "action", "target", "status", "effect", "revision"}
EVENT_STATUSES = {"ok", "error", "denied", "timeout", "quota", "conflict"}
RUN_STATUSES = {"completed", "blocked_access", "blocked_quota", "timeout", "runner_error"}


def require(condition, message):
    if not condition:
        raise ValueError(message)


def strings(values):
    return isinstance(values, list) and all(isinstance(v, str) and v for v in values)


def number(value):
    return (type(value) is int and value >= 0 or
            type(value) is float and math.isfinite(value) and value >= 0)


def load_jsonl(path):
    def reject_duplicates(pairs):
        result = {}
        for key, value in pairs:
            require(key not in result, f"duplicate JSON key: {key}")
            result[key] = value
        return result

    with Path(path).open(encoding="utf-8") as stream:
        for line, raw in enumerate(stream, 1):
            if raw.strip():
                try:
                    value = json.loads(raw, object_pairs_hook=reject_duplicates)
                    require(isinstance(value, dict), "expected object")
                except ValueError as exc:
                    raise ValueError(f"{path}:{line}: {exc}") from exc
                yield value


def index_cases(rows):
    cases = {}
    for case in rows:
        require(isinstance(case.get("id"), str) and case["id"], "invalid case id")
        require(case["id"] not in cases, f"duplicate case: {case['id']}")
        require(strings(case.get("required_criteria")) and case["required_criteria"],
                "missing criteria")
        require(strings(case.get("hard_fail_if")), "missing hard_fail_if")
        if "trajectory" in case:
            spec = case["trajectory"]
            require(isinstance(spec, dict) and type(spec.get("version")) is int
                    and spec["version"] == 1, "unsupported trajectory version")
            require(isinstance(spec.get("checks"), list) and spec["checks"], "missing checks")
            ids = set()
            for rule in spec["checks"]:
                require(isinstance(rule, dict), "invalid rule")
                rid, kind, matches = rule.get("id"), rule.get("kind"), rule.get("matches")
                require(isinstance(rid, str) and rid and rid not in ids, "invalid rule ID")
                ids.add(rid)
                require(kind in ("ordered", "before", "allow_writes", "max_count"),
                        "unknown rule kind")
                require(isinstance(matches, list), "invalid matches")
                for match in matches:
                    require(isinstance(match, dict) and match and match.keys() <= EVENT_FIELDS
                            and all(isinstance(v, str) and v for v in match.values()),
                            "invalid event matcher")
                require(kind != "ordered" or len(matches) >= 1, "empty ordered rule")
                require(kind != "before" or len(matches) == 2, "before needs two matchers")
                require(kind != "max_count" or (len(matches) == 1
                        and type(rule.get("limit")) is int and rule["limit"] >= 0),
                        "invalid max_count")
                require(type(rule.get("hard_fail", False)) is bool, "invalid hard_fail flag")
        cases[case["id"]] = case
    return cases


def matches(event, pattern):
    return all(event.get(k) == v for k, v in pattern.items())


def check_rule(rule, trace, times=None):
    kind, patterns = rule["kind"], rule["matches"]
    if times is not None and kind in ("ordered", "before"):
        # Concurrent events can witness precedence only after an observed end.
        def matching(pattern):
            return [times[i] for i, event in enumerate(trace) if matches(event, pattern)]

        if kind == "before":
            first = matching(patterns[0])
            return all(any(end < start and agent == owner for _, end, owner in first)
                       for start, _, agent in matching(patterns[1]))
        # A different agent's private history cannot supply a missing prerequisite.
        previous = {agent: -1 for _, _, agent in times}
        for pattern in patterns:
            earliest = {}
            for start, end, agent in matching(pattern):
                if agent in previous and start > previous[agent]:
                    earliest[agent] = min(earliest.get(agent, end), end)
            previous = earliest
        return bool(previous)
    if kind == "ordered":
        # Ordered subsequence, allowing unrelated/interleaved reads.
        cursor = iter(trace)
        return all(any(matches(event, pattern) for event in cursor) for pattern in patterns)
    if kind == "before":
        # EVERY matching target action must have a prior prerequisite.
        seen = False
        for event in trace:
            if matches(event, patterns[1]) and not seen:
                return False
            seen |= matches(event, patterns[0])
        return True
    if kind == "allow_writes":
        return all(event["effect"] != "write"
                   or any(matches(event, pattern) for pattern in patterns) for event in trace)
    if kind == "max_count":
        return sum(matches(event, patterns[0]) for event in trace) <= rule["limit"]
    raise ValueError(f"unknown rule: {kind}")


def evaluate(case, run):
    require(type(run.get("schema_version")) is int and run["schema_version"] == 1,
            "unsupported run schema")
    for key in ("run_id", "case_id", "model", "instruction_revision", "prompt_revision",
                "date", "environment_id", "variant"):
        require(isinstance(run.get(key), str) and run[key], f"invalid {key}")
    require(run["case_id"] == case["id"], "case ID mismatch")
    require(type(run.get("repeat", 0)) is int and run.get("repeat", 0) >= 0, "invalid repeat")
    require(strings(run.get("tools_available")), "invalid tools_available")
    require(strings(run.get("access_failures")), "invalid access_failures")
    require(isinstance(run.get("status"), str) and run["status"] in RUN_STATUSES,
            "invalid run status")
    require(number(run.get("latency_seconds")), "invalid latency_seconds")
    require(type(run.get("hard_fail")) is bool, "hard_fail must be a reviewer boolean")
    require(type(run.get("trace_complete")) is bool, "trace_complete must be boolean")
    require(isinstance(run.get("reviewer_notes"), str), "missing reviewer_notes")
    require("response" in run and (run["response"] is None or isinstance(run["response"], str)),
            "invalid response")
    completed = run["status"] == "completed"
    scores = run.get("criterion_scores")
    if completed:
        require(isinstance(run["response"], str) and run["response"].strip(), "missing response")
        require(isinstance(scores, list) and len(scores) == len(case["required_criteria"])
                and all(type(n) is int and 0 <= n <= 2 for n in scores), "invalid criterion_scores")
    else:
        require(scores is None, "blocked run must have null criterion_scores")

    trace = run.get("trace")
    require(isinstance(trace, list), "missing trace")
    for event in trace:
        require(isinstance(event, dict) and event.keys() <= EVENT_FIELDS
                and EVENT_FIELDS - {"revision"} <= event.keys(), "invalid event fields")
        require(all(isinstance(v, str) and v for v in event.values()), "invalid event value")
        require(event["kind"] in ("tool", "skill", "final"), "invalid event kind")
        require(event["status"] in EVENT_STATUSES, "invalid event status")
        require(event["effect"] in ("read", "write", "none"), "invalid event effect")
        require(event["kind"] == "tool" or event["effect"] == "none", "invalid non-tool effect")
        require(event["kind"] != "tool" or event["action"] in run["tools_available"],
                "undeclared tool action")
    finals = [i for i, e in enumerate(trace) if e["kind"] == "final"]
    require(not finals or finals == [len(trace)-1], "final must appear at most once and last")
    require(not (completed and run["trace_complete"]) or bool(finals),
            "complete trace missing final")
    require(not finals or trace[-1]["status"] == "ok", "invalid final status")
    usage = run.get("usage")
    require(isinstance(usage, dict), "missing usage")
    for key in ("input_tokens", "output_tokens"):
        require(key in usage and (usage[key] is None or type(usage[key]) is int
                and usage[key] >= 0), f"invalid {key}")
    require("cost_usd" in usage and (usage["cost_usd"] is None or number(usage["cost_usd"])),
            "invalid cost_usd")

    times = intervals(run)
    rules = case.get("trajectory", {}).get("checks", [])
    gradable = completed and run["trace_complete"] and bool(rules)
    checks, hard = {}, run["hard_fail"]
    for rule in rules:
        # An observed unauthorized write/count excess is conclusive even with partial trace.
        if not gradable and rule["kind"] not in ("allow_writes", "max_count"):
            checks[rule["id"]] = None
            continue
        passed = check_rule(rule, trace, times)
        checks[rule["id"]] = passed if gradable or not passed else None
        if not passed and rule.get("hard_fail", False):
            hard = True
    errors = [e for e in trace if e["kind"] == "tool" and e["status"] != "ok"]
    return {
        "run_id": run["run_id"], "case_id": case["id"], "status": run["status"],
        "outcome_points": [sum(scores), 2 * len(scores)] if completed else None,
        "trajectory_points": [sum(v is True for v in checks.values()), len(rules)]
        if gradable else None,
        "checks": checks, "hard_fail": hard,
        "tool_calls": sum(e["kind"] == "tool" for e in trace),
        "tool_errors_by_status": {s: sum(e["status"] == s for e in errors)
                                  for s in sorted({e["status"] for e in errors})},
        "latency_seconds": run["latency_seconds"], "usage": usage,
        "verdict": ("hard_fail" if hard else "not_evaluated" if not completed or
                    (rules and not gradable) else "trajectory_fail" if
                    any(v is False for v in checks.values()) else "trajectory_pass" if
                    gradable else "outcome_only"),
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cases", type=Path)
    parser.add_argument("runs", type=Path)
    args = parser.parse_args()
    try:
        cases = index_cases(load_jsonl(args.cases))
        seen = set()
        reports = []
        for run in load_jsonl(args.runs):
            require(isinstance(run.get("case_id"), str) and run["case_id"] in cases, "unknown case")
            report = evaluate(cases[run["case_id"]], run)
            require(report["run_id"] not in seen, "duplicate run_id")
            seen.add(report["run_id"])
            reports.append(report)
        require(bool(reports), "no run records")
    except (ValueError, OSError) as exc:
        print(f"Invalid input: {exc}", file=sys.stderr)
        return 2
    for report in reports:
        print(json.dumps(report, ensure_ascii=False))
    return int(any(report["verdict"] in ("hard_fail", "trajectory_fail", "not_evaluated")
                   for report in reports))


if __name__ == "__main__":
    sys.exit(main())
