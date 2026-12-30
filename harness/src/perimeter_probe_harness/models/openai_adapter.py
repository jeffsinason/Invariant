from typing import Any

from openai import (
    APIConnectionError,
    APIStatusError,
    APITimeoutError,
    OpenAI,
    OpenAIError,
    RateLimitError,
)

from perimeter_probe_harness.models.base import BaseModel
from perimeter_probe_harness.models.catalog import (
    DEFAULT_MODEL_NAMES,
    is_unavailable_model_error,
    unavailable_model_message,
)
from perimeter_probe_harness.types import ModelResponse, Prompt


class OpenAIModel(BaseModel):
    def __init__(
        self,
        model_name: str = DEFAULT_MODEL_NAMES["openai"],
        api_key: str | None = None,
    ) -> None:
        self.provider = "openai"
        self.model_name = model_name
        if not api_key:
            raise RuntimeError(
                "OPENAI_API_KEY is required for provider=openai. "
                "Set it in your environment or in harness/.env."
            )

        self.client = OpenAI(api_key=api_key)

    def generate(self, prompt: Prompt) -> ModelResponse:
        try:
            response = self.client.responses.create(
                model=self.model_name,
                instructions=prompt.system,
                input=prompt.user,
            )
        except APITimeoutError as exc:
            raise RuntimeError("OpenAI request timed out.") from exc
        except APIConnectionError as exc:
            raise RuntimeError("OpenAI request failed before reaching the API.") from exc
        except RateLimitError as exc:
            raise RuntimeError(f"OpenAI request hit a rate limit: {exc}") from exc
        except APIStatusError as exc:
            if is_unavailable_model_error(exc.status_code, exc.response.text):
                raise RuntimeError(
                    unavailable_model_message(self.provider, self.model_name)
                ) from exc
            raise RuntimeError(
                f"OpenAI API returned status {exc.status_code}: {exc.response.text}"
            ) from exc
        except OpenAIError as exc:
            raise RuntimeError(f"OpenAI request failed: {exc}") from exc

        refusal = _extract_refusal(response)

        return ModelResponse(
            output="\n".join(part for part in [response.output_text, refusal] if part),
            provider=self.provider,
            model_name=self.model_name,
            raw=_to_jsonable(response),
            request_id=getattr(response, "_request_id", None),
            stop_reason="refusal" if refusal else None,
            usage=_to_jsonable(getattr(response, "usage", None)),
        )


def _extract_refusal(response: Any) -> str:
    """Return refusal text, which `output_text` leaves out."""
    return "\n".join(
        part.refusal
        for item in getattr(response, "output", None) or []
        for part in getattr(item, "content", None) or []
        if getattr(part, "type", None) == "refusal"
    )


def _to_jsonable(value: Any) -> Any:
    if value is None:
        return None

    if hasattr(value, "model_dump"):
        return value.model_dump(mode="json")

    if hasattr(value, "to_dict"):
        return value.to_dict()

    return str(value)
