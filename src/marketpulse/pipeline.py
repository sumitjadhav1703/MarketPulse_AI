"""Run collection and analysis explicitly, retaining reproducible stage evidence."""

import json
import logging
import os
from dataclasses import asdict
from datetime import timedelta
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path
from uuid import uuid4

import pandas as pd

from marketpulse.config import SOCIAL_SOURCES, SOURCE_RESTRICTIONS, Config
from marketpulse.features import build_features
from marketpulse.fixtures import FIXTURE_AS_OF, synthetic_market
from marketpulse.ingestion.collect import collect_events, collect_prices, restricted_social_coverage
from marketpulse.ingestion.prices import build_schedule
from marketpulse.modeling import evaluate, forecast
from marketpulse.modeling.comparison import compare_held_out
from marketpulse.schemas import BAR_COLUMNS, EVENT_COLUMNS, SCORED_COLUMNS
from marketpulse.sentiment import score_events
from marketpulse.storage import fingerprint, read_json, write_json

_LOG = logging.getLogger(__name__)
_DATES = {
    "bar_start_utc",
    "bar_end_utc",
    "published_at_utc",
    "available_at_utc",
    "collected_at_utc",
}
_PRICE_COLS = ["exchange", "ticker", "currency"]
_NEWS_COLS = [
    "exchange",
    "ticker",
    "title",
    "url",
    "published_at_utc",
    "score",
    "publisher",
]


def credentials() -> dict[str, bool]:
    return {
        name: bool(os.environ.get(name, "").strip())
        and os.environ[name] not in {"your_token", "your_key"}
        for name in ("APIFY_API_TOKEN", "EXA_API_KEY")
    }


def _versions() -> dict[str, str]:
    packages = {}
    for name in (
        "marketpulse",
        "numpy",
        "pandas",
        "exchange-calendars",
        "httpx",
        "scikit-learn",
        "streamlit",
        "plotly",
        "torch",
        "transformers",
    ):
        try:
            packages[name] = version(name)
        except PackageNotFoundError:
            continue
    return packages


def _records(frame: pd.DataFrame) -> list[dict]:
    return json.loads(frame.to_json(orient="records", date_format="iso", double_precision=15))


def _from_records(records: list[dict], columns: list[str]) -> pd.DataFrame:
    frame = pd.DataFrame(records) if records else pd.DataFrame(columns=columns)
    if not set(columns) <= set(frame):
        raise ValueError("Replay bundle does not contain the expected schema")
    for name in _DATES.intersection(frame.columns):
        frame[name] = pd.to_datetime(frame[name], utc=True)
    return frame


