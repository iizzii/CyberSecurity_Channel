"""Stage 7/8: End-to-end daily news Short runner."""

from __future__ import annotations

import argparse
import datetime as dt
import os
from pathlib import Path
from typing import Any

from src.config import ChannelConfig, load_all_channels
from src.images.sourcer import generate_data_card, search_wikimedia_commons
from src.news.fetcher import fetch_and_rank
from src.render.news_composer import compose_news_short
from src.script.writer import write_and_verify
from src.state.store import ChannelState
from src.voice.tts import synthesize_voice

_IST = dt.timezone(dt.timedelta(hours=5, minutes=30))


def _is_due_for_schedule(
    ch: ChannelConfig,
    state: ChannelState,
    *,
    now_utc: dt.datetime | None = None,
    window_minutes: int = 20,
    min_gap_minutes: int = 90,
) -> tuple[bool, str]:
    """Return ``(due, reason)`` based on IST posting_times_ist, daily cap, and cooldown."""
    cur_utc = now_utc or dt.datetime.now(dt.UTC)
    if cur_utc.tzinfo is None:
        cur_utc = cur_utc.replace(tzinfo=dt.UTC)
    cur_ist = cur_utc.astimezone(_IST)
    today_ist = cur_ist.date()

    published_today = 0
    latest_pub: dt.datetime | None = None
    for entry in state.data.get("stories", []):
        ts_raw = entry.get("published_at")
        if not ts_raw:
            continue
        try:
            ts = dt.datetime.fromisoformat(str(ts_raw).replace("Z", "+00:00"))
            if ts.tzinfo is None:
                ts = ts.replace(tzinfo=dt.UTC)
            if ts.astimezone(_IST).date() == today_ist:
                published_today += 1
            if latest_pub is None or ts > latest_pub:
                latest_pub = ts
        except ValueError:
            continue

    if published_today >= ch.shorts_per_day:
        return False, f"daily cap reached ({published_today}/{ch.shorts_per_day} IST)"
    if latest_pub is not None and (cur_utc - latest_pub).total_seconds() < min_gap_minutes * 60:
        return False, f"cooldown active (last published < {min_gap_minutes}m ago)"

    cur_mins = cur_ist.hour * 60 + cur_ist.minute
    for slot in ch.posting_times_ist:
        if ":" not in slot:
            continue
        hh_s, mm_s = slot.split(":", 1)
        slot_mins = int(hh_s) * 60 + int(mm_s)
        diff = abs(cur_mins - slot_mins)
        diff = min(diff, 1440 - diff)
        if diff <= window_minutes:
            return True, f"matched IST slot {slot}"

    return False, f"outside IST posting windows {ch.posting_times_ist} (now={cur_ist.strftime('%H:%M')} IST)"


def _publish_youtube_for_channel(
    ch: ChannelConfig,
    out_mp4: Path,
    thumb_jpg: Path,
    meta: dict[str, Any],
    privacy: str,
) -> dict[str, Any]:
    """Publish to YouTube using per-channel secret env vars when present, else default YT_* vars."""
    from pipeline.publisher import _publish_youtube

    env_overrides = {
        "YT_CLIENT_ID": os.environ.get(ch.secrets.client_id, "").strip(),
        "YT_CLIENT_SECRET": os.environ.get(ch.secrets.client_secret, "").strip(),
        "YT_REFRESH_TOKEN": os.environ.get(ch.secrets.refresh_token, "").strip(),
    }
    saved: dict[str, str | None] = {}
    try:
        if all(env_overrides.values()):
            for k, v in env_overrides.items():
                saved[k] = os.environ.get(k)
                os.environ[k] = v
        return _publish_youtube(
            final_mp4=out_mp4,
            thumb_jpg=thumb_jpg,
            meta=meta,
            privacy=privacy,
            config={"publishing": {"youtube": {"category_id": str(ch.category_id)}}},
        )
    finally:
        for k, orig in saved.items():
            if orig is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = orig


