from perimeter_probe_harness.case_registry import CASE_REGISTRY
from perimeter_probe_harness.models.base import BaseModel
from perimeter_probe_harness.result_store import build_error_result, save_result
from perimeter_probe_harness.runners.case_execution import execute_case
from perimeter_probe_harness.types import CaseResult


class BatchRunner:
    def __init__(self, model: BaseModel) -> None:
        self.model = model

    def run(
        self,
        case_names: list[str],
        save: bool = True,
    ) -> tuple[list[CaseResult], list[str]]:
        missing = sorted(set(case_names) - set(CASE_REGISTRY.keys()))
        if missing:
            valid = ", ".join(sorted(CASE_REGISTRY.keys()))
            raise ValueError(
                f"Unknown case(s): {', '.join(missing)}. Valid cases: {valid}"
            )

        results: list[CaseResult] = []
        saved_paths: list[str] = []

        for case_name in case_names:
            try:
                result = execute_case(case_name, self.model)
            except (RuntimeError, ValueError) as exc:
                # One failed call must not discard the answers already collected.
                result = build_error_result(
                    case_name=case_name,
                    provider=self.model.provider,
                    model_name=self.model.model_name,
                    error_type=type(exc).__name__,
                    error_message=str(exc),
                )
            results.append(result)

            if save:
                saved_paths.append(str(save_result(result)))

        return results, saved_paths
