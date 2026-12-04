"""Verify Phase 2 rendered MP4, stats JSON, and all 12 mini-set PNGs via ffprobe/ffmpeg + NumPy."""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

import numpy as np

from src.director.schema import SetId


def _ffprobe_json(media_path: Path) -> dict[str, object]:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _decode_rgb_frames(media_path: Path, width: int, height: int, *, vf: str | None = None) -> np.ndarray:
    cmd = ["ffmpeg", "-v", "error", "-i", str(media_path)]
    if vf:
        cmd.extend(["-vf", vf])
    cmd.extend(["-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"])
    proc = subprocess.run(cmd, capture_output=True, check=True)
    frame_bytes = width * height * 3
    total = len(proc.stdout)
    if total == 0 or total % frame_bytes != 0:
        raise RuntimeError(
            f"Unexpected raw RGB byte length {total} for {media_path} ({width}x{height})."
        )
    count = total // frame_bytes
    return np.frombuffer(proc.stdout, dtype=np.uint8).reshape((count, height, width, 3))


def verify_smoke_video(mp4_path: Path, stats_path: Path, expected_w: int, expected_h: int) -> None:
    if not mp4_path.is_file():
        raise AssertionError(f"Missing smoke MP4: {mp4_path}")
    size = mp4_path.stat().st_size
    if size < 20_000:
        raise AssertionError(f"Smoke MP4 suspiciously small: {size} bytes")

    probe = _ffprobe_json(mp4_path)
    streams = probe.get("streams", [])
    v_stream = next((s for s in streams if s.get("codec_type") == "video"), None)
    a_stream = next((s for s in streams if s.get("codec_type") == "audio"), None)
    if not v_stream:
        raise AssertionError("No video stream found in smoke MP4.")
    if not a_stream:
        raise AssertionError("No audio stream found in smoke MP4.")

    assert v_stream["codec_name"] == "h264", f"Expected h264, got {v_stream['codec_name']}"
    assert v_stream["pix_fmt"] == "yuv420p", f"Expected yuv420p, got {v_stream['pix_fmt']}"
    assert int(v_stream["width"]) == expected_w, f"Width mismatch: {v_stream['width']} != {expected_w}"
    assert int(v_stream["height"]) == expected_h, f"Height mismatch: {v_stream['height']} != {expected_h}"

    duration = float(probe["format"]["duration"])  # type: ignore[index]
    assert 4.8 <= duration <= 6.2, f"Expected ~5.4s smoke duration, got {duration:.3f}s"

    assert int(a_stream["channels"]) == 2, f"Expected stereo audio, got {a_stream['channels']}ch"
    assert int(a_stream["sample_rate"]) == 48_000, f"Expected 48kHz audio, got {a_stream['sample_rate']}"

    stats = json.loads(stats_path.read_text(encoding="utf-8"))
    assert stats["errors"] == [], f"Browser errors recorded: {stats['errors']}"
    assert stats["available_sets_count"] == 12
    assert stats["loaded_fonts"] >= 4, f"Expected >= 4 loaded fonts, got {stats['loaded_fonts']}"
    assert stats["total_frames"] >= 75

    frames = _decode_rgb_frames(mp4_path, expected_w, expected_h, vf="fps=2")
    assert frames.shape[0] >= 8, f"Expected >= 8 sampled frames, got {frames.shape[0]}"
    stds = [float(f.astype(np.float32).std()) for f in frames]
    means = [float(f.astype(np.float32).mean()) for f in frames]
    diffs = [
        float(np.abs(frames[i].astype(np.float32) - frames[i - 1].astype(np.float32)).mean())
        for i in range(1, frames.shape[0])
    ]
    min_std = min(stds)
    min_mean = min(means)
    max_diff = max(diffs)
    active_diffs = sum(1 for d in diffs if d >= 0.8)
    assert min_std >= 18.0, f"Detected flat/blank frame (min std={min_std:.2f})"
    assert min_mean >= 12.0, f"Detected near-black frame (min mean={min_mean:.2f})"
    assert max_diff >= 10.0, f"Expected visible shot transitions (max diff={max_diff:.2f})"
    assert active_diffs >= len(diffs) - 1, f"Too many static frames (diffs={diffs})"

    print(
        f"OK: Smoke MP4 verified ({expected_w}x{expected_h}, {duration:.2f}s, {size:,} bytes, "
        f"{stats['effective_fps']} render fps, min_std={min_std:.1f}, max_diff={max_diff:.1f}, "
        f"loaded_fonts={stats['loaded_fonts']}, audio={stats['audio_mode']})"
    )


def verify_set_gallery(
    sets_dir: Path,
    grid_path: Path,
    landscape_path: Path,
    w: int,
    h: int,
) -> None:
    expected_ids = [s.value for s in SetId]
    rendered_arrays: dict[str, np.ndarray] = {}

    for set_id in expected_ids:
        matches = list(sets_dir.glob(f"set_*_{set_id}.png"))
        assert len(matches) == 1, f"Expected 1 PNG for set '{set_id}', found {matches}"
        arr = _decode_rgb_frames(matches[0], w, h)[0].astype(np.float32)
        std = float(arr.std())
        mean = float(arr.mean())
        assert std >= 18.0, f"Set '{set_id}' looks flat/blank (std={std:.2f})"
        assert mean >= 12.0, f"Set '{set_id}' looks near-black (mean={mean:.2f})"
        rendered_arrays[set_id] = arr

    # Confirm every pair of the 12 sets is visually distinct
    names = sorted(rendered_arrays)
    min_pair_diff = 999.0
    for i, name_a in enumerate(names):
        for name_b in names[i + 1 :]:
            diff = float(np.abs(rendered_arrays[name_a] - rendered_arrays[name_b]).mean())
            if diff < min_pair_diff:
                min_pair_diff = diff
            assert diff >= 6.0, f"Sets '{name_a}' and '{name_b}' look too similar (diff={diff:.2f})"

    assert grid_path.is_file() and grid_path.stat().st_size > 80_000, f"Invalid gallery grid: {grid_path}"
    assert landscape_path.is_file(), f"Missing 16:9 check frame: {landscape_path}"
    land_arr = _decode_rgb_frames(landscape_path, 1280, 720)[0].astype(np.float32)
    assert float(land_arr.std()) >= 18.0, "16:9 landscape frame looks flat/blank."

    print(
        f"OK: Verified all 12 mini-sets (min pairwise diff={min_pair_diff:.1f}), "
        f"4x3 gallery ({grid_path.stat().st_size:,} bytes), and 16:9 landscape frame."
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Verify Phase 2 smoke MP4 and 12-set gallery outputs.")
    parser.add_argument("--mp4", type=Path, required=True)
    parser.add_argument("--stats", type=Path, required=True)
    parser.add_argument("--sets-dir", type=Path, required=True)
    parser.add_argument("--grid", type=Path, required=True)
    parser.add_argument("--landscape", type=Path, required=True)
    parser.add_argument("--width", type=int, default=360)
    parser.add_argument("--height", type=int, default=640)
    args = parser.parse_args(argv)

    verify_smoke_video(args.mp4, args.stats, args.width, args.height)
    verify_set_gallery(args.sets_dir, args.grid, args.landscape, args.width, args.height)
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except AssertionError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
