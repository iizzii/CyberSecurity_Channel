"""Frame-accurate global timeline, renderer storyboards, closed captions and broadcast master mix.

Every segment boundary (title cards, shots, end screen, chapters) is quantized to an exact
number of video frames (48 kHz / fps samples), so independently rendered chapter videos can be
stream-concatenated and muxed against ONE continuous master audio track with zero drift.
"""

from __future__ import annotations

import hashlib
import json
import math
import re
import textwrap
import wave
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from src.audio.mixer import _apply_two_pass_loudnorm, _highpass_fft, _read_wav_float
from src.director.longform_schema import BlockMood, LongformDocumentary
from src.director.style import chapter_selection_storyboard, select_attacker_archetype
from src.longform.narration import SR, ChapterNarration
from src.longform.score import CueSpec, duck_gain, render_score, room_tone

MOOD_TO_CUE: dict[BlockMood, str] = {
    BlockMood.COLD_OPEN: "cold_open",
    BlockMood.INVESTIGATE: "investigate",
    BlockMood.TENSION: "tension",
    BlockMood.IMPACT: "impact",
    BlockMood.FREEZE: "silence",
    BlockMood.DEFENSE: "defense",
    BlockMood.RESOLVE: "resolve",
}
SFX_REL_DB: dict[str, float] = {
    "record_scratch": -5.0,
    "bass_drop": -7.0,
    "cash_drain": -10.0,
    "alarm_ping": -12.0,
    "glitch_zap": -12.0,
    "phone_buzz": -11.0,
    "pop_msg": -12.0,
    "typing_fast": -13.0,
    "whoosh": -12.0,
}
VOICE_TARGET_DBFS = -19.0
CHAPTER_VOICE_DBFS = -20.0
MUSIC_BELOW_VOICE_DB = 7.5
DUCK_DEPTH_DB = 8.5
CAPTION_MAX_CHARS = 84
CAPTION_LINE_CHARS = 42


def smooth_voice_level(
    mono: np.ndarray,
    target_dbfs: float = CHAPTER_VOICE_DBFS,
    max_boost_db: float = 5.0,
    max_cut_db: float = 5.0,
    hop_sec: float = 0.05,
    window_sec: float = 1.6,
) -> np.ndarray:
    """Gentle broadcast auto-leveler that evens out paragraph-to-paragraph voice dips without pumping."""
    x = np.asarray(mono, dtype=np.float64).reshape(-1)
    if x.size == 0:
        return x
    hop = max(1, int(hop_sec * SR))
    n_hops = int(math.ceil(x.size / hop))
    if n_hops < 4:
        return x
    padded = np.zeros(n_hops * hop, dtype=np.float64)
    padded[: x.size] = x
    frames = padded.reshape(n_hops, hop)
    rms = np.sqrt(np.mean(frames**2, axis=1) + 1e-12)
    peak = float(np.max(rms))
    if peak <= 1e-6:
        return x
    speech_thresh = max(peak * 0.06, 10.0 ** (-44.0 / 20.0))
    active = rms >= speech_thresh

    # Compute local active-speech RMS in a sliding window; hold neutral gain across pauses
    half_w = max(1, int(round((window_sec / hop_sec) / 2.0)))
    gain_db = np.zeros(n_hops, dtype=np.float64)
    last_db = 0.0
    for i in range(n_hops):
        if not active[i]:
            gain_db[i] = last_db
            continue
        lo = max(0, i - half_w)
        hi = min(n_hops, i + half_w + 1)
        win_act = rms[lo:hi][active[lo:hi]]
        if win_act.size > 0:
            loc_db = 20.0 * math.log10(max(float(np.sqrt(np.mean(win_act**2))), 1e-9))
            last_db = max(-max_cut_db, min(max_boost_db, target_dbfs - loc_db))
        gain_db[i] = last_db

    # Bidirectional exponential smoothing (~0.45s glide) so gain changes are completely inaudible
    alpha = math.exp(-hop_sec / 0.45)
    for i in range(1, n_hops):
        gain_db[i] = alpha * gain_db[i - 1] + (1.0 - alpha) * gain_db[i]
    for i in range(n_hops - 2, -1, -1):
        gain_db[i] = alpha * gain_db[i + 1] + (1.0 - alpha) * gain_db[i]

    centers = (np.arange(n_hops) + 0.5) * hop
    env_gain = 10.0 ** (np.interp(np.arange(x.size), centers, gain_db) / 20.0)
    return x * env_gain


