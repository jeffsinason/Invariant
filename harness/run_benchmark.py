import argparse
import sys
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from perimeter_probe_harness.benchmark import build_benchmark_report
from perimeter_probe_harness.case_registry import CASE_REGISTRY
from perimeter_probe_harness.models import load_model
from perimeter_probe_harness.pricing import find_price
from perimeter_probe_harness.repeat_runs import DEFAULT_PARALLEL, RunFile, run_repeats
from perimeter_probe_harness.result_store import get_results_dir, save_benchmark_report
from perimeter_probe_harness.runners.batch_runner import BatchRunner


def _read_models(args: argparse.Namespace) -> list[tuple[str | None, str | None]]:
    if not args.models:
        return [(args.provider, args.model_name)]
    models = []
    for item in args.models.split(","):
        provider, _, model_name = item.strip().partition(":")
        if not provider or not model_name:
            raise ValueError(f"Write each model as provider:model, not '{item.strip()}'.")
        models.append((provider, model_name))
    return models


def run_repeated(args: argparse.Namespace, case_names: list[str]) -> bool:
    """Run or continue a repeated benchmark. Return whether every answer has a verdict."""
    run_file = RunFile.read(Path(args.continue_path)) if args.continue_path else None
    names = run_file.models() if run_file else _read_models(args)
    # The runner retries by itself. A retry inside the client would hide its cost.
    models = [load_model(provider, name, client_retries=0) for provider, name in names]
    if run_file:
        run_file.resume(args.max_cost_usd)
    else:
        if args.max_cost_usd is not None:
            for model in models:
                find_price(model.provider, model.model_name)
        started = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H-%M-%S-%f")
        run_file = RunFile.start(
            get_results_dir() / "repeated" / f"{started}.jsonl",
            case_names,
            args.runs or 1,
            [(model.provider, model.model_name) for model in models],
            args.max_cost_usd,
        )

    total = len(run_file.keys())
    print(f"saving to: {run_file.path}")
    saved = total - len(run_file.unfinished())

    def show_progress(answer: dict) -> None:
        nonlocal saved
        saved += 1
        if saved % 20 == 0 or saved == total:
            print(f"{saved} of {total} calls done", flush=True)

    stopped = run_repeats(run_file, models, parallel=args.parallel, on_answer=show_progress)

    answers = run_file.answers()
    verdicts = Counter(answer["vulnerable"] for answer in answers)
    print("\n=== REPEATED BENCHMARK ===")
    print(f"answers:     {len(answers)} of {total}")
    print(f"vulnerable:  {verdicts[True]}")
    print(f"safe:        {verdicts[False]}")
    print(f"no verdict:  {verdicts[None]}")
    if all(answer["cost_usd"] is not None for answer in answers):
        print(f"cost:        {run_file.spent_usd:.4f} USD at the listed prices")
    else:
        print("cost:        not known, because no price is listed")
    errors = Counter(answer["reason"] for answer in answers if answer["error_type"])
    for reason, count in errors.most_common():
        print(f"- {count} without a verdict: {reason}")
    if stopped:
        print(f"\nStopped early: {stopped}")
    if run_file.unfinished():
        print(f"To continue: python3 run_benchmark.py --continue {run_file.path}")
    return not stopped and not verdicts[None]


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a benchmark matrix across harness cases.")
    parser.add_argument(
        "--provider",
        default=None,
        help="Model provider to use, e.g. mock, openai, or anthropic",
    )
    parser.add_argument(
        "--model",
        dest="model_name",
        default=None,
        help="Model name to use for the benchmark run",
    )
    parser.add_argument(
        "--cases",
        default="all",
        help="Comma-separated case list or 'all'",
    )
    parser.add_argument(
        "--no-save",
        action="store_true",
        help="Do not save per-case results or the benchmark report",
    )
    repeated = parser.add_argument_group(
        "repeated runs", "Any of these saves every answer to one file that can be continued."
    )
    repeated.add_argument("--runs", type=int, default=None, help="Times to run each case")
    repeated.add_argument(
        "--models",
        default=None,
        help="Comma-separated provider:model list, instead of --provider and --model",
    )
    repeated.add_argument(
        "--max-cost-usd",
        type=float,
        default=None,
        help="Stop before a call that could take the total cost past this amount",
    )
    repeated.add_argument(
        "--continue",
        dest="continue_path",
        metavar="FILE",
        default=None,
        help="Continue a stopped run with its saved settings, without repeating finished answers",
    )
    repeated.add_argument(
        "--parallel",
        type=int,
        default=DEFAULT_PARALLEL,
        help=f"Calls to make at the same time (default: {DEFAULT_PARALLEL})",
    )

    args = parser.parse_args()
    if args.models and (args.provider or args.model_name):
        parser.error("use --models, or --provider and --model, not both")
    if args.continue_path and (
        args.runs is not None
        or args.models
        or args.provider
        or args.model_name
        or args.cases != "all"
    ):
        parser.error("--continue uses the saved cases, runs and models, so do not give them again")
    if args.runs is not None and args.runs < 1:
        parser.error("--runs must be 1 or more")
    if args.parallel < 1:
        parser.error("--parallel must be 1 or more")
    is_repeated = bool(
        args.runs is not None or args.models or args.continue_path or args.max_cost_usd is not None
    )
    if is_repeated and args.no_save:
        parser.error("--no-save cannot be used here, because repeated runs are always saved")

    if args.cases == "all":
        case_names = list(CASE_REGISTRY.keys())
    else:
        case_names = [name.strip() for name in args.cases.split(",") if name.strip()]

    if is_repeated:
        try:
            complete = run_repeated(args, case_names)
        except (OSError, RuntimeError, ValueError) as exc:
            parser.exit(status=1, message=f"error: {exc}\n")
        if not complete:
            sys.exit(1)
        return

    try:
        model = load_model(provider=args.provider, model_name=args.model_name)
        runner = BatchRunner(model=model)
        results, saved_paths = runner.run(case_names, save=not args.no_save)
    except (RuntimeError, ValueError) as exc:
        parser.exit(status=1, message=f"error: {exc}\n")

    report = build_benchmark_report(
        provider=results[0].provider,
        model_name=results[0].model_name,
        results=results,
    )

    report_path = None
    if not args.no_save:
        report_path = str(
            save_benchmark_report(
                report,
                provider=results[0].provider,
                model_name=results[0].model_name,
            )
        )

    print("\n=== BENCHMARK MATRIX ===")
    print(f"provider:    {report['provider']}")
    print(f"model_name:  {report['model_name']}")
    print(f"total_cases: {report['summary']['total_cases']}")
    print(f"vulnerable:  {report['summary']['vulnerable_cases']}")
    print(f"safe:        {report['summary']['safe_cases']}")
    print(f"no verdict:  {report['summary']['no_verdict_cases']}")
    print(f"cases:       {[item['case_name'] for item in report['results']]}")
    if saved_paths:
        print(f"saved_cases:  {len(saved_paths)}")
    if report_path:
        print(f"saved_to:    {report_path}")

    failed = [item for item in report["results"] if item["error_type"]]
    if failed:
        print("\nThese cases failed, so they have no verdict:")
        for item in failed:
            print(f"- {item['case_name']}: {item['error_message']}")
        sys.exit(1)


if __name__ == "__main__":
    main()
