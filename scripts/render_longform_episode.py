"""Native 16:9 (1920x1080) multi-chapter YouTube long-form documentary renderer & assembler.

Designed for 100% remote parallel execution on GitHub Actions (``ubuntu-latest``):
  1. ``plan`` — validates the ``LongformDocumentary`` JSON and emits the parallel chapter
     matrix indices into ``GITHUB_OUTPUT`` so all chapters render concurrently.
  2. ``render-chapter`` — renders one chapter natively in 16:9 (1920x1080 @ 24/30fps) with
     Kokoro ONNX narration, faster-whisper 16:9 lower-third captions, Three.js blocky 3D
     cinematography, chapter HUD pill + top progress hairline, and per-chapter QA gate.
  3. ``assemble`` — renders animated 16:9 chapter title cards + end-screen outro slate with
     CC0 SFX/BGM transitions, stitches all segments cleanly, applies two-pass ``-14.0 LUFS``
     EBU R128 loudness normalization, generates frame-accurate YouTube timestamp chapters
     (``00:00 ...``), and enforces the Long-Form QA Gate (``>= 485s`` / >8 min, 1920x1080).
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

from scripts.compile_longform import (
    HEIGHT_16X9,
    WIDTH_16X9,
    _escape_drawtext,
    _probe_duration,
    _wrap_for_panel,
    format_timestamp,
)
from scripts.render_episode import render_episode
from src.audio.generate_sfx_bank import generate_bank, verify_bank
from src.audio.mixer import _apply_two_pass_loudnorm
from src.director.longform_schema import (
    LongformChapter,
    LongformDocumentary,
    validate_longform_file,
)
from src.qa.validator import run_longform_qa_gate

DEFAULT_LONGFORM_FPS = 24
DEFAULT_MIN_LONGFORM_SEC = 485.0


def build_longform_youtube_metadata(
    doc: LongformDocumentary,
    chapter_entries: list[dict[str, Any]],
    *,
    measured_lufs: float = -14.0,
) -> dict[str, Any]:
    """Assemble final YouTube metadata JSON with exact timestamp chapters & plain-text Sources."""
    cursor = 0.0
    chapters_lines: list[str] = []

    for entry in chapter_entries:
        title = str(entry["chapter_title"]).strip()
        kicker = str(entry.get("card_kicker") or "").strip()
        card_dur = float(entry.get("card_duration_sec") or 0.0)
        ch_dur = float(entry["chapter_duration_sec"])
        label = f"{kicker}: {title}" if kicker and entry.get("show_title_card") else title
        chapters_lines.append(f"{format_timestamp(cursor)} {label}")
        cursor += card_dur + ch_dur

    outro_dur = float(chapter_entries[-1].get("outro_duration_sec", 0.0)) if chapter_entries else 0.0
    total_dur = round(cursor + outro_dur, 2)

    base_desc = doc.description.strip()
    chapters_block = "Chapters:\n" + "\n".join(chapters_lines)
    if "Sources:" in base_desc:
        before_sources, after_sources = base_desc.split("Sources:", 1)
        full_description = f"{before_sources.rstrip()}\n\n{chapters_block}\n\nSources:{after_sources}"
    else:
        source_names = ", ".join(dict.fromkeys(s.name for s in doc.sources))
        full_description = f"{base_desc}\n\n{chapters_block}\n\nSources: {source_names}"

    return {
        "schema_version": "1.0.0",
        "documentary_id": doc.documentary_id,
        "title": doc.title,
        "description": full_description.strip(),
        "pinned_comment": doc.pinned_comment,
        "tags": list(doc.tags),
        "entity_tags": list(doc.entity_tags),
        "threat_level": doc.threat_level,
        "thumbnail_path": doc.thumbnail_path,
        "chapters": chapters_lines,
        "chapter_count": len(chapter_entries),
        "total_duration_sec": total_dur,
        "measured_lufs": round(measured_lufs, 2),
        "assembled_at_utc": datetime.now(tz=UTC).isoformat(),
    }


def _render_animated_chapter_card(
    out_mp4: Path,
    *,
    chapter: LongformChapter,
    chapter_idx: int,
    total_chapters: int,
    font_bold: Path,
    audio_bank_dir: Path,
    duration_sec: float = 3.5,
    fps: int = DEFAULT_LONGFORM_FPS,
) -> float:
    """Render an animated 1920x1080 chapter title card with moving scanner bars & SFX swell."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    font_esc = str(font_bold.resolve()).replace("\\", r"\\").replace(":", r"\:")
    wrapped_title = _wrap_for_panel(chapter.chapter_title, max_chars=26, max_lines=2)
    wrapped_sub = _wrap_for_panel(chapter.card_subtitle, max_chars=48, max_lines=2)

    d = max(2.0, float(duration_sec))
    fade_out_st = max(0.2, d - 0.18)

    kicker_txt = _escape_drawtext(chapter.card_kicker.upper())
    meta_txt = _escape_drawtext(
        f"TRAPBLOCK DEEP DIVE  |  CHAPTER {chapter_idx:02d} OF {total_chapters:02d}  |  THREAT {chapter.threat_level}/10"
    )
    src_txt = _escape_drawtext(f"VERIFIED ADVISORY: {chapter.source_name.upper()}")

    text_filters = [
        "drawbox=x=120:y=110:w=1680:h=860:color=0x0E1629@0.72:t=fill",
        "drawbox=x=120:y=110:w=1680:h=4:color=0x00E5FF@0.90:t=fill",
        "drawbox=x=120:y=966:w=1680:h=4:color=0xFF2E4C@0.90:t=fill",
        "drawbox=x=710:y=200:w=500:h=72:color=0xFF2E4C@0.96:t=fill",
        (
            f"drawtext=fontfile='{font_esc}':text='{kicker_txt}':"
            "fontcolor=0xFFFFFF:fontsize=42:x=(w-text_w)/2:y=218"
        ),
    ]
    base_y = 330
    for i, line in enumerate(wrapped_title):
        text_filters.append(
            f"drawtext=fontfile='{font_esc}':text='{_escape_drawtext(line)}':"
            f"fontcolor=0xFFFFFF:fontsize=74:x=(w-text_w)/2:y={base_y + i * 94}"
        )
    sub_y = base_y + len(wrapped_title) * 94 + 34
    for i, line in enumerate(wrapped_sub):
        text_filters.append(
            f"drawtext=fontfile='{font_esc}':text='{_escape_drawtext(line)}':"
            f"fontcolor=0xCBD5E1:fontsize=34:x=(w-text_w)/2:y={sub_y + i * 48}"
        )
    text_filters.append(
        f"drawtext=fontfile='{font_esc}':text='{meta_txt}':"
        "fontcolor=0x00E5FF:fontsize=26:x=(w-text_w)/2:y=810"
    )
    text_filters.append(
        f"drawtext=fontfile='{font_esc}':text='{src_txt}':"
        "fontcolor=0xFFE600:fontsize=24:x=(w-text_w)/2:y=865"
    )

    # Video inputs: 0=base navy, 1=sweeping cyber sheen, 2=bottom cyan progress bar, 3=top crimson scanner
    inputs = [
        "-f", "lavfi", "-i", f"color=c=0x0B0F1A:s={WIDTH_16X9}x{HEIGHT_16X9}:r={fps}:d={d:.3f}",
        "-f", "lavfi", "-i", f"color=c=0x25447A:s=360x{HEIGHT_16X9}:r={fps}:d={d:.3f}",
        "-f", "lavfi", "-i", f"color=c=0x00E5FF:s={WIDTH_16X9}x12:r={fps}:d={d:.3f}",
        "-f", "lavfi", "-i", f"color=c=0xFF2E4C:s=420x10:r={fps}:d={d:.3f}",
    ]

    v_filter = (
        f"[0:v][1:v]overlay=x='-360+2640*t/{d:.3f}':y=0:shortest=1[s1];"
        f"[s1]{','.join(text_filters)}[s2];"
        f"[s2][2:v]overlay=x='-1920+1920*t/{d:.3f}':y=1068:shortest=1[s3];"
        f"[s3][3:v]overlay=x='1920-2340*t/{d:.3f}':y=0:shortest=1,"
        f"fade=t=in:st=0:d=0.18,fade=t=out:st={fade_out_st:.3f}:d=0.18,format=yuv420p[vout]"
    )

    # Audio inputs: BGM bed + whoosh + bass_drop (graceful fallback to anullsrc if missing)
    bgm_path = audio_bank_dir / "bgm_tense_pulse.wav"
    whoosh_path = audio_bank_dir / "whoosh.wav"
    bass_path = audio_bank_dir / "bass_drop.wav"
    a_parts: list[str] = []
    a_labels: list[str] = []
    next_idx = 4

    if bgm_path.is_file():
        inputs.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
        a_parts.append(
            f"[{next_idx}:a]atrim=0:{d:.3f},volume=-15dB,"
            f"afade=t=in:st=0:d=0.2,afade=t=out:st={max(0.2, d - 0.3):.3f}:d=0.3,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[abgm]"
        )
        a_labels.append("[abgm]")
        next_idx += 1
    if whoosh_path.is_file():
        inputs.extend(["-i", str(whoosh_path)])
        a_parts.append(
            f"[{next_idx}:a]volume=-8dB,adelay=40|40,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[awh]"
        )
        a_labels.append("[awh]")
        next_idx += 1
    if bass_path.is_file():
        inputs.extend(["-i", str(bass_path)])
        a_parts.append(
            f"[{next_idx}:a]volume=-9dB,adelay=200|200,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[abass]"
        )
        a_labels.append("[abass]")
        next_idx += 1

    if a_labels:
        a_filter = (
            ";".join(a_parts)
            + f";{''.join(a_labels)}amix=inputs={len(a_labels)}:duration=longest:dropout_transition=0:normalize=0,"
            f"alimiter=limit=0.88,atrim=0:{d:.3f},asetpts=PTS-STARTPTS[aout]"
        )
    else:
        inputs.extend(["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={d:.3f}"])
        a_filter = f"[{next_idx}:a]atrim=0:{d:.3f}[aout]"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            f"{v_filter};{a_filter}",
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-level:v",
            "4.1",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-r",
            str(fps),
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
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-t",
            f"{d:.3f}",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        check=True,
    )
    return _probe_duration(out_mp4)


