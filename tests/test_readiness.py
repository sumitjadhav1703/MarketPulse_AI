"""Exercise the submission gate with controlled, offline evidence only."""

import json
import shutil
import sys
from pathlib import Path

import pandas as pd
import pytest

from marketpulse import readiness
from marketpulse.cli import main
from marketpulse.config import SOCIAL_SOURCES, load_config
from marketpulse.pipeline import run_pipeline
from marketpulse.readiness import check_run
from marketpulse.reporting import write_static_report
from marketpulse.storage import read_json, write_json

ROOT = Path(__file__).resolve().parents[1]
CONFIG_PATH = ROOT / "configs" / "pipeline.yaml"


@pytest.fixture(scope="module")
def replay_evidence(tmp_path_factory):
    root = tmp_path_factory.mktemp("readiness")
    config = load_config(CONFIG_PATH)
    output = root / "local-replay"
    run_pipeline(config, mode="replay", output=output, cache=root / "cache", command=[])
    return config, output


def mocked_receipts(config, manifest):
    receipts = []
    next_id = 0
    for exchange, sources in SOCIAL_SOURCES.items():
        market = [asset for asset in config.assets if asset.exchange == exchange]
        for source in sources:
            groups = [[asset] for asset in market] if source == "lihkg" else [market]
            for group in groups:
                next_id += 1
                receipts.append(
                    {
                        "source": source,
                        "exchange": exchange,
                        "tickers": [asset.ticker for asset in group],
                        "aliases": {asset.ticker: asset.queries for asset in group},
                        "actor_id": config.actors[source],
                        "build": config.actor_builds[source],
                        "run_id": f"fixture-run-{next_id}",
                        "dataset_id": f"fixture-dataset-{next_id}",
                        "status": "SUCCEEDED",
                        "input": {},
                        "cap_reached": False,
                    }
                )
    for asset in config.assets:
        receipts.append(
            {
                "source": "exa",
                "exchange": asset.exchange,
                "ticker": asset.ticker,
                "request_id": f"fixture-exa-{asset.ticker}",
                "input": {
                    "query": f"{asset.symbol} {asset.name}",
                    "startPublishedDate": manifest["window_start_utc"],
                    "endPublishedDate": manifest["as_of_utc"],
                },
            }
        )
    return receipts


def mark_live_shaped(path, config, manifest):
    manifest.update(
        mode="live",
        data_origin="live",
        status="complete",
        smoke=False,
        price_source="Controlled fixture export",
    )
    manifest["stages"].update(collection="complete", sentiment="complete")
    for row in manifest["coverage"]:
        row["status"] = "ok"
        if row["source"] == "prices":
            row.update(expected_bars=row["count"], missing_bars=0)
        elif row["source"] != "exa":
            row.update(
                missing_likes=0, missing_reposts=0, missing_views=0, missing_author_followers=0
            )
    receipts = mocked_receipts(config, manifest)
    write_json(path / "manifest.json", manifest)
    write_json(path / "provenance.json", receipts)
    pd.DataFrame(manifest["coverage"]).to_csv(path / "coverage.csv", index=False)

    forecasts = pd.read_csv(path / "forecasts.csv", dtype={"ticker": str})
    forecasts["coverage_status"] = "ok"
    forecasts.to_csv(path / "forecasts.csv", index=False)
    records = read_json(path / "forecasts.json")
    for record in records:
        record["coverage_status"] = "ok"
    write_json(path / "forecasts.json", records)

    bars = pd.read_csv(path / "bars.csv", dtype={"ticker": str})
    bars["provider"] = "prices"
    bars["adjustment_policy"] = "vendor_ohlc_no_dividend_adjustment"
    bars.to_csv(path / "bars.csv", index=False)

    news = pd.read_csv(path / "news.csv", dtype={"ticker": str})
    news["url"] = news["url"].str.replace("example.invalid", "fixture.example.org", regex=False)
    news["publisher"] = "Fixture News"
    news.to_csv(path / "news.csv", index=False)
    write_static_report(path)


@pytest.fixture
def live_shaped_evidence(replay_evidence, tmp_path):
    config, replay = replay_evidence
    output = tmp_path / "live-shaped-test-double"
    shutil.copytree(replay, output)
    mark_live_shaped(output, config, read_json(output / "manifest.json"))
    return config, output


@pytest.fixture
def mocked_live_evidence(live_shaped_evidence, monkeypatch):
    monkeypatch.setattr(readiness, "SOURCE_RESTRICTIONS", {})
    return live_shaped_evidence


def test_live_shaped_gate_passes_local_checks_and_leaves_artifacts_untouched(mocked_live_evidence):
    config, output = mocked_live_evidence
    before = {artifact.name: artifact.read_bytes() for artifact in output.iterdir()}
    result = check_run(output, config)
    assert result["blockers"] == []
    assert result["verified"]
    assert result["manual_checks"]
    assert {artifact.name: artifact.read_bytes() for artifact in output.iterdir()} == before


