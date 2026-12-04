"""Stdlib-only Telegram Bot API client for TrapBlock visual previews and alerts.

Reads credentials strictly from environment variables (never hardcoded):
  - TELEGRAM_BOT_TOKEN
  - TELEGRAM_CHAT_ID

Redacts the bot token from all diagnostic error messages so secrets never leak
into GitHub Actions logs.
"""

from __future__ import annotations

import argparse
import json
import mimetypes
import os
import secrets
import sys
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

TELEGRAM_API_HOST = "https://api.telegram.org"
MAX_CAPTION_LEN = 1024
MAX_TEXT_LEN = 4096
MAX_UPLOAD_BYTES = 49 * 1024 * 1024  # Telegram Bot API standard 50 MB upload cap


def _redact(text: str, token: str) -> str:
    if not token:
        return text
    return text.replace(token, "***REDACTED***")


def _truncate(text: str, limit: int) -> str:
    cleaned = text.strip()
    if len(cleaned) <= limit:
        return cleaned
    return cleaned[: max(limit - 3, 1)].rstrip() + "..."


def _encode_multipart(
    fields: dict[str, str],
    file_field: str | None = None,
    file_path: Path | None = None,
) -> tuple[bytes, str]:
    boundary = f"----TrapBlockForm{secrets.token_hex(12)}"
    chunks: list[bytes] = []

    for name, value in fields.items():
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(f'Content-Disposition: form-data; name="{name}"\r\n\r\n'.encode())
        chunks.append(value.encode("utf-8"))
        chunks.append(b"\r\n")

    if file_field and file_path:
        if not file_path.is_file():
            raise FileNotFoundError(f"Telegram media file not found: {file_path}")
        size = file_path.stat().st_size
        if size <= 0:
            raise ValueError(f"Telegram media file is empty: {file_path}")
        if size > MAX_UPLOAD_BYTES:
            raise ValueError(
                f"Telegram media file {file_path.name} ({size} bytes) exceeds 49 MB Bot API cap."
            )
        safe_name = os.path.basename(file_path.name).replace('"', "_")
        content_type = mimetypes.guess_type(safe_name)[0] or "application/octet-stream"
        chunks.append(f"--{boundary}\r\n".encode())
        chunks.append(
            (
                f'Content-Disposition: form-data; name="{file_field}"; '
                f'filename="{safe_name}"\r\n'
            ).encode()
        )
        chunks.append(f"Content-Type: {content_type}\r\n\r\n".encode())
        chunks.append(file_path.read_bytes())
        chunks.append(b"\r\n")

    chunks.append(f"--{boundary}--\r\n".encode())
    return b"".join(chunks), f"multipart/form-data; boundary={boundary}"


def _post_telegram(
    method: str,
    token: str,
    fields: dict[str, str],
    *,
    file_field: str | None = None,
    file_path: Path | None = None,
    timeout_sec: float = 90.0,
) -> dict[str, Any]:
    allowed_methods = {"sendMessage", "sendVideo", "sendPhoto", "sendDocument"}
    if method not in allowed_methods:
        raise ValueError(f"Unsupported Telegram API method: {method}")
    if not token:
        raise RuntimeError("Missing TELEGRAM_BOT_TOKEN environment variable.")

    body, content_type = _encode_multipart(fields, file_field=file_field, file_path=file_path)
    url = f"{TELEGRAM_API_HOST}/bot{token}/{method}"
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": content_type,
            "User-Agent": "TrapBlock-Bot/1.0",
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            payload = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        err_body = ""
        try:
            err_body = exc.read().decode("utf-8", errors="replace")
        except Exception:
            err_body = "<unreadable>"
        raise RuntimeError(
            _redact(f"Telegram {method} failed with HTTP {exc.code}: {err_body}", token)
        ) from None
    except Exception as exc:
        raise RuntimeError(_redact(f"Telegram {method} request error: {exc}", token)) from None

    if not payload.get("ok"):
        raise RuntimeError(_redact(f"Telegram {method} returned ok=false: {payload}", token))
    return payload


def send_message(text: str, *, token: str, chat_id: str) -> dict[str, Any]:
    """Send a plain-text status or alert message to Telegram."""
    return _post_telegram(
        "sendMessage",
        token,
        {
            "chat_id": chat_id,
            "text": _truncate(text, MAX_TEXT_LEN),
            "disable_web_page_preview": "true",
        },
    )


def send_photo(photo_path: Path, caption: str, *, token: str, chat_id: str) -> dict[str, Any]:
    """Send a PNG/JPEG image (e.g., 12-set showcase contact sheet) to Telegram."""
    return _post_telegram(
        "sendPhoto",
        token,
        {
            "chat_id": chat_id,
            "caption": _truncate(caption, MAX_CAPTION_LEN),
        },
        file_field="photo",
        file_path=photo_path,
    )


def send_video(
    video_path: Path,
    caption: str,
    *,
    token: str,
    chat_id: str,
    width: int | None = None,
    height: int | None = None,
    duration: int | None = None,
) -> dict[str, Any]:
    """Send an MP4 video preview directly to Telegram with streaming enabled."""
    fields: dict[str, str] = {
        "chat_id": chat_id,
        "caption": _truncate(caption, MAX_CAPTION_LEN),
        "supports_streaming": "true",
    }
    if width is not None and width > 0:
        fields["width"] = str(int(width))
    if height is not None and height > 0:
        fields["height"] = str(int(height))
    if duration is not None and duration > 0:
        fields["duration"] = str(int(round(duration)))
    return _post_telegram(
        "sendVideo",
        token,
        fields,
        file_field="video",
        file_path=video_path,
        timeout_sec=120.0,
    )


