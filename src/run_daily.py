"""Stage 7/8: End-to-end daily news Short runner."""

from __future__ import annotations

import argparse
import os
from pathlib import Path

from src.config import load_all_channels
from src.images.sourcer import generate_data_card, search_wikimedia_commons
from src.news.fetcher import fetch_and_rank
from src.render.news_composer import compose_news_short
from src.script.writer import write_and_verify
from src.state.store import ChannelState
from src.voice.tts import synthesize_voice


def run_channel_daily(channel_id: str, dry_run: bool = True, privacy: str = "private") -> int:
    channels = load_all_channels(Path("config/channels"))
    ch = channels[channel_id]
    state = ChannelState(ch.id)
    if state.data.get("paused"):
        print(f"[{ch.id}] Channel is paused (circuit breaker). Skipping.")
        return 0

    stories, dead = fetch_and_rank(ch, hours=24, limit=3, seen_ids=state.seen_ids)
    if dead:
        print(f"[{ch.id}] Dead feeds: {dead}")
    if not stories:
        print(f"[{ch.id}] No new stories found.")
        return 0

    story = stories[0]
    script, _ = write_and_verify(story, ch)
    if script is None:
        print(f"[{ch.id}] Story failed verification or high-risk guard: {story.headline}")
        state.record_failure()
        return 1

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
    wav_path, _ = synthesize_voice(
        text=script.spoken_script,
        voice=ch.voice,
        out_wav=out_dir / f"{story.id}.wav",
        fallback_voice=ch.voice_fallback,
    )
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

        with out_mp4.open("rb") as f:
            resp = requests.post(
                f"https://api.telegram.org/bot{bot_token}/sendVideo",
                data={"chat_id": chat_id, "caption": f"{ch.name}: {script.headline}"},
                files={"video": f},
                timeout=60,
            )
        print(f"[{ch.id}] Telegram sendVideo status: {resp.status_code}")

    if dry_run:
        print(f"[{ch.id}] Dry run enabled — skipping upload.")
        return 0

    # Upload via YouTube Data API v3
    from pipeline.publisher import _publish_youtube

    meta = {
        "title": script.headline[:70],
        "description": (
            f"{script.headline}\n\n"
            f"Source: {story.sources[0].name} ({story.sources[0].url})\n"
            f"Image: {credit}\n\n"
            f"AI-generated script, voice, and anchor from the listed source.\n"
            + " ".join(ch.hashtags)
        ),
        "tags": [h.lstrip("#") for h in ch.hashtags],
    }
    res = _publish_youtube(
        final_mp4=out_mp4,
        thumb_jpg=bg_img,
        meta=meta,
        privacy=privacy,
        config={"publishing": {"youtube": {"category_id": str(ch.category_id)}}},
    )
    print(f"[{ch.id}] YouTube upload result: {res}")
    if res.get("video_id"):
        state.record_success(story.id, res["video_id"], script.headline)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Run daily news Short pipeline.")
    parser.add_argument("--channel", default="global")
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--privacy", default="private", choices=["private", "public", "unlisted"])
    args = parser.parse_args()
    raise SystemExit(run_channel_daily(args.channel, dry_run=args.dry_run, privacy=args.privacy))


if __name__ == "__main__":
    main()
