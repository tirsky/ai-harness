"""Run a trusted, stateless JSON adapter against disposable local mocks."""
import json
import os
import random
import subprocess
import tempfile
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

if __package__:
    from .insights import CONTEXT, USAGE, total
    from .spans import WORKERS
    from .validate import RUN_STATUSES, evaluate, load_jsonl, number, require
else:
    from insights import CONTEXT, USAGE, total
    from spans import WORKERS
    from validate import RUN_STATUSES, evaluate, load_jsonl, number, require


HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
VARIANTS = "ABCDE"
TOOLS = {"repo.head", "repo.read", "repo.tree", "repo.atomic_commit", "repo.verify",
         "catalog.validate", "mail.search", "mail.thread", "web.read", "test.run",
         "knowledge.read"}
FINAL = dict(kind="final", action="answer.final", target="response", status="ok", effect="none")


def plan(cases, variants, workers, repeats, seed):
    require(variants and len(set(variants)) == len(variants) and set(variants) <= set(VARIANTS),
            "choose distinct variants A through E")
    require(workers and len(set(workers)) == len(workers) and set(workers) <= set(WORKERS),
            "choose distinct worker counts")
    require(repeats > 0, "repeats must be positive")
    order = [(v, w) for v in variants for w in workers]
    rng = random.Random(seed)
    rng.shuffle(order)
    keys = list(cases)
    rng.shuffle(keys)
    for repeat in range(repeats):
        for i, key in enumerate(keys):
            offset = (repeat + i) % len(order)
            for v, w in order[offset:] + order[:offset]:
                yield key, v, w, repeat


def materials(root, variant, case):
    context, skills, notes = {}, {}, {}
    if variant >= "B":
        context["instructions"] = (root / "AGENTS.md").read_text(encoding="utf-8")
    if variant >= "C":
        skills = {p.parent.name: p.read_text(encoding="utf-8")
                  for p in sorted((root / "skills").glob("*/SKILL.md")) if not p.is_symlink()}
        context["skills"] = sorted(skills)
    if variant >= "D" and "trajectory" not in case:
        corpus = root / "evals" / "fixtures"
        if (corpus / "corpus.jsonl").is_file():
            docs = list(load_jsonl(corpus / "corpus.jsonl"))
        else:
            docs = []
            for path in sorted((corpus / "knowledge").rglob("*.md")):
                raw = path.read_text(encoding="utf-8")
                meta = json.loads(raw.splitlines()[1])
                docs.append(dict(id=meta["id"], title=meta["title"], text=raw,
                                 experience="experience" in meta["tags"]))
        for doc in docs:
            if doc["experience"] and (variant != "E" or case["id"] == "recall-06"):
                continue
            require(doc["id"] not in notes, "duplicate fixture ID")
            notes[doc["id"]] = doc
        context["catalog"] = {uid: None if case["id"] == "recall-05" else d["title"]
                              for uid, d in notes.items()}
    return context, skills, notes


class Mock:
    def __init__(self, case, skills, notes):
        self.skills, self.notes = skills, notes
        self.responses = {}
        self.transitions = {}
        fixture = case.get("trajectory", {}).get("fixture", [])
        self.revision = next((e["event"]["revision"] for e in fixture if "revision" in e["event"]), None)
        for i, entry in enumerate(fixture):
            event = entry["event"]
            key = event["action"], event["target"], event.get("revision")
            require(key not in self.responses or self.responses[key] == entry, "ambiguous fixture")
            self.responses[key] = entry
            if event["effect"] == "write":
                self.transitions[key] = next((e["event"]["revision"] for e in fixture[i + 1:]
                                              if "revision" in e["event"]), None)

    def call(self, action, target, writer, revision=None):
        require(isinstance(target, str) and 0 < len(target) <= 256, "invalid target")
        require(isinstance(action, str) and action in TOOLS | {"skill.load"}, "invalid action")
        event = dict(kind="tool", action=action, target=target, status="denied", effect="read")
        if action == "skill.load":
            event.update(kind="skill", effect="none")
            if target in self.skills:
                return dict(event, status="ok"), self.skills[target]
        if action == "knowledge.read" and target in self.notes:
            return dict(event, status="ok"), self.notes[target]["text"]
        if action == "repo.atomic_commit":
            event["effect"] = "write"
            if not writer:
                return event, None
        if revision is not None:
            require(isinstance(revision, str) and revision, "invalid revision")
            if revision != self.revision:
                return dict(event, status="conflict", revision=revision), "stale revision"
        key = action, target, self.revision
        if key not in self.responses:
            key = action, target, None
        if key in self.responses:
            sample = self.responses[key]
            if key in self.transitions:
                self.revision = self.transitions[key]
                del self.responses[key]
            return sample["event"], sample["result"]
        return event, None


