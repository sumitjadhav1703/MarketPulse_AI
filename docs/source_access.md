# Social source access

The original assignment permits several candidate platforms. Each platform still sets its own rules for accessing data. The shipped live pipeline uses the documented Exa Search API and imports hourly bars from a supplied price feed. It excludes the named social sources pending authorization.

| Source | Current evidence | Decision |
| --- | --- | --- |
| Telegram | Its content terms restrict collection and use of platform data for model development and validation. No applicable consent was established for the channels sampled. | Disable live collection and exclude earlier Telegram events from model replay. [Telegram content terms](https://telegram.org/tos/content-licensing) |
| Naver Finance | Its finance site excludes generic crawlers. The general Naver policy restricts automated access without permission. The discussion actor's data schema omits author follower counts. | Disable the board scraper. Preserve nullable metadata in the schema. [Naver Finance crawler rules](https://finance.naver.com/robots.txt) · [Naver policy](https://policy.naver.com/rules/disclaimer.html) |
| LIHKG | The actor retrieved some public records, but the official terms page could not be verified from this environment. Permission to use forum content for this experiment is undocumented. | Disable live collection until the collection basis can be verified. [LIHKG terms page](https://help.lihkg.com/tnc) |
| Moomoo / Futu | The public site terms restrict systematic scraping. The official CLI supports community search, but no corresponding authorized source through Apify was verified. | Alternate route remains unverified. [Moomoo terms](https://www.moomoo.com/terms) · [Community search documentation](https://open.moomoo.com/zh-hk/cli/research) |
| Daum Finance | Its finance site disallows generic crawlers. No authorized discussion feed was verified. | Alternate route remains unverified. [Daum Finance crawler rules](https://finance.daum.net/robots.txt) |

Yahoo's published terms require permission for automated data collection. Its Finance help also restricts redistribution. The project has no verified permission to use Yahoo as an automated source. The current CLI imports a permitted hourly export, and earlier Yahoo forecasts and evaluation outputs are excluded from the handoff. [Yahoo terms](https://legal.yahoo.com/us/en/yahoo/terms/otos/index.html?bt_ts=1741912561771) · [Yahoo Finance data terms](https://uk.help.yahoo.com/kb/finance/data-availability-yahoo-finance-sln2310.html)

An Apify Marketplace listing verifies that an adapter exists. It does not establish permission to use a third party's content. No permitted replacement was verified for both required social sources on each exchange. Public post forwards, total reactions and channel subscriber counts have distinct meanings. Channel subscribers cannot fill the author follower field.

A prior mixed-source experiment and archive predate this review. Use the current synthetic walkthrough and aggregate Exa verification evidence for review. Raw datasets and source text stay out of the submission package.
