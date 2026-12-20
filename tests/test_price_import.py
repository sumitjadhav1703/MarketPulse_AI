"""Validate the local OHLCV import without credentials or provider access."""

import json
import socket
import sys
from pathlib import Path

import pandas as pd
import pytest

from marketpulse.cli import main
from marketpulse.config import load_config
from marketpulse.ingestion.collect import collect_prices
from marketpulse.ingestion.prices import build_schedule

CONFIG = Path(__file__).resolve().parents[1] / "configs" / "pipeline.yaml"
START = pd.Timestamp("2025-12-22T00:00:00Z")
AS_OF = pd.Timestamp("2025-12-22T04:30:00Z")
SOURCE = "Controlled CSV fixture"


def bar(exchange, ticker, currency, start, end):
    return {
        "exchange": exchange,
        "ticker": ticker,
        "currency": currency,
        "bar_start_utc": start,
        "bar_end_utc": end,
        "open": 100.0,
        "high": 104.0,
        "low": 99.0,
        "close": 101.0,
        "volume": 1000,
    }


@pytest.fixture
def quote_rows():
    return pd.DataFrame(
        [
            bar("HKEX", "0700", "HKD", "2025-12-22T09:30:00+08:00", "2025-12-22T10:30:00+08:00"),
            bar("HKEX", "0700", "HKD", "2025-12-22T02:30:00Z", "2025-12-22T03:30:00Z"),
            bar("HKEX", "0700", "HKD", "2025-12-22T03:30:00Z", "2025-12-22T04:00:00Z"),
            bar("HKEX", "0700", "HKD", "2025-12-22T05:00:00Z", "2025-12-22T06:00:00Z"),
            bar("KRX", "005930", "KRW", "2025-12-22T00:00:00Z", "2025-12-22T01:00:00Z"),
            bar("KRX", "005930", "KRW", "2025-12-22T01:00:00Z", "2025-12-22T02:00:00Z"),
            bar("KRX", "005930", "KRW", "2025-12-22T02:00:00Z", "2025-12-22T03:00:00Z"),
            bar("KRX", "005930", "KRW", "2025-12-22T03:00:00Z", "2025-12-22T04:00:00Z"),
            bar("KRX", "005930", "KRW", "2025-12-22T04:00:00Z", "2025-12-22T05:00:00Z"),
        ]
    )


def import_fixture(rows, tmp_path):
    path = tmp_path / "quotes.csv"
    rows.to_csv(path, index=False)
    config = load_config(CONFIG)
    assets = tuple(asset for asset in config.assets if asset.ticker in {"0700", "005930"})
    schedule = build_schedule(START, pd.Timestamp("2025-12-23T00:00:00Z"))
    return collect_prices(path, SOURCE, assets, schedule, AS_OF, START)


def test_import_preserves_symbols_and_audits_eligible_hourly_and_short_bars(quote_rows, tmp_path):
    prices, coverage = import_fixture(quote_rows, tmp_path)
    assert prices.groupby("ticker").size().to_dict() == {"005930": 4, "0700": 3}
    assert prices["bar_end_utc"].le(AS_OF).all()
    assert prices.loc[prices["ticker"] == "0700", "bar_start_utc"].min() == pd.Timestamp(
        "2025-12-22T01:30:00Z"
    )
    assert set(prices["provider"]) == {SOURCE}
    assert set(prices["adjustment_policy"]) == {"as_supplied"}

    audit = pd.DataFrame(coverage).set_index("ticker")
    assert audit["count"].to_dict() == {"0700": 2, "005930": 4}
    assert audit["observed_short_bars"].to_dict() == {"0700": 1, "005930": 0}
    assert audit["status"].to_dict() == {"0700": "ok", "005930": "ok"}


@pytest.mark.parametrize(
    ("column", "value", "message"),
    [
        ("high", 95.0, "invalid or duplicate"),
        ("volume", -1, "invalid or duplicate"),
        ("bar_start_utc", "2025-12-22T01:30:00", "explicit UTC offsets"),
        ("bar_end_utc", "2025-12-22T02:25:00Z", "exchange session schedule"),
    ],
)
def test_invalid_price_input_is_rejected(quote_rows, tmp_path, column, value, message):
    quote_rows.loc[0, column] = value
    with pytest.raises(ValueError, match=message):
        import_fixture(quote_rows, tmp_path)


def test_duplicate_bar_is_detected_after_normalizing_timezone(quote_rows, tmp_path):
    duplicate = quote_rows.iloc[[0]].assign(
        bar_start_utc="2025-12-22T01:30:00Z", bar_end_utc="2025-12-22T02:30:00Z"
    )
    with pytest.raises(ValueError, match="invalid or duplicate"):
        import_fixture(pd.concat([quote_rows, duplicate], ignore_index=True), tmp_path)


def test_price_cli_records_local_export_origin_without_network(quote_rows, tmp_path, monkeypatch):
    path = tmp_path / "quotes.csv"
    quote_rows.to_csv(path, index=False)
    output = tmp_path / "prices"

    def reject_network(*_args, **_kwargs):
        pytest.fail("Price-only import attempted network access.")

    monkeypatch.setattr(socket.socket, "connect", reject_network)
    monkeypatch.setattr(socket, "getaddrinfo", reject_network)
    monkeypatch.setattr(
        sys,
        "argv",
        [
            "marketpulse",
            "run",
            "--mode",
            "prices",
            "--smoke",
            "--as-of",
            AS_OF.isoformat(),
            "--config",
            str(CONFIG),
            "--price-bars",
            str(path),
            "--price-source",
            SOURCE,
            "--output",
            str(output),
        ],
    )
    assert main() == 3  # Limited history and a smoke scope remain incomplete.
    manifest = json.loads((output / "manifest.json").read_text())
    assert manifest["mode"] == "prices"
    assert manifest["status"] == "incomplete"
    assert manifest["price_source"] == SOURCE
    assert manifest["rows"]["bars"] == 7
    output_bars = pd.read_csv(output / "bars.csv", dtype={"ticker": str})
    assert set(output_bars["ticker"]) == {"0700", "005930"}


def test_replay_rejects_price_import_options(monkeypatch, capsys):
    monkeypatch.setattr(
        sys, "argv", ["marketpulse", "run", "--mode", "replay", "--price-source", SOURCE]
    )
    with pytest.raises(SystemExit) as exc_info:
        main()
    assert exc_info.value.code == 2
    assert "prices or live mode" in capsys.readouterr().err
