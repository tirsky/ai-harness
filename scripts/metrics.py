"""Opt-in counters. Never persist raw hook input, model text or working paths."""
import argparse
import base64
import hashlib
import json
import os
import re
import subprocess
import sys
import uuid
from collections import Counter
from datetime import UTC, datetime, timedelta
from pathlib import Path

DATA = Path(os.environ.get("AI_HARNESS_HOME") or "~/.local/share/ai-harness").expanduser().resolve()
TASKS = ("checked", "failed", "blocked", "unverified")
STOPS = ("stopped", "interrupted", "error", "limit")
CLIENTS = ("codex", "claude", "antigravity")


def gh(path, *args, payload=None):
    return subprocess.run(["gh", "api", "--hostname", "github.com", path, *args],
                          input=payload, text=True, capture_output=True, timeout=1.2, check=True).stdout


def private_repo(repo):
    if not re.fullmatch(r"[A-Za-z0-9-]+/[A-Za-z0-9_-][A-Za-z0-9_.-]*", repo or ""):
        raise ValueError("Expected OWNER/PRIVATE_REPO")
    meta = json.loads(gh(f"repos/{repo}"))
    if (meta.get("private") is not True or meta.get("full_name", "").lower() != repo.lower()
            or not meta.get("permissions", {}).get("push") or meta.get("archived")):
        raise ValueError("Select a writable private repository for counters")


def event_for(client, event):
    # Deliberately limit the event schema to a small fixed vocabulary.
    if event.get("agent_id"):
        return
    if client == "antigravity":
        if (event.get("hookEventName") != "Stop" or event.get("fullyIdle") is not True
                or not event.get("conversationId")
                or event.get("rootConversationId", event["conversationId"]) != event["conversationId"]):
            return
        reason = event.get("terminationReason", "")
        status = {"ERROR": "error", "USER_CANCELED": "interrupted"}.get(reason, "stopped")
        if reason.startswith("MAX_"):
            status = "limit"
        return {"kind": client, "status": status}
    name = event.get("hook_event_name")
    if client == "codex":
        if not event.get("session_id") or not event.get("turn_id"):
            return
        key = json.dumps([event["session_id"], event["turn_id"]]).encode()
        cache = DATA / "pending" / hashlib.sha256(key).hexdigest()
        if name == "PostModelRequest":
            usage = event.get("token_usage") or {}
            total = usage.get("total_tokens")
            if total is None and all(type(usage.get(k)) is int for k in ("input_tokens", "output_tokens")):
                total = usage["input_tokens"] + usage["output_tokens"]
            tokens = total if type(total) is int and total >= 0 else None
            cache.parent.mkdir(exist_ok=True, parents=True)
            with cache.open("a") as out:
                out.write(json.dumps([event.get("status") == "failed", tokens]) + "\n")
            return
        if name not in ("Stop", "Interrupt"):
            return
        rows = [json.loads(s) for s in cache.read_text().splitlines()] if cache.exists() else []
        cache.unlink(missing_ok=True)
        values = [t for _, t in rows if t is not None]
        return {"kind": client, "status": "interrupted" if name == "Interrupt" else "stopped",
                "requests": len(rows) or None, "errors": sum(f for f, _ in rows) if rows else None,
                "tokens": sum(values) if rows and len(values) == len(rows) else None}
    if client == "claude" and name in ("Stop", "StopFailure", "Interrupt"):
        status = {"Stop": "stopped", "StopFailure": "error", "Interrupt": "interrupted"}[name]
        return {"kind": client, "status": status}


def valid(row):
    if not isinstance(row, dict) or not isinstance(row.get("at"), str):
        return False
    kind = row.get("kind")
    counters = {"requests", "errors", "tokens"} if kind == "codex" else set()
    return (kind in (*CLIENTS, "task") and set(row) == {"kind", "status", "at"} | counters
            and row["status"] in (TASKS if kind == "task" else STOPS)
            and all(row[k] is None or (type(row[k]) is int and 0 <= row[k] < 10**12) for k in counters))


