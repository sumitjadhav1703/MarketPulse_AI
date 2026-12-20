"""Bounded collection plan and per-asset provider coverage."""

from collections import Counter
from datetime import timedelta
from pathlib import Path

import httpx
import numpy as np
import pandas as pd

from marketpulse.config import SOCIAL_SOURCES, SOURCE_RESTRICTIONS, Asset, Config
from marketpulse.ingestion.http import ProviderError
from marketpulse.ingestion.providers import Apify, normalize_news, search_news
from marketpulse.ingestion.social import normalize_social
from marketpulse.schemas import BAR_COLUMNS, EVENT_COLUMNS


def collect_prices(
    path: Path,
    provider: str,
    assets: tuple[Asset, ...],
    schedule: pd.DataFrame,
    as_of: pd.Timestamp,
    window_start: pd.Timestamp,
) -> tuple[pd.DataFrame, list[dict]]:
    """Import supplied session bars and check them against the exchange calendar."""
    keys = ["exchange", "ticker", "currency"]
    times = ["bar_start_utc", "bar_end_utc"]
    values = ["open", "high", "low", "close", "volume"]
    raw = pd.read_csv(path, dtype={"ticker": str, **dict.fromkeys(times, str)})
    required = [*keys, *times, *values]
    if not set(required).issubset(raw):
        raise ValueError("Price CSV is missing quote columns. See the documented schema.")
    raw = raw[required]
    for col in times:
        if not raw[col].str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", na=False).all():
            raise ValueError("Price CSV timestamps need explicit UTC offsets.")
        raw[col] = pd.to_datetime(raw[col], utc=True, format="ISO8601")
    raw[values] = raw[values].apply(pd.to_numeric, errors="raise")
    if (
        not np.isfinite(raw[values]).all().all()
        or raw[values[:-1]].le(0).any().any()
        or raw.volume.lt(0).any()
        or raw.low.gt(raw[["open", "close"]].min(axis=1)).any()
        or raw.high.lt(raw[["open", "close"]].max(axis=1)).any()
        or raw.duplicated([*keys[:2], "bar_start_utc"]).any()
        or raw.bar_end_utc.le(raw.bar_start_utc).any()
    ):
        raise ValueError("Price CSV contains invalid or duplicate OHLCV bars.")
    universe = pd.DataFrame(
        [(asset.exchange, asset.ticker, asset.currency) for asset in assets], columns=keys
    )
    first_start = schedule.bar_start_utc.min()
    bars = raw.loc[raw.bar_start_utc.ge(first_start) & raw.bar_end_utc.le(as_of)].merge(
        universe, on=keys, validate="many_to_one"
    )
    if bars.empty:
        raise ValueError(
            "Price CSV contains no completed bars for the requested assets and window."
        )
    aligned = bars.merge(
        schedule,
        on=["exchange", *times],
        how="left",
        validate="many_to_one",
        indicator=True,
    )
    if aligned["_merge"].ne("both").any():
        raise ValueError("Price CSV contains bars outside the expected exchange session schedule.")
    bars = bars.assign(interval="1h", provider=provider, adjustment_policy="as_supplied")
    quality = []
    for asset in assets:
        frame = bars.loc[bars.exchange.eq(asset.exchange) & bars.ticker.eq(asset.ticker)]
        expected = schedule.loc[
            schedule.exchange.eq(asset.exchange)
            & schedule.bar_end_utc.gt(window_start)
            & schedule.bar_end_utc.le(as_of)
        ]
        full = expected.bar_end_utc - expected.bar_start_utc == timedelta(hours=1)
        observed = int(frame.bar_end_utc.isin(expected.loc[full, "bar_end_utc"]).sum())
        short = int(frame.bar_end_utc.isin(expected.loc[~full, "bar_end_utc"]).sum())
        quality.append(
            {
                "exchange": asset.exchange,
                "ticker": asset.ticker,
                "source": "prices",
                "count": observed,
                "expected_bars": int(full.sum()),
                "missing_bars": int(full.sum()) - observed,
                "observed_short_bars": short,
                "expected_short_bars": int((~full).sum()),
                "missing_short_bars": int((~full).sum()) - short,
                "latest_bar_utc": frame.bar_end_utc.max() if len(frame) else None,
                "status": "ok"
                if observed and observed == int(full.sum())
                else ("partial" if observed else "empty"),
            }
        )
    return bars.loc[:, BAR_COLUMNS], quality


