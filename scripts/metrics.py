"""Opt-in counters. Never persist raw hook input, model text or working paths."""
import argparse
import base64
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import sys
import uuid
from contextlib import closing
from datetime import UTC, datetime, timedelta
from pathlib import Path

DATA = Path(os.environ.get("AI_HARNESS_HOME") or "~/.local/share/ai-harness").expanduser().resolve()
TASKS = ("checked", "failed", "blocked", "unverified")
ERRORS = ("none", "tool", "access", "quota", "timeout", "test", "other")
WEEK = timedelta(days=7)
USAGE_FIELDS = ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens")
TURN_DETAILS = (*USAGE_FIELDS, "compaction_count")
ROOT = Path(__file__).resolve().parents[1]
CLIENTS = ("codex", "claude", "antigravity")


def gh(path, *args, payload=None):
    return subprocess.run(["gh", "api", "--hostname", "github.com", path, *args],
                          input=payload, text=True, capture_output=True, timeout=2, check=True).stdout


def origin():
    result = subprocess.run(["git", "-C", str(ROOT), "remote", "get-url", "origin"],
                            text=True, capture_output=True)
    return result.stdout.strip()


def private_repo(repo):
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo or ""):
        raise ValueError("Expected OWNER/PRIVATE_REPO")
    source = origin().rstrip("/").removesuffix(".git").replace(":", "/").lower()
    if source.endswith("/" + repo.lower()) or repo.split("/")[1].lower() == "ai-harness":
        raise ValueError("Use a dedicated private data repository outside the source project")
    meta = json.loads(gh(f"repos/{repo}"))
    if (meta.get("private") is not True or meta.get("visibility", "private") != "private" or meta.get("full_name", "").lower() != repo.lower()
            or not meta.get("permissions", {}).get("push") or meta.get("archived")):
        raise ValueError("Select a writable private repository for counters")


def turn_id(event):
    key = json.dumps([event["session_id"], event["turn_id"]]).encode()
    return hashlib.sha256(key).hexdigest()[:32]


def counter(value):
    return value if type(value) is int and 0 <= value < 10**12 else None


def request_row(event):
    usage = event.get("token_usage")
    if not isinstance(usage, dict):
        usage = {}
    inputs, cached, outputs, reasoning = (counter(usage.get(k)) for k in USAGE_FIELDS)
    if inputs is None or (cached is not None and cached > inputs):
        cached = None
    if outputs is None or (reasoning is not None and reasoning > outputs):
        reasoning = None
    total = counter(usage.get("total_tokens"))
    if total is None and inputs is not None and outputs is not None:
        total = counter(inputs + outputs)
    return [event.get("status") == "failed", total, inputs, cached, outputs, reasoning]


def turn_counters(path, hook, event):
    if hook in ("PostModelRequest", "PostCompact"):
        # An empty row marks one completed compaction, never another request.
        row = request_row(event) if hook == "PostModelRequest" else []
        path.parent.mkdir(exist_ok=True, parents=True)
        with path.open("a") as out:
            out.write(json.dumps(row) + "\n")
        return
    if hook not in ("Stop", "Interrupt"):
        return
    rows = [json.loads(line) for line in path.read_text().splitlines()] if path.exists() else []
    if any(not isinstance(row, list) or len(row) not in (0, 2, 6) for row in rows):
        raise ValueError("Invalid pending counters")
    requests = [row for row in rows if row]

    def complete_sum(index):
        # A pending file can still contain two-column rows from before an upgrade.
        if requests and all(len(row) > index and counter(row[index]) is not None for row in requests):
            return counter(sum(row[index] for row in requests))
        return None

    return {
        "kind": "turn", "status": "interrupted" if hook == "Interrupt" else "stopped",
        "requests": len(requests) or None,
        "errors": sum(row[0] is True for row in requests) if requests else None,
        "tokens": complete_sum(1),
        **{field: complete_sum(i) for i, field in enumerate(USAGE_FIELDS, 2)},
        "compaction_count": rows.count([]) if rows and all(len(r) != 2 for r in requests) else None,
    }