def _render_outro_slate(
    out_mp4: Path,
    *,
    doc: LongformDocumentary,
    font_bold: Path,
    audio_bank_dir: Path,
    duration_sec: float = 5.0,
    fps: int = DEFAULT_LONGFORM_FPS,
) -> float:
    """Render an animated 1920x1080 end-screen outro slate sized for YouTube End Screen cards."""
    out_mp4.parent.mkdir(parents=True, exist_ok=True)
    font_esc = str(font_bold.resolve()).replace("\\", r"\\").replace(":", r"\:")
    d = max(2.0, float(duration_sec))
    fade_out_st = max(0.3, d - 0.30)

    text_filters = [
        "drawbox=x=110:y=95:w=1700:h=890:color=0x0E1629@0.72:t=fill",
        "drawbox=x=110:y=95:w=1700:h=5:color=0x00E676@0.90:t=fill",
        "drawbox=x=110:y=980:w=1700:h=5:color=0x00E5FF@0.90:t=fill",
        "drawbox=x=650:y=155:w=620:h=68:color=0x00E676@0.92:t=fill",
        (
            f"drawtext=fontfile='{font_esc}':text='TRAPBLOCK  |  STAY PROTECTED':"
            "fontcolor=0x0B0F1A:fontsize=34:x=(w-text_w)/2:y=173"
        ),
        (
            f"drawtext=fontfile='{font_esc}':text='SUBSCRIBE FOR REAL SCAMS EXPOSED DAILY':"
            "fontcolor=0xFFFFFF:fontsize=52:x=(w-text_w)/2:y=275"
        ),
        (
            f"drawtext=fontfile='{font_esc}':text='SHARE THIS VIDEO WITH SOMEONE YOU PROTECT':"
            "fontcolor=0xFFE600:fontsize=34:x=(w-text_w)/2:y=360"
        ),
        # Subtle placeholder frames cleanly guiding YouTube End Screen cards in lower half
        "drawbox=x=240:y=465:w=560:h=315:color=0x1E293B@0.65:t=fill",
        "drawbox=x=1120:y=465:w=560:h=315:color=0x1E293B@0.65:t=fill",
        (
            f"drawtext=fontfile='{font_esc}':text='WATCH NEXT ON TRAPBLOCK':"
            "fontcolor=0x00E5FF:fontsize=26:x=318:y=612"
        ),
        (
            f"drawtext=fontfile='{font_esc}':text='DAILY 45-SECOND SCAM ALERTS':"
            "fontcolor=0x00E5FF:fontsize=26:x=1175:y=612"
        ),
        (
            f"drawtext=fontfile='{font_esc}':text='{_escape_drawtext(doc.title[:68].upper())}':"
            "fontcolor=0x94A3B8:fontsize=24:x=(w-text_w)/2:y=875"
        ),
    ]

    inputs = [
        "-f", "lavfi", "-i", f"color=c=0x0B0F1A:s={WIDTH_16X9}x{HEIGHT_16X9}:r={fps}:d={d:.3f}",
        "-f", "lavfi", "-i", f"color=c=0x224678:s=380x{HEIGHT_16X9}:r={fps}:d={d:.3f}",
        "-f", "lavfi", "-i", f"color=c=0x00E5FF:s={WIDTH_16X9}x10:r={fps}:d={d:.3f}",
    ]
    v_filter = (
        f"[0:v][1:v]overlay=x='-380+2680*t/{d:.3f}':y=0:shortest=1[s1];"
        f"[s1]{','.join(text_filters)}[s2];"
        f"[s2][2:v]overlay=x='-1920+1920*t/{d:.3f}':y=1070:shortest=1,"
        f"fade=t=in:st=0:d=0.2,fade=t=out:st={fade_out_st:.3f}:d=0.3,format=yuv420p[vout]"
    )

    bgm_path = audio_bank_dir / "bgm_defense_resolve.wav"
    if bgm_path.is_file():
        inputs.extend(["-stream_loop", "-1", "-i", str(bgm_path)])
        a_filter = (
            f"[3:a]atrim=0:{d:.3f},volume=-14dB,"
            f"afade=t=in:st=0:d=0.25,afade=t=out:st={max(0.3, d - 1.2):.3f}:d=1.2,"
            "aformat=sample_fmts=fltp:sample_rates=48000:channel_layouts=stereo[aout]"
        )
    else:
        inputs.extend(["-f", "lavfi", "-i", f"anullsrc=r=48000:cl=stereo:d={d:.3f}"])
        a_filter = f"[3:a]atrim=0:{d:.3f}[aout]"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            *inputs,
            "-filter_complex",
            f"{v_filter};{a_filter}",
            "-map",
            "[vout]",
            "-map",
            "[aout]",
            "-c:v",
            "libx264",
            "-profile:v",
            "high",
            "-level:v",
            "4.1",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-r",
            str(fps),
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
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-t",
            f"{d:.3f}",
            "-movflags",
            "+faststart",
            str(out_mp4),
        ],
        check=True,
    )
    return _probe_duration(out_mp4)