def collect_events(
    config: Config,
    assets: tuple[Asset, ...],
    start: pd.Timestamp,
    as_of: pd.Timestamp,
    cache: Path,
    *,
    apify_token: str,
    exa_key: str,
    smoke: bool,
) -> tuple[pd.DataFrame, list[dict], list[dict]]:
    rows, quality, provenance = [], [], []
    limit = min(config.social_limit, 10) if smoke else config.social_limit
    with (
        httpx.Client(
            base_url="https://api.apify.com",
            timeout=15,
            headers={"Authorization": f"Bearer {apify_token}"} if apify_token else {},
        ) as social_client,
        httpx.Client(
            base_url="https://api.exa.ai", timeout=20, headers={"x-api-key": exa_key}
        ) as news_client,
    ):
        apify = Apify(social_client, config, cache, as_of)
        for exchange, sources in SOCIAL_SOURCES.items():
            market = tuple(asset for asset in assets if asset.exchange == exchange)
            for source in sources:
                if source in SOURCE_RESTRICTIONS:
                    quality.extend(restricted_social_coverage(market, source))
                    continue
                if source in {"lihkg", "naver"}:
                    for asset in market:
                        posts, runs, error = fetch_social(
                            apify, source, (asset,), start, as_of, config, limit, smoke
                        )
                        provenance.extend(runs)
                        collect_social_rows(
                            rows, quality, (asset,), source, posts, runs, error, start, as_of
                        )
                else:
                    posts, runs, error = fetch_social(
                        apify, source, market, start, as_of, config, limit, smoke
                    )
                    provenance.extend(runs)
                    collect_social_rows(
                        rows, quality, market, source, posts, runs, error, start, as_of
                    )

        for asset in assets:
            try:
                hits, receipt = search_news(
                    news_client,
                    asset,
                    start,
                    as_of,
                    min(config.news_limit, 3) if smoke else config.news_limit,
                    cache,
                )
                provenance.append(
                    {"source": "exa", "exchange": asset.exchange, "ticker": asset.ticker, **receipt}
                )
                articles, stats = normalize_news(
                    hits,
                    asset,
                    start=start,
                    as_of=as_of,
                    collected_at=pd.Timestamp(receipt["collected_at"]),
                )
                rows.extend(articles)
                quality.append(coverage_row(asset, "exa", articles, stats))
            except (ProviderError, KeyError, TypeError, ValueError) as exc:
                detail = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
                quality.append(coverage_row(asset, "exa", [], {}, error=detail))
    return pd.DataFrame(rows, columns=EVENT_COLUMNS), quality, provenance


def restricted_social_coverage(assets: tuple[Asset, ...], source: str) -> list[dict]:
    return [
        {
            "exchange": asset.exchange,
            "ticker": asset.ticker,
            "source": source,
            "count": 0,
            "status": "restricted",
            "detail": SOURCE_RESTRICTIONS[source],
        }
        for asset in assets
    ]


