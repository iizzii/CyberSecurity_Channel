"""Global news RSS scout for News246."""

from __future__ import annotations

import xml.etree.ElementTree as ET
from dataclasses import dataclass
from urllib.request import Request, urlopen

DEFAULT_FEEDS = [
    ("BBC World", "https://feeds.bbci.co.uk/news/world/rss.xml"),
    ("NPR World", "https://feeds.npr.org/1004/rss.xml"),
    ("Al Jazeera", "https://www.aljazeera.com/xml/rss/all.xml"),
]


@dataclass
class NewsItem:
    source: str
    title: str
    summary: str
    link: str
    published: str


def fetch_global_news(limit: int = 10, timeout: float = 10.0) -> list[NewsItem]:
    """Fetch top global news headlines from public RSS feeds."""
    items: list[NewsItem] = []
    for source, url in DEFAULT_FEEDS:
        try:
            req = Request(url, headers={"User-Agent": "News246Bot/1.0"})
            with urlopen(req, timeout=timeout) as resp:
                xml_bytes = resp.read()
            root = ET.fromstring(xml_bytes)
            for elem in root.findall(".//item")[:5]:
                title = (elem.findtext("title") or "").strip()
                summary = (elem.findtext("description") or "").strip()
                link = (elem.findtext("link") or "").strip()
                pub = (elem.findtext("pubDate") or "").strip()
                if title and link:
                    items.append(NewsItem(source=source, title=title, summary=summary, link=link, published=pub))
        except Exception:
            continue
        if len(items) >= limit:
            break
    return items[:limit]