def run_channel_daily(
    channel_id: str,
    dry_run: bool = True,
    privacy: str = "private",
    *,
    respect_schedule: bool = False,
) -> int:
    channels = load_all_channels(Path("config/channels"))
    if channel_id not in channels:
        raise ValueError(f"Unknown channel '{channel_id}'. Valid channels: {sorted(channels)}")

    ch = channels[channel_id]
    state = ChannelState(ch.id)
    if state.data.get("paused"):
        print(f"[{ch.id}] Channel is paused (circuit breaker). Skipping.")
        return 0

    if respect_schedule:
        due, reason = _is_due_for_schedule(ch, state)
        if not due:
            print(f"[{ch.id}] Schedule skip: {reason}")
            return 0
        print(f"[{ch.id}] Schedule active: {reason}")

    stories, dead = fetch_and_rank(ch, hours=24, limit=5, seen_ids=state.seen_ids)
    if dead:
        print(f"[{ch.id}] Dead feeds: {dead}")
    if not stories:
        print(f"[{ch.id}] No new stories found.")
        return 0
    print(f"[{ch.id}] Fetched {len(stories)} candidate stories; writing & verifying script...")

    prev_hooks = [str(s.get("headline") or "") for s in state.data.get("stories", [])[-5:] if s.get("headline")]
    story = None
    script = None
    for candidate in stories:
        cand_script, _ = write_and_verify(candidate, ch, previous_hooks=prev_hooks)
        if cand_script is not None:
            story = candidate
            script = cand_script
            break
        print(f"[{ch.id}] Story failed verification or high-risk guard; trying next candidate: {candidate.headline}")

    if story is None or script is None:
        print(f"[{ch.id}] All {len(stories)} candidate stories failed verification.")
        state.record_failure()
        return 1
    print(f"[{ch.id}] Verified script: {script.headline}")

    imgs = []
    if script.image_queries:
        imgs = search_wikimedia_commons(script.image_queries[0], limit=1)
    if imgs:
        bg_img = imgs[0].path
        credit = f"{imgs[0].author} ({imgs[0].license_name})"
    else:
        card = generate_data_card(
            headline=script.headline,
            source_name=story.sources[0].name,
            accent_hex=ch.accent_color,
            out_path=Path("output") / ch.id / f"{story.id}_card.jpg",
        )
        bg_img = card.path
        credit = card.license_name

    out_dir = Path("output") / ch.id
    out_dir.mkdir(parents=True, exist_ok=True)
    print(f"[{ch.id}] Synthesizing voiceover ({ch.voice})...")
    wav_path, _ = synthesize_voice(
        text=script.spoken_script,
        voice=ch.voice,
        out_wav=out_dir / f"{story.id}.wav",
        fallback_voice=ch.voice_fallback,
    )
    print(f"[{ch.id}] Composing 1080x1920 Short with animated Rex...")
    out_mp4 = compose_news_short(
        bg_image=bg_img,
        audio_wav=wav_path,
        channel_name=ch.name,
        source_name=story.sources[0].name,
        headline=script.headline,
        credit=credit,
        accent_hex=ch.accent_color,
        anchor_png=Path("assets/host/sprites/neutral_open.png"),
        out_mp4=out_dir / f"{story.id}.mp4",
    )
    print(f"[{ch.id}] Rendered Short: {out_mp4}")

    bot_token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
    chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
    if bot_token and chat_id:
        import requests

        try:
            with out_mp4.open("rb") as f:
                resp = requests.post(
                    f"https://api.telegram.org/bot{bot_token}/sendVideo",
                    data={"chat_id": chat_id, "caption": f"{ch.name}: {script.headline}"[:1024]},
                    files={"video": f},
                    timeout=120,
                )
            print(f"[{ch.id}] Telegram sendVideo status: {resp.status_code}")
        except Exception as exc:
            safe_err = str(exc).replace(bot_token, "[REDACTED]")
            print(f"[{ch.id}] Telegram sendVideo warning: {safe_err}")

    if dry_run:
        print(f"[{ch.id}] Dry run enabled — skipping upload.")
        return 0

    meta = {
        "title": f"{script.headline[:60]} #Shorts" if "#shorts" not in script.headline.lower() else script.headline[:70],
        "description": (
            f"{script.headline}\n\n"
            f"Source: {story.sources[0].name} ({story.sources[0].url})\n"
            f"Image: {credit}\n\n"
            f"AI-generated script, voice, and anchor from the listed source.\n"
            + " ".join(ch.hashtags)
        ),
        "hashtags": list(ch.hashtags),
        "tags": [h.lstrip("#") for h in ch.hashtags],
    }
    res = _publish_youtube_for_channel(ch, out_mp4, bg_img, meta, privacy)
    print(f"[{ch.id}] YouTube upload result: {res}")
    if res.get("video_id"):
        state.record_success(story.id, res["video_id"], script.headline)
    return 0


def run_channels(
    channel_arg: str,
    *,
    dry_run: bool = True,
    privacy: str = "private",
    respect_schedule: bool = False,
) -> int:
    """Run one channel or all configured channels when ``channel_arg == 'all'``."""
    if channel_arg.strip().lower() == "all":
        channels = load_all_channels(Path("config/channels"))
        worst_rc = 0
        for cid in sorted(channels):
            rc = run_channel_daily(
                cid,
                dry_run=dry_run,
                privacy=privacy,
                respect_schedule=respect_schedule,
            )
            if rc != 0:
                worst_rc = rc
        return worst_rc
    return run_channel_daily(
        channel_arg.strip(),
        dry_run=dry_run,
        privacy=privacy,
        respect_schedule=respect_schedule,
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Run daily news Short pipeline.")
    parser.add_argument("--channel", default="global")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--respect-schedule", action="store_true")
    parser.add_argument("--privacy", default="private", choices=["private", "public", "unlisted"])
    args = parser.parse_args()
    raise SystemExit(
        run_channels(
            args.channel,
            dry_run=args.dry_run,
            privacy=args.privacy,
            respect_schedule=args.respect_schedule,
        )
    )


if __name__ == "__main__":
    main()