def fast_voice_compress(
    mono: np.ndarray, threshold_db: float = -16.0, ratio: float = 2.8, window_sec: float = 0.015
) -> np.ndarray:
    """Soft RMS-envelope compressor (moving-average envelope via cumulative sums, O(N))."""
    x = np.asarray(mono, dtype=np.float64).reshape(-1)
    if x.size == 0:
        return x
    win = max(1, int(SR * window_sec))
    csum = np.concatenate(([0.0], np.cumsum(np.abs(x))))
    half = win // 2
    idx = np.arange(x.size)
    lo = np.clip(idx - half, 0, x.size)
    hi = np.clip(idx - half + win, 0, x.size)
    env = (csum[hi] - csum[lo]) / np.maximum(hi - lo, 1)
    gain = np.ones_like(env)
    thresh = 10.0 ** (threshold_db / 20.0)
    over = env > thresh
    if np.any(over):
        excess_db = 20.0 * np.log10(np.maximum(env[over], 1e-12)) - threshold_db
        gain[over] = 10.0 ** ((-excess_db * (1.0 - 1.0 / ratio)) / 20.0)
    return x * gain


def samples_per_frame(fps: int) -> int:
    if fps <= 0 or SR % fps != 0:
        raise ValueError(f"fps={fps} must evenly divide {SR} Hz (use 24, 25, 30, 48, 50 or 60).")
    return SR // fps


def quantize(sec: float, spf: int) -> int:
    """Round seconds to the nearest whole video frame, returned in samples."""
    return int(round(max(sec, 0.0) * SR / spf)) * spf


def format_timestamp(seconds: float) -> str:
    total = max(0, int(math.floor(seconds + 1e-6)))
    hours, rem = divmod(total, 3600)
    mins, secs = divmod(rem, 60)
    return f"{hours}:{mins:02d}:{secs:02d}" if hours else f"{mins:02d}:{secs:02d}"


@dataclass
class SegShot:
    kind: str  # "card" | "shot" | "end_screen"
    start: int
    end: int
    chapter_index: int
    shot_index: int | None
    block_index: int | None
    text: str
    speech_start: float | None
    speech_end: float | None


@dataclass
class ChapterSegment:
    index: int
    chapter_id: str
    start: int
    end: int
    shots: list[SegShot]
    threat_from: int | None
    threat_to: int | None

    def frame_count(self, fps: int) -> int:
        return (self.end - self.start) // samples_per_frame(fps)


