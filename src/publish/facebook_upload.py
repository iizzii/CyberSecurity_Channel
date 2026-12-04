"""Facebook Page Reels publisher using Meta Graph API v21.0 (direct binary rupload).

Publishes strictly to the configured standalone Facebook Page (NEVER a personal profile)
using the 3-phase official Video Reels API:
  1. Exchange the never-expiring Business Portfolio System User token for a Page access token
     (``GET /v21.0/{page_id}?fields=access_token,name``).
  2. ``POST /v21.0/{page_id}/video_reels`` with ``upload_phase=start`` to obtain
     ``video_id`` and an allowlisted ``https://rupload.facebook.com/...`` URL.
  3. ``POST {upload_url}`` streaming the raw MP4 bytes with ``Authorization: OAuth <page_token>``,
     ``offset: 0``, and ``file_size: <bytes>`` (zero external file hosting needed).
  4. ``POST /v21.0/{page_id}/video_reels`` with ``upload_phase=finish``,
     ``video_state=PUBLISHED``, ``title``, and SEO-optimized ``description``.

Required Meta System User permission: ``pages_manage_posts`` (plus ``pages_show_list`` /
``pages_read_engagement``). Automatically reuses ``INSTAGRAM_ACCESS_TOKEN`` if
``FACEBOOK_ACCESS_TOKEN`` is not explicitly set.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from src.director.schema import find_banned_terms
from src.publish.youtube_upload import redact_secrets

GRAPH_API_BASE = "https://graph.facebook.com/v21.0"
PAGE_ID_RE = re.compile(r"^\d{5,32}$")
HASHTAG_CLEAN_RE = re.compile(r"[^a-z0-9]+")
MAX_FB_CAPTION_LEN = 2200
MAX_FB_HASHTAGS = 5


def _assert_rupload_https(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (
        host == "rupload.facebook.com" or host.endswith(".facebook.com")
    ):
        raise ValueError(f"Refusing non-Facebook or insecure upload URL host: {host!r}")


def build_facebook_caption(episode: dict[str, Any]) -> str:
    """Format an SEO-optimized, URL-free Facebook Reels description (<= 2200 chars)."""
    title = str(episode.get("title") or "").strip()
    description = str(episode.get("description") or "").strip()
    pinned = str(episode.get("pinned_comment") or "").strip()

    for label, text in (("title", title), ("description", description)):
        hits = find_banned_terms(text, check_shorts_tag=True)
        if hits:
            raise ValueError(f"Facebook {label} contains banned terms: {hits}")

    hashtags: list[str] = []
    for raw_tag in episode.get("tags") or []:
        slug = HASHTAG_CLEAN_RE.sub("", str(raw_tag).lower())
        if not slug or "shorts" in slug or len(slug) > 28:
            continue
        ht = f"#{slug}"
        if ht not in hashtags:
            hashtags.append(ht)
        if len(hashtags) >= MAX_FB_HASHTAGS - 1:
            break
    for fallback_ht in ("#trapblock", "#cybersecurity", "#onlinesafety"):
        if len(hashtags) >= MAX_FB_HASHTAGS:
            break
        if fallback_ht not in hashtags:
            hashtags.append(fallback_ht)

    cta = (
        "Share this with a friend or family member so they don't fall for it.\n"
        "Follow Trap Block HQ for 1 real scam or hack decoded in 45 seconds every day."
    )

    parts = [f"🚨 {title}"] if title else []
    if pinned and not find_banned_terms(pinned, check_shorts_tag=True):
        parts.append(f"💬 {pinned}")
    if description:
        parts.append(description)
    parts.append(cta)
    if hashtags:
        parts.append(" ".join(hashtags[:MAX_FB_HASHTAGS]))

    caption = "\n\n".join(p for p in parts if p)
    return caption[:MAX_FB_CAPTION_LEN].rstrip()


def resolve_page_access_token(
    page_id: str,
    system_or_user_token: str,
    *,
    timeout_sec: float = 30.0,
) -> tuple[str, str]:
    """Exchange a System User / User token for a Page-scoped access token + Page name."""
    if not PAGE_ID_RE.match(page_id):
        raise ValueError("FACEBOOK_PAGE_ID must be a numeric Facebook Page ID.")
    resp = requests.get(
        f"{GRAPH_API_BASE}/{page_id}",
        headers={"Authorization": f"Bearer {system_or_user_token}"},
        params={"fields": "id,name,access_token"},
        timeout=timeout_sec,
    )
    if resp.status_code >= 400:
        detail = redact_secrets(resp.text[:350], system_or_user_token)
        raise RuntimeError(f"Facebook Page lookup failed (HTTP {resp.status_code}): {detail}")
    body = resp.json()
    page_name = str(body.get("name") or page_id).strip()
    page_token = str(body.get("access_token") or "").strip()
    if not page_token:
        raise RuntimeError(
            "Meta Graph API did not return a Page access_token for this Page. "
            "Ensure the System User has Full Control on the Page and the token includes "
            "'pages_show_list', 'pages_read_engagement', and 'pages_manage_posts'."
        )
    return page_token, page_name


def _start_reel_upload(page_id: str, page_token: str) -> tuple[str, str]:
    resp = requests.post(
        f"{GRAPH_API_BASE}/{page_id}/video_reels",
        headers={"Authorization": f"Bearer {page_token}"},
        json={"upload_phase": "start"},
        timeout=30.0,
    )
    if resp.status_code >= 400:
        detail = redact_secrets(resp.text[:350], page_token)
        raise RuntimeError(f"Facebook Reel start phase failed (HTTP {resp.status_code}): {detail}")
    body = resp.json()
    video_id = str(body.get("video_id") or "").strip()
    upload_url = str(body.get("upload_url") or "").strip()
    if not (video_id and upload_url):
        raise RuntimeError("Facebook Reel start response missing 'video_id' or 'upload_url'.")
    _assert_rupload_https(upload_url)
    return video_id, upload_url


def _upload_reel_binary(upload_url: str, video_path: Path, page_token: str) -> None:
    _assert_rupload_https(upload_url)
    file_size = video_path.stat().st_size
    if file_size <= 0:
        raise ValueError(f"Video file is empty: {video_path}")
    headers = {
        "Authorization": f"OAuth {page_token}",
        "offset": "0",
        "file_size": str(file_size),
        "Content-Type": "application/octet-stream",
    }
    with video_path.open("rb") as fh:
        resp = requests.post(upload_url, headers=headers, data=fh, timeout=240.0)
    if resp.status_code >= 400:
        detail = redact_secrets(resp.text[:350], page_token)
        raise RuntimeError(f"Facebook Reel binary upload failed (HTTP {resp.status_code}): {detail}")
    body = resp.json() if resp.text.strip().startswith("{") else {}
    if body and body.get("success") is False:
        detail = redact_secrets(json.dumps(body)[:300], page_token)
        raise RuntimeError(f"Facebook Reel binary upload rejected: {detail}")


def _finish_reel_upload(
    page_id: str,
    video_id: str,
    title: str,
    description: str,
    page_token: str,
) -> dict[str, Any]:
    resp = requests.post(
        f"{GRAPH_API_BASE}/{page_id}/video_reels",
        headers={"Authorization": f"Bearer {page_token}"},
        data={
            "upload_phase": "finish",
            "video_id": video_id,
            "video_state": "PUBLISHED",
            "title": title[:255],
            "description": description,
        },
        timeout=60.0,
    )
    if resp.status_code >= 400:
        detail = redact_secrets(resp.text[:350], page_token)
        raise RuntimeError(f"Facebook Reel finish/publish failed (HTTP {resp.status_code}): {detail}")
    body = resp.json()
    if body.get("success") is False:
        detail = redact_secrets(json.dumps(body)[:300], page_token)
        raise RuntimeError(f"Facebook Reel finish returned success=false: {detail}")
    return body


def _fetch_reel_permalink(video_id: str, page_token: str) -> str:
    fallback = f"https://www.facebook.com/reel/{video_id}/"
    with contextlib.suppress(Exception):
        resp = requests.get(
            f"{GRAPH_API_BASE}/{video_id}",
            headers={"Authorization": f"Bearer {page_token}"},
            params={"fields": "permalink_url"},
            timeout=20.0,
        )
        if resp.status_code == 200:
            raw = str(resp.json().get("permalink_url") or "").strip()
            if raw.startswith("https://"):
                return raw
            if raw.startswith("/"):
                return f"https://www.facebook.com{raw}"
    return fallback


def publish_facebook_reel(
    *,
    video_path: Path,
    episode: dict[str, Any],
    page_id: str,
    access_token: str,
) -> dict[str, Any]:
    """Publish a vertical MP4 Reel directly to a standalone Facebook Page."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    title = str(episode.get("title") or "").strip()
    caption = build_facebook_caption(episode)
    page_token, page_name = resolve_page_access_token(page_id, access_token)
    video_id, upload_url = _start_reel_upload(page_id, page_token)
    _upload_reel_binary(upload_url, video_path, page_token)
    _finish_reel_upload(page_id, video_id, title, caption, page_token)
    permalink = _fetch_reel_permalink(video_id, page_token)
    return {
        "video_id": video_id,
        "page_id": page_id,
        "page_name": page_name,
        "permalink": permalink,
        "caption_len": len(caption),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish TrapBlock Reel to a standalone Facebook Page.")
    parser.add_argument("--video", type=Path, required=True, help="Path to QA-verified 9:16 MP4.")
    parser.add_argument("--metadata-json", type=Path, required=True, help="Episode JSON path.")
    parser.add_argument("--result-out", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    episode = json.loads(args.metadata_json.read_text(encoding="utf-8"))
    caption = build_facebook_caption(episode)
    if not args.video.is_file():
        raise FileNotFoundError(f"Video file not found: {args.video}")

    if args.dry_run:
        result = {
            "dry_run": True,
            "video": str(args.video),
            "video_bytes": args.video.stat().st_size,
            "caption_len": len(caption),
            "caption_preview": caption[:200],
        }
        if args.result_out:
            args.result_out.parent.mkdir(parents=True, exist_ok=True)
            args.result_out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"OK (dry-run): Validated Facebook Reel caption ({len(caption)} chars).")
        return 0

    page_id = os.environ.get("FACEBOOK_PAGE_ID", "").strip()
    access_token = (
        os.environ.get("FACEBOOK_ACCESS_TOKEN", "").strip()
        or os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    )
    if not (page_id and access_token):
        raise RuntimeError(
            "Missing Facebook secrets: set FACEBOOK_PAGE_ID and FACEBOOK_ACCESS_TOKEN "
            "(or reuse INSTAGRAM_ACCESS_TOKEN generated with 'pages_manage_posts')."
        )

    result = publish_facebook_reel(
        video_path=args.video,
        episode=episode,
        page_id=page_id,
        access_token=access_token,
    )
    if args.result_out:
        args.result_out.parent.mkdir(parents=True, exist_ok=True)
        args.result_out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    print(
        f"OK: Published Facebook Page Reel page={result['page_name']!r} "
        f"video_id={result['video_id']} -> {result['permalink']}"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
