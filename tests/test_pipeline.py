"""Exercise the installed CLI and dashboard with network access denied."""

import json
import runpy
import socket
import sys
from datetime import timedelta
from pathlib import Path

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from streamlit.testing.v1 import AppTest

from marketpulse.config import load_config
from marketpulse.pipeline import run_pipeline
from marketpulse.reporting import write_static_report

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(scope="module")
def replay_run(tmp_path_factory):
    output = tmp_path_factory.mktemp("marketpulse") / "replay"

    def reject_network(*_args, **_kwargs):
        pytest.fail("Offline replay attempted network access.")

    with pytest.MonkeyPatch.context() as patch:
        patch.delenv("APIFY_API_TOKEN", raising=False)
        patch.delenv("EXA_API_KEY", raising=False)
        patch.setattr(socket.socket, "connect", reject_network)
        patch.setattr(socket.socket, "connect_ex", reject_network)
        patch.setattr(socket, "getaddrinfo", reject_network)
        patch.setattr(
            sys,
            "argv",
            [
                "marketpulse",
                "run",
                "--config",
                str(ROOT / "configs" / "pipeline.yaml"),
                "--mode",
                "replay",
                "--output",
                str(output),
            ],
        )
        try:
            runpy.run_module("marketpulse.cli", run_name="__main__")
        except SystemExit as exc:
            assert exc.code in (None, 0)
    return output


def test_replay_emits_labeled_artifacts_and_bounded_forecasts(replay_run):
    manifest = json.loads((replay_run / "manifest.json").read_text())
    assert manifest["mode"] == "replay"
    assert manifest["data_origin"] == "synthetic"
    assert manifest["status"] == "synthetic"
    expected = {
        "forecasts.json",
        "forecasts.csv",
        "metrics.csv",
        "evaluated_predictions.csv",
        "coverage.csv",
        "daily_coverage.csv",
        "history.csv",
        "news.csv",
        "folds.csv",
    }
    assert expected.issubset({path.name for path in replay_run.iterdir()})
    as_of = pd.Timestamp(manifest["as_of_utc"])
    assert as_of - pd.Timestamp(manifest["window_start_utc"]) == timedelta(days=10)
    forecast = pd.read_csv(replay_run / "forecasts.csv", dtype={"ticker": str})
    assert forecast.groupby("exchange")["ticker"].nunique().to_dict() == {"HKEX": 5, "KRX": 5}
    assert set(forecast["currency"]) == {"HKD", "KRW"}
    assert forecast["target_utc"].map(pd.Timestamp).gt(as_of).all()
    assert (forecast["predicted_price"] > 0).all()
    assert (forecast["support"] <= forecast["current_price"]).all()
    assert (forecast["resistance"] >= forecast["current_price"]).all()
    assert (forecast["position"] == "NONE").all()
    history = pd.read_csv(replay_run / "evaluated_predictions.csv")
    assert history["target_utc"].map(pd.Timestamp).le(as_of).all()
    assert set(history["model"]) >= {"persistence", "price_ridge", "sentiment_ridge"}

    daily = pd.read_csv(replay_run / "daily_coverage.csv", dtype={"ticker": str})
    coverage = pd.read_csv(replay_run / "coverage.csv", dtype={"ticker": str})
    keys = ["exchange", "ticker", "source"]
    assert not daily.duplicated([*keys, "utc_day"]).any()
    assert 0 in daily["count"].values
    assert_frame_equal(
        daily.groupby(keys)[["count"]].sum(),
        coverage.loc[coverage["source"] != "prices"].set_index(keys)[["count"]].sort_index(),
    )


def test_static_reviewer_report_exposes_synthetic_provenance_and_markets(replay_run):
    report = write_static_report(replay_run).read_text(encoding="utf-8")
    assert "synthetic" in report.casefold()
    assert "HKEX" in report and "KRX" in report
    assert "0700" in report and "005930" in report