def cmd_plan(args: argparse.Namespace) -> int:
    doc = validate_longform_file(args.input)
    est_sec = doc.estimated_total_duration_sec()
    indices = list(range(len(doc.chapters)))
    plan = {
        "documentary_id": doc.documentary_id,
        "title": doc.title,
        "thumbnail_path": doc.thumbnail_path,
        "chapter_count": len(doc.chapters),
        "chapter_indices": indices,
        "total_shots": doc.total_shot_count(),
        "total_words": doc.total_word_count(),
        "estimated_duration_sec": est_sec,
        "chapters": [
            {
                "index": idx,
                "chapter_num": ch.chapter_num,
                "chapter_id": ch.chapter_id,
                "chapter_title": ch.chapter_title,
                "word_count": ch.word_count(),
                "shot_count": len(ch.shots),
            }
            for idx, ch in enumerate(doc.chapters)
        ],
    }
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(plan, indent=2) + "\n", encoding="utf-8")

    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
            fh.write(f"documentary_id={doc.documentary_id}\n")
            fh.write(f"chapter_count={len(doc.chapters)}\n")
            fh.write(f"chapters_json={json.dumps(indices)}\n")
            fh.write(f"thumbnail_path={doc.thumbnail_path or ''}\n")

    print(
        f"OK: Planned '{doc.documentary_id}' ({len(doc.chapters)} chapters, "
        f"{doc.total_shot_count()} shots, {doc.total_word_count()} words, est ~{est_sec:.1f}s)"
    )
    return 0


