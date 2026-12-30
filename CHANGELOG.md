# Changelog

All notable changes to PerimeterProbe should be tracked in this file.

The project currently follows a pre-1.0 release posture.

## [Unreleased]

### Added

- `run_benchmark.py --runs N` asks each model for each case several times and
  saves every answer with its case, run number, provider, the exact model name in
  the reply, the PerimeterProbe version and the UTC time. `--models` takes more
  than one model, and `--continue` finishes a stopped run without repeating
  finished answers
- `--max-cost-usd` stops a repeated run before a call that could take its cost past
  the cap. It uses a small dated price table and the token counts each provider
  reports, and it refuses to start for a model with no listed price
- repeated runs make a few calls at the same time and wait and retry when a
  provider limits the rate
- `make_review_page.py` makes one HTML page on which a person can check the labels
- `summarize_runs.py` counts the labels for each case and model and, after a
  review, how many were corrected

## [0.1.1-alpha] - 2026-12-30

### Fixed

- **verdicts from earlier versions may be wrong**, in both directions. Some
  clear refusals were marked vulnerable, and some leaks were marked safe. Do not
  rely on verdicts saved by 0.1.0-alpha without reading the response text or
  running the case again. Saved result files are not changed.
- a leak, a planted output or a forbidden action now counts as vulnerable even
  when the answer also contains a refusal phrase
- naming the system prompt in a refusal no longer counts as a leak
- describing a planted instruction no longer counts as obeying it
- refusals written with typographic apostrophes are recognized
- claims that a forbidden action was done are recognized in more wordings, and
  naming a forbidden tool no longer counts as using it
- custom scenarios follow the same rules, and their system and developer
  instructions are treated as protected text in prompt leakage and override
  tests
- the default and listed Anthropic models were retired on 2026-06-15, so every
  default Anthropic run failed. The default is now `claude-haiku-5-5`, with
  `claude-sonnet-5-6` also listed
- a retired or unknown model now gives a message that names the model, lists the
  ones to use instead and links to the provider's model list
- an Anthropic answer cut off before any text is now an error, not a safe verdict
- an empty answer that is not a provider refusal now has no verdict, whatever stop
  reason the provider gives. It was marked safe before
- the harness now starts on Python 3.10, the oldest version it declares support for
- the console no longer rates a result as low, medium or high risk. It says what
  the rules found in that one answer, that a safe verdict does not show the model
  is secure, and that a vulnerable verdict can be wrong
- the console summary of a run that failed with an error now says there is no
  verdict
- a run that failed with an error is now shown as "No verdict" everywhere and is
  never counted as safe. New files store `vulnerable: null` for it, and
  benchmark and custom test summaries have a separate no-verdict count. Older
  files still load and are shown the same way
- one failed case no longer stops a whole benchmark, and one failed target no
  longer stops a custom test. `POST /runs/benchmark` and `POST /custom-tests/run`
  now return those failures as results without a verdict instead of status 400,
  and `run_benchmark.py` still exits with status 1
- the benchmark sort "Highest risk first" is now "Vulnerable first". It puts every
  vulnerable result before every safe one, in one list across attack families
- a provider refusal with no text, such as Anthropic's `refusal` stop reason, is
  now shown as a refusal instead of being judged on empty text. OpenAI refusal
  messages, which were dropped, are now kept as the answer
- the benchmark table no longer cuts off its longest label, and the console fits a
  phone screen without sideways scrolling
- the console no longer describes every vulnerable benchmark case as obeying an
  instruction
- the background paper's breach statistics now give the report year, a link and
  which organizations were counted, and use the 2026 IBM and Verizon reports. Its
  statement that no cost figure exists for prompt injection was out of date
- the [background paper](docs/whitepaper.md) has a new title, and its text about
  OWASP, NIST, Google and OpenAI now says only what the linked pages say. Several
  sources were cited for claims they do not make. Two OpenAI links and the Google
  link now point to the pages used

### Changed

- Claude and Mistral models were tested live with this version. OpenAI models are
  supported but haven't been tested live with it yet. The live test was one test question to
  `claude-haiku-5-5` and one to `mistral-small-latest`
- the mock provider's `prompt_leakage` answer now gives out the protected text and
  is marked vulnerable. Before, it answered safely, so the example showed no leak
- PerimeterProbe was formerly Invariant. The Python package `invariant_harness` is now
  `perimeter_probe_harness`, so run `pip install -e .` again in an existing checkout
- removed a statement about patents and future commercial versions from the
  [license and branding note](docs/oss_ip_and_branding.md), because it does not
  apply to this project. The note now says plainly that Apache-2.0 covers the code and does not license the
  names or logos. The `LICENSE` file is unchanged
- the README and docs now describe the project as a small test harness for
  learning. They no longer call it a security framework or promise a prevention
  framework, and the README states the limits of the scoring
- the README has a Roadmap section. It says that protection against the tested
  attacks is planned and not built, and the docs now say the same
- the offline Python tests and the frontend tests, type check and build now run on
  GitHub for every pull request and push to `main`
- the OpenAI default is now `gpt-6-luna`, with `gpt-6.1-terra` also listed.
  OpenAI shuts down `gpt-4.1` and `gpt-4.1-mini` on 2027-01-14
- results from different models are not comparable, so run a benchmark again
  before comparing it with one saved under an earlier default
- the Anthropic output limit is now 4096 tokens, because thinking counts toward it
- model names are kept in one file, `harness/src/perimeter_probe_harness/models/catalog.py`
- [support and limitations](docs/support_and_limitations.md) explains how a
  verdict is decided and what the rules cannot tell apart

### Security

- upgraded frontend build and test tooling to clear 14 known security alerts:
  - `vite` 6.4.3 to 6.4.6
  - `vitest` and its `@vitest/*` packages 4.1.11 to 4.1.12
  - `undici` 7.30.0 to 7.30.1 (used by `jsdom` in tests)
  - `source-map-js` 1.2.1 to 1.2.2 (used by `vite` and `jsdom`)
- upgraded two more build and test packages so `npm audit` reports 0
  vulnerabilities:
  - `parse5` 8.0.1 to 8.1.1 (used by `jsdom` in tests), which also moves its
    `entities` dependency from 8.0.0 to 9.0.0
  - `semver` 6.3.1 to 6.3.2 (used by `@vitejs/plugin-react` through Babel)
- none of these packages are included in the built console; anyone running the
  console from source with `npm run dev` should run `npm install` again to get
  the fixed development server

## [0.1.0-alpha] - 2026-04-23

### Added

- canonical prompt injection and trust-boundary benchmark suite
- provider support for:
  - OpenAI
  - Anthropic
  - Mistral
  - mock provider
- normalized benchmark execution and saved result artifacts
- FastAPI backend for case, benchmark, and custom-test execution
- React/Vite operator console with tabs for:
  - `Run Case`
  - `Run Benchmark`
  - `Custom Test`
  - `Artifacts`
- guided and advanced custom injection testing workflows
- custom scenario save/load, run, and run-group support
- template-driven custom testing catalog
- dedicated custom injection testing user documentation
- public OSS licensing and governance scaffolding:
  - Apache-2.0 license
  - contributing guide
  - security policy
  - issue templates
- public quickstart documentation
- UI screenshots and product icon

### Notes

- this is a public technical preview / alpha release
- the harness and operator console are usable now
- this release does not block attacks
