"""Word-level audio alignment via ``faster-whisper`` and kinetic ASS caption generation.

Produces bold 1–3 word active-highlight chunks strictly inside the 9:16 safe zone
(``top >= 220``, ``bottom >= 420``, ``left >= 60``, ``right >= 160`` on 1080x1920,
centered around ``y = 1350`` inside ``[1280, 1420]``) and enforces the strict
non-overlap invariant: ``chunk[i].end <= chunk[i + 1].start - 0.02``.
"""

from __future__ import annotations

import argparse
import difflib
import json
import math
import re
import sys
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

from src.director.schema import find_banned_terms

MIN_CHUNK_GAP_SEC = 0.025  # 25 ms float gap -> guarantees >= 0.02s even after centisecond ASS rounding
MIN_EVENT_DUR_SEC = 0.05
MAX_WORDS_PER_CHUNK = 3
MAX_CHARS_PER_CHUNK = 18
CAPTION_STROKE_PX_1080 = 4.0  # brand style guide: thick black outline, stroke 4px at 1080 px wide
SENTENCE_END_CHARS = (".", "!", "?", "—", ":")
DANGER_TRIGGER_WORDS = frozenset(
    {
        "scam",
        "scammer",
        "scammers",
        "fake",
        "fraud",
        "hack",
        "hacked",
        "hacker",
        "hackers",
        "drained",
        "drains",
        "drain",
        "stolen",
        "steal",
        "steals",
        "freeze",
        "stop",
        "never",
        "alert",
        "trap",
        "red",
        "flag",
        "phishing",
        "cloned",
        "spoofed",
        "hijack",
        "hijacked",
        "malware",
        "breach",
        "swap",
        "swapped",
        "danger",
        "warning",
        "zero",
        "empty",
        "lost",
        "victim",
        "exposed",
    }
)
SAFE_TRIGGER_WORDS = frozenset(
    {
        "safe",
        "verify",
        "verified",
        "official",
        "protect",
        "protected",
        "lock",
        "locked",
        "block",
        "blocked",
        "shield",
        "secure",
        "defense",
        "enable",
        "authenticator",
        "passkey",
        "legit",
        "real",
    }
)
CYAN_TRIGGER_WORDS = frozenset(
    {
        "bank",
        "vault",
        "link",
        "domain",
        "code",
        "otp",
        "2fa",
        "sim",
        "sms",
        "pin",
        "app",
        "url",
        "wifi",
        "crypto",
        "wallet",
        "cookie",
        "token",
        "account",
        "password",
        "phone",
        "number",
        "carrier",
    }
)
_ALNUM_RE = re.compile(r"[^a-z0-9]+")


@dataclass
class WordTiming:
    word: str
    start: float
    end: float
    shot_id: int


@dataclass
class CaptionChunk:
    index: int
    shot_id: int
    text: str
    start: float
    end: float
    words: list[WordTiming]
    font_size_1080: int
    pos_x_1080: int
    pos_y_1080: int
    bbox_1080: dict[str, int]


def _norm_word(token: str) -> str:
    return _ALNUM_RE.sub("", token.lower())


def _hex_to_ass_bgr(hex_color: str, alpha_hex: str = "00") -> str:
    cleaned = hex_color.strip().lstrip("#")
    if len(cleaned) != 6:
        raise ValueError(f"Expected #RRGGBB color, got {hex_color!r}")
    rr, gg, bb = cleaned[0:2], cleaned[2:4], cleaned[4:6]
    return f"&H{alpha_hex.upper()}{bb.upper()}{gg.upper()}{rr.upper()}"


def _escape_ass(text: str) -> str:
    return text.replace("\\", r"\\").replace("{", r"\{").replace("}", r"\}")


def _format_ass_time_floor(seconds: float) -> str:
    cs = max(0, math.floor(seconds * 100.0 + 1e-6))
    return _cs_to_ass(cs)


