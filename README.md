# MarketPulse AI

MarketPulse compares price-only and sentiment-based forecasts for the next eligible one-hour bar across five Hong Kong and five South Korean stocks. The dashboard ranks the assets by ten-day social mentions, sentiment or predicted direction.

**Readiness.** A real ten-asset run produced forecasts and held-out results. LIHKG returned no qualifying Tencent or Alibaba posts, and HSBC hit a collection cap. See the [live results](docs/results.md) and [readiness audit](docs/final_review.md). The offline demo uses synthetic data.

For a short reproduction and evidence walkthrough, see the [reviewer guide](docs/reviewer.md).

## Run the offline demo

Use Python 3.12 and [uv](https://docs.astral.sh/uv/). Run these commands from this folder. Each pipeline run creates a new output directory.

```sh
uv sync --locked --python 3.12
uv run --no-env-file marketpulse doctor
uv run --no-env-file marketpulse run --mode replay --output artifacts/demo-run
MARKETPULSE_RUN_DIR=artifacts/demo-run uv run --no-env-file streamlit run app.py
```

Open `artifacts/demo-run/report.html` for a static report. The dashboard reads local artifacts and does not call providers. To reproduce a previous analysis using a local scored snapshot, run:

```sh
uv run --no-env-file marketpulse run --mode replay \
  --bundle artifacts/demo-run/data_bundle.json --output artifacts/demo-runed
```

The snapshot must match the configured universe and settings. This command uses neither provider credentials nor model downloads. Preserve the output directories if you want to compare manifests.

## Collect real data

The program reads provider keys from its process environment. Set `APIFY_API_TOKEN` and `EXA_API_KEY` through your shell's secret manager or trusted launcher. `.env.example` names the two settings. The CLI reads only its process environment. If you use a trusted local credential file, `uv run --env-file .env marketpulse doctor` loads it without displaying values. For live modeling, install the optional CPU inference dependencies. The first use downloads a pinned public checkpoint of about 600 MB including the tokenizer.

```sh
uv sync --locked --extra live --python 3.12
uv run --no-env-file marketpulse doctor
uv run --no-env-file marketpulse run --mode prices --output artifacts/prices
uv run --no-env-file marketpulse run --mode live --smoke --output artifacts/live-smoke
uv run --no-env-file marketpulse run --mode live --output artifacts/live
```

The two live commands consume credits. Check the providers' usage and pricing before running them. Freeze a single UTC timestamp with `--as-of` and reuse it when retrying. The smoke command uses one asset per exchange and intentionally produces an incomplete manifest. The full run starts at most 17 Apify runs and 10 Exa searches. Apify uses a default cap of $0.25 per run where the provider enforces that setting. Exa charges separately for searches and optional highlights. Actor information and pricing references are in [Data feasibility](docs/research.md).

- Set `--as-of 2026-12-20T09:00:00Z` to freeze a window explicitly. Yahoo's intraday data have a limited retention period. A past collection approximates historical availability using reported publication times.
- Keep `data/cache` private. Reuse the same `--as-of` and cache, with a new output directory, to retrieve completed requests and resume recorded Apify runs. The program never automatically repeats a potentially billable POST after an ambiguous failure.
- If a receipt says `submission_unconfirmed`, review the provider console for the original request or actor run. Preserve the receipt. Remove only that marker after confirming provider-side that no request was accepted and that a new request may be charged.
- Exit codes are `0` for a completed requested stage or synthetic replay, `2` for failure, and `3` for an incomplete collection or evaluation. Check `manifest.json` and `coverage.csv` before interpreting a run.

Inspect a full live run before submitting:

```sh
uv run --no-env-file marketpulse verify-submission --run artifacts/live
```

The verifier checks local coverage, provider receipts, forecasts, and the held-out time split. It reports repository access and evaluator credential transfer as manual checks. `held_out_comparison.csv` shows paired MAE changes in basis points and the number of distinct evaluation days.

## Sources and horizon

| Exchange | Public social sources | Price currency |
| --- | --- | --- |
| HKEX | LIHKG, Telegram | HKD |
| KRX | Naver Finance discussion boards, Telegram | KRW |

| Actor | ID | Build |
| --- | --- | --- |
| LIHKG search and threads | `PJDFRxJdpPknN9nYn` | `1.0.21` |
| Naver Finance stock discussions | `xXFbG2oX6UpaPtcTC` | `0.1.6` |
| Telegram public channels | `F99J9K6iYnn7pifUx` | `0.5.2` |

Exa supplies recent news. Yahoo Finance supplies 15-minute observations, which the pipeline aggregates inside exchange sessions. Model decisions use full 60-minute bars. Shorter session-end bars are audited separately. Yahoo omitted all 30 expected final KRX half-hours across the five tickers during the verified window. The current price refers to the latest eligible hourly close. The dashboard reports position as `NONE`.

See [Methodology](docs/methodology.md), [Data dictionary](docs/data_dictionary.md), [QA](docs/qa.md) and [Submission readiness](docs/final_review.md).

## Verify

```sh
uv lock --offline --check
uv run --no-env-file pytest -q
uv run --no-env-file ruff check .
uv run --no-env-file ruff format --check .
```
