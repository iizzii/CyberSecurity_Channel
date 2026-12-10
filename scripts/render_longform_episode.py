"""TrapBlock v2 native 16:9 (1920x1080) long-form documentary pipeline (GitHub Actions only).

Stages (each is a CLI sub-command, wired together by ``5_render_longform_episode.yml``):

  1. ``plan``      validate the schema-2.x documentary and emit the parallel chapter matrix.
  2. ``narrate``   voice every chapter with ONE consistent narrator (Gemini TTS, Kokoro fallback),
                   align it with faster-whisper, lay out a frame-quantized global timeline, write one
                   renderer storyboard per chapter, render the cue-based score + SFX + ducking into a
                   single continuous ``master_audio.wav`` (-14 LUFS) and write SRT closed captions.
  3. ``render-chapter``  render one chapter's video only (no audio) with the Three.js + 2D graphics
                   stage; fails on any text overflow and verifies the exact frame count.
  4. ``assemble``  stream-copy concat all chapter videos (frame-exact), mux the master audio, build
                   YouTube chapter timestamps + metadata, a contact sheet, and run the long-form QA gate.
"""

from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.director.longform_schema import (
    LongformDocumentary,
    stiff_phrase_report,
    validate_longform_file,
)

DEFAULT_LONGFORM_FPS = 24
DEFAULT_MIN_LONGFORM_SEC = 485.0
WIDTH_16X9 = 1920
HEIGHT_16X9 = 1080


def _ts(seconds: float) -> str:
    total = max(0, int(seconds + 1e-6))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hours}:{mins:02d}:{secs:02d}" if hours else f"{mins:02d}:{secs:02d}"


def chapter_label(doc: LongformDocumentary, index: int) -> str:
    ch = doc.chapters[index]
    if ch.kind == "intro":
        return ch.chapter_title
    return f"{ch.card_kicker.title() if ch.card_kicker.isupper() else ch.card_kicker}: {ch.chapter_title}"


def build_chapter_lines(doc: LongformDocumentary, chapter_starts: list[float]) -> list[str]:
    """YouTube chapter list (first entry must be 00:00, strictly increasing, >= 10s apart)."""
    lines: list[str] = []
    last = -999.0
    for idx, start in enumerate(chapter_starts):
        start = 0.0 if idx == 0 else float(start)
        if idx > 0 and start - last < 10.0:
            continue
        lines.append(f"{_ts(start)} {chapter_label(doc, idx)}")
        last = start
    return lines


def build_longform_youtube_metadata(
    doc: LongformDocumentary,
    chapter_starts: list[float],
    *,
    total_duration_sec: float,
    measured_lufs: float = -14.0,
) -> dict[str, Any]:
    """Final upload metadata: description with timestamp chapters inserted before 'Sources:'."""
    chapters_lines = build_chapter_lines(doc, chapter_starts)
    base_desc = doc.description.strip()
    chapters_block = "Chapters:\n" + "\n".join(chapters_lines)
    if "Sources:" in base_desc:
        before, after = base_desc.split("Sources:", 1)
        description = f"{before.rstrip()}\n\n{chapters_block}\n\nSources:{after}"
    else:
        names = ", ".join(dict.fromkeys(s.name for s in doc.sources))
        description = f"{base_desc}\n\n{chapters_block}\n\nSources: {names}"
    threat_levels = [c.threat_level for c in doc.chapters if c.threat_level is not None]
    return {
        "schema_version": "2.0.0",
        "documentary_id": doc.documentary_id,
        "title": doc.title,
        "description": description.strip(),
        "pinned_comment": doc.pinned_comment,
        "tags": list(doc.tags),
        "entity_tags": list(doc.entity_tags),
        "threat_level": max(threat_levels) if threat_levels else None,
        "thumbnail_path": doc.thumbnail_path,
        "chapters": chapters_lines,
        "chapter_count": len(doc.chapters),
        "total_duration_sec": round(total_duration_sec, 2),
        "measured_lufs": round(measured_lufs, 2),
        "assembled_at_utc": datetime.now(tz=UTC).isoformat(),
    }


def _ffprobe_json(path: Path, *args: str) -> dict[str, Any]:
    proc = subprocess.run(
        ["ffprobe", "-v", "error", *args, "-of", "json", str(path)],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout or "{}")


def count_video_frames(path: Path) -> int:
    data = _ffprobe_json(path, "-select_streams", "v:0", "-count_packets", "-show_entries", "stream=nb_read_packets")
    streams = data.get("streams") or [{}]
    return int(streams[0].get("nb_read_packets") or 0)


def probe_duration(path: Path) -> float:
    data = _ffprobe_json(path, "-show_entries", "format=duration")
    return float((data.get("format") or {}).get("duration") or 0.0)