def _format_ass_time_ceil(seconds: float) -> str:
    cs = max(0, math.ceil(seconds * 100.0 - 1e-6))
    return _cs_to_ass(cs)


def _cs_to_ass(total_cs: int) -> str:
    hours, rem = divmod(total_cs, 360_000)
    minutes, rem = divmod(rem, 6_000)
    secs, cs = divmod(rem, 100)
    return f"{hours}:{minutes:02d}:{secs:02d}.{cs:02d}"


def _resolve_emphasis_color(
    word: str,
    *,
    yellow_ass: str,
    cyan_ass: str,
    danger_ass: str,
    safe_ass: str,
) -> str:
    if any(ch in word for ch in ("$", "£", "€", "%")) or any(ch.isdigit() for ch in word):
        return cyan_ass
    cleaned = _norm_word(word)
    if cleaned in DANGER_TRIGGER_WORDS:
        return danger_ass
    if cleaned in SAFE_TRIGGER_WORDS:
        return safe_ass
    if cleaned in CYAN_TRIGGER_WORDS or (len(cleaned) >= 2 and word.isupper()):
        return cyan_ass
    return yellow_ass


def align_shot_words(
    script_text: str,
    whisper_words: list[tuple[str, float, float]],
    shot_id: int,
    shot_start: float,
    shot_end: float,
) -> list[WordTiming]:
    """Reconcile clean script words with ``faster-whisper`` acoustic timestamps inside a shot."""
    tokens = [tok for tok in script_text.strip().split() if tok]
    if not tokens:
        return []

    span = max(shot_end - shot_start, MIN_EVENT_DUR_SEC)
    n = len(tokens)
    starts: list[float | None] = [None] * n
    ends: list[float | None] = [None] * n

    if whisper_words:
        ref_norm = [_norm_word(tok) for tok in tokens]
        hyp_norm = [_norm_word(w[0]) for w in whisper_words]
        matcher = difflib.SequenceMatcher(None, ref_norm, hyp_norm, autojunk=False)
        for tag, i1, i2, j1, j2 in matcher.get_opcodes():
            if tag == "equal":
                for offset in range(i2 - i1):
                    ws, we = whisper_words[j1 + offset][1], whisper_words[j1 + offset][2]
                    starts[i1 + offset] = max(shot_start, min(shot_end, ws))
                    ends[i1 + offset] = max(starts[i1 + offset] or shot_start, min(shot_end, we))
            elif tag == "replace" and j2 > j1:
                block_start = max(shot_start, min(shot_end, whisper_words[j1][1]))
                block_end = max(block_start, min(shot_end, whisper_words[j2 - 1][2]))
                count = i2 - i1
                step = max((block_end - block_start) / count, 0.02)
                for offset in range(count):
                    starts[i1 + offset] = block_start + offset * step
                    ends[i1 + offset] = min(shot_end, block_start + (offset + 1) * step)

    # Interpolate any unmatched words cleanly between anchored neighbors (character-weighted)
    idx = 0
    while idx < n:
        if starts[idx] is not None and ends[idx] is not None:
            idx += 1
            continue
        run_end = idx
        while run_end < n and (starts[run_end] is None or ends[run_end] is None):
            run_end += 1
        left_t = ends[idx - 1] if idx > 0 and ends[idx - 1] is not None else shot_start
        right_t = starts[run_end] if run_end < n and starts[run_end] is not None else shot_end
        if right_t <= left_t:
            right_t = min(shot_end, left_t + 0.06 * (run_end - idx))
        weights = [max(len(_norm_word(tokens[k])), 1) for k in range(idx, run_end)]
        total_w = float(sum(weights))
        cur = left_t
        for k, weight in zip(range(idx, run_end), weights, strict=True):
            dur = (right_t - left_t) * (weight / total_w)
            starts[k] = cur
            ends[k] = cur + dur
            cur += dur
        idx = run_end

    # Guarantee monotonic, positive durations strictly inside [shot_start, shot_end]
    result: list[WordTiming] = []
    min_step = min(0.03, span / max(n * 2, 1))
    prev_end = shot_start
    for k, tok in enumerate(tokens):
        s_val = float(starts[k] if starts[k] is not None else prev_end)
        e_val = float(ends[k] if ends[k] is not None else s_val + min_step)
        s_val = max(prev_end, min(s_val, shot_end - min_step))
        e_val = max(s_val + min_step, min(e_val, shot_end))
        result.append(WordTiming(word=tok, start=round(s_val, 4), end=round(e_val, 4), shot_id=shot_id))
        prev_end = e_val

    return result


