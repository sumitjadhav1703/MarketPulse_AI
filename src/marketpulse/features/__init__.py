"""Construct features at completed exchange bars, with separate exact n+1 labels."""

from __future__ import annotations

from datetime import timedelta

import numpy as np
import pandas as pd

ASSET_KEYS = ["exchange", "ticker"]
PRICE_FEATURES = (
    "price_return_1",
    "price_volume_change",
    "price_sma_ratio",
    "price_volatility",
    "price_rsi",
)
SOURCE_FEATURES = (
    "mentions",
    "sentiment",
    "positive",
    "neutral",
    "negative",
    "sentiment_change",
    "missing",
)
_PROBABILITY_FIELDS = ("positive", "neutral", "negative")


def _price_features(rows: pd.DataFrame) -> pd.DataFrame:
    close = rows["close"]
    previous_is_observed = rows["previous_cutoff_utc"].eq(rows["cutoff_utc"].shift())
    change = close.diff().where(previous_is_observed)
    gains = change.clip(lower=0).rolling(14, min_periods=5).mean()
    movement = change.abs().rolling(14, min_periods=5).mean()
    rows["price_rsi"] = (100 * gains / movement).mask(movement.eq(0), 50)
    rows["price_return_1"] = close.pct_change(fill_method=None).where(previous_is_observed)
    rows["price_volume_change"] = np.log1p(rows["volume"]).diff().where(previous_is_observed)
    rows["price_sma_ratio"] = close / close.rolling(10, min_periods=5).mean() - 1
    rows["price_volatility"] = rows["price_return_1"].rolling(14, min_periods=5).std()
    rows["support"] = rows["low"].rolling(20, min_periods=5).min()
    rows["resistance"] = rows["high"].rolling(20, min_periods=5).max()
    rows["price_window_bars"] = np.minimum(np.arange(1, len(rows) + 1), 20)
    return rows


def _event_features(
    rows: pd.DataFrame, events: pd.DataFrame, source_names: tuple[str, ...]
) -> pd.DataFrame:
    # Admit out-of-session posts at the first cutoff after a break longer than 24 hours.
    start = rows["cutoff_utc"] - timedelta(days=1)
    start = start.where(
        rows["previous_cutoff_utc"].ge(start) | rows["previous_cutoff_utc"].isna(),
        rows["previous_cutoff_utc"],
    )
    groups = {source: group for source, group in events.groupby("source", sort=False)}
    features = {}
    for source in source_names:
        selected = groups.get(source, events.iloc[:0])
        time = pd.DatetimeIndex(selected["effective_utc"])
        left = time.searchsorted(start, side="left")
        right = time.searchsorted(rows["cutoff_utc"], side="left")
        columns = ["score", *_PROBABILITY_FIELDS]
        scored = selected[columns].apply(pd.to_numeric, errors="coerce")
        aggregated = pd.DataFrame(
            [scored.iloc[begin:end].mean() for begin, end in zip(left, right, strict=True)],
            columns=columns,
            index=rows.index,
        )
        score = aggregated["score"]
        features[f"{source}_mentions"] = right - left
        features[f"{source}_sentiment"] = score
        for probability in _PROBABILITY_FIELDS:
            features[f"{source}_{probability}"] = aggregated[probability]
        previous_is_observed = rows["previous_cutoff_utc"].eq(rows["cutoff_utc"].shift())
        features[f"{source}_sentiment_change"] = score.diff().where(previous_is_observed)
        features[f"{source}_missing"] = score.isna().astype(int)

    source_features = pd.DataFrame(features, index=rows.index)
    social = [source for source in source_names if source != "exa"]
    social_scores = source_features[[f"{source}_sentiment" for source in social]]
    # Compare the means of the sources with scored content, weighing each available source equally.
    source_features["social_mentions"] = source_features[
        [f"{source}_mentions" for source in social]
    ].sum(axis=1)
    source_features["social_sentiment"] = social_scores.mean(axis=1)
    source_features["social_disagreement"] = social_scores.std(axis=1, ddof=0).where(
        social_scores.count(axis=1).ge(2)
    )
    return pd.concat([rows, source_features], axis=1)


def build_features(
    bars: pd.DataFrame,
    events: pd.DataFrame,
    schedule: pd.DataFrame,
    source_names: tuple[str, ...],
) -> pd.DataFrame:
    """Use content available strictly before cutoff and the observed close at cutoff."""
    decisions = bars.rename(columns={"bar_end_utc": "cutoff_utc"}).copy()
    numeric = ["open", "high", "low", "close", "volume"]
    decisions[numeric] = decisions[numeric].astype(float)
    calendar = schedule[["exchange", "bar_end_utc"]].copy()
    calendar["bar_end_utc"] = pd.to_datetime(calendar["bar_end_utc"], utc=True)
    calendar = calendar.sort_values(["exchange", "bar_end_utc"])
    by_exchange = calendar.groupby("exchange")["bar_end_utc"]
    calendar["target_utc"] = by_exchange.shift(-1)
    calendar["previous_cutoff_utc"] = by_exchange.shift()
    calendar = calendar.rename(columns={"bar_end_utc": "cutoff_utc"})
    decisions["cutoff_utc"] = pd.to_datetime(decisions["cutoff_utc"], utc=True)
    decisions = decisions.merge(
        calendar, on=["exchange", "cutoff_utc"], how="left", validate="many_to_one", indicator=True
    )
    if (
        decisions["_merge"].ne("both").any()
        or decisions.duplicated([*ASSET_KEYS, "cutoff_utc"]).any()
    ):
        raise ValueError("Price bars must be unique by asset and match the exchange calendar")
    decisions = decisions.drop(columns="_merge")
    realized = decisions[[*ASSET_KEYS, "cutoff_utc", "close"]].rename(
        columns={"cutoff_utc": "target_utc", "close": "actual_price"}
    )
    decisions = decisions.merge(
        realized, on=[*ASSET_KEYS, "target_utc"], how="left", validate="many_to_one"
    )
    decisions["actual_return"] = decisions["actual_price"] / decisions["close"] - 1
    decisions = decisions.sort_values([*ASSET_KEYS, "cutoff_utc"], ignore_index=True)

    content = events.reindex(
        columns=[
            *ASSET_KEYS,
            "source",
            "published_at_utc",
            "available_at_utc",
            "score",
            *_PROBABILITY_FIELDS,
        ]
    ).copy()
    published = pd.to_datetime(content["published_at_utc"], utc=True, errors="coerce")
    available = pd.to_datetime(content["available_at_utc"], utc=True, errors="coerce")
    content["effective_utc"] = published.mask(available.gt(published), available)
    content = content.dropna(subset=["effective_utc"]).sort_values("effective_utc")
    date_groups = dict(tuple(content.groupby(ASSET_KEYS, sort=False)))
    sources = tuple(dict.fromkeys(source_names))
    assets = [
        _event_features(
            _price_features(rows.copy()), date_groups.get(key, content.iloc[:0]), sources
        )
        for key, rows in decisions.groupby(ASSET_KEYS, sort=False)
    ]
    if not assets:
        return _event_features(_price_features(decisions), content.iloc[:0], sources)
    return pd.concat(assets, ignore_index=True)
