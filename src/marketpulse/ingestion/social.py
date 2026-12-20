"""Normalize actor datasets without manufacturing engagement or dates."""

import html
import re
import unicodedata
from urllib.parse import urlsplit, urlunsplit

import pandas as pd

from marketpulse.config import MARKETS, Asset

METADATA = ("likes", "reposts", "views", "author_followers", "channel_subscribers")
TAG = re.compile(r"</?[A-Za-z][^>]*>")


def clean_text(value: object) -> str:
    return " ".join(html.unescape(TAG.sub(" ", str(value or ""))).split())


def public_url(value: object) -> str | None:
    try:
        url = urlsplit(str(value or ""))
        if url.scheme in ("http", "https") and url.hostname and not url.username:
            return urlunsplit((url.scheme, url.netloc, url.path, url.query, ""))
    except ValueError:
        pass
    return None


def matching_alias(asset: Asset, text: str) -> str | None:
    content = unicodedata.normalize("NFKC", text).casefold()
    for alias in sorted(asset.queries, key=len, reverse=True):
        token = unicodedata.normalize("NFKC", alias).casefold()
        if token.isascii():
            if token.isdecimal():
                # Reject an isolated price or count; ticker context can use
                # a cashtag, exchange suffix or a stock-specific list.
                pattern = (
                    rf"(?<![\w.]){re.escape(token)}\.(?:hk|ks)(?!\w)"
                    rf"|[（(【#]\s*{re.escape(token)}(?![0-9])"
                )
            else:
                pattern = rf"(?<![a-z0-9]){re.escape(token)}(?![a-z0-9])"
            if re.search(pattern, content):
                return alias
        elif token in content:
            return alias
    return None


def published_stamp(value: object, zone: str | None = None) -> pd.Timestamp | None:
    if not isinstance(value, (str, pd.Timestamp)) or not value:
        return None
    if isinstance(value, str) and not re.search(r"\d{1,2}:\d{2}", value):
        return None
    try:
        date = pd.Timestamp(value)
        if pd.isna(date):
            return None
        if date.tz is None:
            if not zone:
                return None
            date = date.tz_localize(zone)
        return date.tz_convert("UTC")
    except (ValueError, OverflowError):
        return None


def count(value: object) -> int | None:
    if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
        return value
    if isinstance(value, str) and re.fullmatch(r"[0-9]+(?:,[0-9]{3})*", value):
        return int(value.replace(",", ""))
    return None


def language(text: str) -> str:
    if re.search(r"[가-힣]", text):
        return "ko"
    if re.search(r"[\u3400-\u9fff]", text):
        return "zh"
    return "en" if text.isascii() and re.search("[A-Za-z]", text) else "und"


def normalize_social(
    source: str,
    rows: list[dict],
    asset: Asset,
    *,
    start: pd.Timestamp,
    as_of: pd.Timestamp,
    collected_at: pd.Timestamp,
) -> tuple[list[dict], dict[str, int]]:
    stats = {
        "raw": 0,
        "invalid_time": 0,
        "outside_window": 0,
        "duplicate": 0,
        "irrelevant": 0,
        "errors": 0,
    }
    out = {}
    channel_subs: dict[str, int | None] = {}
    if source == "telegram":
        for row in rows:
            if row.get("type") == "channel":
                channel_subs[str(row.get("channel", "")).casefold()] = count(row.get("subscribers"))
    for row in rows:
        row_type = row.get("type")
        if row_type == "notice":
            notice = row.get("code")
            if notice != "no_results":
                stats["errors"] += 1
            continue
        if row_type in {"error", "source_error", "invalid_input"}:
            stats["errors"] += 1
            continue
        if row_type in {"channel", "no_results", "comment", "member"}:
            continue
        if source == "naver" and str(row.get("stockCode")) != asset.ticker:
            continue
        stats["raw"] += 1
        if source == "lihkg":
            record_id = row.get("thread_id")
            if row.get("reply_id") is not None:
                record_id = f"{record_id}/reply/{row['reply_id']}"
            url = row.get("thread_url") or row.get("url")
            thread_id = str(row.get("thread_id", ""))
            if not url and thread_id.isdecimal():
                url = f"https://lihkg.com/thread/{thread_id}/page/1"
            title, text = row.get("title"), row.get("content")
            date, likes = row.get("created_at"), row.get("like_count")
        elif source == "naver":
            record_id, url = row.get("postId"), row.get("url")
            title, text = row.get("title"), row.get("text")
            date, likes = row.get("writtenAt"), row.get("likes")
            if row.get("postType") == "itemNewsPrice":
                stats["irrelevant"] += 1
                continue
        elif source == "telegram":
            channel = str(row.get("channel", "")).casefold()
            post_id = row.get("postId", row.get("id"))
            record_id = f"{channel}/{post_id}" if channel and post_id is not None else None
            url, title, text = row.get("url"), None, row.get("text")
            date, likes = row.get("date"), None
        else:
            raise ValueError(f"Unsupported social source {source}")
        timestamp = published_stamp(date, MARKETS[asset.exchange][1])
        if timestamp is None:
            stats["invalid_time"] += 1
            continue
        if not start <= timestamp < as_of:
            stats["outside_window"] += 1
            continue
        title, body = clean_text(title), clean_text(text)
        text = body if body.startswith(title) else f"{title} {body}".strip()
        alias = matching_alias(asset, text)
        if source == "naver":
            alias = alias or asset.ticker  # An exact, dedicated stock board.
        if not alias or not record_id or not text or not public_url(url):
            stats["irrelevant"] += 1
            continue
        record_id = str(record_id)
        if record_id in out:
            stats["duplicate"] += 1
        engagement = {
            "likes": count(likes),
            "reposts": count(row.get("reposts")),
            "views": count(row.get("views")),
            "author_followers": count(row.get("authorFollowers")),
            "channel_subscribers": channel_subs.get(channel) if source == "telegram" else None,
        }
        record = {
            "exchange": asset.exchange,
            "ticker": asset.ticker,
            "source": source,
            "source_record_id": record_id,
            "url": public_url(url),
            "canonical_url": public_url(url),
            "title": title,
            "text": text[:4000],
            "published_at_utc": timestamp,
            "collected_at_utc": collected_at,
            "available_at_utc": timestamp,
            "language": language(text),
            **engagement,
            "missing_fields": [field for field in METADATA if engagement[field] is None],
            "query_alias": alias,
            "publisher": None,
            "relevance": None,
            "timestamp_quality": "publication_timestamp",
        }
        if record_id not in out or len(record["text"]) > len(out[record_id]["text"]):
            out[record_id] = record
    return list(out.values()), stats
