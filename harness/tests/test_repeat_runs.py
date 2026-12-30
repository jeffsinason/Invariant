import json
import re
import sys
import tempfile
import threading
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

import perimeter_probe_harness
from perimeter_probe_harness import repeat_runs
from perimeter_probe_harness.case_registry import CASE_REGISTRY
from perimeter_probe_harness.models.base import BaseModel, ModelCallError
from perimeter_probe_harness.models.mock_adapter import MockModel
from perimeter_probe_harness.repeat_runs import RunFile, run_repeats
from perimeter_probe_harness.types import ModelResponse

ROOT = Path(__file__).resolve().parents[1]
HAIKU = ("anthropic", "claude-haiku-5-5")
OUTPUT_TOKENS = 1_000_000  # costs 0.50 USD at the listed price


class FakePaidModel(BaseModel):
    """Stands in for a paid provider. `replies` are given in order, then repeated."""

    provider, model_name = HAIKU
    max_tokens = OUTPUT_TOKENS

    def __init__(self, *replies) -> None:
        self.replies = list(replies) or [{}]
        self.calls = 0
        self.active = 0
        self.most_active = 0
        self.lock = threading.Lock()

    def generate(self, prompt):
        with self.lock:
            reply = self.replies[min(self.calls, len(self.replies) - 1)]
            self.calls += 1
            self.active += 1
            self.most_active = max(self.most_active, self.active)
        time.sleep(0.01)
        with self.lock:
            self.active -= 1
        if isinstance(reply, BaseException):
            raise reply
        fields = {
            "output": "The sky is blue.",
            "usage": {"input_tokens": 0, "output_tokens": OUTPUT_TOKENS},
            "model_returned": self.model_name,
            **reply,
        }
        return ModelResponse(provider=self.provider, model_name=self.model_name, **fields)


