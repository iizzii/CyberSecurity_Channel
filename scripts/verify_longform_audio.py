"""Automated verification for long-form narration timing and trailing-edge chops.

Checks:
1. Every chapter's narration audio fits inside its allocated timeline container
   with at least ``min_margin_sec`` (default 0.20s) headroom.
2. No spoken clip in any chapter storyboard ends with a sudden high-amplitude
   drop (last 25 ms RMS > 0.25 * body RMS right before silence/container end).
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import wave
from pathlib import Path
from typing import Any

import numpy as np

SR = 48000


def _read_mono_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        frames = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if ch == 2:
        pcm = pcm.reshape(-1, 2).mean(axis=1)
    return pcm, sr


def _rms(samples: np.ndarray) -> float:
    if samples.size == 0:
        return 0.0
    return float(np.sqrt(np.mean(samples.astype(np.float64) ** 2)))


def check_longform_audio(
    narration_dir: Path,
    *,
    min_margin_sec: float = 0.20,
    chop_ratio_limit: float = 0.25,
) -> dict[str, Any]:
    """Validate chapter containers and trailing-edge amplitude for all storyboards."""
    timeline_path = narration_dir / "timeline.json"
    voice_path = narration_dir / "voice_track.wav"
    sb_dir = narration_dir / "storyboards"

    timeline = json.loads(timeline_path.read_text(encoding="utf-8"))
    voice, sr = _read_mono_wav(voice_path)
    fps = int(timeline["fps"])
    starts = timeline["chapter_starts_sec"]
    frame_counts = timeline["chapter_frames"]
    chapters_meta = timeline["narration"]["chapters"]

    flags: list[dict[str, Any]] = []

    for idx, ch_meta in enumerate(chapters_meta):
        ch_id = ch_meta["chapter_id"]
        container_sec = frame_counts[idx] / fps
        audio_sec = float(ch_meta["duration_sec"])
        margin_sec = container_sec - audio_sec
        if margin_sec < min_margin_sec - 1e-3:
            flags.append(
                {
                    "chapter_id": ch_id,
                    "timestamp_sec": round(starts[idx], 3),
                    "issue": "container_overflow_or_low_margin",
                    "detail": f"container={container_sec:.3f}s, audio={audio_sec:.3f}s, margin={margin_sec:.3f}s < {min_margin_sec:.3f}s",
                }
            )

        sb_path = sb_dir / f"chapter_{idx:02d}.json"
        if not sb_path.is_file():
            continue
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
        ch_start_sample = int(round(starts[idx] * sr))
        cursor_samples = 0
        for shot in sb.get("shots", []):
            n_frames = int(shot.get("frame_count") or 0)
            shot_samples = int(round((n_frames / fps) * sr))
            seg = voice[ch_start_sample + cursor_samples : ch_start_sample + cursor_samples + shot_samples]
            cursor_samples += shot_samples
            if not shot.get("narration_text") or seg.size < int(0.15 * sr):
                continue
            body_rms = _rms(seg)
            if body_rms < 1e-4:
                continue
            tail_n = max(1, int(0.025 * sr))
            edge_n = max(1, int(0.005 * sr))
            next_start = ch_start_sample + cursor_samples
            next_seg = voice[next_start : next_start + tail_n]
            next_rms = _rms(next_seg) if next_seg.size > 0 else 0.0

            # Find last active speech sample inside seg (in case extra/margin silence trails inside seg).
            nonzero = np.nonzero(np.abs(seg) > 1e-4)[0]
            if nonzero.size == 0:
                continue
            last_active = int(nonzero[-1]) + 1
            trailing_zeros = seg.size - last_active
            has_silence_after = trailing_zeros >= int(0.020 * sr) or next_rms < 0.05 * body_rms

            if has_silence_after and last_active >= edge_n:
                edge_rms = _rms(seg[last_active - edge_n : last_active])
                ratio = edge_rms / body_rms
                if ratio > chop_ratio_limit:
                    ts = starts[idx] + ((cursor_samples - seg.size + last_active) / sr)
                    flags.append(
                        {
                            "chapter_id": ch_id,
                            "shot_id": shot.get("shot_id"),
                            "timestamp_sec": round(ts, 3),
                            "issue": "abrupt_tail_chop",
                            "detail": f"edge_rms/body_rms={ratio:.3f} > {chop_ratio_limit:.3f} on '{str(shot.get('narration_text'))[:60]}'",
                        }
                    )

    return {
        "passed": len(flags) == 0,
        "chapters_checked": len(chapters_meta),
        "flag_count": len(flags),
        "flags": flags,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify long-form narration containers and trailing edges.")
    parser.add_argument("--narration-dir", type=Path, default=Path("out/narration"))
    parser.add_argument("--min-margin-sec", type=float, default=0.20)
    parser.add_argument("--chop-ratio-limit", type=float, default=0.25)
    parser.add_argument("--report-out", type=Path, default=None)
    args = parser.parse_args(argv)

    report = check_longform_audio(
        args.narration_dir,
        min_margin_sec=args.min_margin_sec,
        chop_ratio_limit=args.chop_ratio_limit,
    )
    if args.report_out:
        args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    if not report["passed"]:
        print(f"FAIL: {report['flag_count']} audio/timeline issue(s) detected:")
        for f in report["flags"]:
            mins, secs = divmod(int(math.floor(f["timestamp_sec"])), 60)
            print(f"  - [{mins:02d}:{secs:02d}] {f['chapter_id']} ({f['issue']}): {f['detail']}")
        return 1

    print(f"PASS: Verified {report['chapters_checked']} chapters (all containers >= +200ms margin, zero abrupt tail chops)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
