"""Broadcast-grade stereo audio mixer targeting -14.0 LUFS / -1.5 dBTP.

Mixes:
  1. Narration voice (48 kHz centered stereo, 75 Hz rumble filter + gentle compression)
  2. Multi-mood seamless CC0 BGM underscore ducked to -20 dB under narration,
     lifting to -14 dB during ``bass_drop`` shots & transitions, and fully muted
     for 0.60s on every ``record_scratch`` SFX for maximum dramatic punch
  3. Sample-accurate procedural CC0 SFX synced to exact shot start timestamps
  4. Two-pass FFmpeg EBU R128 ``loudnorm`` normalization to -14.0 LUFS / -1.5 dBTP
"""

from __future__ import annotations

import argparse
import json
import math
import os
import re
import subprocess
import sys
import wave
from pathlib import Path
from typing import Any

import numpy as np

SAMPLE_RATE = 48_000
CHANNELS = 2
SAFE_TOKEN_RE = re.compile(r"^[a-z0-9_]+$")
LOUDNORM_JSON_RE = re.compile(r'\{[^{}]*"input_i"[^{}]*\}', re.DOTALL)


def _safe_audio_child(audio_dir: Path, filename: str) -> Path:
    base = os.path.basename(filename)
    if base != filename or not base:
        raise ValueError(f"Unsafe audio filename: {filename!r}")
    root = audio_dir.resolve()
    dest = (root / base).resolve()
    if not str(dest).startswith(str(root) + os.sep):
        raise ValueError(f"Audio path escapes directory: {dest}")
    return dest


def _read_wav_float(path: Path) -> tuple[np.ndarray, int]:
    """Read a 16-bit PCM mono/stereo WAV file as float64 array shaped ``(N, 2)``."""
    with wave.open(str(path), "rb") as wf:
        ch = wf.getnchannels()
        sw = wf.getsampwidth()
        sr = wf.getframerate()
        raw = wf.readframes(wf.getnframes())
    if sw != 2:
        raise ValueError(f"Expected 16-bit PCM WAV for {path}, got {sw * 8}-bit.")
    data = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
    if ch == 1:
        stereo = np.column_stack((data, data))
    elif ch == 2:
        stereo = data.reshape((-1, 2))
    else:
        raise ValueError(f"Unsupported channel count {ch} in {path}.")

    if sr != SAMPLE_RATE and stereo.shape[0] > 0:
        dst_n = max(1, int(round(stereo.shape[0] * (SAMPLE_RATE / sr))))
        sx = np.linspace(0.0, 1.0, stereo.shape[0])
        dx = np.linspace(0.0, 1.0, dst_n)
        stereo = np.column_stack((np.interp(dx, sx, stereo[:, 0]), np.interp(dx, sx, stereo[:, 1])))
    return stereo, SAMPLE_RATE


