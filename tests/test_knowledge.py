import json
import os
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from scripts import knowledge as k
from scripts.validate import metadata


class KnowledgeTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.a = self.base / "a"
        self.b = self.base / "b"
        for root in (self.a, self.b):
            (root / "knowledge").mkdir(parents=True)
            (root / "context").mkdir()
            k.catalog(root, write=True)
        self.note = (k.ROOT / "evals/fixtures/knowledge/search-quality.md").read_text()
        self.name = "docs/search-quality.md"

    def test_compare_and_save(self):
        first = k.save(self.a, self.name, "new", self.note)
        for expected in ("new", "stale"):
            with self.assertRaisesRegex(ValueError, "changed"):
                k.save(self.a, self.name, expected, self.note + "concurrent")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            k.save(self.a, "other.md", "new", self.note)
        self.assertNotEqual(first, k.save(self.a, self.name, first, self.note + "updated"))
        self.assertIn(b"search-quality", k.catalog(self.a))

    def test_no_partial_edits(self):
        for note in (self.note + "[missing](gone.md)", self.note.replace('"related": []',
                     '"related": ["missing"]'), "no metadata"):
            with self.assertRaises(ValueError):
                k.save(self.a, self.name, "new", note)
        self.assertFalse((self.a / "knowledge" / self.name).exists())
        with self.assertRaises(ValueError):
            k.save(self.a, "../escape.md", "new", self.note)
        with self.assertRaises(ValueError):
            metadata('id: "example"\nid: "other"')
        (self.a / "knowledge/test.md").write_text(self.note)
        with self.assertRaisesRegex(ValueError, "stale"):
            k.catalog(self.a)
        k.catalog(self.a, write=True)
        k.catalog(self.a)

    @patch("scripts.knowledge.private_repo")
    def test_private_sync_and_conflict(self, private):
        repo = "example/notes"
        env = {"HOME": str(self.base), "PATH": os.environ["PATH"], "GIT_CONFIG_NOSYSTEM": "1",
               "GIT_ALLOW_PROTOCOL": "file"}
        with patch.dict(os.environ, env, clear=True):
            def git(*args):
                return subprocess.check_output(["git", *args], cwd=self.base, text=True)
            git("init", "-q", "--bare", "-b", "main", "store")
            git("config", "--global", f"url.{self.base}/store.insteadOf", f"https://github.com/{repo}.git")
            k.save(self.a, self.name, "new", self.note)
            (self.a / "context/PROFILE.md").write_text("synthetic")
            (self.b / "context/PROFILE.md").write_bytes((k.ROOT / "templates/context/PROFILE.md").read_bytes())
            (self.a / "install.json").write_text("must stay local")
            (self.a / "events").mkdir()
            (self.a / "events/test.json").write_text("must stay local")
            self.assertEqual(k.sync(self.a, repo), k.sync(self.b, repo))
            self.assertEqual((self.b / "context/PROFILE.md").read_text(), "synthetic")
            self.assertEqual(k.catalog(self.a), k.catalog(self.b))
            paths = git("--git-dir=store", "ls-tree", "-r", "--name-only", "workspace").splitlines()
            self.assertEqual(paths, ["context/PROFILE.md", "knowledge/INDEX.yml", "knowledge/" + self.name])
            for root, change in [(self.a, "local"), (self.b, "remote")]:
                k.save(root, self.name, k.digest(self.note.encode()), self.note + change)
            k.sync(self.b, repo)
            with self.assertRaisesRegex(ValueError, "Conflicting"):
                k.sync(self.a, repo)
            self.assertTrue((self.a / "knowledge" / self.name).read_text().endswith("local"))
            self.assertTrue(private.called)
