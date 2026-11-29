"""Stage 6 acceptance test: edge-tts + 1080x1920 newsroom Short render."""

import json
import subprocess
from pathlib import Path

from src.images.sourcer import generate_data_card
from src.render.news_composer import compose_news_short
from src.voice.tts import synthesize_voice


def test_render_news_short_dry_run(tmp_path: Path) -> None:
    wav_path, timings = synthesize_voice(
        text="Breaking global update from News246. Officials confirmed the summit opens today in Geneva.",
        voice="en-US-AndrewNeural",
        out_wav=tmp_path / "voice.wav",
    )
    assert wav_path.exists()
    assert wav_path.stat().st_size > 1000

    card = generate_data_card(
        headline="Global summit opens in Geneva",
        source_name="BBC World",
        accent_hex="#3B82F6",
        out_path=tmp_path / "bg.jpg",
    )
    out_mp4 = compose_news_short(
        bg_image=card.path,
        audio_wav=wav_path,
        channel_name="News246 Global",
        source_name="BBC World",
        headline="Global summit opens in Geneva",
        credit=card.license_name,
        accent_hex="#3B82F6",
        anchor_png=Path("assets/host/sprites/neutral_open.png"),
        out_mp4=tmp_path / "short.mp4",
    )
    assert out_mp4.exists()
    assert out_mp4.stat().st_size > 10000
