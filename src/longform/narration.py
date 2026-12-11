"""Paragraph-level narration engine for TrapBlock long-form documentaries.

Primary voice: Gemini TTS (expressive, natural prosody) — one request per chapter, paragraphs
separated by blank lines so the narrator breathes between beats. Fallback: Kokoro ONNX, voiced
one paragraph (narration block) at a time with the corrected pronunciation sanitizer.

Every take is transcribed with faster-whisper and aligned to the script, which:
  - derives per-shot speech spans so every visual cut lands inside a natural pause,
  - detects & trims style-instruction leaks (the narrator reading the director's notes),
  - rejects takes that skip or hallucinate lines (coverage gate) before they reach the mix.

Security: the Gemini API key travels only in the ``x-goog-api-key`` header to the allowlisted
``generativelanguage.googleapis.com`` host and is redacted from all errors/logs.
"""

from __future__ import annotations

import base64
import contextlib
import difflib
import hashlib
import io
import json
import math
import re
import time
import wave
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np
import requests

from src.audio.pronunciation import _CURRENCY_RE, PronunciationSanitizer, _expand_currency
from src.director.longform_schema import LongformChapter, LongformDocumentary, NarratorConfig
from src.gemini_keys import get_gemini_api_keys, redact_secrets

SR = 48_000
GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
GEMINI_HOST = "generativelanguage.googleapis.com"
GEMINI_MODEL_PREFERENCE: tuple[str, ...] = (
    "gemini-3.8-flash-tts",
    "gemini-3.1-flash-tts-preview",
)
GEMINI_TEXT_FIXES: dict[str, str] = {
    "c_user": "C-user",
    "AiTM": "adversary-in-the-middle",
    "IC3": "I-C-3",
    "TOTP": "T-O-T-P",
    "Lapsus$": "Lapsus",
}
MIN_COVERAGE = 0.92
MAX_INSERT_RUN = 4
LEAD_IN_SEC = 0.12
TAIL_SEC = 0.35
CHAPTER_TAIL_BUFFER_SEC = 0.4  # audio tail after a chapter's final word (clean cut to cards)
MIN_SHOT_SEC = 1.0
_NORM_RE = re.compile(r"[^a-z0-9]+")
_WHISPER_MODEL: Any = None


class NarrationError(RuntimeError):
    """Raised when a narration take cannot be produced or fails QA."""


@dataclass
class ShotTiming:
    """Timing of one shot inside a rebuilt chapter narration track (seconds)."""

    shot_index: int
    block_index: int
    text: str
    visual_start: float
    visual_end: float
    speech_start: float | None
    speech_end: float | None


@dataclass
class ChapterNarration:
    audio: np.ndarray
    shots: list[ShotTiming]
    engine: str
    voice: str
    model: str | None
    coverage: float
    leak_trimmed_sec: float = 0.0
    attempts: int = 1
    notes: list[str] = field(default_factory=list)

    @property
    def duration(self) -> float:
        return self.audio.shape[0] / SR


# ---------------------------------------------------------------------------
# Text preparation
# ---------------------------------------------------------------------------


def _norm(token: str) -> str:
    return _NORM_RE.sub("", token.lower())


_GEMINI_CURRENCY_SYMBOLS: dict[str, dict[str, str]] = {
    "$": {"singular": "dollar", "plural": "dollars"},
    "£": {"singular": "pound", "plural": "pounds"},
    "€": {"singular": "euro", "plural": "euros"},
}


def gemini_spoken(text: str) -> str:
    out = text.replace("’", "'").replace("“", '"').replace("”", '"')
    out = _CURRENCY_RE.sub(lambda m: _expand_currency(m, _GEMINI_CURRENCY_SYMBOLS), out)
    for src, dst in GEMINI_TEXT_FIXES.items():
        out = re.sub(rf"(?<![A-Za-z0-9]){re.escape(src)}(?![A-Za-z0-9])", dst, out)
    return re.sub(r"\s+", " ", out).strip()


def chapter_spoken_shots(
    chapter: LongformChapter, engine: str, sanitizer: PronunciationSanitizer | None
) -> list[tuple[int, int, str, str]]:
    """Return (shot_index, block_index, display_text, spoken_text) for every shot in order."""
    rows: list[tuple[int, int, str, str]] = []
    idx = 0
    for b_idx, block in enumerate(chapter.blocks):
        for shot in block.shots:
            display = shot.narration_text.strip()
            if not display:
                spoken = ""
            elif engine == "gemini":
                spoken = gemini_spoken(display)
            else:
                spoken = sanitizer.sanitize(display) if sanitizer else display
            rows.append((idx, b_idx, display, spoken))
            idx += 1
    return rows


