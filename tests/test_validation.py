"""Grouped temporal validation tests with deliberately altered sentiment."""

from datetime import timedelta

import numpy as np
import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from test_features import event, events_fixture, inputs

from marketpulse.features import build_features
from marketpulse.modeling import evaluate, forecast


def feature_run():
    prices, schedule = inputs(64)
    events = []
    for i, cutoff in enumerate(schedule["bar_end_utc"].iloc[:-1]):
        before = cutoff - timedelta(seconds=1)
        events.append(event("0700", before, before, score=(-1.0) ** i))
        events.append(event("9988", before, before, score=(-1.0) ** (i + 1)))
    return build_features(prices, pd.DataFrame(events), schedule, ["lihkg"])


def test_walk_forward_purges_labels_at_boundary_and_keeps_comparison_rows_equal():
    frame = feature_run()
    result = evaluate(frame, start_utc=frame["cutoff_utc"].min())
    assert set(result.predictions["model"]) >= {"persistence", "price_ridge", "sentiment_ridge"}
    assert len(result.splits) >= 2
    for split in result.splits.itertuples():
        assert split.train_max_target_utc < split.eval_start_utc
        assert split.train_end_utc < split.eval_start_utc
        assert split.eval_start_utc <= split.eval_end_utc
    keys = ["exchange", "ticker", "cutoff_utc", "target_utc"]
    predictions = [
        frame[keys].sort_values(keys).reset_index(drop=True)
        for _, frame in result.predictions.groupby("model")
    ]
    for model_predictions in predictions[1:]:
        assert_frame_equal(model_predictions, predictions[0])
    assignments = result.predictions.groupby("cutoff_utc")[["split", "fold"]].nunique()
    assert assignments.max().max() == 1


def test_price_only_regression_does_not_use_sentiment_and_prices_match_returns():
    frame = feature_run()
    original = evaluate(frame, start_utc=frame["cutoff_utc"].min())
    altered = frame.copy()
    altered["lihkg_sentiment"] = np.linspace(-1, 1, len(altered))
    altered["lihkg_mentions"] = altered["lihkg_mentions"] * 11
    mutated = evaluate(altered, start_utc=frame["cutoff_utc"].min())
    for model in ("persistence", "price_ridge"):
        assert_frame_equal(
            original.predictions.loc[original.predictions["model"] == model].reset_index(drop=True),
            mutated.predictions.loc[mutated.predictions["model"] == model].reset_index(drop=True),
        )
    heldout = original.predictions.loc[
        (original.predictions["model"] == "persistence") & (original.predictions["split"] == "test")
    ]
    assert not heldout.empty
    assert (heldout["predicted_return"] == 0).all()
    assert heldout["actual_return"].min() > 0
    metrics = original.metrics.loc[
        (original.metrics["model"] == "persistence")
        & (original.metrics["split"] == "test")
        & (original.metrics["n"] == len(heldout))
    ]
    assert not metrics.empty
    assert metrics["return_mae"].iloc[0] == pytest.approx(heldout["actual_return"].mean())
    assert metrics["return_rmse"].iloc[0] == pytest.approx(
        np.sqrt((heldout["actual_return"] ** 2).mean())
    )


def test_short_history_and_latest_stale_target_are_honest():
    prices, schedule = inputs(8)
    frame = build_features(prices, events_fixture(), schedule, ["lihkg"])
    start = frame["cutoff_utc"].min()
    result = evaluate(frame, start_utc=start)
    assert result.status == "insufficient_history"
    assert result.predictions.empty

    latest_cutoff = frame["cutoff_utc"].max()
    expected_target = schedule["bar_end_utc"].max()
    latest = forecast(frame, result, as_of=latest_cutoff)
    assert set(latest["ticker"]) == {"0700", "9988"}
    assert (latest["position"] == "NONE").all()
    assert (latest["model"] == "persistence").all()
    assert (latest["target_utc"] == expected_target).all()
    assert (latest["predicted_price"] == latest["current_price"]).all()
    assert forecast(frame, result, as_of=expected_target).empty


def test_latest_pool_refits_with_labels_known_before_each_assets_own_cutoff():
    frame = feature_run()
    krx = frame["ticker"] == "9988"
    frame.loc[krx, ["exchange", "ticker", "currency"]] = ["KRX", "005930", "KRW"]
    for field in ("cutoff_utc", "target_utc"):
        frame.loc[krx, field] += timedelta(minutes=30)
    evaluation = evaluate(frame, start_utc=frame["cutoff_utc"].min())
    hk_cutoff = frame.loc[~krx, "cutoff_utc"].max()
    as_of = hk_cutoff + timedelta(minutes=31)
    original = forecast(frame, evaluation, as_of=as_of).set_index("ticker")
    assert (original["model"] == "sentiment_ridge").all()

    revised = frame.copy()
    later_label = frame["target_utc"].between(hk_cutoff, as_of) & frame["actual_price"].notna()
    assert later_label.any()
    revised.loc[later_label, "actual_return"] = 100.0
    revised.loc[later_label, "actual_price"] = revised.loc[later_label, "close"] * 101
    updated = forecast(revised, evaluation, as_of=as_of).set_index("ticker")
    assert original.at["0700", "predicted_price"] == updated.at["0700", "predicted_price"]
    assert original.at["005930", "predicted_price"] != updated.at["005930", "predicted_price"]
