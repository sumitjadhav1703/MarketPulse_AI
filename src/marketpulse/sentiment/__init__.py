"""CPU sentiment scoring for public, untrusted text."""

from __future__ import annotations

import hashlib
import json
import math
from collections.abc import Mapping
from pathlib import Path
from tempfile import NamedTemporaryFile

import pandas as pd

PROBABILITIES = ("positive", "neutral", "negative")
_LABELS = {"pos": "positive", "neu": "neutral", "neg": "negative"}
_BATCH_SIZE = 16
_MAX_TOKENS = 256


def normalize_probabilities(scores: Mapping[str, float]) -> dict[str, float]:
    """Validate the configured classifier's labels without guessing label order."""
    probabilities: dict[str, float] = {}
    for label, score in scores.items():
        name = label.strip().casefold()
        name = _LABELS.get(name, name)
        probability = float(score)
        if name in probabilities or not math.isfinite(probability) or not 0 <= probability <= 1:
            raise ValueError("Unexpected classifier probability or duplicate label")
        probabilities[name] = probability
    if set(probabilities) != set(PROBABILITIES) or not math.isclose(
        sum(probabilities.values()), 1.0, abs_tol=1e-4
    ):
        raise ValueError("Classifier must return positive, neutral and negative softmax scores")
    return {
        **probabilities,
        "score": probabilities["positive"] - probabilities["negative"],
        "confidence": max(probabilities.values()),
    }


def _load_classifier(model_id: str, revision: str):
    from transformers import pipeline

    return pipeline(
        "text-classification",
        model=model_id,
        revision=revision,
        device=-1,
        token=False,
        trust_remote_code=False,
        model_kwargs={"use_safetensors": True},
    )


def _cached(path: Path) -> dict[str, float] | None:
    if not path.is_file():
        return None
    try:
        return normalize_probabilities(json.loads(path.read_text(encoding="utf-8")))
    except (AttributeError, TypeError, ValueError):
        return None


def _save(path: Path, scores: dict[str, float]) -> None:
    with NamedTemporaryFile(mode="w", dir=path.parent, encoding="utf-8", delete=False) as file:
        temporary = Path(file.name)
        try:
            json.dump({name: scores[name] for name in PROBABILITIES}, file)
            file.close()
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def _fixture_scores(events: pd.DataFrame, texts: list[str]) -> list[dict[str, float]]:
    """Use annotated fixtures, or a deterministic neutral fixture default."""
    probabilities = events.reindex(columns=PROBABILITIES)
    neutral = {"positive": 0.0, "neutral": 1.0, "negative": 0.0}
    scores = []
    for text, row in zip(texts, probabilities.itertuples(index=False, name=None), strict=True):
        if not text:
            scores.append({})
            continue
        fixture = (
            neutral
            if all(pd.isna(value) for value in row)
            else dict(zip(PROBABILITIES, row, strict=True))
        )
        scores.append(normalize_probabilities(fixture))
    return scores


def score_events(
    events: pd.DataFrame,
    *,
    model_id: str,
    revision: str,
    cache_dir: Path | None = None,
    synthetic: bool = False,
) -> pd.DataFrame:
    """Attach probabilities and version metadata. Empty text carries unknown sentiment."""
    texts = [value.strip() if isinstance(value, str) else "" for value in events["text"]]
    if synthetic:
        scores = _fixture_scores(events, texts)
    else:
        cache = Path(cache_dir) if cache_dir is not None else None
        if cache is not None:
            cache.mkdir(parents=True, exist_ok=True)

        paths: dict[str, Path] = {}
        results = {"": {}}
        pending = []
        for text in dict.fromkeys(texts):
            if not text:
                continue
            if cache is not None:
                digest = hashlib.sha256(f"{model_id}\0{revision}\0{_MAX_TOKENS}\0{text}".encode())
                path = cache / f"{digest.hexdigest()}.json"
                paths[text] = path
                cached = _cached(path)
                if cached is not None:
                    results[text] = cached
                    continue
            pending.append(text)

        if pending:
            classifier = _load_classifier(model_id, revision)
            for offset in range(0, len(pending), _BATCH_SIZE):
                batch = pending[offset : offset + _BATCH_SIZE]
                outputs = classifier(
                    batch,
                    batch_size=_BATCH_SIZE,
                    top_k=None,
                    function_to_apply="softmax",
                    truncation=True,
                    max_length=_MAX_TOKENS,
                )
                for text, output in zip(batch, outputs, strict=True):
                    by_label = {row["label"]: row["score"] for row in output}
                    if len(by_label) != len(output):
                        raise ValueError("Classifier returned duplicate labels")
                    results[text] = normalize_probabilities(by_label)
                    if text in paths:
                        _save(paths[text], results[text])
        scores = [results[text] for text in texts]

    scored = events.copy()
    for name in (*PROBABILITIES, "score", "confidence"):
        scored[name] = [row.get(name, float("nan")) for row in scores]
    scored["sentiment_model"] = "synthetic_fixture" if synthetic else model_id
    scored["sentiment_revision"] = "1" if synthetic else revision
    return scored
