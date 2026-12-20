"""Timestamp-grouped, purged expanding-window evaluation and next-bar forecasts."""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np
import pandas as pd
from sklearn.impute import SimpleImputer
from sklearn.linear_model import Ridge
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler

from marketpulse.features import PRICE_FEATURES, SOURCE_FEATURES

_MODELS = ("persistence", "price_ridge", "sentiment_ridge")
_KEYS = ["exchange", "ticker", "currency"]
_TIMES = ["cutoff_utc", "target_utc"]
_PREDICTIONS = [
    *_KEYS,
    *_TIMES,
    "current_price",
    "actual_price",
    "actual_return",
    "model",
    "split",
    "fold",
    "predicted_return",
    "predicted_price",
    "direction",
]
_SPLITS = [
    "split",
    "fold",
    "train_start_utc",
    "train_end_utc",
    "train_max_target_utc",
    "eval_start_utc",
    "eval_end_utc",
    "eval_max_target_utc",
    "train_n",
    "eval_n",
    "train_groups",
    "eval_groups",
    "purged_n",
]
_METRICS = [
    "scope",
    "split",
    *_KEYS,
    "model",
    "n",
    "return_mae",
    "return_rmse",
    "price_mae",
    "price_rmse",
    "direction_accuracy",
    "return_mae_vs_persistence",
]


@dataclass
class Evaluation:
    predictions: pd.DataFrame
    metrics: pd.DataFrame
    splits: pd.DataFrame
    status: str
    start_utc: pd.Timestamp
    min_train_groups: int


def _direction(values: pd.Series | np.ndarray, threshold: float) -> np.ndarray:
    return np.select([values > threshold, values < -threshold], ["up", "down"], default="flat")


def _columns(frame: pd.DataFrame, model: str) -> list[str]:
    price = list(PRICE_FEATURES)
    if model == "price_ridge":
        return price
    source_suffixes = tuple(f"_{name}" for name in SOURCE_FEATURES)
    sources = [name for name in frame.columns if name.endswith(source_suffixes)]
    return price + sorted({*sources, "social_disagreement"} & set(frame.columns))


def _returns(train: pd.DataFrame, evaluation: pd.DataFrame, model: str) -> np.ndarray:
    if model == "persistence":
        return np.zeros(len(evaluation))
    fields = _columns(train, model)
    estimator = make_pipeline(
        SimpleImputer(strategy="median", keep_empty_features=True),
        StandardScaler(),
        Ridge(alpha=10.0),
    )
    estimator.fit(train[fields], train["actual_return"])
    return estimator.predict(evaluation[fields]).clip(min=-0.9999)


def _eligible_rows(features: pd.DataFrame, start: pd.Timestamp) -> pd.DataFrame:
    return features.loc[
        features["cutoff_utc"].ge(start)
        & features["target_utc"].gt(features["cutoff_utc"])
        & np.isfinite(features["actual_return"])
        & np.isfinite(features["actual_price"])
    ].sort_values(["cutoff_utc", "exchange", "ticker"])


def score_predictions(predictions: pd.DataFrame, threshold: float = 0.001) -> pd.DataFrame:
    """Measure pooled return errors and per-asset price errors. Ratio 1 equals persistence."""
    rows = []
    for scope, by in (
        ("overall", ["split"]),
        ("exchange", ["split", "exchange"]),
        ("asset", ["split", *_KEYS]),
    ):
        for key, comparable in predictions.groupby(by, sort=True):
            metadata = dict(zip(by, key, strict=True))
            persistence = comparable.loc[comparable["model"].eq("persistence"), "actual_return"]
            baseline = persistence.abs().mean()
            for model, group in comparable.groupby("model", sort=True):
                returns = group["predicted_return"] - group["actual_return"]
                prices = group["predicted_price"] - group["actual_price"]
                return_mae = returns.abs().mean()
                rows.append(
                    {
                        **metadata,
                        "scope": scope,
                        "model": model,
                        "n": len(group),
                        "return_mae": return_mae,
                        "return_rmse": np.sqrt(returns.pow(2).mean()),
                        "price_mae": prices.abs().mean() if scope == "asset" else np.nan,
                        "price_rmse": np.sqrt(prices.pow(2).mean()) if scope == "asset" else np.nan,
                        "direction_accuracy": (
                            _direction(group["predicted_return"], threshold)
                            == _direction(group["actual_return"], threshold)
                        ).mean(),
                        "return_mae_vs_persistence": return_mae / baseline
                        if baseline > 0
                        else np.nan,
                    }
                )
    return pd.DataFrame(rows, columns=_METRICS)


