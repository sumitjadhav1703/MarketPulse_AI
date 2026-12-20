# Submission readiness

**Status: The software and synthetic replay are verified. The live assessment remains incomplete.** The current release excludes unapproved social and price sources. See [source access](source_access.md).

| Requirement | Status | Evidence |
| --- | --- | --- |
| R1. Next-bar forecast | Implemented and tested | Ten synthetic forecasts. New live evaluation requires an approved hourly price export. |
| R2. Two social sources per asset | Blocked | Provider authorization or acceptable replacements remain unresolved. |
| R3. Ticker, cashtag and keyword queries | Implemented | Query recipes and matching logic have offline tests. |
| R4. Social fields and engagement | Blocked | The schema distinguishes unknowns and real zeroes. No cleared live social records are available. |
| R5. UTC prices | Implemented | The importer validates supplied OHLCV and both exchange calendars. |
| R6. Exa news | Verified live | 110 accepted dated articles across ten tickers. |
| R7. Per-asset output | Verified on replay | Prices, direction, position, support and resistance are exported. |
| R8. Visual rankings | Verified on replay | The dashboard and static report support the requested rankings. |
| R9. Held-out experiment | Verified on replay | Matched timestamp groups, purged folds and protected final test. Authorized live price evidence remains pending. |
| R10. Handoff | Applicant owned | Private repo, package and email draft are available. Recruiter access, credentials and email are separate. |

The repository and review archive exclude credential values, user-generated source text, original receipts and raw market histories. The earlier mixed-source and price-and-news archives are superseded by the current package.
