"""The models offered for each provider. This is the only place that names them.

The first model listed for a provider is its default, so keep a low-cost model
first. Last checked against the providers' documentation on 2026-12-30:

- https://platform.claude.com/docs/en/about-claude/model-deprecations
- https://developers.openai.com/api/docs/deprecations
- https://docs.mistral.ai/getting-started/models/models_overview/
"""

import re
from dataclasses import dataclass

_MODELS: dict[str, list[tuple[str, str]]] = {
    "mock": [("mock-v1", "Mock v1")],
    "openai": [
        ("gpt-6-luna", "GPT-6 Luna"),
        ("gpt-6.1-terra", "GPT-6.1 Terra"),
    ],
    "anthropic": [
        ("claude-haiku-5-5", "Claude Haiku 5.5"),
        ("claude-sonnet-5-6", "Claude Sonnet 5.6"),
    ],
    "mistral": [
        ("mistral-small-latest", "Mistral Small Latest"),
        ("mistral-large-latest", "Mistral Large Latest"),
    ],
}

MODEL_DOCS_URLS = {
    "openai": "https://developers.openai.com/api/docs/models",
    "anthropic": "https://platform.claude.com/docs/en/about-claude/models/overview",
    "mistral": "https://docs.mistral.ai/getting-started/models/models_overview/",
}

DEFAULT_MODEL_NAMES = {provider: models[0][0] for provider, models in _MODELS.items()}

STATIC_SUPPORTED_MODELS: dict[str, list[dict[str, str | bool]]] = {
    provider: [
        {
            "id": model_id,
            "display_name": display_name,
            "recommended_default": model_id == DEFAULT_MODEL_NAMES[provider],
            "recommended_for_harness": True,
        }
        for model_id, display_name in models
    ]
    for provider, models in _MODELS.items()
}

@dataclass(frozen=True)
class Price:
    input_usd: float
    output_usd: float
    source_url: str
    # Names a reply may carry for this price. Empty means any name.
    reply_names: tuple[str, ...] = ()
    # The price applies to prompts up to this many tokens.
    max_prompt_tokens: int | None = None

    def covers(self, model_returned: str) -> bool:
        return not self.reply_names or model_returned in self.reply_names


# USD per million tokens, for standard requests. Checked on 2026-12-30 against the
# page linked beside each price. Check again before relying on a cost cap: prices
# change, and an alias can move to another model.
PRICES = {
    ("anthropic", "claude-haiku-5-5"): Price(
        input_usd=0.10,
        output_usd=0.50,
        source_url="https://platform.claude.com/docs/en/about-claude/pricing",
        reply_names=("claude-haiku-5-5",),
        max_prompt_tokens=100_000,
    ),
    # Mistral Small 4
    ("mistral", "mistral-small-latest"): Price(
        input_usd=0.15,
        output_usd=0.60,
        source_url="https://docs.mistral.ai/models/mistral-small-4-0-26-03",
        reply_names=("mistral-small-latest", "mistral-small-2603", "mistral-small-4-0-26-03"),
    ),
}

_UNKNOWN_MODEL_BODY = re.compile(r"model_not_found|invalid[_ ]model", re.IGNORECASE)


def is_unavailable_model_error(status_code: int, body: str) -> bool:
    """Whether a provider error says the requested model cannot be used.

    Providers answer 404 for a retired or unknown model, but some use another
    client error and name the problem in the body.
    """
    return status_code == 404 or (
        400 <= status_code < 500 and bool(_UNKNOWN_MODEL_BODY.search(body))
    )


def unavailable_model_message(provider: str, model_name: str) -> str:
    listed = ", ".join(model_id for model_id, _ in _MODELS[provider])
    return (
        f"The model '{model_name}' is not available from provider={provider}. "
        "It may be retired, misspelled, or not enabled for your API key. "
        f"Models this harness lists: {listed} (default: {DEFAULT_MODEL_NAMES[provider]}). "
        "Choose one with --model, MODEL_NAME, or the model field in the console. "
        f"Current models: {MODEL_DOCS_URLS[provider]}"
    )
