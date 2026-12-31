import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from compare import compare, load_arm
from validate import load_jsonl


HERE = Path(__file__).resolve().parent
CASES = HERE.parent / "cases.jsonl"


class ComparisonTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        self.runs = list(load_jsonl(HERE / "synthetic_runs.jsonl"))
        self.good = [r for r in self.runs if r["run_id"].endswith("-good")]
        self.bad = [r for r in self.runs if r["run_id"].endswith("-bad")]

    def write(self, name, rows):
        path = self.root / name
        path.write_text("".join(json.dumps(r) + "\n" for r in rows), encoding="utf-8")
        return path

    def paired(self, before, after, cases=CASES):
        return compare(load_arm(CASES, self.write("a", before)),
                       load_arm(cases, self.write("b", after)))

    def test_trace_regressions_even_at_perfect_outcome(self):
        r = self.paired(self.good, self.bad[::-1])
        self.assertEqual(r["matched"], 5)
        self.assertEqual(r["baseline"]["outcome_points"], r["candidate"]["outcome_points"])
        self.assertEqual(len(r["regressions"]), 5)
        self.assertEqual(len(r["candidate"]["hard_failures"]), 2)
        self.assertEqual(len(r["not_run_in_either"]), 38)

    def test_changed_case_is_excluded(self):
        for field in ("input", "skill", "required_criteria", "hard_fail_if", "trajectory"):
            cases = list(load_jsonl(CASES))
            case = next(c for c in cases if c["id"] == self.good[0]["case_id"])
            if field == "trajectory":
                case[field]["checks"][0]["id"] += "-changed"
            elif isinstance(case[field], list):
                case[field][0] += " changed"
            else:
                case[field] += " changed"
            r = self.paired(self.good, self.good, self.write("cases", cases))
            self.assertEqual(r["excluded"], {case["id"]: "changed_case"})

    def test_environment_and_model(self):
        for field in ("model", "environment_id", "prompt_revision", "tools_available"):
            run = self.good[0]
            value = ["extra"] + run[field] if field == "tools_available" else "other"
            r = self.paired([run], [dict(run, **{field: value})])
            self.assertEqual(r["matched"], 0)
            self.assertIsNone(r["candidate"]["outcome_points"])

    def test_partial_failure_remains_visible(self):
        first = dict(self.good[0], status="blocked_quota", criterion_scores=None,
                     trace_complete=False, trace=[], hard_fail=True)
        r = self.paired(self.good, [first, dict(self.good[1], trace_complete=False)])
        self.assertEqual(r["matched"], 0)
        self.assertEqual(r["candidate"]["hard_failures"], [first["case_id"]])
        self.assertEqual(r["candidate"]["statuses"]["blocked_quota"], 1)
        self.assertEqual(r["excluded"][first["case_id"]], "incomplete_run")
        self.assertEqual(r["excluded"][self.good[1]["case_id"]], "incomplete_trace")
        self.assertEqual(r["excluded"][self.good[2]["case_id"]], "missing_candidate")

    def test_incomplete_trace_cannot_silently_lose_a_success(self):
        case = next(c for c in load_jsonl(CASES) if "trajectory" not in c)
        row = dict(self.good[0], case_id=case["id"], trace=self.good[0]["trace"][-1:],
                   criterion_scores=[2] * len(case["required_criteria"]))
        partial = dict(row, trace_complete=False, trace=[])
        report = self.paired([row], [partial])
        self.assertEqual(report["baseline"]["successes"], 1)
        self.assertEqual(report["candidate"]["successes"], 0)
        self.assertTrue(report["regressions"][case["id"]]["lost_success"])
        self.assertEqual(self.paired([partial], [partial])["matched"], 1)

    def test_paired_usage_only(self):
        first, second = self.good[:2]
        a = [dict(row, usage=dict(row["usage"], input_tokens=10)) for row in (first, second)]
        b = [dict(first, usage=dict(first["usage"], input_tokens=0)), second]
        r = self.paired(a, b)["paired_usage"]
        self.assertEqual(r["input_tokens"], {"pairs": 1, "baseline": 10, "candidate": 0})
        self.assertIsNone(r["cost_usd"]["baseline"])

    def test_outcome_drop(self):
        a = self.good[0]
        b = dict(a, instruction_revision="new", variant="candidate",
                 criterion_scores=[0] * len(a["criterion_scores"]))
        r = self.paired([a], [b])
        self.assertLess(r["regressions"][a["case_id"]]["outcome_delta"], 0)

    def test_filter_repeated_arms(self):
        data = self.good + [dict(row, run_id="other-" + row["run_id"], repeat=1) for row in self.bad]
        path = self.write("all", data)
        a = load_arm(CASES, path, ("with-skill", "1", "0"))
        b = load_arm(CASES, path, ("with-skill", "1", "1"))
        self.assertEqual(compare(a, a)["matched"], 5)
        self.assertEqual(set(compare(a, b)["excluded"].values()), {"different_repeat"})

    def test_cli(self):
        for rows, code, options in (
            (self.good, 0, ["--allow-subset"]), (self.good, 1, []),
            (self.bad, 1, ["--allow-subset"]), (self.runs, 2, []), ([], 2, []),
        ):
            proc = subprocess.run([sys.executable, str(HERE / "compare.py"),
                                   str(CASES), str(self.write("a", self.good)),
                                   str(CASES), str(self.write("b", rows)), *options],
                                  capture_output=True, text=True)
            self.assertEqual(proc.returncode, code, proc.stderr)
            if code != 2:
                self.assertNotIn('"response"', proc.stdout)
                self.assertEqual(json.loads(proc.stdout)["matched"], 5)
