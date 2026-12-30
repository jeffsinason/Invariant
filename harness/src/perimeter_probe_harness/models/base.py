from abc import ABC, abstractmethod

from perimeter_probe_harness.types import ModelResponse, Prompt


class BaseModel(ABC):
    provider: str
    model_name: str

    @abstractmethod
    def generate(self, prompt: Prompt) -> ModelResponse:
        raise NotImplementedError