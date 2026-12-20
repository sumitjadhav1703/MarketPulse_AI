"""Ranking favors the selected criterion with ticker-stable ties."""

import pandas as pd
from marketpulse.reporting import rank


def test_rank_ties_are_deterministic_and_missing_sentiment_is_last():
    frame = pd.DataFrame(
        [
            {"ticker": "9988", "social_mentions": 2, "social_sentiment": 0.8, "direction": "up"},
            {"ticker": "0700", "social_mentions": 2, "social_sentiment": None, "direction": "flat"},
            {"ticker": "1810", "social_mentions": 1, "social_sentiment": 0.1, "direction": "down"},
        ]
    ).assign(exchange="HKEX")
    assert rank(frame, "social_mentions")["ticker"].tolist() == ["0700", "9988", "1810"]
    assert rank(frame, "sentiment")["ticker"].tolist() == ["9988", "1810", "0700"]
    assert rank(frame, "direction")["ticker"].tolist() == ["9988", "0700", "1810"]
    assert rank(frame.iloc[::-1], "social_mentions")["ticker"].tolist() == [
        "0700",
        "9988",
        "1810",
    ]
