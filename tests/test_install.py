import json
import os
import subprocess
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class InstallTest(unittest.TestCase):
    def setUp(self):
        space = tempfile.TemporaryDirectory()
        self.addCleanup(space.cleanup)
        self.home = Path(space.name).resolve() / "test user's folder"
        self.home.mkdir()
        self.env = {"HOME": str(self.home), "PATH": os.environ["PATH"],
                    "GIT_CONFIG_NOSYSTEM": "1", "GIT_TERMINAL_PROMPT": "0"}
        self.data = self.home / ".local/share/ai-harness"
        self.claude = self.home / ".claude"
        self.codex = self.home / ".codex"
        self.agy = self.home / ".gemini/config"

    def setup_cli(self, *args, ok=True):
        result = subprocess.run([sys.executable, str(ROOT / "install.py"), *args],
                                cwd=self.home, env=self.env, capture_output=True, text=True)
        self.assertEqual(result.returncode == 0, ok, result.stderr)
        return result

    def test_local_default_and_preview(self):
        self.setup_cli("--dry-run")
        self.assertEqual(list(self.home.iterdir()), [])
        self.setup_cli()
        self.setup_cli("--doctor")
        self.assertTrue((self.codex / "AGENTS.md").exists())
        self.assertFalse(self.claude.exists())
        self.assertFalse((self.codex / "hooks.json").exists())
        self.assertFalse((self.data / "events").exists())
        link = self.home / ".agents/skills/aih-recall"
        self.assertTrue(link.is_symlink())
        self.assertIn("aih-recall", (link / "SKILL.md").read_text())
        note = self.data / "context/PROFILE.md"
        note.write_text("keep")
        self.setup_cli()
        self.setup_cli("--uninstall")
        self.assertEqual(note.read_text(), "keep")
        self.assertFalse(link.is_symlink())

    def test_three_clients_and_telemetry_off(self):
        self.claude.mkdir()
        old = {"hooks": {"Stop": [{"hooks": [{"command": "prior"}]}]}, "other": 42}
        settings = self.claude / "settings.json"
        settings.write_text(json.dumps(old))
        self.setup_cli("--clients", "codex", "claude", "antigravity", "--metrics", "local")
        first = settings.read_bytes()
        self.assertIn("rg -l", (self.codex / "AGENTS.md").read_text())
        self.assertNotIn("PostCompact", json.loads(first)["hooks"])
        codex = self.codex / "hooks.json"
        handlers = json.loads(codex.read_text())["hooks"]
        for name in ("PostModelRequest", "PostCompact"):
            command = handlers[name][-1]["hooks"][0]["command"]
            event = dict(hook_event_name=name, session_id="s", turn_id="t", text="DO_NOT_STORE",
                         token_usage=dict(input_tokens=30, cached_input_tokens=21, output_tokens=5))
            subprocess.run(["sh", "-c", command], input=json.dumps(event), check=True,
                           env=self.env, cwd=self.home, capture_output=True, text=True)
        self.setup_cli()
        self.assertEqual(first, settings.read_bytes())
        self.assertEqual(len(list((self.claude / "skills").glob("aih-*"))), 12)
        self.assertTrue((self.agy / "AGENTS.md").exists())
        for path, event in [(self.codex / "hooks.json", {"hook_event_name": "Stop",
                              "session_id": "s", "turn_id": "t"}),
                            (settings, {"hook_event_name": "Stop"}),
                            (self.agy / "hooks.json", {"hookEventName": "Stop",
                              "conversationId": "c", "fullyIdle": True})]:
            config = json.loads(path.read_text())
            command = (config["hooks"]["Stop"][-1]["hooks"][0]["command"] if "hooks" in config
                       else config["ai-harness-managed"]["Stop"][0]["command"])
            subprocess.run(["sh", "-c", command], input=json.dumps({**event, "text": "DO_NOT_STORE"}),
                           check=True, env=self.env, cwd=self.home, capture_output=True, text=True)
        rows = [p.read_text() for p in (self.data / "events").glob("*.json")]
        self.assertEqual(len(rows), 3)
        self.assertNotIn("DO_NOT_STORE", "".join(rows))
        turn = next(r for r in map(json.loads, rows) if r["kind"] == "turn")
        self.assertFalse(list((self.data / "pending").iterdir()))
        self.assertEqual(turn["compaction_count"], 1)
        self.assertEqual(turn["cached_input_tokens"], 21)
        self.setup_cli("--metrics", "off")
        self.assertNotIn("PostCompact", codex.read_text())
        self.assertEqual(json.loads(settings.read_text()), old)
        self.assertNotIn("scripts/metrics.py", (self.claude / "CLAUDE.md").read_text())
        self.setup_cli("--clients", "claude")
        self.assertFalse((self.home / ".agents/skills/aih-recall").exists())
        self.assertTrue((self.claude / "skills/aih-recall").exists())

    def test_existing_instructions_and_duplicate_keys(self):
        self.codex.mkdir()
        rules = self.codex / "AGENTS.override.md"
        rules.write_bytes(b"Existing\r\n")
        cfg = self.codex / "hooks.json"
        cfg.write_text('{"hooks": {}, "hooks": {}}')
        self.setup_cli("--metrics", "local", ok=False)
        self.assertEqual(rules.read_bytes(), b"Existing\r\n")
        self.setup_cli()
        self.assertEqual(rules.read_text().count("<!-- ai-harness-managed -->"), 1)
        self.setup_cli("--uninstall")
        self.assertEqual(rules.read_bytes(), b"Existing\r\n")

    def test_unsafe_data_directory(self):
        for path in ("notes", str(ROOT / "private")):
            self.env["AI_HARNESS_HOME"] = path
            self.setup_cli(ok=False)
            self.assertFalse(self.codex.exists())

    def test_conflicting_skill(self):
        (self.home / ".agents/skills/aih-recall").mkdir(parents=True)
        self.setup_cli(ok=False)
        self.assertFalse(self.codex.exists())

    def test_clean_update_and_dirty_refusal(self):
        src = self.home / "origin"
        dst = self.home / "checkout"
        src.mkdir()
        for name in ("skills", "templates", "scripts"):
            shutil.copytree(ROOT / name, src / name, ignore=shutil.ignore_patterns("__pycache__"))
        shutil.copy(ROOT / "install.py", src)
        (src / ".gitignore").write_text("__pycache__/\n")

        def git(*args):
            subprocess.run(["git", "-c", "user.name=Fixture", "-c", "user.email=test@example.invalid",
                            *args], cwd=src, env=self.env, check=True, capture_output=True)

        git("init", "-q")
        git("symbolic-ref", "HEAD", "refs/heads/main")
        git("add", ".")
        git("commit", "-qm", "initial")
        git("clone", str(src), str(dst))
        command = [sys.executable, str(dst / "install.py"), "--update"]
        (src / "revision").write_text("second")
        git("add", "revision")
        git("commit", "-qm", "new")
        subprocess.run(command, cwd=dst, env=self.env, check=True, capture_output=True)
        self.assertEqual((dst / "revision").read_text(), "second")
        subprocess.run(["git", "remote", "set-url", "origin", str(self.home / "changed")],
                       cwd=dst, env=self.env, check=True)
        changed = subprocess.run(command, cwd=dst, env=self.env, capture_output=True)
        self.assertIn(b"Origin changed", changed.stderr)
        subprocess.run(["git", "remote", "set-url", "origin", str(src)], cwd=dst, env=self.env, check=True)
        (dst / "revision").write_text("keep local")
        result = subprocess.run(command, cwd=dst, env=self.env, capture_output=True)
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual((dst / "revision").read_text(), "keep local")

    def test_missing_catalog_changed_home_and_off(self):
        self.setup_cli("--metrics", "off")
        self.assertFalse(self.codex.exists())
        self.setup_cli("--metrics", "local")
        (self.data / "knowledge/INDEX.yml").unlink()
        (self.data / "knowledge").rmdir()
        self.setup_cli("--doctor", ok=False)
        self.env["CODEX_HOME"] = str(self.home / "other")
        self.setup_cli("--uninstall", ok=False)
        self.assertTrue((self.data / "install.json").exists())

    def test_overlap_and_other_repository(self):
        self.codex.mkdir()
        rules = self.codex / "AGENTS.md"
        rules.write_text("<!-- separate-ai-harness -->")
        self.setup_cli(ok=False)
        rules.unlink()
        project = self.home / "example"
        (project / ".git").mkdir(parents=True)
        self.env["AI_HARNESS_HOME"] = str(project / "private")
        self.setup_cli(ok=False)
        self.assertFalse((project / "private").exists())

    def test_task_and_duplicate_stop(self):
        self.setup_cli("--metrics", "local")
        def invoke(*args, event=None):
            subprocess.run([sys.executable, "-I", str(ROOT / "scripts/metrics.py"), *args],
                           env=self.env, cwd=self.home, text=True, input=json.dumps(event),
                           check=True, capture_output=True)
        invoke("task", "checked", "--skill", "aih-recall", "--error", "quota")
        for _ in range(2):
            invoke("hook", "codex", "ai-harness-managed",
                   event=dict(hook_event_name="Stop", session_id="s", turn_id="t"))
        rows = [json.loads(p.read_text()) for p in (self.data / "events").glob("*.json")]
        self.assertEqual(len(rows), 2)
        task = next(x for x in rows if x["kind"] == "task")
        self.assertEqual(set(task), {"kind", "at", "error", "status", "revision", "skill"})
        self.assertEqual((task["skill"], task["error"]), ("recall", "quota"))
