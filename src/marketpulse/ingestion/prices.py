"""Session-aware price bars constructed from Yahoo Finance 15-minute observations."""

from datetime import timedelta

import exchange_calendars as xcals
import numpy as np
import pandas as pd

from marketpulse.config import MARKETS, Asset
from marketpulse.schemas import BAR_COLUMNS

OHLCV = ["open", "high", "low", "close", "volume"]
QUARTER = timedelta(minutes=15)


def build_schedule(
    start_utc: pd.Timestamp, end_utc: pd.Timestamp, interval: str = "1h"
) -> pd.DataFrame:
    if interval != "1h":
        raise ValueError("Only session-aligned 1h bars are supported")
    start, end = pd.Timestamp(start_utc), pd.Timestamp(end_utc)
    if start.tz is None or end.tz is None or start >= end:
        raise ValueError("Schedule bounds must be ordered, timezone-aware instants")
    rows = []
    hour = timedelta(hours=1)
    for exchange, (name, zone, _) in MARKETS.items():
        calendar = xcals.get_calendar(name)
        first = start.tz_convert(zone).strftime("%Y-%m-%d")
        last = end.tz_convert(zone).strftime("%Y-%m-%d")
        for session in calendar.schedule.loc[first:last].itertuples():
            spans = [(session.open, session.close)]
            if pd.notna(session.break_start):
                spans = [(session.open, session.break_start), (session.break_end, session.close)]
            for opened, closed in spans:
                for left in pd.date_range(opened, closed, freq=hour, inclusive="left"):
                    right = min(left + hour, closed)
                    if start <= left < end:
                        rows.append((exchange, left, right))
    return pd.DataFrame(rows, columns=["exchange", "bar_start_utc", "bar_end_utc"])


def aggregate_prices(
    raw: pd.DataFrame, schedule: pd.DataFrame, asset: Asset, as_of: pd.Timestamp
) -> pd.DataFrame:
    if raw.empty:
        return pd.DataFrame(columns=BAR_COLUMNS)
    raw = raw.rename(columns=str.lower).loc[:, OHLCV].copy()
    if not isinstance(raw.index, pd.DatetimeIndex) or raw.index.tz is None:
        raise ValueError("Vendor prices require timezone-aware bar-start timestamps")
    if raw.index.has_duplicates:
        raise ValueError("Vendor returned duplicate bar starts")
    raw.index = raw.index.tz_convert("UTC")
    raw = raw.apply(pd.to_numeric, errors="coerce")
    valid = (
        np.isfinite(raw).all(axis=1)
        & raw[OHLCV[:-1]].gt(0).all(axis=1)
        & raw["volume"].ge(0)
        & raw["low"].le(raw[["open", "close"]].min(axis=1))
        & raw["high"].ge(raw[["open", "close"]].max(axis=1))
    )
    raw = raw.loc[valid]
    bars = []
    eligible = schedule[(schedule.exchange == asset.exchange) & (schedule.bar_end_utc <= as_of)]
    for row in eligible.itertuples(index=False):
        expected = pd.date_range(row.bar_start_utc, row.bar_end_utc, freq=QUARTER, inclusive="left")
        if len(expected) == 0 or not expected.isin(raw.index).all():
            continue
        part = raw.loc[expected]
        bars.append(
            {
                "exchange": asset.exchange,
                "ticker": asset.ticker,
                "currency": asset.currency,
                "interval": "1h",
                "bar_start_utc": row.bar_start_utc,
                "bar_end_utc": row.bar_end_utc,
                "open": part.open.iloc[0],
                "high": part.high.max(),
                "low": part.low.min(),
                "close": part.close.iloc[-1],
                "volume": part.volume.sum(),
                "provider": "yahoo",
                "adjustment_policy": "vendor_ohlc_no_dividend_adjustment",
            }
        )
    return pd.DataFrame(bars, columns=BAR_COLUMNS)


def fetch_prices(
    asset: Asset, schedule: pd.DataFrame, start: pd.Timestamp, as_of: pd.Timestamp
) -> pd.DataFrame:
    import yfinance as yf

    ticker = yf.Ticker(asset.symbol)
    raw = ticker.history(
        start=start.to_pydatetime(),
        end=as_of.to_pydatetime(),
        interval="15m",
        auto_adjust=False,
        actions=True,
        timeout=12,
        raise_errors=True,
    )
    if raw.empty or ticker.history_metadata.get("currency") != asset.currency:
        raise ValueError("Missing prices or unexpected vendor currency")
    return aggregate_prices(raw, schedule, asset, as_of)
