# Live results

The ten-asset run froze data at 2026-12-20 18:00 UTC. It fit and evaluated all three models, scored 834 records, and wrote ten next-hour forecasts. Collection remains incomplete.

| Live data | Observations |
| --- | ---: |
| Eligible Yahoo Finance hour bars in the collection window | 330 |
| LIHKG posts | 12 |
| Naver posts | 482 |
| Telegram posts | 230 |
| Exa news articles | 110 |

Apify returned 15 run/dataset receipts, and Exa returned 10 request receipts. HKEX coverage has three gaps. LIHKG returned zero qualifying records for Tencent and Alibaba and hit its collection limit for HSBC after eight usable records. A targeted keyword search and separate finance-board run did not recover in-window Tencent or Alibaba matches. Xiaomi and BYD had three and one usable LIHKG records, respectively. Each Naver request returned 99 raw rows despite a requested limit of 150. The dataset pagination total confirmed the delivered count. Four of the five Naver tickers had records on only one or two UTC dates.

## Protected final holdout

Return errors use basis points. All three models predicted the same 65 observations on December 17–18 UTC.

| Model | Return MAE | Return RMSE | Direction accuracy |
| --- | ---: | ---: | ---: |
| Persistence | 57.87 bp | 91.49 bp | 24.62% |
| Price-only Ridge | 60.23 bp | 93.68 bp | 32.31% |
| Price + sentiment Ridge | 203.40 bp | 461.18 bp | 41.54% |

Sentiment Ridge was 143.17 bp worse than price-only Ridge on paired return MAE. It had lower absolute error on 28 of 65 individual predictions and higher directional accuracy. That directional result did not translate into better price forecasts. Persistence had the lowest held-out MAE. Two dates and incomplete source coverage limit what this experiment establishes.

The repository provides an offline reviewer demo and the live-run procedure. The live evidence attachment contains a static report and aggregated evaluation and coverage data. See the [reviewer guide](reviewer.md).