def build_timeline(
    doc: LongformDocumentary, narrations: list[ChapterNarration], fps: int
) -> tuple[list[ChapterSegment], np.ndarray]:
    """Lay out cards, narrated shots and the end screen on one frame-quantized global timeline."""
    if len(narrations) != len(doc.chapters):
        raise ValueError("narrations must match chapters 1:1")
    spf = samples_per_frame(fps)
    cursor = 0
    prev_threat = 0
    segments: list[ChapterSegment] = []
    voice_parts: list[np.ndarray] = []
    for ci, (chapter, nar) in enumerate(zip(doc.chapters, narrations, strict=True)):
        ch_start = cursor
        local = 0
        shots: list[SegShot] = []
        if chapter.show_title_card:
            card_n = quantize(doc.title_card_sec, spf)
            shots.append(SegShot("card", ch_start, ch_start + card_n, ci, None, None, chapter.chapter_title, None, None))
            voice_parts.append(np.zeros(card_n, dtype=np.float32))
            local = card_n
        base = local
        bounds = [base + quantize(t.visual_start, spf) for t in nar.shots]
        bounds.append(base + quantize(nar.shots[-1].visual_end, spf))
        bounds[0] = base
        for k in range(1, len(bounds)):
            if bounds[k] < bounds[k - 1] + spf:
                bounds[k] = bounds[k - 1] + spf
        nar_len = bounds[-1] - base
        audio = np.zeros(nar_len, dtype=np.float32)
        take = min(nar_len, nar.audio.shape[0])
        audio[:take] = nar.audio[:take]
        voice_parts.append(audio)
        audio_origin = (ch_start + base) / SR
        for k, t in enumerate(nar.shots):
            shots.append(
                SegShot(
                    "shot",
                    ch_start + bounds[k],
                    ch_start + bounds[k + 1],
                    ci,
                    t.shot_index,
                    t.block_index,
                    t.text,
                    audio_origin + t.speech_start if t.speech_start is not None else None,
                    audio_origin + t.speech_end if t.speech_end is not None else None,
                )
            )
        local = bounds[-1]
        if ci == len(doc.chapters) - 1:
            end_n = quantize(doc.end_screen_sec, spf)
            shots.append(SegShot("end_screen", ch_start + local, ch_start + local + end_n, ci, None, None, "", None, None))
            voice_parts.append(np.zeros(end_n, dtype=np.float32))
            local += end_n
        threat_to = chapter.threat_level
        segments.append(
            ChapterSegment(
                ci,
                chapter.chapter_id,
                ch_start,
                ch_start + local,
                shots,
                prev_threat if threat_to is not None else None,
                threat_to,
            )
        )
        if threat_to is not None:
            prev_threat = threat_to
        cursor += local
    voice = np.concatenate(voice_parts).astype(np.float32)
    if voice.shape[0] != cursor:
        raise RuntimeError(f"Timeline/voice length mismatch: {voice.shape[0]} != {cursor}")
    return segments, voice


DEFAULT_END_SCREEN_SUBTITLE = "Real scams, exposed. New breakdowns every week."
END_SCREEN_SUBTITLE = DEFAULT_END_SCREEN_SUBTITLE  # backwards-compatible alias


def end_screen_subtitle(brand_path: Path = Path("config/brand.json")) -> str:
    """Outro copy from config/brand.json (video.longform.end_screen_subtitle) so cadence claims stay accurate."""
    try:
        data = json.loads(brand_path.read_text(encoding="utf-8"))
        value = str(((data.get("video") or {}).get("longform") or {}).get("end_screen_subtitle") or "").strip()
    except (OSError, ValueError, AttributeError):
        value = ""
    return value[:120] or DEFAULT_END_SCREEN_SUBTITLE