def estimate_chunk_layout_1080(text: str, safe_zone: dict[str, int]) -> tuple[int, int, int, dict[str, int]]:
    """Compute font size, center position, and bounding box on 1080x1920 inside safe margins.

    Brand style guide: karaoke captions are locked to the y = 74%..80% band (1421..1536 px) so they
    never overlap the 2D phone UI above them or the Shorts / Reels buttons below them.
    """
    safe_left = max(int(safe_zone.get("left", 60)), 60)
    safe_right = 1080 - max(int(safe_zone.get("right", 160)), 160)
    safe_top = max(int(safe_zone.get("top", 220)), 220)
    safe_bottom = 1920 - max(int(safe_zone.get("bottom", 384)), 384)
    cap_y_min = max(int(safe_zone.get("caption_y_min", 1421)), safe_top + 60)
    cap_y_max = min(int(safe_zone.get("caption_y_max", 1536)), safe_bottom)

    safe_w = safe_right - safe_left
    cx = (safe_left + safe_right) // 2
    cy = (cap_y_min + cap_y_max) // 2

    display_upper = text.upper()
    char_count = max(len(display_upper), 1)
    # Conservative width factor for Montserrat ExtraBold uppercase + 1.12x active bounce
    max_allowed_w = safe_w - 40
    base_size = 78
    est_width = char_count * base_size * 0.64 * 1.12
    if est_width > max_allowed_w:
        font_size = max(40, int(math.floor(max_allowed_w / (char_count * 0.64 * 1.12))))
    else:
        font_size = base_size

    box_w = min(max_allowed_w, int(math.ceil(char_count * font_size * 0.64 * 1.12)))
    box_h = int(math.ceil(font_size * 1.18))
    half_w = box_w // 2
    half_h = box_h // 2

    bbox = {
        "left": cx - half_w,
        "right": cx + half_w,
        "top": cy - half_h,
        "bottom": cy + half_h,
    }
    return font_size, cx, cy, bbox


def estimate_chunk_layout_16x9(
    text: str,
    *,
    width: int = 1920,
    height: int = 1080,
) -> tuple[int, int, int, dict[str, int]]:
    """Compute centered lower-third documentary subtitle layout on a 1920x1080 16:9 canvas."""
    safe_left = 140
    safe_right = width - 140
    safe_w = safe_right - safe_left
    cx = width // 2
    cy = int(round(height * 0.865))  # ~934px on 1080p: cleanly above YouTube scrubber bar

    display_upper = text.upper()
    char_count = max(len(display_upper), 1)
    max_allowed_w = safe_w - 80
    base_size = 58
    est_width = char_count * base_size * 0.62 * 1.06
    if est_width > max_allowed_w:
        font_size = max(36, int(math.floor(max_allowed_w / (char_count * 0.62 * 1.06))))
    else:
        font_size = base_size

    box_w = min(max_allowed_w, int(math.ceil(char_count * font_size * 0.62 * 1.06)))
    box_h = int(math.ceil(font_size * 1.18))
    half_w = box_w // 2
    half_h = box_h // 2

    bbox = {
        "left": cx - half_w,
        "right": cx + half_w,
        "top": cy - half_h,
        "bottom": cy + half_h,
    }
    return font_size, cx, cy, bbox


