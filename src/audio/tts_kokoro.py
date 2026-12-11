"""Locked single-voice shot-by-shot TTS synthesis using ``kokoro-onnx`` (CPU int8).

Synthesizes each shot individually, trims leading/trailing silence to <= 0.08s,
caps any internal pause below 0.30s (so QA silence check <= 0.35s passes),
stitches a seamless 48 kHz mono narration WAV with crisp inter-shot gaps
(<= 0.12s), and writes a ``timed_episode.json`` carrying exact measured
``actual_duration_sec`` per shot for frame-accurate 3D rendering sync.
"""

from __future__ import annotations

import argparse
import json
import math
import os
import sys
import urllib.request
import wave
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np

from src.audio.pronunciation import PronunciationSanitizer
from src.director.schema import EpisodeDirector, SmokeStoryboard, validate_episode_file

TARGET_SAMPLE_RATE = 48_000
KOKORO_RELEASE_BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0"
DEFAULT_MODEL_FILE = "kokoro-v1.0.int8.onnx"
DEFAULT_VOICES_FILE = "voices-v1.0.bin"
ALLOWED_DOWNLOAD_HOSTS = frozenset(
    {
        "github.com",
        "objects.githubusercontent.com",
        "release-assets.githubusercontent.com",
    }
)
MIN_SPEED = 1.08
MAX_SPEED = 1.22
DEFAULT_LEAD_PAD_SEC = 0.02
DEFAULT_TRAIL_PAD_SEC = 0.03
DEFAULT_INTER_SHOT_GAP_SEC = 0.065
CONTINUATION_GAP_SEC = 0.02
MAX_INTERNAL_SILENCE_SEC = 0.22
MIN_SHOT_DURATION_SEC = 0.45
OUTRO_TAIL_BUFFER_SEC = 0.4  # brand style guide: audio tail buffer after the final spoken word


def _safe_child(root: Path, filename: str) -> Path:
    base = os.path.basename(filename)
    if base != filename or not base or base in (".", ".."):
        raise ValueError(f"Unsafe filename: {filename!r}")
    root_res = root.resolve()
    dest = (root_res / base).resolve()
    if not str(dest).startswith(str(root_res) + os.sep):
        raise ValueError(f"Path escapes root directory: {dest}")
    return dest


def _download_model_file(url: str, dest: Path, min_bytes: int) -> Path:
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in ALLOWED_DOWNLOAD_HOSTS:
        raise ValueError(f"Blocked non-allowlisted Kokoro model URL: {url}")
    if dest.is_file() and dest.stat().st_size >= min_bytes:
        return dest

    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp_dest = dest.with_suffix(dest.suffix + ".part")
    req = urllib.request.Request(url, headers={"User-Agent": "TrapBlock-KokoroLoader/1.0"})
    with urllib.request.urlopen(req, timeout=180.0) as resp:
        final_host = urlparse(resp.geturl()).hostname
        if final_host not in ALLOWED_DOWNLOAD_HOSTS:
            raise ValueError(f"Blocked redirect to non-allowlisted host: {final_host}")
        with tmp_dest.open("wb") as fh:
            while True:
                chunk = resp.read(256 * 1024)
                if not chunk:
                    break
                fh.write(chunk)
    size = tmp_dest.stat().st_size
    if size < min_bytes:
        tmp_dest.unlink(missing_ok=True)
        raise RuntimeError(f"Downloaded {dest.name} is too small ({size} bytes < {min_bytes}).")
    tmp_dest.replace(dest)
    print(f"Downloaded {dest.name} ({size / (1024 * 1024):.1f} MiB)")
    return dest


def ensure_kokoro_models(models_dir: Path) -> tuple[Path, Path]:
    """Ensure quantized Kokoro ONNX model and voices bundle exist under ``models_dir``."""
    model_path = _safe_child(models_dir, DEFAULT_MODEL_FILE)
    voices_path = _safe_child(models_dir, DEFAULT_VOICES_FILE)
    _download_model_file(f"{KOKORO_RELEASE_BASE}/{DEFAULT_MODEL_FILE}", model_path, min_bytes=20_000_000)
    _download_model_file(f"{KOKORO_RELEASE_BASE}/{DEFAULT_VOICES_FILE}", voices_path, min_bytes=5_000_000)
    return model_path, voices_path


