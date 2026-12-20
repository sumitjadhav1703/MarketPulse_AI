"""Temporal regression tests using synthetic prices and publications."""

from datetime import timedelta

import pandas as pd
from pandas.testing import assert_frame_equal

from marketpulse.features import build_features


def inputs(count=28):
    starts = pd.date_range("2025-02-03 01:30", periods=count + 1, freq="h", tz="UTC")
    schedule = pd.DataFrame(
        {
            "exchange": "HKEX",
            "bar_start_utc": starts,
            "bar_end_utc": starts + timedelta(hours=1),
        }
    )
    groups = []
    for ticker, base in [("0700", 100), ("9988", 500)]:
        group = schedule.iloc[:-1].assign(ticker=ticker, currency="HKD").copy()
        group["close"] = [base + i for i in range(count)]
        group["open"] = group["close"]
        group["high"] = group["close"] + 1
        group["low"] = group["close"] - 1
        group["volume"] = 100
        groups.append(group)
    return pd.concat(groups, ignore_index=True), schedule


def events_fixture():
    return pd.DataFrame(
        {
            "exchange": pd.Series(dtype="object"),
            "ticker": pd.Series(dtype="object"),
            "source": pd.Series(dtype="object"),
            "published_at_utc": pd.Series(dtype="datetime64[ns, UTC]"),
            "available_at_utc": pd.Series(dtype="datetime64[ns, UTC]"),
            "score": pd.Series(dtype="float"),
            "positive": pd.Series(dtype="float"),
            "neutral": pd.Series(dtype="float"),
            "negative": pd.Series(dtype="float"),
        }
    )


def event(ticker, published, available, *, score=1.0):
    return {
        "exchange": "HKEX",
        "ticker": ticker,
        "source": "lihkg",
        "published_at_utc": published,
        "available_at_utc": available,
        "score": score,
        "positive": float(score == 1.0),
        "negative": float(score == -1.0),
        "neutral": float(score == 0.0),
    }


def test_feature_cutoff_requires_publication_and_availability_before_it():
    prices, schedule = inputs()
    cutoff = schedule.iloc[21]["bar_end_utc"]
    just_before = cutoff - timedelta(seconds=1)
    events = pd.DataFrame(
        [
            event("0700", just_before, just_before),
            event("0700", cutoff, cutoff, score=-1.0),
            event("0700", just_before, cutoff, score=-1.0),
            event("9988", just_before, just_before, score=-1.0),
        ]
    )
    features = build_features(prices, events, schedule, ["lihkg"])
    eligible = features.loc[features["cutoff_utc"] == cutoff].set_index("ticker")
    assert eligible.loc["0700", "lihkg_mentions"] == 1
    assert eligible.loc["0700", "lihkg_sentiment"] == 1
    assert eligible.loc["9988", "lihkg_sentiment"] == -1
    next_cutoff = cutoff + timedelta(hours=1)
    assert (
        features.loc[
            (features["ticker"] == "0700") & (features["cutoff_utc"] == next_cutoff),
            "lihkg_mentions",
        ].item()
        == 3
    )


def test_appending_future_data_changes_neither_past_features_nor_existing_labels():
    prices, schedule = inputs()
    cutoff = schedule.iloc[23]["bar_end_utc"]
    base_prices = prices.loc[prices["bar_end_utc"] <= cutoff]
    future = cutoff + timedelta(minutes=1)
    earlier = build_features(base_prices, events_fixture(), schedule, ["lihkg"])
    extended = build_features(
        prices,
        pd.DataFrame([event("0700", future, future, score=-1.0)]),
        schedule,
        ["lihkg"],
    )
    earlier = earlier.loc[earlier["cutoff_utc"] < cutoff]
    extended = extended.loc[extended["cutoff_utc"] < cutoff]
    assert_frame_equal(
        earlier.sort_values(["ticker", "cutoff_utc"]).reset_index(drop=True),
        extended.sort_values(["ticker", "cutoff_utc"]).reset_index(drop=True),
        check_dtype=False,
    )


def test_labels_require_same_asset_and_immediately_next_scheduled_bar():
    prices, schedule = inputs()
    missing = schedule.iloc[24]["bar_end_utc"]
    cutoff = schedule.iloc[23]["bar_end_utc"]
    prices = prices.loc[~((prices["ticker"] == "0700") & (prices["bar_end_utc"] == missing))]
    features = build_features(prices, events_fixture(), schedule, ["lihkg"])
    rows = features.loc[features["cutoff_utc"] == cutoff].set_index("ticker")
    assert rows.loc["0700", "target_utc"] == missing
    assert pd.isna(rows.loc["0700", "actual_price"])
    assert pd.isna(rows.loc["0700", "actual_return"])
    assert rows.loc["9988", "actual_price"] == 524
    assert rows.loc["0700", "support"] == 103
    assert rows.loc["0700", "resistance"] == 124


def test_after_hours_post_is_used_at_first_eligible_cutoff_after_weekend():
    ends = pd.to_datetime(
        ["2025-02-07 08:00Z", "2025-02-10 02:30Z", "2025-02-10 03:30Z", "2025-02-10 04:00Z"],
        utc=True,
    )
    schedule = pd.DataFrame(
        {"exchange": "HKEX", "bar_start_utc": ends - timedelta(hours=1), "bar_end_utc": ends}
    )
    bars = schedule.assign(
        ticker="0700", currency="HKD", open=100, high=101, low=99, close=100, volume=10
    )
    saturday = pd.Timestamp("2025-02-08T02:00:00Z")
    events = pd.DataFrame([event("0700", saturday, saturday)])
    frame = build_features(bars, events, schedule, ["lihkg"])
    assert frame["lihkg_mentions"].tolist() == [0, 1, 0, 0]
    assert frame["target_utc"].iloc[0] == ends[1]
