import base64
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from scripts import metrics as m
from scripts.metrics import turn_counters


class MetricsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        patcher = patch.object(m, "DATA", self.root)
        patcher.start()
        self.addCleanup(patcher.stop)

        self.events = self.root / "events"
        self.events.mkdir()
        self.now = datetime(2026, 12, 21, 12, tzinfo=UTC)

    def summary(self):
        return m.report(self.root, self.now)

    def test_jst_boundaries_and_exclusions(self):
        row = dict(kind="task", revision="unknown", skill="none", status="blocked", error="quota")
        for i, at in enumerate(["2026-12-20T08:59:59Z", "2026-12-20T09:00:00Z",
                                "2026-12-21T12:00:00Z"]):
            (self.events / f"{i}.json").write_text(json.dumps(dict(row, at=at)))
        (self.events / "invalid.json").write_text("{}")
        (self.events / "extra.json").write_text(json.dumps(dict(row, at=at, prompt="private")))
        result = self.summary()
        self.assertEqual(result["current"]["agent_tasks"], {"blocked": 1})
        self.assertEqual(result["previous"]["task_errors"], {"quota": 1})
        self.assertEqual(result["invalid_event_files"], 2)
        self.assertNotIn("private", json.dumps(result))
        self.assertIsNone(result["current"]["tokens"])

    def test_github_idempotent_rerun(self):
        at = "2026-12-20T10:00:00Z"
        with patch.object(m, "github", side_effect=[
            [["abc", at]], [[42, at, "failure", 1]], [[42, at, "merged"]]
        ]):
            rows = list(m.collect("example/project", "2026-12-13T09:00:00Z"))
        m.archive(self.root, rows)
        m.archive(self.root, rows)
        m.archive(self.root, [["ci", 42, at, "success", 2]])
        current = self.summary()["current"]
        self.assertEqual(current["validation_runs"], {"success": 1})
        self.assertEqual(current["rerun_ids"], 1)
        self.assertEqual(current["pull_requests"], {"merged": 1})
        self.assertEqual(current["main_commits"], 1)
        self.assertEqual(current["agent_tasks"], {})

    def test_unknown_usage_and_subagents(self):
        base = dict(session_id="s", turn_id="t", hook_event_name="PostModelRequest")
        m.event_for("codex", dict(base, status="failed", token_usage={"total_tokens": 5}))
        m.event_for("codex", dict(base, status="completed"))
        event = m.event_for("codex", dict(base, hook_event_name="Stop"))
        self.assertEqual(event, dict(kind="turn", requests=2, errors=1, tokens=None, status="stopped",
                                     input_tokens=None, cached_input_tokens=None, output_tokens=None,
                                     reasoning_output_tokens=None, compaction_count=0))
        self.assertIsNone(m.event_for("claude", dict(hook_event_name="Stop", agent_id="child")))
        self.assertIsNone(m.event_for("antigravity", dict(hookEventName="Stop", conversationId="a",
                                                         rootConversationId="b", fullyIdle=True)))
        self.assertEqual(m.event_for("claude", {"hook_event_name": "StopFailure"})["status"], "error")

    @patch("scripts.metrics.gh")
    def test_no_export_by_default(self, gh):
        m.emit({"kind": "task", "status": "blocked"}, {"metrics": "off"})
        self.assertFalse(list(self.events.iterdir()))
        m.emit({"kind": "task", "status": "blocked"}, {"metrics": "local"})
        self.assertEqual(len(list((self.root / "events").glob("*.json"))), 1)
        gh.assert_not_called()

    @patch("scripts.metrics.gh")
    def test_private_mirror(self, gh):
        cfg = {"metrics": "github", "repo": "example/observations"}
        meta = dict(full_name=cfg["repo"], permissions={"push": True})
        gh.return_value = json.dumps(dict(meta, private=False))
        with self.assertRaises(ValueError):
            m.emit({"kind": "task", "status": "blocked"}, cfg)
        self.assertEqual(gh.call_count, 1)
        gh.return_value = json.dumps(dict(meta, private=True))
        m.emit({"kind": "task", "status": "checked"}, cfg)
        self.assertIn("/contents/events/", gh.call_args.args[0])
        body = json.loads(gh.call_args.kwargs["payload"])
        self.assertEqual(set(json.loads(base64.b64decode(body["content"]))), {"kind", "status", "at", "revision", "skill", "error"})

    def test_weekly_requests_and_missing_usage(self):
        row = dict(kind="codex", requests=3, errors=1, tokens=None, status="stopped",
                   at="2026-01-03T00:00:00Z")
        (self.root / "example.json").write_text(json.dumps(row))
        report = m.report(self.root, datetime(2026, 1, 9, tzinfo=UTC), events=self.root)
        self.assertEqual(report["previous"]["observed_requests"], 3)
        self.assertEqual(report["previous"]["request_errors"], 1)
        self.assertIsNone(report["previous"]["tokens"])
        self.assertIn("request_errors: 1", m.markdown(report))

    def test_week_boundary_and_invalid(self):
        for i, day in enumerate([1, 2, 8, 9]):
            (self.root / f"{i}.json").write_text(json.dumps(dict(
                at=f"2026-01-{day:02d}T00:00:00Z", kind="task", status="unverified")))
        (self.root / "bad.json").write_text("null")
        data = m.report(self.root, datetime(2026, 1, 9, tzinfo=UTC), events=self.root)
        self.assertEqual(data["previous"]["agent_tasks"]["unverified"], 2)
        self.assertEqual(data["current"]["agent_tasks"]["unverified"], 1)
        self.assertEqual(data["invalid_event_files"], 1)
        self.assertIsNone(data["current"]["tokens"])
        self.assertIn("No observations", m.markdown(data))

    def test_unknown_reason_and_invalid_client_status(self):
        event = dict(hookEventName="Stop", fullyIdle=True, conversationId="a", terminationReason=None)
        self.assertEqual(m.event_for("antigravity", event)["status"], "stopped")
        with self.assertRaises(ValueError):
            m.normalize(dict(kind="codex", requests=3, errors=1, tokens=4, status="limit",
                             at="2026-01-01T00:00:00Z"))

    @patch("scripts.metrics.origin", return_value="git@github.com:example/source.git")
    @patch("scripts.metrics.gh")
    def test_source_and_retry(self, gh, origin):
        with self.assertRaises(ValueError):
            m.private_repo("example/source")
        gh.assert_not_called()
        state = dict(metrics="github", repo="example/private")
        gh.side_effect = OSError
        with self.assertRaises(OSError):
            m.emit(dict(kind="claude", status="stopped"), state)
        saved = next(self.events.glob("*.json"))
        gh.side_effect = None
        gh.return_value = json.dumps(dict(full_name=state["repo"], private=True, permissions={"push": True}))
        m.flush(state)
        self.assertIn(saved.name, gh.call_args.args[0])
        self.assertEqual(json.loads(gh.call_args.kwargs["payload"])["branch"], "metrics")
        self.assertFalse(list((self.root / "outbox").iterdir()))

    def test_cache_coverage_weighting_and_legacy_turns(self):
        base = dict(kind="turn", status="stopped", at="2026-12-21T10:00:00Z",
                    requests=1, errors=0, tokens=15)
        detailed = dict(base, input_tokens=10, cached_input_tokens=10, output_tokens=5,
                        reasoning_output_tokens=2, compaction_count=0)
        for i, event in enumerate([
            base, detailed,
            dict(detailed, tokens=95, input_tokens=90, cached_input_tokens=0, compaction_count=2),
            dict(detailed, tokens=905, input_tokens=900, cached_input_tokens=None),
            dict(detailed, cached_input_tokens=11),
            dict(detailed, reasoning_output_tokens=6),
            dict(detailed, compaction_count=True),
            dict(detailed, text="private"),
            dict(detailed, input_tokens=0, cached_input_tokens=0, tokens=5, at="2026-12-19T10:00:00Z"),
        ]):
            (self.events / f"{i}.json").write_text(json.dumps(event))
        report = self.summary()
        self.assertEqual(report["invalid_event_files"], 4)
        week = report["current"]
        self.assertEqual(week["tokens"], 1030)
        self.assertEqual(week["input_tokens"], 1000)
        self.assertEqual(week["turns_with_usage"], 4)
        self.assertEqual(week["turns_with_input_tokens"], 3)
        self.assertEqual(week["turns_with_cached_input_tokens"], 2)
        self.assertEqual(week["cache_measured_input_tokens"], 100)
        self.assertEqual(week["uncached_input_tokens"], 90)
        self.assertEqual(week["cache_hit_ratio"], 0.1)
        self.assertIn("cache_hit_ratio: 10.00%", m.markdown(report))
        self.assertEqual(week["compaction_count"], 2)
        self.assertEqual(week["turns_with_compaction_count"], 3)
        self.assertIsNone(report["previous"]["cache_hit_ratio"])
        self.assertEqual(report["previous"]["uncached_input_tokens"], 0)

    def test_legacy_pending_and_malformed_usage(self):
        path = self.root / "pending-test"
        path.write_text("[false, 10]\n")
        event = dict(token_usage=dict(input_tokens=10, cached_input_tokens=20,
                                      output_tokens=2, reasoning_output_tokens="private"))
        turn_counters(path, "PostModelRequest", event)
        self.assertNotIn("private", path.read_text())
        row = turn_counters(path, "Interrupt", {})
        self.assertEqual(row["tokens"], 22)
        self.assertIsNone(row["input_tokens"])
        self.assertIsNone(row["compaction_count"])
        path.unlink()
        turn_counters(path, "PostModelRequest", event)
        row = turn_counters(path, "Stop", {})
        self.assertIsNone(row["cached_input_tokens"])
        self.assertIsNone(row["reasoning_output_tokens"])
        self.assertEqual(row["output_tokens"], 2)

    def test_compaction_is_separate_from_requests(self):
        path = self.root / "pending-test"
        for _ in range(2):
            turn_counters(path, "PostCompact", {"transcript": "private"})
        self.assertIsNone(turn_counters(path, "Stop", {})["requests"])
        for status in ("completed", "failed"):
            turn_counters(path, "PostModelRequest", dict(status=status, token_usage=dict(
                input_tokens=15, cached_input_tokens=9, output_tokens=4, reasoning_output_tokens=3)))
        self.assertNotIn("private", path.read_text())
        row = turn_counters(path, "Interrupt", {})
        self.assertEqual(row, dict(kind="turn", status="interrupted", requests=2, errors=1,
                                   tokens=38, input_tokens=30, cached_input_tokens=18,
                                   output_tokens=8, reasoning_output_tokens=6, compaction_count=2))
