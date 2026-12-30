import argparse
from collections import Counter
from pathlib import Path

from perimeter_probe_harness.repeat_runs import RunFile
from perimeter_probe_harness.review import LABELS, read_reviews, summarize


def print_table(rows: list[dict], columns: list[str]) -> None:
    widths = {
        column: max(len(column), *(len(str(row[column])) for row in rows)) for column in columns
    }
    for row in [{column: column for column in columns}, *rows]:
        print("  ".join(str(row[column]).ljust(widths[column]) for column in columns).rstrip())


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Count the labels of a repeated run for each case and model."
    )
    parser.add_argument("run_file", type=Path, help="File saved by run_benchmark.py --runs")
    parser.add_argument(
        "--review", type=Path, default=None, help="Choices file saved from the review page"
    )
    args = parser.parse_args()

    try:
        run_file = RunFile.read(args.run_file)
        seed, reviews = read_reviews(args.review, run_file) if args.review else (None, [])
    except KeyError as exc:
        parser.exit(status=1, message=f"error: a saved file has no {exc} field\n")
    except (OSError, ValueError) as exc:
        parser.exit(status=1, message=f"error: {exc}\n")

    answers = run_file.answers()
    versions = sorted({answer["version"] for answer in answers})
    print(f"run:      {run_file.settings['run_id']}")
    print(f"version:  {', '.join(versions) or 'no answers yet'}")
    print(f"answers:  {len(answers)} of {len(run_file.keys())}")
    print(f"Each case was to run {run_file.settings['runs']} time(s) for each model.\n")
    columns = ["case_name", "model", *LABELS]
    if args.review:
        columns += ["checked", "corrected", "unsure"]
    print_table(summarize(run_file, reviews), columns)
    print("\nThe labels come from fixed text rules and can be wrong.")

    if args.review:
        changes = Counter(
            (review["our_label"], review["correct_label"])
            for review in reviews
            if review["correct_label"]
        )
        unchecked = sum(
            review["choice"] is None
            or (review["choice"] == "disagree" and review["correct_label"] is None)
            for review in reviews
        )
        print(f"\nReview (random seed {seed})")
        print(f"checked:    {len(reviews) - unchecked} of {len(reviews)} answers on the page")
        print(f"corrected:  {changes.total()} labels")
        for (old, new), count in changes.most_common():
            print(f"- {count} from {old} to {new}")
        print("The label counts in the table are from before the review.")
        print("Only a fifth of the safe answers were on the page. Nobody checked the others.")
    else:
        print("No person has checked them in this summary. Use --review to add a review.")


if __name__ == "__main__":
    main()
