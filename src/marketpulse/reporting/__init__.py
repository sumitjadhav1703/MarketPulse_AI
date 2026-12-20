"""Read and render reports from completed run artifacts."""

from html import escape
from pathlib import Path

import pandas as pd

from marketpulse.storage import read_json

RANKS = {
    "social_mentions": "Social mentions",
    "sentiment": "Social sentiment",
    "direction": "Predicted direction",
}
MODEL_NAMES = {
    "persistence": "Persistence",
    "price_ridge": "Price-only Ridge",
    "sentiment_ridge": "Price + sentiment Ridge",
}
SOURCE_NAMES = {"lihkg": "LIHKG", "naver": "Naver Finance", "telegram": "Telegram", "exa": "Exa"}
FORECAST_FIELDS = {
    "ticker": "Ticker",
    "asset_name": "Asset",
    "currency": "Currency",
    "current_price": "Last close",
    "predicted_price": "Next close forecast",
    "predicted_return": "Forecast return",
    "direction": "Direction",
    "position": "Position",
    "support": "Support",
    "resistance": "Resistance",
    "social_mentions": "Social mentions",
    "social_sentiment": "Social sentiment",
    "coverage_status": "Coverage",
}
METRIC_FIELDS = {
    "model": "Model",
    "n": "Observations",
    "return_mae": "Return MAE",
    "return_rmse": "Return RMSE",
    "direction_accuracy": "Direction accuracy",
    "return_mae_vs_persistence": "MAE / persistence",
}
COMPARISON_TITLE = "Paired held-out return errors"
COMPARISON_NOTE = (
    "MAE delta is sentiment MAE minus baseline MAE on matched observations. "
    "Negative values favor sentiment. UTC days count distinct cutoff dates. "
    "This is a descriptive comparison."
)
COMPARISON_FIELDS = {
    "exchange": "Market",
    "baseline": "Baseline",
    "model_mae_bps": "Sentiment MAE (bps)",
    "baseline_mae_bps": "Baseline MAE (bps)",
    "mae_delta_bps": "MAE delta (bps)",
    "n": "Matched observations",
    "distinct_cutoff_days_utc": "UTC days",
}


def read_table(run_dir: Path, name: str) -> pd.DataFrame:
    """Keep leading zeros and tolerate absent artifacts in partial runs."""
    try:
        return pd.read_csv(
            run_dir / name,
            dtype={"ticker": "string"},
            keep_default_na=False,
            na_values=["", "NaN", "nan"],
        )
    except (FileNotFoundError, pd.errors.EmptyDataError):
        return pd.DataFrame()


def rank(frame: pd.DataFrame, criterion: str) -> pd.DataFrame:
    """Use a descending signal key, then the exchange and ticker for ties."""
    source_column = {
        "social_mentions": "social_mentions",
        "sentiment": "social_sentiment",
        "direction": "direction",
    }[criterion]
    if frame.empty:
        return frame.copy()
    order = frame[source_column]
    if criterion == "direction":
        order = order.astype("string").str.lower().map({"up": 2, "flat": 1, "down": 0})
    return (
        frame.assign(_rank=order)
        .sort_values(["_rank", "exchange", "ticker"], ascending=[False, True, True])
        .drop(columns="_rank")
        .reset_index(drop=True)
    )


def held_out(metrics: pd.DataFrame, exchange: str) -> pd.DataFrame:
    if metrics.empty:
        return metrics
    return metrics.loc[
        metrics["scope"].eq("exchange")
        & metrics["split"].eq("test")
        & metrics["exchange"].eq(exchange)
    ]


def forecast_display(frame: pd.DataFrame) -> pd.DataFrame:
    return frame.reindex(columns=FORECAST_FIELDS).rename(columns=FORECAST_FIELDS)


def metrics_display(frame: pd.DataFrame) -> pd.DataFrame:
    table = frame.reindex(columns=METRIC_FIELDS).copy()
    table["model"] = table["model"].replace(MODEL_NAMES)
    return table.rename(columns=METRIC_FIELDS)


def comparison_display(frame: pd.DataFrame, exchange: str | None = None) -> pd.DataFrame:
    if frame.empty:
        return frame
    if exchange is not None:
        frame = frame.loc[frame["scope"].eq("overall") | frame["exchange"].eq(exchange)]
    table = frame.loc[:, list(COMPARISON_FIELDS)].copy()
    table["exchange"] = table["exchange"].fillna("All exchanges")
    table["baseline"] = table["baseline"].replace(MODEL_NAMES)
    return table.rename(columns=COMPARISON_FIELDS)


