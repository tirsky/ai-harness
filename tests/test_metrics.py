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

    def test_unknown_usage_and_subagents(self):
        base = dict(session_id="s", turn_id="t", hook_event_name="PostModelRequest")
        m.event_for("codex", dict(base, status="failed", token_usage={"total_tokens": 5}))
        m.event_for("codex", dict(base, status="completed"))
        event = m.event_for("codex", dict(base, hook_event_name="Stop"))
        self.assertEqual(event, dict(kind="codex", requests=2, errors=1, tokens=None, status="stopped"))
        self.assertIsNone(m.event_for("claude", dict(hook_event_name="Stop", agent_id="child")))
        self.assertIsNone(m.event_for("antigravity", dict(hookEventName="Stop", conversationId="a",
                                                         rootConversationId="b", fullyIdle=True)))
        self.assertEqual(m.event_for("claude", {"hook_event_name": "StopFailure"})["status"], "error")

    @patch("scripts.metrics.gh")
    def test_no_export_by_default(self, gh):
        m.emit({"kind": "task", "status": "blocked"}, {"metrics": "off"})
        self.assertFalse(list(self.root.iterdir()))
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
        self.assertEqual(set(json.loads(base64.b64decode(body["content"]))), {"kind", "status", "at"})

    def test_weekly_requests_and_missing_usage(self):
        row = dict(kind="codex", requests=3, errors=1, tokens=None, status="stopped",
                   at="2026-01-03T00:00:00Z")
        (self.root / "example.json").write_text(json.dumps(row))
        report = m.weekly(self.root, datetime(2026, 1, 9, tzinfo=UTC))
        self.assertEqual(report["observed_codex_requests"], 3)
        self.assertEqual(report["observed_codex_errors"], 1)
        self.assertIsNone(report["observed_codex_tokens"])
        self.assertIn("Observed Codex errors: 1", m.markdown(report))

    def test_week_boundary_and_invalid(self):
        for i, day in enumerate([1, 2, 8, 9]):
            (self.root / f"{i}.json").write_text(json.dumps(dict(
                at=f"2026-01-{day:02d}T00:00:00Z", kind="task", status="unverified")))
        (self.root / "bad.json").write_text("null")
        data = m.weekly(self.root, datetime(2026, 1, 9, tzinfo=UTC))
        self.assertEqual(data["counts"]["task"]["unverified"], 2)
        self.assertEqual(data["invalid_files"], 1)
        self.assertIsNone(data["observed_codex_tokens"])
        self.assertIn("No observations", m.markdown(data))