def _write_github_output(pairs: dict[str, str]) -> None:
    target = os.environ.get("GITHUB_OUTPUT")
    if not target:
        return
    with Path(target).open("a", encoding="utf-8") as fh:
        for key, value in pairs.items():
            fh.write(f"{key}={value}\n")


# ---------------------------------------------------------------------------
# plan
# ---------------------------------------------------------------------------


def cmd_plan(args: argparse.Namespace) -> int:
    doc = validate_longform_file(args.input)
    est = doc.estimated_total_duration_sec()
    indices = list(range(len(doc.chapters)))
    plan = {
        "documentary_id": doc.documentary_id,
        "title": doc.title,
        "chapter_count": len(doc.chapters),
        "chapter_indices": indices,
        "total_shots": doc.total_shot_count(),
        "total_words": doc.total_word_count(),
        "estimated_duration_sec": est,
        "style_warnings": stiff_phrase_report(doc),
        "chapters": [
            {
                "index": i,
                "chapter_id": ch.chapter_id,
                "kind": ch.kind,
                "title": ch.chapter_title,
                "threat_level": ch.threat_level,
                "words": ch.word_count(),
                "shots": len(ch.all_shots()),
                "graphics": sum(1 for s in ch.all_shots() if s.graphic is not None),
            }
            for i, ch in enumerate(doc.chapters)
        ],
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")
    if args.github_output:
        _write_github_output(
            {
                "documentary_id": doc.documentary_id,
                "chapter_count": str(len(doc.chapters)),
                "chapters_json": json.dumps(indices),
                "thumbnail_path": doc.thumbnail_path or "",
            }
        )
    print(
        f"OK: Planned '{doc.documentary_id}' ({len(doc.chapters)} chapters, {doc.total_shot_count()} shots, "
        f"{doc.total_word_count()} words, est ~{est:.0f}s / {est / 60:.1f} min)"
    )
    for warn in plan["style_warnings"]:
        print(f"  STYLE WARN: {warn}")
    return 0


# ---------------------------------------------------------------------------
# narrate (voice + timeline + storyboards + master audio + captions)
# ---------------------------------------------------------------------------


def cmd_narrate(args: argparse.Namespace) -> int:
    from src.longform.narration import narrate_documentary, tts_qa_report, write_mono_wav
    from src.longform.timeline import (
        SR,
        build_master_audio,
        build_srt,
        build_storyboards,
        build_timeline,
        caption_cues,
    )

    doc = validate_longform_file(args.input)
    out_dir: Path = args.out_dir
    sb_dir = out_dir / "storyboards"
    sb_dir.mkdir(parents=True, exist_ok=True)

    narrations, report = narrate_documentary(
        doc,
        work_dir=out_dir / "takes",
        engine_override=args.engine if args.engine != "config" else None,
        pronunciation_path=args.pronunciation,
        kokoro_models_dir=args.kokoro_models,
        tts_cache_dir=args.tts_cache,
    )
    # Pre-assembly TTS sanity gate: hallucinated / dropped speech never reaches the master.
    tts_issues = tts_qa_report(doc, narrations)
    if tts_issues and report.get("engine") != "kokoro":
        print(f"  TTS QA: {len(tts_issues)} issue(s) with {report.get('engine')} -> re-narrating with Kokoro: {tts_issues[:3]}")
        narrations, report = narrate_documentary(
            doc,
            work_dir=out_dir / "takes_kokoro",
            engine_override="kokoro",
            pronunciation_path=args.pronunciation,
            kokoro_models_dir=args.kokoro_models,
            tts_cache_dir=args.tts_cache,
        )
        report.setdefault("notes", []).append(f"TTS QA forced Kokoro: {tts_issues[:3]}")
        tts_issues = tts_qa_report(doc, narrations)
    if tts_issues:
        raise RuntimeError(f"TTS QA gate failed: {tts_issues}")
    report["tts_qa"] = "PASS"
    segments, voice = build_timeline(doc, narrations, args.fps)
    write_mono_wav(out_dir / "voice_track.wav", voice)

    storyboards = build_storyboards(doc, segments, args.fps)
    for idx, sb in enumerate(storyboards):
        (sb_dir / f"chapter_{idx:02d}.json").write_text(json.dumps(sb, indent=2) + "\n", encoding="utf-8")

    cues = caption_cues(segments)
    (out_dir / "captions.srt").write_text(build_srt(cues), encoding="utf-8")

    mix = build_master_audio(doc, segments, voice, out_dir, audio_bank_dir=args.audio_bank)

    total_samples = segments[-1].end
    timeline = {
        "documentary_id": doc.documentary_id,
        "fps": args.fps,
        "total_samples": total_samples,
        "total_frames": total_samples // (SR // args.fps),
        "total_duration_sec": round(total_samples / SR, 6),
        "chapter_starts_sec": [round(seg.start / SR, 6) for seg in segments],
        "chapter_frames": [seg.frame_count(args.fps) for seg in segments],
        "narration": {
            **report,
            "chapters": [
                {
                    "chapter_id": doc.chapters[i].chapter_id,
                    "engine": n.engine,
                    "voice": n.voice,
                    "coverage": round(n.coverage, 4),
                    "attempts": n.attempts,
                    "leak_trimmed_sec": n.leak_trimmed_sec,
                    "duration_sec": round(n.duration, 3),
                    "notes": n.notes[-4:],
                }
                for i, n in enumerate(narrations)
            ],
        },
        "mix": mix,
        "caption_cues": len(cues),
    }
    (out_dir / "timeline.json").write_text(json.dumps(timeline, indent=2) + "\n", encoding="utf-8")
    print(
        f"OK: Narrated '{doc.documentary_id}' with {report.get('engine')} ({report.get('voice')}) -> "
        f"{timeline['total_duration_sec']:.1f}s / {timeline['total_frames']} frames, "
        f"{mix['measured_lufs']} LUFS, {len(cues)} caption cues"
    )
    for note in report.get("notes", []):
        print(f"  NOTE: {note}")
    return 0


# ---------------------------------------------------------------------------
# render-chapter (video only)
# ---------------------------------------------------------------------------


def cmd_render_chapter(args: argparse.Namespace) -> int:
    sb_path: Path = args.storyboard
    storyboard = json.loads(sb_path.read_text(encoding="utf-8"))
    expected = int(storyboard.get("total_frames") or 0)
    fps = int(storyboard.get("fps") or args.fps)
    if expected <= 0:
        raise ValueError(f"Storyboard {sb_path} has no total_frames.")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    cmd = [
        "node",
        "three_stage/render_video.mjs",
        "--input",
        str(sb_path.resolve()),
        "--output",
        str(args.output.resolve()),
        "--mode",
        "longform",
        "--width",
        str(WIDTH_16X9),
        "--height",
        str(HEIGHT_16X9),
        "--fps",
        str(fps),
        "--no-audio",
        "--brand",
        str(args.brand.resolve()),
    ]
    if args.snapshot_dir:
        cmd += ["--snapshot-dir", str(args.snapshot_dir.resolve())]
    if args.stats_out:
        cmd += ["--stats-out", str(args.stats_out.resolve())]
    subprocess.run(cmd, cwd=str(args.renderer_dir), check=True)
    got = count_video_frames(args.output)
    if got != expected:
        raise RuntimeError(f"Frame count mismatch for {args.output}: rendered {got}, expected {expected}.")
    print(f"OK: Rendered chapter video {args.output} ({got} frames @ {fps} fps, video only)")
    return 0


# ---------------------------------------------------------------------------
# assemble
# ---------------------------------------------------------------------------


def _contact_sheet(video: Path, out_jpg: Path, duration: float) -> None:
    interval = max(duration / 30.0, 1.0)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(video),
            "-vf",
            f"fps=1/{interval:.3f},scale=384:-2,tile=5x6:padding=4:margin=4",
            "-frames:v",
            "1",
            "-q:v",
            "4",
            str(out_jpg),
        ],
        check=True,
    )


