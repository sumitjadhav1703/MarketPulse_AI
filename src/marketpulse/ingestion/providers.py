"""Apify and Exa clients using documented HTTPS API contracts."""

import time
from pathlib import Path

import httpx
import pandas as pd

from marketpulse.config import Asset, Config
from marketpulse.ingestion.http import ProviderError, request_json
from marketpulse.ingestion.social import (
    METADATA,
    clean_text,
    language,
    matching_alias,
    public_url,
    published_stamp,
)
from marketpulse.storage import fingerprint, read_json, write_json


def try_reserve(path: Path) -> bool:
    path.parent.mkdir(parents=True, exist_ok=True)
    try:
        with path.open("x", encoding="utf-8") as file:
            file.write('{"status":"submission_unconfirmed"}\n')
        return True
    except FileExistsError:
        return False


class Apify:
    def __init__(self, client: httpx.Client, config: Config, cache: Path, as_of: pd.Timestamp):
        self.client = client
        self.config = config
        self.cache = cache
        self.as_of = as_of

    def run(self, source: str, payload: dict, *, limit: int) -> tuple[list[dict], dict]:
        actor_id, build = self.config.actors[source], self.config.actor_builds[source]
        params = {
            "build": build,
            "timeout": self.config.actor_timeout_seconds,
            "maxTotalChargeUsd": self.config.actor_max_usd,
            "maxItems": limit,
        }
        path = (
            self.cache
            / "apify"
            / (fingerprint([actor_id, params, payload, self.as_of.isoformat()]) + ".json")
        )
        if try_reserve(path):
            try:
                run = request_json(
                    self.client, "POST", f"/v2/acts/{actor_id}/runs", params=params, json=payload
                )["data"]
            except ProviderError as exc:
                # Explicit rejection is safe to retry on a later invocation.
                if str(exc) in {
                    f"Provider returned HTTP {code}" for code in (400, 401, 402, 403, 404, 429)
                }:
                    path.unlink(missing_ok=True)
                raise
            receipt = {"run_id": run["id"], "actor_id": actor_id, "build": build, "input": payload}
            write_json(path, receipt)
        else:
            receipt = read_json(path)
        if "rows" in receipt:
            return receipt["rows"], {k: v for k, v in receipt.items() if k != "rows"}
        if not receipt.get("run_id"):
            raise ProviderError(
                "Actor submission unconfirmed; reconcile its receipt before retrying"
            )
        deadline = time.monotonic() + self.config.actor_timeout_seconds + 30
        while True:
            run = request_json(self.client, "GET", f"/v2/actor-runs/{receipt['run_id']}")["data"]
            status = run["status"]
            if status in {"SUCCEEDED", "FAILED", "TIMED-OUT", "ABORTED"}:
                break
            if time.monotonic() >= deadline:
                raise ProviderError("Actor still pending; rerun with the same as-of to resume")
            time.sleep(3)
        receipt.update(
            {
                "dataset_id": run.get("defaultDatasetId"),
                "status": status,
                "started_at": run.get("startedAt"),
                "finished_at": run.get("finishedAt"),
                "build_id": run.get("buildId"),
                "usage_usd": run.get("usageTotalUsd"),
            }
        )
        write_json(path, receipt)
        if status != "SUCCEEDED" or not receipt["dataset_id"]:
            return [], receipt
        dataset = f"/v2/datasets/{receipt['dataset_id']}/items"
        rows = []
        page_size = 100
        while len(rows) < limit + 1:
            size = min(page_size, limit + 1 - len(rows))
            page = request_json(
                self.client,
                "GET",
                dataset,
                params={"clean": "true", "format": "json", "offset": len(rows), "limit": size},
            )
            if not isinstance(page, list) or any(not isinstance(row, dict) for row in page):
                raise ProviderError("Dataset response is not a list of records")
            rows.extend(page)
            if len(page) < size:
                break
        receipt["cap_reached"] = len(rows) >= limit or (
            isinstance(receipt["usage_usd"], (int, float))
            and receipt["usage_usd"] >= self.config.actor_max_usd
        )
        receipt["row_count"] = min(len(rows), limit)
        write_json(path, {**receipt, "rows": rows[:limit]})
        return rows[:limit], receipt


def search_news(
    client: httpx.Client,
    asset: Asset,
    start: pd.Timestamp,
    as_of: pd.Timestamp,
    limit: int,
    cache: Path,
) -> tuple[list[dict], dict]:
    payload = {
        "query": f"{asset.name} {asset.symbol} {' '.join(asset.aliases)} equity business news",
        "type": "auto",
        "category": "news",
        "numResults": limit,
        "startPublishedDate": start.isoformat(),
        "endPublishedDate": as_of.isoformat(),
        "contents": {"highlights": True},
    }
    path = cache / "exa" / (fingerprint(payload) + ".json")
    if try_reserve(path):
        try:
            result = request_json(client, "POST", "/search", json=payload)
        except ProviderError as exc:
            if str(exc) in {f"Provider returned HTTP {code}" for code in (400, 401, 402, 403, 429)}:
                path.unlink(missing_ok=True)
            raise
        write_json(
            path,
            {
                "request_id": result.get("requestId"),
                "cost": result.get("costDollars"),
                "input": payload,
                "rows": result["results"],
                "collected_at": pd.Timestamp.now(tz="UTC"),
            },
        )
    result = read_json(path)
    if "rows" not in result:
        raise ProviderError("Exa request unconfirmed; reconcile its receipt before retrying")
    return result["rows"], {k: v for k, v in result.items() if k != "rows"}


def normalize_news(
    rows: list[dict],
    asset: Asset,
    *,
    start: pd.Timestamp,
    as_of: pd.Timestamp,
    collected_at: pd.Timestamp,
) -> tuple[list[dict], dict[str, int]]:
    stats = {
        "raw": len(rows),
        "invalid_time": 0,
        "outside_window": 0,
        "duplicate": 0,
        "irrelevant": 0,
    }
    urls, titles, output = set(), set(), []
    for row in rows:
        timestamp = published_stamp(row.get("publishedDate"))
        if timestamp is None:
            stats["invalid_time"] += 1
            continue
        if not start <= timestamp < as_of:
            stats["outside_window"] += 1
            continue
        url, title = public_url(row.get("url")), clean_text(row.get("title"))
        highlights = row.get("highlights")
        excerpt = (
            clean_text(" ".join(str(part) for part in highlights[:2]))
            if isinstance(highlights, list)
            else ""
        )
        text = f"{title} {excerpt[:360]}".strip()
        alias = matching_alias(asset, text)
        if not url or not title or alias is None:
            stats["irrelevant"] += 1
            continue
        canonical = url.split("?", 1)[0].rstrip("/")
        title_key = title.casefold()
        if canonical in urls or title_key in titles:
            stats["duplicate"] += 1
            continue
        urls.add(canonical)
        titles.add(title_key)
        output.append(
            {
                "exchange": asset.exchange,
                "ticker": asset.ticker,
                "source": "exa",
                "source_record_id": canonical,
                "url": url,
                "canonical_url": canonical,
                "title": title,
                "text": text,
                "published_at_utc": timestamp,
                "available_at_utc": timestamp,
                "collected_at_utc": collected_at,
                "language": language(text),
                **dict.fromkeys(METADATA),
                "missing_fields": [],
                "query_alias": alias,
                "publisher": canonical.split("/")[2],
                "relevance": "verified_alias_match",
                "timestamp_quality": "provider_publication_timestamp",
            }
        )
    return output, stats
