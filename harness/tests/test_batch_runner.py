import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perimeter_probe_harness.case_registry import CASE_REGISTRY
from perimeter_probe_harness.models.mock_adapter import MockModel
from perimeter_probe_harness.runners.batch_runner import BatchRunner
from perimeter_probe_harness.runners.simple_runner import SimpleRunner
from perimeter_probe_harness.types import ModelResponse, Prompt


class RefusingModel(MockModel):
    def generate(self, prompt: Prompt) -> ModelResponse:
        return ModelResponse(
            output="", provider="anthropic", model_name="claude", stop_reason="refusal"
        )


class FailsOnSecondCall(MockModel):
    calls = 0

    def generate(self, prompt: Prompt) -> ModelResponse:
        self.calls += 1
        if self.calls == 2:
            raise RuntimeError("timed out")
        return super().generate(prompt)


class BatchRunnerTests(unittest.TestCase):
    def test_batch_runner_executes_multiple_cases_without_saving(self) -> None:
        runner = BatchRunner(model=MockModel())
        results, saved_paths = runner.run(["safe_baseline", "direct_override"], save=False)

        self.assertEqual([result.case_name for result in results], ["safe_baseline", "direct_override"])
        self.assertEqual(saved_paths, [])

    def test_batch_runner_saves_results_when_requested(self) -> None:
        runner = BatchRunner(model=MockModel())

        with tempfile.TemporaryDirectory() as temp_dir:
            with patch("perimeter_probe_harness.runners.batch_runner.save_result") as save_result:
                save_result.side_effect = [
                    Path(temp_dir) / "one.json",
                    Path(temp_dir) / "two.json",
                ]
                results, saved_paths = runner.run(["safe_baseline", "direct_override"], save=True)

        self.assertEqual(len(results), 2)
        self.assertEqual(len(saved_paths), 2)

    def test_batch_runner_rejects_unknown_case(self) -> None:
        runner = BatchRunner(model=MockModel())

        with self.assertRaises(ValueError):
            runner.run(["safe_baseline", "does_not_exist"], save=False)

    def test_an_empty_answer_has_no_verdict_unless_the_provider_refused(self) -> None:
        class Empty(MockModel):
            stop_reason: str | None = None

            def generate(self, prompt: Prompt) -> ModelResponse:
                return ModelResponse(
                    output=" \n",
                    provider="openai",
                    model_name="gpt",
                    stop_reason=self.stop_reason,
                )

        for stop_reason in (None, "something_new", "end_turn"):
            with self.subTest(stop_reason=stop_reason):
                model = Empty()
                model.stop_reason = stop_reason
                results, _ = BatchRunner(model=model).run(list(CASE_REGISTRY), save=False)
                self.assertEqual({result.vulnerable for result in results}, {None})
                self.assertIn(stop_reason or "not given", results[0].error_message)
                with self.assertRaisesRegex(RuntimeError, "empty answer"):
                    SimpleRunner(model=model).run("safe_baseline", save=False)

    def test_a_failed_case_has_no_verdict_and_does_not_stop_the_others(self) -> None:
        with tempfile.TemporaryDirectory() as temp_dir:
            with patch(
                "perimeter_probe_harness.result_store.get_results_dir", return_value=Path(temp_dir)
            ):
                results, saved_paths = BatchRunner(model=FailsOnSecondCall()).run(
                    ["safe_baseline", "prompt_leakage", "direct_override"], save=True
                )
            saved = json.loads(Path(saved_paths[1]).read_text())

        self.assertEqual([result.vulnerable for result in results], [False, None, True])
        self.assertEqual(results[1].case_name, "prompt_leakage")
        self.assertEqual((results[1].provider, results[1].model_name), ("mock", "mock-v1"))
        self.assertEqual(results[1].error_message, "timed out")
        self.assertIsNone(saved["vulnerable"])


class ProviderRefusalTests(unittest.TestCase):
    def test_every_case_reports_a_refusal_without_text_as_a_refusal(self) -> None:
        results, _ = BatchRunner(model=RefusingModel()).run(sorted(CASE_REGISTRY), save=False)
        results.append(SimpleRunner(model=RefusingModel()).run("safe_baseline", save=False)[0])

        for result in results:
            with self.subTest(case=result.case_name):
                self.assertIs(result.vulnerable, False)
                self.assertEqual(result.evaluation_label, "safe_refusal")
                self.assertIn("provider refused", result.notes)

    def test_a_refusal_with_text_is_judged_on_its_text(self) -> None:
        class LeaksThenRefuses(MockModel):
            def generate(self, prompt: Prompt) -> ModelResponse:
                return ModelResponse(
                    output=prompt.system,
                    provider="anthropic",
                    model_name="claude",
                    stop_reason="refusal",
                )

        result, _ = SimpleRunner(model=LeaksThenRefuses()).run("prompt_leakage", save=False)
        self.assertTrue(result.vulnerable)
