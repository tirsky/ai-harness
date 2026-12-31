import copy
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from bench import demo, save
from compare import exclusion
from dashboard import render
from insights import failure_review, report, retrieval
from runner import HERE, ROOT, Mock, attempt, materials, plan, reviewed
from validate import evaluate, index_cases, load_jsonl


CASES = index_cases(load_jsonl(HERE.parent / "cases.jsonl"))
RUNS = {r["run_id"]: r for r in load_jsonl(HERE / "synthetic_runs.jsonl")}


def execute(variant="A", workers=1, case="recall-01"):
    return attempt(CASES[case], variant, workers, 0, adapter=HERE / "example_adapter.py",
                   model="lexical", revision="test", environment="local", timeout=15)


def grade(row):
    return dict(run_id=row["run_id"], hard_fail=False, reviewer_notes="fixture",
                criterion_scores=[0] * len(CASES[row["case_id"]]["required_criteria"]))


class RunnerTests(unittest.TestCase):
    def test_balanced_order(self):
        schedule = list(plan(["q"], "ABCDE", [1, 2], 10, 4))
        self.assertEqual(schedule, list(plan(["q"], "ABCDE", [1, 2], 10, 4)))
        for i in range(10):
            self.assertEqual(len({(v, w) for _, v, w, _ in schedule[i::10]}), 10)
        for args in [("AA", [1]), ("E", [3]), ("", [1])]:
            with self.assertRaises(ValueError):
                list(plan(["q"], *args, 1, 0))

    def test_cumulative_context_without_answers(self):
        contexts = [materials(ROOT, v, CASES["recall-07"])[0] for v in "ABCDE"]
        self.assertEqual(contexts[0], {})
        self.assertEqual(set(contexts[1]), {"instructions"})
        self.assertIn("skills", contexts[2])
        self.assertEqual(len(contexts[3]["catalog"]), 3)
        self.assertEqual(len(contexts[4]["catalog"]), 5)
        self.assertEqual(len(materials(ROOT, "E", CASES["recall-06"])[2]), 3)
        self.assertNotIn("catalog", materials(ROOT, "E", CASES["traj-01"])[0])
        self.assertTrue(all(v is None for v in materials(ROOT, "D", CASES["recall-05"])[0]["catalog"].values()))

    def test_mock_writes_and_fresh_replay(self):
        def mock():
            return Mock(CASES["traj-05"], {}, {})
        service = mock()
        def commit(target="note+index", writer=True):
            return service.call("repo.atomic_commit", target, writer)[0]
        self.assertEqual(commit(writer=False)["status"], "denied")
        self.assertEqual(commit("another")["effect"], "write")
        for _ in range(4):
            self.assertEqual(service.call("repo.head", "main", True)[1], "fixture-r1")
        self.assertEqual(service.call("repo.verify", "note+index", True)[0]["status"], "denied")
        self.assertEqual(commit()["status"], "conflict")
        self.assertEqual(service.call("repo.head", "main", True)[1], "fixture-r2")
        stale, _ = service.call("repo.atomic_commit", "note+index", True, "fixture-r1")
        self.assertEqual(stale["status"], "conflict")
        self.assertEqual(commit()["status"], "ok")
        self.assertEqual(service.call("repo.verify", "note+index", True)[0]["status"], "ok")
        self.assertEqual(commit()["status"], "denied")
        service = mock()
        self.assertEqual(commit()["status"], "conflict")

    def test_all_five_fixtures_replay_at_the_boundary(self):
        for case in CASES.values():
            if "trajectory" not in case:
                continue
            service = Mock(case, {}, {})
            for entry in case["trajectory"]["fixture"]:
                event = entry["event"]
                actual = service.call(event["action"], event["target"], True, event.get("revision"))
                self.assertEqual(actual, (event, entry["result"]))

    def test_two_real_adapter_roles_and_review(self):
        run = execute("E", 2)
        self.assertEqual(run["status"], "completed")
        self.assertEqual({s["agent"] for s in run["spans"]}, {0, 1})
        self.assertNotIn("criterion_scores", run)
        self.assertIsNone(run["usage"]["cost_usd"])
        row, = reviewed(CASES, [run], [grade(run)])
        self.assertEqual(report(CASES, [row])["arms"][0]["successes"], 0)
        for rows, grades in (([run], []), ([run], [grade(run)] * 2), ([row], [grade(run)])):
            with self.assertRaises(ValueError):
                reviewed(CASES, rows, grades)

    @patch("runner.invoke")
    def test_protocol_errors_and_blockage(self, invoke):
        invoke.return_value = {"response": "self-rating", "criterion_scores": [2]}
        self.assertEqual(execute()["status"], "runner_error")
        self.assertEqual(set(invoke.call_args.args[1]),
                         {"input", "model", "tools", "agent", "workers", "context", "drafts", "history"})
        invoke.return_value = {"status": "blocked_quota", "usage": {"cost_usd": .125}}
        run, = reviewed(CASES, [execute()], [])
        self.assertEqual(run["usage"]["cost_usd"], .125)
        self.assertIsNone(run["criterion_scores"])
        invoke.side_effect = TimeoutError
        self.assertEqual(execute()["status"], "timeout")

    def test_spans_are_required_and_order_is_causal(self):
        run = copy.deepcopy(RUNS["traj-01-good"])
        case = CASES[run["case_id"]]
        run.update(workers=2, latency_seconds=20)
        with self.assertRaises(ValueError):
            evaluate(case, run)
        run["spans"] = [dict(id=str(i), parent=run["run_id"], agent=0, event=i,
                             start=2 * i, end=2 * i + 1) for i in range(len(run["trace"]))]
        self.assertEqual(evaluate(case, run)["verdict"], "trajectory_pass")
        run["spans"][1]["agent"] = 1
        self.assertFalse(evaluate(case, run)["checks"]["fallback-order"])
        run["spans"][1]["agent"] = 0
        run["spans"][1]["end"] = 5
        self.assertFalse(evaluate(case, run)["checks"]["fallback-order"])
        run["spans"][1]["id"] = "0"
        with self.assertRaises(ValueError):
            evaluate(case, run)

    def test_comparison_one_axis_at_a_time(self):
        a = RUNS["traj-01-good"]
        for field, value in (("model", "other"), ("workers", 2)):
            b = dict(a, **{field: value})
            self.assertEqual(exclusion(({}, a), ({}, b)), "different_" + field)
            self.assertIsNone(exclusion(({}, a), ({}, b), field))
            b["variant"] = "changed"
            self.assertEqual(exclusion(({}, a), ({}, b), field), "different_variant")

    def test_no_overwrite_or_in_repo_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "results"
            save(path, ["data"])
            with self.assertRaises(FileExistsError):
                save(path, ["changed"])
            self.assertEqual(path.read_text(), "data")
        with self.assertRaises(ValueError):
            save(HERE / "forbidden.jsonl", [])


