# Reviewer guide

MarketPulse tests whether public social discussion and recent news improve next-hour stock forecasts across HKEX and KRX. The reproducible demo compares persistence, price-only Ridge and sentiment Ridge on the same held-out rows. Live forecasting requires a permitted price export. Authenticated Exa news retrieval has been verified separately. The source review explains the excluded social data.

## Reproduce in three commands

```sh
uv sync --locked --python 3.12
uv run --no-env-file marketpulse run --mode replay --output artifacts/reviewer-demo
uv run --no-env-file pytest -q
```

Open `artifacts/reviewer-demo/report.html` to see the exchange rankings and evaluation. This run uses generated data and is labeled synthetic. For the interactive report, point `MARKETPULSE_RUN_DIR` at the run directory and use `uv run --no-env-file streamlit run app.py`.

## What to inspect in a live run

1. **Coverage.** Check the restricted social-source entries, recent Exa links, and the ten-day UTC window in `coverage.csv` and `daily_coverage.csv`. Read `provenance.json` for Exa request IDs. Social actor IDs document candidate adapters separately.
2. **Time split.** Check `folds.csv` for training labels strictly earlier than each evaluation cutoff.
3. **Model comparison.** Read `held_out_comparison.csv` alongside `metrics.csv`. A negative MAE delta in basis points favors sentiment. Wins and losses are paired by asset and bar. The distinct cutoff-day count shows how short the test period is.
4. **Forecasts.** Check `forecasts.json` for the latest eligible hourly close, future target timestamp, direction, support and resistance.

Run `uv run --no-env-file marketpulse verify-submission --run artifacts/live` against a new local live capture. Until a permitted price export and social access are available, the demo and Exa retrieval evidence are the supported handoff. It checks local evidence. Verify provider receipts and recruiter access independently.

Publication metadata approximates what the model would have known historically. Edited or deleted posts, sampling limits and a short evaluation period can affect the comparison. See [methodology](methodology.md) and the [readiness audit](final_review.md).
