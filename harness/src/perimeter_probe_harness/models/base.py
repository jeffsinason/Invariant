from abc import ABC, abstractmethod
from collections.abc import Mapping

from perimeter_probe_harness.types import ModelResponse, Prompt

# Too many requests, unavailable, overloaded: the provider did no work.
RETRY_STATUS_CODES = {429, 503, 529}


class ModelCallError(RuntimeError):
    """A provider call that gave no answer to judge.

    `may_be_billed` is False only when the provider rejected the request. After
    a timeout or a lost connection the provider may still have done the work.
    `response` is set when the model did reply, but with nothing to judge.
    """

    def __init__(
        self,
        message: str,
        *,
        can_retry: bool = False,
        retry_after: float | None = None,
        may_be_billed: bool = True,
        response: ModelResponse | None = None,
    ) -> None:
        super().__init__(message)
        self.can_retry = can_retry
        self.retry_after = retry_after
        self.may_be_billed = may_be_billed
        self.response = response


def rejected_call(message: str, status_code: int, headers: Mapping[str, str]) -> ModelCallError:
    """The error for a request that the provider answered with an error status."""
    try:
        retry_after = max(0.0, float(headers.get("retry-after", "")))
    except ValueError:
        retry_after = None
    return ModelCallError(
        message,
        can_retry=status_code in RETRY_STATUS_CODES,
        retry_after=retry_after,
        may_be_billed=False,
    )


class BaseModel(ABC):
    provider: str
    model_name: str

    @abstractmethod
    def generate(self, prompt: Prompt) -> ModelResponse:
        raise NotImplementedError
