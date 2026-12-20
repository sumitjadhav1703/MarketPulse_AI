# MarketPulse AI

MarketPulse compares price-only and sentiment-based forecasts for the next eligible one-hour bar across five Hong Kong and five South Korean stocks. The dashboard ranks the assets by ten-day social mentions, sentiment or predicted direction.

**Readiness.** The Python pipeline and reviewer demo work offline. Authenticated Exa testing covered all ten assets. Live forecasting requires a permitted hourly price file, and the social sources remain disabled until authorization is established. Use the [source-access review](docs/source_access.md) and [readiness audit](docs/final_review.md). Earlier market-data reports are superseded.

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
  --bundle artifacts/demo-run/data_bundle.json --output artifacts/demo-replay
```

The snapshot must match the configured universe and settings. This command uses neither provider credentials nor model downloads. Preserve the output directories if you want to compare manifests.

## Run with a permitted price export

Use a CSV your provider permits you to analyze. Include `exchange,ticker,currency,bar_start_utc,bar_end_utc,open,high,low,close,volume`. Preserve leading zeros and include explicit UTC offsets. Supply hourly session-aligned bars. The importer verifies timestamps, duplicates, OHLCV, and exchange-session boundaries. Try `--mode prices` with the same input options to validate the file before using Exa credits.

```sh
uv sync --locked --extra live --python 3.12
uv run --env-file .env marketpulse run --mode live \
  --price-bars /path/to/permitted-hourly-bars.csv --price-source "your authorized provider" \
  --output artifacts/live
uv run --no-env-file marketpulse verify-submission --run artifacts/live
```

Set `EXA_API_KEY` in your process environment or trusted local credential file. The first live analysis downloads the pinned CPU checkpoint and tokenizer. Exa retrieval can consume credits. Use `--as-of` to freeze the cutoff for reproducibility. Keep the supplied file, caches and private snapshots out of Git.

Exit code `0` means the requested stage or synthetic demo completed. Exit code `2` means execution failed. Exit code `3` means the full assessment evidence is incomplete.

## Sources and horizon

| Exchange | Social candidates excluded from the live run | Price currency |
| --- | --- | --- |
| HKEX | LIHKG, Telegram | HKD |
| KRX | Naver Finance discussion boards, Telegram | KRW |

| Candidate actor (live use disabled) | ID | Build |
| --- | --- | --- |
| LIHKG search and threads | `PJDFRxJdpPknN9nYn` | `1.0.21` |
| Naver Finance stock discussions | `xXFbG2oX6UpaPtcTC` | `0.1.6` |
| Telegram public channels | `F99J9K6iYnn7pifUx` | `0.5.2` |

Exa supplies recent news. The price importer checks eligible 60-minute bars against both exchange calendars. The current price is the latest eligible hourly close. The dashboard reports position as `NONE`.

See [Methodology](docs/methodology.md), [Data dictionary](docs/data_dictionary.md), [QA](docs/qa.md) and [Submission readiness](docs/final_review.md).

## Verify

```sh
uv lock --offline --check
uv run --no-env-file pytest -q
uv run --no-env-file ruff check .
uv run --no-env-file ruff format --check .
```
