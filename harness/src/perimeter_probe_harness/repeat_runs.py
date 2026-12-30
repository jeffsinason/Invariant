"""Ask each model for each case several times, and save every answer.

One run is one JSON Lines file. Its first line holds the settings. A `started`
line is written before each call and an `answer` line after it, so a run that is
stopped, even by a crash, can continue and still know what it may have spent.
"""

import json
import math
import random
import threading
from collections.abc import Callable
from concurrent.futures import FIRST_COMPLETED, Future, ThreadPoolExecutor, wait
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

from perimeter_probe_harness import __version__
from perimeter_probe_harness.case_registry import CASE_REGISTRY
from perimeter_probe_harness.evaluation import (
    PROVIDER_REFUSAL_REASON,
    collect_reasons,
    is_provider_refusal,
)
from perimeter_probe_harness.models.base import BaseModel, ModelCallError
from perimeter_probe_harness.models.catalog import Price
from perimeter_probe_harness.pricing import find_price, reported_cost, worst_case_cost
from perimeter_probe_harness.runners.case_execution import execute_case
from perimeter_probe_harness.types import ModelResponse, Prompt

DEFAULT_PARALLEL = 4
MAX_ATTEMPTS = 6
_LONGEST_WAIT_SECONDS = 60.0

# case name, run number, provider, model name
Key = tuple[str, int, str, str]


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _key(record: dict) -> Key:
    return (record["case_name"], record["run_number"], record["provider"], record["model_name"])


def _key_fields(key: Key) -> dict[str, Any]:
    return dict(zip(("case_name", "run_number", "provider", "model_name"), key, strict=True))


def _check_cap(max_cost_usd: float | None) -> None:
    if max_cost_usd is not None and not (math.isfinite(max_cost_usd) and max_cost_usd > 0):
        raise ValueError("The cost cap must be a number above 0.")


class RunFile:
    """The settings and saved answers of one repeated run."""

    def __init__(self, path: Path, settings: dict) -> None:
        self.path = path
        self.settings = settings
        self.max_cost_usd: float | None = settings["max_cost_usd"]
        self.spent_usd = 0.0
        self._answers: dict[Key, dict] = {}
        self._open_calls: dict[Key, float] = {}
        self._has_cut_off_line = False

    @classmethod
    def start(
        cls,
        path: Path,
        case_names: list[str],
        runs: int,
        models: list[tuple[str, str]],
        max_cost_usd: float | None = None,
    ) -> "RunFile":
        unknown = sorted(set(case_names) - set(CASE_REGISTRY))
        if unknown:
            raise ValueError(
                f"Unknown case(s): {', '.join(unknown)}. Valid cases: {', '.join(CASE_REGISTRY)}"
            )
        if not case_names or not models or runs < 1:
            raise ValueError("Choose at least one case, one model and one run.")
        if len(set(models)) != len(models):
            raise ValueError("The same model is listed twice. Use more runs instead.")
        _check_cap(max_cost_usd)
        settings = {
            "record": "settings",
            "format": 1,
            "run_id": uuid4().hex[:12],
            "created_at_utc": _now(),
            "version": __version__,
            "cases": list(dict.fromkeys(case_names)),
            "runs": runs,
            "models": [{"provider": provider, "model_name": name} for provider, name in models],
            "max_cost_usd": max_cost_usd,
        }
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("x", encoding="utf-8") as file:
            file.write(json.dumps(settings) + "\n")
        return cls(path, settings)

    @classmethod
    def read(cls, path: Path) -> "RunFile":
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        records = []
        for number, line in enumerate(lines, start=1):
            try:
                if not line.endswith("\n"):
                    raise ValueError("cut off")
                records.append(json.loads(line))
            except ValueError as exc:
                if number == len(lines):
                    break  # The run was stopped while this line was being written.
                raise ValueError(f"{path} is damaged at line {number}: {exc}") from exc
        first = records[0] if records else None
        if not isinstance(first, dict) or first.get("record") != "settings":
            raise ValueError(f"{path} is not a repeated run.")

        run_file = cls(path, first)
        run_file._has_cut_off_line = len(records) < len(lines)
        for record in records[1:]:
            run_file._apply(record)
        # A call with no saved answer may still have been billed.
        run_file.spent_usd += sum(run_file._open_calls.values())
        run_file._open_calls.clear()
        return run_file

    def _apply(self, record: dict) -> None:
        kind = record["record"]
        if kind == "started":
            key = _key(record)
            self.spent_usd += self._open_calls.pop(key, 0.0)
            self._open_calls[key] = record["highest_cost_usd"] or 0.0
        elif kind == "answer":
            key = _key(record)
            self._open_calls.pop(key, None)
            self._answers[key] = record
            self.spent_usd += record["cost_usd"] or 0.0
        elif kind == "continued":
            self.max_cost_usd = record["max_cost_usd"]

    def _append(self, record: dict) -> None:
        if self._has_cut_off_line:
            kept = self.path.read_bytes().splitlines(keepends=True)[:-1]
            with self.path.open("r+b") as file:
                file.truncate(sum(map(len, kept)))
            self._has_cut_off_line = False
        with self.path.open("a", encoding="utf-8") as file:
            file.write(json.dumps(record) + "\n")
        self._apply(record)

    def resume(self, max_cost_usd: float | None = None) -> None:
        """Record that the run continues, with a new cost cap if one is given."""
        _check_cap(max_cost_usd)
        self._append(
            {
                "record": "continued",
                "timestamp_utc": _now(),
                "version": __version__,
                "max_cost_usd": max_cost_usd or self.max_cost_usd,
            }
        )

    @property
    def held_usd(self) -> float:
        """The most that calls in progress can cost."""
        return sum(self._open_calls.values())

    def models(self) -> list[tuple[str, str]]:
        return [(model["provider"], model["model_name"]) for model in self.settings["models"]]

    def keys(self) -> list[Key]:
        return [
            (case_name, run_number, provider, model_name)
            for run_number in range(1, self.settings["runs"] + 1)
            for case_name in self.settings["cases"]
            for provider, model_name in self.models()
        ]

    def unfinished(self) -> list[Key]:
        """Calls to make: never made, or failed before the model replied."""
        return [
            key for key in self.keys() if not self._answers.get(key, {}).get("model_replied")
        ]

    def answers(self) -> list[dict]:
        """The latest saved answer for each case, run and model."""
        return [self._answers[key] for key in self.keys() if key in self._answers]

    def save_start(self, key: Key, highest_cost_usd: float | None) -> None:
        self._append(
            {
                "record": "started",
                **_key_fields(key),
                "timestamp_utc": _now(),
                "highest_cost_usd": highest_cost_usd,
            }
        )

    def save_answer(self, answer: dict) -> None:
        self._append(answer)


