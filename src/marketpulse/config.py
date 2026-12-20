"""Load the asset universe and bounded collection settings."""

import re
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import yaml

MARKETS = {"HKEX": ("XHKG", "Asia/Hong_Kong", "HKD"), "KRX": ("XKRX", "Asia/Seoul", "KRW")}
SOCIAL_SOURCES = {"HKEX": ("lihkg", "telegram"), "KRX": ("naver", "telegram")}

# Callers can test actor normalization offline. Live collection requires source authorization.
SOURCE_RESTRICTIONS = {
    "telegram": "Telegram restricts ML use of its content without applicable consent.",
    "naver": "Naver Finance disallows generic crawlers. Provider authorization is undocumented.",
    "lihkg": "LIHKG's collection terms could not be verified. Provider authorization is undocumented.",
}


@dataclass(frozen=True)
class Asset:
    exchange: str
    ticker: str
    name: str
    symbol: str
    currency: str
    aliases: list[str]

    @property
    def queries(self) -> tuple[str, ...]:
        form = (self.ticker, f"${self.ticker}", self.symbol)
        if self.exchange == "HKEX":
            form += (f"0{self.ticker}", f"$0{self.ticker}")
        return tuple(dict.fromkeys((*form, *self.aliases)))


@dataclass(frozen=True)
class Config:
    assets: tuple[Asset, ...]
    actors: dict[str, str]
    actor_builds: dict[str, str]
    channels: dict[str, list[str]]
    price_interval: str
    social_days: int
    price_days: int
    social_limit: int
    news_limit: int
    actor_timeout_seconds: int
    actor_max_usd: float
    min_train_groups: int
    threshold: float
    seed: int
    model_id: str
    model_revision: str


def load_config(path: Path) -> Config:
    def read(file: Path) -> dict:
        data = yaml.safe_load(file.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise TypeError("Configuration files must contain YAML mappings")
        return data

    pipeline = read(path)
    assets = tuple(
        Asset(**row) for row in read(path.parent / pipeline.pop("assets_file"))["assets"]
    )
    config = Config(assets=assets, **read(path.parent / pipeline.pop("sources_file")), **pipeline)
    if Counter(asset.exchange for asset in assets) != {"HKEX": 5, "KRX": 5}:
        raise ValueError("Configure five HKEX assets and five KRX assets")
    if len({(asset.exchange, asset.ticker) for asset in assets}) != len(assets):
        raise ValueError("Asset tickers must be unique within each exchange")
    for asset in assets:
        suffix, width = (".HK", 4) if asset.exchange == "HKEX" else (".KS", 6)
        if (
            not isinstance(asset.ticker, str)
            or not re.fullmatch(rf"[0-9]{{{width}}}", asset.ticker)
            or asset.symbol != asset.ticker + suffix
            or asset.currency != MARKETS[asset.exchange][2]
            or not asset.aliases
            or not all(isinstance(alias, str) and alias.strip() for alias in asset.aliases)
        ):
            raise ValueError(f"Invalid asset configuration for {asset.name}")
    if set(config.actors) != {"lihkg", "naver", "telegram"} or not all(
        re.fullmatch(r"[\w-]+(?:/[\w-]+)?", actor) for actor in config.actors.values()
    ):
        raise ValueError("Configure valid Apify actors for LIHKG, Naver and Telegram")
    if set(config.actor_builds) != set(config.actors) or not all(
        re.fullmatch(r"\d+\.\d+\.\d+", build) for build in config.actor_builds.values()
    ):
        raise ValueError("Pin a verified build version for each actor")
    if set(config.channels) != set(MARKETS) or not all(
        1 <= len(channels) <= 10
        and isinstance(channels, list)
        and all(re.fullmatch(r"[A-Za-z0-9_]{4,64}", channel) for channel in channels)
        for channels in config.channels.values()
    ):
        raise ValueError("Configure public Telegram channel handles for each market")
    if not (
        config.price_interval == "1h"
        and config.social_days == 10
        and 21 <= config.price_days <= 55
        and 1 <= config.social_limit <= 1000
        and 1 <= config.news_limit <= 30
        and 10 <= config.actor_timeout_seconds <= 600
        and 0 < config.actor_max_usd <= 1
        and config.min_train_groups >= 3
        and 0 < config.threshold < 1
        and config.model_id
        and config.model_revision
    ):
        raise ValueError("Collection/model settings are outside supported limits")
    return config