def event_for(client, event):
    # Deliberately limit the event schema to a small fixed vocabulary.
    if event.get("agent_id"):
        return
    if client == "antigravity":
        if (event.get("hookEventName") != "Stop" or event.get("fullyIdle") is not True
                or not event.get("conversationId")
                or event.get("rootConversationId", event["conversationId"]) != event["conversationId"]):
            return
        reason = event.get("terminationReason") or ""
        status = {"ERROR": "error", "USER_CANCELED": "interrupted"}.get(reason, "stopped")
        if reason in {"MAX_TOKEN_BUDGET_EXCEEDED", "MAX_FORCED_INVOCATIONS", "MAX_INVOCATIONS"}:
            status = "limit"
        return {"kind": "antigravity_stop", "status": status}
    name = event.get("hook_event_name")
    if client == "codex":
        if not event.get("session_id") or not event.get("turn_id"):
            return
        cache = DATA / "pending" / turn_id(event)
        summary = turn_counters(cache, name, event)
        if summary is not None:
            cache.unlink(missing_ok=True)
        return summary
    if client == "claude" and name in ("Stop", "StopFailure", "Interrupt"):
        status = {"Stop": "stopped", "StopFailure": "error", "Interrupt": "interrupted"}[name]
        return {"kind": client, "status": status}


def revision():
    result = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True)
    return result.stdout.strip() if result.returncode == 0 else "unknown"


def normalize(event):
    # Read 0.1 records too, without inventing the unavailable task dimensions.
    if not isinstance(event, dict):
        raise ValueError("Invalid event")
    event = event.copy()
    if event.get("kind") == "task" and set(event) == {"at", "kind", "status"}:
        event.update(skill="unknown", revision="unknown", error="unknown")
    if event.get("kind") in ("codex", "antigravity"):
        event["kind"] = {"codex": "turn", "antigravity": "antigravity_stop"}[event["kind"]]
    at = event["at"]
    datetime.strptime(at, "%Y-%m-%dT%H:%M:%SZ")
    if not re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", at):
        raise ValueError("Invalid timestamp")
    if event["kind"] == "task":
        if set(event) != {"at", "kind", "revision", "skill", "status", "error"}:
            raise ValueError("Unexpected task fields")
        if event["status"] not in TASKS or event["error"] not in (*ERRORS, "unknown"):
            raise ValueError("Unknown task outcome")
        if not re.fullmatch("[0-9a-f]{40}|unknown", event["revision"]):
            raise ValueError("Invalid revision")
        if not re.fullmatch("[a-z0-9-]{1,48}", event["skill"]):
            raise ValueError("Invalid skill")
    elif event["kind"] == "claude":
        if set(event) != {"at", "kind", "status"} or event["status"] not in ("stopped", "interrupted", "error"):
            raise ValueError("Invalid Claude stop")
    elif event["kind"] == "antigravity_stop":
        if set(event) != {"at", "kind", "status"} or event["status"] not in {
            "stopped", "interrupted", "error", "limit"
        }:
            raise ValueError("Invalid Antigravity stop")
    elif event["kind"] == "turn":
        base = {"at", "kind", "status", "requests", "errors", "tokens"}
        if set(event) not in (base, base.union(TURN_DETAILS)):
            raise ValueError("Unexpected turn fields")
        if event["status"] not in {"stopped", "interrupted"}:
            raise ValueError("Invalid turn status")
        for field in ("requests", "errors", "tokens", *TURN_DETAILS):
            v = event.get(field)
            if v is not None and (type(v) is not int or not 0 <= v < 10**12):
                raise ValueError("Invalid counter")
        for subset, total in (("cached_input_tokens", "input_tokens"),
                              ("reasoning_output_tokens", "output_tokens")):
            if event.get(subset) is not None and (event[total] is None or event[subset] > event[total]):
                raise ValueError("Invalid token breakdown")
    else:
        raise ValueError("Unknown event")
    return event


def stamp(dt):
    return dt.strftime("%Y-%m-%dT%H:%M:%SZ")