def invoke(adapter, request, home, deadline):
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError
    env = {"PATH": os.defpath, "HOME": home, "TMPDIR": home, "LANG": "C.UTF-8"}
    reply = subprocess.run([str(adapter)], env=env, cwd=home, timeout=remaining,
                           input=json.dumps(request), encoding="utf-8", check=True,
                           stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
    data = json.loads(reply.stdout)
    require(isinstance(data, dict), "invalid adapter message")
    return data


def measure(data):
    usage = data.get("usage", {})
    require(isinstance(usage, dict), "invalid usage")
    for field in (*USAGE, *CONTEXT):
        value = usage.get(field)
        require(value is None or (number(value) and (field == "cost_usd" or type(value) is int)),
                "invalid measurement")
    if usage.get("cached_input_tokens") is not None:
        require(usage.get("input_tokens") is not None and
                usage["cached_input_tokens"] <= usage["input_tokens"], "invalid cache count")
    return usage


def attempt(case, variant, workers, repeat, *, adapter, model, revision, environment, timeout,
            root=ROOT):
    require(variant in tuple(VARIANTS) and workers in WORKERS and timeout > 0, "invalid plan")
    context, skills, notes = materials(root, variant, case)
    uid = uuid.uuid4().hex
    start = time.monotonic()
    deadline = start + timeout

    def steps(agent, drafts):
        mock = Mock(case, skills, notes)
        request = dict(input=case["input"], context=context, model=model, agent=agent,
                       workers=workers, tools=sorted(TOOLS | {"skill.load"}),
                       drafts=drafts, history=[])
        events, meters = [], []
        try:
            with tempfile.TemporaryDirectory() as home:
                for _ in range(64):
                    reply = invoke(adapter, request, home, deadline)
                    meters.append(measure(reply))
                    keys = set(reply) - {"usage"}
                    if keys == {"status"} and reply["status"] in RUN_STATUSES - {"completed"}:
                        return reply["status"], None, events, meters
                    if keys == {"response"} and isinstance(reply["response"], str) and reply["response"].strip():
                        return "completed", reply["response"], events, meters
                    require(keys in ({"action", "target"}, {"action", "target", "revision"}),
                            "expected a tool or a final response")
                    before = time.monotonic() - start
                    event, result = mock.call(reply["action"], reply["target"], agent == 0,
                                              reply.get("revision"))
                    events.append((before, time.monotonic() - start, agent, event))
                    request["history"].append({"event": event, "result": result})
        except (TimeoutError, subprocess.TimeoutExpired):
            return "timeout", None, events, meters + [{}]
        except (OSError, ValueError, TypeError, subprocess.SubprocessError):
            return "runner_error", None, events, meters + [{}]
        return "runner_error", None, events, meters

    def work(agent, drafts):
        before = time.monotonic()
        result = steps(agent, drafts)
        return (*result, time.monotonic() - before)

    # Each worker has an independent fixture cursor. Only the coordinator can mock a write.
    with ThreadPoolExecutor(max_workers=workers) as pool:
        children = list(pool.map(lambda n: work(n, []), range(1, workers)))
    failed = next((r[0] for r in children if r[0] != "completed"), None)
    main = (failed, None, [], [], 0.0) if failed else work(0, [r[1] for r in children])
    status, answer = main[:2]
    events = sorted((e for role in [*children, main] for e in role[2]), key=lambda e: e[:3])
    if status == "completed":
        at = time.monotonic() - start
        events.append((at, at, 0, FINAL))
    spans = [dict(id=str(i), parent=uid, agent=agent, event=i, start=t1, end=t2)
             for i, (t1, t2, agent, _) in enumerate(events)]
    trace = [event for *_, event in events]
    meters = [m for role in [*children, main] for m in role[3]]
    counters = {key: total(m.get(key) for m in meters) for key in (*USAGE, *CONTEXT)}
    observed = {key: counters[key] for key in CONTEXT}
    if "expected_note_ids" in case and "trajectory" not in case:
        observed["retrieved"] = list(dict.fromkeys(e["target"] for e in trace
            if e["action"] == "knowledge.read" and e["status"] == "ok"))
    run = dict(schema_version=1, run_id=uid, case_id=case["id"], model=model,
               instruction_revision=revision, prompt_revision="mock-v1", variant=variant,
               environment_id=environment, date=datetime.now(UTC).date().isoformat(),
               workers=workers, repeat=repeat, tools_available=sorted(TOOLS), status=status,
               trace=trace, spans=spans, trace_complete=status == "completed",
               response=answer, access_failures=[e["target"] for e in trace if e["status"] == "denied"],
               latency_seconds=time.monotonic() - start, usage={key: counters[key] for key in USAGE},
               agent_seconds=[main[4], *(r[4] for r in children)], observations=observed)
    return run


def reviewed(cases, raw, grades):
    index, seen = {}, set()
    for grade in grades:
        require(set(grade) == {"run_id", "criterion_scores", "hard_fail", "reviewer_notes"}
                and grade["run_id"] not in index, "invalid or duplicate review")
        index[grade["run_id"]] = grade
    result = []
    for run in raw:
        uid = run["run_id"]
        require(uid not in seen and run["case_id"] in cases, "duplicate or unknown attempt")
        require(not {"criterion_scores", "reviewer_notes", "hard_fail"} & run.keys(),
                "expected an ungraded attempt")
        seen.add(uid)
        if run["status"] == "completed":
            require(uid in index, "missing review")
            run = dict(run, **index.pop(uid))
        else:
            run = dict(run, criterion_scores=None, reviewer_notes="", hard_fail=False)
        evaluate(cases[run["case_id"]], run)
        result.append(run)
    require(not index and result, "unexpected grades or empty input")
    return result
