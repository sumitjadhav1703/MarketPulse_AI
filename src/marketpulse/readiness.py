"""Offline checks for the evidence intended for the recruiter."""

from dataclasses import asdict
from datetime import timedelta
from pathlib import Path

import numpy as np
import pandas as pd

from marketpulse.config import SOCIAL_SOURCES, SOURCE_RESTRICTIONS, Config
from marketpulse.modeling.comparison import compare_held_out
from marketpulse.storage import fingerprint, read_json

_REQUIRED = (
    "forecasts.json",
    "forecasts.csv",
    "metrics.csv",
    "held_out_comparison.csv",
    "coverage.csv",
    "daily_coverage.csv",
    "news.csv",
    "evaluated_predictions.csv",
    "folds.csv",
    "provenance.json",
    "report.html",
)
_MANUAL = [
    "Open the repository link using the evaluator's granted access.",
    "Confirm actor runs and datasets in Apify and request receipts in Exa.",
    "Agree on secure, revocable evaluator access and send the email with the approved evidence.",
]


def _table(path: Path) -> pd.DataFrame:
    return pd.read_csv(path, dtype={"ticker": str})


def _timestamps(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values, utc=True, errors="coerce", format="mixed")


def check_run(path: Path, config: Config) -> dict[str, list[str]]:
    """Check local evidence consistency. Provider authenticity needs independent verification."""
    blockers: list[str] = []
    verified: list[str] = []

    def require(condition: bool, success: str, failure: str) -> None:
        if condition:
            verified.append(success)
        else:
            blockers.append(failure)

    result = {"blockers": blockers, "verified": verified, "manual_checks": _MANUAL.copy()}
    try:
        manifest = read_json(path / "manifest.json")
        require(
            manifest.get("mode") == manifest.get("data_origin") == "live"
            and manifest.get("smoke") is False,
            "Live run mode and scope",
            "Run a full live collection. Replay, price-only and smoke evidence cannot qualify.",
        )
        require(
            manifest.get("status") == "complete"
            and all(
                manifest.get("stages", {}).get(stage) == "complete"
                for stage in ("collection", "sentiment", "evaluation", "report")
            ),
            "Collection, sentiment, evaluation and report completed",
            "Run stages are incomplete. Check coverage.csv and the manifest.",
        )
        require(
            manifest.get("config_sha256") == fingerprint(asdict(config)),
            "Configuration matches the run",
            "Configuration fingerprint differs from the run. Use its original config.",
        )
        require(
            isinstance(manifest.get("price_source"), str)
            and bool(manifest["price_source"].strip()),
            "A supplied price provider is recorded",
            "No permitted price input is recorded for this run.",
        )
        if SOURCE_RESTRICTIONS:
            blockers.append(
                "No approved live use for configured social sources: "
                + ", ".join(sorted(SOURCE_RESTRICTIONS))
                + ". Establish provider authorization or replace these sources."
            )
        missing = [
            name
            for name in _REQUIRED
            if not (path / name).is_file() or not (path / name).stat().st_size
        ]
        if missing:
            blockers.append("Missing required artifacts: " + ", ".join(missing))
            return result
        start = pd.Timestamp(manifest["window_start_utc"])
        as_of = pd.Timestamp(manifest["as_of_utc"])
        if start.tzinfo is None or as_of.tzinfo is None or as_of - start != timedelta(days=10):
            blockers.append("The run must define a ten-day window with explicit timezones.")
            return result

        assets = {(asset.exchange, asset.ticker) for asset in config.assets}
        social = {
            (exchange, ticker, source)
            for exchange, ticker in assets
            for source in SOCIAL_SOURCES[exchange]
        }
        coverage_expected = social | {
            (exchange, ticker, source)
            for exchange, ticker in assets
            for source in ("prices", "exa")
        }
        keys = ["exchange", "ticker", "source"]
        coverage = _table(path / "coverage.csv").set_index(keys)
        covered = set(coverage.index[coverage.status.eq("ok") & coverage["count"].gt(0)])
        missing_coverage = sorted(coverage_expected - covered)
        require(
            not missing_coverage
            and set(coverage.index) == coverage_expected
            and coverage.index.is_unique,
            "All 40 ticker/provider coverage rows are present with observations",
            "Coverage is missing, duplicated, partial or empty"
            + (
                ": " + ", ".join("/".join(key) for key in missing_coverage)
                if missing_coverage
                else "."
            ),
        )
        social_coverage = coverage.loc[coverage.index.isin(social)]
        unavailable = [
            field
            for field in ("likes", "reposts", "views", "author_followers")
            if f"missing_{field}" not in social_coverage
            or not social_coverage["count"].gt(social_coverage[f"missing_{field}"]).any()
        ]
        require(
            not unavailable,
            "All requested engagement fields have observed social values",
            "No observed social metadata for: " + ", ".join(unavailable) + ".",
        )
        daily = _table(path / "daily_coverage.csv")
        daily_counts = daily.groupby(keys)["count"].sum().sort_index()
        offer_counts = coverage[coverage.index.get_level_values("source") != "prices"]["count"]
        expected_days = pd.date_range(start.floor("D"), as_of.floor("D"), freq="D")
        actual_days = _timestamps(daily.utc_day)
        require(
            not daily.duplicated([*keys, "utc_day"]).any()
            and daily["count"].ge(0).all()
            and actual_days.isin(expected_days).all()
            and len(daily) == len(offer_counts) * len(expected_days)
            and daily_counts.equals(offer_counts.sort_index()),
            "Daily social/news counts reconcile",
            "Daily social/news coverage rows do not reconcile.",
        )

        receipts = read_json(path / "provenance.json")
        social_receipts = {
            (receipt.get("exchange"), ticker, source)
            for receipt in receipts
            if (source := receipt.get("source")) in config.actors
            and receipt.get("actor_id") == config.actors[source]
            and receipt.get("build") == config.actor_builds[source]
            and receipt.get("status") == "SUCCEEDED"
            and receipt.get("run_id")
            and receipt.get("dataset_id")
            for ticker in receipt.get("tickers", [])
        }
        news_receipts = {
            (receipt.get("exchange"), receipt.get("ticker"))
            for receipt in receipts
            if receipt.get("source") == "exa"
            and receipt.get("request_id")
            and pd.Timestamp(receipt.get("input", {}).get("startPublishedDate")) == start
            and pd.Timestamp(receipt.get("input", {}).get("endPublishedDate")) == as_of
        }
        require(
            social <= social_receipts,
            "Matching Apify run and dataset IDs are recorded",
            "Apify provenance is missing for one or more required social asset/source pairs.",
        )
        require(
            assets <= news_receipts,
            "Exa request IDs are recorded for all assets and the query window",
            "Exa provenance is missing for required assets or the query window.",
        )
        news = _table(path / "news.csv")
        published = _timestamps(news.published_at_utc)
        require(
            set(news[["exchange", "ticker"]].itertuples(index=False, name=None)) == assets
            and published.ge(start).all()
            and published.lt(as_of).all()
            and news.url.str.startswith(("http://", "https://"), na=False).all()
            and news.score.between(-1, 1).all(),
            "All assets have dated and scored news links",
            "Dated and scored news with usable source links is required for each asset.",
        )

        forecasts = pd.DataFrame(read_json(path / "forecasts.json"))
        require(
            len(forecasts) == len(assets)
            and set(forecasts[["exchange", "ticker"]].itertuples(index=False, name=None)) == assets
            and forecasts.forecast_available.eq(True).all()
            and forecasts.predicted_price.gt(0).all()
            and np.isfinite(forecasts.predicted_price).all()
            and _timestamps(forecasts.cutoff_utc).le(as_of).all()
            and _timestamps(forecasts.target_utc).gt(as_of).all(),
            "Ten available forecasts with future targets",
            "One or more forecasts are missing, invalid or stale.",
        )

        folds = _table(path / "folds.csv")
        predictions = _table(path / "evaluated_predictions.csv")
        test = predictions.loc[predictions.split.eq("test")]
        matched = compare_held_out(predictions)
        reported = _table(path / "held_out_comparison.csv")
        try:
            pd.testing.assert_frame_equal(
                matched.assign(exchange=matched.exchange.astype("string")),
                reported.assign(exchange=reported.exchange.astype("string")),
                check_dtype=False,
                rtol=1e-9,
                atol=1e-10,
            )
        except AssertionError:
            blockers.append("Paired comparison does not match the held-out prediction rows.")
        else:
            if not matched.empty:
                verified.append("Paired comparison reproduces from held-out prediction rows")
        require(
            set(folds.split) == {"validation", "test"}
            and folds.split.eq("test").sum() == 1
            and _timestamps(folds.train_max_target_utc).lt(_timestamps(folds.eval_start_utc)).all()
            and _timestamps(folds.loc[folds.split.eq("validation"), "eval_max_target_utc"])
            .lt(_timestamps(folds.loc[folds.split.eq("test"), "eval_start_utc"]).iloc[0])
            .all()
            and not matched.empty
            and set(test[["exchange", "ticker"]].itertuples(index=False, name=None)) == assets
            and _timestamps(test.cutoff_utc).ge(start).all()
            and _timestamps(test.target_utc).gt(_timestamps(test.cutoff_utc)).all()
            and _timestamps(test.target_utc).le(as_of).all(),
            "Purged validation and matched held-out predictions cover all ten assets",
            "Held-out evidence is missing, unmatched or outside the permitted timing boundaries.",
        )
    except (OSError, ValueError, TypeError, KeyError, AttributeError) as exc:
        blockers.append(f"Unable to validate run evidence ({type(exc).__name__}).")
    return result
