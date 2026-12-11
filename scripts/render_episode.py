"""End-to-end TrapBlock episode renderer and QA gate orchestrator.

Pipeline stages (100% Linux CPU / GitHub Actions friendly):
  1. Validate Director JSON via Pydantic v2.
  2. Ensure procedural CC0 SFX & BGM bank exists in ``assets/audio/``.
  3. Synthesize locked single-voice narration via ``kokoro-onnx`` (``tts_kokoro.py``).
  4. Align word-level timestamps via ``faster-whisper`` and generate scaled kinetic
     ASS captions strictly inside 9:16 safe margins (``captions.py``).
  5. Mix stereo broadcast audio (ducked multi-mood BGM, ``record_scratch`` 0.6s
     music mute, sample-accurate SFX, two-pass ``-14 LUFS`` ``loudnorm``).
  6. Render deterministic Three.js blocky 3D video via Playwright SwiftShader + FFmpeg.
  7. Burn kinetic ASS captions using vendored OFL fonts (``-c:a copy`` preserves LUFS).
  8. Execute the pre-export QA gate (6 core checks + brand style gates, ``src/qa/validator.py``),
     blocking on failure.

Before stage 3 the brand style normalizer (``src/director/style.py``) locks the host, selects the
black & red attacker archetype and runs the pre-render style gates.
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path

from src.audio.captions import generate_captions
from src.audio.generate_sfx_bank import generate_bank, verify_bank
from src.audio.mixer import mix_episode_audio
from src.audio.tts_kokoro import synthesize_episode
from src.director.schema import validate_episode_file
from src.director.style import HOST_ID, style_episode_file
from src.qa.validator import run_qa_gate

MODE_SPECS: dict[str, tuple[int, int, int]] = {
    "smoke": (360, 640, 15),
    "preview": (360, 640, 15),
    "hd_preview": (540, 960, 24),
    "shorts": (1080, 1920, 30),
    "longform": (1920, 1080, 30),
}


def _escape_ffmpeg_filter_path(path: Path) -> str:
    """Escape path characters recognized by FFmpeg libavfilter option parser."""
    s = str(path.resolve())
    return s.replace("\\", r"\\").replace(":", r"\:").replace("'", r"\'")


def burn_ass_captions(
    raw_video: Path,
    ass_path: Path,
    fonts_dir: Path,
    output_video: Path,
    *,
    crf: int = 20,
    fps: int | None = None,
) -> None:
    """Burn kinetic ASS captions into ``raw_video`` while stream-copying master AAC audio."""
    output_video.parent.mkdir(parents=True, exist_ok=True)
    ass_esc = _escape_ffmpeg_filter_path(ass_path)
    fonts_esc = _escape_ffmpeg_filter_path(fonts_dir)
    vf = f"ass=filename='{ass_esc}':fontsdir='{fonts_esc}'"

    cmd = [
        "ffmpeg",
        "-y",
        "-hide_banner",
        "-loglevel",
        "error",
        "-i",
        str(raw_video),
        "-vf",
        vf,
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-level:v",
        "4.1",
        "-preset",
        "veryfast",
        "-crf",
        str(crf),
        "-pix_fmt",
        "yuv420p",
        "-color_range",
        "tv",
        "-colorspace",
        "bt709",
        "-color_primaries",
        "bt709",
        "-color_trc",
        "bt709",
        "-video_track_timescale",
        "90000",
    ]
    if fps is not None:
        cmd.extend(["-r", str(fps)])
    cmd.extend(
        [
            "-c:a",
            "copy",
            "-movflags",
            "+faststart",
            str(output_video),
        ]
    )
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(f"FFmpeg ASS caption burn-in failed ({proc.returncode}):\n{proc.stderr}")


def render_episode(
    *,
    episode_path: Path,
    output_path: Path,
    work_dir: Path,
    mode: str = "preview",
    width: int | None = None,
    height: int | None = None,
    fps: int | None = None,
    brand_path: Path = Path("config/brand.json"),
    pronunciation_path: Path = Path("config/pronunciation.json"),
    audio_bank_dir: Path = Path("assets/audio"),
    fonts_dir: Path = Path("assets/fonts"),
    kokoro_models_dir: Path = Path("models/kokoro"),
    whisper_model: str = "base.en",
    reuse_audio_dir: Path | None = None,
    speed_override: float | None = None,
    chapter_label: str | None = None,
    min_duration_sec: float | None = None,
    max_duration_sec: float | None = None,
    skip_qa: bool = False,
    smoke: bool = False,
    notify_telegram_on_qa_fail: bool = False,
    snapshot_dir: Path | None = None,
) -> dict[str, object]:
    if mode not in MODE_SPECS:
        raise ValueError(f"Unknown mode {mode!r}. Expected one of: {sorted(MODE_SPECS)}")
    preset_w, preset_h, preset_fps = MODE_SPECS[mode]
    out_w = width or preset_w
    out_h = height or preset_h
    out_fps = fps or preset_fps

    validate_episode_file(episode_path, smoke=smoke)
    work_dir.mkdir(parents=True, exist_ok=True)

    # Brand style pre-render gates: lock HOST_WHITE_INVESTIGATOR, pick the black & red attacker
    # archetype, upgrade message screens to the 2D phone component and verify safe zones / outro.
    styled_episode = work_dir / "styled_episode.json"
    style_result = style_episode_file(
        episode_path,
        styled_episode,
        smoke=smoke,
        aspect="16x9" if out_w > out_h else "9x16",
    )
    for note in style_result["notes"]:
        print(f"STYLE: {note}")
    if style_result["issues"]:
        joined = "\n".join(f"  - {issue}" for issue in style_result["issues"])
        raise RuntimeError(f"Brand style pre-render QA gate failed for {episode_path}:\n{joined}")
    print(
        f"OK: Brand style gates passed (host={HOST_ID}, attacker={style_result['scammer_persona']}) "
        f"-> {styled_episode}"
    )
    episode_path = styled_episode

    # Ensure procedural CC0 SFX/BGM audio bank exists
    if verify_bank(audio_bank_dir):
        generate_bank(audio_bank_dir)

    audio_dir = reuse_audio_dir.resolve() if reuse_audio_dir else (work_dir / "audio").resolve()
    audio_dir.mkdir(parents=True, exist_ok=True)

    timed_episode = audio_dir / "timed_episode.json"
    tts_manifest = audio_dir / "tts_manifest.json"
    narration_wav = audio_dir / "narration.wav"
    master_mix = audio_dir / "master_mix.wav"
    existing_captions_json = audio_dir / "captions.json"

    if not (reuse_audio_dir and timed_episode.is_file() and tts_manifest.is_file() and master_mix.is_file()):
        synthesize_episode(
            episode_path,
            audio_dir,
            brand_path=brand_path,
            pronunciation_path=pronunciation_path,
            models_dir=kokoro_models_dir,
            speed_override=speed_override,
            smoke=smoke,
        )
        mix_episode_audio(
            timed_episode,
            tts_manifest,
            audio_bank_dir,
            audio_dir,
            brand_path=brand_path,
        )
    else:
        print(f"Reusing existing TTS + broadcast mix from {audio_dir}")

    cap_dir = work_dir / f"captions_{out_w}x{out_h}"
    cap_result = generate_captions(
        tts_manifest,
        cap_dir,
        brand_path=brand_path,
        width=out_w,
        height=out_h,
        whisper_model=whisper_model,
        reuse_captions_json=existing_captions_json if (reuse_audio_dir and existing_captions_json.is_file()) else None,
    )
    captions_json = Path(str(cap_result["captions_json_path"]))
    ass_path = Path(str(cap_result["ass_path"]))

    # Save canonical captions.json into audio_dir so subsequent resolution renders can reuse it
    if not existing_captions_json.is_file():
        existing_captions_json.write_text(captions_json.read_text(encoding="utf-8"), encoding="utf-8")

    raw_video = work_dir / f"raw_{out_w}x{out_h}_{out_fps}fps.mp4"
    render_stats = work_dir / f"render_stats_{out_w}x{out_h}.json"
    jpeg_quality = 88 if out_w >= 1080 else 92

    cmd = [
        "node",
        "renderer/three_stage/render_video.mjs",
        "--input",
        str(timed_episode),
        "--output",
        str(raw_video),
        "--brand",
        str(brand_path),
        "--mode",
        mode,
        "--width",
        str(out_w),
        "--height",
        str(out_h),
        "--fps",
        str(out_fps),
        "--quality",
        str(jpeg_quality),
        "--audio",
        str(master_mix),
        "--stats-out",
        str(render_stats),
    ]
    if chapter_label:
        cmd.extend(["--chapter-label", chapter_label])
    if snapshot_dir is not None:
        cmd.extend(["--snapshot-dir", str(snapshot_dir)])
    subprocess.run(cmd, check=True)

    crf = 21 if out_w >= 1080 else 20
    burn_ass_captions(raw_video, ass_path, fonts_dir, output_path, crf=crf, fps=out_fps)
    print(f"OK: Burned kinetic ASS captions -> {output_path} ({output_path.stat().st_size:,} bytes)")

    qa_report_path = work_dir / f"qa_report_{out_w}x{out_h}.json"
    qa_report: dict[str, object] = {"passed": True, "skipped": True}
    if not skip_qa:
        brand_data = json.loads(brand_path.read_text(encoding="utf-8"))
        shorts_cfg = brand_data.get("video", {}).get("shorts", {})
        min_dur = (
            float(min_duration_sec)
            if min_duration_sec is not None
            else (2.0 if smoke else float(shorts_cfg.get("min_duration_sec", 35.0)))
        )
        max_dur = (
            float(max_duration_sec)
            if max_duration_sec is not None
            else (30.0 if smoke else float(shorts_cfg.get("max_duration_sec", 58.0)))
        )
        qa_report = run_qa_gate(
            video_path=output_path,
            episode_path=timed_episode,
            captions_json_path=captions_json,
            ass_path=ass_path,
            narration_wav=narration_wav,
            brand_path=brand_path,
            report_out=qa_report_path,
            min_duration_sec=min_dur,
            max_duration_sec=max_dur,
            smoke=smoke,
            notify_telegram_on_fail=notify_telegram_on_qa_fail,
        )
        if not qa_report["passed"]:
            raise RuntimeError(f"QA gate failed for {output_path}. See {qa_report_path}.")

    return {
        "output": str(output_path),
        "audio_dir": str(audio_dir),
        "render_stats": str(render_stats),
        "qa_report": str(qa_report_path),
        "qa_passed": qa_report["passed"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Render a complete TrapBlock episode with TTS, captions, mix & QA.")
    parser.add_argument("--input", type=Path, required=True, help="Director JSON episode path.")
    parser.add_argument("--output", type=Path, required=True, help="Final output MP4 path.")
    parser.add_argument("--work-dir", type=Path, required=True, help="Intermediate working directory.")
    parser.add_argument("--mode", choices=sorted(MODE_SPECS), default="preview")
    parser.add_argument("--width", type=int, default=None)
    parser.add_argument("--height", type=int, default=None)
    parser.add_argument("--fps", type=int, default=None)
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    parser.add_argument("--pronunciation", type=Path, default=Path("config/pronunciation.json"))
    parser.add_argument("--audio-bank", type=Path, default=Path("assets/audio"))
    parser.add_argument("--fonts-dir", type=Path, default=Path("assets/fonts"))
    parser.add_argument("--kokoro-models", type=Path, default=Path("models/kokoro"))
    parser.add_argument("--whisper-model", type=str, default="base.en")
    parser.add_argument("--reuse-audio-dir", type=Path, default=None)
    parser.add_argument("--skip-qa", action="store_true")
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--notify-telegram-on-qa-fail", action="store_true")
    parser.add_argument("--snapshot-dir", type=Path, default=None, help="Save one mid-shot frame per shot here.")
    args = parser.parse_args(argv)

    render_episode(
        episode_path=args.input,
        output_path=args.output,
        work_dir=args.work_dir,
        mode=args.mode,
        width=args.width,
        height=args.height,
        fps=args.fps,
        brand_path=args.brand,
        pronunciation_path=args.pronunciation,
        audio_bank_dir=args.audio_bank,
        fonts_dir=args.fonts_dir,
        kokoro_models_dir=args.kokoro_models,
        whisper_model=args.whisper_model,
        reuse_audio_dir=args.reuse_audio_dir,
        skip_qa=args.skip_qa,
        smoke=args.smoke,
        notify_telegram_on_qa_fail=args.notify_telegram_on_qa_fail,
        snapshot_dir=args.snapshot_dir,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