def cmd_assemble(args: argparse.Namespace) -> int:
    from src.audio.mixer import _apply_two_pass_loudnorm
    from src.qa.validator import run_longform_qa_gate

    doc = validate_longform_file(args.input)
    timeline = json.loads((args.narration_dir / "timeline.json").read_text(encoding="utf-8"))
    master_audio = args.narration_dir / "master_audio.wav"
    if not master_audio.is_file():
        raise FileNotFoundError(f"Missing master audio: {master_audio}")
    work = args.work_dir
    work.mkdir(parents=True, exist_ok=True)

    parts: list[Path] = []
    for idx, expected in enumerate(timeline["chapter_frames"]):
        mp4 = args.chapters_dir / f"chapter_{idx:02d}.mp4"
        if not mp4.is_file():
            raise FileNotFoundError(f"Missing rendered chapter video: {mp4}")
        got = count_video_frames(mp4)
        if got != int(expected):
            raise RuntimeError(f"{mp4.name}: {got} frames, timeline expects {expected}.")
        parts.append(mp4)

    concat_list = work / "concat_list.txt"
    concat_list.write_text("".join(f"file '{p.resolve()}'\n" for p in parts), encoding="utf-8")
    video_only = work / "video_only.mp4"
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-f", "concat", "-safe", "0",
         "-i", str(concat_list), "-c", "copy", str(video_only)],
        check=True,
    )
    total_frames = count_video_frames(video_only)
    if total_frames != int(timeline["total_frames"]):
        raise RuntimeError(f"Concatenated video has {total_frames} frames, expected {timeline['total_frames']}.")

    # Guarantee >= 2.5 dB true-peak headroom before lossy AAC encoding so inter-sample
    # overshoot on sharp SFX transients never trips the -0.5 dBTP broadcast QA ceiling.
    limited_audio = work / "master_audio_aac_safe.wav"
    loud = _apply_two_pass_loudnorm(master_audio, limited_audio, target_lufs=-14.0, true_peak=-3.0)

    args.output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        ["ffmpeg", "-y", "-hide_banner", "-loglevel", "error", "-i", str(video_only), "-i", str(limited_audio),
         "-map", "0:v:0", "-map", "1:a:0", "-c:v", "copy",
         "-af", "alimiter=level=disabled:limit=0.708:attack=2:release=40",
         "-c:a", "aac", "-b:a", "256k", "-ar", "48000",
         "-ac", "2", "-movflags", "+faststart", str(args.output)],
        check=True,
    )
    duration = probe_duration(args.output)

    meta = build_longform_youtube_metadata(
        doc,
        list(timeline["chapter_starts_sec"]),
        total_duration_sec=duration,
        measured_lufs=float(loud.get("input_i", timeline.get("mix", {}).get("measured_lufs", -14.0))),
    )
    meta["narration_engine"] = timeline.get("narration", {}).get("engine")
    meta["narration_voice"] = timeline.get("narration", {}).get("voice")
    captions = args.narration_dir / "captions.srt"
    meta["captions_path"] = str(captions) if captions.is_file() else None
    args.metadata_out.parent.mkdir(parents=True, exist_ok=True)
    args.metadata_out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    if args.contact_sheet:
        _contact_sheet(args.output, args.contact_sheet, duration)

    qa_path = args.qa_report_out or (work / "longform_qa_report.json")
    qa = run_longform_qa_gate(
        video_path=args.output,
        metadata=meta,
        brand_path=args.brand,
        report_out=qa_path,
        min_duration_sec=args.min_duration,
    )
    if not qa["passed"]:
        raise RuntimeError(f"Long-form QA Gate FAILED for {args.output}. See {qa_path}.")
    print(
        f"OK: Assembled {args.output} ({duration:.1f}s / {duration / 60:.2f} min, {total_frames} frames, "
        f"{meta['measured_lufs']:.2f} LUFS, {qa['checks_passed']}/{qa['checks_total']} QA PASS)"
    )
    for line in meta["chapters"]:
        print(f"  {line}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TrapBlock v2 16:9 long-form documentary pipeline.")
    sub = parser.add_subparsers(dest="command", required=True)

    p = sub.add_parser("plan", help="Validate documentary JSON and emit chapter matrix.")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out", type=Path, default=None)
    p.add_argument("--github-output", action="store_true")
    p.set_defaults(func=cmd_plan)

    p = sub.add_parser("narrate", help="Voice, timeline, storyboards, master audio and captions.")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--out-dir", type=Path, required=True)
    p.add_argument("--fps", type=int, default=DEFAULT_LONGFORM_FPS)
    p.add_argument("--engine", choices=["config", "auto", "gemini", "kokoro"], default="config")
    p.add_argument("--pronunciation", type=Path, default=Path("config/pronunciation.json"))
    p.add_argument("--audio-bank", type=Path, default=Path("assets/audio"))
    p.add_argument("--kokoro-models", type=Path, default=Path("models/kokoro"))
    p.add_argument("--tts-cache", type=Path, default=None)
    p.set_defaults(func=cmd_narrate)

    p = sub.add_parser("render-chapter", help="Render one chapter storyboard to a video-only MP4.")
    p.add_argument("--storyboard", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--fps", type=int, default=DEFAULT_LONGFORM_FPS)
    p.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    p.add_argument("--renderer-dir", type=Path, default=Path("renderer"))
    p.add_argument("--snapshot-dir", type=Path, default=None)
    p.add_argument("--stats-out", type=Path, default=None)
    p.set_defaults(func=cmd_render_chapter)

    p = sub.add_parser("assemble", help="Concat chapters, mux master audio, metadata and QA gate.")
    p.add_argument("--input", type=Path, required=True)
    p.add_argument("--narration-dir", type=Path, required=True)
    p.add_argument("--chapters-dir", type=Path, required=True)
    p.add_argument("--work-dir", type=Path, required=True)
    p.add_argument("--output", type=Path, required=True)
    p.add_argument("--metadata-out", type=Path, required=True)
    p.add_argument("--qa-report-out", type=Path, default=None)
    p.add_argument("--contact-sheet", type=Path, default=None)
    p.add_argument("--min-duration", type=float, default=DEFAULT_MIN_LONGFORM_SEC)
    p.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    p.set_defaults(func=cmd_assemble)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