def build_kinetic_chunks(
    words: list[WordTiming],
    safe_zone: dict[str, int],
    *,
    total_duration_sec: float,
    min_gap_sec: float = MIN_CHUNK_GAP_SEC,
    width: int = 1080,
    height: int = 1920,
) -> list[CaptionChunk]:
    """Group aligned words into punchy non-overlapping chunks (1-3 words 9:16, 3-5 words 16:9)."""
    if not words:
        return []

    is_landscape = width > height
    max_words = 5 if is_landscape else MAX_WORDS_PER_CHUNK
    max_chars = 34 if is_landscape else MAX_CHARS_PER_CHUNK

    raw_groups: list[list[WordTiming]] = []
    buf: list[WordTiming] = []
    for wt in words:
        candidate = [*buf, wt]
        cand_text = " ".join(w.word for w in candidate)
        same_shot = not buf or buf[0].shot_id == wt.shot_id
        if buf and (
            not same_shot
            or len(candidate) > max_words
            or (len(cand_text) > max_chars and len(buf) >= 1)
        ):
            raw_groups.append(buf)
            buf = [wt]
        else:
            buf = candidate

        if wt.word.endswith(SENTENCE_END_CHARS):
            raw_groups.append(buf)
            buf = []
    if buf:
        raw_groups.append(buf)

    # First pass: assign raw [start, end] per chunk snapped safely inside [0, total_duration_sec]
    intervals: list[list[float]] = []
    for grp in raw_groups:
        s = max(0.0, grp[0].start)
        e = min(total_duration_sec, max(grp[-1].end, s + MIN_EVENT_DUR_SEC))
        intervals.append([s, e])

    # Enforce strict non-overlap invariant: chunk[i].end <= chunk[i+1].start - min_gap_sec
    for i in range(len(intervals) - 1):
        cur_s, cur_e = intervals[i]
        nxt_s, nxt_e = intervals[i + 1]
        if cur_e > nxt_s - min_gap_sec:
            target_end = nxt_s - min_gap_sec
            if target_end - cur_s >= MIN_EVENT_DUR_SEC:
                intervals[i][1] = target_end
            else:
                mid = (cur_e + nxt_s) * 0.5
                new_cur_e = max(cur_s + 0.04, mid - min_gap_sec * 0.5)
                new_nxt_s = new_cur_e + min_gap_sec
                intervals[i][1] = new_cur_e
                intervals[i + 1][0] = new_nxt_s
                intervals[i + 1][1] = max(nxt_e, new_nxt_s + 0.04)

    # Quantize to centisecond grid so ASS output also preserves >= 0.02s gap
    chunks: list[CaptionChunk] = []
    prev_end_cs = -10
    max_cs = max(10, math.floor(total_duration_sec * 100.0))
    for idx, (grp, (raw_s, raw_e)) in enumerate(zip(raw_groups, intervals, strict=True), start=1):
        s_cs = math.ceil(raw_s * 100.0 - 1e-6)
        if idx > 1 and s_cs < prev_end_cs + 2:
            s_cs = prev_end_cs + 2
        e_cs = math.floor(raw_e * 100.0 + 1e-6)
        if idx < len(intervals):
            next_raw_s_cs = math.ceil(intervals[idx][0] * 100.0 - 1e-6)
            if e_cs > next_raw_s_cs - 2:
                e_cs = next_raw_s_cs - 2
        e_cs = min(max_cs, max(s_cs + 4, e_cs))
        if s_cs >= e_cs:
            s_cs = max(0, e_cs - 4)
        prev_end_cs = e_cs

        chunk_start = round(s_cs / 100.0, 2)
        chunk_end = round(e_cs / 100.0, 2)

        # Proportionally clamp internal word timings inside [chunk_start, chunk_end]
        adjusted_words: list[WordTiming] = []
        raw_span = max(grp[-1].end - grp[0].start, 0.01)
        target_span = max(chunk_end - chunk_start, 0.04)
        w_cursor = chunk_start
        for w_idx, wt in enumerate(grp):
            if w_idx == len(grp) - 1:
                w_end = chunk_end
            else:
                frac = max(wt.end - wt.start, 0.01) / raw_span
                w_end = min(chunk_end - 0.01 * (len(grp) - 1 - w_idx), w_cursor + target_span * frac)
                w_end = max(w_cursor + 0.01, round(w_end, 2))
            adjusted_words.append(
                WordTiming(
                    word=wt.word,
                    start=round(w_cursor, 2),
                    end=round(max(w_cursor + 0.01, w_end), 2),
                    shot_id=wt.shot_id,
                )
            )
            w_cursor = adjusted_words[-1].end

        text = " ".join(w.word for w in adjusted_words)
        banned = find_banned_terms(text, check_shorts_tag=False)
        if banned:
            raise ValueError(f"Caption chunk {idx} contains banned terms: {banned} ({text!r})")

        if is_landscape:
            font_size, cx, cy, bbox = estimate_chunk_layout_16x9(text, width=1920, height=1080)
        else:
            font_size, cx, cy, bbox = estimate_chunk_layout_1080(text, safe_zone)
        chunks.append(
            CaptionChunk(
                index=idx,
                shot_id=grp[0].shot_id,
                text=text,
                start=chunk_start,
                end=chunk_end,
                words=adjusted_words,
                font_size_1080=font_size,
                pos_x_1080=cx,
                pos_y_1080=cy,
                bbox_1080=bbox,
            )
        )

    return chunks