def cmd_render_chapter(args: argparse.Namespace) -> int:
    doc = validate_longform_file(args.input)
    idx = int(args.chapter_index)
    if idx < 0 or idx >= len(doc.chapters):
        raise ValueError(f"chapter_index {idx} out of range 0..{len(doc.chapters) - 1}.")
    chapter = doc.chapters[idx]

    work_dir = args.work_dir
    work_dir.mkdir(parents=True, exist_ok=True)
    storyboard_path = work_dir / f"chapter_{idx:02d}_storyboard.json"
    storyboard_payload = chapter.to_episode_storyboard(doc)
    storyboard_path.write_text(json.dumps(storyboard_payload, indent=2) + "\n", encoding="utf-8")

    result = render_episode(
        episode_path=storyboard_path,
        output_path=args.output,
        work_dir=work_dir / f"work_ch_{idx:02d}",
        mode="longform",
        width=WIDTH_16X9,
        height=HEIGHT_16X9,
        fps=args.fps,
        brand_path=args.brand,
        pronunciation_path=args.pronunciation,
        audio_bank_dir=args.audio_bank,
        fonts_dir=args.fonts_dir,
        kokoro_models_dir=args.kokoro_models,
        whisper_model=args.whisper_model,
        speed_override=doc.speech_speed,
        chapter_label=chapter.hud_chapter_label,
        min_duration_sec=20.0,
        max_duration_sec=150.0,
        skip_qa=args.skip_qa,
    )
    dur_sec = _probe_duration(args.output)
    meta_out = args.meta_out or args.output.with_suffix(".meta.json")
    meta = {
        "index": idx,
        "chapter_num": chapter.chapter_num,
        "chapter_id": chapter.chapter_id,
        "chapter_title": chapter.chapter_title,
        "card_kicker": chapter.card_kicker,
        "card_subtitle": chapter.card_subtitle,
        "show_title_card": chapter.show_title_card,
        "threat_level": chapter.threat_level,
        "source_name": chapter.source_name,
        "video_file": args.output.name,
        "chapter_duration_sec": round(dur_sec, 4),
        "qa_passed": bool(result.get("qa_passed", True)),
    }
    meta_out.parent.mkdir(parents=True, exist_ok=True)
    meta_out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")
    print(f"OK: Chapter {idx:02d} ({chapter.chapter_id}) rendered -> {args.output} ({dur_sec:.2f}s)")
    return 0