def chapter_storyboard(
    doc: LongformDocumentary,
    seg: ChapterSegment,
    fps: int,
    *,
    total_samples: int | None = None,
    chapter_marks: list[float] | None = None,
) -> dict[str, Any]:
    """Renderer input (``longform-2``) for one chapter: frame-exact shots + 2D graphic payloads."""
    spf = samples_per_frame(fps)
    chapter = doc.chapters[seg.index]
    src_shots = chapter.all_shots()
    total = int(total_samples) if total_samples else seg.end
    out: list[dict[str, Any]] = []
    for i, s in enumerate(seg.shots, start=1):
        dur = round((s.end - s.start) / SR, 6)
        base: dict[str, Any] = {
            "shot_id": i,
            "kind": s.kind,
            "start_frame": (s.start - seg.start) // spf,
            "frame_count": (s.end - s.start) // spf,
            "actual_duration_sec": dur,
            "duration_sec": dur,
            "set_id": None,
            "camera_move": "static",
            "actors": [],
            "screen_ui": None,
            "props": [],
            "sfx": "none",
            "hud_label": None,
            "beat_label": None,
            "beat": None,
            "mood": None,
            "music_mood": "card" if s.kind == "card" else "resolve",
            "narration_text": "",
            "graphic": None,
        }
        if s.kind == "card":
            base["graphic"] = {
                "type": "title_card",
                "kicker": chapter.card_kicker,
                "title": chapter.chapter_title,
                "subtitle": chapter.card_subtitle,
                "source": chapter.source_name,
                "threat_from": seg.threat_from,
                "threat_to": seg.threat_to,
                "threat_label": chapter.threat_label,
                "chapter_kind": chapter.kind,
            }
        elif s.kind == "end_screen":
            base["graphic"] = {
                "type": "end_screen",
                "kicker": "TRAPBLOCK",
                "title": doc.title,
                "subtitle": end_screen_subtitle(),
            }
        else:
            src = src_shots[int(s.shot_index or 0)].model_dump(mode="json")
            base.update(
                {
                    "set_id": src["set_id"],
                    "camera_move": src["camera_move"],
                    "actors": src["actors"],
                    "screen_ui": src["screen_ui"],
                    "props": src["props"],
                    "sfx": src["sfx"],
                    "beat_label": src["beat_label"],
                    "narration_text": src["narration_text"],
                    "graphic": src["graphic"],
                }
            )
            if s.block_index is not None:
                mood = chapter.blocks[s.block_index].mood
                base["mood"] = mood.value
                base["music_mood"] = MOOD_TO_CUE[mood]
        out.append(base)
    return {
        "storyboard_schema": "longform-2",
        "episode_id": chapter.chapter_id,
        "title": chapter.chapter_title,
        "longform": True,
        "chapter_index": seg.index,
        "chapter_count": len(doc.chapters),
        "chapter_kind": chapter.kind,
        "chapter_label": chapter.hud_chapter_label,
        "source_name": chapter.source_name,
        "threat_level": seg.threat_to,
        "threat_from": seg.threat_from,
        "threat_label": chapter.threat_label,
        "fps": fps,
        "total_frames": (seg.end - seg.start) // spf,
        "global_offset_sec": round(seg.start / SR, 6),
        "documentary_total_sec": round(total / SR, 6),
        "chapter_marks": list(chapter_marks) if chapter_marks else [0.0],
        "caption_mode": doc.caption_mode,
        # Renderer casting hints: each chapter is a different real case, so it gets its own cast.
        # The attacker is always one of the four black & red ATTACKER_POOL archetypes, picked from
        # the chapter's threat category (config/style_guide.json).
        "victim_persona": chapter.victim_persona.value if chapter.victim_persona else None,
        "scammer_persona": select_attacker_archetype(chapter_selection_storyboard(chapter)),
        "authority_persona": chapter.authority_persona.value if chapter.authority_persona else None,
        "shots": out,
    }


def build_storyboards(doc: LongformDocumentary, segments: list[ChapterSegment], fps: int) -> list[dict[str, Any]]:
    """Build every chapter storyboard with shared global progress metadata."""
    if not segments:
        return []
    total = segments[-1].end
    marks = [round(seg.start / total, 6) for seg in segments]
    return [chapter_storyboard(doc, seg, fps, total_samples=total, chapter_marks=marks) for seg in segments]


# ---------------------------------------------------------------------------
# Captions (SRT closed captions + optional clean burned ASS subtitles)
# ---------------------------------------------------------------------------


def _split_text(text: str, limit: int = CAPTION_MAX_CHARS) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= limit:
        return [text]
    parts = [p for p in re.split(r"(?<=[.!?;:—])\s+", text) if p]
    refined: list[str] = []
    for part in parts:
        if len(part) <= limit:
            refined.append(part)
            continue
        sub = [p for p in re.split(r"(?<=,)\s+", part) if p]
        for piece in sub:
            if len(piece) <= limit:
                refined.append(piece)
            else:
                refined.extend(textwrap.wrap(piece, limit))
    chunks: list[str] = []
    cur = ""
    for piece in refined:
        cand = f"{cur} {piece}".strip()
        if len(cand) <= limit:
            cur = cand
        else:
            if cur:
                chunks.append(cur)
            cur = piece
    if cur:
        chunks.append(cur)
    return chunks


