import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import readme


def release(tag, day, draft=False):
    return dict(tag_name=tag, id=day, draft=draft, published_at=f"2026-01-{day:02}T00:00:00Z")


class ReadmeTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.docs = [self.root / name for name in ("README.md", "README.ru.md")]
        for path in self.docs:
            path.write_bytes((readme.ROOT / path.name).read_bytes() + b"\nManual note.\n")
        (self.root / "evals").mkdir()
        self.cases = self.root / "evals/cases.jsonl"
        self.add_skill("aih-recall")
        self.releases = [release("v1-preview", 2), release("v2", 3, True), release("v0", 1)]

    def add_skill(self, name):
        folder = self.root / "skills" / name
        folder.mkdir(parents=True)
        (folder / "SKILL.md").write_text(f"---\nname: {name}\ndescription: Test\n---\nDemo")
        case = dict(id=name, skill=name, input="demo", required_criteria=["ok"], hard_fail_if=["bad"])
        with self.cases.open("a") as out:
            print(json.dumps(case), file=out)

    def test_sync_and_check(self):
        before = [p.read_bytes() for p in self.docs]
        self.assertEqual(readme.update(self.root, self.releases), ["README.md", "README.ru.md"])
        self.assertEqual(before, [p.read_bytes() for p in self.docs])
        self.add_skill("aih-example")
        with patch.dict(readme.EVENTS, codex=("DemoHook",)):
            readme.update(self.root, self.releases, write=True)
            self.assertEqual(readme.update(self.root, self.releases, write=True), [])
        for path, label in zip(self.docs, ("2 evaluation cases", "Сценарии проверки — 2")):
            text = path.read_text()
            self.assertIn(label, text)
            self.assertIn("/releases/tag/v1-preview)", text)
            self.assertIn("skills/aih-example/SKILL.md", text)
            self.assertIn("`DemoHook`", text)
            self.assertTrue(text.endswith("Manual note.\n"))

    def test_bad_markers_leave_both_files_untouched(self):
        for invalid in ("", "<!-- aih:skills -->" * 2, "<!-- aih:skills --><!-- aih:nested -->"):
            doc = self.docs[1]
            doc.write_text((readme.ROOT / doc.name).read_text().replace("<!-- aih:skills -->", invalid))
            before = [p.read_bytes() for p in self.docs]
            with self.assertRaises(ValueError):
                readme.update(self.root, self.releases, write=True)
            self.assertEqual(before, [p.read_bytes() for p in self.docs])

    def test_releases(self):
        self.assertEqual(readme.latest_release([]), f"[GitHub Releases]({readme.URL}/releases)")
        with self.assertRaises(ValueError):
            readme.latest_release([release("v1](bad)", 1)])
