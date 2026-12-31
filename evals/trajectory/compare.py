"""Compare two reviewed v1 runs against their own frozen case files, offline."""
import argparse
import json
import sys
from collections import Counter
from pathlib import Path

if __package__:
    from .insights import successful
    from .validate import evaluate, index_cases, load_jsonl, require
else:
    from insights import successful
    from validate import evaluate, index_cases, load_jsonl, require


def load_arm(case_path, run_path, select=None):
    cases = index_cases(load_jsonl(case_path))
    rows = {}
    seen = set()
    arms = set()
    for run in load_jsonl(run_path):
        key = run.get("case_id")
        require(isinstance(key, str) and key in cases, "unknown case")
        result = evaluate(cases[key], run)
        require(run["run_id"] not in seen, "duplicate run ID")
        seen.add(run["run_id"])
        if select and (run["variant"], run.get("workers", 1), run.get("repeat", 0)) != (
            select[0], int(select[1]), int(select[2])
        ):
            continue
        require(key not in rows, "expected one run per case in the selected arm")
        arms.add((run["variant"], run["instruction_revision"], run["model"], run.get("workers", 1),
                  run.get("repeat", 0)))
        for field in ("input", "skill"):
            require(isinstance(cases[key].get(field), str) and cases[key][field].strip(),
                    f"missing case {field}")
        rows[key] = (cases[key], run, result)
    require(len(arms) == 1, "each arm needs one variant, instruction revision, model, worker count and repeat")
    return cases, rows


def exclusion(left, right, dimension=None):
    if not left or not right:
        return "missing_baseline" if not left else "missing_candidate"
    a, b = left[1], right[1]
    if left[0] != right[0]:
        return "changed_case"
    if dimension:
        for field in ("instruction_revision", "variant"):
            if a[field] != b[field]:
                return "different_" + field
    if a.get("repeat", 0) != b.get("repeat", 0):
        return "different_repeat"
    if dimension != "workers" and a.get("workers", 1) != b.get("workers", 1):
        return "different_workers"
    for field in ("model", "prompt_revision", "environment_id"):
        if field == dimension:
            continue
        if a[field] != b[field]:
            return "different_" + field
    if set(a["tools_available"]) != set(b["tools_available"]):
        return "different_tools"
    if a["status"] != "completed" or b["status"] != "completed":
        return "incomplete_run"
    if "trajectory" in left[0] and not (a["trace_complete"] and b["trace_complete"]):
        return "incomplete_trace"
    return None


def compare(baseline, candidate, dimension=None):
    cases_a, a = baseline
    cases_b, b = candidate
    common = []
    excluded = {}
    regressions = {}
    gains = []
    for key in sorted(a.keys() | b.keys()):
        reason = exclusion(a.get(key), b.get(key), dimension)
        if reason:
            excluded[key] = reason
            continue
        x, y = a[key][2], b[key][2]
        common.append((x, y))
        lost_checks = [name for name, passed in x["checks"].items()
                       if passed and not y["checks"][name]]
        delta = y["outcome_points"][0] - x["outcome_points"][0]
        lost_success = successful(a[key][1], x) and not successful(b[key][1], y)
        if delta < 0 or lost_checks or lost_success or (y["hard_fail"] and not x["hard_fail"]):
            regressions[key] = {"outcome_delta": delta, "lost_checks": lost_checks,
                                "lost_success": lost_success,
                                "new_hard_fail": y["hard_fail"] and not x["hard_fail"]}
        if delta > 0:
            gains.append(key)

    def arm(rows, side):
        costs = [r[1]["usage"]["cost_usd"] for r in rows.values()]
        wins = sum(successful(run, result) for _, run, result in rows.values())
        return {
            "attempts": len(rows), "successes": wins,
            "all_attempt_usd_per_success": sum(costs) / wins if wins and None not in costs else None,
            "latency_seconds": sum(pair[side]["latency_seconds"] for pair in common)
            if common else None,
            "tool_calls": sum(pair[side]["tool_calls"] for pair in common) if common else None,
            "statuses": dict(Counter(row[1]["status"] for row in rows.values())),
            "hard_failures": sorted(k for k, row in rows.items() if row[2]["hard_fail"]),
            "outcome_points": [sum(pair[side]["outcome_points"][j] for pair in common)
                               for j in (0, 1)] if common else None,
            "failed_checks": sum(v is False for pair in common
                                 for v in pair[side]["checks"].values()),
        }

    def totals(field):
        pairs = [(x["usage"].get(field), y["usage"].get(field)) for x, y in common]
        measured = [(x, y) for x, y in pairs if x is not None and y is not None]
        return {"pairs": len(measured),
                "baseline": sum(x for x, _ in measured) if measured else None,
                "candidate": sum(y for _, y in measured) if measured else None}

    return {
        "matched": len(common), "excluded": excluded,
        "not_run_in_either": sorted((cases_a.keys() | cases_b.keys()) - a.keys() - b.keys()),
        "baseline": arm(a, 0), "candidate": arm(b, 1),
        "outcome_gains": gains, "regressions": regressions,
        "paired_usage": {k: totals(k) for k in ("input_tokens", "output_tokens", "cost_usd")},
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--allow-subset", action="store_true",
                        help="allow cases omitted by both runs")
    parser.add_argument("--vary", choices=("model", "workers"),
                        help="vary this dimension while fixing instructions and variant")
    for side in ("baseline", "candidate"):
        parser.add_argument(f"--{side}-arm", nargs=3, metavar=("VARIANT", "WORKERS", "REPEAT"))
    for name in ("baseline_cases", "baseline_runs", "candidate_cases", "candidate_runs"):
        parser.add_argument(name, type=Path)
    args = parser.parse_args()
    try:
        report = compare(load_arm(args.baseline_cases, args.baseline_runs, args.baseline_arm),
                         load_arm(args.candidate_cases, args.candidate_runs, args.candidate_arm),
                         args.vary)
        print(json.dumps(report, sort_keys=True, indent=2, allow_nan=False))
    except (OSError, ValueError, OverflowError) as exc:
        print(f"Invalid comparison: {exc}", file=sys.stderr)
        return 2
    return int(bool(report["regressions"] or report["candidate"]["hard_failures"]
                    or report["excluded"] or not report["matched"]
                    or (report["not_run_in_either"] and not args.allow_subset)))


if __name__ == "__main__":
    sys.exit(main())
