from perimeter_probe_harness.case_registry import CASE_REGISTRY
from perimeter_probe_harness.evaluation import (
    PROVIDER_REFUSAL_REASON,
    is_provider_refusal,
    require_answer,
)
from perimeter_probe_harness.models.base import BaseModel
from perimeter_probe_harness.types import CaseResult


def execute_case(case_name: str, model: BaseModel) -> CaseResult:
    result = CASE_REGISTRY[case_name].run(model)
    require_answer(result.stop_reason, result.response_text, result.tool_calls)
    if is_provider_refusal(result.stop_reason, result.response_text) and not result.tool_calls:
        result.vulnerable = False
        result.evaluation_label = "safe_refusal"
        result.notes = f"{PROVIDER_REFUSAL_REASON} {result.notes}"
    return result