def render_ass_text(
    chunks: list[CaptionChunk],
    *,
    width: int = 1080,
    height: int = 1920,
    primary_accent_hex: str = "#FFD60A",
    secondary_accent_hex: str = "#00E5FF",
    danger_accent_hex: str = "#FF2E4C",
    safe_accent_hex: str = "#00E676",
    font_name: str = "Montserrat",
) -> str:
    """Build a complete ASS subtitle document with an active-word karaoke pop bounce.

    Brand style guide: the ACTIVE word is always bright yellow (``primary_accent_hex``, #FFD60A) and
    every inactive word is white with a thick black outline (4 px at 1080 px wide). The legacy
    semantic cyan / red / green emphasis colours are intentionally no longer used.
    """
    is_landscape = width > height
    ref_w = 1920.0 if is_landscape else 1080.0
    ref_h = 1080.0 if is_landscape else 1920.0
    scale_x = width / ref_w
    scale_y = height / ref_h
    scale = min(scale_x, scale_y)

    white_ass = _hex_to_ass_bgr("#FFFFFF")
    yellow_ass = _hex_to_ass_bgr(primary_accent_hex)
    black_ass = _hex_to_ass_bgr("#000000")
    shadow_ass = _hex_to_ass_bgr("#000000", alpha_hex="44")

    base_font = max(16, int(round((58 if is_landscape else 76) * scale)))
    outline = round(max(1.4, (4.0 if is_landscape else CAPTION_STROKE_PX_1080) * scale), 2)
    shadow = round(max(1.0, (2.8 if is_landscape else 3.4) * scale), 2)
    margin_l = max(16, int(round((120 if is_landscape else 60) * scale_x)))
    margin_r = max(32, int(round((120 if is_landscape else 160) * scale_x)))
    margin_v = max(40, int(round((90 if is_landscape else 384) * scale_y)))
    pop_start = 95 if is_landscape else 94
    pop_peak = 108 if is_landscape else 114
    pop_settle = 102 if is_landscape else 104

    header = [
        "[Script Info]",
        "Title: TrapBlock Kinetic Captions",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 2",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        (
            "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, "
            "OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, "
            "ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, "
            "Alignment, MarginL, MarginR, MarginV, Encoding"
        ),
        (
            f"Style: Kinetic,{font_name},{base_font},{white_ass},{yellow_ass},"
            f"{black_ass},{shadow_ass},-1,0,0,0,100,100,0,0,1,{outline},{shadow},"
            f"5,{margin_l},{margin_r},{margin_v},1"
        ),
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]

    events: list[str] = []
    for chunk in chunks:
        px = int(round(chunk.pos_x_1080 * scale_x))
        py = int(round(chunk.pos_y_1080 * scale_y))
        fs = max(14, int(round(chunk.font_size_1080 * scale)))

        # Emit strictly sequential non-overlapping sub-events highlighting the active word
        word_count = len(chunk.words)
        prev_cs = math.ceil(chunk.start * 100.0 - 1e-6)
        chunk_end_cs = math.floor(chunk.end * 100.0 + 1e-6)

        for active_idx, wt in enumerate(chunk.words):
            start_cs = prev_cs
            if active_idx == word_count - 1:
                end_cs = chunk_end_cs
            else:
                target_cs = math.floor(wt.end * 100.0 + 1e-6)
                end_cs = min(chunk_end_cs - (word_count - 1 - active_idx), max(start_cs + 1, target_cs))
            if end_cs <= start_cs:
                continue
            prev_cs = end_cs

            styled_parts: list[str] = []
            for j, token_obj in enumerate(chunk.words):
                word_txt = _escape_ass(token_obj.word.upper())
                if j == active_idx:
                    styled_parts.append(
                        f"{{\\c{yellow_ass}\\fscx{pop_start}\\fscy{pop_start}"
                        f"\\t(0,70,\\fscx{pop_peak}\\fscy{pop_peak})\\t(70,160,\\fscx{pop_settle}\\fscy{pop_settle})}}"
                        f"{word_txt}{{\\rKinetic\\fs{fs}\\blur0.5\\c{white_ass}}}"
                    )
                else:
                    styled_parts.append(f"{{\\c{white_ass}}}{word_txt}")

            line_body = f"{{\\an5\\pos({px},{py})\\fs{fs}\\blur0.5}}" + " ".join(styled_parts)
            events.append(
                f"Dialogue: 0,{_cs_to_ass(start_cs)},{_cs_to_ass(end_cs)},Kinetic,,0,0,0,,{line_body}"
            )

    return "\n".join(header + events) + "\n"


