"""Deterministic procedural CC0-1.0 SFX and loopable BGM synthesizer.

Generates 48 kHz, 16-bit signed PCM stereo WAV files using pure NumPy DSP
(zero external audio files, 100% Content-ID free for commercial monetization).

Usage (GitHub Actions / remote CI only):
    python -m src.audio.generate_sfx_bank --output-dir assets/audio --verify
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import sys
import wave
from collections.abc import Callable
from pathlib import Path

import numpy as np

from src.director.schema import MusicMood, SfxId

SAMPLE_RATE = 48_000
CHANNELS = 2
SAMPLE_WIDTH = 2  # 16-bit signed PCM
LICENSE_ID = "CC0-1.0"
MANIFEST_FILENAME = "MANIFEST.json"
BGM_LOOP_SECONDS = 8.0  # 16 beats (4 bars) at 120 BPM


def _time_axis(duration_sec: float) -> np.ndarray:
    count = int(round(duration_sec * SAMPLE_RATE))
    return np.arange(count, dtype=np.float64) / SAMPLE_RATE


def _fft_filter(
    signal: np.ndarray,
    *,
    low_hz: float | None = None,
    high_hz: float | None = None,
    slope_hz: float = 80.0,
) -> np.ndarray:
    """Apply a smooth zero-phase frequency-domain filter to a 1D signal."""
    n = signal.shape[0]
    freqs = np.fft.rfftfreq(n, d=1.0 / SAMPLE_RATE)
    mask = np.ones_like(freqs)
    if low_hz is not None:
        trans = np.clip((freqs - (low_hz - slope_hz * 0.5)) / max(slope_hz, 1.0), 0.0, 1.0)
        mask *= 0.5 - 0.5 * np.cos(math.pi * trans)
    if high_hz is not None:
        trans = np.clip(((high_hz + slope_hz * 0.5) - freqs) / max(slope_hz, 1.0), 0.0, 1.0)
        mask *= 0.5 - 0.5 * np.cos(math.pi * trans)
    mask[0] = 0.0  # Remove DC offset
    spectrum = np.fft.rfft(signal)
    return np.fft.irfft(spectrum * mask, n=n)


def _pan_stereo(mono: np.ndarray, pan: float | np.ndarray = 0.0) -> np.ndarray:
    """Equal-power stereo panner with ``pan`` in [-1.0 (left), +1.0 (right)]."""
    clamped = np.clip(pan, -1.0, 1.0)
    angle = (clamped + 1.0) * (math.pi / 4.0)
    return np.column_stack((mono * np.cos(angle), mono * np.sin(angle)))


def _apply_fades(stereo: np.ndarray, fade_in_sec: float, fade_out_sec: float) -> np.ndarray:
    """Apply smooth raised-cosine edge fades to prevent clicks."""
    out = stereo.copy()
    n = out.shape[0]
    n_in = min(int(round(fade_in_sec * SAMPLE_RATE)), n // 2)
    n_out = min(int(round(fade_out_sec * SAMPLE_RATE)), n // 2)
    if n_in > 0:
        ramp = 0.5 - 0.5 * np.cos(np.linspace(0.0, math.pi, n_in))
        out[:n_in] *= ramp[:, None]
    if n_out > 0:
        ramp = 0.5 + 0.5 * np.cos(np.linspace(0.0, math.pi, n_out))
        out[-n_out:] *= ramp[:, None]
    return out


def _normalize_peak(stereo: np.ndarray, target_dbfs: float = -1.5) -> np.ndarray:
    """Peak-normalize stereo float64 audio to ``target_dbfs``."""
    peak = float(np.max(np.abs(stereo)))
    if peak <= 1e-12:
        raise ValueError("Synthesized audio buffer is silent; cannot normalize.")
    target_linear = 10.0 ** (target_dbfs / 20.0)
    return stereo * (target_linear / peak)


def _soft_clip(signal: np.ndarray, drive: float = 1.5) -> np.ndarray:
    return np.tanh(signal * drive) / math.tanh(drive)


# ---------------------------------------------------------------------------
# Shot SFX synthesizers (matching SfxId enum, excluding "none")
# ---------------------------------------------------------------------------


def synth_phone_buzz() -> np.ndarray:
    """Dual-pulse smartphone haptic vibration buzz."""
    t = _time_axis(0.75)
    env = np.zeros_like(t)
    for start, end in ((0.03, 0.29), (0.40, 0.68)):
        seg = (t >= start) & (t <= end)
        local = (t[seg] - start) / (end - start)
        pulse = np.sin(0.5 * math.pi * np.clip(local / 0.08, 0.0, 1.0)) * np.sin(
            0.5 * math.pi * np.clip((1.0 - local) / 0.12, 0.0, 1.0)
        )
        env[seg] = np.clip(pulse, 0.0, 1.0)
    carrier = (
        0.55 * np.sin(2.0 * math.pi * 155.0 * t + 1.8 * np.sin(2.0 * math.pi * 38.0 * t))
        + 0.30 * np.sin(2.0 * math.pi * 310.0 * t)
        + 0.15 * np.sin(2.0 * math.pi * 465.0 * t)
    )
    mono = _soft_clip(carrier * env, drive=1.8)
    left = mono
    right = np.roll(mono, int(0.0012 * SAMPLE_RATE)) * 0.92
    return _normalize_peak(_apply_fades(np.column_stack((left, right)), 0.004, 0.015), -2.0)


def synth_pop_msg() -> np.ndarray:
    """Crisp ascending notification bubble pop + harmonic chime."""
    t = _time_axis(0.26)
    freq = 520.0 + 720.0 * (1.0 - np.exp(-t * 28.0))
    phase = 2.0 * math.pi * np.cumsum(freq) / SAMPLE_RATE
    pop = np.sin(phase) * np.exp(-t * 24.0)
    chime_t = np.maximum(t - 0.045, 0.0)
    chime_gate = (t >= 0.045).astype(np.float64)
    chime = (
        (0.5 * np.sin(2.0 * math.pi * 1318.5 * chime_t) + 0.25 * np.sin(2.0 * math.pi * 1975.5 * chime_t))
        * np.exp(-chime_t * 16.0)
        * chime_gate
    )
    stereo = _pan_stereo(pop, -0.1) + _pan_stereo(chime, 0.15)
    return _normalize_peak(_apply_fades(stereo, 0.002, 0.012), -2.0)


def synth_typing_fast() -> np.ndarray:
    """Rapid mechanical keyboard click burst (deterministic RNG)."""
    rng = np.random.default_rng(20260103)
    duration = 1.20
    n = int(round(duration * SAMPLE_RATE))
    stereo = np.zeros((n, 2), dtype=np.float64)
    cursor = 0.02
    while cursor < duration - 0.06:
        idx = int(cursor * SAMPLE_RATE)
        click_len = int(0.026 * SAMPLE_RATE)
        end = min(idx + click_len, n)
        local_t = np.arange(end - idx, dtype=np.float64) / SAMPLE_RATE
        noise = rng.standard_normal(end - idx)
        snap = _fft_filter(noise, low_hz=1800.0, high_hz=7200.0, slope_hz=400.0) if (end - idx) > 16 else noise
        pitch = rng.uniform(320.0, 540.0)
        body = np.sin(2.0 * math.pi * pitch * local_t) * np.exp(-local_t * 180.0)
        key = (0.65 * snap * np.exp(-local_t * 240.0) + 0.35 * body) * rng.uniform(0.65, 1.0)
        pan = rng.uniform(-0.35, 0.35)
        stereo[idx:end] += _pan_stereo(key, pan)
        cursor += float(rng.uniform(0.045, 0.088))
    return _normalize_peak(_apply_fades(stereo, 0.005, 0.02), -2.5)


def synth_cash_drain() -> np.ndarray:
    """Descending digital counter ticks + metallic drain sweep."""
    t = _time_axis(0.95)
    n = t.shape[0]
    stereo = np.zeros((n, 2), dtype=np.float64)
    tick_times = np.linspace(0.02, 0.82, 12)
    for i, start in enumerate(tick_times):
        idx = int(start * SAMPLE_RATE)
        dur_n = int(0.075 * SAMPLE_RATE)
        end = min(idx + dur_n, n)
        lt = np.arange(end - idx, dtype=np.float64) / SAMPLE_RATE
        base_hz = 1650.0 * (0.87 ** i)
        coin = (
            np.sin(2.0 * math.pi * base_hz * lt)
            + 0.45 * np.sin(2.0 * math.pi * base_hz * 1.498 * lt)
        ) * np.exp(-lt * 42.0)
        pan = -0.45 + 0.90 * (i / max(len(tick_times) - 1, 1))
        stereo[idx:end] += _pan_stereo(coin, pan)
    sweep_hz = 520.0 * np.exp(-t * 2.1) + 70.0
    sweep = np.sin(2.0 * math.pi * np.cumsum(sweep_hz) / SAMPLE_RATE) * np.exp(-t * 2.4) * 0.45
    stereo += _pan_stereo(sweep, 0.0)
    return _normalize_peak(_apply_fades(stereo, 0.004, 0.03), -1.8)


def synth_glitch_zap() -> np.ndarray:
    """Bit-crushed cyber electric arc zap with stereo jitter."""
    rng = np.random.default_rng(20260105)
    t = _time_axis(0.45)
    steps = np.repeat(rng.uniform(180.0, 2400.0, size=18), int(math.ceil(t.shape[0] / 18)))[: t.shape[0]]
    phase = 2.0 * math.pi * np.cumsum(steps) / SAMPLE_RATE
    raw = np.sign(np.sin(phase)) * 0.55 + np.sin(phase * 1.5) * 0.30
    noise = _fft_filter(rng.standard_normal(t.shape[0]), low_hz=1200.0, high_hz=9000.0, slope_hz=300.0)
    env = np.exp(-t * 5.2) * (1.0 - 0.35 * ((np.floor(t * 48.0).astype(int)) % 2))
    quantized = np.round((raw + 0.35 * noise) * 6.0) / 6.0
    mono = _soft_clip(quantized * env, drive=1.4)
    right = np.roll(mono, int(0.0025 * SAMPLE_RATE)) * -0.95
    return _normalize_peak(_apply_fades(np.column_stack((mono, right)), 0.002, 0.02), -1.8)


def synth_record_scratch() -> np.ndarray:
    """Classic vinyl rewind pullback chirp + crisp crackle burst."""
    rng = np.random.default_rng(20260106)
    t = _time_axis(0.55)
    u = t / 0.55
    # Nonlinear velocity curve: fast zip up -> stall -> reverse rip down
    freq = (
        190.0
        + 1450.0 * np.exp(-((u - 0.24) / 0.11) ** 2)
        + 1050.0 * np.exp(-((u - 0.68) / 0.14) ** 2)
        - 120.0 * u
    )
    phase = 2.0 * math.pi * np.cumsum(freq) / SAMPLE_RATE
    tone = (
        0.55 * np.sin(phase)
        + 0.30 * np.sin(2.0 * phase)
        + 0.15 * np.sin(3.0 * phase)
    )
    crackle = _fft_filter(rng.standard_normal(t.shape[0]), low_hz=2500.0, high_hz=10500.0, slope_hz=400.0)
    env = (
        np.exp(-((u - 0.25) / 0.22) ** 2)
        + 0.85 * np.exp(-((u - 0.68) / 0.20) ** 2)
    )
    mono = _soft_clip((tone + 0.22 * crackle) * env, drive=1.7)
    pan = 0.25 * np.sin(2.0 * math.pi * u)
    return _normalize_peak(_apply_fades(_pan_stereo(mono, pan), 0.003, 0.018), -1.5)


def synth_alarm_ping() -> np.ndarray:
    """Urgent dual security alert sonar ping."""
    t = _time_axis(0.65)
    mono = np.zeros_like(t)
    for start, f1, f2 in ((0.02, 1318.5, 1760.0), (0.28, 1396.9, 1864.7)):
        gate = (t >= start).astype(np.float64)
        lt = np.maximum(t - start, 0.0)
        env = np.exp(-lt * 11.5) * gate
        bell = np.sin(2.0 * math.pi * f1 * lt + 0.9 * np.sin(2.0 * math.pi * f2 * lt) * np.exp(-lt * 20.0))
        mono += bell * env
    left = mono
    right = np.roll(mono, int(0.0018 * SAMPLE_RATE)) * 0.95
    return _normalize_peak(_apply_fades(np.column_stack((left, right)), 0.002, 0.025), -2.0)


def synth_bass_drop() -> np.ndarray:
    """Cinematic sub-bass impact drop (135 Hz -> 36 Hz sweep + punch)."""
    rng = np.random.default_rng(20260108)
    t = _time_axis(1.10)
    freq = 36.0 + 99.0 * np.exp(-t * 6.5)
    phase = 2.0 * math.pi * np.cumsum(freq) / SAMPLE_RATE
    sub = np.sin(phase) * np.exp(-t * 2.1)
    harm = 0.28 * np.sin(2.0 * phase) * np.exp(-t * 4.5)
    punch = _fft_filter(rng.standard_normal(t.shape[0]), low_hz=60.0, high_hz=650.0, slope_hz=40.0)
    punch *= np.exp(-t * 28.0) * 0.55
    mono = _soft_clip(sub + harm + punch, drive=1.9)
    air = _fft_filter(rng.standard_normal(t.shape[0]), low_hz=120.0, high_hz=1800.0, slope_hz=80.0)
    air *= np.exp(-t * 3.8) * 0.12
    stereo = _pan_stereo(mono, 0.0) + np.column_stack((air, -np.roll(air, 64)))
    return _normalize_peak(_apply_fades(stereo, 0.002, 0.045), -1.2)


def synth_whoosh() -> np.ndarray:
    """Smooth left-to-right stereo camera whip-pan air whoosh."""
    rng = np.random.default_rng(20260109)
    t = _time_axis(0.35)
    u = t / 0.35
    noise = rng.standard_normal(t.shape[0])
    low_band = _fft_filter(noise, low_hz=180.0, high_hz=900.0, slope_hz=120.0)
    mid_band = _fft_filter(noise, low_hz=700.0, high_hz=3200.0, slope_hz=200.0)
    hi_band = _fft_filter(noise, low_hz=2000.0, high_hz=6800.0, slope_hz=300.0)
    env = np.sin(math.pi * u) ** 1.6
    bright = np.sin(math.pi * u) ** 3.0
    mono = (0.55 * low_band + 0.65 * mid_band * bright + 0.30 * hi_band * (bright**2)) * env
    pan = np.linspace(-0.75, 0.75, t.shape[0])
    return _normalize_peak(_apply_fades(_pan_stereo(mono, pan), 0.008, 0.015), -2.2)


# ---------------------------------------------------------------------------
# Seamless loopable CC0 underscore beds (matching MusicMood enum, 8s @ 120 BPM)
# ---------------------------------------------------------------------------


def _loop_fade(stereo: np.ndarray) -> np.ndarray:
    """Short 6 ms boundary taper so seamless concatenation never clicks."""
    return _apply_fades(stereo, 0.006, 0.006)


def synth_bgm_tense_pulse() -> np.ndarray:
    """Minimal muted dark synth pulse in A minor (120 BPM, 8.0s loop)."""
    rng = np.random.default_rng(20260201)
    t = _time_axis(BGM_LOOP_SECONDS)
    eighth = 0.25  # 120 BPM eighth note
    step_idx = np.floor(t / eighth).astype(int)
    local = t - step_idx * eighth
    bass_pattern = np.array([110.0, 110.0, 110.0, 130.81, 110.0, 110.0, 98.0, 103.83])
    hz = bass_pattern[step_idx % len(bass_pattern)]
    phase = 2.0 * math.pi * np.cumsum(hz) / SAMPLE_RATE
    bass_env = np.exp(-local * 11.0)
    bass = (0.75 * np.sin(phase) + 0.25 * np.sin(2.0 * phase)) * bass_env
    bass = _fft_filter(bass, low_hz=45.0, high_hz=620.0, slope_hz=60.0)

    # Subtle ticking hi-hat on off-beats
    hat_noise = _fft_filter(rng.standard_normal(t.shape[0]), low_hz=5500.0, high_hz=11000.0, slope_hz=400.0)
    hat_env = np.exp(-local * 65.0) * ((step_idx % 2 == 1).astype(np.float64) * 0.16 + 0.05)
    hat = hat_noise * hat_env

    # Dark fifth pad
    pad = (
        0.16 * np.sin(2.0 * math.pi * 220.0 * t)
        + 0.12 * np.sin(2.0 * math.pi * 329.63 * t)
    ) * (0.75 + 0.25 * np.sin(2.0 * math.pi * 0.25 * t))

    stereo = _pan_stereo(bass + pad, 0.0) + _pan_stereo(hat, 0.2 * np.sin(2.0 * math.pi * 0.5 * t))
    return _normalize_peak(_loop_fade(stereo), -4.0)


def synth_bgm_escalation_drive() -> np.ndarray:
    """Driving tension underscore with kick pulse and low arpeggio (8.0s loop)."""
    rng = np.random.default_rng(20260202)
    t = _time_axis(BGM_LOOP_SECONDS)
    sixteenth = 0.125
    step_16 = np.floor(t / sixteenth).astype(int)
    local_16 = t - step_16 * sixteenth

    arp_notes = np.array([110.0, 130.81, 164.81, 196.0, 110.0, 146.83, 174.61, 220.0])
    arp_hz = arp_notes[step_16 % len(arp_notes)]
    arp_phase = 2.0 * math.pi * np.cumsum(arp_hz) / SAMPLE_RATE
    arp_raw = np.tanh(2.2 * np.sin(arp_phase) + 0.8 * np.sin(2.0 * arp_phase))
    arp = _fft_filter(arp_raw * np.exp(-local_16 * 18.0), low_hz=90.0, high_hz=1800.0, slope_hz=120.0)

    # Four-on-the-floor tight kick
    beat = 0.5
    local_beat = np.mod(t, beat)
    kick_hz = 46.0 + 110.0 * np.exp(-local_beat * 34.0)
    kick = np.sin(2.0 * math.pi * np.cumsum(kick_hz) / SAMPLE_RATE) * np.exp(-local_beat * 12.0) * 0.72

    # Crisp driving shaker
    shaker = _fft_filter(rng.standard_normal(t.shape[0]), low_hz=4500.0, high_hz=10500.0, slope_hz=400.0)
    shaker *= np.exp(-local_16 * 52.0) * 0.14

    arp_pan = 0.35 * np.sin(2.0 * math.pi * 0.5 * t)
    stereo = _pan_stereo(kick, 0.0) + _pan_stereo(arp * 0.55, arp_pan) + _pan_stereo(shaker, -arp_pan)
    return _normalize_peak(_loop_fade(stereo), -3.5)


def synth_bgm_freeze_cut() -> np.ndarray:
    """Minimal airy tension hold for twist/record-scratch pause moments (8.0s loop)."""
    rng = np.random.default_rng(20260203)
    t = _time_axis(BGM_LOOP_SECONDS)
    drone = (
        0.55 * np.sin(2.0 * math.pi * 110.0 * t)
        + 0.30 * np.sin(2.0 * math.pi * 164.81 * t)
        + 0.15 * np.sin(2.0 * math.pi * 220.0 * t + 0.5 * np.sin(2.0 * math.pi * 0.25 * t))
    ) * (0.85 + 0.15 * np.sin(2.0 * math.pi * 0.125 * t))
    room = _fft_filter(rng.standard_normal(t.shape[0]), low_hz=160.0, high_hz=1400.0, slope_hz=100.0) * 0.08
    left = drone + room
    right = drone + np.roll(room, 192)
    return _normalize_peak(_loop_fade(np.column_stack((left, right))), -6.0)


def synth_bgm_defense_resolve() -> np.ndarray:
    """Clean hopeful-yet-serious plucked chord progression (C - G - Am - F, 8.0s loop)."""
    t = _time_axis(BGM_LOOP_SECONDS)
    bar_sec = 2.0
    bar_idx = np.floor(t / bar_sec).astype(int) % 4
    chords = (
        (261.63, 329.63, 392.00),  # C major
        (196.00, 293.66, 392.00),  # G major
        (220.00, 261.63, 329.63),  # A minor
        (174.61, 261.63, 349.23),  # F major
    )
    beat = 0.5
    local_beat = np.mod(t, beat)
    pluck_env = np.exp(-local_beat * 7.5)
    mono = np.zeros_like(t)
    for b_idx, freqs in enumerate(chords):
        mask = (bar_idx == b_idx).astype(np.float64)
        chord_sig = sum(np.sin(2.0 * math.pi * f * t) for f in freqs) / len(freqs)
        bass_sig = 0.55 * np.sin(2.0 * math.pi * (freqs[0] * 0.5) * t)
        mono += mask * (chord_sig * pluck_env + bass_sig * np.exp(-local_beat * 4.5))
    mono = _fft_filter(mono, low_hz=60.0, high_hz=2800.0, slope_hz=120.0)
    left = mono
    right = np.roll(mono, int(0.004 * SAMPLE_RATE)) * 0.96
    return _normalize_peak(_loop_fade(np.column_stack((left, right))), -4.0)


SFX_GENERATORS: dict[str, Callable[[], np.ndarray]] = {
    SfxId.PHONE_BUZZ.value: synth_phone_buzz,
    SfxId.POP_MSG.value: synth_pop_msg,
    SfxId.TYPING_FAST.value: synth_typing_fast,
    SfxId.CASH_DRAIN.value: synth_cash_drain,
    SfxId.GLITCH_ZAP.value: synth_glitch_zap,
    SfxId.RECORD_SCRATCH.value: synth_record_scratch,
    SfxId.ALARM_PING.value: synth_alarm_ping,
    SfxId.BASS_DROP.value: synth_bass_drop,
    SfxId.WHOOSH.value: synth_whoosh,
}

BGM_GENERATORS: dict[str, Callable[[], np.ndarray]] = {
    f"bgm_{MusicMood.TENSE_PULSE.value}": synth_bgm_tense_pulse,
    f"bgm_{MusicMood.ESCALATION_DRIVE.value}": synth_bgm_escalation_drive,
    f"bgm_{MusicMood.FREEZE_CUT.value}": synth_bgm_freeze_cut,
    f"bgm_{MusicMood.DEFENSE_RESOLVE.value}": synth_bgm_defense_resolve,
}


def _safe_child_path(base_dir: Path, filename: str) -> Path:
    clean_name = os.path.basename(filename)
    if clean_name != filename or not clean_name or clean_name in (".", ".."):
        raise ValueError(f"Invalid asset filename: {filename!r}")
    base_resolved = base_dir.resolve()
    target = (base_resolved / clean_name).resolve()
    if not str(target).startswith(str(base_resolved) + os.sep):
        raise ValueError(f"Refusing path outside output directory: {target}")
    return target


def _write_wav(path: Path, stereo: np.ndarray) -> dict[str, object]:
    if stereo.ndim != 2 or stereo.shape[1] != CHANNELS:
        raise ValueError(f"Expected stereo shape (N, 2), got {stereo.shape}")
    clipped = np.clip(stereo, -1.0, 1.0)
    pcm = np.round(clipped * 32767.0).astype("<i2")
    raw_bytes = pcm.tobytes()
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(CHANNELS)
        wf.setsampwidth(SAMPLE_WIDTH)
        wf.setframerate(SAMPLE_RATE)
        wf.writeframes(raw_bytes)

    floats = pcm.astype(np.float64) / 32768.0
    peak = float(np.max(np.abs(floats)))
    rms = float(np.sqrt(np.mean(floats**2)))
    sha256 = hashlib.sha256(path.read_bytes()).hexdigest()
    return {
        "file": path.name,
        "duration_sec": round(stereo.shape[0] / SAMPLE_RATE, 4),
        "sample_rate": SAMPLE_RATE,
        "channels": CHANNELS,
        "bit_depth": SAMPLE_WIDTH * 8,
        "peak_dbfs": round(20.0 * math.log10(max(peak, 1e-12)), 2),
        "rms_dbfs": round(20.0 * math.log10(max(rms, 1e-12)), 2),
        "bytes": path.stat().st_size,
        "sha256": sha256,
    }


def generate_bank(output_dir: Path) -> dict[str, object]:
    """Synthesize all SFX and BGM WAV assets into ``output_dir`` and write MANIFEST.json."""
    expected_sfx = {item.value for item in SfxId if item != SfxId.NONE}
    if set(SFX_GENERATORS) != expected_sfx:
        raise RuntimeError(
            f"SFX_GENERATORS keys {sorted(SFX_GENERATORS)} do not match SfxId enum {sorted(expected_sfx)}."
        )
    expected_bgm = {f"bgm_{item.value}" for item in MusicMood}
    if set(BGM_GENERATORS) != expected_bgm:
        raise RuntimeError(
            f"BGM_GENERATORS keys {sorted(BGM_GENERATORS)} do not match MusicMood enum {sorted(expected_bgm)}."
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    sfx_entries: dict[str, dict[str, object]] = {}
    for key, fn in sorted(SFX_GENERATORS.items()):
        dest = _safe_child_path(output_dir, f"{key}.wav")
        sfx_entries[key] = _write_wav(dest, fn())

    bgm_entries: dict[str, dict[str, object]] = {}
    for key, fn in sorted(BGM_GENERATORS.items()):
        dest = _safe_child_path(output_dir, f"{key}.wav")
        bgm_entries[key] = _write_wav(dest, fn())

    manifest: dict[str, object] = {
        "schema_version": "1.0.0",
        "license": LICENSE_ID,
        "generator": "src/audio/generate_sfx_bank.py",
        "sample_rate": SAMPLE_RATE,
        "channels": CHANNELS,
        "sfx": sfx_entries,
        "bgm": bgm_entries,
    }
    manifest_path = _safe_child_path(output_dir, MANIFEST_FILENAME)
    manifest_path.write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    return manifest


def verify_bank(output_dir: Path) -> list[str]:
    """Verify every generated WAV and MANIFEST.json entry; return list of error strings."""
    errors: list[str] = []
    manifest_path = _safe_child_path(output_dir, MANIFEST_FILENAME)
    if not manifest_path.is_file():
        return [f"Missing {manifest_path}"]

    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    expected_files = [f"{k}.wav" for k in sorted(SFX_GENERATORS)] + [
        f"{k}.wav" for k in sorted(BGM_GENERATORS)
    ]
    recorded: dict[str, dict[str, object]] = {}
    for section in ("sfx", "bgm"):
        for entry in manifest.get(section, {}).values():
            recorded[str(entry["file"])] = entry

    for filename in expected_files:
        wav_path = _safe_child_path(output_dir, filename)
        if not wav_path.is_file():
            errors.append(f"Missing WAV file: {wav_path}")
            continue
        if filename not in recorded:
            errors.append(f"Missing MANIFEST entry for {filename}")
            continue

        actual_sha = hashlib.sha256(wav_path.read_bytes()).hexdigest()
        if actual_sha != recorded[filename]["sha256"]:
            errors.append(f"SHA256 mismatch for {filename}")

        with wave.open(str(wav_path), "rb") as wf:
            if wf.getnchannels() != CHANNELS:
                errors.append(f"{filename}: expected {CHANNELS} channels, got {wf.getnchannels()}")
            if wf.getsampwidth() != SAMPLE_WIDTH:
                errors.append(f"{filename}: expected {SAMPLE_WIDTH}-byte PCM, got {wf.getsampwidth()}")
            if wf.getframerate() != SAMPLE_RATE:
                errors.append(f"{filename}: expected {SAMPLE_RATE} Hz, got {wf.getframerate()}")
            nframes = wf.getnframes()
            if nframes <= 0:
                errors.append(f"{filename}: empty audio stream")
                continue
            raw = wf.readframes(nframes)

        floats = np.frombuffer(raw, dtype="<i2").astype(np.float64) / 32768.0
        peak_dbfs = 20.0 * math.log10(max(float(np.max(np.abs(floats))), 1e-12))
        rms_dbfs = 20.0 * math.log10(max(float(np.sqrt(np.mean(floats**2))), 1e-12))
        if rms_dbfs < -60.0:
            errors.append(f"{filename}: effectively silent (RMS={rms_dbfs:.2f} dBFS)")
        if peak_dbfs > -0.4:
            errors.append(f"{filename}: clipping risk (peak={peak_dbfs:.2f} dBFS)")

    return errors


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate and verify TrapBlock CC0 SFX & BGM bank.")
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("assets/audio"),
        help="Destination directory for synthesized WAV files and MANIFEST.json.",
    )
    parser.add_argument(
        "--verify",
        action="store_true",
        help="Verify WAV format, loudness bounds, and SHA256 manifest after generation.",
    )
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Skip synthesis and only verify an existing audio bank.",
    )
    args = parser.parse_args(argv)

    if not args.verify_only:
        manifest = generate_bank(args.output_dir)
        sfx_count = len(manifest["sfx"])  # type: ignore[arg-type]
        bgm_count = len(manifest["bgm"])  # type: ignore[arg-type]
        print(f"Generated {sfx_count} SFX + {bgm_count} BGM CC0 WAV files in {args.output_dir}")

    if args.verify or args.verify_only:
        errors = verify_bank(args.output_dir)
        if errors:
            for err in errors:
                print(f"ERROR: {err}", file=sys.stderr)
            return 1
        print(f"OK: Verified audio bank in {args.output_dir}")

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