def upload(repo, path):
    private_repo(repo)
    row = normalize(json.loads(path.read_text()))
    if row["kind"] == "task" and row["skill"] != "none":
        if not (ROOT / "skills" / ("aih-" + row["skill"]) / "SKILL.md").is_file():
            raise ValueError("Unknown skill")
    author = {"name": "AI Harness", "email": "ai-harness@users.noreply.github.com"}
    payload = {"message": "Record agent counters", "branch": "metrics",
               "author": author, "committer": author,
               "content": base64.b64encode(json.dumps(row).encode()).decode()}
    target = f"repos/{repo}/contents/events/{path.name}"
    try:
        gh(target, "--method", "PUT", "--input", "-", payload=json.dumps(payload))
    except subprocess.CalledProcessError:
        # A previous upload may have succeeded before the client timed out.
        saved = json.loads(gh(target + "?ref=metrics"))
        if json.loads(base64.b64decode(saved["content"])) != row:
            raise


def emit(row, state, uid=None):
    if not row or state.get("metrics") not in ("local", "github"):
        return
    row = normalize(dict(row, at=stamp(datetime.now(UTC))))
    if row["kind"] == "task" and row["error"] == "unknown":
        row.update(revision=revision(), skill="none", error="none")
    folder = DATA / "events"
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / ((uid or uuid.uuid4().hex) + ".json")
    try:
        with path.open("x") as out:
            out.write(json.dumps(row) + "\n")
    except FileExistsError:
        return
    if state["metrics"] == "github":
        queue = DATA / "outbox"
        queue.mkdir(exist_ok=True)
        marker = queue / path.name
        marker.write_text(state["repo"])
        upload(state["repo"], path)
        marker.unlink(missing_ok=True)


def flush(state):
    if state["metrics"] != "github":
        raise ValueError("GitHub mirror disabled")
    for marker in sorted((DATA / "outbox").glob("*.json")):
        if marker.read_text() == state["repo"] and re.fullmatch(r"[a-f0-9]{32}\.json", marker.name):
            upload(state["repo"], DATA / "events" / marker.name)
            marker.unlink(missing_ok=True)


def github(repo, resource, query):
    result = subprocess.run(
        ["gh", "api", "--paginate", "--hostname", "github.com", f"repos/{repo}/{resource}", "--jq", query],
        check=True, capture_output=True, text=True,
    )
    return [json.loads(line) for line in result.stdout.splitlines()]


def collect(repo, since, workflow="ci.yml"):
    commits = github(repo, f"commits?sha=main&per_page=100&since={since}",
                     '.[] | [.sha, .commit.committer.date]')
    runs = github(repo, f"actions/workflows/{workflow}/runs?per_page=100&created=%3E%3D{since}",
                  '.workflow_runs[] | [.id, .created_at, .conclusion, .run_attempt]')
    pulls = github(repo, "pulls?state=closed&base=main&per_page=100",
                   '.[] | [.number, .closed_at, (if .merged_at then "merged" else "closed" end)]')
    for sha, at in commits:
        yield ["commit", sha, at, "main", 1]
    for key, at, status, attempt in runs:
        yield ["ci", key, at, status or "pending", attempt]
    for key, at, status in pulls:
        if at >= since:
            yield ["pr", key, at, status, 1]


def archive(root, rows):
    # One file per UTC day. Re-fetch overlapping days to pick up reruns.
    days = {}
    for row in rows:
        day = row[2][:10]
        if datetime.fromisoformat(day).date().isoformat() != day:
            raise ValueError("Invalid GitHub timestamp")
        path = root / "github" / (day + ".jsonl")
        if path not in days:
            old = path.read_text().splitlines() if path.exists() else []
            days[path] = {tuple(r[:2]): r for r in map(json.loads, old)}
        days[path][tuple(row[:2])] = row
    for path, records in days.items():
        path.parent.mkdir(exist_ok=True)
        path.write_text("".join(json.dumps(v) + "\n" for _, v in sorted(records.items())))


