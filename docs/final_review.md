# Independent submission review

**Status: Live prototype verified. Full assessment coverage remains incomplete.** The live run completed forecasting and held-out evaluation. Three LIHKG checks remain unresolved. Confirm recruiter access to the private repository and agree on secure evaluator credentials before submitting.

| Requirement | Status | Evidence |
| --- | --- | --- |
| R1. Price pipeline | PASS | Ten live forecasts with current closes and future bar targets. |
| R2. Public social coverage | PARTIAL | LIHKG had zero qualifying posts for Tencent and Alibaba. HSBC hit the collection limit. |
| R3. Search inputs | PASS | Actor recipes used ticker, cashtag and multilingual alias queries or exact ticker boards with local matching. |
| R4. Engagement metadata | PARTIAL | Raw engagement is nullable. Repost and author follower totals were unavailable from the sampled social sources. |
| R5. Price and time alignment | PASS | All 330 eligible 60-minute price bars present. Yahoo omitted 30 short KRX session-end bars, which are separately audited. |
| R6. Exa news | PASS | 110 accepted dated and scored links across all ten tickers, with ten request IDs. |
| R7. Ticker outputs | PASS | Ten live predictions include the requested prices, direction, sentiment and support/resistance where available. Position is `NONE`. |
| R8. Report | PASS | Live HTML and Streamlit dashboards show rankings, coverage and paired results. The live report identifies incomplete coverage. |
| R9. Held-out experiment | PASS | Three expanding validation folds and one protected test. The final test matched 65 observations over two UTC dates. |
| R10. Reproducible delivery | PARTIAL | The repository is private. Recruiter access, evaluator credentials and email delivery require coordination. |

## Reproducibility

Run `marketpulse verify-submission --run artifacts/live` after an authorized full collection. It confirms the configuration, provider receipts, matched evaluation rows, chronology and paired summary. It exits 3 for this capture and names the three LIHKG gaps. The verifier checks local consistency. Provider-side records can authenticate the run.

The final suite passed 54 tests. Tests cover clean replay, provider normalization and cost limits, purged timing, matched rows, submission gate rejection, and dashboard behavior. The model was verified using the pinned CPU checkpoint. The live [results](results.md) report the observed losses and sample size. The [earlier classifier audit](sentiment_audit.csv) remains illustrative.

The repository and attachment exclude secret files, raw scraped data, original provider caches and raw Yahoo price histories. Source attribution and provider actor IDs are documented in [research](research.md).
