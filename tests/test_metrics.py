import base64
import json
import tempfile
import unittest
from datetime import UTC, datetime
from pathlib import Path
from unittest.mock import patch

from scripts import metrics as m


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
        self.assertEqual(event, dict(kind="turn", requests=2, errors=1, tokens=None, status="stopped"))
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