def run_label(manifest: dict) -> str:
    if manifest.get("data_origin") == "synthetic":
        return "Synthetic replay · simulated data"
    if manifest.get("mode") == "prices":
        return "Price-only capture"
    if "source_restrictions" not in manifest or not manifest.get("price_source"):
        return "Earlier live capture · source authorization unverified"
    if manifest["source_restrictions"]:
        return "Live evaluation · restricted social sources excluded"
    if manifest.get("status") in {"complete", "completed"}:
        return "Live-source run · complete"
    return "Live-source run · incomplete coverage"


def write_static_report(run_dir: Path) -> Path:
    """Write a self-contained, escaped HTML snapshot without external scripts."""
    manifest = read_json(run_dir / "manifest.json")
    forecasts = read_table(run_dir, "forecasts.csv")
    metrics = read_table(run_dir, "metrics.csv")
    comparison = comparison_display(read_table(run_dir, "held_out_comparison.csv"))
    folds = read_table(run_dir, "folds.csv")
    coverage = read_table(run_dir, "coverage.csv")

    def render_table(frame: pd.DataFrame, empty: str) -> str:
        if frame.empty:
            return f"<p>{escape(empty)}</p>"
        return (
            '<div class="table-wrap" tabindex="0">'
            + frame.to_html(index=False, escape=True, na_rep="N/A", border=0)
            + "</div>"
        )

    sections = []
    for exchange in ("HKEX", "KRX"):
        rows = (
            forecasts.loc[forecasts["exchange"].eq(exchange)] if not forecasts.empty else forecasts
        )
        market_metrics = metrics_display(held_out(metrics, exchange))
        ranked = forecast_display(rank(rows, "social_mentions"))
        if not ranked.empty:
            ranked["Forecast return"] = ranked["Forecast return"].map(
                lambda value: f"{value:+.2%}" if pd.notna(value) else "N/A"
            )
            for col in ("Last close", "Next close forecast", "Support", "Resistance"):
                ranked[col] = ranked[col].map(lambda v: f"{v:,.2f}" if pd.notna(v) else "N/A")
        sections.append(
            f"<section><h2>{exchange} asset ranking</h2>"
            + render_table(ranked, "No eligible next-bar forecasts.")
            + "<h3>Held-out model comparison</h3>"
            + render_table(market_metrics, "No held-out estimates for this exchange.")
            + "</section>"
        )
    if not comparison.empty:
        for column in ("Sentiment MAE (bps)", "Baseline MAE (bps)", "MAE delta (bps)"):
            comparison[column] = comparison[column].map("{:.2f}".format)
        sections.append(
            f"<section><h2>{escape(COMPARISON_TITLE)}</h2><p>{escape(COMPARISON_NOTE)}</p>"
            + render_table(comparison, "")
            + "</section>"
        )
    label = escape(run_label(manifest))
    as_of = escape(str(manifest.get("as_of_utc", "Unknown")))
    interval = escape(str(manifest.get("price_interval", "Unknown")))
    window_start = escape(str(manifest.get("window_start_utc", "Unknown")))
    path = run_dir / "report.html"
    path.write_text(
        """<!doctype html>
<html lang="en">
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>MarketPulse AI | Research report</title>
<style>
:root{color-scheme:light;font:16px/1.55 system-ui,sans-serif;color:#17263a;background:#f0f3f7}
body{margin:0} main{max-width:76rem;margin:auto;padding:clamp(1rem,4vw,4rem)}
h1{font-size:2.5rem;margin:0;letter-spacing:-.035em} h2{margin:0 0 1rem} h3{margin:1.5rem 0 .6rem}
header{border-bottom:2px solid #1d5064;padding-bottom:1.5rem}
p{max-width:72ch} section{margin-top:2.5rem}
.meta{color:#405672} .state{font-weight:650;color:#174b59}
.table-wrap{overflow:auto;background:#fff;border:1px solid #bac8d6;padding:.625rem}
.table-wrap:focus-visible{outline:2px solid #205d73;outline-offset:2px}
table{width:100%;border-collapse:collapse;text-align:left;font-size:.87rem}
th,td{padding:.65rem .75rem;border-bottom:1px solid #dfe5ed;text-align:left}
tbody tr:last-child td{border-bottom:0} thead{background:#e6eef4;color:#234154}
td{font-variant-numeric:tabular-nums} td:not(:nth-child(2)){white-space:nowrap}
</style>
<main>
<header><h1>MarketPulse AI</h1>
<p class="state">"""
        + label
        + '</p><p class="meta">As of '
        + as_of
        + " · Interval "
        + interval
        + "<br>Collection window starts "
        + window_start
        + "</p></header>"
        + "".join(sections)
        + "<section><h2>Evaluation windows</h2>"
        + render_table(folds, "No evaluation split was available.")
        + "</section><section><h2>Source coverage</h2>"
        + render_table(
            coverage.reindex(columns=["exchange", "ticker", "source", "status", "count", "detail"]),
            "No coverage file was available.",
        )
        + "</section></main></html>",
        encoding="utf-8",
    )
    return path
