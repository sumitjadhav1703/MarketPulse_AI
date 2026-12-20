"""Calendar boundary checks for real exchanges and a historical holiday."""

import pandas as pd
import pytest

from marketpulse.config import Asset
from marketpulse.ingestion.prices import aggregate_prices, build_schedule


def test_hong_kong_lunch_does_not_form_an_hourly_bar():
    schedule = build_schedule(
        pd.Timestamp("2025-12-22T00:00:00Z"), pd.Timestamp("2025-12-22T23:00:00Z")
    )
    hk = schedule.loc[schedule["exchange"] == "HKEX"]
    actual = set(
        zip(hk["bar_start_utc"].dt.strftime("%H:%M"), hk["bar_end_utc"].dt.strftime("%H:%M"))
    )
    assert actual == {
        ("01:30", "02:30"),
        ("02:30", "03:30"),
        ("03:30", "04:00"),
        ("05:00", "06:00"),
        ("06:00", "07:00"),
        ("07:00", "08:00"),
    }


def test_korean_regular_session_ends_with_short_bar_and_skips_holiday_weekend():
    schedule = build_schedule(
        pd.Timestamp("2025-12-22T00:00:00Z"), pd.Timestamp("2025-12-29T23:00:00Z")
    )
    korea = schedule.loc[schedule["exchange"] == "KRX"]
    on_monday = korea.loc[korea["bar_start_utc"].dt.strftime("%Y-%m-%d") == "2025-12-22"]
    assert len(on_monday) == 7
    assert on_monday["bar_start_utc"].min() == pd.Timestamp("2025-12-22T00:00:00Z")
    assert on_monday["bar_end_utc"].max() == pd.Timestamp("2025-12-22T06:30:00Z")
    dates = set(korea["bar_start_utc"].dt.strftime("%Y-%m-%d"))
    assert dates.isdisjoint({"2025-12-25", "2025-12-27", "2025-12-28"})
    assert "2025-12-29" in dates


def test_price_aggregation_excludes_incomplete_bars_and_rejects_duplicate_vendor_times():
    start = pd.Timestamp("2025-12-22T00:00:00Z")
    cutoff = pd.Timestamp("2025-12-22T04:00:00Z")
    schedule = build_schedule(start, cutoff)
    asset = Asset("HKEX", "0700", "Tencent", "0700.HK", "HKD", ["Tencent"])
    times = pd.date_range("2025-12-22T09:30:00", periods=10, freq="15min", tz="Asia/Hong_Kong")
    prices = pd.DataFrame(
        {
            "Open": range(100, 110),
            "High": range(102, 112),
            "Low": range(99, 109),
            "Close": range(101, 111),
            "Volume": range(1, 11),
        },
        index=times,
    )
    completed = aggregate_prices(prices.drop(times[5]), schedule, asset, cutoff)
    assert completed["bar_end_utc"].tolist() == [
        pd.Timestamp("2025-12-22T02:30:00Z"),
        cutoff,
    ]
    assert completed[["open", "high", "low", "close", "volume"]].to_numpy().tolist() == [
        [100, 105, 99, 104, 10],
        [108, 111, 107, 110, 19],
    ]
    before_close = pd.Timestamp("2025-12-22T03:59:59Z")
    assert len(aggregate_prices(prices.drop(times[5]), schedule, asset, before_close)) == 1
    with pytest.raises(ValueError, match="duplicate"):
        aggregate_prices(pd.concat([prices, prices.iloc[:1]]), schedule, asset, cutoff)
