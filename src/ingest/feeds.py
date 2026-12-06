"""Verified primary consumer-security feed ingestion, deduplication & Gemini virality scoring.

Pulls EXCLUSIVELY from high-credibility primary feeds (never unverified social rumors):
  1. FTC Consumer Advice / Scam Alerts RSS & FTC Consumer Protection press feed
  2. FBI IC3 Public Service Announcements (PSA) RSS
  3. CISA Cybersecurity Advisories RSS + CISA Known Exploited Vulnerabilities (KEV) JSON
  4. BleepingComputer RSS
  5. Krebs on Security RSS
  6. NCSC UK Alerts & Guidance RSS

Deduplicates against ``data/published_history.json`` plus existing ``drafts/*.json``
and ``published/*.json``, then ranks fresh consumer-relevant stories (1–100) using
``gemini-3.5-flash-lite`` via the ``google-genai`` SDK, rejecting dry enterprise-only
CVE patches unless they impact everyday consumers.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import html
import json
import os
import re
import sys
import time
from dataclasses import asdict, dataclass, field
from datetime import UTC, datetime, timedelta
from email.utils import parsedate_to_datetime
from pathlib import Path
from typing import Any
from urllib.parse import parse_qsl, urlencode, urlparse, urlunparse

import feedparser
import requests

USER_AGENT = "TrapBlock-VerifiedIngest/1.0 (+https://github.com/iizzii/CyberSecurity_Channel)"
HTTP_TIMEOUT_SEC = 18.0
MAX_RESPONSE_BYTES = 4 * 1024 * 1024  # 4 MiB safety cap
MAX_ARTICLE_CHARS = 4500
MAX_CANDIDATES_FOR_SCORING = 25
JACCARD_DUP_THRESHOLD = 0.62

DEFAULT_SCORING_MODEL = "gemini-3.8-flash"
SCORING_FAILOVER_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.5-flash",
)

TRACKING_QUERY_PREFIXES: tuple[str, ...] = ("utm_", "fbclid", "gclid", "mc_", "yclid")
TRACKING_QUERY_KEYS = frozenset(
    {"at_medium", "at_campaign", "traffic_source", "ref", "source", "rss", "ocid", "sr_share"}
)

STOPWORDS = frozenset(
    {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were",
        "have", "has", "had", "not", "but", "you", "your", "how", "why", "what",
        "when", "who", "will", "can", "all", "new", "now", "more", "out", "about",
        "into", "over", "after", "using", "used", "via", "alert", "alerts", "warning",
        "warnings", "psa", "update", "updates", "report", "reports", "says", "warns",
        "million", "billion", "users", "people", "consumers",
    }
)
_TAG_STRIP_RE = re.compile(r"<[^>]+>")
_TOKEN_RE = re.compile(r"[a-z0-9]{3,}")
_MULTI_WS_RE = re.compile(r"\s+")


@dataclass(frozen=True)
class VerifiedFeed:
    feed_id: str
    source_name: str
    url: str
    kind: str = "rss"  # "rss" | "cisa_kev_json"
    max_items: int = 8


VERIFIED_FEEDS: tuple[VerifiedFeed, ...] = (
    VerifiedFeed(
        feed_id="ftc_scam_alerts",
        source_name="FTC Consumer Advice",
        url="https://consumer.ftc.gov/blog/scam-alerts/rss.xml",
        kind="rss",
        max_items=10,
    ),
    VerifiedFeed(
        feed_id="ftc_consumer_protection",
        source_name="FTC Consumer Protection",
        url="https://www.ftc.gov/feeds/press-release-consumer-protection.xml",
        kind="rss",
        max_items=6,
    ),
    VerifiedFeed(
        feed_id="fbi_ic3_psa",
        source_name="FBI IC3",
        url="https://www.ic3.gov/PSA/RSS",
        kind="rss",
        max_items=8,
    ),
    VerifiedFeed(
        feed_id="cisa_advisories",
        source_name="CISA",
        url="https://www.cisa.gov/cybersecurity-advisories/all.xml",
        kind="rss",
        max_items=6,
    ),
    VerifiedFeed(
        feed_id="cisa_kev",
        source_name="CISA KEV",
        url="https://www.cisa.gov/sites/default/files/feeds/known_exploited_vulnerabilities.json",
        kind="cisa_kev_json",
        max_items=6,
    ),
    VerifiedFeed(
        feed_id="bleepingcomputer",
        source_name="BleepingComputer",
        url="https://www.bleepingcomputer.com/feed/",
        kind="rss",
        max_items=12,
    ),
    VerifiedFeed(
        feed_id="krebsonsecurity",
        source_name="Krebs on Security",
        url="https://krebsonsecurity.com/feed/",
        kind="rss",
        max_items=8,
    ),
    VerifiedFeed(
        feed_id="ncsc_uk",
        source_name="NCSC Consumer Alerts",
        url="https://www.ncsc.gov.uk/api/1/services/v1/all-rss-feed.xml",
        kind="rss",
        max_items=8,
    ),
)

ALLOWED_SOURCE_HOSTS = frozenset(
    {urlparse(feed.url).hostname for feed in VERIFIED_FEEDS if urlparse(feed.url).hostname}
    | {"ftc.gov", "ic3.gov", "cisa.gov", "bleepingcomputer.com", "ncsc.gov.uk", "www.krebsonsecurity.com"}
)


@dataclass
class FeedCandidate:
    feed_id: str
    source_name: str
    title: str
    url: str
    published_date: str
    summary: str
    topic_fingerprint: str
    article_text: str = ""
    virality_score: int = 0
    consumer_relatability: int = 0
    concrete_stakes: int = 0
    visual_drama: int = 0
    is_enterprise_only_cve: bool = False
    reason: str = ""
    suggested_hook_angle: str = ""
    entity_tags: list[str] = field(default_factory=list)


def strip_tracking_params(url: str) -> str:
    """Return canonical HTTPS URL with RSS/analytics tracking query params stripped."""
    parsed = urlparse(url.strip())
    if parsed.scheme not in ("http", "https") or not parsed.netloc:
        raise ValueError(f"Invalid source URL: {url!r}")
    kept_params = [
        (k, v)
        for k, v in parse_qsl(parsed.query, keep_blank_values=False)
        if k.lower() not in TRACKING_QUERY_KEYS
        and not any(k.lower().startswith(pref) for pref in TRACKING_QUERY_PREFIXES)
    ]
    cleaned_path = parsed.path.rstrip("/") or "/"
    return urlunparse(
        (
            "https" if parsed.scheme == "http" and parsed.hostname in ALLOWED_SOURCE_HOSTS else parsed.scheme,
            parsed.netloc.lower(),
            cleaned_path,
            "",
            urlencode(kept_params, doseq=True),
            "",
        )
    )


def _clean_html_text(raw: str) -> str:
    unescaped = html.unescape(str(raw or ""))
    no_tags = _TAG_STRIP_RE.sub(" ", unescaped)
    return _MULTI_WS_RE.sub(" ", no_tags).strip()


def _salient_tokens(text: str) -> set[str]:
    return {tok for tok in _TOKEN_RE.findall(text.lower()) if tok not in STOPWORDS}


def compute_topic_fingerprint(title: str, entity_tags: list[str] | None = None) -> str:
    """Compute a deterministic 16-hex topic fingerprint for deduplication."""
    tokens = sorted(_salient_tokens(title))
    if entity_tags:
        for tag in entity_tags:
            tokens.extend(sorted(_salient_tokens(str(tag))))
    canonical = "|".join(sorted(set(tokens))) or title.strip().lower()
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()[:16]


def jaccard_similarity(a: set[str], b: set[str]) -> float:
    if not a or not b:
        return 0.0
    union = a | b
    return len(a & b) / len(union)


def _parse_entry_date(entry: Any) -> str:
    for key in ("published_parsed", "updated_parsed"):
        val = entry.get(key)
        if val:
            with contextlib.suppress(Exception):
                dt = datetime(val.tm_year, val.tm_mon, val.tm_mday, tzinfo=UTC)
                return dt.strftime("%Y-%m-%d")
    for key in ("published", "updated"):
        raw = entry.get(key)
        if raw:
            with contextlib.suppress(Exception):
                return parsedate_to_datetime(str(raw)).astimezone(UTC).strftime("%Y-%m-%d")
    return datetime.now(tz=UTC).strftime("%Y-%m-%d")


def _http_get_capped(url: str, *, accept: str = "*/*", timeout_sec: float = HTTP_TIMEOUT_SEC) -> bytes:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_SOURCE_HOSTS:
        raise ValueError(f"Blocked non-allowlisted URL host: {parsed.hostname!r}")
    resp = requests.get(
        url,
        headers={"User-Agent": USER_AGENT, "Accept": accept},
        timeout=timeout_sec,
        stream=True,
        allow_redirects=True,
    )
    try:
        resp.raise_for_status()
        final_host = urlparse(resp.url).hostname
        if final_host not in ALLOWED_SOURCE_HOSTS:
            raise ValueError(f"Blocked redirect to non-allowlisted host: {final_host!r}")
        chunks: list[bytes] = []
        total = 0
        for chunk in resp.iter_content(chunk_size=65_536):
            if not chunk:
                continue
            total += len(chunk)
            if total > MAX_RESPONSE_BYTES:
                break
            chunks.append(chunk)
        return b"".join(chunks)
    finally:
        resp.close()


def fetch_verified_feeds(
    feeds: tuple[VerifiedFeed, ...] = VERIFIED_FEEDS,
    *,
    max_age_days: int = 45,
) -> tuple[list[FeedCandidate], list[str]]:
    """Fetch candidates from all verified primary feeds; warn & continue on single-feed timeouts."""
    candidates: list[FeedCandidate] = []
    warnings: list[str] = []
    cutoff_str = (datetime.now(tz=UTC) - timedelta(days=max_age_days)).strftime("%Y-%m-%d")

    for feed in feeds:
        try:
            raw = _http_get_capped(
                feed.url,
                accept="application/json" if feed.kind == "cisa_kev_json" else "application/rss+xml, application/xml, text/xml, */*",
            )
            if feed.kind == "cisa_kev_json":
                payload = json.loads(raw.decode("utf-8"))
                vulns = payload.get("vulnerabilities", [])
                vulns_sorted = sorted(
                    vulns,
                    key=lambda v: str(v.get("dateAdded", "")),
                    reverse=True,
                )[: feed.max_items]
                added = 0
                for v in vulns_sorted:
                    cve_id = str(v.get("cveID", "")).strip()
                    vendor = str(v.get("vendorProject", "")).strip()
                    product = str(v.get("product", "")).strip()
                    name = str(v.get("vulnerabilityName", "")).strip()
                    desc = str(v.get("shortDescription", "")).strip()
                    action = str(v.get("requiredAction", "")).strip()
                    pub_date = str(v.get("dateAdded", ""))[:10] or datetime.now(tz=UTC).strftime("%Y-%m-%d")
                    if pub_date < cutoff_str:
                        continue
                    title = f"{vendor} {product}: {name} ({cve_id})".strip()
                    link = f"https://www.cisa.gov/known-exploited-vulnerabilities-catalog?search_api_fulltext={cve_id}"
                    summary = f"{desc} Recommended action: {action}".strip()[:600]
                    candidates.append(
                        FeedCandidate(
                            feed_id=feed.feed_id,
                            source_name=feed.source_name,
                            title=title,
                            url=link,
                            published_date=pub_date,
                            summary=summary,
                            topic_fingerprint=compute_topic_fingerprint(title),
                        )
                    )
                    added += 1
                print(f"  feed {feed.feed_id}: {added} items")
            else:
                parsed = feedparser.parse(raw)
                entries = list(parsed.entries or [])[: feed.max_items * 2]
                added = 0
                for entry in entries:
                    if added >= feed.max_items:
                        break
                    raw_link = str(entry.get("link") or "").strip()
                    title = _clean_html_text(entry.get("title") or "")
                    if not raw_link or not title:
                        continue
                    try:
                        clean_url = strip_tracking_params(raw_link)
                    except ValueError:
                        continue
                    pub_date = _parse_entry_date(entry)
                    if pub_date < cutoff_str:
                        continue
                    raw_sum = entry.get("summary") or entry.get("description") or ""
                    summary = _clean_html_text(raw_sum)[:600]
                    candidates.append(
                        FeedCandidate(
                            feed_id=feed.feed_id,
                            source_name=feed.source_name,
                            title=title,
                            url=clean_url,
                            published_date=pub_date,
                            summary=summary,
                            topic_fingerprint=compute_topic_fingerprint(title),
                        )
                    )
                    added += 1
                print(f"  feed {feed.feed_id}: {added} items")
        except Exception as exc:
            msg = f"feed {feed.feed_id} ({feed.source_name}) skipped: {type(exc).__name__}: {str(exc)[:180]}"
            warnings.append(msg)
            print(f"  WARN: {msg}", file=sys.stderr)

    return candidates, warnings


def load_seen_index(
    history_path: Path,
    drafts_dir: Path | None = None,
    published_dir: Path | None = None,
) -> dict[str, Any]:
    """Load canonical URLs, topic fingerprints, and title token sets from history, drafts & published."""
    seen_urls: set[str] = set()
    seen_fps: set[str] = set()
    seen_token_sets: list[set[str]] = []

    def _register(url: str | None, title: str | None, fp: str | None, tags: list[str] | None) -> None:
        if url:
            try:
                seen_urls.add(strip_tracking_params(str(url)))
            except ValueError:
                seen_urls.add(str(url).strip().lower())
        if fp:
            seen_fps.add(str(fp).strip().lower())
        if title:
            seen_fps.add(compute_topic_fingerprint(str(title)))
            seen_token_sets.append(_salient_tokens(str(title)))
        if tags:
            tag_set = _salient_tokens(" ".join(str(t) for t in tags))
            if len(tag_set) >= 3:
                seen_token_sets.append(tag_set)

    if history_path.is_file():
        data = json.loads(history_path.read_text(encoding="utf-8"))
        for ep in data.get("episodes", []):
            _register(
                ep.get("source_url"),
                ep.get("title"),
                ep.get("topic_fingerprint"),
                ep.get("entity_tags"),
            )

    for folder in (drafts_dir, published_dir):
        if folder and folder.is_dir():
            for jf in sorted(folder.glob("*.json")):
                try:
                    ep = json.loads(jf.read_text(encoding="utf-8"))
                except Exception:
                    continue
                _register(
                    ep.get("source_url"),
                    ep.get("title"),
                    ep.get("topic_fingerprint"),
                    ep.get("entity_tags"),
                )

    return {"urls": seen_urls, "fingerprints": seen_fps, "token_sets": seen_token_sets}


def deduplicate_candidates(
    candidates: list[FeedCandidate],
    seen_index: dict[str, Any],
) -> list[FeedCandidate]:
    """Remove duplicates against seen history and within the current batch."""
    seen_urls: set[str] = set(seen_index.get("urls", set()))
    seen_fps: set[str] = set(seen_index.get("fingerprints", set()))
    seen_token_sets: list[set[str]] = list(seen_index.get("token_sets", []))

    unique: list[FeedCandidate] = []
    # Prefer newest items first
    ordered = sorted(candidates, key=lambda c: c.published_date, reverse=True)
    for item in ordered:
        if item.url in seen_urls or item.topic_fingerprint in seen_fps:
            continue
        toks = _salient_tokens(item.title)
        if any(jaccard_similarity(toks, prev) >= JACCARD_DUP_THRESHOLD for prev in seen_token_sets):
            continue
        unique.append(item)
        seen_urls.add(item.url)
        seen_fps.add(item.topic_fingerprint)
        if toks:
            seen_token_sets.append(toks)
    return unique


def extract_article_text(url: str, fallback_summary: str) -> str:
    """Fetch and extract clean plain text from an allow-listed primary source URL."""
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_SOURCE_HOSTS:
        return fallback_summary
    if "known-exploited-vulnerabilities-catalog" in parsed.path:
        return fallback_summary
    try:
        import trafilatura

        raw_html = _http_get_capped(url, accept="text/html,application/xhtml+xml,*/*", timeout_sec=15.0)
        decoded = raw_html.decode("utf-8", errors="replace")
        extracted = trafilatura.extract(decoded, include_comments=False, include_tables=False)
        if extracted and len(extracted.strip()) >= 180:
            return extracted.strip()[:MAX_ARTICLE_CHARS]
    except Exception as exc:
        print(f"  WARN: article extraction fallback for {parsed.hostname}: {type(exc).__name__}", file=sys.stderr)
    return fallback_summary


def _parse_json_object(raw_text: str) -> dict[str, Any]:
    cleaned = str(raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object from Gemini scorer, got {type(parsed).__name__}")
    return parsed


def _is_retryable_model_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(
        needle in text
        for needle in ("404", "not found", "503", "unavailable", "504", "deadline", "429", "resource_exhausted", "overloaded")
    )


def score_candidates_with_gemini(
    candidates: list[FeedCandidate],
    *,
    primary_model: str = DEFAULT_SCORING_MODEL,
    topic_hint: str = "",
    api_key: str | None = None,
) -> tuple[list[FeedCandidate], str]:
    """Rank candidates 1–100 using ``gemini-3.5-flash-lite`` (no silent mock fallback)."""
    from src.gemini_keys import get_gemini_api_keys, is_quota_exhausted_error, redact_secrets

    keys = get_gemini_api_keys(api_key)
    if not keys:
        raise RuntimeError("GEMINI_API_KEY, GEMINI_API_KEY1, or GEMINI_API_KEY2 environment variable is required to score feed candidates.")

    from google import genai
    from google.genai import types

    shortlist = candidates[:MAX_CANDIDATES_FOR_SCORING]
    compact_items = [
        {
            "idx": i,
            "source": c.source_name,
            "date": c.published_date,
            "title": c.title,
            "summary": c.summary[:280],
        }
        for i, c in enumerate(shortlist)
    ]

    hint_line = (
        f"\nOptional editor preference hint (boost matching consumer stories if available): {topic_hint.strip()}\n"
        if topic_hint.strip()
        else ""
    )
    prompt = (
        "You are the lead story producer for TrapBlock, a viral 45-second blocky 3D YouTube Shorts "
        "channel exposing real-world consumer scams, phishing traps, AI voice-cloning cons, fake job "
        "texts, delivery/toll scams, QR/Wi-Fi traps, ATM skimmers, crypto drainers, and consumer hacks.\n"
        "Score EVERY candidate below on a 1–100 scale:\n"
        "1. consumer_relatability (everyday people: phones, banks, WhatsApp, Amazon/delivery, AI voice, Wi-Fi, crypto/jobs, Apple/Google/Microsoft accounts).\n"
        "2. concrete_stakes (dollar amounts, drained accounts, stolen identity, active victims).\n"
        "3. visual_drama (strong 3D visual storytelling potential with phones, bank vaults, spoofed calls, cables, hackers).\n"
        "4. is_enterprise_only_cve: set TRUE for dry enterprise/server/firewall/router/Linux-kernel CVE patches that do NOT directly affect everyday consumers.\n"
        "5. virality_score (1–100 overall; cap enterprise-only CVEs <= 25).\n"
        "6. reason (<= 140 chars), suggested_hook_angle (<= 110 chars, curiosity hook starting mid-action), entity_tags (3–6 lowercase snake_case tags).\n"
        f"{hint_line}\n"
        "Return STRICT JSON ONLY matching:\n"
        '{"scores":[{"idx":0,"virality_score":85,"consumer_relatability":90,"concrete_stakes":80,'
        '"visual_drama":85,"is_enterprise_only_cve":false,"reason":"...","suggested_hook_angle":"...",'
        '"entity_tags":["tag_one","tag_two","tag_three"]}]}\n\n'
        f"Candidates:\n{json.dumps(compact_items, ensure_ascii=True)}"
    )

    models_to_try: list[str] = []
    for m in (primary_model, *SCORING_FAILOVER_MODELS):
        if m and m not in models_to_try:
            models_to_try.append(m)

    last_err: Exception | None = None
    parsed: dict[str, Any] | None = None
    used_model = primary_model

    for model_name in models_to_try:
        all_quota_exhausted = True
        for key_idx, key in enumerate(keys, start=1):
            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=45_000))
            for attempt in range(2):
                try:
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(
                            temperature=0.2,
                            response_mime_type="application/json",
                        ),
                    )
                    parsed = _parse_json_object(resp.text or "")
                    if not isinstance(parsed.get("scores"), list):
                        raise ValueError("Gemini scorer response missing 'scores' list.")
                    used_model = model_name
                    break
                except Exception as exc:
                    last_err = exc
                    msg = redact_secrets(f"{type(exc).__name__}: {str(exc)[:220]}", keys)
                    print(
                        f"  WARN: scorer model={model_name} key#{key_idx} attempt={attempt + 1} failed: {msg}",
                        file=sys.stderr,
                    )
                    if is_quota_exhausted_error(exc):
                        break
                    all_quota_exhausted = False
                    if _is_retryable_model_error(exc) and attempt == 0 and "404" not in str(exc):
                        time.sleep(2.5)
                        continue
                    break
            if parsed is not None:
                break
        if parsed is not None:
            break
        if model_name == "gemini-3.8-flash" and all_quota_exhausted:
            raise RuntimeError(
                f"gemini-3.8-flash hit 429 RESOURCE_EXHAUSTED across all {len(keys)} API key(s); stopping to preserve quality."
            )

    if parsed is None:
        raise RuntimeError(
            f"All Gemini scorer models failed ({models_to_try}) across {len(keys)} key(s). Last error: {last_err}"
        )

    score_map = {int(s["idx"]): s for s in parsed["scores"] if isinstance(s, dict) and "idx" in s}
    for i, item in enumerate(shortlist):
        sc = score_map.get(i)
        if not sc:
            continue
        item.virality_score = max(0, min(100, int(sc.get("virality_score", 0))))
        item.consumer_relatability = max(0, min(100, int(sc.get("consumer_relatability", 0))))
        item.concrete_stakes = max(0, min(100, int(sc.get("concrete_stakes", 0))))
        item.visual_drama = max(0, min(100, int(sc.get("visual_drama", 0))))
        item.is_enterprise_only_cve = bool(sc.get("is_enterprise_only_cve", False))
        item.reason = str(sc.get("reason", ""))[:200]
        item.suggested_hook_angle = str(sc.get("suggested_hook_angle", ""))[:180]
        raw_tags = sc.get("entity_tags") or []
        item.entity_tags = [
            re.sub(r"[^a-z0-9_]+", "_", str(t).lower()).strip("_")
            for t in raw_tags[:8]
            if str(t).strip()
        ]

    ranked = select_ranked_candidates(shortlist)
    return ranked, used_model


def select_ranked_candidates(candidates: list[FeedCandidate]) -> list[FeedCandidate]:
    """Filter out enterprise-only CVEs and sort consumer stories by virality descending."""
    consumer = [c for c in candidates if not c.is_enterprise_only_cve]
    return sorted(
        consumer,
        key=lambda c: (c.virality_score, c.consumer_relatability, c.visual_drama, c.published_date),
        reverse=True,
    )


def run_ingestion(
    *,
    out_path: Path,
    candidates_out: Path | None = None,
    history_path: Path = Path("data/published_history.json"),
    drafts_dir: Path = Path("drafts"),
    published_dir: Path = Path("published"),
    brand_path: Path = Path("config/brand.json"),
    topic_hint: str = "",
    min_score: int = 40,
    github_output: bool = False,
) -> dict[str, Any] | None:
    """Fetch verified feeds, deduplicate, rank with Gemini, enrich top pick, and write JSON."""
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    scoring_model = str(brand.get("llm", {}).get("scoring_model", DEFAULT_SCORING_MODEL))

    raw_items, warnings = fetch_verified_feeds()
    if not raw_items:
        raise RuntimeError(f"Zero items retrieved from all verified primary feeds. Warnings: {warnings}")

    seen = load_seen_index(history_path, drafts_dir=drafts_dir, published_dir=published_dir)
    fresh = deduplicate_candidates(raw_items, seen)
    print(f"Fetched {len(raw_items)} raw items -> {len(fresh)} deduplicated fresh candidates.")

    if not fresh:
        print("OK: No new un-covered stories found across verified feeds.")
        if github_output and os.environ.get("GITHUB_OUTPUT"):
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
                fh.write("found_story=false\n")
        return None

    ranked, used_model = score_candidates_with_gemini(
        fresh,
        primary_model=scoring_model,
        topic_hint=topic_hint,
    )

    if candidates_out:
        candidates_out.parent.mkdir(parents=True, exist_ok=True)
        candidates_out.write_text(
            json.dumps(
                {
                    "scored_at": datetime.now(tz=UTC).isoformat(),
                    "scoring_model_used": used_model,
                    "raw_count": len(raw_items),
                    "fresh_count": len(fresh),
                    "consumer_ranked_count": len(ranked),
                    "warnings": warnings,
                    "candidates": [asdict(c) for c in ranked],
                },
                indent=2,
            )
            + "\n",
            encoding="utf-8",
        )

    eligible = [c for c in ranked if c.virality_score >= min_score]
    if not eligible:
        print(f"OK: No fresh consumer scam/hack scored >= {min_score} (top={ranked[0].virality_score if ranked else 0}).")
        if github_output and os.environ.get("GITHUB_OUTPUT"):
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
                fh.write("found_story=false\n")
        return None

    winner = eligible[0]
    winner.article_text = extract_article_text(winner.url, winner.summary)
    winner.topic_fingerprint = compute_topic_fingerprint(winner.title, winner.entity_tags)

    result_payload: dict[str, Any] = {
        "schema_version": "1.0.0",
        "selected_at": datetime.now(tz=UTC).isoformat(),
        "scoring_model_used": used_model,
        "story": asdict(winner),
        "runner_ups": [
            {"title": c.title, "source_name": c.source_name, "virality_score": c.virality_score, "url": c.url}
            for c in eligible[1:4]
        ],
    }
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(result_payload, indent=2) + "\n", encoding="utf-8")

    print(
        f"OK: Selected #1 story (score={winner.virality_score}/100, model={used_model}, "
        f"source={winner.source_name}, article_chars={len(winner.article_text)}): {winner.title}"
    )
    if github_output and os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
            fh.write("found_story=true\n")
            fh.write(f"selected_story_path={out_path}\n")
    return result_payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Ingest verified primary security feeds and pick #1 viral story.")
    parser.add_argument("--out", type=Path, required=True, help="Output path for selected_story.json.")
    parser.add_argument("--candidates-out", type=Path, default=None, help="Optional scored candidates JSON log.")
    parser.add_argument("--history", type=Path, default=Path("data/published_history.json"))
    parser.add_argument("--drafts-dir", type=Path, default=Path("drafts"))
    parser.add_argument("--published-dir", type=Path, default=Path("published"))
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    parser.add_argument("--topic-hint", type=str, default="")
    parser.add_argument("--min-score", type=int, default=40)
    parser.add_argument("--github-output", action="store_true")
    args = parser.parse_args(argv)

    run_ingestion(
        out_path=args.out,
        candidates_out=args.candidates_out,
        history_path=args.history,
        drafts_dir=args.drafts_dir,
        published_dir=args.published_dir,
        brand_path=args.brand,
        topic_hint=args.topic_hint,
        min_score=args.min_score,
        github_output=args.github_output,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