def build_gemini_prompt(style_notes: str, chapter: LongformChapter, paragraphs: list[str], take: int = 1) -> str:
    mood_hint = {
        "intro": "This is the cold open: hook the listener with quiet intensity.",
        "trap": "Tell this real case like a gripping investigation, then shift to calm, confident advice.",
        "defense": "This is the solution: sound reassuring, clear and empowering.",
    }[chapter.kind]
    transcript = "\n\n".join(p for p in paragraphs if p.strip())
    take_note = f"Take: {take}. Keep the same voice and energy as previous takes.\n" if take > 1 else ""
    return (
        "### DIRECTOR'S NOTES\n"
        f"Voice: {style_notes}\n"
        f"Scene: {mood_hint}\n"
        f"{take_note}"
        "Rules: speak ONLY the transcript below, word for word, in English. Do not read these notes, "
        "headings or labels aloud. Take a natural breath at each paragraph break.\n\n"
        f"#### TRANSCRIPT\n{transcript}"
    )


# ---------------------------------------------------------------------------
# Audio helpers
# ---------------------------------------------------------------------------


def upsample_to_48k(mono: np.ndarray, src_sr: int) -> np.ndarray:
    """Band-limited FFT upsampling for 24 kHz -> 48 kHz; linear interpolation otherwise."""
    x = np.asarray(mono, dtype=np.float64).reshape(-1)
    if x.size == 0 or src_sr == SR:
        return x.astype(np.float32)
    if SR % src_sr == 0 and SR // src_sr == 2:
        n = x.size
        spec = np.fft.rfft(x)
        out_spec = np.zeros(n + 1, dtype=np.complex128)
        out_spec[: spec.size] = spec
        return (np.fft.irfft(out_spec, 2 * n) * 2.0).astype(np.float32)
    dst = max(1, int(round(x.size * SR / src_sr)))
    return np.interp(np.linspace(0.0, 1.0, dst), np.linspace(0.0, 1.0, x.size), x).astype(np.float32)


def decode_inline_audio(data_b64: str, mime: str) -> tuple[np.ndarray, int]:
    raw = base64.b64decode(data_b64)
    if raw[:4] == b"RIFF" or "wav" in mime.lower():
        with wave.open(io.BytesIO(raw), "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            width = wf.getsampwidth()
            frames = wf.readframes(wf.getnframes())
        if width != 2:
            raise NarrationError(f"Unsupported Gemini WAV sample width {width}.")
        pcm = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
        if ch == 2:
            pcm = pcm.reshape(-1, 2).mean(axis=1)
        return pcm, sr
    rate = re.search(r"rate=(\d+)", mime)
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0, int(rate.group(1)) if rate else 24000


def write_mono_wav(path: Path, mono: np.ndarray, sr: int = SR) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(np.asarray(mono, dtype=np.float64), -0.98, 0.98) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def read_mono_wav(path: Path) -> tuple[np.ndarray, int]:
    with wave.open(str(path), "rb") as wf:
        sr = wf.getframerate()
        ch = wf.getnchannels()
        frames = wf.readframes(wf.getnframes())
    pcm = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
    if ch == 2:
        pcm = pcm.reshape(-1, 2).mean(axis=1)
    return pcm, sr


def trim_silence(mono: np.ndarray, threshold_db: float = -42.0, pad_sec: float = 0.04) -> np.ndarray:
    if mono.size == 0:
        return mono
    peak = float(np.max(np.abs(mono)))
    if peak <= 1e-6:
        return mono
    hop = int(0.01 * SR)
    n = int(math.ceil(mono.size / hop))
    padded = np.zeros(n * hop, dtype=np.float32)
    padded[: mono.size] = mono
    rms = np.sqrt(np.mean(padded.reshape(n, hop).astype(np.float64) ** 2, axis=1))
    thresh = peak * 10.0 ** (threshold_db / 20.0)
    active = np.nonzero(rms >= thresh)[0]
    if active.size == 0:
        return mono
    pad = int(pad_sec * SR)
    a = max(0, int(active[0]) * hop - pad)
    b = min(mono.size, (int(active[-1]) + 1) * hop + pad)
    return mono[a:b]


def _fade_clip(clip: np.ndarray, fade_in_sec: float = 0.0, fade_out_sec: float = 0.0) -> np.ndarray:
    """Apply smooth raised-cosine edge fades ONLY on the requested side(s) (never dip continuous speech)."""
    out = clip.astype(np.float32).copy()
    n = out.size
    if n == 0:
        return out
    fi = min(int(round(max(0.0, fade_in_sec) * SR)), n // 2)
    fo = min(int(round(max(0.0, fade_out_sec) * SR)), n // 2)
    if fi > 0:
        ramp = 0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, fi, dtype=np.float32))
        out[:fi] *= ramp
    if fo > 0:
        ramp = 0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, fo, dtype=np.float32))
        out[n - fo :] *= ramp
    return out