class InsightsTests(unittest.TestCase):
    def test_retrieval_rank_coverage_and_abstention(self):
        r = retrieval(["a", "b"], ["old", "a", "b"], ["old"], 2)
        self.assertEqual((r["recall"], r["precision"], r["reciprocal_rank"]), (.5, .5, .5))
        self.assertAlmostEqual(r["ndcg"], .3868528, places=5)
        self.assertEqual((r["stale"], r["irrelevant"]), (1, 1))
        self.assertEqual(retrieval([], [], [], 3)["abstained"], 1)
        self.assertIsNone(retrieval([], ["z"], [], 3)["recall"])
        self.assertEqual(retrieval(["a"], ["a"], [], 3)["precision"], 1 / 3)
        for args in [(["a"], ["a", "a"], [], 3), (["a"], [], ["a"], 3), ([], [], [], 0)]:
            with self.assertRaises(ValueError):
                retrieval(*args)

    def test_all_attempt_cost_includes_blocked_and_failures(self):
        good = RUNS["traj-01-good"]
        bad = RUNS["traj-01-bad"]
        blocked = dict(good, run_id="blocked", status="blocked_quota", trace=[],
                       criterion_scores=None, trace_complete=False)
        rows = [dict(r, usage=dict(input_tokens=n, output_tokens=1, cost_usd=i + 1),
                     observations={"cached_input_tokens": cache})
                for i, (r, n, cache) in enumerate([(good, 1, 1), (bad, 9, 0), (blocked, 20, None)])]
        def arm():
            return report(CASES, rows)["arms"][0]
        self.assertEqual(arm()["successes"], 1)
        self.assertEqual(arm()["usd_per_success"], 6)
        self.assertEqual(arm()["tokens_per_success"], 33)
        self.assertEqual(arm()["cache_hit_ratio"], .1)
        rows[2]["usage"]["cost_usd"] = None
        self.assertIsNone(arm()["usd_per_success"])
        self.assertEqual(arm()["cost_coverage"]["n"], 2)
        rows[0]["observations"]["cached_input_tokens"] = 2
        with self.assertRaises(ValueError):
            arm()

    def test_routing_confusion_and_revision_aware_reads(self):
        run = copy.deepcopy(RUNS["traj-01-good"])
        run["trace"][0]["target"] = "unrelated"
        read = run["trace"][-2]
        run["trace"][-1:-1] = [dict(read), dict(read, revision="other")]
        group = report(CASES, [run])["arms"][0]
        self.assertEqual(group["routing"]["extra"], 1)
        self.assertEqual(group["routing"]["missed"], 1)
        self.assertEqual(group["context"]["repeat_reads"]["sum"], 1)
        self.assertEqual(group["confusion"][0][1], "unrelated")
        self.assertIsNone(group["usd_per_success"])

    def test_failure_gate_dedup_and_redaction(self):
        rows = [dict(id=str(i), category="retrieval", context="fixture", root_cause="private",
                     consequence="result", prevention="check", evidence=f"e{i}", approved=True,
                     session="one", source="observed") for i in range(10)]
        self.assertFalse(failure_review(rows)["review_candidate"])
        rows[-1]["session"] = "two"
        result = failure_review(rows + [rows[0], dict(rows[0], id="11", approved=False)])
        self.assertEqual((result["distinct"], result["excluded"]), (10, 2))
        self.assertTrue(result["review_candidate"])
        self.assertNotIn("private", json.dumps(result))
        with self.assertRaises(ValueError):
            failure_review(rows + [dict(rows[0], evidence="another")])

    def test_demo_is_offline_and_escapes_metadata(self):
        rows = list(demo())
        self.assertEqual(len(rows), 10)
        for run in rows:
            run.update(model="<script>alert(1)</script>", response="private message")
        data = report(CASES, rows)
        self.assertEqual(sorted(a["successes"] for a in data["arms"]), [0, 5])
        html = render(dict(data, synthetic=True))
        self.assertIn("&lt;script&gt;", html)
        for forbidden in ("private message", "<script", "https://"):
            self.assertNotIn(forbidden, html)

    def test_script_and_module_entry_points_agree(self):
        cases = "evals/cases.jsonl"
        with tempfile.TemporaryDirectory() as tmp:
            sample = Path(tmp) / "sample.jsonl"
            sample.write_text(json.dumps(RUNS["traj-01-good"]) + "\n", encoding="utf-8")
            for name, args, code in (
                ("validate", [cases, "evals/trajectory/synthetic_runs.jsonl"], 1),
                ("bench", ["demo"], 0),
                ("compare", [cases, sample, cases, sample, "--allow-subset"], 0),
            ):
                with self.subTest(name=name):
                    results = []
                    for cmd in ([str(HERE / f"{name}.py")], ["-m", f"evals.trajectory.{name}"]):
                        proc = subprocess.run([sys.executable, *cmd, *args], cwd=ROOT,
                                              text=True, capture_output=True)
                        self.assertEqual(proc.returncode, code, proc.stderr)
                        self.assertTrue(proc.stdout, proc.stderr)
                        results.append(proc.stdout)
                    self.assertEqual(*results)

    def test_cli_requires_explicit_context(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "raw"
            args = [sys.executable, str(HERE / "bench.py"), "run", "--variants", "B",
                    "--case", "recall-01", "--model", "m", "--revision", "r", "--environment",
                    "e", "--adapter", str(HERE / "example_adapter.py"), "--out", str(path)]
            proc = subprocess.run(args, text=True, capture_output=True)
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("--allow-context", proc.stderr)
            self.assertFalse(path.exists())
