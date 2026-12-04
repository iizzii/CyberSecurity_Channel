"""Instagram Graph API Reels publisher with zero-cost temporary GitHub Release staging.

Instagram's Graph API requires a publicly reachable HTTPS ``video_url`` during container
ingestion. This module supports either:
  1. An explicit ``--video-url https://...`` (e.g., Cloudflare R2 or static CDN), OR
  2. Automatic temporary GitHub Release asset hosting (``--github-repo owner/repo`` using
     ``GITHUB_TOKEN``), which uploads the MP4, polls the IG container until ``FINISHED``,
     publishes the Reel, and **always deletes both the temporary release and git tag in a
     ``finally:`` block** so the repository stays spotless.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from src.director.schema import EPISODE_ID_PATTERN, find_banned_terms
from src.publish.youtube_upload import redact_secrets

GRAPH_API_BASE = "https://graph.facebook.com/v21.0"
GITHUB_API_BASE = "https://api.github.com"
MAX_IG_CAPTION_LEN = 2200
REPO_SLUG_RE = re.compile(r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$")
IG_ID_RE = re.compile(r"^\d{5,32}$")
HASHTAG_CLEAN_RE = re.compile(r"[^a-z0-9]+")


MAX_IG_HASHTAGS = 5
DEFAULT_REEL_THUMB_OFFSET_MS = 1200


def build_instagram_caption(episode: dict[str, Any]) -> str:
    """Format a high-retention, SEO-structured, URL-free Instagram Reels caption (<= 2200 chars)."""
    title = str(episode.get("title") or "").strip()
    description = str(episode.get("description") or "").strip()
    pinned = str(episode.get("pinned_comment") or "").strip()

    for label, text in (("title", title), ("description", description)):
        hits = find_banned_terms(text, check_shorts_tag=True)
        if hits:
            raise ValueError(f"Instagram {label} contains banned terms: {hits}")

    hashtags: list[str] = []
    for raw_tag in episode.get("tags") or []:
        slug = HASHTAG_CLEAN_RE.sub("", str(raw_tag).lower())
        if not slug or "shorts" in slug or len(slug) > 28:
            continue
        ht = f"#{slug}"
        if ht not in hashtags:
            hashtags.append(ht)
        if len(hashtags) >= MAX_IG_HASHTAGS - 1:
            break
    for fallback_ht in ("#trapblock", "#cybersecurity", "#onlinesafety"):
        if len(hashtags) >= MAX_IG_HASHTAGS:
            break
        if fallback_ht not in hashtags:
            hashtags.append(fallback_ht)

    share_cta = (
        "📩 Send this to a friend so they don't fall for it.\n"
        "🔖 Save this to spot the red flag fast.\n"
        "➕ Follow @trapblockhq for 1 real scam decoded every day."
    )

    parts = [f"🚨 {title}"] if title else []
    if pinned and not find_banned_terms(pinned, check_shorts_tag=True):
        parts.append(f"💬 {pinned}")
    if description:
        parts.append(description)
    parts.append(share_cta)
    if hashtags:
        parts.append(" ".join(hashtags[:MAX_IG_HASHTAGS]))

    caption = "\n\n".join(p for p in parts if p)
    return caption[:MAX_IG_CAPTION_LEN].rstrip()


def _create_temp_github_release(
    repo_slug: str,
    tag_name: str,
    video_path: Path,
    github_token: str,
) -> tuple[int, str]:
    """Create a temporary public GitHub Release with ``video_path`` attached."""
    if not REPO_SLUG_RE.match(repo_slug):
        raise ValueError(f"Invalid GitHub repository slug: {repo_slug!r}")
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    rel_resp = requests.post(
        f"{GITHUB_API_BASE}/repos/{repo_slug}/releases",
        headers=headers,
        json={
            "tag_name": tag_name,
            "name": f"Temporary IG staging {tag_name}",
            "body": "Ephemeral asset created strictly for Instagram Reels ingestion. Auto-deleted immediately.",
            "draft": False,
            "prerelease": True,
        },
        timeout=30.0,
    )
    if rel_resp.status_code not in (200, 201):
        detail = redact_secrets(rel_resp.text[:300], github_token)
        raise RuntimeError(f"Failed to create temp GitHub Release (HTTP {rel_resp.status_code}): {detail}")

    rel_data = rel_resp.json()
    release_id = int(rel_data["id"])
    upload_tmpl = str(rel_data.get("upload_url") or "")
    upload_base = upload_tmpl.split("{", 1)[0]
    parsed = urlparse(upload_base)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != "uploads.github.com":
        raise ValueError(f"Unexpected GitHub upload host: {parsed.hostname!r}")

    safe_asset_name = os.path.basename(video_path.name)
    upload_headers = {
        **headers,
        "Content-Type": "video/mp4",
    }
    with video_path.open("rb") as fh:
        up_resp = requests.post(
            upload_base,
            params={"name": safe_asset_name},
            headers=upload_headers,
            data=fh,
            timeout=180.0,
        )
    if up_resp.status_code not in (200, 201):
        detail = redact_secrets(up_resp.text[:300], github_token)
        raise RuntimeError(f"Failed to upload temp release asset (HTTP {up_resp.status_code}): {detail}")

    download_url = str(up_resp.json().get("browser_download_url") or "").strip()
    if not download_url.startswith("https://github.com/"):
        raise RuntimeError(f"Unexpected GitHub Release download URL: {download_url!r}")
    return release_id, download_url


def _delete_temp_github_release(
    repo_slug: str,
    release_id: int | None,
    tag_name: str,
    github_token: str,
) -> None:
    """Best-effort deletion of the temporary GitHub Release and its git tag."""
    headers = {
        "Authorization": f"Bearer {github_token}",
        "Accept": "application/vnd.github+json",
        "X-GitHub-Api-Version": "2022-11-28",
    }
    if release_id is not None:
        with contextlib.suppress(Exception):
            requests.delete(
                f"{GITHUB_API_BASE}/repos/{repo_slug}/releases/{release_id}",
                headers=headers,
                timeout=20.0,
            )
    with contextlib.suppress(Exception):
        requests.delete(
            f"{GITHUB_API_BASE}/repos/{repo_slug}/git/refs/tags/{tag_name}",
            headers=headers,
            timeout=20.0,
        )


def _create_ig_reel_container(
    ig_user_id: str,
    access_token: str,
    video_url: str,
    caption: str,
    *,
    share_to_feed: bool = True,
    thumb_offset_ms: int = DEFAULT_REEL_THUMB_OFFSET_MS,
) -> str:
    if not IG_ID_RE.match(ig_user_id):
        raise ValueError("INSTAGRAM_BUSINESS_ACCOUNT_ID must be a numeric account ID.")
    payload: dict[str, str] = {
        "media_type": "REELS",
        "video_url": video_url,
        "caption": caption,
        "share_to_feed": "true" if share_to_feed else "false",
    }
    if thumb_offset_ms > 0:
        payload["thumb_offset"] = str(int(thumb_offset_ms))
    resp = requests.post(
        f"{GRAPH_API_BASE}/{ig_user_id}/media",
        headers={"Authorization": f"Bearer {access_token}"},
        data=payload,
        timeout=45.0,
    )
    if resp.status_code >= 400:
        detail = redact_secrets(resp.text[:350], access_token)
        raise RuntimeError(f"Instagram container creation failed (HTTP {resp.status_code}): {detail}")
    container_id = str(resp.json().get("id") or "").strip()
    if not container_id:
        raise RuntimeError("Instagram container response missing 'id'.")
    return container_id


def _poll_ig_container(
    container_id: str,
    access_token: str,
    *,
    max_wait_sec: float = 300.0,
    poll_interval_sec: float = 8.0,
) -> str:
    deadline = time.monotonic() + max_wait_sec
    last_status = "UNKNOWN"
    while time.monotonic() < deadline:
        resp = requests.get(
            f"{GRAPH_API_BASE}/{container_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"fields": "status_code,status"},
            timeout=30.0,
        )
        if resp.status_code >= 400:
            detail = redact_secrets(resp.text[:300], access_token)
            raise RuntimeError(f"Instagram status poll failed (HTTP {resp.status_code}): {detail}")
        body = resp.json()
        last_status = str(body.get("status_code") or "UNKNOWN").upper()
        if last_status == "FINISHED":
            return last_status
        if last_status in ("ERROR", "EXPIRED"):
            raise RuntimeError(
                f"Instagram Reel ingestion failed with status={last_status}: {body.get('status', '')}"
            )
        time.sleep(poll_interval_sec)
    raise TimeoutError(f"Timed out waiting for Instagram container {container_id} (last status={last_status}).")


def _publish_ig_container(ig_user_id: str, container_id: str, access_token: str) -> str:
    resp = requests.post(
        f"{GRAPH_API_BASE}/{ig_user_id}/media_publish",
        headers={"Authorization": f"Bearer {access_token}"},
        data={"creation_id": container_id},
        timeout=45.0,
    )
    if resp.status_code >= 400:
        detail = redact_secrets(resp.text[:350], access_token)
        raise RuntimeError(f"Instagram media_publish failed (HTTP {resp.status_code}): {detail}")
    media_id = str(resp.json().get("id") or "").strip()
    if not media_id:
        raise RuntimeError("Instagram media_publish response missing 'id'.")
    return media_id


def _fetch_ig_permalink(media_id: str, access_token: str) -> str | None:
    """Best-effort lookup of the published Reel permalink URL (never fails publish)."""
    with contextlib.suppress(Exception):
        resp = requests.get(
            f"{GRAPH_API_BASE}/{media_id}",
            headers={"Authorization": f"Bearer {access_token}"},
            params={"fields": "permalink"},
            timeout=20.0,
        )
        if resp.status_code == 200:
            link = str(resp.json().get("permalink") or "").strip()
            if link.startswith("https://"):
                return link
    return None


def publish_reel_with_staging(
    *,
    video_path: Path,
    episode: dict[str, Any],
    ig_user_id: str,
    access_token: str,
    video_url: str | None = None,
    github_repo: str | None = None,
    github_token: str | None = None,
    share_to_feed: bool = True,
    thumb_offset_ms: int = DEFAULT_REEL_THUMB_OFFSET_MS,
) -> dict[str, Any]:
    """Publish a Reel to Instagram, guaranteeing cleanup of any temporary GitHub Release."""
    caption = build_instagram_caption(episode)
    release_id: int | None = None
    tag_name = ""

    try:
        if video_url:
            parsed = urlparse(video_url)
            if parsed.scheme != "https":
                raise ValueError(f"Instagram video_url must use HTTPS, got {video_url!r}")
            hosted_url = video_url
        else:
            if not (github_repo and github_token):
                raise RuntimeError(
                    "Provide either --video-url or both --github-repo and GITHUB_TOKEN for temporary Release staging."
                )
            raw_ep = str(episode.get("episode_id") or "reel")
            safe_ep = raw_ep if EPISODE_ID_PATTERN.match(raw_ep) else "reel"
            stamp = datetime.now(tz=UTC).strftime("%Y%m%d%H%M%S")
            tag_name = f"tmp-ig-{safe_ep[:36]}-{stamp}"
            release_id, hosted_url = _create_temp_github_release(
                github_repo, tag_name, video_path, github_token
            )

        container_id = _create_ig_reel_container(
            ig_user_id,
            access_token,
            hosted_url,
            caption,
            share_to_feed=share_to_feed,
            thumb_offset_ms=thumb_offset_ms,
        )
        _poll_ig_container(container_id, access_token)
        media_id = _publish_ig_container(ig_user_id, container_id, access_token)
        permalink = _fetch_ig_permalink(media_id, access_token)
        return {
            "media_id": media_id,
            "permalink": permalink,
            "container_id": container_id,
            "staged_via_github_release": bool(tag_name),
            "caption_len": len(caption),
            "thumb_offset_ms": int(thumb_offset_ms),
        }
    finally:
        if tag_name and github_repo and github_token:
            _delete_temp_github_release(github_repo, release_id, tag_name, github_token)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Publish TrapBlock Reel via Instagram Graph API.")
    parser.add_argument("--video", type=Path, required=True, help="Path to QA-verified 9:16 MP4.")
    parser.add_argument("--metadata-json", type=Path, required=True, help="Episode JSON path.")
    parser.add_argument("--video-url", type=str, default="", help="Optional pre-hosted HTTPS MP4 URL.")
    parser.add_argument("--github-repo", type=str, default=os.environ.get("GITHUB_REPOSITORY", ""))
    parser.add_argument("--result-out", type=Path, default=None)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    episode = json.loads(args.metadata_json.read_text(encoding="utf-8"))
    caption = build_instagram_caption(episode)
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
        print(f"OK (dry-run): Validated Instagram Reel caption ({len(caption)} chars).")
        return 0

    ig_user_id = os.environ.get("INSTAGRAM_BUSINESS_ACCOUNT_ID", "").strip()
    access_token = os.environ.get("INSTAGRAM_ACCESS_TOKEN", "").strip()
    github_token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not (ig_user_id and access_token):
        raise RuntimeError(
            "Missing Instagram secrets: set INSTAGRAM_BUSINESS_ACCOUNT_ID and INSTAGRAM_ACCESS_TOKEN."
        )

    result = publish_reel_with_staging(
        video_path=args.video,
        episode=episode,
        ig_user_id=ig_user_id,
        access_token=access_token,
        video_url=args.video_url.strip() or None,
        github_repo=args.github_repo.strip() or None,
        github_token=github_token or None,
    )
    if args.result_out:
        args.result_out.parent.mkdir(parents=True, exist_ok=True)
        args.result_out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    print(f"OK: Published Instagram Reel media_id={result['media_id']}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