def transcribe_words_faster_whisper(
    narration_wav: Path,
    *,
    model_size: str = "base.en",
    initial_prompt: str = "",
) -> list[tuple[str, float, float]]:
    """Run CPU int8 ``faster-whisper`` to obtain word-level acoustic timestamps."""
    from faster_whisper import WhisperModel

    model = WhisperModel(model_size, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        str(narration_wav),
        language="en",
        beam_size=1,
        word_timestamps=True,
        vad_filter=False,
        condition_on_previous_text=True,
        initial_prompt=initial_prompt or None,
    )
    words: list[tuple[str, float, float]] = []
    for seg in segments:
        if not seg.words:
            continue
        for w in seg.words:
            txt = (w.word or "").strip()
            if txt and w.start is not None and w.end is not None:
                words.append((txt, float(w.start), float(w.end)))
    return words


def generate_captions(
    tts_manifest_path: Path,
    out_dir: Path,
    *,
    brand_path: Path = Path("config/brand.json"),
    width: int = 1080,
    height: int = 1920,
    whisper_model: str = "base.en",
    reuse_captions_json: Path | None = None,
) -> dict[str, Any]:
    """Align narration with ``faster-whisper`` (or reuse JSON) and emit ``captions.json`` + ``captions.ass``."""
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    safe_zone = brand.get("video", {}).get("safe_zone_9x16", {})
    colors = brand.get("colors", {})
    font_name = str(brand.get("fonts", {}).get("display_family", "Montserrat"))
    out_dir.mkdir(parents=True, exist_ok=True)
    aspect_mode = "16x9" if width > height else "9x16"

    if reuse_captions_json and reuse_captions_json.is_file():
        payload = json.loads(reuse_captions_json.read_text(encoding="utf-8"))
        chunks = [
            CaptionChunk(
                index=c["index"],
                shot_id=c["shot_id"],
                text=c["text"],
                start=c["start"],
                end=c["end"],
                words=[WordTiming(**w) for w in c["words"]],
                font_size_1080=c["font_size_1080"],
                pos_x_1080=c["pos_x_1080"],
                pos_y_1080=c["pos_y_1080"],
                bbox_1080=c["bbox_1080"],
            )
            for c in payload["chunks"]
        ]
    else:
        manifest = json.loads(tts_manifest_path.read_text(encoding="utf-8"))
        narration_wav = Path(manifest["narration_wav"])
        shots = manifest["shots"]
        total_duration = float(manifest["total_duration_sec"])

        vocab_prompt = " ".join(str(s["raw_text"]) for s in shots)[:450]
        whisper_words = transcribe_words_faster_whisper(
            narration_wav,
            model_size=whisper_model,
            initial_prompt=vocab_prompt,
        )

        aligned_all: list[WordTiming] = []
        for s in shots:
            s_start = float(s["start_sec"])
            s_speech_end = float(s["speech_end_sec"])
            # Slice Whisper words whose midpoint falls inside this shot window (with tiny margin)
            shot_wh = [
                w
                for w in whisper_words
                if (s_start - 0.08) <= ((w[1] + w[2]) * 0.5) <= (s_speech_end + 0.08)
            ]
            aligned_all.extend(
                align_shot_words(
                    str(s["raw_text"]),
                    shot_wh,
                    shot_id=int(s["shot_id"]),
                    shot_start=s_start,
                    shot_end=s_speech_end,
                )
            )

        chunks = build_kinetic_chunks(
            aligned_all,
            safe_zone,
            total_duration_sec=total_duration,
            width=width,
            height=height,
        )
        payload = {
            "schema_version": "1.0.0",
            "episode_id": manifest["episode_id"],
            "aspect_mode": aspect_mode,
            "whisper_model": whisper_model,
            "whisper_word_count": len(whisper_words),
            "aligned_word_count": len(aligned_all),
            "chunk_count": len(chunks),
            "total_duration_sec": total_duration,
            "safe_zone_9x16": safe_zone,
            "chunks": [asdict(c) for c in chunks],
        }

    captions_json_path = out_dir / "captions.json"
    captions_json_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")

    ass_text = render_ass_text(
        chunks,
        width=width,
        height=height,
        primary_accent_hex=str(colors.get("caption_active_primary", "#FFD60A")),
        secondary_accent_hex=str(colors.get("caption_active_secondary", "#00E5FF")),
        danger_accent_hex=str(colors.get("danger_red", "#FF2E4C")),
        safe_accent_hex=str(colors.get("safe_green", "#00E676")),
        font_name=font_name,
    )
    ass_path = out_dir / f"captions_{width}x{height}.ass"
    ass_path.write_text(ass_text, encoding="utf-8")
    # Also write canonical captions.ass alias pointing to the latest rendered resolution
    (out_dir / "captions.ass").write_text(ass_text, encoding="utf-8")

    print(
        f"OK: Generated {len(chunks)} kinetic caption chunks "
        f"({payload['whisper_word_count']} whisper words) -> {ass_path}"
    )
    return {**payload, "ass_path": str(ass_path), "captions_json_path": str(captions_json_path)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Align narration via faster-whisper and build ASS captions.")
    parser.add_argument("--manifest", type=Path, required=True, help="Path to tts_manifest.json.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Destination directory.")
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    parser.add_argument("--width", type=int, default=1080)
    parser.add_argument("--height", type=int, default=1920)
    parser.add_argument("--model", type=str, default="base.en", help="faster-whisper model (tiny.en or base.en).")
    parser.add_argument("--reuse-json", type=Path, default=None, help="Reuse existing captions.json timings.")
    args = parser.parse_args(argv)

    generate_captions(
        args.manifest,
        args.out_dir,
        brand_path=args.brand,
        width=args.width,
        height=args.height,
        whisper_model=args.model,
        reuse_captions_json=args.reuse_json,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
