# Data dictionary

Report paths are relative to one run directory. The manifest records the mode, source of evidence, UTC window, configuration fingerprint, dependency versions, stages and artifacts. Ticker identifiers are strings with exchange-specific leading zeros.

| Artifact | Contents |
| --- | --- |
| `bars.csv` | Exchange, ticker, currency, start/end UTC, OHLCV, provider and vendor adjustment policy. Includes available short bars for diagnostics. |
| `coverage.csv` | Counts and status by asset and provider, dates, rejection counts, engagement missingness and full/short bar coverage. |
| `daily_coverage.csv` | Per-asset/source UTC day counts, including zeros for the bounded window. The first and last dates can be partial. Compare with provider status before interpreting zeros. |
| `provenance.json` | Input recipes and actual lookup receipts when available, including Apify actor/build/run/dataset IDs and Exa request IDs. Empty in synthetic or price-only runs. |
| `data_bundle.json` | Private, scored normalized records and price bars for offline replay. Contains collected text in a live run. |
| `history.csv` | Causal features at bar cutoffs throughout the testable window. Label columns `actual_price` and `actual_return` may be empty. |
| `evaluated_predictions.csv` | Matched out-of-sample actual and predicted prices and returns, model, split, fold, cutoff and target. |
| `folds.csv` | Fit and evaluation time bounds, max target times, row counts, timestamp group counts and purged rows. |
| `metrics.csv` | Validation and test metrics for pooled returns, exchange-level returns and per-asset returns and prices. |
| `held_out_comparison.csv` | Paired held-out return MAE deltas in basis points, win/tie/loss counts and distinct UTC cutoff days, overall and per exchange. |
| `largest_test_errors.csv` | The 30 largest absolute return errors in held-out comparisons, with model, ticker and timing. |
| `forecasts.csv`, `forecasts.json` | Latest current price and timestamp, n+1 forecast when available, direction, support/resistance, nullable sentiment, 10-day counts and position. |
| `news.csv` | Article title, publisher, source link, publication time and score. |
| `report.html` | Standalone visual report based on the run's local artifacts. |

The normalized event schema carries source, source record ID, ticker, exchange, text, title, URL and canonical URL, timestamp quality, UTC publication and collection, language guess, match alias, and nullable engagement fields. Model fields add the checkpoint, revision and three class probabilities, polarity and uncalibrated confidence. Optional numeric metadata use null for unavailable values and 0 only for an observed zero.
