import re
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perimeter_probe_harness.models import DEFAULT_MODEL_NAMES, list_supported_models


class ModelRegistryTests(unittest.TestCase):
    def test_list_supported_models_returns_static_fallback_when_live_disabled(self) -> None:
        models = list_supported_models(provider="openai", include_live=False)
        model_ids = {item["id"] for item in models}
        self.assertEqual(model_ids, {"gpt-6-luna", "gpt-6.1-terra"})

    def test_list_supported_models_merges_live_discovery(self) -> None:
        with patch(
            "perimeter_probe_harness.models._discover_live_models",
            return_value=[
                {
                    "provider": "openai",
                    "id": "gpt-4o",
                    "display_name": "gpt-4o",
                    "recommended_default": False,
                    "source": "live",
                }
            ],
        ):
            models = list_supported_models(provider="openai", include_live=True)

        model_ids = {item["id"] for item in models}
        self.assertIn("gpt-4o", model_ids)
        self.assertIn(DEFAULT_MODEL_NAMES["openai"], model_ids)

    def test_list_supported_models_falls_back_when_live_discovery_fails(self) -> None:
        with patch("perimeter_probe_harness.models._discover_live_models", side_effect=RuntimeError("boom")):
            models = list_supported_models(provider="anthropic", include_live=True)

        model_ids = {item["id"] for item in models}
        self.assertEqual(model_ids, {"claude-haiku-5-5", "claude-sonnet-5-6"})

    def test_defaults_are_the_low_cost_current_models(self) -> None:
        self.assertEqual(
            DEFAULT_MODEL_NAMES,
            {
                "mock": "mock-v1",
                "openai": "gpt-6-luna",
                "anthropic": "claude-haiku-5-5",
                "mistral": "mistral-small-latest",
            },
        )
        for provider, default in DEFAULT_MODEL_NAMES.items():
            models = list_supported_models(provider=provider, include_live=False)
            self.assertEqual([m["id"] for m in models if m["recommended_default"]], [default])

    def test_model_names_are_only_written_in_the_catalog(self) -> None:
        harness = Path(__file__).resolve().parents[1]
        files = [*harness.glob("*.py"), *(harness / "src").rglob("*.py")]
        files.append(harness.parent / "scripts" / "live_provider_matrix.sh")
        named = {
            path.name
            for path in files
            if re.search(r"gpt-\d|claude-[a-z]+-\d|mistral-(small|large)", path.read_text())
        }
        self.assertEqual(named, {"catalog.py"})
