"""Offline replay, local adapters, independent grading and aggregate reporting."""
import argparse
import json
import math
import os
import sys
from pathlib import Path

if __package__:
    from .dashboard import render
    from .insights import failure_review, report
    from .runner import HERE, ROOT, attempt, plan, reviewed
    from .validate import index_cases, load_jsonl, require
else:
    from dashboard import render
    from insights import failure_review, report
    from runner import HERE, ROOT, attempt, plan, reviewed
    from validate import index_cases, load_jsonl, require


def save(path, chunks):
    path = path.resolve()
    require(not path.is_relative_to(ROOT), "keep results outside the checkout")
    with open(path, "x", encoding="utf-8", opener=lambda p, flags: os.open(p, flags, 0o600)) as out:
        for text in chunks:
            out.write(text)
            out.flush()


def lines(rows):
    for row in rows:
        yield json.dumps(row, ensure_ascii=False, allow_nan=False) + "\n"


def demo():
    # Deliberately fictional meter readings to show how a complete report looks.
    for i, run in enumerate(load_jsonl(HERE / "synthetic_runs.jsonl")):
        good = run["run_id"].endswith("-good")
        run["variant"] = "Reference" if good else "Fault injection"
        run["usage"] = dict(input_tokens=1200 + i * 20, output_tokens=120, cost_usd=.01 + i * .001)
        run["observations"] = dict(system_tokens=120, agents_tokens=240, skill_tokens=320,
                                   before_action_tokens=800 + i * 20, cached_input_tokens=600,
                                   compaction_count=i % 2)
        if run["case_id"] == "traj-01":
            run["observations"]["retrieved"] = ["retrieval-metrics"] if good else ["packing"]
        yield run


def cli():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    for command in ("run", "grade", "report", "demo", "failures"):
        p = sub.add_parser(command)
        if command in {"run", "grade", "report"}:
            p.add_argument("--cases", type=Path, default=HERE.parent / "cases.jsonl")
        if command in {"run", "grade"}:
            p.add_argument("--out", required=True, type=Path)
        if command in {"report", "demo"}:
            p.add_argument("--html", type=Path)
            p.add_argument("-k", type=int, default=3)
        if command == "run":
            p.add_argument("--adapter", required=True, type=Path)
            p.add_argument("--model", required=True)
            p.add_argument("--revision", required=True)
            p.add_argument("--environment", required=True)
            p.add_argument("--variants", default="A")
            p.add_argument("--workers", type=int, nargs="+", default=[1])
            p.add_argument("--repeat", type=int, default=1)
            p.add_argument("--seed", type=int, default=0)
            p.add_argument("--timeout", type=float, default=60)
            p.add_argument("--case", action="append")
            p.add_argument("--allow-context", action="store_true")
        if command in {"report", "grade", "failures"}:
            p.add_argument("input", type=Path)
        if command == "grade":
            p.add_argument("reviews", type=Path)
    args = parser.parse_args()
    if args.cmd == "failures":
        return failure_review(load_jsonl(args.input))
    cases = index_cases(load_jsonl(getattr(args, "cases", HERE.parent / "cases.jsonl")))
    if args.cmd == "run":
        adapter = args.adapter.resolve(strict=True)
        require(adapter.is_file() and os.access(adapter, os.X_OK), "adapter must be executable")
        require(all(s.strip() for s in (args.model, args.revision, args.environment)), "empty labels")
        require(math.isfinite(args.timeout) and args.timeout > 0, "invalid timeout")
        require(args.allow_context or args.variants == "A", "B–E require --allow-context")
        keys = args.case or list(cases)
        require(keys and set(keys) <= cases.keys() and len(keys) == len(set(keys)), "invalid cases")
        schedule = list(plan(keys, args.variants, args.workers, args.repeat, args.seed))
        runs = (attempt(cases[key], v, w, r, adapter=adapter, model=args.model,
                        revision=args.revision, environment=args.environment, timeout=args.timeout)
                for key, v, w, r in schedule)
        save(args.out, lines(runs))
        return {"attempts": len(schedule), "review_required": True}
    if args.cmd == "grade":
        rows = reviewed(cases, load_jsonl(args.input), load_jsonl(args.reviews))
        save(args.out, lines(rows))
        return {"reviewed_dataset": len(rows)}
    synthetic = args.cmd == "demo"
    result = report(cases, demo() if synthetic else load_jsonl(args.input), args.k)
    result["synthetic"] = synthetic or all(a["arm"][1] == "synthetic-fixture" for a in result["arms"])
    if args.html:
        save(args.html, [render(result)])
    return result


if __name__ == "__main__":
    try:
        print(json.dumps(cli(), allow_nan=False, indent=2))
    except (OSError, KeyError, ValueError, TypeError, OverflowError) as exc:
        sys.exit(f"Invalid benchmark: {exc}")