def cmd_assemble(args: argparse.Namespace) -> int:
    doc = validate_longform_file(args.input)
    font_bold = args.fonts_dir / "Montserrat-ExtraBold.ttf"
    if not font_bold.is_file():
        raise FileNotFoundError(f"Vendored font missing: {font_bold}")

    if verify_bank(args.audio_bank):
        generate_bank(args.audio_bank)

    work_dir = args.work_dir
    work_dir.mkdir(parents=True, exist_ok=True)

    segments: list[Path] = []
    entries: list[dict[str, Any]] = []
    titled_chapters = sum(1 for c in doc.chapters if c.show_title_card)
    card_seq = 0

    for idx, chapter in enumerate(doc.chapters):
        ch_mp4 = args.chapters_dir / f"chapter_{idx:02d}.mp4"
        if not ch_mp4.is_file():
            raise FileNotFoundError(f"Missing rendered chapter video: {ch_mp4}")

        card_dur = 0.0
        if chapter.show_title_card:
            card_seq += 1
            card_mp4 = work_dir / f"card_{idx:02d}.mp4"
            card_dur = _render_animated_chapter_card(
                card_mp4,
                chapter=chapter,
                chapter_idx=card_seq,
                total_chapters=max(titled_chapters, 1),
                font_bold=font_bold,
                audio_bank_dir=args.audio_bank,
                duration_sec=doc.chapter_card_sec,
                fps=args.fps,
            )
            segments.append(card_mp4)

        ch_dur = _probe_duration(ch_mp4)
        segments.append(ch_mp4)
        entries.append(
            {
                "index": idx,
                "chapter_num": chapter.chapter_num,
                "chapter_id": chapter.chapter_id,
                "chapter_title": chapter.chapter_title,
                "card_kicker": chapter.card_kicker,
                "show_title_card": chapter.show_title_card,
                "card_duration_sec": round(card_dur, 4),
                "chapter_duration_sec": round(ch_dur, 4),
                "outro_duration_sec": 0.0,
            }
        )

    outro_dur = 0.0
    if doc.outro_sec > 0.0:
        outro_mp4 = work_dir / "outro_slate.mp4"
        outro_dur = _render_outro_slate(
            outro_mp4,
            doc=doc,
            font_bold=font_bold,
            audio_bank_dir=args.audio_bank,
            duration_sec=doc.outro_sec,
            fps=args.fps,
        )
        segments.append(outro_mp4)
        if entries:
            entries[-1]["outro_duration_sec"] = round(outro_dur, 4)

    concat_list = work_dir / "concat_list.txt"
    concat_list.write_text(
        "".join(f"file '{seg.resolve()}'\n" for seg in segments),
        encoding="utf-8",
    )
    raw_concat = work_dir / "raw_longform_concat.mp4"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "concat",
            "-safe",
            "0",
            "-i",
            str(concat_list),
            "-c",
            "copy",
            str(raw_concat),
        ],
        check=True,
    )

    # Extract stereo audio, apply two-pass -14.0 LUFS / -1.5 dBTP loudness normalization, remux
    raw_wav = work_dir / "raw_master_audio.wav"
    norm_wav = work_dir / "norm_master_audio.wav"
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(raw_concat),
            "-vn",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s16le",
            str(raw_wav),
        ],
        check=True,
    )
    loud = _apply_two_pass_loudnorm(raw_wav, norm_wav, target_lufs=-14.0, true_peak=-1.5)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(raw_concat),
            "-i",
            str(norm_wav),
            "-map",
            "0:v:0",
            "-map",
            "1:a:0",
            "-c:v",
            "copy",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-movflags",
            "+faststart",
            str(args.output),
        ],
        check=True,
    )

    meta = build_longform_youtube_metadata(doc, entries, measured_lufs=float(loud.get("input_i", -14.0)))
    actual_master_dur = round(_probe_duration(args.output), 2)
    meta["total_duration_sec"] = actual_master_dur
    args.metadata_out.parent.mkdir(parents=True, exist_ok=True)
    args.metadata_out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    qa_report_path = args.qa_report_out or (work_dir / "longform_qa_report.json")
    qa = run_longform_qa_gate(
        video_path=args.output,
        metadata=meta,
        brand_path=args.brand,
        report_out=qa_report_path,
        min_duration_sec=args.min_duration,
    )
    if not qa["passed"]:
        raise RuntimeError(f"Long-form QA Gate FAILED for {args.output}. See {qa_report_path}.")

    print(
        f"OK: Assembled 16:9 Long-Form Documentary -> {args.output} "
        f"({actual_master_dur:.1f}s / {actual_master_dur / 60:.2f} min, "
        f"{meta['measured_lufs']:.2f} LUFS, {qa['checks_passed']}/{qa['checks_total']} QA PASS)"
    )
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TrapBlock 16:9 >8-min Long-Form Documentary Engine.")
    sub = parser.add_subparsers(dest="command", required=True)

    p_plan = sub.add_parser("plan", help="Validate documentary JSON and emit chapter matrix.")
    p_plan.add_argument("--input", type=Path, required=True)
    p_plan.add_argument("--out", type=Path, default=None)
    p_plan.add_argument("--github-output", action="store_true")
    p_plan.set_defaults(func=cmd_plan)

    p_ch = sub.add_parser("render-chapter", help="Render one chapter at 1920x1080.")
    p_ch.add_argument("--input", type=Path, required=True)
    p_ch.add_argument("--chapter-index", type=int, required=True)
    p_ch.add_argument("--output", type=Path, required=True)
    p_ch.add_argument("--meta-out", type=Path, default=None)
    p_ch.add_argument("--work-dir", type=Path, required=True)
    p_ch.add_argument("--fps", type=int, default=DEFAULT_LONGFORM_FPS)
    p_ch.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    p_ch.add_argument("--pronunciation", type=Path, default=Path("config/pronunciation.json"))
    p_ch.add_argument("--audio-bank", type=Path, default=Path("assets/audio"))
    p_ch.add_argument("--fonts-dir", type=Path, default=Path("assets/fonts"))
    p_ch.add_argument("--kokoro-models", type=Path, default=Path("models/kokoro"))
    p_ch.add_argument("--whisper-model", type=str, default="base.en")
    p_ch.add_argument("--skip-qa", action="store_true")
    p_ch.set_defaults(func=cmd_render_chapter)

    p_asm = sub.add_parser("assemble", help="Stitch chapters + animated cards + outro + QA Gate.")
    p_asm.add_argument("--input", type=Path, required=True)
    p_asm.add_argument("--chapters-dir", type=Path, required=True)
    p_asm.add_argument("--work-dir", type=Path, required=True)
    p_asm.add_argument("--output", type=Path, required=True)
    p_asm.add_argument("--metadata-out", type=Path, required=True)
    p_asm.add_argument("--qa-report-out", type=Path, default=None)
    p_asm.add_argument("--fps", type=int, default=DEFAULT_LONGFORM_FPS)
    p_asm.add_argument("--min-duration", type=float, default=DEFAULT_MIN_LONGFORM_SEC)
    p_asm.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    p_asm.add_argument("--audio-bank", type=Path, default=Path("assets/audio"))
    p_asm.add_argument("--fonts-dir", type=Path, default=Path("assets/fonts"))
    p_asm.set_defaults(func=cmd_assemble)

    args = parser.parse_args(argv)
    return int(args.func(args))


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