def caption_cues(segments: list[ChapterSegment]) -> list[tuple[float, float, str]]:
    narrated = [
        s for seg in segments for s in seg.shots if s.kind == "shot" and s.speech_start is not None and s.text.strip()
    ]
    cues: list[tuple[float, float, str]] = []
    for i, s in enumerate(narrated):
        start = float(s.speech_start or 0.0)
        end = float(s.speech_end or start) + 0.25
        if i + 1 < len(narrated):
            end = min(end, float(narrated[i + 1].speech_start or end) - 0.04)
        end = max(end, start + 0.7)
        chunks = _split_text(s.text)
        total_chars = float(sum(len(c) for c in chunks)) or 1.0
        cur = start
        for chunk in chunks:
            span = (end - start) * len(chunk) / total_chars
            cues.append((round(cur, 3), round(cur + span, 3), chunk))
            cur += span
    fixed: list[tuple[float, float, str]] = []
    for start, end, text in cues:
        if fixed and start < fixed[-1][1]:
            start = fixed[-1][1]
        fixed.append((start, max(end, start + 0.3), text))
    return fixed


def _srt_time(sec: float) -> str:
    ms = int(round(max(sec, 0.0) * 1000))
    h, rem = divmod(ms, 3_600_000)
    m, rem = divmod(rem, 60_000)
    s, ms = divmod(rem, 1000)
    return f"{h:02d}:{m:02d}:{s:02d},{ms:03d}"


def wrap_caption(text: str, width: int = CAPTION_LINE_CHARS) -> list[str]:
    lines = textwrap.wrap(text, width) or [text]
    if len(lines) > 2:
        lines = textwrap.wrap(text, max(width, math.ceil(len(text) / 2) + 4))
    return lines


def build_srt(cues: list[tuple[float, float, str]]) -> str:
    blocks = []
    for idx, (start, end, text) in enumerate(cues, start=1):
        blocks.append(f"{idx}\n{_srt_time(start)} --> {_srt_time(end)}\n" + "\n".join(wrap_caption(text)) + "\n")
    return "\n".join(blocks)


def _ass_time(sec: float) -> str:
    cs = int(round(max(sec, 0.0) * 100))
    h, rem = divmod(cs, 360_000)
    m, rem = divmod(rem, 6_000)
    s, cs = divmod(rem, 100)
    return f"{h}:{m:02d}:{s:02d}.{cs:02d}"


def build_ass_subtitles(cues: list[tuple[float, float, str]], width: int, height: int) -> str:
    """Clean documentary subtitles (sentence chunks, no kinetic pop) for optional burn-in."""
    scale = height / 1080.0
    header = [
        "[Script Info]",
        "Title: TrapBlock Documentary Subtitles",
        "ScriptType: v4.00+",
        f"PlayResX: {width}",
        f"PlayResY: {height}",
        "WrapStyle: 0",
        "ScaledBorderAndShadow: yes",
        "",
        "[V4+ Styles]",
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, "
        "Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, "
        "MarginR, MarginV, Encoding",
        f"Style: Sub,Montserrat,{int(round(44 * scale))},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,-1,0,0,0,100,100,0,0,1,"
        f"{round(2.4 * scale, 2)},{round(1.2 * scale, 2)},2,{int(160 * scale)},{int(160 * scale)},{int(64 * scale)},1",
        "",
        "[Events]",
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text",
    ]
    events = []
    for start, end, text in cues:
        safe = "\\N".join(wrap_caption(text)).replace("{", "(").replace("}", ")")
        events.append(f"Dialogue: 0,{_ass_time(start)},{_ass_time(end)},Sub,,0,0,0,,{safe}")
    return "\n".join(header + events) + "\n"


