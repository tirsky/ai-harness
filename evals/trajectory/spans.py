"""Optional wall-clock intervals relative to the run start, in seconds."""
from math import isfinite


WORKERS = (1, 2, 4, 8, 16)


def intervals(run):
    """Return a trace-aligned list, or None for an original sequential v1 run."""
    workers = run.get("workers", 1)
    if type(workers) is not int or workers not in WORKERS:
        raise ValueError("invalid worker count")
    if workers == 1 and "spans" not in run:
        return None
    spans = run.get("spans")
    if not isinstance(spans, list):
        raise ValueError("missing spans")
    result = [None] * len(run["trace"])
    ids = set()
    for span in spans:
        if not isinstance(span, dict) or set(span) != {
            "id", "parent", "agent", "event", "start", "end"
        }:
            raise ValueError("invalid span fields")
        start, end = span["start"], span["end"]
        if not all(type(x) in (int, float) and isfinite(x) for x in (start, end)) or not (
            0 <= start <= end <= run["latency_seconds"]
        ):
            raise ValueError("span outside run")
        key = span["id"]
        if not isinstance(key, str) or not key or key in ids:
            raise ValueError("invalid span ID")
        ids.add(key)
        i = span["event"]
        if type(i) is not int or not 0 <= i < len(result) or result[i] is not None:
            raise ValueError("invalid event index")
        agent = span["agent"]
        if type(agent) is not int or not 0 <= agent < workers:
            raise ValueError("invalid agent")
        if key == run["run_id"] or span["parent"] != run["run_id"]:
            raise ValueError("wrong span root")
        result[i] = (start, end, agent)
    if None in result:
        raise ValueError("missing event span")
    if result and run["trace"][-1]["kind"] == "final" and any(
        end > result[-1][0] for _, end, _ in result[:-1]
    ):
        raise ValueError("final precedes a tool result")
    return result
