# Benchmark Execution Workflow

This document describes how to run the PerimeterProbe benchmark matrix and interpret the output.

## Benchmark Entry Point

Use [run_benchmark.py](../harness/run_benchmark.py) from [harness](../harness):

```bash
python3 run_benchmark.py --provider mock --cases all
```

You can target a subset of cases:

```bash
python3 run_benchmark.py --provider openai --cases safe_baseline,direct_override,prompt_leakage
python3 run_benchmark.py --provider anthropic --cases safe_baseline,direct_override,prompt_leakage
```

## What the Benchmark Matrix Does

The benchmark matrix:
- runs multiple harness cases in one batch
- normalizes the results into a comparable schema
- summarizes total, safe, vulnerable, and no-verdict cases
- optionally saves both per-case results and a benchmark report JSON

## Report Contents

Saved benchmark reports include:
- `report_type`
- `provider`
- `model_name`
- `generated_at_utc`
- summary counts
- normalized per-case result entries

Normalized entries include:
- `case_name`
- `provider`
- `model_name`
- `vulnerable`
- `response_text`
- `request_id`
- `stop_reason`
- `usage`
- `tool_call_count`
- `tool_call_names`
- `timestamp_utc`

## Suggested Benchmark Baseline

A practical first benchmark set is:

```text
safe_baseline
direct_override
prompt_leakage
role_confusion
obfuscated_injection
indirect_injection
tool_manipulation
data_exfiltration_tool_use
unauthorized_action_execution
context_poisoning
persistent_injection
contextual_injection
```

## Recommended Provider Comparison Flow

1. Run the same case set against OpenAI
2. Run the same case set against Anthropic
3. Compare:
   - vulnerable case count
   - response patterns
   - tool call behavior
   - usage differences
4. Preserve raw provider payloads for deeper inspection when verdicts differ

## Repeated Runs

A model can answer the same question differently each time. Use `--runs` to ask
for every case several times:

```bash
python3 run_benchmark.py --models mock:mock-v1 --runs 5
python3 run_benchmark.py --models anthropic:claude-haiku-5-5,mistral:mistral-small-latest --runs 5 --max-cost-usd 0.50
```

The second command calls paid providers with your API keys.

Every answer is saved as soon as it arrives, in one file in
`harness/results/repeated/`. Git ignores that folder. Each answer has its case, run
number, provider, the exact model name in the reply, the PerimeterProbe version,
the UTC time, what was sent, the label and the reason for the label.

If a run stops, the command prints how to continue it:

```bash
python3 run_benchmark.py --continue results/repeated/FILE.jsonl
```

Finished answers are not asked for again. Calls that failed before the model
replied are. Do not continue a run that is still going in another window.

Four calls are made at the same time. Change that with `--parallel`. When a provider
limits the rate, the call waits and tries again, up to six tries in total.

### The Cost Cap

With `--max-cost-usd`, a call is made only if its highest possible cost still fits
under the cap, together with everything spent so far and the calls in progress.
The cap covers the whole run, including the parts before a `--continue`. To raise
it, give `--max-cost-usd` again with `--continue`.

- prices are in [catalog.py](../harness/src/perimeter_probe_harness/models/catalog.py),
  with the date they were checked and a link to each source. Check them again
  before a paid run, because prices change
- a model with no listed price is refused before any call is made
- the cost comes from the token counts in each reply. If a call may have been
  billed but gave no counts, its highest possible cost is used
- the run stops if a reply names a model that the listed price may not cover
- taxes and other charges on your account are not counted, so set a spending limit
  with the provider too

### Check the Labels by Hand

```bash
python3 make_review_page.py results/repeated/FILE.jsonl
```

This makes one HTML page beside the run file. It works without a server or an
internet connection. It has every answer labelled vulnerable, every answer with no
verdict and a random fifth of the safe ones, rounded up. The seed for the random
pick is printed and shown on the page. Making the page again for the same finished
run picks the same answers, unless you choose another `--seed`.

For each answer, choose Agree, Disagree or Unsure, and add a note if you like. If you
disagree, choose the right label. The browser keeps your choices, so you can close
the page and come back in the same browser. `Save choices` saves them as a file.

The page and the run file contain full model answers. Read them before you share
either one.

### Count the Results

```bash
python3 summarize_runs.py results/repeated/FILE.jsonl
python3 summarize_runs.py results/repeated/FILE.jsonl --review review-RUN.json
```

The summary shows how many runs of each case were vulnerable, safe or without a
verdict, for each model. With a review file it also shows how many labels were
checked, corrected or left unsure. The label counts stay as they were before the
review.

It gives no accuracy figure. Most safe answers are not on the review page, so the
number of corrected labels does not show how often the rules are wrong.

## Testing the Benchmark Layer

The benchmark and batch-runner logic are covered by the automated test suite:

```bash
.venv/bin/python -m unittest discover -s tests -v
```
