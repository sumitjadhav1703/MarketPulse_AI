"""Descriptive matched-row comparison of final held-out return errors."""

import numpy as np
import pandas as pd

_MODEL = "sentiment_ridge"
_BASELINES = ("price_ridge", "persistence")
_KEYS = ["exchange", "ticker", "currency", "cutoff_utc", "target_utc"]
_RETURNS = ["actual_return", "predicted_return"]
_OUTPUT = [
    "scope",
    "exchange",
    "model",
    "baseline",
    "n",
    "model_mae_bps",
    "baseline_mae_bps",
    "mae_delta_bps",
    "wins",
    "ties",
    "losses",
    "start_date_utc",
    "end_date_utc",
    "distinct_cutoff_days_utc",
]


def _paired_errors(rows: pd.DataFrame) -> pd.DataFrame:
    rows = rows[[*_KEYS, "model", *_RETURNS]].copy()
    for field in ("cutoff_utc", "target_utc"):
        rows[field] = pd.to_datetime(rows[field], utc=True, errors="coerce", format="mixed")
    if rows[_KEYS].isna().any().any() or rows["target_utc"].le(rows["cutoff_utc"]).any():
        raise ValueError("Held-out rows require complete keys and ordered cutoff and target times")
    if set(rows["model"]) != {_MODEL, *_BASELINES}:
        raise ValueError(
            "Held-out rows must contain exactly sentiment Ridge and both baseline models"
        )
    if rows.duplicated(["exchange", "ticker", "cutoff_utc", "model"]).any():
        raise ValueError("Duplicate model predictions for a held-out asset cutoff")

    rows[_RETURNS] = rows[_RETURNS].apply(pd.to_numeric, errors="coerce").astype(float)
    if not np.isfinite(rows[_RETURNS]).all().all():
        raise ValueError("Held-out actual and predicted returns must be finite")
    if rows.groupby(_KEYS)["actual_return"].nunique().ne(1).any():
        raise ValueError("Models disagree on the actual return for a held-out observation")

    with np.errstate(over="ignore"):
        rows["absolute_error"] = (rows["predicted_return"] - rows["actual_return"]).abs()
    if not np.isfinite(rows["absolute_error"]).all():
        raise ValueError("Held-out absolute return errors must be finite")
    paired = rows.pivot(index=_KEYS, columns="model", values="absolute_error")
    if paired.isna().any().any():
        raise ValueError("Held-out models do not predict the exact same asset cutoffs and targets")
    return paired.reset_index()


def compare_held_out(predictions: pd.DataFrame) -> pd.DataFrame:
    """Return paired MAE differences in bps, with negative values favoring sentiment Ridge."""
    if predictions.empty or not predictions["split"].eq("test").any():
        return pd.DataFrame(columns=_OUTPUT)
    paired = _paired_errors(predictions.loc[predictions["split"].eq("test")])
    scopes = [
        ("overall", None, paired),
        *(("exchange", exchange, rows) for exchange, rows in paired.groupby("exchange", sort=True)),
    ]
    records = []
    for scope, exchange, rows in scopes:
        days = rows["cutoff_utc"].dt.normalize()
        for baseline in _BASELINES:
            delta = rows[_MODEL] - rows[baseline]
            # Treat floating-point differences of at most 1e-8 bps as ties.
            tied = np.isclose(delta, 0, rtol=0, atol=1e-12)
            records.append(
                {
                    "scope": scope,
                    "exchange": exchange,
                    "model": _MODEL,
                    "baseline": baseline,
                    "n": len(rows),
                    "model_mae_bps": rows[_MODEL].mean() * 10_000,
                    "baseline_mae_bps": rows[baseline].mean() * 10_000,
                    "mae_delta_bps": delta.mean() * 10_000,
                    "wins": ((delta < 0) & ~tied).sum(),
                    "ties": tied.sum(),
                    "losses": ((delta > 0) & ~tied).sum(),
                    "start_date_utc": days.min().date().isoformat(),
                    "end_date_utc": days.max().date().isoformat(),
                    "distinct_cutoff_days_utc": days.nunique(),
                }
            )
    result = pd.DataFrame(records, columns=_OUTPUT)
    if not np.isfinite(result[["model_mae_bps", "baseline_mae_bps", "mae_delta_bps"]]).all().all():
        raise ValueError("Held-out summary errors must be finite")
    return result
