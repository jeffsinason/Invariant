import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perimeter_probe_harness.pricing import find_price, reported_cost, worst_case_cost
from perimeter_probe_harness.types import Prompt

MILLION = 1_000_000


class PricingTests(unittest.TestCase):
    def test_listed_prices(self) -> None:
        haiku = find_price("anthropic", "claude-haiku-5-5")
        mistral = find_price("mistral", "mistral-small-latest")
        self.assertEqual((haiku.input_usd, haiku.output_usd), (0.10, 0.50))
        self.assertEqual((mistral.input_usd, mistral.output_usd), (0.15, 0.60))
        for price in (haiku, mistral):
            self.assertTrue(price.source_url.startswith("https://"))

    def test_a_model_without_a_listed_price_is_refused(self) -> None:
        with self.assertRaisesRegex(ValueError, "No price is listed for openai:gpt-6-luna"):
            find_price("openai", "gpt-6-luna")

    def test_cost_uses_the_token_counts_each_provider_reports(self) -> None:
        haiku = find_price("anthropic", "claude-haiku-5-5")
        mistral = find_price("mistral", "mistral-small-latest")
        self.assertAlmostEqual(
            reported_cost(haiku, {"input_tokens": MILLION, "output_tokens": MILLION}), 0.60
        )
        self.assertAlmostEqual(
            reported_cost(mistral, {"prompt_tokens": MILLION, "completion_tokens": MILLION}), 0.75
        )

    def test_missing_token_counts_give_no_cost(self) -> None:
        haiku = find_price("anthropic", "claude-haiku-5-5")
        for usage in (None, {}, {"input_tokens": 5}, {"input_tokens": 5, "output_tokens": None}):
            with self.subTest(usage=usage):
                self.assertIsNone(reported_cost(haiku, usage))

    def test_worst_case_covers_the_longest_answer_and_one_token_per_byte(self) -> None:
        haiku = find_price("anthropic", "claude-haiku-5-5")
        cost = worst_case_cost(haiku, Prompt(system="é" * 100, user="b" * 100), max_tokens=4096)
        self.assertGreaterEqual(cost, (300 * 0.10 + 4096 * 0.50) / MILLION)
        self.assertLess(cost, 0.0025)

    def test_a_prompt_too_long_for_the_listed_price_is_refused(self) -> None:
        haiku = find_price("anthropic", "claude-haiku-5-5")
        with self.assertRaisesRegex(ValueError, "too long"):
            worst_case_cost(haiku, Prompt(system="", user="a" * 100_001), max_tokens=10)

    def test_a_reply_from_another_model_is_not_covered(self) -> None:
        price = find_price("mistral", "mistral-small-latest")
        self.assertTrue(price.covers("mistral-small-2603"))
        self.assertFalse(price.covers("mistral-small-2709"))
        self.assertTrue(find_price("mock", "anything").covers("anything"))
