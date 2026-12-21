import json
import unittest
from pathlib import Path

from scripts.validate import validate
from scripts.knowledge import catalog

ROOT = Path(__file__).resolve().parents[1]


class FixtureTest(unittest.TestCase):
    def test_skills_and_notes(self):
        self.assertEqual(validate(), 43)
        catalog(ROOT / "evals/fixtures")
        cases = [json.loads(line) for line in (ROOT / "evals/cases.jsonl").read_text().splitlines()]
        self.assertEqual(len({c["id"] for c in cases}), len(cases))
        skills = {p.parent.name for p in (ROOT / "skills").glob("*/SKILL.md")}
        self.assertEqual({c["skill"] for c in cases}, skills)
        for skill in skills:
            text = (ROOT / "skills" / skill / "SKILL.md").read_text()
            self.assertTrue(text.startswith(f"---\nname: {skill}\ndescription: "))
        for case in cases:
            for key in case.get("expected_note_ids", []):
                if "trajectory" in case:
                    self.assertIn(key, json.dumps(case["trajectory"]["fixture"]))
                else:
                    path = ROOT / "evals/fixtures/knowledge" / f"{key}.md"
                    self.assertTrue(path.is_file() and path.read_text().strip(), case["id"])