def run_pipeline(
    config: Config,
    *,
    mode: str,
    output: Path,
    cache: Path,
    command: list[str],
    as_of: pd.Timestamp | None = None,
    bundle: Path | None = None,
    smoke: bool = False,
    price_bars: Path | None = None,
    price_source: str | None = None,
) -> dict:
    snapshot = read_json(bundle) if bundle else None
    if snapshot is not None:
        if snapshot.get("schema_version") != 1 or snapshot.get("config_sha256") != fingerprint(
            asdict(config)
        ):
            raise ValueError("Replay bundle schema or configuration fingerprint differs")
        as_of = pd.Timestamp(snapshot["as_of_utc"])
    if as_of is None:
        as_of = FIXTURE_AS_OF if mode == "replay" else pd.Timestamp.now(tz="UTC").floor("min")
    if as_of.tz is None or pd.isna(as_of):
        raise ValueError("Supply --as-of with an explicit UTC offset")
    as_of = as_of.tz_convert("UTC")
    if mode in {"live", "prices"} and (price_bars is None or not (price_source or "").strip()):
        raise ValueError(
            "Supply --price-bars and --price-source for a permitted hourly OHLCV export."
        )
    if snapshot and snapshot.get("data_origin") != "synthetic":
        price_source = snapshot.get("price_source")
        if not price_source or any(row.get("provider") == "yahoo" for row in snapshot["bars"]):
            raise ValueError(
                "Earlier live bundle lacks a current permitted price input. Generate a new run."
            )
    if mode == "live":
        required = ["EXA_API_KEY"]
        if any(source not in SOURCE_RESTRICTIONS for source in config.actors):
            required.append("APIFY_API_TOKEN")
        available = credentials()
        missing = [name for name in required if not available[name]]
        if missing:
            raise ValueError("Live mode requires exported " + ", ".join(missing))
    if mode != "replay" and as_of > pd.Timestamp.now(tz="UTC"):
        raise ValueError("Live observations require a current or historical as-of")
    output.mkdir(parents=True, exist_ok=False, mode=0o700)
    data_origin = (
        "synthetic"
        if mode == "replay" and not bundle
        else (snapshot["data_origin"] if snapshot else "live")
    )
    assets = config.assets
    if smoke:
        assets = tuple(
            next(asset for asset in assets if asset.exchange == ex) for ex in SOCIAL_SOURCES
        )
    start = as_of - timedelta(days=config.social_days)
    price_start = (as_of - timedelta(days=config.price_days)).normalize()
    stages: dict[str, str] = {}
    manifest = {
        "schema_version": 1,
        "run_id": uuid4().hex,
        "mode": mode,
        "data_origin": data_origin,
        "source_restrictions": SOURCE_RESTRICTIONS.copy(),
        "status": "incomplete",
        "as_of_utc": as_of.isoformat(),
        "window_start_utc": start.isoformat(),
        "started_at_utc": pd.Timestamp.now(tz="UTC"),
        "price_interval": config.price_interval,
        "price_method": "Session-aligned 60-minute decision bars; short bars diagnostic only",
        "price_source": price_source,
        "config_sha256": fingerprint(asdict(config)),
        "config": asdict(config),
        "command": command,
        "versions": _versions(),
        "seed": config.seed,
        "smoke": smoke or bool(snapshot and snapshot.get("smoke")),
        "stages": stages,
        "artifacts": {},
        "rows": {},
        "sha256": {},
        "errors": [],
    }

    def save_manifest() -> None:
        write_json(output / "manifest.json", manifest)

    def stage(name: str, status: str) -> None:
        stages[name] = status
        save_manifest()

    def table(name: str, frame: pd.DataFrame, *, with_json: bool = False) -> None:
        filename = f"{name}.csv"
        display = frame.copy() if "title" in frame else frame
        if "title" in display:
            # Prevent scraped article titles becoming formulas when opened in a spreadsheet.
            display["title"] = display["title"].map(
                lambda value: (
                    f"'{value}"
                    if isinstance(value, str) and value.lstrip().startswith(("=", "+", "-", "@"))
                    else value
                )
            )
        display.to_csv(output / filename, index=False)
        manifest["artifacts"][name] = filename
        manifest["rows"][name] = len(frame)
        manifest["sha256"][name] = fingerprint(_records(frame))
        if with_json:
            write_json(output / f"{name}.json", _records(frame))
            manifest["artifacts"][f"{name}_json"] = f"{name}.json"

    save_manifest()
    try:
        stage("collection", "running")
        schedule = build_schedule(price_start, as_of + timedelta(days=14), config.price_interval)
        if mode == "replay":
            if snapshot:
                bars = _from_records(snapshot["bars"], BAR_COLUMNS)
                events = _from_records(snapshot["events"], EVENT_COLUMNS + SCORED_COLUMNS)
                coverage = snapshot["coverage"]
                provenance = snapshot.get("provenance", [])
            else:
                full = schedule.bar_end_utc - schedule.bar_start_utc == timedelta(hours=1)
                bars, events, coverage = synthetic_market(config, schedule[full], start, as_of)
                provenance = []
        else:
            bars, coverage = collect_prices(
                price_bars, price_source, assets, schedule, as_of, start
            )
            events, provenance = pd.DataFrame(columns=EVENT_COLUMNS), []
            if mode == "live":
                events, social_quality, provenance = collect_events(
                    config,
                    assets,
                    start,
                    as_of,
                    cache,
                    apify_token=os.environ.get("APIFY_API_TOKEN", ""),
                    exa_key=os.environ["EXA_API_KEY"],
                    smoke=smoke,
                )
                coverage.extend(social_quality)
        if snapshot and data_origin != "synthetic":
            # Historical bundles may predate the source access review.
            allowed = set(config.actors).difference(SOURCE_RESTRICTIONS) | {"exa"}
            events = events[events.source.isin(allowed)]
            coverage = [row for row in coverage if row["source"] in allowed | {"prices"}]
            provenance = [row for row in provenance if row["source"] in allowed]
            for exchange, sources in SOCIAL_SOURCES.items():
                market = tuple(asset for asset in assets if asset.exchange == exchange)
                for source in sources:
                    if source in SOURCE_RESTRICTIONS:
                        coverage.extend(restricted_social_coverage(market, source))
        if not bars.empty:
            bars = bars[(bars.bar_start_utc >= price_start) & (bars.bar_end_utc <= as_of)]
        if not events.empty:
            events = events[(events.published_at_utc >= start) & (events.published_at_utc < as_of)]
        coverage_frame = pd.DataFrame(coverage)
        table("coverage", coverage_frame)
        table("bars", bars)
        manifest["coverage"] = coverage
        write_json(output / "provenance.json", provenance)
        manifest["artifacts"]["provenance"] = "provenance.json"
        collection_ok = bool(coverage) and all(row["status"] == "ok" for row in coverage)
        collection_status = (
            "synthetic"
            if data_origin == "synthetic"
            else ("complete" if collection_ok else "partial")
        )
        stage("collection", collection_status)
        if mode == "prices":
            manifest["status"] = "complete" if collection_ok and not smoke else "incomplete"
            return manifest

        stage("sentiment", "running")
        scored = (
            events
            if snapshot
            else score_events(
                events,
                model_id=config.model_id,
                revision=config.model_revision,
                cache_dir=cache / "sentiment" if mode == "live" else None,
                synthetic=data_origin == "synthetic",
            )
        )
        # Keep this bundle locally: it includes collected post text.
        saved = {
            "schema_version": 1,
            "data_origin": data_origin,
            "as_of_utc": as_of.isoformat(),
            "config_sha256": manifest["config_sha256"],
            "price_source": price_source,
            "smoke": manifest["smoke"],
            "bars": _records(bars),
            "events": _records(scored),
            "coverage": coverage,
            "provenance": provenance,
        }
        write_json(output / "data_bundle.json", saved)
        manifest["artifacts"]["data_bundle"] = "data_bundle.json"
        table("news", scored.loc[scored.source.eq("exa")].reindex(columns=_NEWS_COLS))
        manifest["sha256"]["events"] = fingerprint(saved["events"])
        manifest["rows"]["events"] = len(scored)
        stage("sentiment", "synthetic" if data_origin == "synthetic" else "complete")

        stage("evaluation", "running")
        full = schedule.bar_end_utc - schedule.bar_start_utc == timedelta(hours=1)
        decision_schedule = schedule[full]
        decision_bars = bars[bars.bar_end_utc - bars.bar_start_utc == timedelta(hours=1)]
        features = build_features(
            decision_bars, scored, decision_schedule, ("lihkg", "naver", "telegram", "exa")
        )
        evaluation = evaluate(
            features,
            start_utc=start,
            min_train_groups=config.min_train_groups,
            threshold=config.threshold,
        )
        latest = forecast(features, evaluation, as_of=as_of, threshold=config.threshold)
        universe = pd.DataFrame(
            {
                "exchange": asset.exchange,
                "ticker": asset.ticker,
                "currency": asset.currency,
                "asset_name": asset.name,
            }
            for asset in assets
        )
        latest = universe.merge(latest, on=_PRICE_COLS, how="left", validate="one_to_one")
        asset_coverage = coverage_frame.groupby(["exchange", "ticker"])["status"].agg(
            lambda statuses: (
                "synthetic"
                if data_origin == "synthetic"
                else ("ok" if statuses.eq("ok").all() else "partial")
            )
        )
        latest = latest.join(asset_coverage.rename("coverage_status"), on=["exchange", "ticker"])
        latest["forecast_available"] = latest.predicted_price.notna()
        columns = ["cutoff_utc", "target_utc", "close", "support", "resistance"]
        observed = (
            features.sort_values("cutoff_utc")
            .groupby(["exchange", "ticker"])
            .tail(1)
            .set_index(["exchange", "ticker"])[columns]
            .rename(columns={"close": "current_price"})
        )
        for name in observed.columns:
            fallback = latest.set_index(["exchange", "ticker"]).index.map(observed[name])
            latest[name] = latest[name].where(latest[name].notna(), fallback)
        latest["position"] = latest.position.fillna("NONE")
        # Rankings describe the full collection window. Model features use shorter causal windows.
        social_events = scored.loc[scored.source.ne("exa")]
        totals = social_events.groupby(["exchange", "ticker"]).size()
        source_means = social_events.groupby(["exchange", "ticker", "source"]).score.mean()
        sentiment = source_means.groupby(level=["exchange", "ticker"]).mean()
        keys = ["exchange", "ticker"]
        latest["social_mentions"] = latest.set_index(keys).index.map(totals).fillna(0).astype(int)
        latest["social_sentiment"] = latest.set_index(keys).index.map(sentiment)
        for source in ("lihkg", "naver", "telegram", "exa"):
            selected = scored.loc[scored.source.eq(source)].groupby(keys)
            latest[f"{source}_mentions"] = (
                latest.set_index(keys).index.map(selected.size()).fillna(0).astype(int)
            )
            latest[f"{source}_sentiment"] = latest.set_index(keys).index.map(selected.score.mean())
        table("forecasts", latest, with_json=True)
        calendar_days = pd.date_range(start.floor("D"), as_of.floor("D"), freq="D")
        days = pd.MultiIndex.from_tuples(
            [
                (asset.exchange, asset.ticker, source, day)
                for asset in assets
                for source in (*SOCIAL_SOURCES[asset.exchange], "exa")
                for day in calendar_days
            ],
            names=["exchange", "ticker", "source", "utc_day"],
        )
        counts = (
            scored.assign(utc_day=pd.to_datetime(scored.published_at_utc, utc=True).dt.floor("D"))
            .groupby(days.names)
            .size()
        )
        table("daily_coverage", counts.reindex(days, fill_value=0).rename("count").reset_index())
        errors = evaluation.predictions.loc[evaluation.predictions.split.eq("test")].copy()
        errors["absolute_return_error"] = (errors.predicted_return - errors.actual_return).abs()
        table("largest_test_errors", errors.nlargest(30, "absolute_return_error"))
        table("history", features[features.cutoff_utc >= start])
        table("metrics", evaluation.metrics)
        table("held_out_comparison", compare_held_out(evaluation.predictions))
        table("evaluated_predictions", evaluation.predictions)
        table("folds", evaluation.splits)
        stage("evaluation", evaluation.status)
        complete = (
            collection_ok
            and evaluation.status == "complete"
            and latest.forecast_available.all()
            and not manifest["smoke"]
        )
        manifest["status"] = (
            "synthetic"
            if data_origin == "synthetic"
            else ("complete" if complete else "incomplete")
        )
        stage("report", "running")
        from marketpulse.reporting import write_static_report

        path = write_static_report(output)
        manifest["artifacts"]["report"] = path.name
        stage("report", "complete")
        return manifest
    except Exception as exc:
        _LOG.debug("Pipeline stage failed", exc_info=True)
        manifest["status"] = "incomplete"
        failed_stage = next((name for name, status in stages.items() if status == "running"), "run")
        stages[failed_stage] = "error"
        manifest["errors"].append({"stage": failed_stage, "type": type(exc).__name__})
        raise
    finally:
        manifest["finished_at_utc"] = pd.Timestamp.now(tz="UTC")
        save_manifest()