def _write_stereo_wav(path: Path, stereo: np.ndarray, sr: int = SAMPLE_RATE) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    clipped = np.clip(stereo, -0.99, 0.99)
    pcm = np.round(clipped * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def _highpass_fft(mono: np.ndarray, cutoff_hz: float = 75.0, sr: int = SAMPLE_RATE) -> np.ndarray:
    n = mono.shape[0]
    if n < 32:
        return mono
    freqs = np.fft.rfftfreq(n, d=1.0 / sr)
    trans = np.clip((freqs - cutoff_hz * 0.6) / max(cutoff_hz * 0.8, 1.0), 0.0, 1.0)
    mask = 0.5 - 0.5 * np.cos(math.pi * trans)
    mask[0] = 0.0
    return np.fft.irfft(np.fft.rfft(mono) * mask, n=n)


def _gentle_voice_compress(mono: np.ndarray, threshold_db: float = -16.0, ratio: float = 2.8) -> np.ndarray:
    """Smooth soft-knee RMS-envelope compressor to keep voice presence crisp and even."""
    thresh = 10.0 ** (threshold_db / 20.0)
    abs_sig = np.abs(mono)
    # Fast 15 ms moving-average envelope
    win = max(1, int(SAMPLE_RATE * 0.015))
    kernel = np.ones(win, dtype=np.float64) / win
    env = np.convolve(abs_sig, kernel, mode="same")
    gain = np.ones_like(env)
    over = env > thresh
    if np.any(over):
        env_db = 20.0 * np.log10(np.maximum(env[over], 1e-12))
        excess_db = env_db - threshold_db
        gain_db = -excess_db * (1.0 - 1.0 / ratio)
        gain[over] = 10.0 ** (gain_db / 20.0)
    return mono * gain


def _active_rms(stereo: np.ndarray) -> float:
    energy = np.mean(stereo**2, axis=1)
    peak_e = float(np.max(energy)) if energy.size else 0.0
    if peak_e <= 1e-12:
        return 1e-6
    active = energy[energy >= peak_e * 0.002]
    if active.size == 0:
        return math.sqrt(float(np.mean(energy)))
    return max(math.sqrt(float(np.mean(active))), 1e-6)


def _tile_stereo(clip: np.ndarray, target_len: int) -> np.ndarray:
    if clip.shape[0] >= target_len:
        return clip[:target_len].copy()
    reps = math.ceil(target_len / max(clip.shape[0], 1))
    return np.tile(clip, (reps, 1))[:target_len].copy()


def _parse_loudnorm_json(stderr_text: str) -> dict[str, str]:
    matches = LOUDNORM_JSON_RE.findall(stderr_text)
    if not matches:
        raise RuntimeError(f"Could not find FFmpeg loudnorm JSON output in stderr:\n{stderr_text[-800:]}")
    return json.loads(matches[-1])


def measure_loudness(media_path: Path, target_lufs: float = -14.0, true_peak: float = -1.5) -> dict[str, float]:
    """Measure integrated LUFS, true peak dBTP, and LRA of an audio/video file via FFmpeg."""
    proc = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-i",
            str(media_path),
            "-vn",
            "-af",
            f"loudnorm=I={target_lufs:.1f}:TP={true_peak:.1f}:LRA=7.0:print_format=json",
            "-f",
            "null",
            "-",
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    raw = _parse_loudnorm_json(proc.stderr)
    return {
        "input_i": float(raw["input_i"]),
        "input_tp": float(raw["input_tp"]),
        "input_lra": float(raw["input_lra"]),
        "input_thresh": float(raw["input_thresh"]),
        "target_offset": float(raw["target_offset"]),
    }


def _apply_two_pass_loudnorm(
    raw_wav: Path,
    master_wav: Path,
    *,
    target_lufs: float = -14.0,
    true_peak: float = -1.5,
) -> dict[str, float]:
    stats = measure_loudness(raw_wav, target_lufs=target_lufs, true_peak=true_peak)
    all_finite = all(math.isfinite(v) for v in stats.values())
    if all_finite:
        af = (
            f"loudnorm=I={target_lufs:.1f}:TP={true_peak:.1f}:LRA=7.0:"
            f"measured_I={stats['input_i']:.2f}:measured_TP={stats['input_tp']:.2f}:"
            f"measured_LRA={stats['input_lra']:.2f}:measured_thresh={stats['input_thresh']:.2f}:"
            f"offset={stats['target_offset']:.2f}:linear=true:print_format=json"
        )
    else:
        af = f"loudnorm=I={target_lufs:.1f}:TP={true_peak:.1f}:LRA=7.0:print_format=json"

    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(raw_wav),
            "-af",
            af,
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            str(CHANNELS),
            "-c:a",
            "pcm_s16le",
            str(master_wav),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return measure_loudness(master_wav, target_lufs=target_lufs, true_peak=true_peak)


def mix_episode_audio(
    timed_episode_path: Path,
    tts_manifest_path: Path,
    audio_bank_dir: Path,
    out_dir: Path,
    *,
    brand_path: Path = Path("config/brand.json"),
) -> dict[str, Any]:
    """Build broadcast stereo mix and two-pass normalize to -14 LUFS / -1.5 dBTP."""
    episode = json.loads(timed_episode_path.read_text(encoding="utf-8"))
    manifest = json.loads(tts_manifest_path.read_text(encoding="utf-8"))
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    cfg = brand.get("audio", {})

    target_lufs = float(cfg.get("target_lufs", -14.0))
    true_peak = float(cfg.get("true_peak_dbtp", -1.5))
    duck_db = float(cfg.get("music_duck_db", -20.0))
    boost_db = float(cfg.get("music_boost_db", -14.0))
    scratch_mute_sec = float(cfg.get("record_scratch_mute_sec", 0.6))

    nar_stereo, _ = _read_wav_float(Path(manifest["narration_wav"]))
    total_samples = nar_stereo.shape[0]
    if total_samples <= 0:
        raise ValueError("Narration WAV is empty.")

    # Process voice narration (high-pass rumble cut + gentle broadcast compression)
    voice_mono = _gentle_voice_compress(_highpass_fft(nar_stereo[:, 0], cutoff_hz=75.0))
    voice_stem = np.column_stack((voice_mono, voice_mono))
    voice_rms = _active_rms(voice_stem)

    # Load loopable BGM beds indexed by mood
    bgm_cache: dict[str, np.ndarray] = {}
    for mood in ("tense_pulse", "escalation_drive", "freeze_cut", "defense_resolve"):
        bgm_file = _safe_audio_child(audio_bank_dir, f"bgm_{mood}.wav")
        if bgm_file.is_file():
            clip, _ = _read_wav_float(bgm_file)
            clip_rms = _active_rms(clip)
            bgm_cache[mood] = _tile_stereo(clip / clip_rms, total_samples)

    # Assemble dynamic multi-mood BGM bed with smooth crossfades + ducking/boost/mute envelope
    bgm_bed = np.zeros((total_samples, CHANNELS), dtype=np.float64)
    bgm_gain_db = np.full(total_samples, duck_db, dtype=np.float64)
    bgm_mute_mult = np.ones(total_samples, dtype=np.float64)
    sfx_stem = np.zeros((total_samples, CHANNELS), dtype=np.float64)

    shot_timings = {int(s["shot_id"]): s for s in manifest["shots"]}
    xf_n = int(0.14 * SAMPLE_RATE)
    record_scratch_mutes: list[dict[str, float]] = []
    sfx_events: list[dict[str, Any]] = []
    escalation_ids = [
        int(s["shot_id"])
        for s in episode["shots"]
        if str(s.get("beat") or "") == "escalation" or str(s.get("music_mood") or "") == "escalation_drive"
    ]
    esc_count = max(len(escalation_ids), 1)

    for shot in episode["shots"]:
        sid = int(shot["shot_id"])
        timing = shot_timings.get(sid)
        if not timing:
            continue
        start_s = float(timing["start_sec"])
        end_s = float(timing["end_sec"])
        i0 = max(0, min(total_samples, int(round(start_s * SAMPLE_RATE))))
        i1 = max(i0, min(total_samples, int(round(end_s * SAMPLE_RATE))))
        if i1 <= i0:
            continue

        mood = str(shot.get("music_mood", "tense_pulse"))
        beat = str(shot.get("beat") or "")
        if mood in bgm_cache:
            seg = bgm_cache[mood][i0:i1].copy()
            seg_len = i1 - i0
            fade = min(xf_n, seg_len // 3)
            if fade > 0:
                ramp_in = np.linspace(0.0, 1.0, fade)[:, None]
                ramp_out = np.linspace(1.0, 0.0, fade)[:, None]
                seg[:fade] *= ramp_in
                seg[-fade:] *= ramp_out
            bgm_bed[i0:i1] += seg

        # Dynamic beat-level tension curve so the track swells into Beat 3 climax instead of looping flat
        if sid in escalation_ids:
            esc_pos = escalation_ids.index(sid)
            u0 = esc_pos / esc_count
            u1 = (esc_pos + 1) / esc_count
            db_start = min(boost_db - 0.8, duck_db - 1.0 + 4.2 * u0)
            db_end = min(boost_db - 0.8, duck_db - 1.0 + 4.2 * u1)
            bgm_gain_db[i0:i1] = np.linspace(db_start, db_end, i1 - i0)
        elif beat in ("hook", "setup"):
            bgm_gain_db[i0:i1] = duck_db - 1.5
        elif mood == "defense_resolve":
            bgm_gain_db[i0:i1] = duck_db - 0.5

        sfx = str(shot.get("sfx", "none"))
        # Lift underscore to boost_db during bass_drop climax shots & crisp transition swell
        if sfx == "bass_drop":
            bgm_gain_db[i0:i1] = boost_db
        elif i0 > 0:
            swell_end = min(total_samples, i0 + int(0.28 * SAMPLE_RATE))
            bgm_gain_db[i0:swell_end] = np.maximum(bgm_gain_db[i0:swell_end], boost_db - 1.5)

        # Record scratch hard-mutes BGM for >= 0.72s so "STOP!" explodes out of silence
        if sfx == "record_scratch":
            effective_mute = max(scratch_mute_sec, 0.72)
            mute_end = min(total_samples, i0 + int(round(effective_mute * SAMPLE_RATE)))
            drop_n = min(int(0.012 * SAMPLE_RATE), max(1, (mute_end - i0) // 4))
            rec_end = min(total_samples, mute_end + int(0.09 * SAMPLE_RATE))
            bgm_mute_mult[i0 : i0 + drop_n] = np.minimum(
                bgm_mute_mult[i0 : i0 + drop_n], np.linspace(1.0, 0.0, drop_n)
            )
            bgm_mute_mult[i0 + drop_n : mute_end] = 0.0
            if rec_end > mute_end:
                bgm_mute_mult[mute_end:rec_end] = np.minimum(
                    bgm_mute_mult[mute_end:rec_end], np.linspace(0.0, 1.0, rec_end - mute_end)
                )
            record_scratch_mutes.append({"shot_id": float(sid), "start_sec": start_s, "duration_sec": effective_mute})

        # Layer procedural SFX sample-accurately
        if sfx != "none" and SAFE_TOKEN_RE.match(sfx):
            sfx_path = _safe_audio_child(audio_bank_dir, f"{sfx}.wav")
            if sfx_path.is_file():
                sfx_clip, _ = _read_wav_float(sfx_path)
                rel_db = -3.5 if sfx == "record_scratch" else (-4.5 if sfx == "bass_drop" else -9.0)
                sfx_scale = (voice_rms * (10.0 ** (rel_db / 20.0))) / _active_rms(sfx_clip)
                # Cap peak contribution so transients stay crisp and never clip voice
                sfx_peak = float(np.max(np.abs(sfx_clip)))
                if sfx_peak * sfx_scale > 0.46:
                    sfx_scale = 0.46 / max(sfx_peak, 1e-6)
                end_idx = min(total_samples, i0 + sfx_clip.shape[0])
                sfx_stem[i0:end_idx] += sfx_clip[: end_idx - i0] * sfx_scale
                sfx_events.append({"shot_id": sid, "sfx": sfx, "start_sec": round(start_s, 4)})

    # Smooth BGM gain envelope (60 ms window) to prevent abrupt pumping
    smooth_win = max(1, int(0.06 * SAMPLE_RATE))
    bgm_gain_lin = voice_rms * (10.0 ** (bgm_gain_db / 20.0))
    bgm_gain_lin = np.convolve(bgm_gain_lin, np.ones(smooth_win) / smooth_win, mode="same")
    bgm_stem = bgm_bed * (bgm_gain_lin * bgm_mute_mult)[:, None]

    # Sum stems with a smooth outro fade across the audio tail buffer (clean, uncut ending)
    combined = voice_stem + bgm_stem + sfx_stem
    out_fade = min(int(0.3 * SAMPLE_RATE), total_samples // 10)
    if out_fade > 0:
        combined[-out_fade:] *= np.linspace(1.0, 0.0, out_fade)[:, None]

    # Soft headroom pre-limit before two-pass EBU R128 loudnorm
    raw_peak = float(np.max(np.abs(combined)))
    if raw_peak > 0.94:
        combined = combined * (0.94 / raw_peak)

    out_dir.mkdir(parents=True, exist_ok=True)
    raw_mix_wav = out_dir / "raw_mix.wav"
    master_mix_wav = out_dir / "master_mix.wav"
    _write_stereo_wav(raw_mix_wav, combined, SAMPLE_RATE)

    final_metrics = _apply_two_pass_loudnorm(
        raw_mix_wav,
        master_mix_wav,
        target_lufs=target_lufs,
        true_peak=true_peak,
    )

    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "episode_id": episode.get("episode_id", "unknown"),
        "sample_rate": SAMPLE_RATE,
        "channels": CHANNELS,
        "duration_sec": round(total_samples / SAMPLE_RATE, 4),
        "target_lufs": target_lufs,
        "target_true_peak_dbtp": true_peak,
        "measured_lufs": round(final_metrics["input_i"], 2),
        "measured_true_peak_dbtp": round(final_metrics["input_tp"], 2),
        "measured_lra": round(final_metrics["input_lra"], 2),
        "duck_db": duck_db,
        "boost_db": boost_db,
        "record_scratch_mutes": record_scratch_mutes,
        "sfx_count": len(sfx_events),
        "sfx_events": sfx_events,
        "master_mix_wav": str(master_mix_wav),
    }
    report_path = out_dir / "mix_report.json"
    report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(
        f"OK: Mixed broadcast stereo master ({report['duration_sec']:.2f}s, "
        f"{report['sfx_count']} SFX, {len(record_scratch_mutes)} record_scratch mutes, "
        f"loudness={report['measured_lufs']:.2f} LUFS, TP={report['measured_true_peak_dbtp']:.2f} dBTP) "
        f"-> {master_mix_wav}"
    )
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Mix TrapBlock narration, BGM, and SFX to -14 LUFS.")
    parser.add_argument("--episode", type=Path, required=True, help="Timed episode JSON.")
    parser.add_argument("--manifest", type=Path, required=True, help="tts_manifest.json.")
    parser.add_argument("--audio-bank", type=Path, default=Path("assets/audio"))
    parser.add_argument("--out-dir", type=Path, required=True)
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    args = parser.parse_args(argv)

    mix_episode_audio(
        args.episode,
        args.manifest,
        args.audio_bank,
        args.out_dir,
        brand_path=args.brand,
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
