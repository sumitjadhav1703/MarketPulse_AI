# Methodology

Current live analysis requires a permitted price export and uses Exa news features. The [source-access review](source_access.md) explains why the social adapters are limited to offline verification.

## Collection and availability

A run freezes one UTC as-of. The social and news window starts ten days earlier, inclusive, and excludes the as-of instant. The latest report ranks eligible social records across that full window. Queries use the configured exchange ticker, cashtag, vendor symbol and multilingual aliases. Dedicated Naver boards use exact KRX codes. Telegram retrieves bounded public channel samples and matches aliases locally. LIHKG searches for aliases, then retrieves bounded full threads. The same source post counts once per asset even when multiple queries found it. Source engagement fields stay nullable. Channel subscribers are separate from author followers.

The pipeline retains actual collection and reported publication times. The historical model uses the later of publication and any independently known availability time. These sources usually expose publication time only, so a retrospective run can suffer from deleted or edited content, retrieval ranking, reporting delays and selection bias. It rejects unknown publication times. Retrospective likes, views, reposts and follower counts never enter model features.

## Prices and decisions

`exchange_calendars` supplies HKEX (`XHKG`) and KRX (`XKRX`) sessions and HKEX lunch breaks. The price input requires positive and consistent OHLC, nonnegative volume, and timestamps matching the exchange schedule. Record the provider's adjustment policy with your export. Historical vendor data may reflect retrospective split adjustments, corrections or delayed updates.

An eligible forecast bar spans exactly 60 minutes inside continuous trading. The pipeline excludes shorter bars from model decisions and records their separate coverage. This makes the forecast horizon consistent across exchanges. It skips the Hong Kong morning stub and the final 30-minute KRX interval. In a regular session the KRX last eligible close is 15:00 local time. The next eligible close can follow lunch, a weekend or a holiday. If an expected full-hour bar is missing, the prior row has no observed target. The model does not jump forward to the next later bar. For a stale forecast, the dashboard may report the last observed price and its timestamp while omitting the forecast.

## Sentiment and features

The pinned Apache-2.0 multilingual classifier scores positive, neutral and negative probabilities on CPU. Polarity is positive minus negative. The largest class probability is confidence, which is uncalibrated. The [manual audit](sentiment_audit.csv) includes 14 original finance-topic examples in English, Simplified Chinese, Traditional Chinese and Korean. The classifier matched 13 labels and missed a sarcastic negative Korean sentence. The examples illustrate behavior and provide no estimate of real-source accuracy.

Each bar uses completed prices and content strictly earlier than its cutoff. Indicators include one-bar return, log-volume change, ten-bar moving average ratio, and 14-bar volatility and RSI. Support and resistance use the lowest low and highest high over the last 20 completed bars, with a minimum of five. Each source contributes mentions, mean polarity, mean probabilities, sentiment change and a missingness flag. For social disagreement the model uses the standard deviation of available source means. Most text features use the previous 24 hours. After breaks longer than 24 hours, the first eligible cutoff includes the gap since the previous eligible cutoff. A provider can return no usable text for a bar even after a successful collection.

## Evaluation

The target is next close divided by the current close minus one. All models use the same rows. Compare persistence (zero return), Ridge using price features, and Ridge using price and sentiment. Both Ridge models use fixed alpha 10 and fit the imputer and scaler separately on each training window. Use three expanding validation windows when sufficient, then a protected final 20% of eligible timestamp groups. All assets at a cutoff enter the same split. A training label must be strictly earlier than the next scoring boundary. Validation targets that reach the final test boundary are discarded.

Performance reports include return MAE and RMSE, per-asset price MAE and RMSE in native currency, relative MAE versus persistence and directional accuracy. UP and DOWN require a return above +0.1% or below −0.1% respectively. Returns at or between the thresholds are FLAT. Final forecasts train only on labels available strictly before each asset's own decision cutoff. Ten days yield few independent sessions. Treat every metric as sample-specific. The synthetic run verifies mechanics only.