def fetch_social(
    apify: Apify,
    source: str,
    assets: tuple[Asset, ...],
    start: pd.Timestamp,
    as_of: pd.Timestamp,
    config: Config,
    limit: int,
    smoke: bool,
) -> tuple[list[dict], list[dict], str | None]:
    exchange = assets[0].exchange
    runs = []

    def run(payload: dict, cap: int) -> list[dict]:
        records, receipt = apify.run(source, payload, limit=cap)
        runs.append(
            {
                "source": source,
                "exchange": exchange,
                "tickers": [asset.ticker for asset in assets],
                "aliases": {asset.ticker: asset.queries for asset in assets},
                **receipt,
            }
        )
        if receipt["status"] != "SUCCEEDED":
            raise ProviderError(f"Actor ended with {receipt['status']}")
        return records

    posts = []
    try:
        if source == "naver":
            posts = run(
                {
                    "stocks": [asset.ticker for asset in assets],
                    "dateFrom": start.tz_convert("Asia/Seoul").date().isoformat(),
                    "maxResults": limit,
                },
                limit * len(assets) + len(assets),
            )
        elif source == "telegram":
            channels = config.channels[exchange][:1] if smoke else config.channels[exchange]
            posts = run(
                {
                    "channels": channels,
                    "dateFrom": start.date().isoformat(),
                    "dateTo": as_of.date().isoformat(),
                    "maxPostsPerChannel": limit,
                    "includeChannelInfo": True,
                    "onlyNew": False,
                },
                (limit + 2) * len(channels),
            )
        elif source == "lihkg":
            asset = assets[0]
            per_query = 3 if smoke else min(limit, 15)
            listing = run(
                {
                    "mode": "search",
                    "keywords": list(asset.queries),
                    "maxItems": per_query,
                    "order": "desc_reply_time",
                    "dateFrom": start.tz_convert("Asia/Hong_Kong").strftime("%m/%d/%y"),
                    "aiLabels": False,
                },
                per_query * len(asset.queries),
            )
            posts = listing
            # Actor search date bounds target activity, which may come from recent replies.
            thread_ids = list(
                dict.fromkeys(str(row["thread_id"]) for row in listing if row.get("thread_id"))
            )
            if thread_ids:
                batch = thread_ids[: (2 if smoke else 12)]
                if len(batch) < len(thread_ids):
                    runs[-1]["cap_reached"] = True
                detail = run(
                    {
                        "mode": "thread",
                        "threadIds": batch,
                        "maxItems": len(batch),
                        "maxReplies": 3 if smoke else 8,
                        "aiLabels": False,
                    },
                    len(batch) * (4 if smoke else 9),
                )
                posts = [*listing, *detail]
                found = {str(row.get("thread_id")) for row in detail}
                if not found.issuperset(batch):
                    runs[-1]["cap_reached"] = True
        if source in {"naver", "telegram"} and runs:
            counts = Counter(
                str(row.get("stockCode") if source == "naver" else row.get("channel"))
                for row in posts
                if row.get("type") not in {"channel", "comment", "notice", "error"}
            )
            runs[-1]["cap_reached"] |= any(count >= limit for count in counts.values())
        return posts, runs, None
    except (ProviderError, KeyError, TypeError, ValueError) as exc:
        detail = str(exc) if isinstance(exc, ProviderError) else type(exc).__name__
        return posts, runs, detail


def collect_social_rows(
    rows: list[dict],
    quality: list[dict],
    assets: tuple[Asset, ...],
    source: str,
    posts: list[dict],
    runs: list[dict],
    error: str | None,
    start: pd.Timestamp,
    as_of: pd.Timestamp,
) -> None:
    collected = pd.Timestamp(
        (runs[-1].get("finished_at") if runs else None) or pd.Timestamp.now(tz="UTC")
    )
    for asset in assets:
        related = [
            row
            for row in posts
            if row.get("type") != "notice"
            or str(row.get("stockCode") or row.get("input") or asset.ticker) == asset.ticker
        ]
        events, stats = normalize_social(
            source, related, asset, start=start, as_of=as_of, collected_at=collected
        )
        rows.extend(events)
        cap = any(run.get("cap_reached") for run in runs)
        quality.append(coverage_row(asset, source, events, stats, error=error, capped=cap))


def coverage_row(
    asset: Asset,
    source: str,
    events: list[dict],
    stats: dict,
    *,
    error: str | None = None,
    capped: bool = False,
) -> dict:
    times = [row["published_at_utc"] for row in events]
    status = (
        ("partial" if events else "error")
        if error or stats.get("errors")
        else ("partial" if capped else ("ok" if events else "empty"))
    )
    result = {
        "exchange": asset.exchange,
        "ticker": asset.ticker,
        "source": source,
        "count": len(events),
        "status": status,
        "detail": error or ("Provider or configured limit reached" if capped else None),
        "first_utc": min(times, default=None),
        "last_utc": max(times, default=None),
        "active_utc_days": len({t.date() for t in times}),
        **stats,
        "languages": dict(Counter(row["language"] for row in events)),
    }
    if source != "exa":
        for field in ("likes", "reposts", "views", "author_followers", "channel_subscribers"):
            result[f"missing_{field}"] = sum(row[field] is None for row in events)
    return result
