"""Stage 5/6: edge-tts synthesis + FFmpeg -16 LUFS loudnorm + word timings."""

from __future__ import annotations

import asyncio
import shutil
import subprocess
from dataclasses import dataclass
from pathlib import Path

import edge_tts


def _ffmpeg() -> str:
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    import imageio_ffmpeg
    return imageio_ffmpeg.get_ffmpeg_exe()


@dataclass
class WordTiming:
    text: str
    start_sec: float
    end_sec: float


async def _synth_async(text: str, voice: str, raw_mp3: Path) -> list[WordTiming]:
    communicate = edge_tts.Communicate(text, voice)
    timings: list[WordTiming] = []
    with raw_mp3.open("wb") as f:
        async for chunk in communicate.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 10_000_000.0
                dur = chunk["duration"] / 10_000_000.0
                timings.append(WordTiming(text=chunk["text"], start_sec=start, end_sec=start + dur))
    return timings


def synthesize_voice(
    text: str,
    voice: str,
    out_wav: Path,
    fallback_voice: str | None = None,
) -> tuple[Path, list[WordTiming]]:
    """Synthesize `text` with `edge-tts` and normalize to -16 LUFS."""
    out_wav.parent.mkdir(parents=True, exist_ok=True)
    raw_mp3 = out_wav.with_suffix(".raw.mp3")
    try:
        timings = asyncio.run(_synth_async(text, voice, raw_mp3))
    except Exception:
        if not fallback_voice:
            raise
        timings = asyncio.run(_synth_async(text, fallback_voice, raw_mp3))

    subprocess.run(
        [
            _ffmpeg(), "-y", "-i", str(raw_mp3),
            "-af", "loudnorm=I=-16:TP=-1.5:LRA=11",
            "-ar", "44100", "-ac", "1", str(out_wav),
        ],
        check=True,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )
    raw_mp3.unlink(missing_ok=True)
    return out_wav, timings
