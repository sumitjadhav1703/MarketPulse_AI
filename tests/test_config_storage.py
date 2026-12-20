"""Configuration validation and safe replacement of existing provider receipts."""

from pathlib import Path

import pytest

from marketpulse.config import load_config
from marketpulse.storage import read_json, write_json

CONFIGS = Path(__file__).resolve().parents[1] / "configs"


def test_asset_config_preserves_ticker_width_and_rejects_a_numeric_ticker(tmp_path):
    config = load_config(CONFIGS / "pipeline.yaml")
    assert sum(asset.exchange == "HKEX" for asset in config.assets) == 5
    assert sum(asset.exchange == "KRX" for asset in config.assets) == 5
    assert {"0700", "$0700", "騰訊"} <= set(config.assets[0].queries)
    for file in CONFIGS.glob("*.yaml"):
        data = file.read_text(encoding="utf-8")
        (tmp_path / file.name).write_text(data.replace('ticker: "0700"', "ticker: 700"))
    with pytest.raises(ValueError, match="Invalid asset"):
        load_config(tmp_path / "pipeline.yaml")


def test_failed_json_replacement_keeps_previous_receipt(tmp_path):
    path = tmp_path / "receipt.json"
    write_json(path, {"run_id": "example-id"})
    with pytest.raises(ValueError):
        write_json(path, {"bad_value": float("nan")})
    assert read_json(path) == {"run_id": "example-id"}
    assert list(tmp_path.iterdir()) == [path]