def format_draft_approval_caption(
    episode: dict[str, Any],
    *,
    repo_slug: str = "iizzii/CyberSecurity_Channel",
    qa_report: dict[str, Any] | None = None,
    mix_report: dict[str, Any] | None = None,
    run_url: str | None = None,
) -> str:
    """Format a compact <= 1024-char Telegram approval caption for a draft preview video."""
    ep_id = str(episode.get("episode_id", "unknown"))
    title = str(episode.get("title", "Untitled"))
    source_name = str(episode.get("source_name", "Verified Source"))
    source_url = str(episode.get("source_url", ""))
    shots = episode.get("shots") or []
    hook = str(shots[0].get("narration_text", "")) if shots else ""
    facts = [str(f).strip() for f in (episode.get("verified_facts") or [])[:3]]

    stat_bits: list[str] = []
    if mix_report:
        stat_bits.append(f"{float(mix_report.get('duration_sec', 0)):.1f}s")
        stat_bits.append(f"{float(mix_report.get('measured_lufs', -14)):.1f} LUFS")
    if qa_report:
        stat_bits.append(
            f"QA {qa_report.get('checks_passed', 0)}/{qa_report.get('checks_total', 6)} "
            f"{'PASS' if qa_report.get('passed') else 'FAIL'}"
        )
    stats_line = f"Stats: {' | '.join(stat_bits)}" if stat_bits else ""

    approve_block = (
        f"Approve: Trigger workflow 2_render_and_publish.yml with episode_id={ep_id}\n"
        f"Edit JSON: https://github.com/{repo_slug}/blob/main/drafts/{ep_id}.json"
    )
    if run_url:
        approve_block += f"\nRun: {run_url}"

    header = (
        f"DRAFT READY: {title}\n"
        f"ID: {ep_id}\n"
        f"Hook: \"{hook[:120]}\"\n"
        f"Source ({source_name}): {source_url}"
    )
    if stats_line:
        header += f"\n{stats_line}"

    # Fit 3 verified facts cleanly without truncating the 1-step approval instruction
    budget = MAX_CAPTION_LEN - len(header) - len(approve_block) - 24
    per_fact = max(48, (budget // 3) - 6)
    fact_lines = ["Facts:"]
    for idx, fact in enumerate(facts, start=1):
        fact_lines.append(f"{idx}. {_truncate(fact, per_fact)}")

    full = f"{header}\n" + "\n".join(fact_lines) + f"\n\n{approve_block}"
    return _truncate(full, MAX_CAPTION_LEN)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Send TrapBlock media previews or alerts to Telegram.")
    parser.add_argument("--video", type=Path, help="Path to MP4 video to send.")
    parser.add_argument("--photo", type=Path, help="Path to PNG/JPEG image to send.")
    parser.add_argument("--message", type=str, help="Plain-text message to send.")
    parser.add_argument("--caption", type=str, default="", help="Caption for --video or --photo.")
    parser.add_argument("--draft-json", type=Path, default=None, help="Build approval caption from a draft JSON.")
    parser.add_argument("--qa-report", type=Path, default=None, help="Optional QA report JSON for caption stats.")
    parser.add_argument("--mix-report", type=Path, default=None, help="Optional mix report JSON for caption stats.")
    parser.add_argument("--repo", type=str, default="iizzii/CyberSecurity_Channel")
    parser.add_argument("--run-url", type=str, default=None)
    parser.add_argument("--width", type=int, default=None, help="Optional video width metadata.")
    parser.add_argument("--height", type=int, default=None, help="Optional video height metadata.")
    parser.add_argument("--duration", type=int, default=None, help="Optional video duration (sec).")
    parser.add_argument(
        "--skip-if-unconfigured",
        action="store_true",
        help="Exit 0 with a notice if TELEGRAM_BOT_TOKEN or TELEGRAM_CHAT_ID is unset.",
    )
    args = parser.parse_args(argv)

    if not any((args.video, args.photo, args.message)):
        parser.error("Provide at least one of --video, --photo, or --message.")

    token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if not token or not chat_id:
        msg = "Telegram secrets (TELEGRAM_BOT_TOKEN / TELEGRAM_CHAT_ID) are not configured."
        if args.skip_if_unconfigured:
            print(f"SKIP: {msg}")
            return 0
        print(f"ERROR: {msg}", file=sys.stderr)
        return 1

    caption = args.caption
    duration = args.duration
    if args.draft_json:
        ep_data = json.loads(args.draft_json.read_text(encoding="utf-8"))
        qa_data = json.loads(args.qa_report.read_text(encoding="utf-8")) if args.qa_report and args.qa_report.is_file() else None
        mix_data = json.loads(args.mix_report.read_text(encoding="utf-8")) if args.mix_report and args.mix_report.is_file() else None
        if duration is None and mix_data and mix_data.get("duration_sec"):
            duration = int(round(float(mix_data["duration_sec"])))
        caption = format_draft_approval_caption(
            ep_data,
            repo_slug=args.repo,
            qa_report=qa_data,
            mix_report=mix_data,
            run_url=args.run_url,
        )

    if args.video:
        res = send_video(
            args.video,
            caption,
            token=token,
            chat_id=chat_id,
            width=args.width,
            height=args.height,
            duration=duration,
        )
        msg_id = res.get("result", {}).get("message_id")
        print(f"OK: Sent Telegram video {args.video.name} (message_id={msg_id})")

    if args.photo:
        res = send_photo(args.photo, caption, token=token, chat_id=chat_id)
        msg_id = res.get("result", {}).get("message_id")
        print(f"OK: Sent Telegram photo {args.photo.name} (message_id={msg_id})")

    if args.message:
        res = send_message(args.message, token=token, chat_id=chat_id)
        msg_id = res.get("result", {}).get("message_id")
        print(f"OK: Sent Telegram message (message_id={msg_id})")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