def report(root, now, repo=None, events=None):
    with closing(sqlite3.connect(":memory:")) as db:
        return summarize(db, root, now.astimezone(UTC), repo, events or root / "events")


def summarize(db, root, now, repo, events):
    # Sunday 18:00 Asia/Tokyo = 09:00 UTC.
    start = now.replace(hour=9, minute=0, second=0, microsecond=0)
    start -= timedelta(days=(now.weekday() + 1) % 7)
    if start > now:
        start -= WEEK
    columns = ("at", "kind", "status", "detail", "skill", "rev", "calls", "errors", "tokens", *TURN_DETAILS)
    db.execute(f"CREATE TABLE events ({', '.join(columns)})")
    for path in sorted((root / "github").glob("*.jsonl")):
        if path.stem < stamp(start - WEEK)[:10]:
            continue
        for line in path.read_text().splitlines():
            kind, _, at, status, attempts = json.loads(line)
            db.execute("INSERT INTO events (at, kind, status, detail) VALUES (?,?,?,?)",
                       (at, kind, status, "rerun" if attempts > 1 else None))
    fields = ("at", "kind", "status", "error", "skill", "revision", "requests", "errors", "tokens", *TURN_DETAILS)
    insert = "INSERT INTO events VALUES (" + ",".join("?" for _ in fields) + ")"
    invalid = 0
    for path in events.glob("*.json"):
        try:
            data = normalize(json.loads(path.read_text()))
        except (ValueError, TypeError, KeyError):
            invalid += 1
            continue
        db.execute(insert, tuple(data.get(field) for field in fields))

    def window(begin, end):
        bounds = stamp(begin), stamp(end)
        where = " FROM events WHERE at >= ? AND at < ? "
        def counts(column, kind):
            return dict(db.execute(f"SELECT {column}, count(*)" + where +
                                   f"AND kind = ? GROUP BY {column}", (*bounds, kind)))

        calls, errors, measured, tokens = db.execute(
            "SELECT sum(calls),sum(errors),count(tokens),sum(tokens)" + where +
            "AND kind='turn'", bounds).fetchone()
        details = {}
        for field in TURN_DETAILS:
            total, covered = db.execute(
                f"SELECT sum({field}),count({field})" + where + "AND kind='turn'", bounds
            ).fetchone()
            details[field] = total
            details[f"turns_with_{field}"] = covered
        # Use the same turns for both sides of the ratio, weighted by input volume.
        paired_input = db.execute(
            "SELECT sum(input_tokens)" + where +
            "AND kind='turn' AND cached_input_tokens IS NOT NULL", bounds
        ).fetchone()[0]
        cached = details["cached_input_tokens"]
        details["cache_measured_input_tokens"] = paired_input
        details["uncached_input_tokens"] = paired_input - cached if paired_input is not None else None
        details["cache_hit_ratio"] = cached / paired_input if paired_input else None
        return {
            "from": bounds[0], "until": bounds[1],
            "main_commits": counts("status", "commit").get("main", 0),
            "pull_requests": counts("status", "pr"),
            "validation_runs": counts("status", "ci"),
            "rerun_ids": counts("detail", "ci").get("rerun", 0),
            "agent_tasks": counts("status", "task"), "task_errors": counts("detail", "task"),
            "primary_skills": counts("skill", "task"), "harness_revisions": counts("rev", "task"),
            "claude_stops": counts("status", "claude"),
            "antigravity_stops": counts("status", "antigravity_stop"),
            "codex_turns": counts("status", "turn"), "observed_requests": calls,
            "request_errors": errors, "turns_with_usage": measured, "tokens": tokens, **details,
        }

    result = {"repo": repo, "through_utc": stamp(now), "invalid_event_files": invalid,
              "current": window(start, now), "previous": window(start - WEEK, start)}
    return result


