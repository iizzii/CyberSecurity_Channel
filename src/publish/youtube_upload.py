"""YouTube Data API v3 OAuth2 resumable video uploader for TrapBlock Shorts & compilations.

Uses ``requests`` directly (zero extra runtime dependencies) with strict policy enforcement:
  - Validates title length, banned strings (no URLs, no ``#Shorts``, no ``News246``/``News247``),
    and plain-text ``Sources:`` credit line before initiating any network upload.
  - Enforces HTTPS allowlisted Google API endpoints (``oauth2.googleapis.com``, ``*.googleapis.com``).
  - Redacts all OAuth secrets / access tokens from error messages and stdout/stderr logs.
  - Supports ``--dry-run`` to validate payload & media path without network calls.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import requests

from src.director.schema import find_banned_terms

OAUTH_TOKEN_URL = "https://oauth2.googleapis.com/token"
YOUTUBE_UPLOAD_URL = "https://www.googleapis.com/upload/youtube/v3/videos"
YOUTUBE_THUMBNAIL_URL = "https://www.googleapis.com/upload/youtube/v3/thumbnails/set"
YOUTUBE_COMMENTS_URL = "https://www.googleapis.com/youtube/v3/commentThreads"
YOUTUBE_CAPTIONS_URL = "https://www.googleapis.com/upload/youtube/v3/captions"
ALLOWED_PRIVACY = frozenset({"public", "unlisted", "private"})
DEFAULT_CATEGORY_ID = "28"  # Science & Technology
CHUNK_SIZE_BYTES = 8 * 1024 * 1024  # 8 MiB (must be multiple of 256 KiB per YouTube API spec)
MAX_THUMBNAIL_BYTES = 2 * 1024 * 1024  # 2 MiB YouTube API hard limit
HASHTAG_SLUG_RE = re.compile(r"[^a-z0-9]+")
EVERGREEN_YOUTUBE_TAGS: tuple[str, ...] = (
    "TrapBlock",
    "cybersecurity",
    "scam alert",
    "online safety",
    "hacking explained",
    "tech news",
    "internet scams",
    "digital safety",
)
MAX_DESCRIPTION_HASHTAGS = 5


def redact_secrets(text: str, *secrets: str) -> str:
    """Replace any non-empty secret token occurrences with ``***REDACTED***``."""
    out = str(text)
    for secret in secrets:
        if secret and len(secret) >= 4:
            out = out.replace(secret, "***REDACTED***")
    return out


def _assert_google_https(url: str) -> None:
    parsed = urlparse(url)
    host = (parsed.hostname or "").lower()
    if parsed.scheme != "https" or not (
        host == "googleapis.com" or host.endswith(".googleapis.com")
    ):
        raise ValueError(f"Refusing non-Google or insecure upload URL host: {host!r}")


def _build_topic_hashtags(tags: list[str], *, limit: int = MAX_DESCRIPTION_HASHTAGS) -> list[str]:
    """Select up to ``limit`` focused topic hashtags (always excluding ``#shorts``)."""
    hashtags: list[str] = []
    for raw_tag in tags:
        slug = HASHTAG_SLUG_RE.sub("", str(raw_tag).lower())
        if not slug or "shorts" in slug or len(slug) > 28:
            continue
        ht = f"#{slug}"
        if ht not in hashtags:
            hashtags.append(ht)
        if len(hashtags) >= max(1, limit - 1):
            break
    if "#trapblock" not in hashtags and len(hashtags) < limit:
        hashtags.append("#trapblock")
    return hashtags[:limit]


def build_youtube_metadata(
    episode: dict[str, Any],
    *,
    privacy_status: str = "public",
    category_id: str = DEFAULT_CATEGORY_ID,
    allow_long_title: bool = False,
) -> dict[str, Any]:
    """Build and strictly policy-validate a YouTube ``videos.insert`` snippet/status payload."""
    if privacy_status not in ALLOWED_PRIVACY:
        raise ValueError(f"Invalid privacy_status {privacy_status!r}; expected one of {sorted(ALLOWED_PRIVACY)}.")

    title = str(episode.get("title") or "").strip()
    max_title_len = 95 if allow_long_title else 58
    if not title or len(title) > max_title_len:
        raise ValueError(f"YouTube title must be 1..{max_title_len} chars (got {len(title)}: {title!r}).")

    title_hits = find_banned_terms(title, check_shorts_tag=True)
    if title_hits:
        raise ValueError(f"YouTube title contains banned terms: {title_hits}")

    description = str(episode.get("description") or "").strip()
    if len(description) < 20 or len(description) > 4900:
        raise ValueError(f"YouTube description length out of bounds ({len(description)} chars).")
    desc_hits = find_banned_terms(description, check_shorts_tag=True)
    if desc_hits:
        raise ValueError(f"YouTube description contains banned terms: {desc_hits}")
    if "Sources:" not in description:
        raise ValueError("YouTube description must include a plain-text 'Sources:' credit line.")

    raw_tags = list(episode.get("tags") or [])
    clean_tags: list[str] = []
    total_chars = 0
    for tag in [*raw_tags, *EVERGREEN_YOUTUBE_TAGS]:
        t = str(tag).strip().lstrip("#")
        if not t or "shorts" in t.lower():
            continue
        if find_banned_terms(t, check_shorts_tag=True):
            continue
        if t.lower() in {x.lower() for x in clean_tags}:
            continue
        if total_chars + len(t) + 2 > 450:
            break
        clean_tags.append(t)
        total_chars += len(t) + 2

    enriched_desc = description
    if not allow_long_title:
        cta_line = (
            "Subscribe to TrapBlock for one real scam or hack decoded in 45 seconds every day "
            "— share this with someone who needs to see it."
        )
        if "trapblock" not in enriched_desc.lower() and len(enriched_desc) + len(cta_line) + 2 <= 4750:
            enriched_desc = f"{enriched_desc}\n\n{cta_line}"
    topic_tags = _build_topic_hashtags(clean_tags, limit=MAX_DESCRIPTION_HASHTAGS)
    tag_line = " ".join(topic_tags)
    has_hashtag = bool(re.search(r"#[a-zA-Z][a-zA-Z0-9_]+", enriched_desc))
    if topic_tags and not has_hashtag and len(enriched_desc) + len(tag_line) + 2 <= 4900:
        enriched_desc = f"{enriched_desc}\n\n{tag_line}"

    return {
        "snippet": {
            "title": title,
            "description": enriched_desc,
            "tags": clean_tags,
            "categoryId": str(category_id),
            "defaultLanguage": "en",
            "defaultAudioLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
            "embeddable": True,
        },
    }


def exchange_refresh_token(
    client_id: str,
    client_secret: str,
    refresh_token: str,
    *,
    timeout_sec: float = 30.0,
) -> str:
    """Exchange a long-lived OAuth2 refresh token for a short-lived Google access token."""
    resp = requests.post(
        OAUTH_TOKEN_URL,
        data={
            "client_id": client_id,
            "client_secret": client_secret,
            "refresh_token": refresh_token,
            "grant_type": "refresh_token",
        },
        timeout=timeout_sec,
    )
    if resp.status_code >= 400:
        detail = redact_secrets(resp.text[:300], client_id, client_secret, refresh_token)
        raise RuntimeError(f"YouTube OAuth token refresh failed (HTTP {resp.status_code}): {detail}")
    payload = resp.json()
    token = str(payload.get("access_token") or "").strip()
    if not token:
        raise RuntimeError("YouTube OAuth token refresh response missing 'access_token'.")
    return token


def upload_video_resumable(
    video_path: Path,
    metadata: dict[str, Any],
    *,
    access_token: str,
    timeout_sec: float = 120.0,
) -> dict[str, Any]:
    """Upload an MP4 file using YouTube Data API v3 resumable chunked upload."""
    if not video_path.is_file():
        raise FileNotFoundError(f"Video file not found: {video_path}")
    file_size = video_path.stat().st_size
    if file_size <= 0:
        raise ValueError(f"Video file is empty: {video_path}")

    init_headers = {
        "Authorization": f"Bearer {access_token}",
        "Content-Type": "application/json; charset=UTF-8",
        "X-Upload-Content-Length": str(file_size),
        "X-Upload-Content-Type": "video/mp4",
    }
    init_resp = requests.post(
        YOUTUBE_UPLOAD_URL,
        params={"uploadType": "resumable", "part": "snippet,status"},
        headers=init_headers,
        json=metadata,
        timeout=30.0,
    )
    if init_resp.status_code not in (200, 201):
        detail = redact_secrets(init_resp.text[:350], access_token)
        raise RuntimeError(f"YouTube upload session init failed (HTTP {init_resp.status_code}): {detail}")

    upload_url = init_resp.headers.get("Location", "").strip()
    if not upload_url:
        raise RuntimeError("YouTube upload init response missing resumable 'Location' header.")
    _assert_google_https(upload_url)

    offset = 0
    final_body: dict[str, Any] | None = None
    with video_path.open("rb") as fh:
        while offset < file_size:
            chunk = fh.read(CHUNK_SIZE_BYTES)
            if not chunk:
                break
            end_byte = offset + len(chunk) - 1
            put_headers = {
                "Authorization": f"Bearer {access_token}",
                "Content-Length": str(len(chunk)),
                "Content-Type": "video/mp4",
                "Content-Range": f"bytes {offset}-{end_byte}/{file_size}",
            }
            put_resp = requests.put(upload_url, headers=put_headers, data=chunk, timeout=timeout_sec)
            if put_resp.status_code in (200, 201):
                final_body = put_resp.json()
                break
            if put_resp.status_code == 308:
                offset = end_byte + 1
                continue
            detail = redact_secrets(put_resp.text[:350], access_token)
            raise RuntimeError(
                f"YouTube chunk upload failed at byte {offset}/{file_size} (HTTP {put_resp.status_code}): {detail}"
            )

    if not final_body or not final_body.get("id"):
        raise RuntimeError("YouTube resumable upload completed without returning a video ID.")
    return final_body


def upload_thumbnail(
    video_id: str,
    thumbnail_path: Path,
    *,
    access_token: str,
    timeout_sec: float = 60.0,
) -> bool:
    """Upload a custom 16:9 JPEG/PNG thumbnail via YouTube Data API v3 ``thumbnails.set``."""
    if not thumbnail_path.is_file():
        raise FileNotFoundError(f"Thumbnail file not found: {thumbnail_path}")
    size = thumbnail_path.stat().st_size
    if size <= 0 or size > MAX_THUMBNAIL_BYTES:
        raise ValueError(
            f"Thumbnail size must be 1..{MAX_THUMBNAIL_BYTES} bytes (got {size} bytes): {thumbnail_path}"
        )
    ext = thumbnail_path.suffix.lower()
    if ext in (".jpg", ".jpeg"):
        mime = "image/jpeg"
    elif ext == ".png":
        mime = "image/png"
    else:
        raise ValueError(f"Unsupported thumbnail extension {ext!r}; expected .jpg, .jpeg, or .png.")

    _assert_google_https(YOUTUBE_THUMBNAIL_URL)
    resp = requests.post(
        YOUTUBE_THUMBNAIL_URL,
        params={"videoId": video_id, "uploadType": "media"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": mime,
            "Content-Length": str(size),
        },
        data=thumbnail_path.read_bytes(),
        timeout=timeout_sec,
    )
    if resp.status_code not in (200, 201):
        detail = redact_secrets(resp.text[:300], access_token)
        print(
            f"  WARN: Custom thumbnail upload returned HTTP {resp.status_code} ({detail}); "
            "video upload succeeded — verify custom thumbnail eligibility in YouTube Studio.",
            file=sys.stderr,
        )
        return False
    print(f"OK: Uploaded custom YouTube thumbnail ({size:,} bytes, {mime}) for video id={video_id}")
    return True


def upload_captions(
    video_id: str,
    srt_path: Path,
    *,
    access_token: str,
    language: str = "en",
    name: str = "English",
    timeout_sec: float = 60.0,
) -> str | None:
    """Upload an SRT closed-caption track (``captions.insert``); returns caption ID or ``None``."""
    if not srt_path.is_file():
        raise FileNotFoundError(f"Caption file not found: {srt_path}")
    body = srt_path.read_bytes()
    if not body.strip() or len(body) > 5 * 1024 * 1024:
        raise ValueError(f"Caption file must be 1 byte..5 MiB: {srt_path}")
    boundary = "trapblock_caption_boundary_7f3a9c"
    meta = json.dumps(
        {"snippet": {"videoId": video_id, "language": language, "name": name, "isDraft": False}}
    ).encode("utf-8")
    payload = (
        f"--{boundary}\r\nContent-Type: application/json; charset=UTF-8\r\n\r\n".encode()
        + meta
        + f"\r\n--{boundary}\r\nContent-Type: application/octet-stream\r\n\r\n".encode()
        + body
        + f"\r\n--{boundary}--\r\n".encode()
    )
    _assert_google_https(YOUTUBE_CAPTIONS_URL)
    resp = requests.post(
        YOUTUBE_CAPTIONS_URL,
        params={"uploadType": "multipart", "part": "snippet"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": f"multipart/related; boundary={boundary}",
        },
        data=payload,
        timeout=timeout_sec,
    )
    if resp.status_code not in (200, 201):
        detail = redact_secrets(resp.text[:300], access_token)
        print(
            f"  WARN: Caption upload returned HTTP {resp.status_code} ({detail}); "
            "upload captions.srt manually in YouTube Studio > Subtitles.",
            file=sys.stderr,
        )
        return None
    caption_id = str(resp.json().get("id") or "") or None
    print(f"OK: Uploaded closed captions ({len(body):,} bytes) for video id={video_id}")
    return caption_id


def post_top_level_comment(
    video_id: str,
    comment_text: str,
    *,
    access_token: str,
    timeout_sec: float = 30.0,
) -> str | None:
    """Post a top-level engagement comment on ``video_id`` (returns comment ID or ``None``)."""
    text = comment_text.strip()
    if not text or find_banned_terms(text, check_shorts_tag=True):
        return None
    resp = requests.post(
        YOUTUBE_COMMENTS_URL,
        params={"part": "snippet"},
        headers={
            "Authorization": f"Bearer {access_token}",
            "Content-Type": "application/json; charset=UTF-8",
        },
        json={
            "snippet": {
                "videoId": video_id,
                "topLevelComment": {"snippet": {"textOriginal": text[:500]}},
            }
        },
        timeout=timeout_sec,
    )
    if resp.status_code not in (200, 201):
        print(
            f"  WARN: Could not post engagement comment (HTTP {resp.status_code}; "
            "requires youtube.force-ssl scope — pin manually from Telegram message).",
            file=sys.stderr,
        )
        return None
    return str(resp.json().get("id") or "") or None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Upload TrapBlock video to YouTube Data API v3.")
    parser.add_argument("--video", type=Path, required=True, help="Path to QA-verified MP4 file.")
    parser.add_argument("--metadata-json", type=Path, required=True, help="Episode or compilation JSON.")
    parser.add_argument("--thumbnail", type=Path, default=None, help="Optional 1280x720 JPEG/PNG custom thumbnail.")
    parser.add_argument("--captions", type=Path, default=None, help="Optional SRT closed-caption file to attach.")
    parser.add_argument("--privacy", choices=sorted(ALLOWED_PRIVACY), default="public")
    parser.add_argument("--category-id", type=str, default=DEFAULT_CATEGORY_ID)
    parser.add_argument("--allow-long-title", action="store_true", help="Allow titles up to 95 chars (long-form).")
    parser.add_argument("--post-comment", action="store_true", help="Post pinned_comment as top-level comment.")
    parser.add_argument("--result-out", type=Path, default=None, help="Optional path to write JSON upload result.")
    parser.add_argument("--dry-run", action="store_true", help="Validate metadata and file only (no network).")
    args = parser.parse_args(argv)

    episode = json.loads(args.metadata_json.read_text(encoding="utf-8"))
    metadata = build_youtube_metadata(
        episode,
        privacy_status=args.privacy,
        category_id=args.category_id,
        allow_long_title=args.allow_long_title,
    )
    if not args.video.is_file():
        raise FileNotFoundError(f"Video file not found: {args.video}")
    if args.thumbnail is not None and not args.thumbnail.is_file():
        raise FileNotFoundError(f"Thumbnail file not found: {args.thumbnail}")

    if args.dry_run:
        result = {
            "dry_run": True,
            "video": str(args.video),
            "video_bytes": args.video.stat().st_size,
            "thumbnail": str(args.thumbnail) if args.thumbnail else None,
            "metadata": metadata,
        }
        if args.result_out:
            args.result_out.parent.mkdir(parents=True, exist_ok=True)
            args.result_out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"OK (dry-run): Validated YouTube metadata for {metadata['snippet']['title']!r}")
        return 0

    client_id = os.environ.get("YOUTUBE_CLIENT_ID", "").strip()
    client_secret = os.environ.get("YOUTUBE_CLIENT_SECRET", "").strip()
    refresh_token = os.environ.get("YOUTUBE_REFRESH_TOKEN", "").strip()
    if not (client_id and client_secret and refresh_token):
        raise RuntimeError(
            "Missing YouTube OAuth2 secrets: set YOUTUBE_CLIENT_ID, YOUTUBE_CLIENT_SECRET, and YOUTUBE_REFRESH_TOKEN."
        )

    access_token = exchange_refresh_token(client_id, client_secret, refresh_token)
    uploaded = upload_video_resumable(args.video, metadata, access_token=access_token)
    video_id = str(uploaded["id"])
    watch_url = (
        f"https://www.youtube.com/watch?v={video_id}"
        if args.allow_long_title
        else f"https://www.youtube.com/shorts/{video_id}"
    )

    thumbnail_uploaded = False
    if args.thumbnail is not None:
        thumbnail_uploaded = upload_thumbnail(video_id, args.thumbnail, access_token=access_token)

    caption_id: str | None = None
    if args.captions is not None and args.captions.is_file():
        caption_id = upload_captions(video_id, args.captions, access_token=access_token)

    comment_id: str | None = None
    pinned = str(episode.get("pinned_comment") or "").strip()
    if args.post_comment and pinned:
        comment_id = post_top_level_comment(video_id, pinned, access_token=access_token)

    actual_privacy = str((uploaded.get("status") or {}).get("privacyStatus") or args.privacy)
    result = {
        "video_id": video_id,
        "url": watch_url,
        "requested_privacy": args.privacy,
        "privacy_status": actual_privacy,
        "title": metadata["snippet"]["title"],
        "thumbnail_uploaded": thumbnail_uploaded,
        "caption_uploaded": caption_id is not None,
        "comment_id": comment_id,
    }
    if args.result_out:
        args.result_out.parent.mkdir(parents=True, exist_ok=True)
        args.result_out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")

    print(
        f"OK: Uploaded YouTube video id={video_id} "
        f"(requested={args.privacy}, actual={actual_privacy}, thumbnail={thumbnail_uploaded}) -> {watch_url}"
    )
    if args.privacy == "public" and actual_privacy != "public":
        print(
            "  NOTE: YouTube set visibility to "
            f"{actual_privacy!r} (normal for new unverified Google Cloud OAuth apps — "
            "flip to Public in YouTube Studio or submit Google's free YouTube API audit form)."
        )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
