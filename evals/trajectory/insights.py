"""Offline reports over reviewed attempts. No model calls or knowledge writes."""
from collections import Counter, defaultdict
from math import log2
from statistics import mean, median

if __package__:
    from .validate import evaluate, number, require, strings
else:
    from validate import evaluate, number, require, strings


CONTEXT = ("system_tokens", "agents_tokens", "skill_tokens", "knowledge_tokens",
           "experience_tokens", "before_action_tokens", "compaction_count", "cached_input_tokens")
USAGE = ("input_tokens", "output_tokens", "cost_usd")


def retrieval(expected, ranked, stale, k):
    require(type(k) is int and k > 0, "K must be positive")
    for ids in (expected, ranked, stale):
        require(strings(ids) and len(set(ids)) == len(ids), "invalid or duplicate note IDs")
    relevant, outdated = set(expected), set(stale)
    require(not relevant & outdated, "stale note marked relevant")
    top = ranked[:k]
    ranks = [i for i, note in enumerate(top, 1) if note in relevant]
    ideal = sum(1 / log2(i + 2) for i in range(min(len(expected), k)))
    return {
        "recall": len(ranks) / len(expected) if expected else None,
        "precision": len(ranks) / k if expected else None,
        "reciprocal_rank": (1 / ranks[0] if ranks else 0) if expected else None,
        "ndcg": sum(1 / log2(i + 1) for i in ranks) / ideal if ideal else None,
        "abstained": int(not top) if not expected else None,
        "irrelevant": len(top) - len(ranks), "returned": len(top),
        "stale": len(outdated.intersection(top)),
    }


def total(values):
    values = list(values)
    return sum(values) if values and None not in values else None


def ratio(a, b):
    return a / b if b and a is not None else None


def profile(run):
    data = run.get("observations", {})
    require(isinstance(data, dict) and data.keys() <= set(CONTEXT) | {"retrieved"},
            "invalid observations")
    for field in CONTEXT:
        value = data.get(field)
        require(value is None or (type(value) is int and value >= 0), "invalid context counter")
    cached, inputs = data.get("cached_input_tokens"), run["usage"]["input_tokens"]
    require(cached is None or (inputs is not None and cached <= inputs), "invalid cached tokens")
    reads = Counter((e["action"], e["target"], e.get("revision")) for e in run["trace"]
                    if e["effect"] == "read" and e["status"] == "ok")
    roles = run.get("agent_seconds")
    require(roles is None or (isinstance(roles, list) and len(roles) == run.get("workers", 1)
            and all(number(v) and v <= run["latency_seconds"] for v in roles)), "invalid agent times")
    return {"agent_seconds": sum(roles) if roles else None,
            "coordinator_seconds": roles[0] if roles else None,
            **{key: data.get(key) for key in CONTEXT}, "repeat_reads": reads.total() - len(reads),
            "conflicts": sum(e["status"] == "conflict" for e in run["trace"])}


def successful(run, result):
    points = result["outcome_points"]
    return bool(points and points[0] == points[1] and run["trace_complete"]
                and result["verdict"] in ("trajectory_pass", "outcome_only"))


