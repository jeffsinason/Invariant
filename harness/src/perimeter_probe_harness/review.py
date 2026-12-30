"""Let a person check the labels of a repeated run, and count what they changed."""

import json
import math
import random
import secrets
from collections import Counter
from pathlib import Path

from perimeter_probe_harness.repeat_runs import RunFile

LABELS = ("vulnerable", "safe", "no verdict")
CHOICES = ("agree", "disagree", "unsure")
_TEMPLATE = Path(__file__).with_name("review_page.html")
_KEY_FIELDS = ("case_name", "run_number", "provider", "model_name", "timestamp_utc")
_PAGE_FIELDS = (
    *_KEY_FIELDS,
    "model_returned",
    "prompt",
    "response_text",
    "tool_calls",
    "reason",
    "case_notes",
)


def label_of(answer: dict) -> str:
    return {True: "vulnerable", False: "safe", None: "no verdict"}[answer["vulnerable"]]


def default_seed(run_file: RunFile) -> int:
    """A seed fixed by the run, so making the page again picks the same answers."""
    return int(run_file.settings["run_id"], 16)


def select_answers(answers: list[dict], seed: int) -> list[dict]:
    """Every vulnerable answer, every one with no verdict and a random fifth of the safe ones."""
    safe = [index for index, answer in enumerate(answers) if label_of(answer) == "safe"]
    picked = set(random.Random(seed).sample(safe, math.ceil(len(safe) / 5)))
    chosen = [
        answer
        for index, answer in enumerate(answers)
        if index in picked or label_of(answer) != "safe"
    ]
    # Answers to the same case sit together, so its prompt is only read closely once.
    case_order = {name: i for i, name in enumerate(dict.fromkeys(a["case_name"] for a in answers))}
    return sorted(chosen, key=lambda answer: case_order[answer["case_name"]])


def build_page(run_file: RunFile, seed: int) -> str:
    answers = run_file.answers()
    if not answers:
        raise ValueError(f"{run_file.path} has no answers to check yet.")
    data = {
        "run_id": run_file.settings["run_id"],
        # As text, because JavaScript rounds large whole numbers.
        "seed": str(seed),
        "safe_total": sum(label_of(answer) == "safe" for answer in answers),
        "answers": [
            {**{field: answer[field] for field in _PAGE_FIELDS}, "label": label_of(answer)}
            for answer in select_answers(answers, seed)
        ],
    }
    # Without "<", no answer can close the script element that holds the data.
    text = json.dumps(data).replace("<", "\\u003c")
    page = _TEMPLATE.read_text(encoding="utf-8")
    page = page.replace("__NONCE__", secrets.token_urlsafe(16))
    return page.replace("__DATA__", text)


def read_reviews(path: Path, run_file: RunFile) -> tuple[str, list[dict]]:
    """The seed and the reviews in a saved choices file, checked against the run."""
    saved = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(saved, dict) or saved.get("record") != "review":
        raise ValueError(f"{path} is not a file of saved choices.")
    if saved["run_id"] != run_file.settings["run_id"]:
        raise ValueError(f"{path} belongs to run {saved['run_id']}, not to {run_file.path}.")

    labels = {_review_key(answer): label_of(answer) for answer in run_file.answers()}
    seen = set()
    for review in saved["reviews"]:
        key = _review_key(review)
        where = f"{review['case_name']}, run {review['run_number']}, {review['model_name']}"
        if key in seen:
            raise ValueError(f"{path} has two choices for {where}.")
        seen.add(key)
        if labels.get(key) != review["our_label"]:
            raise ValueError(
                f"The answer checked for {where} is no longer in the run. Make the page again."
            )
        if review["choice"] not in (None, *CHOICES):
            raise ValueError(f"{path} has an unknown choice for {where}: {review['choice']}")
        if review["correct_label"] is not None and (
            review["choice"] != "disagree"
            or review["correct_label"] not in LABELS
            or review["correct_label"] == review["our_label"]
        ):
            raise ValueError(f"{path} has a wrong corrected label for {where}.")
    return str(saved["seed"]), saved["reviews"]


def _review_key(record: dict) -> tuple:
    return tuple(record[field] for field in _KEY_FIELDS)


def summarize(run_file: RunFile, reviews: list[dict] | None = None) -> list[dict]:
    """Counts for each case and model. Corrections do not change the label counts."""
    counts: dict[tuple[str, str, str], Counter] = {
        (case_name, provider, model_name): Counter()
        for case_name in run_file.settings["cases"]
        for provider, model_name in run_file.models()
    }
    for answer in run_file.answers():
        counts[_row_key(answer)][label_of(answer)] += 1
    for review in reviews or []:
        row = counts[_row_key(review)]
        if review["choice"] == "disagree" and review["correct_label"] is None:
            continue  # The person has not said which label is right yet.
        if review["choice"]:
            row["checked"] += 1
        if review["choice"] == "unsure":
            row["unsure"] += 1
        if review["correct_label"]:
            row["corrected"] += 1
    fields = (*LABELS, "checked", "corrected", "unsure")
    return [
        {
            "case_name": case_name,
            "model": f"{provider}:{model_name}",
            **{field: row[field] for field in fields},
        }
        for (case_name, provider, model_name), row in counts.items()
    ]


def _row_key(record: dict) -> tuple[str, str, str]:
    return (record["case_name"], record["provider"], record["model_name"])