def resample_mono(samples: np.ndarray, src_sr: int, dst_sr: int) -> np.ndarray:
    """Resample 1D float32 mono waveform from ``src_sr`` to ``dst_sr`` deterministically."""
    mono = np.asarray(samples, dtype=np.float32).reshape(-1)
    if mono.size == 0 or src_sr == dst_sr:
        return mono.copy()
    dst_len = max(1, int(round(mono.size * (dst_sr / src_sr))))
    src_x = np.linspace(0.0, 1.0, mono.size, dtype=np.float64)
    dst_x = np.linspace(0.0, 1.0, dst_len, dtype=np.float64)
    return np.interp(dst_x, src_x, mono.astype(np.float64)).astype(np.float32)


def trim_edge_silence(
    samples: np.ndarray,
    sr: int,
    *,
    lead_pad_sec: float = DEFAULT_LEAD_PAD_SEC,
    trail_pad_sec: float = DEFAULT_TRAIL_PAD_SEC,
    threshold_db: float = -38.0,
) -> tuple[np.ndarray, float, float]:
    """Trim leading and trailing silence to <= 0.08s with smooth edge micro-fades."""
    if samples.size == 0:
        return samples, 0.0, 0.0
    peak = float(np.max(np.abs(samples)))
    if peak <= 1e-6:
        return samples, 0.0, 0.0

    hop = max(1, int(sr * 0.01))  # 10 ms analysis windows
    thresh = max(peak * (10.0 ** (threshold_db / 20.0)), 0.004)
    n_frames = max(1, math.ceil(samples.size / hop))
    active_indices: list[int] = []
    for idx in range(n_frames):
        seg = samples[idx * hop : (idx + 1) * hop]
        rms = float(np.sqrt(np.mean(seg.astype(np.float64) ** 2)))
        if rms >= thresh:
            active_indices.append(idx)

    if not active_indices:
        return samples, 0.0, 0.0

    lead_pad = int(round(min(lead_pad_sec, 0.075) * sr))
    trail_pad = int(round(min(trail_pad_sec, 0.075) * sr))
    start_idx = max(0, active_indices[0] * hop - lead_pad)
    end_idx = min(samples.size, (active_indices[-1] + 1) * hop + trail_pad)
    trimmed = samples[start_idx:end_idx].copy()

    # Apply 4 ms micro-fade to eliminate clicks
    fade_n = min(int(sr * 0.004), trimmed.size // 4)
    if fade_n > 0:
        ramp = (0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, fade_n))).astype(np.float32)
        trimmed[:fade_n] *= ramp
        trimmed[-fade_n:] *= ramp[::-1]

    trimmed_lead = start_idx / sr
    trimmed_trail = (samples.size - end_idx) / sr
    return trimmed, trimmed_lead, trimmed_trail


