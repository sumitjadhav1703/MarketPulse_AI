"""Deterministic synthetic exercise of the full reporting pipeline."""

from datetime import timedelta

import numpy as np
import pandas as pd

from marketpulse.config import SOCIAL_SOURCES, Config
from marketpulse.schemas import BAR_COLUMNS, EVENT_COLUMNS

FIXTURE_AS_OF = pd.Timestamp("2026-12-20T12:00:00Z")
_PHRASES = {
    "lihkg": ("業績向好", "盈利受壓", "公佈業績日期"),
    "naver": ("실적이 개선됐다", "이익이 줄었다", "실적 발표 일정을 공개했다"),
    "telegram": ("Results improved", "Earnings weakened", "Results date announced"),
    "exa": ("Profit exceeds estimates", "Sales decline", "Firm posts earnings date"),
}


def synthetic_market(
    config: Config, schedule: pd.DataFrame, start: pd.Timestamp, as_of: pd.Timestamp
) -> tuple[pd.DataFrame, pd.DataFrame, list[dict]]:
    rng = np.random.default_rng(config.seed)
    bars, events, coverage = [], [], []
    for idx, asset in enumerate(config.assets):
        price = float(27 + idx * 31) if asset.currency == "HKD" else float(20000 + idx * 9000)
        series = schedule[(schedule.exchange == asset.exchange) & (schedule.bar_end_utc <= as_of)]
        sources = (*SOCIAL_SOURCES[asset.exchange], "exa")
        momentum = 0.0
        for step, row in enumerate(series.itertuples(index=False)):
            opened = price
            price = opened * (1 + rng.normal(0, 0.003) + momentum * 0.0015)
            move = rng.choice([1, -1, 0])
            bars.append(
                {
                    "exchange": asset.exchange,
                    "ticker": asset.ticker,
                    "currency": asset.currency,
                    "interval": config.price_interval,
                    "bar_start_utc": row.bar_start_utc,
                    "bar_end_utc": row.bar_end_utc,
                    "open": opened,
                    "high": max(opened, price) * 1.002,
                    "low": min(opened, price) * 0.998,
                    "close": price,
                    "volume": int(rng.integers(1000, 60000)),
                    "provider": "synthetic_fixture",
                    "adjustment_policy": "synthetic",
                }
            )
            if row.bar_start_utc < start:
                continue
            momentum = float(move)
            for source_idx, source in enumerate(sources):
                if (step + idx + source_idx) % (source_idx + 2) == 0:
                    continue
                text = f"{asset.name} · {_PHRASES[source][{1: 0, -1: 1, 0: 2}[move]]}"
                event_id = f"{asset.ticker}-{source}-{step}"
                time = row.bar_end_utc - timedelta(minutes=5 + source_idx * 7)
                events.append(
                    {
                        "exchange": asset.exchange,
                        "ticker": asset.ticker,
                        "source": source,
                        "source_record_id": event_id,
                        "url": f"https://example.invalid/{event_id}",
                        "title": text if source == "exa" else "",
                        "text": text,
                        "published_at_utc": time,
                        "available_at_utc": time,
                        "collected_at_utc": as_of,
                        "publisher": "Synthetic example" if source == "exa" else None,
                        "query_alias": asset.name,
                        "language": {"lihkg": "zh", "naver": "ko"}.get(source, "en"),
                        "likes": None,
                        "reposts": None,
                        "views": None,
                        "author_followers": None,
                        "channel_subscribers": None,
                        "missing_fields": [
                            "likes",
                            "reposts",
                            "views",
                            "author_followers",
                            "channel_subscribers",
                        ],
                        "positive": 0.8 if move == 1 else 0.1,
                        "negative": 0.8 if move == -1 else 0.1,
                        "neutral": 0.8 if move == 0 else 0.1,
                    }
                )
        for source in sources:
            group = [
                event
                for event in events
                if event["source"] == source and event["ticker"] == asset.ticker
            ]
            times = [event["published_at_utc"] for event in group]
            coverage.append(
                {
                    "exchange": asset.exchange,
                    "ticker": asset.ticker,
                    "source": source,
                    "status": "synthetic",
                    "count": len(group),
                    "first_utc": min(times, default=None),
                    "last_utc": max(times, default=None),
                    "active_utc_days": len({t.date() for t in times}),
                }
            )
        coverage.append(
            {
                "exchange": asset.exchange,
                "ticker": asset.ticker,
                "source": "prices",
                "status": "synthetic",
                "count": int((series.bar_end_utc > start).sum()),
            }
        )
    return (
        pd.DataFrame(bars, columns=BAR_COLUMNS),
        pd.DataFrame(events, columns=[*EVENT_COLUMNS, "positive", "negative", "neutral"]),
        coverage,
    )