# ---------------------------------------------------------------------------
# Music plan + master mix
# ---------------------------------------------------------------------------


def plan_music(doc: LongformDocumentary, segments: list[ChapterSegment]) -> tuple[list[CueSpec], list[int]]:
    seed_base = int(hashlib.sha256(doc.documentary_id.encode()).hexdigest()[:8], 16)
    cues: list[CueSpec] = []
    riser_ends: list[int] = []
    for seg in segments:
        chapter = doc.chapters[seg.index]
        groups: dict[int, list[SegShot]] = {}
        for s in seg.shots:
            if s.kind == "card":
                cues.append(CueSpec("card", s.start, s.end, seed_base + seg.index * 101 + 1))
                if s.start > 0:
                    riser_ends.append(s.start)
            elif s.kind == "end_screen":
                cues.append(CueSpec("resolve", s.start, s.end, seed_base + 9001))
            elif s.block_index is not None:
                groups.setdefault(s.block_index, []).append(s)
        for b_idx, shots in sorted(groups.items()):
            kind = MOOD_TO_CUE[chapter.blocks[b_idx].mood]
            intensity = (0.3, 1.0) if kind == "tension" else (0.5, 0.9)
            cues.append(CueSpec(kind, shots[0].start, shots[-1].end, seed_base + seg.index * 101 + b_idx * 7 + 3, intensity))
    return cues, riser_ends


def _active_rms_db(x: np.ndarray) -> float:
    mono = np.asarray(x, dtype=np.float64).reshape(-1)
    if mono.size == 0:
        return -120.0
    hop = int(0.05 * SR)
    n = mono.size // hop
    if n == 0:
        return -120.0
    frames = mono[: n * hop].reshape(n, hop)
    rms = np.sqrt(np.mean(frames**2, axis=1))
    peak = float(np.max(rms))
    if peak <= 1e-9:
        return -120.0
    active = rms[rms >= peak * 0.05]
    return 20.0 * math.log10(max(float(np.sqrt(np.mean(active**2))), 1e-9))


def _place_sfx(out: np.ndarray, clip: np.ndarray, start: int, gain: float) -> None:
    if start >= out.shape[0]:
        return
    end = min(out.shape[0], start + clip.shape[0])
    out[start:end] += (clip[: end - start] * gain).astype(np.float32)


def write_stereo_wav(path: Path, stereo: np.ndarray) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(stereo, -0.99, 0.99) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        wf.setframerate(SR)
        wf.writeframes(pcm.tobytes())