def evaluate(
    features: pd.DataFrame,
    *,
    start_utc: pd.Timestamp,
    min_train_groups: int = 12,
    threshold: float = 0.001,
) -> Evaluation:
    """Reserve the last 20% of decision groups as a final test, with no model tuning."""
    if min_train_groups < 2 or not math.isfinite(threshold) or threshold < 0:
        raise ValueError("Evaluation needs at least two training groups and a finite threshold")
    start = pd.Timestamp(start_utc)
    rows = _eligible_rows(features, start)
    groups = pd.DatetimeIndex(rows["cutoff_utc"].unique())
    prediction_parts = []
    split_audit = []
    if len(groups) > min_train_groups + 2:
        test_count = max(2, math.ceil(len(groups) * 0.20))
        end_of_development = len(groups) - test_count
        warmup_count = max(min_train_groups + 1, math.ceil(len(groups) * 0.40))
        if warmup_count < end_of_development:
            test_start = groups[end_of_development]
            development_eval = groups[warmup_count:end_of_development]
            validation = np.array_split(
                np.arange(len(development_eval)), min(3, len(development_eval))
            )
            windows = [
                ("validation", index, development_eval[offsets])
                for index, offsets in enumerate(validation, start=1)
            ]
            windows.append(("test", 1, groups[end_of_development:]))
            for split, fold, times in windows:
                candidates = rows.loc[rows["cutoff_utc"].lt(times[0])]
                train = candidates.loc[candidates["target_utc"].lt(times[0])]
                observed = rows.loc[rows["cutoff_utc"].isin(times)]
                if split == "validation":
                    observed = observed.loc[observed["target_utc"].lt(test_start)]
                train_groups = train["cutoff_utc"].nunique()
                if train_groups < min_train_groups or observed.empty:
                    continue
                split_audit.append(
                    {
                        "split": split,
                        "fold": fold,
                        "train_start_utc": train["cutoff_utc"].min(),
                        "train_end_utc": train["cutoff_utc"].max(),
                        "train_max_target_utc": train["target_utc"].max(),
                        "eval_start_utc": observed["cutoff_utc"].min(),
                        "eval_end_utc": observed["cutoff_utc"].max(),
                        "eval_max_target_utc": observed["target_utc"].max(),
                        "train_n": len(train),
                        "eval_n": len(observed),
                        "train_groups": train_groups,
                        "eval_groups": observed["cutoff_utc"].nunique(),
                        "purged_n": len(candidates) - len(train),
                    }
                )
                observed = observed[[*_KEYS, *_TIMES, "close", "actual_price", "actual_return"]]
                observed = observed.rename(columns={"close": "current_price"})
                # Models share the same observations and labels throughout each evaluation window.
                inputs = rows.loc[observed.index]
                for model in _MODELS:
                    prediction = _returns(train, inputs, model)
                    prediction_parts.append(
                        observed.assign(
                            model=model,
                            split=split,
                            fold=fold,
                            predicted_return=prediction,
                            predicted_price=observed["current_price"] * (1 + prediction),
                            direction=_direction(prediction, threshold),
                        )
                    )

    predictions = (
        pd.concat(prediction_parts, ignore_index=True).reindex(columns=_PREDICTIONS)
        if prediction_parts
        else pd.DataFrame(columns=_PREDICTIONS)
    )
    splits = pd.DataFrame(split_audit, columns=_SPLITS)
    status = (
        "complete" if set(splits["split"]) == {"validation", "test"} else "insufficient_history"
    )
    return Evaluation(
        predictions,
        score_predictions(predictions, threshold),
        splits,
        status,
        start,
        min_train_groups,
    )


def forecast(
    features: pd.DataFrame,
    evaluation: Evaluation,
    *,
    as_of: pd.Timestamp,
    threshold: float = 0.001,
) -> pd.DataFrame:
    """Refit on available labels for deployment, after the protected evaluation is saved."""
    as_of = pd.Timestamp(as_of)
    rows = features.loc[features["cutoff_utc"].le(as_of)].sort_values("cutoff_utc")
    latest = rows.groupby(["exchange", "ticker"], sort=True).tail(1)
    latest = latest.loc[latest["target_utc"].gt(as_of)].copy()
    known = _eligible_rows(rows, evaluation.start_utc)
    latest["predicted_return"] = 0.0
    latest["model"] = "persistence"
    for cutoff, current in latest.groupby("cutoff_utc", sort=False):
        train = known.loc[known["target_utc"].lt(cutoff)]
        if (
            evaluation.status == "complete"
            and train["cutoff_utc"].nunique() >= evaluation.min_train_groups
        ):
            latest.loc[current.index, "predicted_return"] = _returns(
                train, current, "sentiment_ridge"
            )
            latest.loc[current.index, "model"] = "sentiment_ridge"
    prediction = latest["predicted_return"]
    summaries = [
        name
        for name in latest.columns
        if name.endswith(("_mentions", "_sentiment", "_missing", "_disagreement"))
    ]
    result = latest[
        [*_KEYS, *_TIMES, "close", "support", "resistance", "price_window_bars", *summaries]
    ].rename(columns={"close": "current_price"})
    return result.assign(
        predicted_return=prediction,
        predicted_price=result["current_price"] * (1 + prediction),
        direction=_direction(prediction, threshold),
        position="NONE",
        model=latest["model"],
    ).reset_index(drop=True)