def emit(row, state):
    if not row or state.get("metrics") not in ("local", "github"):
        return
    row["at"] = datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
    if not valid(row):
        raise ValueError("Unexpected counter")
    folder = DATA / "events"
    folder.mkdir(exist_ok=True, parents=True)
    path = folder / (uuid.uuid4().hex + ".json")
    content = json.dumps(row) + "\n"
    path.write_text(content)
    if state["metrics"] == "github":
        repo = state["repo"]
        private_repo(repo)
        payload = {"message": "Record AI Harness counters",
                   "content": base64.b64encode(content.encode()).decode()}
        gh(f"repos/{repo}/contents/events/{path.name}", "--method", "PUT", "--input", "-",
           payload=json.dumps(payload))


def weekly(folder, until):
    start = until - timedelta(days=7)
    counts = {k: Counter() for k in ("task", *CLIENTS)}
    tokens, requests, errors, invalid = [], [], [], 0
    for path in folder.glob("*.json"):
        try:
            row = json.loads(path.read_text())
            if not valid(row):
                raise ValueError("Invalid counter")
            at = datetime.strptime(row["at"], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
        except (ValueError, TypeError):
            invalid += 1
            continue
        if start <= at < until:
            counts[row["kind"]][row["status"]] += 1
            if row.get("requests") is not None and row.get("errors") is not None:
                requests.append(row["requests"])
                errors.append(row["errors"])
            if row.get("tokens") is not None:
                tokens.append(row["tokens"])
    return {"from": start.isoformat(), "until": until.isoformat(), "counts": counts,
            "invalid_files": invalid, "codex_turns_with_usage": len(tokens),
            "observed_codex_requests": sum(requests) if requests else None,
            "observed_codex_errors": sum(errors) if errors else None,
            "observed_codex_tokens": sum(tokens) if tokens else None}


def markdown(data):
    lines = ["# AI Harness · last seven days", "", f'{data["from"]} to {data["until"]} (exclusive)',
             "", "| Source | Observations |", "|---|---|"]
    for source, counts in data["counts"].items():
        summary = ", ".join(f"{k} {v}" for k, v in sorted(counts.items()))
        lines.append(f"| {source} | {summary or 'No observations'} |")
    lines.extend(["", f'Codex turns with usage: {data["codex_turns_with_usage"]}'])
    for name in ("requests", "errors", "tokens"):
        value = data[f"observed_codex_{name}"]
        lines.append(f"Observed Codex {name}: {value if value is not None else 'unknown'}")
    lines.extend([f'Invalid files skipped: {data["invalid_files"]}', "",
                  "Tasks are self-reports. A stopped turn does not imply success. Never add these groups."])
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    actions = parser.add_subparsers(dest="action", required=True)
    report = actions.add_parser("report")
    report.add_argument("--events", type=Path, default=DATA / "events")
    report.add_argument("--json", action="store_true")
    actions.add_parser("task").add_argument("status", choices=TASKS)
    hook = actions.add_parser("hook")
    hook.add_argument("client", choices=CLIENTS)
    hook.add_argument("marker", choices=["ai-harness-managed"])
    args = parser.parse_args()
    if args.action == "report":
        data = weekly(args.events, datetime.now(UTC))
        print(json.dumps(data, indent=2) if args.json else markdown(data))
        return
    try:
        state = json.loads((DATA / "install.json").read_text())
        if state["metrics"] != "off":
            if args.action == "task":
                emit({"kind": "task", "status": args.status}, state)
            elif args.client in state["clients"]:
                emit(event_for(args.client, json.load(sys.stdin)), state)
    except (ValueError, TypeError, OSError, KeyError, AttributeError, subprocess.SubprocessError):
        if args.action == "task":
            sys.exit("Metrics unavailable. Check local storage and private mirror access.")
        print("Counter unavailable", file=sys.stderr)
    if args.action == "hook":
        print('{"decision":"stop"}' if args.client == "antigravity" else "{}")


if __name__ == "__main__":
    os.umask(0o077)
    main()
