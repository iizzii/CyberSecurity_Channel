"""Stage 6: 1080x1920 newsroom Short composer (image + overlay + Rex anchor + audio)."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


def _build_overlay_png(
    channel_name: str,
    source_name: str,
    headline: str,
    credit: str,
    accent_hex: str,
    anchor_png: Path,
    out_png: Path,
) -> Path:
    """Create a 1080x1920 RGBA newsroom HUD + anchor overlay."""
    W, H = 1080, 1920
    overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font = ImageFont.load_default()

    # Dark gradient over bottom 40%
    for y in range(int(H * 0.60), H):
        alpha = int(210 * ((y - H * 0.60) / (H * 0.40)))
        draw.line([(0, y), (W, y)], fill=(8, 12, 22, alpha))

    # Top bar: channel name | AI Anchor | Source
    draw.rectangle([0, 0, W, 96], fill=(10, 14, 24, 215))
    draw.rectangle([0, 92, W, 98], fill=accent_hex)
    draw.text((36, 36), channel_name, fill=(255, 255, 255, 255), font=font)
    draw.text((460, 36), "AI ANCHOR", fill=(180, 200, 220, 255), font=font)
    draw.text((700, 36), f"Source: {source_name[:22]}", fill=(255, 255, 255, 255), font=font)

    # Headline banner above anchor
    draw.rectangle([48, 1140, W - 140, 1245], fill=(15, 20, 35, 230))
    draw.rectangle([48, 1140, 60, 1245], fill=accent_hex)
    draw.text((80, 1180), headline[:60], fill=(255, 255, 255, 255), font=font)

    # Anchor at bottom-left (keeping bottom 15% and right 12% clear)
    if anchor_png.exists():
        anc = Image.open(anchor_png).convert("RGBA").resize((420, 420), Image.Resampling.LANCZOS)
        overlay.paste(anc, (60, 1265), anc)

    # Small image credit line
    draw.text((48, 1695), f"Image: {credit[:50]}", fill=(180, 190, 205, 210), font=font)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    overlay.save(out_png, format="PNG")
    return out_png


def compose_news_short(
    bg_image: Path,
    audio_wav: Path,
    channel_name: str,
    source_name: str,
    headline: str,
    credit: str,
    accent_hex: str,
    anchor_png: Path,
    out_mp4: Path,
) -> Path:
    """Compose a 1080x1920 30fps H.264/AAC newsroom Short."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    overlay_png = out_mp4.with_suffix(".overlay.png")
    _build_overlay_png(
        channel_name=channel_name,
        source_name=source_name,
        headline=headline,
        credit=credit,
        accent_hex=accent_hex,
        anchor_png=anchor_png,
        out_png=overlay_png,
    )

    subprocess.run(
        [
            _ffmpeg(), "-y",
            "-loop", "1", "-i", str(bg_image),
            "-i", str(overlay_png),
            "-i", str(audio_wav),
            "-filter_complex",
            "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920[bg];"
            "[bg][1:v]overlay=0:0:shortest=1[v]",
            "-map", "[v]", "-map", "2:a",
            "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30",
            "-c:a", "aac", "-b:a", "128k",
            "-shortest", str(out_mp4),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    overlay_png.unlink(missing_ok=True)
    return out_mp4