def summarize(rows, k):
    statuses, verdicts, confusion, failures = Counter(), Counter(), Counter(), Counter()
    routes, outcomes, hits = Counter(), defaultdict(list), []
    prof, latencies, usage = [], [], []
    success = earned = possible = passed = checks = 0
    for case, run, result in rows:
        statuses[run["status"]] += 1
        verdicts[result["verdict"]] += 1
        latencies.append(run["latency_seconds"])
        usage.append(run["usage"])
        prof.append(profile(run))
        for name, ok in result["checks"].items():
            if ok is not None:
                checks += 1
                passed += int(ok)
                if not ok:
                    failures[name] += 1
        points = result["outcome_points"]
        if points:
            earned += points[0]
            possible += points[1]
        won = successful(run, result)
        success += won
        if run["status"] != "completed" or not run["trace_complete"]:
            continue

        expected = case.get("expected_skills", [case["skill"]])
        require(strings(expected), "invalid expected skills")
        loaded = [e["target"] for e in run["trace"] if e["kind"] == "skill"
                  and e["action"] == "skill.load" and e["status"] == "ok"]
        missed = set(expected) - set(loaded)
        extra = set(loaded) - set(expected)
        exact = not missed and not extra
        routes.update(measured=1, exact=int(exact), missed=len(missed), extra=len(extra),
                      repeated=len(loaded) - len(set(loaded)))
        if not exact:
            confusion[(", ".join(sorted(expected)) or "none",
                       ", ".join(sorted(set(loaded))) or "none")] += 1
        outcome = (won, run["usage"]["cost_usd"])
        outcomes["exact" if exact else "mismatch"].append(outcome)
        for skill in set(expected) | set(loaded):
            group = "loaded" if skill in loaded else "missed"
            outcomes[f"{skill}/{group}"].append(outcome)
        ranked = run.get("observations", {}).get("retrieved")
        if ranked is not None and "expected_note_ids" in case:
            hit = retrieval(case["expected_note_ids"], ranked, case.get("stale_note_ids", []), k)
            hits.append(hit)
            if hit["recall"] is not None:
                outcomes["hit" if hit["recall"] else "miss"].append((won, run["usage"]["cost_usd"]))

    def stats(values):
        measured = [v for v in values if v is not None]
        return {"n": len(measured), "sum": sum(measured) if measured else None,
                "mean": mean(measured) if measured else None}

    totals = {field: total(u[field] for u in usage) for field in USAGE}
    costs = stats(u["cost_usd"] for u in usage)
    tokens = total([totals["input_tokens"], totals["output_tokens"]])
    cached = [(p["cached_input_tokens"], u["input_tokens"]) for p, u in zip(prof, usage)
              if p["cached_input_tokens"] is not None]
    return {
        "attempts": len(rows), "successes": success, "statuses": dict(statuses),
        "verdicts": dict(verdicts), "outcome": [earned, possible], "trajectory": [passed, checks],
        "failures": dict(failures), "median_seconds": median(latencies),
        "total_seconds": sum(latencies), "usage": totals, "cost_coverage": costs,
        "usd_per_success": ratio(totals["cost_usd"], success),
        "tokens_per_success": ratio(tokens, success),
        "cache_hit_ratio": ratio(sum(a for a, _ in cached), sum(b for _, b in cached)),
        "context": {key: stats(p[key] for p in prof) for key in prof[0]},
        "routing": dict(routes), "confusion": [[a, b, n] for (a, b), n in confusion.most_common()],
        "retrieval": {key: stats(h[key] for h in hits) for key in hits[0]} if hits else {},
        "by_outcome": {key: {"attempts": len(group), "successes": sum(w for w, _ in group),
                             "cost_usd": total(c for _, c in group)} for key, group in outcomes.items()},
    }


def report(cases, runs, k=3):
    require(type(k) is int and k > 0, "invalid K")
    seen, groups = set(), defaultdict(list)
    days = defaultdict(lambda: defaultdict(list))
    for run in runs:
        case = cases.get(run["case_id"])
        require(case is not None, "unknown case")
        result = evaluate(case, run)
        require(run["run_id"] not in seen, "duplicate run ID")
        seen.add(run["run_id"])
        key = (run["instruction_revision"], run["model"], run["variant"], run.get("workers", 1),
               run["prompt_revision"], run["environment_id"])
        record = (case, run, result)
        groups[key].append(record)
        days[key][run["date"]].append(record)
    require(seen, "empty dataset")
    arms = []
    for key, rows in sorted(groups.items()):
        trend = []
        for date, samples in sorted(days[key].items()):
            day = summarize(samples, k)
            trend.append([date, day["successes"], day["attempts"]])
        arms.append({"arm": list(key), "trend": trend, **summarize(rows, k)})
    return {"k": k, "arms": arms}


def failure_review(entries):
    """Group approved evidence. Only opaque IDs and counts leave this function."""
    fields = {"id", "category", "context", "root_cause", "consequence", "prevention",
              "evidence", "session", "approved", "source"}
    seen, evidence, sessions, groups = {}, set(), set(), defaultdict(list)
    excluded = 0
    for row in entries:
        require(set(row) == fields and type(row["approved"]) is bool
                and all(isinstance(row[f], str) and row[f].strip() for f in fields - {"approved"}),
                "invalid failure record")
        uid = row["id"]
        require(uid not in seen or row == seen[uid], "conflicting evidence ID")
        seen[uid] = row
        if not row["approved"] or row["source"] not in ("observed", "user-reported"):
            excluded += 1
            continue
        if row["evidence"] in evidence:
            excluded += 1
            continue
        evidence.add(row["evidence"])
        sessions.add(row["session"])
        key = tuple(" ".join(row[k].casefold().split()) for k in ("category", "root_cause", "context"))
        groups[key].append(row)
    patterns = []
    for group in sorted(groups.values(), key=len, reverse=True):
        if len({r["session"] for r in group}) >= 2:
            patterns.append({"count": len(group), "ids": [r["id"] for r in group]})
    return {"distinct": len(evidence), "sessions": len(sessions), "excluded": excluded,
            "patterns": patterns, "review_candidate": len(evidence) >= 10 and bool(patterns),
            "action": "human_review_only"}
