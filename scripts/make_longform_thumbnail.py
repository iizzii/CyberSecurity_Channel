"""Auto-generate a high-CTR 1280x720 YouTube thumbnail for a rendered long-form documentary.

Picks the most dramatic 3D frame from the highest-threat trap chapter (expressive faces, punchy
camera moves, real actors on screen), then uses FFmpeg to punch up contrast/saturation, darken the
text side, and stamp 2-4 huge ALL-CAPS words (``thumbnail_text`` from the documentary JSON, falling
back to the title) plus a red danger badge. Runs on GitHub Actions only (Workflow 5).
"""

from __future__ import annotations

import argparse
import json
import subprocess
import sys
from pathlib import Path
from typing import Any

FONT_PATH = Path("assets/fonts/Montserrat-ExtraBold.ttf")
THUMB_W, THUMB_H = 1280, 720
MAX_THUMB_BYTES = 2 * 1024 * 1024
DRAMATIC_FACES = {"shocked": 3.0, "panicked": 3.0, "evil_grin": 2.5, "smug": 1.5, "suspicious": 1.0}
DRAMATIC_CAMS = {"dramatic_zoom": 2.0, "shake_impact": 2.0, "orbit_reveal": 1.5, "freeze_frame": 1.0, "whip_pan": 0.5}
STOP_WORDS = {"the", "a", "an", "of", "to", "in", "on", "and", "how", "your", "you", "for", "with", "that"}


def wrap_words(text: str, max_chars: int = 11, max_lines: int = 3) -> list[str]:
    """Greedy word wrap for huge thumbnail type (never splits a word)."""
    lines: list[str] = []
    cur = ""
    for word in text.split():
        cand = f"{cur} {word}".strip()
        if cur and len(cand) > max_chars:
            lines.append(cur)
            cur = word
        else:
            cur = cand
    if cur:
        lines.append(cur)
    if len(lines) > max_lines:
        lines = [*lines[: max_lines - 1], " ".join(lines[max_lines - 1 :])]
    return lines


def fallback_text(title: str) -> str:
    words = [w.strip(":!?,.()'\"").upper() for w in title.split()]
    picked = [w for w in words if w and w.lower() not in STOP_WORDS][:3]
    return " ".join(picked) or "REAL SCAMS"


def font_size_for(lines: list[str]) -> int:
    longest = max((len(ln) for ln in lines), default=8)
    # Montserrat ExtraBold caps are ~0.72em wide; keep text inside the left ~60% of the frame.
    size = int(760 / (0.72 * max(5, longest)))
    size = min(size, int(540 / (1.08 * max(1, len(lines)))))
    return max(64, min(150, size))


def score_shot(shot: dict[str, Any], fps: int, threat: int) -> float:
    if shot.get("kind") != "shot" or shot.get("graphic") or not shot.get("set_id"):
        return -1.0
    if shot.get("set_id") == "giant_phone_ui" or int(shot.get("frame_count") or 0) < fps:
        return -1.0
    actors = shot.get("actors") or []
    score = threat * 0.3 + 1.0 * min(2, len(actors))
    score += max((DRAMATIC_FACES.get(a.get("face"), 0.0) for a in actors), default=0.0)
    score += DRAMATIC_CAMS.get(shot.get("camera_move") or "", 0.0)
    if shot.get("mood") in ("impact", "tension"):
        score += 1.0
    if shot.get("screen_ui"):
        score += 0.5
    return score


def pick_frame_time(storyboard_dir: Path) -> tuple[float, str, str]:
    """Return (global_seconds, chapter_label, set_id) of the most thumbnail-worthy 3D moment."""
    best: tuple[float, float, str, str] | None = None
    for sb_path in sorted(storyboard_dir.glob("chapter_*.json")):
        sb = json.loads(sb_path.read_text(encoding="utf-8"))
        fps = int(sb.get("fps") or 24)
        threat = int(sb.get("threat_level") or 0)
        offset = float(sb.get("global_offset_sec") or 0.0)
        for shot in sb.get("shots") or []:
            s = score_shot(shot, fps, threat)
            if s < 0:
                continue
            t = offset + (int(shot["start_frame"]) + 0.62 * int(shot["frame_count"])) / fps
            if best is None or s > best[0]:
                best = (s, t, str(sb.get("chapter_label") or ""), str(shot.get("set_id")))
    if best is None:
        return 20.0, "", ""
    return best[1], best[2], best[3]


def badge_text_for(doc: dict[str, Any]) -> str:
    traps = [c for c in doc.get("chapters") or [] if c.get("kind") == "trap"]
    return f"{len(traps)} REAL TRAPS" if traps else "REAL SCAMS"


