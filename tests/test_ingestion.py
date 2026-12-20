"""Synthetic requests and records shaped like the documented provider output."""

import json
from pathlib import Path

import httpx
import pandas as pd
import pytest

from marketpulse.config import Asset, load_config
from marketpulse.ingestion.collect import collect_social_rows, fetch_social
from marketpulse.ingestion.http import ProviderError, request_json
from marketpulse.ingestion.providers import Apify, normalize_news, search_news
from marketpulse.ingestion.social import normalize_social

START = pd.Timestamp("2025-02-01T00:00:00Z")
AS_OF = pd.Timestamp("2025-02-11T00:00:00Z")
TENCENT = Asset("HKEX", "0700", "Tencent", "0700.HK", "HKD", ["Tencent", "騰訊", "腾讯"])
SAMSUNG = Asset(
    "KRX", "005930", "Samsung Electronics", "005930.KS", "KRW", ["Samsung Electronics", "삼성전자"]
)


def normalized(source, rows, asset):
    return normalize_social(source, rows, asset, start=START, as_of=AS_OF, collected_at=AS_OF)


def test_lihkg_deduplicates_discussions_across_aliases_and_rejects_unrelated_threads():
    thread = {
        "thread_id": "271",
        "title": "騰訊股價上升",
        "content": "<p>$0700 業績</p>",
        "like_count": 0,
        "created_at": "2025-02-03T10:00:00+08:00",
        "thread_url": "https://lihkg.com/thread/271/page/1",
        "query": "騰訊",
    }
    rows, stats = normalized(
        "lihkg",
        [
            thread,
            {**thread, "query": "$0700"},
            {**thread, "thread_id": "272", "title": "Weather", "content": "Rain"},
            {**thread, "thread_id": "273", "created_at": "unknown"},
            {**thread, "thread_id": "274", "created_at": "2025-02-12T00:00:00Z"},
        ],
        TENCENT,
    )
    assert len(rows) == 1
    row = rows[0]
    assert row["ticker"] == TENCENT.ticker
    assert pd.Timestamp(row["published_at_utc"]) == pd.Timestamp("2025-02-03T02:00:00Z")
    assert row["likes"] == 0
    assert row["views"] is None
    assert row["author_followers"] is None
    assert row["reposts"] is None
    assert "views" in row["missing_fields"]
    assert "likes" not in row["missing_fields"]
    assert "<p>" not in row["text"]
    assert stats


def test_naver_uses_original_korean_publication_and_counts_error_notices():
    rows, stats = normalized(
        "naver",
        [
            {"type": "notice", "code": "source_error", "input": "005930"},
            {"type": "notice", "code": "no_results", "input": "005930"},
            {
                "type": "post",
                "stockCode": "005930",
                "postId": "671",
                "url": "https://finance.naver.com/item/board_read.naver?code=005930&nid=671",
                "title": "삼성전자 뉴스",
                "text": "삼성전자 실적 발표",
                "writtenAt": "2025-02-03T11:20:00+09:00",
                "views": 0,
                "likes": 3,
                "postType": "normal",
                "scrapedAt": "2025-02-10T02:20:00Z",
            },
        ],
        SAMSUNG,
    )
    assert len(rows) == 1
    assert pd.Timestamp(rows[0]["published_at_utc"]) == pd.Timestamp("2025-02-03T02:20:00Z")
    assert rows[0]["views"] == 0
    assert rows[0]["likes"] == 3
    assert stats["errors"] == 1


def test_telegram_subscribers_never_fill_author_followers():
    rows, _ = normalized(
        "telegram",
        [
            {"type": "channel", "channel": "fixturefinance", "subscribers": 120},
            {
                "type": "post",
                "channel": "fixturefinance",
                "postId": "100",
                "url": "https://t.me/fixturefinance/100",
                "date": "2025-02-03T02:30:00Z",
                "text": "腾讯 $0700 profit update",
                "views": 25,
                "reactionsByEmoji": {"👍": 2, "👎": 4},
            },
            {
                "channel": "fixturefinance",
                "postId": "101",
                "url": "https://t.me/fixturefinance/101",
                "date": "2025-02-03T02:30:00Z",
                "text": "Stock ID 107009 mentioned in news",
            },
        ],
        TENCENT,
    )
    assert len(rows) == 1
    assert rows[0]["channel_subscribers"] == 120
    assert rows[0]["author_followers"] is None
    assert rows[0]["views"] == 25