def compress_internal_silences(
    samples: np.ndarray,
    sr: int,
    *,
    max_gap_sec: float = MAX_INTERNAL_SILENCE_SEC,
    threshold_db: float = -36.0,
) -> np.ndarray:
    """Shorten internal silence spans exceeding ``max_gap_sec`` using smooth crossfades."""
    if samples.size == 0:
        return samples
    peak = float(np.max(np.abs(samples)))
    if peak <= 1e-6:
        return samples

    hop = max(1, int(sr * 0.01))
    thresh = max(peak * (10.0 ** (threshold_db / 20.0)), 0.005)
    max_silent_frames = max(4, int(round(max_gap_sec / 0.01)))
    keep_half = max(2, (max_silent_frames - 2) // 2)

    n_frames = math.ceil(samples.size / hop)
    is_silent = [
        float(np.sqrt(np.mean(samples[i * hop : (i + 1) * hop].astype(np.float64) ** 2))) < thresh
        for i in range(n_frames)
    ]

    pieces: list[np.ndarray] = []
    i = 0
    while i < n_frames:
        if not is_silent[i]:
            j = i
            while j < n_frames and not is_silent[j]:
                j += 1
            pieces.append(samples[i * hop : min(j * hop, samples.size)])
            i = j
        else:
            j = i
            while j < n_frames and is_silent[j]:
                j += 1
            run_len = j - i
            if run_len <= max_silent_frames or i == 0 or j == n_frames:
                pieces.append(samples[i * hop : min(j * hop, samples.size)])
            else:
                left = samples[i * hop : min((i + keep_half) * hop, samples.size)].copy()
                right = samples[(j - keep_half) * hop : min(j * hop, samples.size)].copy()
                xf = min(int(sr * 0.008), left.size, right.size)
                if xf > 0:
                    fade_out = np.linspace(1.0, 0.0, xf, dtype=np.float32)
                    fade_in = np.linspace(0.0, 1.0, xf, dtype=np.float32)
                    blended = left[-xf:] * fade_out + right[:xf] * fade_in
                    pieces.extend([left[:-xf], blended, right[xf:]])
                else:
                    pieces.extend([left, right])
            i = j

    return np.concatenate(pieces) if pieces else samples


def measure_max_internal_silence_sec(samples: np.ndarray, sr: int, threshold_db: float = -44.0) -> float:
    """Measure the longest low-energy silence span strictly inside active speech."""
    if samples.size == 0:
        return 0.0
    peak = float(np.max(np.abs(samples)))
    if peak <= 1e-6:
        return samples.size / sr
    hop = max(1, int(sr * 0.01))
    thresh = max(peak * (10.0 ** (threshold_db / 20.0)), 0.003)
    n_frames = math.ceil(samples.size / hop)
    rms_vals = [
        float(np.sqrt(np.mean(samples[i * hop : (i + 1) * hop].astype(np.float64) ** 2)))
        for i in range(n_frames)
    ]
    active = [idx for idx, val in enumerate(rms_vals) if val >= thresh]
    if len(active) < 2:
        return 0.0
    first, last = active[0], active[-1]
    longest = 0
    current = 0
    for idx in range(first, last + 1):
        if rms_vals[idx] < thresh:
            current += 1
            if current > longest:
                longest = current
        else:
            current = 0
    return round(longest * 0.01, 4)


def write_mono_wav(path: Path, samples: np.ndarray, sr: int = TARGET_SAMPLE_RATE) -> None:
    """Write float32 mono samples normalized safely below clipping to 16-bit PCM WAV."""
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(samples.astype(np.float64), -0.98, 0.98)
    pcm = np.round(clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def synthesize_episode(
    episode_path: Path,
    out_dir: Path,
    *,
    brand_path: Path = Path("config/brand.json"),
    pronunciation_path: Path = Path("config/pronunciation.json"),
    models_dir: Path = Path("models/kokoro"),
    voice_override: str | None = None,
    speed_override: float | None = None,
    smoke: bool = False,
) -> dict[str, Any]:
    """Synthesize locked single-voice Kokoro narration shot-by-shot and emit timed episode JSON."""
    from kokoro_onnx import Kokoro

    episode: EpisodeDirector | SmokeStoryboard = validate_episode_file(episode_path, smoke=smoke)
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    audio_cfg = brand.get("audio", {})

    voice_id = (voice_override or str(audio_cfg.get("voice_id", "am_michael"))).strip()
    raw_speed = speed_override if speed_override is not None else float(audio_cfg.get("speech_speed", 1.10))
    speed = max(MIN_SPEED, min(MAX_SPEED, float(raw_speed)))
    inter_gap_sec = min(float(audio_cfg.get("max_inter_shot_gap_sec", 0.12)), DEFAULT_INTER_SHOT_GAP_SEC)
    max_trim_pad = min(float(audio_cfg.get("max_shot_silence_trim_sec", 0.08)), DEFAULT_TRAIL_PAD_SEC)
    outro_tail_sec = max(OUTRO_TAIL_BUFFER_SEC, float(audio_cfg.get("outro_tail_buffer_sec", OUTRO_TAIL_BUFFER_SEC)))

    sanitizer = PronunciationSanitizer.from_file(pronunciation_path)
    model_path, voices_path = ensure_kokoro_models(models_dir)
    kokoro = Kokoro(str(model_path), str(voices_path))

    out_dir.mkdir(parents=True, exist_ok=True)
    shots_dir = out_dir / "shots"
    shots_dir.mkdir(parents=True, exist_ok=True)

    gap_terminal = np.zeros(int(round(inter_gap_sec * TARGET_SAMPLE_RATE)), dtype=np.float32)
    gap_continue = np.zeros(int(round(CONTINUATION_GAP_SEC * TARGET_SAMPLE_RATE)), dtype=np.float32)
    stitched: list[np.ndarray] = []
    shot_records: list[dict[str, Any]] = []
    timed_payload = episode.model_dump(mode="json")

    cursor_sec = 0.0
    total_shots = len(episode.shots)

    for idx, shot in enumerate(episode.shots):
        spoken = sanitizer.sanitize(shot.narration_text)
        if not spoken:
            raise ValueError(f"Shot {shot.shot_id} narration sanitized to empty string.")

        raw_text_stripped = shot.narration_text.strip()
        is_continuation = not raw_text_stripped.endswith((".", "!", "?"))
        word_cnt = len(raw_text_stripped.split())
        is_twist_hit = shot.sfx.value == "record_scratch"
        is_short_punch = raw_text_stripped.endswith("!") and word_cnt <= 4
        next_is_twist = (
            idx < total_shots - 1
            and episode.shots[idx + 1].sfx.value == "record_scratch"
        )

        # Keep single locked voice_id, but vary pace & RMS slightly so hooks/twists land with real energy
        shot_speed = speed
        target_dbfs = -18.0
        if is_twist_hit or is_short_punch:
            shot_speed = max(1.02, speed - 0.12)
            target_dbfs = -15.8  # +2.2 dB punch on "STOP!" / "Freeze!" climax hits
        elif idx == 0:
            shot_speed = min(MAX_SPEED, speed + 0.01)
            target_dbfs = -17.2  # +0.8 dB hook presence
        elif raw_text_stripped.endswith(("!", "?")):
            target_dbfs = -17.1  # +0.9 dB inflection emphasis on questions & punchlines
        elif shot.music_mood.value == "defense_resolve":
            shot_speed = max(MIN_SPEED, speed - 0.03)
            target_dbfs = -17.6

        raw_audio, native_sr = kokoro.create(spoken, voice=voice_id, speed=shot_speed, lang="en-us")
        audio_48k = resample_mono(raw_audio, int(native_sr), TARGET_SAMPLE_RATE)
        trimmed, lead_cut, trail_cut = trim_edge_silence(
            audio_48k,
            TARGET_SAMPLE_RATE,
            lead_pad_sec=0.16 if is_twist_hit else min(DEFAULT_LEAD_PAD_SEC, max_trim_pad),
            trail_pad_sec=0.015 if (is_continuation and not next_is_twist) else max_trim_pad,
        )
        tightened = compress_internal_silences(trimmed, TARGET_SAMPLE_RATE)

        # Normalize each shot to dynamic target RMS so twists/hooks punch above setup cadence
        rms = float(np.sqrt(np.mean(tightened.astype(np.float64) ** 2))) if tightened.size else 0.0
        if rms > 1e-6:
            target_rms = 10.0 ** (target_dbfs / 20.0)
            gain = min(target_rms / rms, 0.94 / max(float(np.max(np.abs(tightened))), 1e-6))
            tightened = (tightened * gain).astype(np.float32)

        speech_dur = tightened.size / TARGET_SAMPLE_RATE
        if speech_dur < MIN_SHOT_DURATION_SEC:
            pad_needed = int(round((MIN_SHOT_DURATION_SEC - speech_dur) * TARGET_SAMPLE_RATE))
            tightened = np.concatenate([tightened, np.zeros(pad_needed, dtype=np.float32)])
            speech_dur = tightened.size / TARGET_SAMPLE_RATE

        shot_wav = shots_dir / f"shot_{shot.shot_id:02d}.wav"
        write_mono_wav(shot_wav, tightened, TARGET_SAMPLE_RATE)

        if idx < total_shots - 1:
            if next_is_twist:
                # Tight 0.04s handoff into the twist shot's 0.16s solo record_scratch lead-in (~0.23s total < 0.35s limit)
                gap_after = 0.04
                gap_buf = np.zeros(int(round(gap_after * TARGET_SAMPLE_RATE)), dtype=np.float32)
            elif is_continuation:
                gap_after = CONTINUATION_GAP_SEC
                gap_buf = gap_continue
            else:
                gap_after = inter_gap_sec
                gap_buf = gap_terminal
        else:
            # Brand style guide: clean, uncut outro. Hold a short audio tail after the final word so
            # the last syllable (and the music bed) never gets clipped by the end of the video.
            gap_after = outro_tail_sec
            gap_buf = np.zeros(int(round(outro_tail_sec * TARGET_SAMPLE_RATE)), dtype=np.float32)
        slot_dur = round(speech_dur + gap_after, 4)

        stitched.append(tightened)
        stitched.append(gap_buf)

        timed_payload["shots"][idx]["actual_duration_sec"] = slot_dur
        shot_records.append(
            {
                "shot_id": shot.shot_id,
                "start_sec": round(cursor_sec, 4),
                "speech_end_sec": round(cursor_sec + speech_dur, 4),
                "end_sec": round(cursor_sec + slot_dur, 4),
                "speech_duration_sec": round(speech_dur, 4),
                "gap_after_sec": round(gap_after, 4),
                "raw_text": shot.narration_text,
                "spoken_text": spoken,
                "trimmed_lead_sec": round(lead_cut, 4),
                "trimmed_trail_sec": round(trail_cut, 4),
                "max_internal_silence_sec": measure_max_internal_silence_sec(
                    tightened, TARGET_SAMPLE_RATE
                ),
                "wav": str(shot_wav),
            }
        )
        cursor_sec += slot_dur

    full_narration = np.concatenate(stitched)
    narration_wav = out_dir / "narration.wav"
    write_mono_wav(narration_wav, full_narration, TARGET_SAMPLE_RATE)

    timed_episode_path = out_dir / "timed_episode.json"
    timed_episode_path.write_text(json.dumps(timed_payload, indent=2) + "\n", encoding="utf-8")

    total_dur = round(full_narration.size / TARGET_SAMPLE_RATE, 4)
    max_gap = measure_max_internal_silence_sec(full_narration, TARGET_SAMPLE_RATE)
    manifest: dict[str, Any] = {
        "schema_version": "1.0.0",
        "episode_id": episode.episode_id,
        "tts_engine": "kokoro-onnx",
        "model_file": model_path.name,
        "voice_id": voice_id,
        "locked_single_voice": True,
        "speed": speed,
        "sample_rate": TARGET_SAMPLE_RATE,
        "total_duration_sec": total_dur,
        "outro_tail_buffer_sec": round(outro_tail_sec, 4),
        "max_internal_silence_sec": max_gap,
        "narration_wav": str(narration_wav),
        "timed_episode_json": str(timed_episode_path),
        "shots": shot_records,
    }
    manifest_path = out_dir / "tts_manifest.json"
    manifest_path.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")

    print(
        f"OK: Synthesized {total_shots} shots with locked voice '{voice_id}' @ {speed:.2f}x "
        f"-> {narration_wav} ({total_dur:.2f}s, max_internal_silence={max_gap:.3f}s)"
    )
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Synthesize locked single-voice Kokoro ONNX TTS narration.")
    parser.add_argument("--input", type=Path, required=True, help="Input episode Director JSON.")
    parser.add_argument("--out-dir", type=Path, required=True, help="Output work directory.")
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    parser.add_argument("--pronunciation", type=Path, default=Path("config/pronunciation.json"))
    parser.add_argument("--models-dir", type=Path, default=Path("models/kokoro"))
    parser.add_argument("--voice", type=str, default=None, help="Optional single voice override.")
    parser.add_argument("--speed", type=float, default=None, help="Optional speech speed (clamped to 1.08-1.12).")
    parser.add_argument("--smoke", action="store_true", help="Allow relaxed SmokeStoryboard bounds.")
    args = parser.parse_args(argv)

    synthesize_episode(
        args.input,
        args.out_dir,
        brand_path=args.brand,
        pronunciation_path=args.pronunciation,
        models_dir=args.models_dir,
        voice_override=args.voice,
        speed_override=args.speed,
        smoke=args.smoke,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