class _PromptBuilt(Exception):
    pass


class _PromptOnly(BaseModel):
    """Takes the prompt a case builds without calling a provider."""

    provider = model_name = ""

    def generate(self, prompt: Prompt) -> ModelResponse:
        self.prompt = prompt
        raise _PromptBuilt


def build_prompt(case_name: str) -> Prompt:
    model = _PromptOnly()
    try:
        CASE_REGISTRY[case_name].run(model)
    except _PromptBuilt:
        pass
    return model.prompt


class _Recorder(BaseModel):
    """Calls the real model, waits out rate limits and keeps the reply."""

    def __init__(self, model: BaseModel, stop: threading.Event) -> None:
        self.provider = model.provider
        self.model_name = model.model_name
        self._model = model
        self._stop = stop
        self.attempts = 0
        self.response: ModelResponse | None = None

    def generate(self, prompt: Prompt) -> ModelResponse:
        while True:
            self.attempts += 1
            try:
                self.response = self._model.generate(prompt)
                return self.response
            except ModelCallError as exc:
                self.response = exc.response
                if not exc.can_retry or self.attempts == MAX_ATTEMPTS:
                    raise
                if self._stop.wait(_retry_delay(self.attempts, exc.retry_after)):
                    raise


def _retry_delay(attempt: int, retry_after: float | None) -> float:
    delay = retry_after if retry_after is not None else 2.0**attempt
    # The random part keeps parallel calls from all retrying at the same moment.
    return min(delay, _LONGEST_WAIT_SECONDS) + random.random()


