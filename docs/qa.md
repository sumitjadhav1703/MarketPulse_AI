# Quality assurance

The tests exercise public inputs and outputs independently of the implementation. Provider-shaped payloads and the demo run are synthetic. They establish behavior under controlled inputs and do not establish live source coverage or model performance.

| Plan area | Regression evidence |
|---|---|
| Ingestion | Time zone and publication bounds, multilingual relevance, duplicate identifiers, observed zero versus missing counters, error versus empty result, and credential-safe failure output |
| Alignment | Market holidays, midday break, partial bars, exact cutoffs, publication timing, and missing bars |
| Forecasting | Causal price and sentiment features, next eligible target on the same ticker, walk-forward grouping, target purging, identical comparison rows, and per-asset cutoff during pooled refit |
| Sentiment | Class order, score bounds, ambiguous or empty text, and repeat input |
| Reporting | Deterministic sort, distinct forecasts and evaluated predictions, coherent timestamps, currencies, support/resistance, and daily counts reconciled to source totals |
| Reproduction | CLI run without network or credentials, required artifacts, and Streamlit smoke test |

## Reproduce the checks

```sh
uv sync --locked --python 3.12
uv run --no-env-file pytest -q
uv run --no-env-file ruff check .
uv run --no-env-file ruff format --check .
```

An independent clean installation resolved the lock on macOS arm64 with Python 3.12.13. The clean environment was created outside the repository using cached wheels and `uv sync --offline --locked --python 3.12`. The lock check, Ruff lint, and Ruff format checks passed. The full suite passed 35 tests in 4.17 seconds. The run reported 27 calendar and dependency deprecation warnings.

The replay test removes both provider credentials from its process before running the CLI and rejects socket connections. It checks all ten tickers, the two exchange currencies, forecasts later than the replay cutoff, historical targets at or before that cutoff, and explicit synthetic provenance. A saved bundle reproduces the forecasts and metrics. The Streamlit test verifies the synthetic banner, both exchange filters, and sentiment sorting. The static report test verifies both markets and synthetic provenance.

Three regressions found during QA now have passing tests. Naver error notices affect source coverage. A failed LIHKG detail request preserves usable search results. Synthetic data bundles round trip through the loader and keep their provenance.

Authenticated provider checks and a live scoring run are separate from this suite. See the final review for verified source and submission status.

The final source-access revision passed 66 tests. Added checks cover restricted sources, missing engagement, and validated market-data imports. The importer preserves ticker zeros, normalizes offsets, checks the exchange calendar, and rejects invalid or duplicate bars. Older live bundles without a permitted price input fail before the model runs.