def test_bundle_replay_keeps_synthetic_provenance_and_repeatable_results(replay_run, tmp_path):
    config = load_config(ROOT / "configs" / "pipeline.yaml")
    output = tmp_path / "bundled-replay"
    manifest = run_pipeline(
        config,
        mode="replay",
        output=output,
        cache=tmp_path / "cache",
        command=[],
        bundle=replay_run / "data_bundle.json",
    )
    assert manifest["status"] == manifest["data_origin"] == "synthetic"
    for name in ("forecasts.csv", "metrics.csv"):
        original = pd.read_csv(replay_run / name, dtype={"ticker": str})
        replay = pd.read_csv(output / name, dtype={"ticker": str})
        assert_frame_equal(original, replay, rtol=1e-10, atol=1e-12)


def test_dashboard_loads_the_replay_and_identifies_synthetic_evidence(replay_run, monkeypatch):
    monkeypatch.setenv("MARKETPULSE_RUN_DIR", str(replay_run))
    monkeypatch.setenv("STREAMLIT_BROWSER_GATHER_USAGE_STATS", "false")
    app = AppTest.from_file(str(ROOT / "app.py")).run(timeout=30)
    assert not app.exception
    banners = [*app.warning, *app.info, *app.caption, *app.markdown]
    assert any("synthetic" in node.value.casefold() for node in banners)
    assert app.dataframe
    assert set(app.dataframe[0].value["Currency"]) == {"HKD"}

    exchange = next(widget for widget in app.selectbox if widget.label == "Exchange")
    exchange.select("KRX").run()
    assert not app.exception
    assert set(app.dataframe[0].value["Currency"]) == {"KRW"}
    ranking = next(widget for widget in app.selectbox if widget.label == "Rank by")
    ranking.select("sentiment").run()
    assert not app.exception
    sentiments = app.dataframe[0].value["Social sentiment"].dropna()
    assert sentiments.is_monotonic_decreasing


def test_empty_scored_bundle_produces_price_only_coverage(replay_run, tmp_path):
    from marketpulse.config import load_config
    from marketpulse.pipeline import run_pipeline

    snapshot = json.loads((replay_run / "data_bundle.json").read_text())
    snapshot["events"] = []
    snapshot["data_origin"] = "live"
    snapshot["price_source"] = "Controlled fixture export"
    snapshot["coverage"] = [
        {**row, "status": "ok" if row["source"] == "prices" else "empty"}
        for row in snapshot["coverage"]
    ]
    path = tmp_path / "empty-events.json"
    path.write_text(json.dumps(snapshot))
    output = tmp_path / "sparse-result"
    result = run_pipeline(
        load_config(ROOT / "configs" / "pipeline.yaml"),
        mode="replay",
        output=output,
        cache=tmp_path / "cache",
        command=["marketpulse", "run", "--mode", "replay"],
        bundle=path,
    )
    assert result["status"] == "incomplete"
    assert result["rows"]["events"] == 0
    assert result["rows"]["news"] == 0
    forecast = pd.read_csv(output / "forecasts.csv")
    assert (forecast["social_mentions"] == 0).all()
    assert forecast["social_sentiment"].isna().all()


def test_historical_live_bundle_cannot_restore_restricted_social_inputs(replay_run, tmp_path):
    from marketpulse.config import SOURCE_RESTRICTIONS

    snapshot = json.loads((replay_run / "data_bundle.json").read_text())
    snapshot["data_origin"] = "live"
    snapshot["price_source"] = "Controlled fixture export"
    snapshot["provenance"] = [
        {"source": source, "run_id": "discarded-fixture"} for source in SOURCE_RESTRICTIONS
    ]
    path = tmp_path / "earlier-live.json"
    path.write_text(json.dumps(snapshot))
    output = tmp_path / "reviewed"
    manifest = run_pipeline(
        load_config(ROOT / "configs" / "pipeline.yaml"),
        mode="replay",
        output=output,
        cache=tmp_path / "cache",
        command=[],
        bundle=path,
    )
    bundle = json.loads((output / "data_bundle.json").read_text())
    assert bundle["events"] and {row["source"] for row in bundle["events"]} == {"exa"}
    assert bundle["provenance"] == []
    assert len([row for row in manifest["coverage"] if row["status"] == "restricted"]) == 20
    assert manifest["status"] == "incomplete"
