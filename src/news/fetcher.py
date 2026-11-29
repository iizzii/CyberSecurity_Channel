"""Stage 2: RSS news fetching, deduplication, ranking, and article extraction."""

from __future__ import annotations

import argparse
import hashlib
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any

import feedparser
import trafilatura

from src.config import ChannelConfig, load_all_channels

log = logging.getLogger(__name__)


@dataclass
class SourceRef:
    name: str
    url: str


@dataclass
class NewsStory:
    id: str
    headline: str
    sources: list[SourceRef]
    published_at: datetime
    summary: str
    full_text: str = ""
    low_detail: bool = False
    text_hash: str = ""
    rank_score: float = 0.0


def _parse_pub_date(entry: Any) -> datetime:
    for key in ("published", "updated"):
        val = entry.get(key)
        if val:
            try:
                dt = parsedate_to_datetime(val)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                return dt.astimezone(timezone.utc)
            except Exception:
                pass
    return datetime.now(timezone.utc)


def _norm_tokens(text: str) -> set[str]:
    return {w for w in re.findall(r"[a-z0-9\u0900-\u097f]{3,}", text.lower())}


def _jaccard(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def fetch_and_rank(
    channel: ChannelConfig,
    hours: int = 24,
    limit: int = 3,
    seen_ids: set[str] | None = None,
    extract_text: bool = True,
) -> tuple[list[NewsStory], list[str]]:
    """Fetch RSS feeds for `channel`, dedupe, rank, and return `(top_stories, dead_feeds)`."""
    cutoff = datetime.now(timezone.utc) - timedelta(hours=hours)
    seen_ids = seen_ids or set()
    raw_items: list[tuple[str, str, str, str, datetime]] = []
    dead_feeds: list[str] = []

    for feed in channel.rss_feeds:
        try:
            parsed = feedparser.parse(feed.url)
            if getattr(parsed, "bozo", False) and not parsed.entries:
                dead_feeds.append(f"{feed.name} ({feed.url})")
                continue
            if not parsed.entries:
                dead_feeds.append(f"{feed.name} ({feed.url})")
                continue
            for entry in parsed.entries[:15]:
                title = (entry.get("title") or "").strip()
                link = (entry.get("link") or "").strip()
                summary = re.sub(r"<[^>]+>", " ", (entry.get("summary") or "")).strip()
                pub = _parse_pub_date(entry)
                if title and link and pub >= cutoff:
                    raw_items.append((feed.name, title, link, summary, pub))
        except Exception as exc:
            dead_feeds.append(f"{feed.name} ({feed.url}): {exc}")

    clusters: list[NewsStory] = []
    for src_name, title, link, summary, pub in raw_items:
        tokens = _norm_tokens(title)
        matched = None
        for c in clusters:
            if _jaccard(tokens, _norm_tokens(c.headline)) >= 0.45:
                matched = c
                break
        if matched:
            if all(s.name != src_name for s in matched.sources):
                matched.sources.append(SourceRef(name=src_name, url=link))
            if pub > matched.published_at:
                matched.published_at = pub
        else:
            sid = hashlib.sha1(title.lower().encode("utf-8")).hexdigest()[:12]
            if sid in seen_ids:
                continue
            clusters.append(
                NewsStory(
                    id=sid,
                    headline=title,
                    sources=[SourceRef(name=src_name, url=link)],
                    published_at=pub,
                    summary=summary,
                )
            )

    now = datetime.now(timezone.utc)
    for c in clusters:
        age_hours = max(0.0, (now - c.published_at).total_seconds() / 3600.0)
        recency_score = max(0.0, 24.0 - age_hours) / 24.0
        c.rank_score = len(c.sources) * 10.0 + recency_score * 5.0

    clusters.sort(key=lambda s: s.rank_score, reverse=True)
    top = clusters[:limit]

    if extract_text:
        for story in top:
            downloaded = trafilatura.fetch_url(story.sources[0].url)
            text = trafilatura.extract(downloaded) if downloaded else None
            if text and len(text.strip()) >= 120:
                story.full_text = text.strip()
                story.low_detail = False
            else:
                story.full_text = story.summary
                story.low_detail = True
            story.text_hash = hashlib.sha256(story.full_text.encode("utf-8")).hexdigest()[:16]

    return top, dead_feeds


def main() -> None:
    parser = argparse.ArgumentParser(description="Fetch, dedupe, and rank RSS stories.")
    parser.add_argument("--channel", default="all", help="Channel id or 'all'")
    parser.add_argument("--limit", type=int, default=3)
    args = parser.parse_args()

    channels = load_all_channels(Path("config/channels"))
    targets = list(channels.values()) if args.channel == "all" else [channels[args.channel]]
    for ch in targets:
        stories, dead = fetch_and_rank(ch, limit=args.limit)
        print(f"\n=== {ch.id.upper()} ({ch.name}) ===")
        if dead:
            print(f"Dead feeds: {dead}")
        for i, s in enumerate(stories, 1):
            srcs = ", ".join(x.name for x in s.sources)
            print(f"  {i}. [{s.rank_score:.1f}] {s.headline} (Sources: {srcs}) [low_detail={s.low_detail}]")


if __name__ == "__main__":
    main()