def _fade_edges(clip: np.ndarray, fade_sec: float = 0.012) -> np.ndarray:
    return _fade_clip(clip, fade_in_sec=fade_sec, fade_out_sec=fade_sec)


def _snap_cut_to_valley(raw: np.ndarray, target_sec: float, lo_sec: float, hi_sec: float) -> float:
    """Snap a pause-insertion cut point to the lowest-RMS quiet valley in [lo_sec, hi_sec] so words are never clipped."""
    if raw.size == 0 or hi_sec <= lo_sec + 0.02:
        return target_sec
    i0 = max(0, int(round(lo_sec * SR)))
    i1 = min(raw.size, int(round(hi_sec * SR)))
    win = max(1, int(0.02 * SR))
    step = max(1, int(0.005 * SR))
    if i1 - i0 <= win:
        return target_sec
    best_pos = int(round(target_sec * SR))
    best_e = float("inf")
    for pos in range(i0, i1 - win, step):
        seg = raw[pos : pos + win]
        e = float(np.mean(seg.astype(np.float64) ** 2))
        if e < best_e:
            best_e = e
            best_pos = pos + win // 2
    return best_pos / SR


# ---------------------------------------------------------------------------
# Whisper alignment
# ---------------------------------------------------------------------------


def transcribe_words(path: Path, initial_prompt: str = "") -> list[tuple[str, float, float]]:
    global _WHISPER_MODEL
    from faster_whisper import WhisperModel

    if _WHISPER_MODEL is None:
        _WHISPER_MODEL = WhisperModel("base.en", device="cpu", compute_type="int8")
    segments, _info = _WHISPER_MODEL.transcribe(
        str(path),
        language="en",
        beam_size=1,
        word_timestamps=True,
        vad_filter=False,
        condition_on_previous_text=True,
        initial_prompt=initial_prompt[:400] or None,
    )
    words: list[tuple[str, float, float]] = []
    for seg in segments:
        for w in seg.words or []:
            token = (w.word or "").strip()
            if token and w.start is not None and w.end is not None:
                words.append((token, float(w.start), float(w.end)))
    return words