def build_filter(work: Path, lines: list[str], badge: str) -> str:
    size = font_size_for(lines)
    line_h = int(size * 1.08)
    block_h = line_h * len(lines)
    y0 = max(150, (THUMB_H - block_h) // 2 + 30)
    font = FONT_PATH.as_posix()
    parts = [
        f"scale={THUMB_W}:{THUMB_H}:force_original_aspect_ratio=increase:flags=lanczos",
        f"crop={THUMB_W}:{THUMB_H}",
        "eq=contrast=1.18:saturation=1.45:brightness=0.02",
        "unsharp=5:5:0.8",
        # Pseudo-gradient darkening on the text side so the words pop on any frame.
        "drawbox=x=0:y=0:w=iw*0.50:h=ih:color=black@0.55:t=fill",
        "drawbox=x=iw*0.50:y=0:w=iw*0.08:h=ih:color=black@0.38:t=fill",
        "drawbox=x=iw*0.58:y=0:w=iw*0.08:h=ih:color=black@0.18:t=fill",
        # Red danger badge top-left (sized to the badge text)
        f"drawbox=x=40:y=40:w={48 + 36 * len(badge)}:h=78:color=0xFF2E4C@1.0:t=fill",
    ]
    badge_file = work / "thumb_badge.txt"
    badge_file.write_text(badge, encoding="utf-8")
    parts.append(
        f"drawtext=fontfile={font}:textfile={badge_file.as_posix()}:expansion=none:"
        "fontsize=50:fontcolor=white:x=62:y=52"
    )
    colors = ["0xFFE600", "white", "0xFFE600"]
    for i, line in enumerate(lines):
        tf = work / f"thumb_line_{i}.txt"
        tf.write_text(line, encoding="utf-8")
        parts.append(
            f"drawtext=fontfile={font}:textfile={tf.as_posix()}:expansion=none:fontsize={size}:"
            f"fontcolor={colors[i % len(colors)]}:borderw={max(6, size // 14)}:bordercolor=black:"
            f"shadowx=6:shadowy=6:shadowcolor=black@0.6:x=52:y={y0 + i * line_h}"
        )
    # Thin red frame border for feed contrast
    parts.append("drawbox=x=0:y=0:w=iw:h=ih:color=0xFF2E4C@1.0:t=10")
    return ",".join(parts)


def make_thumbnail(
    *, doc_path: Path, video: Path, storyboard_dir: Path, output: Path, work_dir: Path
) -> dict[str, Any]:
    doc = json.loads(doc_path.read_text(encoding="utf-8"))
    text = str(doc.get("thumbnail_text") or "").strip().upper() or fallback_text(str(doc.get("title") or ""))
    lines = wrap_words(text)
    t, chapter_label, set_id = pick_frame_time(storyboard_dir)
    work_dir.mkdir(parents=True, exist_ok=True)
    output.parent.mkdir(parents=True, exist_ok=True)
    base = work_dir / "thumb_base.png"
    subprocess.run(
        ["ffmpeg", "-y", "-v", "error", "-ss", f"{t:.3f}", "-i", str(video), "-frames:v", "1", str(base)],
        check=True,
    )
    vf = build_filter(work_dir, lines, badge_text_for(doc))
    for q in (3, 5, 8):
        subprocess.run(
            ["ffmpeg", "-y", "-v", "error", "-i", str(base), "-vf", vf, "-frames:v", "1", "-q:v", str(q), str(output)],
            check=True,
        )
        if output.stat().st_size <= MAX_THUMB_BYTES:
            break
    info = {
        "thumbnail_path": output.as_posix(),
        "text_lines": lines,
        "frame_time_sec": round(t, 3),
        "chapter": chapter_label,
        "set_id": set_id,
        "bytes": output.stat().st_size,
    }
    print(f"OK: Thumbnail {output} ({info['bytes']:,} bytes) text={lines} frame={t:.2f}s [{chapter_label} / {set_id}]")
    return info


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate a high-CTR long-form YouTube thumbnail.")
    parser.add_argument("--input", type=Path, required=True, help="Documentary JSON (longform_drafts/...)")
    parser.add_argument("--video", type=Path, required=True, help="Assembled 16:9 master MP4")
    parser.add_argument("--storyboards", type=Path, required=True, help="out/narration/storyboards")
    parser.add_argument("--output", type=Path, default=Path("out/thumbnail.jpg"))
    parser.add_argument("--work-dir", type=Path, default=Path("out/thumb_work"))
    args = parser.parse_args(argv)
    make_thumbnail(
        doc_path=args.input,
        video=args.video,
        storyboard_dir=args.storyboards,
        output=args.output,
        work_dir=args.work_dir,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
