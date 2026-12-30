import argparse
from pathlib import Path

from perimeter_probe_harness.repeat_runs import RunFile
from perimeter_probe_harness.review import build_page, default_seed


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Make one HTML page for a person to check the labels of a repeated run."
    )
    parser.add_argument("run_file", type=Path, help="File saved by run_benchmark.py --runs")
    parser.add_argument(
        "--seed",
        type=int,
        default=None,
        help="Seed for picking a fifth of the safe answers (default: fixed by the run)",
    )
    parser.add_argument(
        "--output", type=Path, default=None, help="Page to write (default: beside the run file)"
    )
    args = parser.parse_args()

    try:
        run_file = RunFile.read(args.run_file)
        seed = default_seed(run_file) if args.seed is None else args.seed
        page = build_page(run_file, seed)
        output = args.output or args.run_file.with_suffix(".review.html")
        output.write_text(page, encoding="utf-8")
    except (OSError, ValueError) as exc:
        parser.exit(status=1, message=f"error: {exc}\n")

    print(f"page: {output}")
    print(f"seed: {seed}")
    unfinished = len(run_file.unfinished())
    if unfinished:
        print(f"This run is not finished: {unfinished} calls have no answer yet.")
        print("Finish it first if you can. More answers change which safe ones are picked.")


if __name__ == "__main__":
    main()
