import contextlib
import io
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))
sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import run_benchmark
from perimeter_probe_harness.models.mock_adapter import MockModel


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
