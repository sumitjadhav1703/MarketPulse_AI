"""Sentiment contract checks without downloading model weights."""

import pandas as pd
import pytest

from marketpulse.sentiment import normalize_probabilities, score_events


def test_normalization_uses_labels_and_not_response_order():
    scores = normalize_probabilities({"Neutral": 0.2, "Negative": 0.1, "Positive": 0.7})
    assert scores["score"] == pytest.approx(0.6)
    assert scores["confidence"] == pytest.approx(0.7)
    assert [scores[key] for key in ("positive", "neutral", "negative")] == [0.7, 0.2, 0.1]


@pytest.mark.parametrize(
    "probabilities",
    [
        {"Neutral": 0.2, "Positive": 0.8},
        {"Neutral": 0.2, "Negative": 0.1, "Positive": 0.8},
        {"Neutral": 0.6, "Negative": -0.1, "Positive": 0.5},
        {"Neutral": 0.6, "Negative": float("nan"), "Positive": 0.4},
    ],
)
def test_normalization_rejects_bad_provider_outputs(probabilities):
    with pytest.raises(ValueError):
        normalize_probabilities(probabilities)


def test_synthetic_multilingual_fixture_scores_are_bounded_and_preserve_order():
    events = pd.DataFrame(
        [
            {"text": "騰訊獲利增加", "positive": 0.8, "neutral": 0.1, "negative": 0.1},
            {"text": "삼성전자 실적 악화", "positive": 0.1, "neutral": 0.2, "negative": 0.7},
            {
                "text": "Tencent reports earnings tomorrow",
                "positive": 0.1,
                "neutral": 0.8,
                "negative": 0.1,
            },
        ]
    )
    scores = score_events(events, model_id="fixture", revision="v1", synthetic=True)
    assert scores["score"].tolist() == pytest.approx([0.7, -0.6, 0.0])
    assert scores["confidence"].between(0, 1).all()
    assert list(scores["text"]) == list(events["text"])


def test_model_cache_uses_text_and_revision_and_skips_empty_text(tmp_path, monkeypatch):
    from marketpulse import sentiment

    batches = []

    def load(_model, revision):
        def classify(texts, **_options):
            batches.append((revision, texts))
            probabilities = [
                {"label": "negative", "score": 0.1},
                {"label": "positive", "score": 0.2},
                {"label": "neutral", "score": 0.7},
            ]
            return [probabilities for _ in texts]

        return classify

    monkeypatch.setattr(sentiment, "_load_classifier", load)
    events = pd.DataFrame({"text": [" 騰訊業績 ", "騰訊業績", ""]})
    scores = score_events(events, model_id="stub", revision="a", cache_dir=tmp_path)
    assert scores["score"].iloc[:2].tolist() == pytest.approx([0.1, 0.1])
    assert pd.isna(scores.iloc[-1]["score"])
    score_events(events, model_id="stub", revision="a", cache_dir=tmp_path)
    score_events(events, model_id="stub", revision="b", cache_dir=tmp_path)
    assert batches == [("a", ["騰訊業績"]), ("b", ["騰訊業績"])]