def test_read_retries_rate_limit_and_timeout_within_budget(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    attempts = []

    def handler(request):
        attempts.append(request.method)
        if len(attempts) == 1:
            return httpx.Response(429, headers={"Retry-After": "0"})
        if len(attempts) == 2:
            raise httpx.ReadTimeout("temporary", request=request)
        return httpx.Response(200, json={"items": []})

    with httpx.Client(
        base_url="https://example.invalid", transport=httpx.MockTransport(handler)
    ) as c:
        assert request_json(c, "GET", "/dataset", attempts=3) == {"items": []}
    assert attempts == ["GET", "GET", "GET"]


def test_failed_provider_read_never_exposes_token_or_retries_auth_failure(monkeypatch):
    monkeypatch.setattr("time.sleep", lambda _seconds: None)
    attempts = []
    fake_token = "example-qa-auth-value"

    def handler(request):
        attempts.append(request)
        return httpx.Response(401, json={"message": f"provider may echo {fake_token}"})

    transport = httpx.MockTransport(handler)
    with (
        httpx.Client(base_url="https://example.invalid", transport=transport) as client,
        pytest.raises((RuntimeError, httpx.HTTPError)) as exc_info,
    ):
        request_json(client, "GET", "/dataset", attempts=3, headers={"authorization": fake_token})
    assert len(attempts) == 1
    assert fake_token not in str(exc_info.value)


def test_actor_start_request_is_never_retried_after_ambiguous_transport_timeout():
    attempts = []

    def handler(request):
        attempts.append(request.method)
        raise httpx.ReadTimeout("Response was not received", request=request)

    with (
        httpx.Client(
            base_url="https://example.invalid", transport=httpx.MockTransport(handler)
        ) as c,
        pytest.raises(RuntimeError),
    ):
        request_json(c, "POST", "/runs", attempts=3, json={"limit": 1})
    assert attempts == ["POST"]


def test_news_rejects_unknown_dates_and_deduplicates_tracking_urls():
    story = {
        "url": "https://example.invalid/markets/earnings?utm_medium=fixture",
        "title": "Tencent posts earnings",
        "highlights": ["Tencent disclosed quarterly figures."],
        "publishedDate": "2025-02-03T02:30:00Z",
    }
    rows, stats = normalize_news(
        [
            story,
            {**story, "url": "https://example.invalid/markets/earnings?utm_source=fixture"},
            {**story, "url": "https://example.invalid/undated", "publishedDate": "2025-02-03"},
            {
                **story,
                "url": "https://example.invalid/unrelated",
                "title": "Weather report",
                "highlights": ["It may rain."],
            },
        ],
        TENCENT,
        start=START,
        as_of=AS_OF,
        collected_at=AS_OF,
    )
    assert len(rows) == 1
    assert rows[0]["canonical_url"] == "https://example.invalid/markets/earnings"
    assert pd.Timestamp(rows[0]["published_at_utc"]) == pd.Timestamp("2025-02-03T02:30:00Z")
    assert stats["duplicate"] == stats["invalid_time"] == stats["irrelevant"] == 1


def test_exa_cache_reuses_the_original_query_and_receipt(tmp_path):
    attempts = []

    def handler(request):
        attempts.append((request.url.path, json.loads(request.content)))
        return httpx.Response(200, json={"requestId": "example-request", "results": []})

    with httpx.Client(
        base_url="https://exa.example.invalid", transport=httpx.MockTransport(handler)
    ) as client:
        first = search_news(client, TENCENT, START, AS_OF, 3, tmp_path)
        second = search_news(client, TENCENT, START, AS_OF, 3, tmp_path)
    assert first == second
    assert first[1]["request_id"] == "example-request"
    assert len(attempts) == 1
    path, payload = attempts[0]
    assert path == "/search"
    assert "Tencent" in payload["query"] and "0700.HK" in payload["query"]
    assert payload["numResults"] == 3
    assert pd.Timestamp(payload["startPublishedDate"]) == START
    assert pd.Timestamp(payload["endPublishedDate"]) == AS_OF


def test_apify_paginates_up_to_collection_cap_and_resumes_from_cache(tmp_path):
    config = load_config(Path(__file__).resolve().parents[1] / "configs" / "pipeline.yaml")
    requests = []

    def handler(request):
        requests.append(request)
        match (request.method, request.url.path):
            case ("POST", _):
                return httpx.Response(201, json={"data": {"id": "fixture-run"}})
            case ("GET", "/v2/actor-runs/fixture-run"):
                return httpx.Response(
                    200,
                    json={"data": {"status": "SUCCEEDED", "defaultDatasetId": "fixture-data"}},
                )
            case ("GET", "/v2/datasets/fixture-data/items"):
                offset = int(request.url.params["offset"])
                limit = int(request.url.params["limit"])
                return httpx.Response(200, json=[{"id": i} for i in range(offset, offset + limit)])
        pytest.fail(f"Unexpected provider request {request.method} {request.url.path}")

    with httpx.Client(
        base_url="https://apify.example.invalid", transport=httpx.MockTransport(handler)
    ) as client:
        apify = Apify(client, config, tmp_path, AS_OF)
        rows, receipt = apify.run("telegram", {"maxPosts": 2}, limit=120)
        assert apify.run("telegram", {"maxPosts": 2}, limit=120) == (rows, receipt)
    assert len(rows) == 120
    assert len(requests) == 4
    assert [r.url.params.get("offset") for r in requests[2:]] == ["0", "100"]
    assert receipt["run_id"] == "fixture-run"
    assert receipt["dataset_id"] == "fixture-data"
    assert receipt["cap_reached"]
    assert requests[0].url.params["maxTotalChargeUsd"] == str(config.actor_max_usd)
    assert requests[0].url.params["maxItems"] == "120"


def test_lihkg_keeps_successful_search_result_if_thread_expansion_fails():
    config = load_config(Path(__file__).resolve().parents[1] / "configs" / "pipeline.yaml")

    class SearchOnlyActor:
        def run(self, source, payload, *, limit):
            if payload["mode"] == "thread":
                raise ProviderError("Provider returned HTTP 503")
            return [
                {
                    "thread_id": "271",
                    "title": "騰訊股價上升",
                    "created_at": "2025-02-03T10:00:00+08:00",
                    "thread_url": "https://lihkg.com/thread/271/page/1",
                }
            ], {"status": "SUCCEEDED", "finished_at": AS_OF}

    posts, runs, failed = fetch_social(
        SearchOnlyActor(), "lihkg", (TENCENT,), START, AS_OF, config, limit=10, smoke=True
    )
    assert failed
    assert runs[0]["aliases"][TENCENT.ticker][:2] == ("0700", "$0700")
    events, coverage = [], []
    collect_social_rows(events, coverage, (TENCENT,), "lihkg", posts, runs, failed, START, AS_OF)
    assert len(events) == 1
    assert coverage[0]["status"] == "partial"


def test_live_collection_skips_social_actors_without_source_permission(tmp_path, monkeypatch):
    from marketpulse.ingestion import collect

    config = load_config(Path(__file__).resolve().parents[1] / "configs" / "pipeline.yaml")

    def open_restricted_actor(*_args, **_kwargs):
        pytest.fail("Live collection attempted a restricted social actor.")

    monkeypatch.setattr(collect.Apify, "run", open_restricted_actor)
    monkeypatch.setattr(
        collect,
        "search_news",
        lambda *_args: ([], {"request_id": "news-test", "collected_at": AS_OF}),
    )
    assets = (config.assets[0], config.assets[-1])
    events, coverage, receipts = collect.collect_events(
        config, assets, START, AS_OF, tmp_path, apify_token="", exa_key="fixture", smoke=True
    )
    assert events.empty and len(receipts) == 2
    assert {row["source"] for row in receipts} == {"exa"}
    assert len([row for row in coverage if row["status"] == "restricted"]) == 4