def build_master_audio(
    doc: LongformDocumentary,
    segments: list[ChapterSegment],
    voice: np.ndarray,
    out_dir: Path,
    *,
    audio_bank_dir: Path = Path("assets/audio"),
) -> dict[str, Any]:
    """Voice processing + cue-based score + SFX + sidechain ducking + two-pass -14 LUFS master."""
    total_n = voice.shape[0]
    proc = np.zeros(total_n, dtype=np.float32)
    for seg in segments:
        chunk = voice[seg.start : seg.end].astype(np.float64)
        if chunk.size and float(np.max(np.abs(chunk))) > 1e-5:
            chunk = _highpass_fft(chunk, cutoff_hz=75.0)
            level_db = _active_rms_db(chunk)
            if level_db > -110.0:
                chunk = chunk * 10.0 ** ((CHAPTER_VOICE_DBFS - level_db) / 20.0)
            chunk = smooth_voice_level(chunk, target_dbfs=CHAPTER_VOICE_DBFS)
            chunk = fast_voice_compress(chunk)
        proc[seg.start : seg.end] = chunk.astype(np.float32)
    voice_db = _active_rms_db(proc)
    if voice_db > -110.0:
        proc *= np.float32(10.0 ** ((VOICE_TARGET_DBFS - voice_db) / 20.0))

    cues, riser_ends = plan_music(doc, segments)
    score = render_score(cues, total_n, riser_ends=riser_ends)
    music_db = _active_rms_db(score[:, 0])
    music_gain = 10.0 ** (((VOICE_TARGET_DBFS - MUSIC_BELOW_VOICE_DB) - music_db) / 20.0) if music_db > -110 else 1.0
    gains = duck_gain(proc, total_n, depth_db=DUCK_DEPTH_DB, attack_sec=0.08, release_sec=0.65)
    mix = score * np.float32(music_gain)
    mix *= gains[:, None]
    del score

    voice_lin = 10.0 ** (VOICE_TARGET_DBFS / 20.0)
    sfx_events: list[dict[str, Any]] = []
    cache: dict[str, np.ndarray] = {}
    for seg in segments:
        chapter = doc.chapters[seg.index]
        src_shots = chapter.all_shots()
        for s in seg.shots:
            sfx = "whoosh" if s.kind == "card" else (
                src_shots[int(s.shot_index)].sfx.value if s.kind == "shot" and s.shot_index is not None else "none"
            )
            if sfx == "none" or not re.fullmatch(r"[a-z_]+", sfx):
                continue
            path = audio_bank_dir / f"{sfx}.wav"
            if not path.is_file():
                continue
            if sfx not in cache:
                clip, _ = _read_wav_float(path)
                cache[sfx] = clip.astype(np.float32)
            clip = cache[sfx]
            clip_rms = math.sqrt(float(np.mean(clip.astype(np.float64) ** 2))) or 1e-6
            gain = voice_lin * 10.0 ** (SFX_REL_DB.get(sfx, -12.0) / 20.0) / clip_rms
            peak = float(np.max(np.abs(clip))) * gain
            if peak > 0.5:
                gain *= 0.5 / peak
            _place_sfx(mix, clip, s.start, gain)
            sfx_events.append({"sfx": sfx, "at_sec": round(s.start / SR, 3)})

    mix += proc[:, None]
    # Subtle continuous documentary room-tone floor (-44 dBFS) so pauses never drop to sterile dead air
    bed = room_tone(total_n, seed=404).astype(np.float32)
    bed_rms = math.sqrt(float(np.mean(bed.astype(np.float64) ** 2))) or 1e-6
    bed_target = 10.0 ** (-44.0 / 20.0)
    mix += bed * np.float32(bed_target / bed_rms)
    # Clean master fade-in (20ms) and smooth documentary cosine fade-out (1.5s) at end screen
    fi = min(int(0.02 * SR), mix.shape[0] // 4)
    fo = min(int(1.5 * SR), mix.shape[0] // 4)
    if fi > 0:
        mix[:fi] *= (0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, fi, dtype=np.float32)))[:, None]
    if fo > 0:
        mix[-fo:] *= (0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, fo, dtype=np.float32)))[:, None]
    peak = float(np.max(np.abs(mix))) if mix.size else 0.0
    if peak > 0.95:
        mix *= np.float32(0.95 / peak)
    raw_path = out_dir / "raw_master_mix.wav"
    master_path = out_dir / "master_audio.wav"
    write_stereo_wav(raw_path, mix)
    del mix
    loud = _apply_two_pass_loudnorm(raw_path, master_path, target_lufs=-14.0, true_peak=-3.0)
    raw_path.unlink(missing_ok=True)
    return {
        "master_audio": str(master_path),
        "duration_sec": round(total_n / SR, 3),
        "measured_lufs": round(float(loud["input_i"]), 2),
        "true_peak_dbtp": round(float(loud["input_tp"]), 2),
        "cue_count": len(cues),
        "riser_count": len(riser_ends),
        "sfx_count": len(sfx_events),
        "music_gain_db": round(20.0 * math.log10(max(music_gain, 1e-9)), 2),
    }
