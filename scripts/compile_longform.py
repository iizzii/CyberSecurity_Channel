"""Bi-weekly 16:9 (1920x1080 @ 30fps) long-form compilation builder for TrapBlock.

Combines 8–14 published 9:16 Shorts into an 8–12 minute YouTube compilation featuring:
  - 3.0-second branded chapter title cards (``CASE #01``, episode title, threat badge)
  - Stylized 1920x1080 broadcast studio side panels framing each centered 608x1080 Short
    (soft dark blurred backdrop + brand badge + live case title & source credit — never plain black bars)
  - Exact YouTube timestamp chapters (``00:00 ...``) & plain-text ``Sources:`` credit roll
  - Two-pass EBU R128 loudness consistency (``-14.0 LUFS / -1.5 dBTP``) and ledger tracking
    inside ``data/compilations_history.json``.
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

from scripts.render_episode import render_episode
from src.audio.mixer import normalize_loudness_two_pass
from src.director.schema import EPISODE_ID_PATTERN

CHAPTER_CARD_SEC = 3.0
WIDTH_16X9 = 1920
HEIGHT_16X9 = 1080
FPS = 30


def format_timestamp(seconds: float) -> str:
    """Format non-negative seconds as ``MM:SS`` (or ``H:MM:SS`` if >= 1 hour)."""
    total = max(0, int(round(seconds)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    if hours > 0:
        return f"{hours}:{mins:02d}:{secs:02d}"
    return f"{mins:02d}:{secs:02d}"


def _escape_drawtext(text: str) -> str:
    cleaned = str(text or "").replace("\r", " ").replace("\n", " ").strip()
    cleaned = cleaned.replace("\\", r"\\").replace(":", r"\:").replace("'", r"\'")
    cleaned = cleaned.replace("%", r"\%").replace(",", r"\,")
    return cleaned


def _wrap_for_panel(text: str, max_chars: int = 22, max_lines: int = 3) -> list[str]:
    words = str(text or "").split()
    lines: list[str] = []
    cur = ""
    for word in words:
        cand = f"{cur} {word}".strip()
        if len(cand) <= max_chars:
            cur = cand
        else:
            if cur:
                lines.append(cur)
            cur = word[:max_chars]
            if len(lines) >= max_lines - 1:
                break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    return lines or ["TrapBlock Case"]


def select_compilation_episodes(
    published_dir: Path,
    compilations_history_path: Path,
    *,
    max_episodes: int = 12,
) -> list[Path]:
    """Return uncompiled ``published/*.json`` files ordered chronologically."""
    already_compiled: set[str] = set()
    if compilations_history_path.is_file():
        hist = json.loads(compilations_history_path.read_text(encoding="utf-8"))
        for comp in hist.get("compilations") or []:
            for ep_id in comp.get("episode_ids") or []:
                already_compiled.add(str(ep_id))

    if not published_dir.is_dir():
        return []
    candidates: list[Path] = []
    for path in sorted(published_dir.glob("*.json")):
        if not EPISODE_ID_PATTERN.match(path.stem):
            continue
        if path.stem in already_compiled:
            continue
        candidates.append(path)
    return candidates[:max_episodes]


def build_chapter_metadata(
    entries: list[dict[str, Any]],
    *,
    card_sec: float = CHAPTER_CARD_SEC,
    compilation_date: str | None = None,
) -> dict[str, Any]:
    """Build YouTube title, URL-free description with timestamp chapters, and merged tags."""
    date_label = compilation_date or datetime.now(tz=UTC).strftime("%B %Y")
    count = len(entries)
    title = f"{count} Real Scams Exposed in 10 Minutes ({date_label})"
    if len(title) > 95:
        title = f"{count} Real Scams Exposed ({date_label})"[:95]

    cursor = 0.0
    chapters: list[str] = []
    sources: list[str] = []
    tags: list[str] = ["scam alert", "cybersecurity", "consumer warning", "trapblock", "scams exposed"]

    for idx, entry in enumerate(entries, start=1):
        ep = entry["episode"]
        dur = float(entry["duration_sec"])
        ep_title = str(ep.get("title") or f"Case {idx}").strip()
        chapters.append(f"{format_timestamp(cursor)} Case {idx}: {ep_title}")
        src_name = str(ep.get("source_name") or "").strip()
        if src_name and src_name not in sources:
            sources.append(src_name)
        for tag in ep.get("tags") or []:
            t = str(tag).strip().lstrip("#").lower()
            if t and "shorts" not in t and t not in tags and len(tags) < 15:
                tags.append(t)
        cursor += card_sec + dur

    sources_line = ", ".join(sources) if sources else "Verified Public Security Advisories"
    desc_lines = [
        f"Every real-world scam and hack exposed by TrapBlock in one back-to-back roundup ({count} dramatized consumer security cases).",
        "",
        "Chapters:",
        *chapters,
        "",
        f"Sources: {sources_line}",
    ]
    return {
        "title": title,
        "description": "\n".join(desc_lines),
        "tags": tags,
        "chapters": chapters,
        "total_duration_sec": round(cursor, 2),
        "episode_ids": [str(e["episode"]["episode_id"]) for e in entries],
        "pinned_comment": "Which scam in this roundup would have fooled the most people you know?",
    }


def _probe_duration(media_path: Path) -> float:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_entries",
            "format=duration",
            "-of",
            "default=noprint_wrappers=1:nokey=1",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return float(proc.stdout.strip())


def _render_chapter_card(
    out_mp4: Path,
    *,
    case_num: int,
    title: str,
    source_name: str,
    threat_level: int,
    font_bold: Path,
    duration_sec: float = CHAPTER_CARD_SEC,
) -> None:
    font_esc = str(font_bold.resolve()).replace("\\", r"\\").replace(":", r"\:")
    wrapped = _wrap_for_panel(title, max_chars=28, max_lines=3)
    draw_filters = [
        "drawbox=x=0:y=0:w=1920:h=14:color=0xFF2E4C@1.0:t=fill",
        "drawbox=x=0:y=1066:w=1920:h=14:color=0x00E5FF@1.0:t=fill",
        "drawbox=x=740:y=220:w=440:h=76:color=0xFF2E4C@1.0:t=fill",
        (
            f"drawtext=fontfile='{font_esc}':text='CASE #{case_num:02d}':"
            "fontcolor=0xFFFFFF:fontsize=46:x=(w-text_w)/2:y=236"
        ),
    ]
    base_y = 370
    for i, line in enumerate(wrapped):
        draw_filters.append(
            f"drawtext=fontfile='{font_esc}':text='{_escape_drawtext(line)}':"
            f"fontcolor=0xFFFFFF:fontsize=72:x=(w-text_w)/2:y={base_y + i * 94}"
        )
    sub = _escape_drawtext(f"TRAPBLOCK  |  THREAT {threat_level}/10  |  SOURCE: {source_name.upper()}")
    draw_filters.append(
        f"drawtext=fontfile='{font_esc}':text='{sub}':"
        "fontcolor=0xFFE600:fontsize=30:x=(w-text_w)/2:y=780"
    )
    vf = ",".join(draw_filters)
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-f",
            "lavfi",
            "-i",
            f"color=c=0x0B1020:s={WIDTH_16X9}x{HEIGHT_16X9}:r={FPS}:d={duration_sec:.2f}",
            "-f",
            "lavfi",
            "-i",
            f"anullsrc=r=48000:cl=stereo:d={duration_sec:.2f}",
            "-vf",
            vf,
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-shortest",
            str(out_mp4),
        ],
        check=True,
    )


def _frame_short_in_broadcast_16x9(
    short_mp4: Path,
    out_mp4: Path,
    *,
    case_num: int,
    total_cases: int,
    title: str,
    source_name: str,
    threat_level: int,
    font_bold: Path,
) -> None:
    font_esc = str(font_bold.resolve()).replace("\\", r"\\").replace(":", r"\:")
    wrapped = _wrap_for_panel(title, max_chars=20, max_lines=4)
    title_draws = [
        (
            f"drawtext=fontfile='{font_esc}':text='{_escape_drawtext(line)}':"
            f"fontcolor=0xF8FAFC:fontsize=38:x=76:y={320 + i * 54}"
        )
        for i, line in enumerate(wrapped)
    ]
    filter_complex = ";".join(
        [
            "[0:v]scale=1920:1080:force_original_aspect_ratio=increase,crop=1920:1080,boxblur=28:2,eq=brightness=-0.28:saturation=0.75[bg]",
            "[0:v]scale=608:1080:force_original_aspect_ratio=decrease,pad=608:1080:(ow-iw)/2:(oh-ih)/2:color=0x0B1020[fg]",
            "[bg][fg]overlay=(W-w)/2:0[comp]",
            (
                "[comp]"
                "drawbox=x=40:y=80:w=560:h=920:color=0x090D18@0.78:t=fill,"
                "drawbox=x=1320:y=80:w=560:h=920:color=0x090D18@0.78:t=fill,"
                "drawbox=x=654:y=0:w=4:h=1080:color=0x00E5FF@0.9:t=fill,"
                "drawbox=x=1262:y=0:w=4:h=1080:color=0xFF2E4C@0.9:t=fill,"
                f"drawtext=fontfile='{font_esc}':text='TRAPBLOCK':fontcolor=0x00E5FF:fontsize=50:x=76:y=130,"
                f"drawtext=fontfile='{font_esc}':text='CASE {case_num:02d} OF {total_cases:02d}':fontcolor=0xFFE600:fontsize=30:x=76:y=212,"
                + ",".join(title_draws)
                + f",drawtext=fontfile='{font_esc}':text='THREAT LEVEL':fontcolor=0x94A3B8:fontsize=26:x=1360:y=160,"
                + f"drawtext=fontfile='{font_esc}':text='{threat_level} / 10':fontcolor=0xFF2E4C:fontsize=64:x=1360:y=205,"
                + f"drawtext=fontfile='{font_esc}':text='VERIFIED SOURCE':fontcolor=0x94A3B8:fontsize=26:x=1360:y=360,"
                + f"drawtext=fontfile='{font_esc}':text='{_escape_drawtext(source_name[:24])}':fontcolor=0xF8FAFC:fontsize=32:x=1360:y=404,"
                + f"drawtext=fontfile='{font_esc}':text='REAL SCAMS EXPOSED':fontcolor=0x38BDF8:fontsize=28:x=1360:y=890[vout]"
            ),
        ]
    )
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(short_mp4),
            "-filter_complex",
            filter_complex,
            "-map",
            "[vout]",
            "-map",
            "0:a:0",
            "-c:v",
            "libx264",
            "-preset",
            "veryfast",
            "-crf",
            "20",
            "-r",
            str(FPS),
            "-pix_fmt",
            "yuv420p",
            "-c:a",
            "aac",
            "-b:a",
            "192k",
            "-ar",
            "48000",
            "-ac",
            "2",
            str(out_mp4),
        ],
        check=True,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compile published TrapBlock Shorts into a 16:9 long-form video.")
    parser.add_argument("--published-dir", type=Path, default=Path("published"))
    parser.add_argument("--history", type=Path, default=Path("data/compilations_history.json"))
    parser.add_argument("--fonts-dir", type=Path, default=Path("assets/fonts"))
    parser.add_argument("--work-dir", type=Path, default=Path("out/longform"))
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--metadata-out", type=Path, required=True)
    parser.add_argument("--min-episodes", type=int, default=8)
    parser.add_argument("--max-episodes", type=int, default=12)
    parser.add_argument("--render-mode", choices=("shorts", "preview"), default="shorts")
    parser.add_argument("--github-output", action="store_true")
    args = parser.parse_args(argv)

    selected = select_compilation_episodes(
        args.published_dir, args.history, max_episodes=args.max_episodes
    )
    if len(selected) < args.min_episodes:
        print(
            f"SKIP: Only {len(selected)} uncompiled published episodes available "
            f"(minimum required: {args.min_episodes})."
        )
        if args.github_output and os.environ.get("GITHUB_OUTPUT"):
            with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
                fh.write("compiled=false\n")
        return 0

    font_bold = args.fonts_dir / "Montserrat-ExtraBold.ttf"
    if not font_bold.is_file():
        raise FileNotFoundError(f"Vendored font missing: {font_bold}")

    args.work_dir.mkdir(parents=True, exist_ok=True)
    segments: list[Path] = []
    entries: list[dict[str, Any]] = []

    for idx, ep_path in enumerate(selected, start=1):
        ep_data = json.loads(ep_path.read_text(encoding="utf-8"))
        ep_id = str(ep_data["episode_id"])
        short_mp4 = args.work_dir / f"{ep_id}_short.mp4"
        if not short_mp4.is_file():
            render_episode(
                episode_path=ep_path,
                output_path=short_mp4,
                work_dir=args.work_dir / f"work_{ep_id}",
                mode=args.render_mode,
            )
        dur = _probe_duration(short_mp4)
        entries.append({"episode": ep_data, "duration_sec": dur})

        card_mp4 = args.work_dir / f"seg_{idx:02d}_card.mp4"
        framed_mp4 = args.work_dir / f"seg_{idx:02d}_framed.mp4"
        _render_chapter_card(
            card_mp4,
            case_num=idx,
            title=str(ep_data.get("title") or ep_id),
            source_name=str(ep_data.get("source_name") or "Verified Source"),
            threat_level=int(ep_data.get("threat_level") or 8),
            font_bold=font_bold,
        )
        _frame_short_in_broadcast_16x9(
            short_mp4,
            framed_mp4,
            case_num=idx,
            total_cases=len(selected),
            title=str(ep_data.get("title") or ep_id),
            source_name=str(ep_data.get("source_name") or "Verified Source"),
            threat_level=int(ep_data.get("threat_level") or 8),
            font_bold=font_bold,
        )
        segments.extend([card_mp4, framed_mp4])

    concat_list = args.work_dir / "concat_list.txt"
    concat_list.write_text(
        "".join(f"file '{seg.resolve()}'\n" for seg in segments),
        encoding="utf-8",
    )
    raw_concat = args.work_dir / "raw_concat.mp4"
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

    # Extract audio, two-pass normalize to -14 LUFS / -1.5 dBTP, and remux with +faststart
    raw_wav = args.work_dir / "raw_audio.wav"
    norm_wav = args.work_dir / "norm_audio.wav"
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(raw_concat), "-vn", "-ar", "48000", "-ac", "2", "-c:a", "pcm_s16le", str(raw_wav),
        ],
        check=True,
    )
    loud = normalize_loudness_two_pass(raw_wav, norm_wav, target_lufs=-14.0, true_peak=-1.5)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    subprocess.run(
        [
            "ffmpeg", "-y", "-hide_banner", "-loglevel", "error",
            "-i", str(raw_concat), "-i", str(norm_wav),
            "-map", "0:v:0", "-map", "1:a:0",
            "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-ar", "48000", "-ac", "2",
            "-movflags", "+faststart", str(args.output),
        ],
        check=True,
    )

    meta = build_chapter_metadata(entries)
    meta["measured_lufs"] = round(float(loud.get("input_i", -14.0)), 2)
    meta["compilation_id"] = datetime.now(tz=UTC).strftime("comp_%Y_%m_%d_%H%M")
    args.metadata_out.parent.mkdir(parents=True, exist_ok=True)
    args.metadata_out.write_text(json.dumps(meta, indent=2) + "\n", encoding="utf-8")

    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
            fh.write("compiled=true\n")
            fh.write(f"compilation_id={meta['compilation_id']}\n")
            fh.write(f"episode_count={len(entries)}\n")

    print(
        f"OK: Compiled {len(entries)} episodes -> {args.output} "
        f"({meta['total_duration_sec']:.1f}s, {meta['measured_lufs']:.2f} LUFS)"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
