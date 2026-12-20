# Data feasibility and research

The source and actor findings below document feasibility probes. The [source-access review](source_access.md) supersedes those probes for decisions about data use and release evidence.

Checked December 20, 2026. The [original assignment](https://docs.google.com/document/d/1t-SSYC_thT-PEUYDyta4zqmuYTjk9kPlYmK5g4gYE2Y/edit) requires five assets and two listed social sources per exchange over ten days, Exa news, and held-out n+1 validation. It gives no bar interval. The duplicated Korean source list adds no market. The recruiter’s December 21 deadline governs.

Public actor metadata, default-build OpenAPI schemas, provider documentation, and public Telegram previews were checked without credentials. The lead verified 15-minute Yahoo bars for one asset per market. No Apify runs or Exa requests were started during feasibility work. Actor output samples below come from published provider documentation.

## Social sources

| Market | Source and actor | API actor ID | Default build checked |
| --- | --- | --- | --- |
| HKEX | [LIHKG search and threads](https://apify.com/claude_code_reviewer/lihkg-scraper-en) | `PJDFRxJdpPknN9nYn` | `1.0.21` |
| HKEX, KRX | [Telegram public channels](https://apify.com/benchmarked/telegram-channel-scraper) | `F99J9K6iYnn7pifUx` | `0.5.2` |
| KRX | [Naver Finance discussion boards](https://apify.com/hgservices/naver-stock-discussion-scraper) | `xXFbG2oX6UpaPtcTC` | `0.1.6` |

**LIHKG.** Search with ticker, cashtag, and local-language aliases. Fetch full threads from the resulting IDs where available. Search is capped per keyword. Thread retrieval is capped by thread count and by reply floor. `dateFrom` uses `MM/DD/YY` or a relative interval and filters thread *activity*, so enforce the exact UTC publication window on each normalized record. Leave optional billable AI labels disabled. The thread and reply schemas expose `created_at`, like counts and body text. Search may return a title without the body. The original candidate `thescrapelab/lihkg-posts-replies` accepts thread and category URLs only and requires Restricted resource access. [LIHKG selected schema](https://api.apify.com/v2/acts/PJDFRxJdpPknN9nYn/builds/default/openapi.json) · [Original candidate schema](https://api.apify.com/v2/acts/LglGOvjs9zaGTR2vi/builds/default/openapi.json)

```json
{"mode":"search","keywords":["00700","$0700","騰訊"],"order":"desc_reply_time","dateFrom":"12/10/26","maxItems":10,"aiLabels":false}
```

```json
{"mode":"thread","threadIds":["<thread ID from search>"],"maxItems":10,"maxReplies":10,"aiLabels":false}
```

**Telegram.** The selected actor accepts multiple public channels, UTC date bounds, and a cap per channel. The default build documents whole-word keyword matching. A bounded channel sample with local ticker, cashtag and alias matching preserves policy control and avoids depending on whole-word handling for Traditional Chinese. A sample can miss relevant posts on busy days. `type=post` includes `channel`, `postId`, `url`, `date`, `text`, `views` and `reactionsByEmoji`. The optional `channel` record carries `subscribers`. This is channel audience, not author followers. Treat emoji reactions separately from likes unless an explicitly defined like reaction is available. Telegram rounds large view and reaction counts. [Telegram schema](https://api.apify.com/v2/acts/F99J9K6iYnn7pifUx/builds/default/openapi.json)

```json
{"channels":["StockIntelligence"],"dateFrom":"2026-12-10","dateTo":"2026-12-20","maxPostsPerChannel":200,"includeChannelInfo":true,"onlyNew":false}
```

- HKEX public preview checks found Tencent (`00700`), Alibaba (`09988`), Xiaomi (`01810`), BYD (`01211`) and HSBC (`00005`) in the published channel between December 16 and 18 UTC. Many posts are market bulletins, which can contribute mention counts with limited sentiment content. [StockIntelligence](https://t.me/s/StockIntelligence)
- KRX public preview checks found Samsung Electronics, SK Hynix, Hyundai Motor and LG Energy Solution in `wowtv_official` between December 17 and 18 UTC. A `stock_messenger` search for `네이버` had a December 17 match, but `네이버` can be a publisher label. Company context and the stock code are needed to confirm NAVER equity coverage. [Korea Economic TV](https://t.me/s/wowtv_official) · [Stock Messenger](https://t.me/s/stock_messenger) · [Value Investment Club](https://t.me/s/corevalue)
- The original `clearfeed/telegram-channel-scraper` exists, but its schema exposes a relative `postedWithinDays` filter and no absolute end date. `ownscraper/telegram-scraper` has absolute UTC dates and keyword search, but documents a Free plan limit of one channel or keyword and 20 posts per run. [Clearfeed schema](https://api.apify.com/v2/acts/uu4osjZy93hKePqSp/builds/default/openapi.json) · [Ownscraper limitations](https://apify.com/ownscraper/telegram-scraper)

**Naver.** Use exact zero-padded KRX stock codes for dedicated discussion boards. `dateFrom` is a date in Korea time. `maxResults` caps posts per stock, newest first. A busy board can hit the cap before reaching the start of the ten-day window. Separate `notice` rows from actual posts. Exclude automated `itemNewsPrice` alerts, which reflect price moves and could make a sentiment comparison misleading. The provider documents `writtenAt` with a KST offset and `scrapedAt` in UTC. `views` and `likes` may be available. The source does not document repost totals or follower counts. [Naver schema](https://api.apify.com/v2/acts/xXFbG2oX6UpaPtcTC/builds/default/openapi.json)

```json
{"stocks":["005930","000660","005380","035420","373220"],"dateFrom":"2026-12-10","maxResults":150}
```

A successful provider response can still be incomplete. Check publication bounds, ticker-by-source and daily counts, cap exhaustion, source notices, engagement missingness, and whether news and social data mention the correct listing. Preserve post IDs, URLs, actor IDs, build, and actual run and dataset IDs after collection. An unauthenticated schema check yields no dataset IDs or live coverage evidence.

## Fees and credentials

Apify’s Free plan lists $5 prepaid usage per month and no pay-as-you-go. The checked actor pages list LIHKG’s $0.005 start fee, $0.002 per search row, $0.008 per thread and $0.003 per reply. Telegram lists $0.50 per thousand post rows and $0.0005 per channel record on Free. Naver lists pricing from $1 per thousand delivered posts. All prices may change. Bound collection using actor input limits and the run charge cap, verify remaining credits, and review any truncation before interpreting coverage. The credential file was outside feasibility scope. [Apify pricing](https://apify.com/pricing) · [LIHKG actor pricing](https://apify.com/claude_code_reviewer/lihkg-scraper-en) · [Telegram actor pricing](https://apify.com/benchmarked/telegram-channel-scraper) · [Naver actor pricing](https://apify.com/hgservices/naver-stock-discussion-scraper)

## Exa news

Search per asset with company name, exchange ticker and validated local aliases. The Search API supports publication date bounds and optional page highlights. Results expose `publishedDate`, title, URL and, when requested and available, content. Reject missing publication times from timed features. Verify article relevance locally and treat publication metadata as provider-reported. A page fetched today may reflect later revisions, so retrospective news features remain an approximation. Exa’s Starter plan lists $10 in monthly credits with no payment method required. Actual account balance and authenticated coverage remain unverified. [Exa Search reference](https://exa.ai/docs/reference/search) · [Exa API pricing](https://exa.ai/pricing/)

## Price data and calendars

Yahoo’s public market listings corroborate HKEX symbols `0700.HK`, `9988.HK`, `1810.HK`, `1211.HK`, `0005.HK` and KRX symbols `005930.KS`, `000660.KS`, `005380.KS`, `035420.KS`, `373220.KS`. The lead’s yfinance 1.9.0 five-day 15-minute smoke calls returned 115 rows in HKD for `0700.HK` and 120 rows in KRW for `005930.KS`. The latest Samsung bar started at 14:45 Seoul, earlier than the official 15:30 close. Check all symbols and each interval against the venue calendar and surface missing boundary bars. A public chart endpoint returned HTTP 429 during probing. Successful library calls establish sample availability only. [Yahoo HK listings](https://tw.finance.yahoo.com/hk-market) · [BYD symbol](https://finance.yahoo.com/quote/1211.HK/) · [KRX symbol references](https://finance.yahoo.com/news/south-korea-stocks-slide-president-073907893.html) · [yfinance history source](https://github.com/ranaroussi/yfinance/blob/main/yfinance/scrapers/history.py)

HKEX continuous equity trading generally runs 09:30–12:00 and 13:00–16:00 local time, with half-days and a separate closing auction. KRX regular KOSPI trading generally runs 09:00–15:30 Seoul time. Use the XHKG and XKRX calendars for actual sessions. Align hourly buckets within continuous sessions and require complete component bars. Keep interval choice, close semantics, price adjustments, missing data and coverage explicit in the run manifest. [HKEX trading hours](https://www.hkex.com.hk/Services/Trading-hours-and-Severe-Weather-Arrangements/Trading-Hours/Securities-Market?sc_lang=en) · [KRX market hours](https://global.krx.co.kr/contents/GLB/06/0602/0602010201/GLB0602010201T1.jsp) · [exchange_calendars releases](https://github.com/gerrymanoim/exchange_calendars/releases)

## Sentiment and validation

The Apache-2.0 `Horizon-Labs/multilingual-sentiment-small` checkpoint `3144be6097c0028641c7a270dd3963fd0fd92794` has 141M parameters, roughly 563 MB of model weights plus a 34.4 MB tokenizer, and three labels. The published config maps labels 0, 1 and 2 to negative, neutral and positive. The model card reports general-domain tests in English, Chinese and Korean. It does not establish accuracy on Cantonese stock discussion, code-switching, sarcasm or local financial jargon. Use positive minus negative probabilities as polarity and review a multilingual finance-topic sample before drawing conclusions from live data. [Model card](https://huggingface.co/Horizon-Labs/multilingual-sentiment-small) · [Verified checkpoint config](https://huggingface.co/Horizon-Labs/multilingual-sentiment-small/blob/3144be6097c0028641c7a270dd3963fd0fd92794/config.json)

- Dogu Araci’s *FinBERT: Financial Sentiment Analysis with Pre-trained Language Models* reports gains on financial sentiment classification datasets. It motivates checking domain errors in a general multilingual classifier. Those results do not establish local-language performance or price predictability. [Paper](https://arxiv.org/abs/1908.10063)
- Johan Bollen, Huina Mao and Xiao-Jun Zeng’s *Twitter mood predicts the stock market* examines aggregate Twitter mood and daily DJIA movements. Its source, sample and forecast horizon differ from this assessment. Treat it as motivation for a baseline-controlled experiment. [Paper](https://arxiv.org/abs/1010.3003)
- Leonard Tashman’s *Out-of-sample tests of forecasting accuracy: an analysis and review* recommends rolling-origin evaluations across multiple periods. Select and fit using chronological data, then check a later held-out period. Ten calendar days expose a small number of distinct market sessions even if pooling creates hundreds of rows. [Paper](https://doi.org/10.1016/S0169-2070(00)00065-0)