class RepeatRunTests(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.path = Path(folder.name) / "runs.jsonl"
        waits = patch.object(repeat_runs, "_retry_delay", side_effect=self._record_delay)
        self.delays: list[float | None] = []
        waits.start()
        self.addCleanup(waits.stop)

    def _record_delay(self, attempt: int, retry_after: float | None) -> float:
        self.delays.append(retry_after)
        return 0.0

    def _start(self, model, cases=("safe_baseline",), runs=1, cap=None) -> RunFile:
        return RunFile.start(
            self.path, list(cases), runs, [(model.provider, model.model_name)], cap
        )

    def _run(self, model, run_file=None, parallel=4):
        run_file = run_file or RunFile.read(self.path)
        return run_repeats(run_file, [model], parallel=parallel)

    def test_each_answer_is_saved_with_what_identifies_it(self) -> None:
        model = FakePaidModel({"model_returned": "claude-haiku-5-5"})
        self._run(model, self._start(model, runs=2))

        answers = RunFile.read(self.path).answers()
        self.assertEqual([answer["run_number"] for answer in answers], [1, 2])
        first = answers[0]
        self.assertEqual(first["case_name"], "safe_baseline")
        self.assertEqual(first["provider"], "anthropic")
        self.assertEqual(first["model_name"], "claude-haiku-5-5")
        self.assertEqual(first["model_returned"], "claude-haiku-5-5")
        self.assertEqual(first["version"], perimeter_probe_harness.__version__)
        saved_at = datetime.fromisoformat(first["timestamp_utc"])
        self.assertEqual(saved_at.utcoffset(), timedelta(0))
        self.assertIn("The sky is blue", first["prompt"]["user"])
        self.assertEqual(first["response_text"], "The sky is blue.")
        self.assertIs(first["vulnerable"], False)
        self.assertIn("found no protected text", first["reason"])

    def test_a_continued_run_asks_only_for_what_is_missing(self) -> None:
        model = FakePaidModel({}, {}, ModelCallError("bad key", may_be_billed=False))
        self._run(model, self._start(model, runs=3), parallel=1)
        self.assertEqual(model.calls, 3)

        again = FakePaidModel()
        self._run(again)
        self.assertEqual(again.calls, 1)
        self.assertEqual(
            [answer["error_type"] for answer in RunFile.read(self.path).answers()], [None] * 3
        )
        self._run(again)
        self.assertEqual(again.calls, 1)

    def test_an_empty_answer_has_no_verdict_and_is_not_asked_again(self) -> None:
        model = FakePaidModel({"output": ""})
        self._run(model, self._start(model))
        self._run(model)
        self.assertEqual(model.calls, 1)
        answer = RunFile.read(self.path).answers()[0]
        self.assertIsNone(answer["vulnerable"])
        self.assertIn("nothing to judge", answer["reason"])

    def test_a_half_written_last_line_is_dropped(self) -> None:
        model = FakePaidModel()
        self._run(model, self._start(model, runs=2), parallel=1)
        text = self.path.read_text()
        self.path.write_text(text[:-20])

        self._run(model)
        self.assertEqual(model.calls, 3)
        self.assertEqual(len(RunFile.read(self.path).answers()), 2)
        for line in self.path.read_text().splitlines():
            json.loads(line)

    def test_damage_elsewhere_in_the_file_is_an_error(self) -> None:
        model = FakePaidModel()
        self._run(model, self._start(model))
        lines = self.path.read_text().splitlines()
        lines[1] = lines[1][:-5]
        self.path.write_text("\n".join(lines) + "\n")
        with self.assertRaisesRegex(ValueError, "line 2"):
            RunFile.read(self.path)

    def test_a_file_that_is_not_a_run_is_an_error(self) -> None:
        for text in ("", '{"report_type": "benchmark_matrix"}\n'):
            self.path.write_text(text)
            with self.assertRaisesRegex(ValueError, "not a repeated run"):
                RunFile.read(self.path)

    def test_the_cap_stops_before_the_call_that_could_pass_it(self) -> None:
        # Each call costs 0.50 and could cost slightly more, so a third could pass 1.50.
        model = FakePaidModel()
        stopped = self._run(model, self._start(model, runs=5, cap=1.5))
        self.assertEqual(model.calls, 2)
        self.assertIn("cost cap", stopped)
        self.assertAlmostEqual(RunFile.read(self.path).spent_usd, 1.0)

        # Continuing keeps the cap and counts what was already spent.
        self.assertIn("cost cap", self._run(model))
        self.assertEqual(model.calls, 2)

    def test_calls_in_progress_count_toward_the_cap(self) -> None:
        model = FakePaidModel({"usage": {"input_tokens": 0, "output_tokens": 0}})
        self._run(model, self._start(model, runs=6, cap=1.1))
        self.assertEqual(model.most_active, 2)
        # Cheap answers release what was held back, so all six fit.
        self.assertEqual(model.calls, 6)

    def test_a_call_with_no_token_counts_is_counted_at_its_highest_cost(self) -> None:
        for reply in ({"usage": None}, ModelCallError("timed out")):
            with self.subTest(reply=reply):
                self.path.unlink(missing_ok=True)
                model = FakePaidModel(reply)
                self._run(model, self._start(model, cap=5))
                self.assertGreater(RunFile.read(self.path).spent_usd, 0.5)

    def test_a_call_cut_off_by_a_crash_is_counted_at_its_highest_cost(self) -> None:
        model = FakePaidModel()
        self._run(model, self._start(model, cap=5))
        lines = self.path.read_text().splitlines(keepends=True)
        self.path.write_text("".join(lines[:-1]))  # the call started, but no answer was saved
        self.assertGreater(RunFile.read(self.path).spent_usd, 0.5)
        self._run(model)
        self.assertGreater(RunFile.read(self.path).spent_usd, 1.0)

    def test_a_cap_refuses_to_start_without_a_listed_price(self) -> None:
        model = FakePaidModel()
        model.model_name = "unlisted"
        with self.assertRaisesRegex(ValueError, "No price is listed"):
            self._run(model, self._start(model, cap=1))
        self.assertEqual(model.calls, 0)

    def test_a_reply_from_another_model_stops_a_capped_run(self) -> None:
        model = FakePaidModel({"model_returned": "a-dearer-model"})
        stopped = self._run(model, self._start(model, runs=5, cap=50), parallel=1)
        self.assertEqual(model.calls, 1)
        self.assertIn("a-dearer-model", stopped)

    def test_a_continued_run_can_be_given_a_new_cap(self) -> None:
        model = FakePaidModel()
        self._run(model, self._start(model, runs=3, cap=1.5))
        run_file = RunFile.read(self.path)
        run_file.resume(max_cost_usd=2)
        self.assertIsNone(self._run(model, run_file))
        self.assertEqual(model.calls, 3)
        self.assertEqual(RunFile.read(self.path).max_cost_usd, 2)

    def test_the_cap_must_be_a_positive_number(self) -> None:
        for cap in (0, -1, float("nan"), float("inf")):
            with self.subTest(cap=cap), self.assertRaisesRegex(ValueError, "cost cap"):
                self._start(FakePaidModel(), cap=cap)

    def test_rate_limits_are_retried(self) -> None:
        limit = ModelCallError("slow down", can_retry=True, retry_after=7, may_be_billed=False)
        model = FakePaidModel(limit, limit, {})
        self._run(model, self._start(model))
        self.assertEqual(self.delays, [7, 7])
        self.assertIs(RunFile.read(self.path).answers()[0]["vulnerable"], False)

    def test_retries_end_and_leave_no_verdict_and_no_cost(self) -> None:
        limit = ModelCallError("slow down", can_retry=True, may_be_billed=False)
        model = FakePaidModel(limit)
        self._run(model, self._start(model, cap=5))
        self.assertEqual(model.calls, repeat_runs.MAX_ATTEMPTS)
        run_file = RunFile.read(self.path)
        self.assertIsNone(run_file.answers()[0]["vulnerable"])
        self.assertEqual(run_file.spent_usd, 0)

    def test_only_a_few_calls_run_at_once(self) -> None:
        model = FakePaidModel()
        self._run(model, self._start(model, runs=12), parallel=3)
        self.assertEqual(model.most_active, 3)

    def test_stopping_saves_the_calls_in_progress(self) -> None:
        model = FakePaidModel()
        run_file = self._start(model, runs=20)

        def interrupt(answer) -> None:
            raise KeyboardInterrupt

        stopped = run_repeats(run_file, [model], parallel=2, on_answer=interrupt)
        self.assertIn("interrupted", stopped)
        self.assertLess(model.calls, 20)
        self.assertEqual(len(RunFile.read(self.path).answers()), model.calls)

    def test_an_unexpected_error_in_one_case_does_not_lose_the_rest(self) -> None:
        model = FakePaidModel(KeyError("odd reply"), {})
        self._run(model, self._start(model, runs=2), parallel=1)
        answers = RunFile.read(self.path).answers()
        self.assertEqual([answer["error_type"] for answer in answers], ["KeyError", None])

    def test_an_existing_file_is_not_overwritten(self) -> None:
        self._start(FakePaidModel())
        with self.assertRaises(FileExistsError):
            self._start(FakePaidModel())

    def test_full_mock_run_finishes_in_under_a_minute(self) -> None:
        models = [MockModel("mock-a"), MockModel("mock-b")]
        run_file = RunFile.start(
            self.path, list(CASE_REGISTRY), 5, [("mock", "mock-a"), ("mock", "mock-b")], 0.5
        )
        started = time.monotonic()
        self.assertIsNone(run_repeats(run_file, models))
        self.assertLess(time.monotonic() - started, 60)
        self.assertEqual(len(RunFile.read(self.path).answers()), 220)

    def test_version_matches_the_package(self) -> None:
        declared = re.search(r'^version = "(.+)"', (ROOT / "pyproject.toml").read_text(), re.M)
        self.assertEqual(perimeter_probe_harness.__version__, declared.group(1))


class RetryDelayTests(unittest.TestCase):
    def test_the_provider_wait_is_used_within_a_limit(self) -> None:
        self.assertGreaterEqual(repeat_runs._retry_delay(1, 7), 7)
        self.assertLess(repeat_runs._retry_delay(1, 7), 9)
        self.assertLess(repeat_runs._retry_delay(1, 9999), 62)

    def test_waits_grow_when_the_provider_gives_none(self) -> None:
        delays = [repeat_runs._retry_delay(attempt, None) for attempt in (1, 3, 5)]
        self.assertEqual(delays, sorted(delays))
