"""Stage 6: 1080x1920 newsroom Short composer (image + overlay + Rex anchor + audio)."""

from __future__ import annotations

import contextlib
import re
import shutil
import subprocess
import textwrap
import wave
from pathlib import Path

import numpy as np
from PIL import Image, ImageDraw, ImageFont


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg

    return imageio_ffmpeg.get_ffmpeg_exe()


def _load_font(size: int, *, prefer_devanagari: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    deva_fonts = [
        Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Bold.ttf"),
        Path("/usr/share/fonts/truetype/noto/NotoSansDevanagari-Regular.ttf"),
        Path("/usr/share/fonts/truetype/lohit-devanagari/Lohit-Devanagari.ttf"),
    ]
    latin_fonts = [
        Path("/usr/share/fonts/truetype/noto/NotoSans-Bold.ttf"),
        Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"),
        Path("/System/Library/Fonts/Supplemental/Arial Bold.ttf"),
    ]
    candidates = [*deva_fonts, *latin_fonts] if prefer_devanagari else [*latin_fonts, *deva_fonts]
    for candidate in candidates:
        if candidate.exists():
            try:
                return ImageFont.truetype(str(candidate), size)
            except OSError:
                continue
    return ImageFont.load_default()


def _has_devanagari(text: str) -> bool:
    return bool(re.search(r"[\u0900-\u097f]", text))


def _build_overlay_png(
    channel_name: str,
    source_name: str,
    headline: str,
    credit: str,
    accent_hex: str,
    anchor_png: Path,
    out_png: Path,
    *,
    draw_static_anchor: bool = True,
) -> Path:
    """Create a 1080x1920 RGBA newsroom HUD overlay (with optional static anchor)."""
    w, h = 1080, 1920
    overlay = Image.new("RGBA", (w, h), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    use_hi = _has_devanagari(headline) or _has_devanagari(channel_name)

    f_chan = _load_font(32, prefer_devanagari=use_hi)
    f_tag = _load_font(22, prefer_devanagari=False)
    f_head = _load_font(40, prefer_devanagari=use_hi)
    f_cred = _load_font(22, prefer_devanagari=False)

    # Dark gradient over bottom 42%
    for y in range(int(h * 0.58), h):
        alpha = int(220 * ((y - h * 0.58) / (h * 0.42)))
        draw.line([(0, y), (w, y)], fill=(8, 12, 22, alpha))

    # Top bar: channel name | AI ANCHOR | Source
    draw.rectangle([0, 0, w, 108], fill=(10, 14, 24, 225))
    draw.rectangle([0, 102, w, 110], fill=accent_hex)
    draw.text((34, 34), channel_name[:22], fill=(255, 255, 255, 255), font=f_chan)
    draw.rounded_rectangle([470, 32, 636, 74], radius=12, fill=(30, 41, 59, 240))
    draw.text((490, 40), "AI ANCHOR", fill=(180, 210, 240, 255), font=f_tag)
    draw.text((660, 40), f"Source: {source_name[:18]}", fill=(235, 242, 255, 255), font=f_tag)

    # Headline banner above anchor (auto-wrapped up to 2 lines)
    lines = textwrap.wrap(headline.strip()[:80], width=28)[:2] or [headline[:40]]
    box_h = 56 + len(lines) * 52
    y0 = 1245 - box_h
    draw.rounded_rectangle([48, y0, w - 120, 1245], radius=16, fill=(15, 20, 35, 236))
    draw.rectangle([48, y0, 62, 1245], fill=accent_hex)
    ty = y0 + 26
    for ln in lines:
        draw.text((84, ty), ln, fill=(255, 255, 255, 255), font=f_head)
        ty += 52

    # Anchor at bottom-left (only when rendering static fallback)
    if draw_static_anchor and anchor_png.exists():
        anc = Image.open(anchor_png).convert("RGBA").resize((420, 420), Image.Resampling.LANCZOS)
        overlay.paste(anc, (60, 1265), anc)

    # Small image credit line
    draw.text((48, 1705), f"Image: {credit[:52]}", fill=(180, 190, 205, 215), font=f_cred)

    out_png.parent.mkdir(parents=True, exist_ok=True)
    overlay.save(out_png, format="PNG")
    return out_png


def _load_rex_frames(anchor_png: Path, size: int = 420) -> dict[str, bytes] | None:
    """Load lip-sync mouth states + blink from sibling Rex sprites if available."""
    if not anchor_png.exists():
        return None
    sprites_dir = anchor_png.parent
    open_p = sprites_dir / "neutral_open.png"
    half_p = sprites_dir / "neutral_half.png"
    closed_p = sprites_dir / "neutral_closed.png"
    blink_p = sprites_dir / "neutral_blink.png"
    if not (open_p.exists() and half_p.exists() and closed_p.exists()):
        return None

    def _raw(p: Path) -> bytes:
        with Image.open(p) as im:
            return im.convert("RGBA").resize((size, size), Image.Resampling.LANCZOS).tobytes()

    return {
        "open": _raw(open_p),
        "half": _raw(half_p),
        "closed": _raw(closed_p),
        "blink": _raw(blink_p if blink_p.exists() else closed_p),
    }


def _wav_frame_rms(audio_wav: Path, fps: int = 30) -> list[float]:
    """Compute per-video-frame normalized audio RMS from a PCM WAV file."""
    with wave.open(str(audio_wav), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        raw = wf.readframes(wf.getnframes())
    if sw != 2 or not raw:
        return [0.0] * fps
    samples = np.frombuffer(raw, dtype=np.int16).astype(np.float32) / 32768.0
    if ch > 1:
        samples = samples.reshape(-1, ch).mean(axis=1)
    spf = max(1, int(round(sr / float(fps))))
    n_frames = max(1, int(np.ceil(len(samples) / float(spf))))
    rms_list: list[float] = []
    for i in range(n_frames):
        chunk = samples[i * spf : (i + 1) * spf]
        rms_list.append(float(np.sqrt(np.mean(chunk * chunk))) if len(chunk) else 0.0)
    return rms_list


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
    """Compose a 1080x1920 30fps H.264/AAC newsroom Short with lip-synced Rex anchor."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    overlay_png = out_mp4.with_suffix(".overlay.png")
    rex_frames = _load_rex_frames(anchor_png, size=420)
    animate_rex = rex_frames is not None

    _build_overlay_png(
        channel_name=channel_name,
        source_name=source_name,
        headline=headline,
        credit=credit,
        accent_hex=accent_hex,
        anchor_png=anchor_png,
        out_png=overlay_png,
        draw_static_anchor=not animate_rex,
    )

    stderr_log = out_mp4.with_suffix(".ffmpeg.log")
    try:
        if animate_rex and rex_frames is not None:
            rms_seq = _wav_frame_rms(audio_wav, fps=30)
            cmd = [
                _ffmpeg(), "-y", "-loglevel", "error",
                "-loop", "1", "-framerate", "30", "-i", str(bg_image),
                "-loop", "1", "-framerate", "30", "-i", str(overlay_png),
                "-f", "rawvideo", "-pix_fmt", "rgba", "-s", "420x420", "-r", "30", "-i", "pipe:0",
                "-i", str(audio_wav),
                "-filter_complex",
                "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[bg];"
                "[bg][1:v]overlay=0:0:shortest=1[hud];"
                "[hud][2:v]overlay=60:1265:shortest=1[v]",
                "-map", "[v]", "-map", "3:a",
                "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30",
                "-c:a", "aac", "-b:a", "128k",
                "-movflags", "+faststart", "-shortest", str(out_mp4),
            ]
            with stderr_log.open("wb") as err_fh:
                proc = subprocess.Popen(
                    cmd,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.DEVNULL,
                    stderr=err_fh,
                )
                assert proc.stdin is not None
                try:
                    with contextlib.suppress(BrokenPipeError):
                        for idx, rms in enumerate(rms_seq):
                            if rms > 0.065:
                                buf = rex_frames["open"]
                            elif rms > 0.022:
                                buf = rex_frames["half"]
                            elif (idx % 105) in (0, 1, 2, 3):
                                buf = rex_frames["blink"]
                            else:
                                buf = rex_frames["closed"]
                            proc.stdin.write(buf)
                finally:
                    with contextlib.suppress(OSError):
                        proc.stdin.close()
                rc = proc.wait()
            if rc != 0:
                err_tail = stderr_log.read_text(encoding="utf-8", errors="ignore")[-500:] if stderr_log.exists() else ""
                raise RuntimeError(f"FFmpeg animated news render failed (rc={rc}): {err_tail}")
        else:
            res = subprocess.run(
                [
                    _ffmpeg(), "-y", "-loglevel", "error",
                    "-loop", "1", "-framerate", "30", "-i", str(bg_image),
                    "-i", str(overlay_png),
                    "-i", str(audio_wav),
                    "-filter_complex",
                    "[0:v]scale=1080:1920:force_original_aspect_ratio=increase,crop=1080:1920,setsar=1[bg];"
                    "[bg][1:v]overlay=0:0:shortest=1[v]",
                    "-map", "[v]", "-map", "2:a",
                    "-c:v", "libx264", "-preset", "veryfast", "-pix_fmt", "yuv420p", "-r", "30",
                    "-c:a", "aac", "-b:a", "128k",
                    "-movflags", "+faststart", "-shortest", str(out_mp4),
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            if res.returncode != 0:
                raise RuntimeError(f"FFmpeg static news render failed (rc={res.returncode}): {res.stderr[-500:]}")
    finally:
        overlay_png.unlink(missing_ok=True)
        stderr_log.unlink(missing_ok=True)
    return out_mp4