def markdown(data):
    lines = ["# AI Harness · Weekly Review", ""]
    for key in ("previous", "current"):
        w = data[key]
        lines.extend([f"## {key.title()}", "", f'{w["from"]} to {w["until"]} (exclusive)', ""])
        for field in ("agent_tasks", "task_errors", "primary_skills", "harness_revisions",
                      "codex_turns", "antigravity_stops", "claude_stops",
                      "main_commits", "pull_requests", "validation_runs", "rerun_ids",
                      "observed_requests", "request_errors", "turns_with_usage", "tokens",
                      *TURN_DETAILS, *("turns_with_" + name for name in TURN_DETAILS),
                      "cache_measured_input_tokens", "uncached_input_tokens", "cache_hit_ratio"):
            value = w[field]
            if field == "cache_hit_ratio" and value is not None:
                value = f"{value:.2%}"
            if isinstance(value, dict):
                value = ", ".join(f"{k} {v}" for k, v in sorted(value.items())) or "No observations"
            lines.append(f"- {field}: {value if value is not None else 'unknown'}")
        lines.append("")
    lines.extend([f'Invalid files skipped: {data["invalid_event_files"]}',
                  "No coverage is implied by zero counts. Tasks are self-reports. "
                  "Keep stops, CI and task outcomes separate."])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    review = actions.add_parser("report")
    review.add_argument("--events", type=Path, default=DATA / "events")
    review.add_argument("--json", action="store_true")
    review.add_argument("--markdown", type=Path, help="Also write Markdown from the same snapshot")
    review.add_argument("--collect", metavar="OWNER/PROJECT")
    review.add_argument("--workflow", default="ci.yml")
    actions.add_parser("flush")
    task = actions.add_parser("task")
    task.add_argument("status", choices=TASKS)
    task.add_argument("--skill", default="none")
    task.add_argument("--error", choices=ERRORS, default="none")
    hook = actions.add_parser("hook")
    hook.add_argument("client", choices=CLIENTS)
    hook.add_argument("marker", choices=["ai-harness-managed"])
    args = parser.parse_args()
    if args.action == "report":
        root = args.events.parent
        now = datetime.now(UTC)
        source = root / "github/source"
        repo = source.read_text().strip() if source.exists() else None
        if args.collect:
            if (not re.fullmatch(r"[\w-]+/[\w.-]+", args.collect)
                    or not re.fullmatch(r"[\w.-]+\.ya?ml", args.workflow)):
                parser.error("Expected OWNER/PROJECT and workflow filename")
            if repo and repo != args.collect:
                parser.error("Keep separate project archives")
            repo = args.collect
            rows = list(collect(repo, stamp(now - timedelta(days=15)), args.workflow))
            source.parent.mkdir(exist_ok=True, parents=True)
            source.write_text(repo)
            archive(root, rows)
        data = report(root, now, repo, args.events)
        if args.markdown:
            args.markdown.write_text(markdown(data) + "\n")
        print(json.dumps(data, indent=2, sort_keys=True) if args.json else markdown(data))
        return
    try:
        state = json.loads((DATA / "install.json").read_text())
        if args.action == "flush":
            flush(state)
        elif state["metrics"] != "off":
            if args.action == "task":
                skill = args.skill.removeprefix("aih-")
                if skill != "none" and (not re.fullmatch("[a-z0-9-]{1,48}", skill)
                                        or not (ROOT / "skills" / ("aih-" + skill) / "SKILL.md").is_file()):
                    raise ValueError("Unknown skill")
                emit(dict(kind="task", status=args.status, revision=revision(), skill=skill,
                          error=args.error), state)
            elif args.client in state["clients"]:
                event = json.load(sys.stdin)
                row = event_for(args.client, event)
                if row:
                    emit(row, state, turn_id(event) if args.client == "codex" else None)
    except (ValueError, TypeError, OSError, KeyError, AttributeError, subprocess.SubprocessError):
        if args.action != "hook":
            sys.exit("Metrics unavailable. Check configuration, local files and private mirror access.")
        print("Counter unavailable", file=sys.stderr)
    if args.action == "hook":
        print('{"decision":"stop"}' if args.client == "antigravity" else "{}")


if __name__ == "__main__":
    os.umask(0o077)
    main()
