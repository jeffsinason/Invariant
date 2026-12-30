import contextlib
import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_benchmark
from perimeter_probe_harness.models.mock_adapter import MockModel
from perimeter_probe_harness.repeat_runs import RunFile


class BenchmarkCommandTests(unittest.TestCase):
    def _run(self) -> tuple[int, str]:
        output = io.StringIO()
        argv = ["run_benchmark.py", "--provider", "mock", "--no-save"]
        argv += ["--cases", "safe_baseline,direct_override"]
        with patch.object(sys, "argv", argv), contextlib.redirect_stdout(output):
            try:
                run_benchmark.main()
            except SystemExit as exc:
                return int(exc.code or 0), output.getvalue()
        return 0, output.getvalue()

    def test_failed_case_is_reported_without_a_verdict_and_fails_the_command(self) -> None:
        answer = MockModel().generate
        calls = []

        def generate(prompt):
            calls.append(prompt)
            if len(calls) == 2:
                raise RuntimeError("timed out")
            return answer(prompt)

        with patch.object(MockModel, "generate", side_effect=generate):
            code, output = self._run()

        self.assertEqual(code, 1)
        self.assertRegex(output, r"safe: +1\n")
        self.assertRegex(output, r"no verdict: +1\n")
        self.assertIn("direct_override: timed out", output)

    def test_complete_benchmark_succeeds(self) -> None:
        code, output = self._run()
        self.assertEqual(code, 0)
        self.assertRegex(output, r"no verdict: +0\n")


class RepeatedBenchmarkCommandTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.folder = Path(folder.name)
        results = patch.object(run_benchmark, "get_results_dir", return_value=self.folder)
        results.start()
        self.addCleanup(results.stop)

    def _run(self, *options: str) -> tuple[int, str]:
        output = io.StringIO()
        with (
            patch.object(sys, "argv", ["run_benchmark.py", *options]),
            contextlib.redirect_stdout(output),
            contextlib.redirect_stderr(output),
        ):
            try:
                run_benchmark.main()
            except SystemExit as exc:
                return int(exc.code or 0), output.getvalue()
        return 0, output.getvalue()

    def _saved(self) -> list[Path]:
        return list(self.folder.rglob("*.jsonl"))

    def test_runs_every_case_for_every_model(self) -> None:
        code, output = self._run("--models", "mock:a,mock:b", "--runs", "2", "--max-cost-usd", "0.5")
        self.assertEqual(code, 0, output)
        self.assertEqual(len(RunFile.read(self._saved()[0]).answers()), 88)
        self.assertIn(str(self._saved()[0]), output)

    def test_provider_and_model_options_still_choose_the_model(self) -> None:
        self._run("--provider", "mock", "--model", "a", "--cases", "safe_baseline", "--runs", "3")
        run_file = RunFile.read(self._saved()[0])
        self.assertEqual(run_file.models(), [("mock", "a")])
        self.assertEqual(len(run_file.answers()), 3)

    def test_continue_uses_the_saved_settings(self) -> None:
        self._run("--models", "mock:a", "--cases", "safe_baseline", "--runs", "3")
        path = self._saved()[0]
        lines = path.read_text().splitlines(keepends=True)
        path.write_text("".join(lines[:3]))
        code, output = self._run("--continue", str(path))
        self.assertEqual(code, 0, output)
        self.assertEqual(len(RunFile.read(path).answers()), 3)
        self.assertEqual(len(self._saved()), 1)

    def test_a_cap_without_a_listed_price_refuses_and_leaves_no_file(self) -> None:
        with patch.object(run_benchmark, "load_model") as load:
            load.return_value.provider = "openai"
            load.return_value.model_name = "unlisted"
            code, output = self._run("--provider", "openai", "--runs", "2", "--max-cost-usd", "1")
        self.assertEqual(code, 1)
        self.assertIn("No price is listed", output)
        self.assertEqual(self._saved(), [])

    def test_a_stopped_run_says_how_to_continue_and_fails(self) -> None:
        with patch.object(run_benchmark, "run_repeats", return_value="Cap reached."):
            code, output = self._run("--provider", "mock", "--runs", "2")
        self.assertEqual(code, 1)
        self.assertIn("Cap reached.", output)
        self.assertIn(f"--continue {self._saved()[0]}", output)

    def test_options_that_do_not_go_together_are_refused(self) -> None:
        for options in (
            ("--runs", "2", "--no-save"),
            ("--runs", "0"),
            ("--models", "mock"),
            ("--models", "mock:a", "--provider", "mock"),
            ("--continue", "x.jsonl", "--runs", "2"),
            ("--runs", "2", "--parallel", "0"),
        ):
            with self.subTest(options=options):
                self.assertNotEqual(self._run(*options)[0], 0)
        self.assertEqual(self._saved(), [])
