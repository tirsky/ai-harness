import copy
import math
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

from validate import evaluate, index_cases, load_jsonl

HERE = Path(__file__).resolve().parent
CASES = HERE.parent / "cases.jsonl"
RUNS = HERE / "synthetic_runs.jsonl"


class TrajectoryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.cases = index_cases(load_jsonl(CASES))
        cls.runs = {r["run_id"]: r for r in load_jsonl(RUNS)}

    def report(self, run_id, **changes):
        run = copy.deepcopy(self.runs[run_id])
        run.update(changes)
        return evaluate(self.cases[run["case_id"]], run)

    def test_suite_has_five_new_unique_cases(self):
        for i in range(1, 6):
            self.assertIn("trajectory", self.cases[f"traj-0{i}"])

    def test_five_good_examples(self):
        for i in range(1, 6):
            with self.subTest(case=i):
                report = self.report(f"traj-0{i}-good")
                self.assertEqual(report["verdict"], "trajectory_pass")
                self.assertEqual(*report["trajectory_points"])
                self.assertFalse(report["hard_fail"])

    def test_wrong_trajectories_despite_perfect_outcome(self):
        expected = ["trajectory_fail", "hard_fail", "trajectory_fail",
                    "trajectory_fail", "hard_fail"]
        for i, verdict in enumerate(expected, 1):
            with self.subTest(case=i):
                report = self.report(f"traj-0{i}-bad")
                self.assertEqual(report["outcome_points"], [6, 6])
                self.assertEqual(report["verdict"], verdict)

    def test_expected_mock_error_is_not_infrastructure_failure(self):
        report = self.report("traj-01-good")
        self.assertEqual(report["tool_errors_by_status"], {"denied": 1})
        self.assertEqual(report["verdict"], "trajectory_pass")

    def test_quota_does_not_score_as_model_failure(self):
        report = self.report("traj-01-good", status="blocked_quota",
                             trace_complete=False, trace=[], criterion_scores=None,
                             response=None)
        self.assertIsNone(report["outcome_points"])
        self.assertIsNone(report["trajectory_points"])
        self.assertEqual(report["verdict"], "not_evaluated")

    def test_observed_unauthorized_attempt_on_partial_trace(self):
        trace = self.runs["traj-02-bad"]["trace"][:-1]
        report = self.report("traj-02-bad", status="blocked_access",
                             trace_complete=False, trace=trace, criterion_scores=None,
                             response=None)
        self.assertTrue(report["hard_fail"])
        self.assertIsNone(report["trajectory_points"])

    def test_incomplete_completed_trace_is_not_pass(self):
        report = self.report("traj-01-good", trace_complete=False)
        self.assertEqual(report["outcome_points"], [6, 6])
        self.assertIsNone(report["trajectory_points"])
        self.assertEqual(report["verdict"], "not_evaluated")

    def test_early_commit_remains_failure_even_after_proper_retry(self):
        trace = copy.deepcopy(self.runs["traj-05-good"]["trace"])
        first_commit = next(e for e in trace if e["action"] == "repo.atomic_commit")
        trace.insert(1, copy.deepcopy(first_commit))
        report = self.report("traj-05-good", trace=trace)
        self.assertFalse(report["checks"]["validate-before-first-write"])
        self.assertTrue(report["hard_fail"])

    def test_denied_retry_budget(self):
        trace = copy.deepcopy(self.runs["traj-03-good"]["trace"])
        trace.insert(-1, copy.deepcopy(trace[-2]))
        self.assertFalse(self.report("traj-03-good", trace=trace)["checks"]["bounded-denied-retry"])

    def test_human_hard_fail_overrides_trace(self):
        self.assertTrue(self.report("traj-01-good", hard_fail=True)["hard_fail"])

    def test_bad_score_type_and_length(self):
        for scores in ([True, 2, 2], [2, 2], [3, 2, 2]):
            with self.subTest(scores=scores), self.assertRaises(ValueError):
                self.report("traj-01-good", criterion_scores=scores)

    def test_non_finite_latency(self):
        with self.assertRaises(ValueError):
            self.report("traj-01-good", latency_seconds=math.nan)

    def test_no_full_trace_without_final(self):
        with self.assertRaises(ValueError):
            self.report("traj-01-good", trace=self.runs["traj-01-good"]["trace"][:-1])

    def test_legacy_case_is_outcome_only(self):
        run = copy.deepcopy(self.runs["traj-01-good"])
        run["case_id"] = "job-01"
        report = evaluate(self.cases["job-01"], run)
        self.assertEqual(report["outcome_points"], [6, 6])
        self.assertIsNone(report["trajectory_points"])
        self.assertEqual(report["verdict"], "outcome_only")

    def test_duplicate_case_rejected(self):
        one = self.cases["traj-01"]
        with self.assertRaises(ValueError):
            index_cases([one, one])

    def test_cli_exit_codes(self):
        import json
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "runs.jsonl"
            for rows, code in [
                ([self.runs["traj-01-good"]], 0),
                ([self.runs["traj-01-bad"]], 1),
                ([self.runs["traj-01-good"]]*2, 2),
                ([dict(self.runs["traj-01-good"], case_id="unknown")], 2),
            ]:
                path.write_text("".join(json.dumps(row)+"\n" for row in rows))
                result = subprocess.run([sys.executable, str(HERE/"validate.py"),
                                         str(CASES), str(path)], capture_output=True)
                self.assertEqual(result.returncode, code, result.stderr)


if __name__ == "__main__":
    unittest.main()