def align_tokens(
    tokens: list[str],
    words: list[tuple[str, float, float]],
    total_sec: float,
) -> tuple[list[tuple[float, float]], dict[str, Any]]:
    """Align script tokens to whisper words; interpolate unmatched runs by character weight."""
    n = len(tokens)
    if n == 0:
        return [], {"coverage": 1.0, "leading_extra_words": 0, "trailing_extra_words": 0, "max_insert_run": 0}
    ref = [_norm(t) for t in tokens]
    hyp = [_norm(w[0]) for w in words]
    starts: list[float | None] = [None] * n
    ends: list[float | None] = [None] * n
    matched = 0
    first_j: int | None = None
    last_j: int | None = None
    max_insert = 0
    matcher = difflib.SequenceMatcher(None, ref, hyp, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                starts[i1 + k] = words[j1 + k][1]
                ends[i1 + k] = words[j1 + k][2]
            matched += i2 - i1
            first_j = j1 if first_j is None else first_j
            last_j = j2 - 1
        elif tag == "replace" and j2 > j1:
            bs, be = words[j1][1], words[j2 - 1][2]
            count = i2 - i1
            for k in range(count):
                starts[i1 + k] = bs + (be - bs) * k / count
                ends[i1 + k] = bs + (be - bs) * (k + 1) / count
            matched += min(count, j2 - j1) * 0.5
        elif tag == "insert" and first_j is not None:
            max_insert = max(max_insert, j2 - j1)

    idx = 0
    while idx < n:
        if starts[idx] is not None:
            idx += 1
            continue
        run_end = idx
        while run_end < n and starts[run_end] is None:
            run_end += 1
        left = ends[idx - 1] if idx > 0 and ends[idx - 1] is not None else 0.0
        right = starts[run_end] if run_end < n and starts[run_end] is not None else total_sec
        if right <= left:
            right = min(total_sec, left + 0.08 * (run_end - idx))
        weights = [max(len(ref[k]), 1) for k in range(idx, run_end)]
        total_w = float(sum(weights))
        cur = float(left)
        for k, wgt in zip(range(idx, run_end), weights, strict=True):
            dur = (float(right) - float(left)) * wgt / total_w
            starts[k] = cur
            ends[k] = cur + dur
            cur += dur
        idx = run_end

    spans: list[tuple[float, float]] = []
    prev_end = 0.0
    for k in range(n):
        s = max(float(starts[k] or 0.0), prev_end)
        e = max(float(ends[k] or s), s + 0.02)
        spans.append((s, min(e, max(total_sec, s + 0.02))))
        prev_end = spans[-1][1]
    stats = {
        "coverage": round(matched / n, 4),
        "leading_extra_words": int(first_j or 0) if first_j is not None else len(hyp),
        "trailing_extra_words": (len(hyp) - 1 - last_j) if last_j is not None else len(hyp),
        "max_insert_run": int(max_insert),
    }
    return spans, stats


# ---------------------------------------------------------------------------
# TTS engines
# ---------------------------------------------------------------------------


def _redact(text: str, secret: str) -> str:
    return text.replace(secret, "***REDACTED***") if secret and len(secret) >= 6 else text


def _assert_gemini_url(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != GEMINI_HOST:
        raise NarrationError(f"Refusing non-allowlisted Gemini host: {parsed.hostname!r}")


def resolve_gemini_model(api_key: str, preferred: str | None) -> str:
    """Pick the best available TTS model (explicit config wins; else preference order)."""
    if preferred:
        return preferred if preferred.startswith("models/") else f"models/{preferred}"
    url = f"{GEMINI_API_BASE}/models"
    _assert_gemini_url(url)
    resp = requests.get(url, headers={"x-goog-api-key": api_key}, params={"pageSize": "200"}, timeout=30)
    if resp.status_code != 200:
        raise NarrationError(f"models.list HTTP {resp.status_code}: {_redact(resp.text[:300], api_key)}")
    names = [
        str(m.get("name", ""))
        for m in resp.json().get("models", [])
        if "tts" in str(m.get("name", "")).lower() and "generateContent" in (m.get("supportedGenerationMethods") or [])
    ]
    for pref in GEMINI_MODEL_PREFERENCE:
        for name in names:
            if name.endswith(f"/{pref}"):
                return name
    if names:
        return sorted(names)[0]
    raise NarrationError("No Gemini TTS model with generateContent is available for this API key.")


def _retry_delay_sec(resp: requests.Response, attempt: int) -> float:
    hinted: float | None = None
    with contextlib.suppress(Exception):
        for det in resp.json().get("error", {}).get("details", []):
            m = re.match(r"^(\d+(?:\.\d+)?)s$", str(det.get("retryDelay", "")))
            if m:
                hinted = min(float(m.group(1)) + 2.0, 90.0)
                break
    return hinted if hinted is not None else min(15.0 * attempt, 75.0)


def gemini_synthesize(
    prompt: str,
    *,
    api_key: str,
    model: str,
    voice: str,
    cache_dir: Path | None,
    max_attempts: int = 5,
) -> tuple[np.ndarray, int, bool]:
    """Return (mono float32, sample_rate, from_cache)."""
    key = hashlib.sha256(f"{model}|{voice}|{prompt}".encode()).hexdigest()
    cache_path = (cache_dir / f"{key}.wav") if cache_dir else None
    if cache_path is not None and cache_path.is_file():
        pcm, sr = read_mono_wav(cache_path)
        return pcm, sr, True
    url = f"{GEMINI_API_BASE}/{model}:generateContent"
    _assert_gemini_url(url)
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    last_err = ""
    for attempt in range(1, max_attempts + 1):
        try:
            resp = requests.post(
                url,
                headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
                json=body,
                timeout=300,
            )
        except requests.RequestException as exc:
            last_err = f"network error: {_redact(str(exc), api_key)}"
            time.sleep(min(10.0 * attempt, 45.0))
            continue
        if resp.status_code == 200:
            payload = resp.json()
            parts = (((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
            inline = next((p.get("inlineData") for p in parts if isinstance(p, dict) and p.get("inlineData")), None)
            if not inline or not inline.get("data"):
                last_err = f"no inline audio (finish={((payload.get('candidates') or [{}])[0]).get('finishReason')})"
                time.sleep(5.0)
                continue
            pcm, sr = decode_inline_audio(str(inline["data"]), str(inline.get("mimeType", "")))
            if pcm.size < sr:
                last_err = "audio shorter than 1 second"
                continue
            if cache_path is not None:
                write_mono_wav(cache_path, pcm, sr)
            return pcm, sr, False
        last_err = f"HTTP {resp.status_code}: {_redact(resp.text[:300], api_key)}"
        if resp.status_code in (429, 500, 502, 503, 504):
            time.sleep(_retry_delay_sec(resp, attempt))
            continue
        break
    raise NarrationError(f"Gemini TTS failed after {max_attempts} attempts: {last_err}")


class KokoroVoice:
    """Lazy Kokoro ONNX wrapper (paragraph synthesis at 48 kHz)."""

    def __init__(self, models_dir: Path, voice: str, speed: float) -> None:
        from kokoro_onnx import Kokoro

        from src.audio.tts_kokoro import ensure_kokoro_models

        model_path, voices_path = ensure_kokoro_models(models_dir)
        self._kokoro = Kokoro(str(model_path), str(voices_path))
        self.voice = voice
        self.speed = speed

    def synthesize(self, text: str) -> np.ndarray:
        samples, sr = self._kokoro.create(text, voice=self.voice, speed=self.speed, lang="en-us")
        return trim_silence(upsample_to_48k(np.asarray(samples, dtype=np.float32), int(sr)), pad_sec=0.09)


# ---------------------------------------------------------------------------
# Chapter narration (take -> align -> rebuild with holds & pauses)
# ---------------------------------------------------------------------------


def _shot_token_ranges(rows: list[tuple[int, int, str, str]]) -> tuple[list[str], dict[int, tuple[int, int]]]:
    tokens: list[str] = []
    ranges: dict[int, tuple[int, int]] = {}
    for shot_idx, _b, _display, spoken in rows:
        toks = spoken.split()
        if toks:
            ranges[shot_idx] = (len(tokens), len(tokens) + len(toks))
            tokens.extend(toks)
    return tokens, ranges


def rebuild_chapter(
    chapter: LongformChapter,
    rows: list[tuple[int, int, str, str]],
    raw: np.ndarray,
    spans: list[tuple[float, float]],
    ranges: dict[int, tuple[int, int]],
) -> tuple[np.ndarray, list[ShotTiming]]:
    """Cut the raw take at natural pauses and re-assemble it with holds and paragraph pauses."""
    shots = chapter.all_shots()
    raw_sec = raw.shape[0] / SR
    narrated = [r[0] for r in rows if r[0] in ranges]
    speech: dict[int, tuple[float, float]] = {}
    for shot_idx in narrated:
        a, b = ranges[shot_idx]
        speech[shot_idx] = (spans[a][0], spans[b - 1][1])

    cuts: dict[int, float] = {}
    for pos, shot_idx in enumerate(narrated):
        s, _e = speech[shot_idx]
        if pos == 0:
            # Never clip the first syllable if Whisper starts slightly late.
            cuts[shot_idx] = 0.0 if s <= 0.35 else max(0.0, s - LEAD_IN_SEC)
        else:
            prev_e = speech[narrated[pos - 1]][1]
            gap = max(0.0, s - prev_e)
            base_cut = max(prev_e, s - min(LEAD_IN_SEC, gap / 2.0))
            if gap >= 0.04:
                cuts[shot_idx] = _snap_cut_to_valley(
                    raw,
                    base_cut,
                    lo_sec=max(0.0, prev_e + 0.015),
                    hi_sec=min(raw_sec, s - 0.015),
                )
            else:
                cuts[shot_idx] = base_cut
    end_cut = min(raw_sec, max(raw_sec - 0.02, speech[narrated[-1]][1] + TAIL_SEC)) if narrated else 0.0

    block_last_narrated: dict[int, int] = {}
    for shot_idx, b_idx, _d, _s in rows:
        if shot_idx in ranges:
            block_last_narrated[b_idx] = shot_idx

    pieces: list[np.ndarray] = []
    timings: list[ShotTiming] = []
    cursor = 0.0
    prev_had_silence = True
    for shot_idx, b_idx, display, _spoken in rows:
        shot = shots[shot_idx]
        start = cursor
        sp_start: float | None = None
        sp_end: float | None = None
        if shot_idx in ranges:
            n_pos = narrated.index(shot_idx)
            c0 = cuts[shot_idx]
            c1 = cuts[narrated[n_pos + 1]] if n_pos + 1 < len(narrated) else end_cut
            clip = raw[int(round(c0 * SR)) : max(int(round(c1 * SR)), int(round(c0 * SR)) + 1)]
            s, e = speech[shot_idx]
            sp_start = start + max(0.0, s - c0)
            sp_end = start + max(0.0, e - c0)
            cursor += clip.shape[0] / SR
            extra = shot.hold_sec
            is_block_end = block_last_narrated.get(b_idx) == shot_idx
            if is_block_end and b_idx < len(chapter.blocks) - 1 and n_pos + 1 < len(narrated):
                natural_gap = max(0.0, speech[narrated[n_pos + 1]][0] - e)
                extra += max(0.0, chapter.blocks[b_idx].pause_after_sec - natural_gap)
            elif n_pos + 1 == len(narrated):
                # Brand style guide: 0.4s audio tail before cutting to the next card / end card.
                extra += max(0.0, CHAPTER_TAIL_BUFFER_SEC - TAIL_SEC)
            visual = (cursor - start) + extra
            if is_block_end and visual < MIN_SHOT_SEC:
                extra += MIN_SHOT_SEC - visual
            # Directional cosine fades ONLY at true silence/chapter boundaries:
            # NEVER fade in the start of a shot when the previous shot flowed continuously!
            fade_in = 0.014 if (prev_had_silence or n_pos == 0) else 0.0
            fade_out = 0.024 if (extra > 0 or n_pos + 1 == len(narrated)) else 0.0
            if fade_in > 0.0 or fade_out > 0.0:
                pieces.append(_fade_clip(clip, fade_in_sec=fade_in, fade_out_sec=fade_out))
            else:
                pieces.append(clip)
            prev_had_silence = extra > 0
        else:
            extra = shot.hold_sec
            visual = (cursor - start) + extra
            if visual < MIN_SHOT_SEC:
                extra += MIN_SHOT_SEC - visual
            prev_had_silence = True
        if extra > 0:
            pieces.append(np.zeros(int(round(extra * SR)), dtype=np.float32))
            cursor += int(round(extra * SR)) / SR
        timings.append(ShotTiming(shot_idx, b_idx, display, start, cursor, sp_start, sp_end))
    audio = np.concatenate(pieces).astype(np.float32) if pieces else np.zeros(int(SR), dtype=np.float32)
    return audio, timings


def _narrate_chapter_kokoro_exact(
    chapter: LongformChapter,
    rows: list[tuple[int, int, str, str]],
    kokoro: KokoroVoice,
) -> tuple[np.ndarray, list[ShotTiming]]:
    """Synthesize Kokoro per-shot with exact sample-accurate timings (zero Whisper drift or mid-word drops)."""
    shots = chapter.all_shots()
    block_last_narrated: dict[int, int] = {}
    for shot_idx, b_idx, _d, spoken in rows:
        if spoken:
            block_last_narrated[b_idx] = shot_idx

    pieces: list[np.ndarray] = []
    timings: list[ShotTiming] = []
    cursor = 0.0
    for shot_idx, b_idx, display, spoken in rows:
        shot = shots[shot_idx]
        start = cursor
        sp_start: float | None = None
        sp_end: float | None = None
        if spoken:
            clip = _fade_clip(kokoro.synthesize(spoken), fade_in_sec=0.012, fade_out_sec=0.024)
            clip_dur = clip.shape[0] / SR
            sp_start = start + min(0.06, clip_dur * 0.1)
            sp_end = start + max(clip_dur - 0.06, clip_dur * 0.85)
            pieces.append(clip)
            cursor += clip_dur
            is_block_end = block_last_narrated.get(b_idx) == shot_idx
            extra = shot.hold_sec
            if is_block_end and b_idx < len(chapter.blocks) - 1:
                extra += max(0.18, chapter.blocks[b_idx].pause_after_sec)
            elif is_block_end:
                # Brand style guide: 0.4s audio tail before cutting to the next card / end card.
                extra += CHAPTER_TAIL_BUFFER_SEC
            else:
                # Natural conversational breath between consecutive shots inside a block
                extra += 0.14
            visual = (cursor - start) + extra
            if is_block_end and visual < MIN_SHOT_SEC:
                extra += MIN_SHOT_SEC - visual
        else:
            extra = shot.hold_sec
            visual = (cursor - start) + extra
            if visual < MIN_SHOT_SEC:
                extra += MIN_SHOT_SEC - visual
        if extra > 0:
            gap_n = int(round(extra * SR))
            pieces.append(np.zeros(gap_n, dtype=np.float32))
            cursor += gap_n / SR
        timings.append(ShotTiming(shot_idx, b_idx, display, start, cursor, sp_start, sp_end))
    audio = np.concatenate(pieces).astype(np.float32) if pieces else np.zeros(int(SR), dtype=np.float32)
    return audio, timings


def narrate_chapter(
    doc: LongformDocumentary,
    chapter: LongformChapter,
    *,
    engine: str,
    work_dir: Path,
    sanitizer: PronunciationSanitizer,
    gemini_ctx: dict[str, Any] | None = None,
    kokoro: KokoroVoice | None = None,
) -> ChapterNarration:
    """Produce a QA-verified narration track + shot timings for one chapter."""
    cfg: NarratorConfig = doc.narrator
    rows = chapter_spoken_shots(chapter, engine, sanitizer)
    tokens, ranges = _shot_token_ranges(rows)
    work_dir.mkdir(parents=True, exist_ok=True)
    notes: list[str] = []
    attempts = 0
    leak_trim = 0.0

    if engine == "kokoro":
        if kokoro is None:
            raise NarrationError("Kokoro voice not initialised.")
        audio, timings = _narrate_chapter_kokoro_exact(chapter, rows, kokoro)
        return ChapterNarration(
            audio=audio,
            shots=timings,
            engine="kokoro",
            voice=cfg.kokoro_voice,
            model=None,
            coverage=1.0,
            leak_trimmed_sec=0.0,
            attempts=1,
            notes=["kokoro per-shot exact sample-accurate assembly"],
        )

    best_take: tuple[float, np.ndarray, list[tuple[float, float]], dict[str, Any], float] | None = None
    while True:
        attempts += 1
        assert gemini_ctx is not None
        paragraphs: list[str] = []
        for b_idx in range(len(chapter.blocks)):
            para = " ".join(r[3] for r in rows if r[1] == b_idx and r[3])
            if para:
                paragraphs.append(para)
        prompt = build_gemini_prompt(cfg.style_notes, chapter, paragraphs, take=attempts)
        pcm, sr, cached = gemini_synthesize(
            prompt,
            api_key=gemini_ctx["api_key"],
            model=gemini_ctx["model"],
            voice=cfg.gemini_voice,
            cache_dir=gemini_ctx.get("cache_dir"),
        )
        if not cached:
            time.sleep(float(gemini_ctx.get("spacing_sec", 6.0)))
        raw = trim_silence(upsample_to_48k(pcm, sr), pad_sec=0.10)
        voice_name = cfg.gemini_voice
        model_name: str | None = gemini_ctx["model"]

        take_path = work_dir / f"{chapter.chapter_id}_take{attempts}.wav"
        write_mono_wav(take_path, raw)
        prompt_text = " ".join(r[3] for r in rows if r[3])
        words = transcribe_words(take_path, initial_prompt=prompt_text)
        spans, stats = align_tokens(tokens, words, raw.shape[0] / SR)

        if stats["leading_extra_words"] >= 3 and words:
            first_tok_start = spans[0][0] if spans else 0.0
            cut = max(0.0, first_tok_start - 0.15)
            if cut > 0.3:
                raw = raw[int(cut * SR) :]
                leak_trim += cut
                notes.append(f"trimmed {cut:.2f}s leading style leak ({stats['leading_extra_words']} words)")
                write_mono_wav(take_path, raw)
                words = transcribe_words(take_path, initial_prompt=prompt_text)
                spans, stats = align_tokens(tokens, words, raw.shape[0] / SR)
        if stats["trailing_extra_words"] >= 4 and spans:
            cut_end = min(raw.shape[0] / SR, spans[-1][1] + 0.45)
            raw = raw[: int(cut_end * SR)]
            notes.append(f"trimmed trailing extra speech ({stats['trailing_extra_words']} words)")

        cov = float(stats["coverage"])
        ins = int(stats["max_insert_run"])
        if best_take is None or cov > best_take[0]:
            best_take = (cov, raw, spans, stats, leak_trim)
        # TTS sanity gate: a take may only drift from the script by a few ASR-noise tokens (numbers/acronyms).
        # Inserted runs of >= 5 words are hallucinated filler / non-sequitur speech and are rejected.
        ok = cov >= MIN_COVERAGE and ins <= MAX_INSERT_RUN
        notes.append(f"take {attempts}: coverage={cov:.3f} stats={json.dumps(stats)}")
        if ok:
            break
        if attempts >= 3:
            if best_take is not None and best_take[0] >= MIN_COVERAGE and int(best_take[3]["max_insert_run"]) <= MAX_INSERT_RUN:
                _cov, raw, spans, stats, leak_trim = best_take
                notes.append(f"accepted best Gemini take after 3 attempts (coverage={_cov:.3f})")
                break
            raise NarrationError(
                f"Chapter '{chapter.chapter_id}' narration failed QA after {attempts} takes: {notes[-1]}"
            )

    audio, timings = rebuild_chapter(chapter, rows, raw, spans, ranges)
    return ChapterNarration(
        audio=audio,
        shots=timings,
        engine=engine,
        voice=voice_name,
        model=model_name,
        coverage=float(stats["coverage"]),
        leak_trimmed_sec=round(leak_trim, 3),
        attempts=attempts,
        notes=notes,
    )


def narrate_documentary(
    doc: LongformDocumentary,
    *,
    work_dir: Path,
    engine_override: str | None = None,
    pronunciation_path: Path = Path("config/pronunciation.json"),
    kokoro_models_dir: Path = Path("models/kokoro"),
    tts_cache_dir: Path | None = None,
) -> tuple[list[ChapterNarration], dict[str, Any]]:
    """Narrate every chapter with ONE consistent voice (Gemini first, all-Kokoro fallback)."""
    cfg = doc.narrator
    requested = engine_override or cfg.engine
    keys = get_gemini_api_keys()
    sanitizer = PronunciationSanitizer.from_file(pronunciation_path)
    report: dict[str, Any] = {"requested_engine": requested, "notes": []}

    if requested in ("auto", "gemini") and keys:
        last_tts_err = ""
        for key_idx, api_key in enumerate(keys, start=1):
            try:
                model = resolve_gemini_model(api_key, cfg.gemini_model)
                ctx = {"api_key": api_key, "model": model, "cache_dir": tts_cache_dir, "spacing_sec": 6.0}
                results = [
                    narrate_chapter(doc, ch, engine="gemini", work_dir=work_dir, sanitizer=sanitizer, gemini_ctx=ctx)
                    for ch in doc.chapters
                ]
                report.update({"engine": "gemini", "model": model, "voice": cfg.gemini_voice})
                return results, report
            except Exception as exc:
                last_tts_err = redact_secrets(str(exc), keys)
                report["notes"].append(f"Gemini key#{key_idx} narration failed: {last_tts_err}")
        report["notes"].append(f"All {len(keys)} Gemini key(s) failed -> Kokoro fallback for ALL chapters: {last_tts_err}")
        if requested == "gemini":
            raise NarrationError(last_tts_err) from None
    elif requested in ("auto", "gemini"):
        report["notes"].append("GEMINI_API_KEY / GEMINI_API_KEY1 / GEMINI_API_KEY2 not configured -> Kokoro narration.")
        if requested == "gemini":
            raise NarrationError("GEMINI_API_KEY, GEMINI_API_KEY1, or GEMINI_API_KEY2 is required for engine='gemini'.")

    kokoro = KokoroVoice(kokoro_models_dir, cfg.kokoro_voice, cfg.kokoro_speed)
    results = [
        narrate_chapter(doc, ch, engine="kokoro", work_dir=work_dir, sanitizer=sanitizer, kokoro=kokoro)
        for ch in doc.chapters
    ]
    report.update({"engine": "kokoro", "model": None, "voice": cfg.kokoro_voice})
    return results, report


def tts_qa_report(doc: LongformDocumentary, narrations: list[ChapterNarration]) -> list[str]:
    """Pre-assembly TTS sanity gate: script coverage and speech-duration vs. word-count mismatches per chapter."""
    issues: list[str] = []
    if len(narrations) != len(doc.chapters):
        return [f"narration count {len(narrations)} != chapter count {len(doc.chapters)}"]
    for chapter, nar in zip(doc.chapters, narrations, strict=True):
        words = chapter.word_count()
        if nar.engine != "kokoro" and nar.coverage < MIN_COVERAGE:
            issues.append(f"{chapter.chapter_id}: TTS coverage {nar.coverage:.2f} < {MIN_COVERAGE} (missing or extra speech).")
        speech = sum(
            max(0.0, (t.speech_end or 0.0) - (t.speech_start or 0.0)) for t in nar.shots if t.speech_start is not None
        )
        if words >= 20 and speech > 0:
            wps = words / speech
            if not (1.6 <= wps <= 4.6):
                issues.append(
                    f"{chapter.chapter_id}: speech duration {speech:.1f}s does not match {words} script words "
                    f"({wps:.2f} words/sec) - likely dropped or hallucinated audio."
                )
    return issues