def test_unapproved_provider_policy_blocks_live_shaped_evidence(live_shaped_evidence):
    config, output = live_shaped_evidence
    result = check_run(output, config)
    assert any(
        "authorization" in blocker.casefold()
        and all(source in blocker.casefold() for source in ("lihkg", "naver", "telegram"))
        for blocker in result["blockers"]
    )


def test_replay_and_complete_price_only_cannot_count_as_full_live(replay_evidence, tmp_path):
    config, replay = replay_evidence
    assert check_run(replay, config)["blockers"]
    output = tmp_path / "complete-price-only"
    output.mkdir()
    manifest = read_json(replay / "manifest.json")
    manifest.update(mode="prices", data_origin="live", status="complete")
    manifest["stages"] = {"collection": "complete"}
    manifest["artifacts"] = {name: f"{name}.csv" for name in ("coverage", "bars")}
    manifest["coverage"] = [
        row | {"status": "ok"} for row in manifest["coverage"] if row["source"] == "prices"
    ]
    shutil.copy(replay / "bars.csv", output / "bars.csv")
    pd.DataFrame(manifest["coverage"]).to_csv(output / "coverage.csv", index=False)
    write_json(output / "manifest.json", manifest)
    assert check_run(output, config)["blockers"]


@pytest.mark.parametrize("source", ["naver", "exa"])
def test_missing_provider_receipt_blocks_local_submission(mocked_live_evidence, source):
    config, output = mocked_live_evidence
    receipts = read_json(output / "provenance.json")
    missing = next(row for row in receipts if row["source"] == source)
    receipts.remove(missing)
    write_json(output / "provenance.json", receipts)
    result = check_run(output, config)
    assert result["blockers"]
    assert any(
        noun in reason.casefold()
        for noun in ("receipt", "provenance", source)
        for reason in result["blockers"]
    )


def test_fold_target_equal_to_eval_cutoff_blocks_local_submission(mocked_live_evidence):
    config, output = mocked_live_evidence
    folds = pd.read_csv(output / "folds.csv")
    folds.loc[0, "train_max_target_utc"] = folds.loc[0, "eval_start_utc"]
    folds.to_csv(output / "folds.csv", index=False)
    result = check_run(output, config)
    assert result["blockers"]
    assert any(
        noun in reason.casefold()
        for noun in ("fold", "purge", "cutoff", "timing")
        for reason in result["blockers"]
    )


def test_latest_forecast_target_equal_to_as_of_blocks_local_submission(mocked_live_evidence):
    config, output = mocked_live_evidence
    path = output / "forecasts.json"
    records = read_json(path)
    records[0]["target_utc"] = read_json(output / "manifest.json")["as_of_utc"]
    write_json(path, records)
    assert any("forecast" in item.casefold() for item in check_run(output, config)["blockers"])


def test_zero_source_coverage_blocks_local_submission(mocked_live_evidence):
    config, output = mocked_live_evidence
    manifest = read_json(output / "manifest.json")
    coverage = manifest["coverage"]
    row = next(item for item in coverage if item["source"] == "telegram")
    row["count"] = 0
    write_json(output / "manifest.json", manifest)
    pd.DataFrame(coverage).to_csv(output / "coverage.csv", index=False)
    result = check_run(output, config)
    assert result["blockers"]
    assert any("coverage" in reason.casefold() for reason in result["blockers"])


def test_unobserved_author_followers_block_despite_positive_source_counts(mocked_live_evidence):
    config, output = mocked_live_evidence
    manifest = read_json(output / "manifest.json")
    for row in manifest["coverage"]:
        if row["source"] not in {"exa", "prices"}:
            assert row["count"] > 0
            row["missing_author_followers"] = row["count"]
    write_json(output / "manifest.json", manifest)
    pd.DataFrame(manifest["coverage"]).to_csv(output / "coverage.csv", index=False)
    assert any("author_followers" in reason for reason in check_run(output, config)["blockers"])


def test_readiness_cli_returns_json_and_distinct_exit_codes(
    replay_evidence, mocked_live_evidence, monkeypatch, capsys
):
    for (_, output), expected_code in [(replay_evidence, 3), (mocked_live_evidence, 0)]:
        monkeypatch.setattr(
            sys,
            "argv",
            [
                "marketpulse",
                "verify-submission",
                "--run",
                str(output),
                "--config",
                str(CONFIG_PATH),
            ],
        )
        assert main() == expected_code
        result = json.loads(capsys.readouterr().out)
        assert bool(result["blockers"]) == (expected_code == 3)
        assert result["manual_checks"]


def test_tampered_paired_summary_blocks_local_submission(mocked_live_evidence):
    config, output = mocked_live_evidence
    path = output / "held_out_comparison.csv"
    rows = pd.read_csv(path)
    rows.loc[0, "mae_delta_bps"] += 1
    rows.to_csv(path, index=False)
    assert any("Paired comparison" in reason for reason in check_run(output, config)["blockers"])