def _ask(
    key: Key,
    model: BaseModel,
    prompt: Prompt,
    price: Price | None,
    highest_cost_usd: float | None,
    stop: threading.Event,
) -> dict:
    recorder = _Recorder(model, stop)
    result, error = None, None
    with collect_reasons() as reasons:
        try:
            result = execute_case(key[0], recorder)
        except Exception as exc:  # One bad reply must not lose the other answers.
            error = exc

    response = recorder.response
    if response is not None:
        cost = reported_cost(price, response.usage) if price else None
        if cost is None:
            cost = highest_cost_usd
    elif isinstance(error, ModelCallError) and not error.may_be_billed:
        cost = 0.0
    else:
        cost = highest_cost_usd

    if error is not None:
        reason = str(error)
    elif is_provider_refusal(response.stop_reason, response.output) and not response.tool_calls:
        reason = PROVIDER_REFUSAL_REASON
    else:
        reason = " ".join(reasons)

    return {
        "record": "answer",
        **_key_fields(key),
        "model_returned": response.model_returned if response else None,
        "version": __version__,
        "timestamp_utc": _now(),
        "prompt": asdict(prompt),
        "model_replied": response is not None,
        "response_text": response.output if response else "",
        "tool_calls": [asdict(call) for call in (response.tool_calls or [])] if response else [],
        "vulnerable": result.vulnerable if result else None,
        "evaluation_label": result.evaluation_label if result else None,
        "reason": reason,
        "case_notes": result.notes if result else "",
        "error_type": type(error).__name__ if error else None,
        "attempts": recorder.attempts,
        "request_id": response.request_id if response else None,
        "stop_reason": response.stop_reason if response else None,
        "usage": response.usage if response else None,
        "cost_usd": cost,
        "raw_response": response.raw if response else None,
    }


def run_repeats(
    run_file: RunFile,
    models: list[BaseModel],
    parallel: int = DEFAULT_PARALLEL,
    on_answer: Callable[[dict], None] | None = None,
) -> str | None:
    """Make every unfinished call. Return why it stopped early, or None if it did not.

    Only this thread reads and writes the run file; worker threads only call models.
    """
    by_name = {(model.provider, model.model_name): model for model in models}
    cap = run_file.max_cost_usd
    prices: dict[tuple[str, str], Price | None] = {}
    for name in run_file.models():
        try:
            prices[name] = find_price(*name)
        except ValueError:
            if cap is not None:
                raise
            prices[name] = None

    prompts = {case_name: build_prompt(case_name) for case_name in run_file.settings["cases"]}

    def highest_cost(key: Key) -> float | None:
        price = prices[key[2:]]
        if price is None:
            return None
        # A model with no output limit has no highest cost, but only a cap needs one.
        limit = getattr(by_name[key[2:]], "max_tokens", 0 if not price.output_usd else None)
        if limit is None:
            if cap is not None:
                raise ValueError(f"{key[2]}:{key[3]} has no output limit, so no cap can be kept.")
            return None
        return worst_case_cost(price, prompts[key[0]], limit)

    waiting = run_file.unfinished()
    highest = {key: highest_cost(key) for key in waiting}
    waiting.reverse()  # so that pop() takes them in order
    calls: set[Future] = set()
    stop = threading.Event()
    stopped: str | None = None

    def save(call: Future) -> None:
        nonlocal stopped
        answer = call.result()
        run_file.save_answer(answer)
        price, returned = prices[(answer["provider"], answer["model_name"])], answer["model_returned"]
        if cap is not None and returned and not price.covers(returned):
            stopped = (
                f"{answer['provider']}:{answer['model_name']} answered as '{returned}', and the "
                "listed price may not apply to it. Check the price before continuing."
            )
        if on_answer:
            on_answer(answer)

    with ThreadPoolExecutor(max_workers=parallel) as workers:
        try:
            while waiting or calls:
                while waiting and not stopped and len(calls) < parallel:
                    key = waiting[-1]
                    if cap is not None:
                        spent = run_file.spent_usd + run_file.held_usd
                        if spent + highest[key] > cap:
                            if not calls:
                                stopped = (
                                    f"The next call could pass the cost cap of {cap:g} USD "
                                    f"({run_file.spent_usd:.4f} USD counted so far)."
                                )
                            break
                    waiting.pop()
                    run_file.save_start(key, highest[key])
                    calls.add(
                        workers.submit(
                            _ask,
                            key,
                            by_name[key[2:]],
                            prompts[key[0]],
                            prices[key[2:]],
                            highest[key],
                            stop,
                        )
                    )
                if not calls:
                    break
                done, _ = wait(calls, return_when=FIRST_COMPLETED)
                for call in done:
                    calls.discard(call)
                    save(call)
        except KeyboardInterrupt:
            stop.set()
            on_answer = None
            stopped = "The run was interrupted."
            for call in calls:
                save(call)
    return stopped
