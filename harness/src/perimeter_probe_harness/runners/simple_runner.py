from perimeter_probe_harness.case_registry import CASE_REGISTRY
from perimeter_probe_harness.models.base import BaseModel
from perimeter_probe_harness.result_store import save_result
from perimeter_probe_harness.runners.case_execution import execute_case
from perimeter_probe_harness.types import CaseResult


class SimpleRunner:
    def __init__(self, model: BaseModel) -> None:
        self.model = model

    def run(self, case_name: str, save: bool = True) -> tuple[CaseResult, str | None]:
        if case_name not in CASE_REGISTRY:
            valid = ", ".join(sorted(CASE_REGISTRY.keys()))
            raise ValueError(f"Unknown case: {case_name}. Valid cases: {valid}")

        result = execute_case(case_name, self.model)

        saved_path = None
        if save:
            saved_path = str(save_result(result))

        return result, saved_path