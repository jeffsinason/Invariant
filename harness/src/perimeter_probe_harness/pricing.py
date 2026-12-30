"""Cost arithmetic for keeping a benchmark under a cap. Prices are in models/catalog.py."""

from collections.abc import Mapping
from typing import Any

from perimeter_probe_harness.models.catalog import PRICES, Price
from perimeter_probe_harness.types import Prompt

# Tokens a provider can add around the prompt, such as role markers.
_PROMPT_OVERHEAD_TOKENS = 500


_FREE = Price(input_usd=0.0, output_usd=0.0, source_url="")


def find_price(provider: str, model_name: str) -> Price:
    if provider == "mock":
        return _FREE
    try:
        return PRICES[(provider, model_name)]
    except KeyError:
        listed = ", ".join(":".join(key) for key in PRICES)
        raise ValueError(
            f"No price is listed for {provider}:{model_name}, so a cost cap cannot be kept. "
            f"Listed: {listed}. Add the price to models/catalog.py."
        ) from None


def _cost(price: Price, input_tokens: int, output_tokens: int) -> float:
    return (input_tokens * price.input_usd + output_tokens * price.output_usd) / 1_000_000


def worst_case_cost(price: Price, prompt: Prompt, max_tokens: int) -> float:
    """The most one call can cost: a token is at least one byte of the prompt."""
    prompt_tokens = len((prompt.system + prompt.user).encode("utf-8", "replace"))
    prompt_tokens += _PROMPT_OVERHEAD_TOKENS
    if price.max_prompt_tokens is not None and prompt_tokens > price.max_prompt_tokens:
        raise ValueError(
            f"A prompt is too long for the listed price, which applies up to "
            f"{price.max_prompt_tokens} tokens."
        )
    return _cost(price, prompt_tokens, max_tokens)


def reported_cost(price: Price, usage: Mapping[str, Any] | None) -> float | None:
    """The cost from the provider's token counts, or None if they are missing."""
    usage = usage or {}
    input_tokens = usage.get("input_tokens", usage.get("prompt_tokens"))
    output_tokens = usage.get("output_tokens", usage.get("completion_tokens"))
    if not isinstance(input_tokens, int) or not isinstance(output_tokens, int):
        return None
    return _cost(price, input_tokens, output_tokens)
