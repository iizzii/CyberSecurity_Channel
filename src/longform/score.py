"""Deterministic procedural cinematic score engine for TrapBlock long-form documentaries.

Generates cue-based, evolving, Content-ID-free underscore at 48 kHz stereo (pure NumPy DSP):
  - ``cold_open``   : sub drone + heartbeat pulse + sparse glass-bell motif (D minor)
  - ``investigate`` : dark pad + muted 16th pluck arpeggio + soft ticking hats (92 BPM)
  - ``tension``     : pulsing 8th bass ostinato + filter-rising pad + kick/hat build + riser (108 BPM)
  - ``impact``      : cinematic boom, then a low breathing drone tail (hard hit -> space)
  - ``silence``     : near-silent room tone so a freeze/pivot line lands on its own
  - ``defense``     : warm F-major pad + bright arpeggio + soft kick/clap groove (100 BPM)
  - ``resolve``     : end-screen resolution that lands on a sustained F-major chord
  - ``card``        : chapter-title hit (boom on the reveal) + dark drone with ticking clock

Every cue is synthesized at its exact required length (never a short loop), layers enter and
exit by bar position, arpeggio patterns rotate every 4 bars, and cues crossfade (or hard-cut
into impacts / silence for drama). All randomness is seeded for byte-reproducible renders.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

import numpy as np

SR = 48_000
TABLE_N = 4096

_PITCH_CLASS = {
    "C": 0,
    "C#": 1,
    "Db": 1,
    "D": 2,
    "D#": 3,
    "Eb": 3,
    "E": 4,
    "F": 5,
    "F#": 6,
    "Gb": 6,
    "G": 7,
    "G#": 8,
    "Ab": 8,
    "A": 9,
    "A#": 10,
    "Bb": 10,
    "B": 11,
}

PROGRESSIONS: dict[str, list[tuple[str, str]]] = {
    "cold_open": [("D", "min")],
    "investigate": [("D", "min"), ("Bb", "maj"), ("F", "maj"), ("C", "maj")],
    "tension": [("D", "min"), ("Bb", "maj"), ("G", "min"), ("A", "maj")],
    "impact": [("D", "min")],
    "defense": [("F", "maj"), ("C", "maj"), ("D", "min"), ("Bb", "maj")],
    "resolve": [("Bb", "maj"), ("C", "maj"), ("F", "maj"), ("F", "maj")],
    "card": [("D", "min")],
}
TEMPO_BPM: dict[str, float] = {
    "cold_open": 64.0,
    "investigate": 92.0,
    "tension": 108.0,
    "impact": 60.0,
    "defense": 100.0,
    "resolve": 96.0,
    "card": 108.0,
}
TARGET_RMS_DBFS: dict[str, float] = {
    "cold_open": -24.0,
    "investigate": -23.0,
    "tension": -20.5,
    "impact": -20.0,
    "silence": -58.0,
    "defense": -21.5,
    "resolve": -22.0,
    "card": -20.0,
}
CUE_KINDS = frozenset(TARGET_RMS_DBFS)
HARD_CUT_INTO = frozenset({"impact", "card", "silence"})
ARP_PATTERNS: tuple[tuple[int, ...], ...] = (
    (0, 1, 2, 3),
    (0, 2, 1, 3, 0, 2, 1, 3),
    (0, 1, 2, 3, 2, 1),
    (0, 0, 2, 0, 1, 0, 2, 3),
)


def midi_to_hz(midi: float) -> float:
    return 440.0 * 2.0 ** ((midi - 69.0) / 12.0)


def chord_notes(root: str, quality: str, octave: int, *, add9: bool = False) -> list[int]:
    """Return MIDI notes for a triad (optionally with an added 9th) rooted at ``root``/``octave``."""
    if root not in _PITCH_CLASS:
        raise ValueError(f"Unknown chord root {root!r}")
    base = 12 * (octave + 1) + _PITCH_CLASS[root]
    intervals = {"maj": [0, 4, 7], "min": [0, 3, 7], "sus2": [0, 2, 7]}.get(quality)
    if intervals is None:
        raise ValueError(f"Unknown chord quality {quality!r}")
    notes = [base + i for i in intervals]
    if add9:
        notes.append(base + 14)
    return notes


def _make_table(kind: str) -> np.ndarray:
    x = np.arange(TABLE_N, dtype=np.float64) / TABLE_N
    out = np.zeros(TABLE_N, dtype=np.float64)
    if kind == "saw":
        for k in range(1, 25):
            out += ((-1.0) ** (k + 1)) * np.sin(2.0 * math.pi * k * x) / k
    elif kind == "tri":
        for i, k in enumerate(range(1, 30, 2)):
            out += ((-1.0) ** i) * np.sin(2.0 * math.pi * k * x) / (k * k)
    elif kind == "warm":
        for k, amp in ((1, 1.0), (2, 0.42), (3, 0.2), (4, 0.09), (5, 0.04)):
            out += amp * np.sin(2.0 * math.pi * k * x)
    else:
        raise ValueError(f"Unknown wavetable {kind!r}")
    return out / float(np.max(np.abs(out)))


_TABLES: dict[str, np.ndarray] = {name: _make_table(name) for name in ("saw", "tri", "warm")}


def _osc(table: np.ndarray, freq: float | np.ndarray, n: int, phase0: float = 0.0) -> np.ndarray:
    """Linear-interpolated wavetable oscillator (scalar or per-sample frequency)."""
    if n <= 0:
        return np.zeros(0, dtype=np.float64)
    if np.isscalar(freq):
        inc = np.full(n, float(freq) / SR, dtype=np.float64)
    else:
        inc = np.asarray(freq, dtype=np.float64)[:n] / SR
    phase = (phase0 + np.cumsum(inc)) % 1.0
    pos = phase * TABLE_N
    i0 = pos.astype(np.int64) % TABLE_N
    frac = pos - np.floor(pos)
    i1 = (i0 + 1) % TABLE_N
    return table[i0] * (1.0 - frac) + table[i1] * frac


def _fft_band(signal: np.ndarray, low_hz: float | None = None, high_hz: float | None = None) -> np.ndarray:
    """Zero-phase raised-cosine band filter for 1D signals."""
    n = signal.shape[0]
    if n < 16:
        return signal.copy()
    freqs = np.fft.rfftfreq(n, d=1.0 / SR)
    mask = np.ones_like(freqs)
    if low_hz is not None:
        slope = max(low_hz * 0.5, 20.0)
        trans = np.clip((freqs - (low_hz - slope * 0.5)) / slope, 0.0, 1.0)
        mask *= 0.5 - 0.5 * np.cos(math.pi * trans)
    if high_hz is not None:
        slope = max(high_hz * 0.35, 60.0)
        trans = np.clip(((high_hz + slope * 0.5) - freqs) / slope, 0.0, 1.0)
        mask *= 0.5 - 0.5 * np.cos(math.pi * trans)
    mask[0] = 0.0
    return np.fft.irfft(np.fft.rfft(signal) * mask, n=n)


def _band_stereo(stereo: np.ndarray, low_hz: float | None = None, high_hz: float | None = None) -> np.ndarray:
    out = np.empty_like(stereo)
    out[:, 0] = _fft_band(stereo[:, 0], low_hz, high_hz)
    out[:, 1] = _fft_band(stereo[:, 1], low_hz, high_hz)
    return out


def _pan(mono: np.ndarray, pan: float) -> np.ndarray:
    angle = (float(np.clip(pan, -1.0, 1.0)) + 1.0) * (math.pi / 4.0)
    return np.column_stack((mono * math.cos(angle), mono * math.sin(angle)))


def _add(out: np.ndarray, start: int, clip: np.ndarray) -> None:
    """Add ``clip`` (N,2) into ``out`` at ``start`` with bounds clipping."""
    if start >= out.shape[0] or clip.shape[0] == 0:
        return
    s0 = max(start, 0)
    c0 = s0 - start
    s1 = min(out.shape[0], start + clip.shape[0])
    if s1 > s0:
        out[s0:s1] += clip[c0 : c0 + (s1 - s0)]


def _rms_db(stereo: np.ndarray) -> float:
    if stereo.size == 0:
        return -120.0
    energy = np.mean(stereo.astype(np.float64) ** 2, axis=1)
    peak = float(np.max(energy)) if energy.size else 0.0
    if peak <= 1e-14:
        return -120.0
    active = energy[energy >= peak * 1e-3]
    rms = math.sqrt(float(np.mean(active))) if active.size else 1e-7
    return 20.0 * math.log10(max(rms, 1e-7))


def _normalize_rms(stereo: np.ndarray, target_db: float, peak_ceiling: float = 0.89) -> np.ndarray:
    cur = _rms_db(stereo)
    if cur <= -110.0:
        return stereo
    out = stereo * (10.0 ** ((target_db - cur) / 20.0))
    peak = float(np.max(np.abs(out))) if out.size else 0.0
    if peak > peak_ceiling:
        out *= peak_ceiling / peak
    return out


def _fade(stereo: np.ndarray, fade_in: int, fade_out: int, *, equal_power: bool = True) -> np.ndarray:
    out = stereo.copy()
    n = out.shape[0]
    fi = min(max(fade_in, 0), n)
    fo = min(max(fade_out, 0), n)
    if fi > 0:
        u = np.linspace(0.0, 1.0, fi)
        ramp = np.sin(u * math.pi / 2.0) if equal_power else u
        out[:fi] *= ramp[:, None]
    if fo > 0:
        u = np.linspace(0.0, 1.0, fo)
        ramp = np.cos(u * math.pi / 2.0) if equal_power else 1.0 - u
        out[n - fo :] *= ramp[:, None]
    return out


# ---------------------------------------------------------------------------
# Reverb (synthetic stereo IR + overlap-add FFT convolution)
# ---------------------------------------------------------------------------


def _make_ir(seconds: float, seed: int) -> np.ndarray:
    rng = np.random.default_rng(seed)
    n = int(seconds * SR)
    t = np.arange(n, dtype=np.float64) / SR
    env = np.exp(-t * (6.9 / max(seconds, 0.1)))
    ir = np.column_stack((rng.standard_normal(n), rng.standard_normal(n))) * env[:, None]
    ir = _band_stereo(ir, low_hz=180.0, high_hz=5200.0)
    pre = int(0.018 * SR)
    ir = np.vstack((np.zeros((pre, 2)), ir))
    energy = math.sqrt(float(np.sum(ir**2)) / 2.0)
    return ir / max(energy, 1e-9)


def _convolve_ola(x: np.ndarray, ir: np.ndarray, block: int = 1 << 16) -> np.ndarray:
    n, m = x.shape[0], ir.shape[0]
    out = np.zeros((n + m - 1, 2), dtype=np.float64)
    nfft = 1 << int(math.ceil(math.log2(block + m - 1)))
    ir_f = [np.fft.rfft(ir[:, ch], nfft) for ch in range(2)]
    for start in range(0, n, block):
        seg = x[start : start + block]
        seg_len = seg.shape[0]
        for ch in range(2):
            y = np.fft.irfft(np.fft.rfft(seg[:, ch], nfft) * ir_f[ch], nfft)[: seg_len + m - 1]
            out[start : start + seg_len + m - 1, ch] += y
    return out


def _reverb(dry: np.ndarray, wet: float, seconds: float = 1.7, seed: int = 7) -> np.ndarray:
    if dry.shape[0] == 0 or wet <= 0.0:
        return dry
    ir = _make_ir(seconds, seed)
    tail = _convolve_ola(dry, ir)[: dry.shape[0]]
    return dry * (1.0 - wet * 0.5) + tail * wet


# ---------------------------------------------------------------------------
# Instruments
# ---------------------------------------------------------------------------


def _pad(
    prog: list[tuple[str, str]],
    bar_sec: float,
    n: int,
    rng: np.random.Generator,
    *,
    octave: int = 3,
    cutoff: float = 1300.0,
    detune_cents: float = 9.0,
    add9: bool = True,
    table: str = "saw",
) -> np.ndarray:
    out = np.zeros((n, 2), dtype=np.float64)
    bar_n = max(int(round(bar_sec * SR)), 1)
    attack = int(0.45 * SR)
    release = int(1.0 * SR)
    det = 2.0 ** (detune_cents / 1200.0)
    for bar in range(int(math.ceil(n / bar_n))):
        s0 = bar * bar_n
        seg_n = min(bar_n + release, n - s0)
        if seg_n <= 0:
            break
        root, qual = prog[bar % len(prog)]
        notes = chord_notes(root, qual, octave, add9=add9)
        env = np.ones(seg_n, dtype=np.float64)
        a = min(attack, seg_n)
        env[:a] = np.sin(np.linspace(0.0, math.pi / 2.0, a))
        if seg_n > bar_n:
            env[bar_n:] *= np.cos(np.linspace(0.0, math.pi / 2.0, seg_n - bar_n))
        seg = np.zeros((seg_n, 2), dtype=np.float64)
        for midi in notes:
            f = midi_to_hz(midi)
            seg[:, 0] += _osc(_TABLES[table], f / det, seg_n, float(rng.random()))
            seg[:, 1] += _osc(_TABLES[table], f * det, seg_n, float(rng.random()))
        seg *= (env / len(notes))[:, None]
        out[s0 : s0 + seg_n] += seg
    return _band_stereo(out, low_hz=70.0, high_hz=cutoff)


def _pluck_wave(freq: float, length: int, decay: float) -> np.ndarray:
    t = np.arange(length, dtype=np.float64) / SR
    body = _osc(_TABLES["tri"], freq, length) + 0.22 * np.sin(2.0 * math.pi * 2.0 * freq * t)
    env = (1.0 - np.exp(-t / 0.003)) * np.exp(-t / max(decay, 0.02))
    return body * env


def _pingpong(stereo: np.ndarray, delay: int, feedback: float = 0.32, mix: float = 0.28, taps: int = 4) -> np.ndarray:
    out = stereo.copy()
    n = stereo.shape[0]
    src_l = stereo[:, 0]
    src_r = stereo[:, 1]
    gain = mix
    for tap in range(1, taps + 1):
        off = delay * tap
        if off >= n:
            break
        if tap % 2 == 1:
            out[off:, 1] += src_l[: n - off] * gain
        else:
            out[off:, 0] += src_r[: n - off] * gain
        gain *= feedback
    return out


def _arp(
    prog: list[tuple[str, str]],
    bpm: float,
    n: int,
    rng: np.random.Generator,
    *,
    octave: int = 4,
    decay: float = 0.17,
    start_bar: int = 0,
    density: float = 1.0,
    gain_ramp: np.ndarray | None = None,
) -> np.ndarray:
    out = np.zeros((n, 2), dtype=np.float64)
    step_sec = 60.0 / bpm / 4.0
    note_len = int(min(0.7, decay * 5.0) * SR)
    cache: dict[int, np.ndarray] = {}
    total_steps = int(n / (step_sec * SR)) + 1
    for step in range(total_steps):
        bar = step // 16
        if bar < start_bar or rng.random() > density:
            continue
        i0 = int(round(step * step_sec * SR))
        if i0 >= n:
            break
        pattern = ARP_PATTERNS[(bar // 4) % len(ARP_PATTERNS)]
        root, qual = prog[bar % len(prog)]
        tones = [*chord_notes(root, qual, octave), chord_notes(root, qual, octave + 1)[0]]
        midi = tones[pattern[step % len(pattern)] % len(tones)]
        if midi not in cache:
            cache[midi] = _pluck_wave(midi_to_hz(midi), note_len, decay)
        vel = 0.62 + (0.3 if step % 4 == 0 else 0.0) + float(rng.uniform(-0.06, 0.06))
        if gain_ramp is not None:
            vel *= float(gain_ramp[min(i0, gain_ramp.shape[0] - 1)])
        pan = 0.38 * math.sin(2.0 * math.pi * (step % 16) / 16.0)
        _add(out, i0, _pan(cache[midi] * vel, pan))
    delay = int(round(0.75 * 60.0 / bpm * SR))
    out = _pingpong(out, delay)
    return _band_stereo(out, low_hz=170.0, high_hz=5200.0)


def _bass(
    prog: list[tuple[str, str]],
    bpm: float,
    n: int,
    *,
    pattern: tuple[tuple[int, int, int], ...],
    start_bar: int = 0,
    octave: int = 2,
    gain_ramp: np.ndarray | None = None,
) -> np.ndarray:
    """``pattern`` items: (start_16th, length_16ths, semitone_offset) repeated each bar."""
    out = np.zeros((n, 2), dtype=np.float64)
    step_sec = 60.0 / bpm / 4.0
    bar_n = 16 * step_sec * SR
    for bar in range(int(math.ceil(n / bar_n))):
        if bar < start_bar:
            continue
        root, qual = prog[bar % len(prog)]
        root_midi = chord_notes(root, qual, octave)[0]
        for start16, len16, offset in pattern:
            i0 = int(round(bar * bar_n + start16 * step_sec * SR))
            if i0 >= n:
                break
            length = int(len16 * step_sec * SR)
            t = np.arange(length, dtype=np.float64) / SR
            f = midi_to_hz(root_midi + offset)
            wave = np.sin(2.0 * math.pi * f * t) + 0.3 * np.sin(2.0 * math.pi * 2.0 * f * t)
            wave += 0.18 * _osc(_TABLES["tri"], f, length)
            env = (1.0 - np.exp(-t / 0.004)) * (0.75 + 0.25 * np.exp(-t / 0.09))
            rel = min(int(0.04 * SR), length)
            if rel > 0:
                env[-rel:] *= np.linspace(1.0, 0.0, rel)
            vel = 1.0
            if gain_ramp is not None:
                vel = float(gain_ramp[min(i0, gain_ramp.shape[0] - 1)])
            mono = np.tanh(1.6 * wave * env) * vel
            _add(out, i0, _pan(mono, 0.0))
    return _band_stereo(out, low_hz=32.0, high_hz=950.0)


def _kick_sample(rng: np.random.Generator) -> np.ndarray:
    t = np.arange(int(0.42 * SR), dtype=np.float64) / SR
    f = 45.0 + 78.0 * np.exp(-t * 28.0)
    body = np.sin(2.0 * math.pi * np.cumsum(f) / SR) * np.exp(-t * 7.5)
    click = _fft_band(rng.standard_normal(t.shape[0]), low_hz=1800.0, high_hz=7000.0) * np.exp(-t * 320.0) * 0.18
    return np.tanh(1.35 * (body + click))


def _hat_sample(rng: np.random.Generator, *, open_hat: bool = False) -> np.ndarray:
    dur = 0.22 if open_hat else 0.06
    t = np.arange(int(dur * SR), dtype=np.float64) / SR
    noise = _fft_band(rng.standard_normal(t.shape[0]), low_hz=6800.0, high_hz=13500.0)
    return noise * np.exp(-t / (0.08 if open_hat else 0.018))


def _clap_sample(rng: np.random.Generator) -> np.ndarray:
    t = np.arange(int(0.3 * SR), dtype=np.float64) / SR
    noise = _fft_band(rng.standard_normal(t.shape[0]), low_hz=900.0, high_hz=3600.0)
    env = np.zeros_like(t)
    for off in (0.0, 0.011, 0.023):
        env += np.where(t >= off, np.exp(-(t - off) / 0.012), 0.0) * 0.6
    env += np.where(t >= 0.03, np.exp(-(t - 0.03) / 0.09), 0.0)
    return noise * env


def _place(out: np.ndarray, sample: np.ndarray, times: list[float], gains: list[float], pans: list[float]) -> None:
    for t0, g, p in zip(times, gains, pans, strict=True):
        _add(out, int(round(t0 * SR)), _pan(sample * g, p))


def _grid_times(n: int, bpm: float, division: int, start_bar: int = 0, offset16: int = 0) -> list[float]:
    """Return onset times (sec) every ``division`` sixteenths starting at ``offset16`` within each bar."""
    step = 60.0 / bpm / 4.0
    total = n / SR
    times: list[float] = []
    k = start_bar * 16 + offset16
    while k * step < total:
        times.append(k * step)
        k += division
    return times


def _bell(freq: float, seconds: float = 2.8) -> np.ndarray:
    t = np.arange(int(seconds * SR), dtype=np.float64) / SR
    mod = np.sin(2.0 * math.pi * freq * 3.5 * t) * (2.0 * np.exp(-t * 3.2))
    car = np.sin(2.0 * math.pi * freq * t + mod) * np.exp(-t * 1.5)
    shimmer = 0.28 * np.sin(2.0 * math.pi * 2.01 * freq * t) * np.exp(-t * 2.6)
    attack = 1.0 - np.exp(-t / 0.002)
    return (car + shimmer) * attack


def _drone(n: int, rng: np.random.Generator, root_midi: int = 38) -> np.ndarray:
    t = np.arange(n, dtype=np.float64) / SR
    f1 = midi_to_hz(root_midi)
    f2 = midi_to_hz(root_midi + 7)
    lfo = 0.78 + 0.22 * np.sin(2.0 * math.pi * 0.07 * t + float(rng.random()) * 6.28)
    left = (np.sin(2.0 * math.pi * f1 * t) + 0.55 * np.sin(2.0 * math.pi * f2 * t) + 0.3 * np.sin(2.0 * math.pi * 2.0 * f1 * t)) * lfo
    right = (np.sin(2.0 * math.pi * f1 * 1.002 * t + 0.4) + 0.55 * np.sin(2.0 * math.pi * f2 * 0.998 * t)) * lfo
    air = _fft_band(rng.standard_normal(n), low_hz=200.0, high_hz=1400.0) * 0.06
    stereo = np.column_stack((left + air, right + np.roll(air, 211)))
    attack = min(int(1.6 * SR), n)
    stereo[:attack] *= np.linspace(0.0, 1.0, attack)[:, None]
    return stereo


def _heartbeat(n: int, bpm: float = 64.0) -> np.ndarray:
    out = np.zeros((n, 2), dtype=np.float64)
    t = np.arange(int(0.32 * SR), dtype=np.float64) / SR
    f = 34.0 + 38.0 * np.exp(-t * 22.0)
    thump = np.sin(2.0 * math.pi * np.cumsum(f) / SR) * np.exp(-t * 9.0)
    period = 60.0 / bpm
    k = 0
    while k * period * SR < n:
        base = k * period
        _place(out, thump, [base, base + 0.21], [1.0, 0.62], [0.0, 0.0])
        k += 1
    return _band_stereo(out, low_hz=25.0, high_hz=240.0)


def riser(n: int, seed: int = 11) -> np.ndarray:
    """Noise + pitch riser that swells to full intensity exactly at its final sample."""
    rng = np.random.default_rng(seed)
    if n <= 0:
        return np.zeros((0, 2), dtype=np.float64)
    u = np.linspace(0.0, 1.0, n)
    parts = 6
    noise_l = rng.standard_normal(n)
    noise_r = rng.standard_normal(n)
    swept = np.zeros((n, 2), dtype=np.float64)
    bounds = np.linspace(0, n, parts + 1).astype(int)
    for i in range(parts):
        a, b = bounds[i], bounds[i + 1]
        if b - a < 32:
            continue
        hi = 900.0 + 8200.0 * (i + 1) / parts
        lo = 220.0 + 2200.0 * i / parts
        swept[a:b, 0] = _fft_band(noise_l[a:b], lo, hi)
        swept[a:b, 1] = _fft_band(noise_r[a:b], lo, hi)
    f = 180.0 * (1300.0 / 180.0) ** u
    tone = 0.32 * np.sin(2.0 * math.pi * np.cumsum(f) / SR)
    amp = u**2.2
    out = (swept * 0.7 + tone[:, None]) * amp[:, None]
    return _normalize_rms(out, -18.0)


def impact(n: int, seed: int = 13) -> np.ndarray:
    rng = np.random.default_rng(seed)
    length = max(n, int(0.5 * SR))
    t = np.arange(length, dtype=np.float64) / SR
    f = 28.0 + 30.0 * np.exp(-t * 4.5)
    boom = np.sin(2.0 * math.pi * np.cumsum(f) / SR) * np.exp(-t * 1.6)
    burst = _fft_band(rng.standard_normal(length), low_hz=90.0, high_hz=2400.0) * np.exp(-t * 9.0) * 0.6
    mono = np.tanh(1.5 * (boom + burst))
    stereo = np.column_stack((mono, np.roll(mono, 37) * 0.97))
    return _reverb(stereo, wet=0.35, seconds=2.4, seed=seed)[:n]


def room_tone(n: int, seed: int = 17) -> np.ndarray:
    rng = np.random.default_rng(seed)
    white = rng.standard_normal((n, 2))
    return _band_stereo(white, low_hz=60.0, high_hz=700.0) * 0.004


# ---------------------------------------------------------------------------
# Cue recipes
# ---------------------------------------------------------------------------


def _cue_cold_open(n: int, rng: np.random.Generator) -> np.ndarray:
    bar_sec = 240.0 / TEMPO_BPM["cold_open"]
    out = _drone(n, rng) * 0.5 + _heartbeat(n) * 0.9
    motif = [74, 77, 81, 76]  # D5 F5 A5 E5
    bells = np.zeros((n, 2), dtype=np.float64)
    k = 0
    while k * bar_sec * SR < n:
        if k % 2 == 1:
            note = motif[(k // 2) % len(motif)]
            _add(bells, int(k * bar_sec * SR), _pan(_bell(midi_to_hz(note)) * 0.22, 0.3 if k % 4 == 1 else -0.3))
        k += 1
    return out + _reverb(bells, wet=0.55, seconds=2.6, seed=31)


def _cue_investigate(n: int, rng: np.random.Generator) -> np.ndarray:
    bpm = TEMPO_BPM["investigate"]
    prog = PROGRESSIONS["investigate"]
    bar_sec = 240.0 / bpm
    pad = _pad(prog, bar_sec, n, rng, octave=3, cutoff=1050.0) * 0.55
    arp = _arp(prog, bpm, n, rng, octave=4, decay=0.15, start_bar=1, density=0.9) * 0.42
    bass = _bass(prog, bpm, n, pattern=((0, 6, 0), (8, 6, 0)), start_bar=2) * 0.33
    hats = np.zeros((n, 2), dtype=np.float64)
    times = _grid_times(n, bpm, 2, start_bar=2)
    _place(hats, _hat_sample(rng), times, [0.07 + 0.05 * (i % 2) for i in range(len(times))], [0.25] * len(times))
    bells = np.zeros((n, 2), dtype=np.float64)
    k = 0
    while k * bar_sec * SR < n:
        if k % 4 == 3:
            _add(bells, int(k * bar_sec * SR), _pan(_bell(midi_to_hz(81 if k % 8 == 3 else 77)) * 0.12, -0.35))
        k += 1
    melodic = _reverb(pad + arp + bells, wet=0.3, seconds=1.9, seed=41)
    return melodic + bass + hats


def _cue_tension(n: int, rng: np.random.Generator, intensity: tuple[float, float]) -> np.ndarray:
    bpm = TEMPO_BPM["tension"]
    prog = PROGRESSIONS["tension"]
    bar_sec = 240.0 / bpm
    ramp = np.linspace(intensity[0], intensity[1], n)
    dark = _pad(prog, bar_sec, n, rng, octave=3, cutoff=700.0, add9=False)
    bright = _pad(prog, bar_sec, n, rng, octave=3, cutoff=2600.0, add9=False)
    pad = (dark * (1.0 - ramp)[:, None] + bright * ramp[:, None]) * 0.5
    # Rhythmic sidechain pump on the pad (8th notes)
    t = np.arange(n, dtype=np.float64) / SR
    pump = 0.72 + 0.28 * (np.mod(t, 60.0 / bpm / 2.0) / (60.0 / bpm / 2.0)) ** 0.6
    pad *= pump[:, None]
    bass = _bass(
        prog,
        bpm,
        n,
        pattern=tuple((i * 2, 2, 12 if i % 4 == 3 else 0) for i in range(8)),
        gain_ramp=0.75 + 0.25 * ramp,
    ) * 0.42
    drums = np.zeros((n, 2), dtype=np.float64)
    hat_times = _grid_times(n, bpm, 1, start_bar=1)
    hat_gains = [
        (0.05 + 0.07 * float(ramp[min(int(x * SR), n - 1)])) * (1.25 if i % 2 == 0 else 0.8)
        for i, x in enumerate(hat_times)
    ]
    _place(drums, _hat_sample(rng), hat_times, hat_gains, [0.22] * len(hat_times))
    kick = _kick_sample(rng)
    bar_n = bar_sec * SR
    kick_times = [x for x in _grid_times(n, bpm, 4, start_bar=2) if (x * SR // bar_n) >= 5 or round(x / (60.0 / bpm)) % 2 == 0]
    _place(drums, kick, kick_times, [0.5 + 0.3 * float(ramp[min(int(x * SR), n - 1)]) for x in kick_times], [0.0] * len(kick_times))
    arp = _arp(prog, bpm, n, rng, octave=4, decay=0.1, start_bar=3, density=0.75, gain_ramp=ramp) * 0.25
    out = _reverb(pad + arp, wet=0.22, seconds=1.6, seed=53) + bass + drums
    bars = n / bar_n
    if bars >= 4.0:
        rise_n = int(min(2.0 * bar_n, n * 0.4))
        _add(out, n - rise_n, riser(rise_n, seed=int(rng.integers(1, 1 << 30))) * 0.55)
    return out


def _cue_impact(n: int, rng: np.random.Generator) -> np.ndarray:
    out = impact(n, seed=int(rng.integers(1, 1 << 30)))
    if out.shape[0] < n:
        out = np.vstack((out, np.zeros((n - out.shape[0], 2))))
    drone = _drone(n, rng) * 0.32
    start = min(int(0.5 * SR), n)
    drone[:start] *= 0.0
    t = np.arange(n, dtype=np.float64) / SR
    string = _osc(_TABLES["warm"], midi_to_hz(69), n) * (0.75 + 0.25 * np.sin(2.0 * math.pi * 5.5 * t)) * 0.07
    string_env = np.clip((t - 0.8) / 1.5, 0.0, 1.0)
    return out + drone + _reverb(_pan(string * string_env, 0.15), wet=0.5, seconds=2.2, seed=61)


def _cue_defense(n: int, rng: np.random.Generator, *, prog_key: str = "defense", sparse: bool = False) -> np.ndarray:
    bpm = TEMPO_BPM[prog_key]
    prog = PROGRESSIONS[prog_key]
    bar_sec = 240.0 / bpm
    pad = _pad(prog, bar_sec, n, rng, octave=3, cutoff=2300.0, detune_cents=7.0) * 0.5
    arp = _arp(prog, bpm, n, rng, octave=5 if not sparse else 4, decay=0.2, start_bar=1, density=0.95 if not sparse else 0.6) * 0.32
    bass = _bass(prog, bpm, n, pattern=((0, 5, 0), (6, 2, 0), (8, 6, 7) if not sparse else (8, 6, 0)), start_bar=1) * 0.32
    drums = np.zeros((n, 2), dtype=np.float64)
    if not sparse:
        kick_times = _grid_times(n, bpm, 8, start_bar=2)
        _place(drums, _kick_sample(rng), kick_times, [0.42] * len(kick_times), [0.0] * len(kick_times))
        clap_times = _grid_times(n, bpm, 8, start_bar=2, offset16=4)
        _place(drums, _clap_sample(rng), clap_times, [0.16] * len(clap_times), [0.1] * len(clap_times))
        shaker_times = _grid_times(n, bpm, 2, start_bar=4)
        _place(drums, _hat_sample(rng), shaker_times, [0.05 + 0.03 * (i % 2) for i in range(len(shaker_times))], [-0.25] * len(shaker_times))
    melodic = _reverb(pad + arp, wet=0.24, seconds=1.8, seed=71)
    return melodic + bass + drums


def _cue_resolve(n: int, rng: np.random.Generator) -> np.ndarray:
    out = _cue_defense(n, rng, prog_key="resolve", sparse=True)
    hold = min(int(4.5 * SR), n)
    if hold > SR:
        final = _pad([("F", "maj")], hold / SR + 1.0, hold, rng, octave=3, cutoff=2000.0) * 0.6
        out[n - hold :] = out[n - hold :] * np.linspace(1.0, 0.35, hold)[:, None] + final
    fade = min(int(2.8 * SR), n)
    out[n - fade :] *= np.cos(np.linspace(0.0, math.pi / 2.0, fade))[:, None]
    return out


def _cue_card(n: int, rng: np.random.Generator) -> np.ndarray:
    out = np.zeros((n, 2), dtype=np.float64)
    hit_at = min(int(0.3 * SR), n)
    _add(out, hit_at, impact(max(n - hit_at, 1), seed=int(rng.integers(1, 1 << 30))) * 0.9)
    drone = _drone(n, rng, root_midi=38) * 0.28
    out += drone
    tick_times = _grid_times(n, TEMPO_BPM["card"], 2)
    _place(out, _hat_sample(rng), tick_times, [0.05] * len(tick_times), [0.3] * len(tick_times))
    return out


def render_cue(kind: str, n: int, *, seed: int, intensity: tuple[float, float] = (0.45, 1.0)) -> np.ndarray:
    """Render a single music cue of exactly ``n`` samples (float64 stereo, RMS-normalized)."""
    if kind not in CUE_KINDS:
        raise ValueError(f"Unknown cue kind {kind!r}; expected one of {sorted(CUE_KINDS)}")
    if n <= 0:
        return np.zeros((0, 2), dtype=np.float64)
    rng = np.random.default_rng(seed)
    if kind == "silence":
        return room_tone(n, seed=seed)
    if kind == "cold_open":
        out = _cue_cold_open(n, rng)
    elif kind == "investigate":
        out = _cue_investigate(n, rng)
    elif kind == "tension":
        out = _cue_tension(n, rng, intensity)
    elif kind == "impact":
        out = _cue_impact(n, rng)
    elif kind == "defense":
        out = _cue_defense(n, rng)
    elif kind == "resolve":
        out = _cue_resolve(n, rng)
    else:
        out = _cue_card(n, rng)
    out = out[:n]
    if out.shape[0] < n:
        out = np.vstack((out, np.zeros((n - out.shape[0], 2))))
    return _normalize_rms(out, TARGET_RMS_DBFS[kind])


@dataclass(frozen=True)
class CueSpec:
    kind: str
    start: int
    end: int
    seed: int
    intensity: tuple[float, float] = (0.45, 1.0)


def merge_adjacent_cues(cues: list[CueSpec]) -> list[CueSpec]:
    """Merge back-to-back cues of the same kind so the music never restarts mid-mood."""
    merged: list[CueSpec] = []
    for cue in sorted(cues, key=lambda c: c.start):
        if cue.end <= cue.start:
            continue
        if merged and merged[-1].kind == cue.kind and merged[-1].end >= cue.start - 1:
            prev = merged[-1]
            merged[-1] = CueSpec(
                prev.kind,
                prev.start,
                max(prev.end, cue.end),
                prev.seed,
                (prev.intensity[0], cue.intensity[1]),
            )
        else:
            merged.append(cue)
    return merged


def render_score(
    cues: list[CueSpec],
    total_n: int,
    *,
    riser_ends: list[int] | None = None,
    xfade_sec: float = 0.9,
) -> np.ndarray:
    """Render the full score (float32 stereo, ``total_n`` samples) from planned cues."""
    score = np.zeros((total_n, 2), dtype=np.float32)
    plan = merge_adjacent_cues(cues)
    xfade = int(xfade_sec * SR)
    short = int(0.16 * SR)
    for idx, cue in enumerate(plan):
        nxt = plan[idx + 1] if idx + 1 < len(plan) else None
        prev = plan[idx - 1] if idx > 0 else None
        hard_out = nxt is None or nxt.kind in HARD_CUT_INTO
        tail = short if hard_out else xfade
        length = min(cue.end - cue.start + tail, total_n - cue.start)
        if length <= 0:
            continue
        audio = render_cue(cue.kind, length, seed=cue.seed, intensity=cue.intensity)
        fade_in = 0 if (prev is None or cue.kind in HARD_CUT_INTO) else xfade
        if prev is not None and prev.kind == "silence" and cue.kind not in HARD_CUT_INTO:
            fade_in = int(1.4 * SR)
        audio = _fade(audio, fade_in, tail)
        score[cue.start : cue.start + length] += audio.astype(np.float32)
    for end in riser_ends or []:
        rise_n = int(1.8 * SR)
        start = end - rise_n
        if start < 0 or end > total_n:
            continue
        score[start:end] += (riser(rise_n, seed=97 + end % 1000) * 0.5).astype(np.float32)
    return score


def duck_gain(
    voice: np.ndarray,
    total_n: int,
    *,
    depth_db: float = 11.0,
    attack_sec: float = 0.06,
    release_sec: float = 0.45,
    hop_sec: float = 0.02,
) -> np.ndarray:
    """Sidechain-style ducking gain (linear, float32) derived from the narration envelope."""
    hop = max(int(hop_sec * SR), 1)
    n_hops = int(math.ceil(total_n / hop))
    mono = np.zeros(n_hops * hop, dtype=np.float32)
    src = np.asarray(voice, dtype=np.float32).reshape(-1)[:total_n]
    mono[: src.shape[0]] = src
    frames = mono.reshape(n_hops, hop)
    rms = np.sqrt(np.mean(frames.astype(np.float64) ** 2, axis=1) + 1e-12)
    rms_db = 20.0 * np.log10(rms)
    activity = np.clip((rms_db + 46.0) / 16.0, 0.0, 1.0)
    a_att = math.exp(-hop_sec / max(attack_sec, 1e-3))
    a_rel = math.exp(-hop_sec / max(release_sec, 1e-3))
    smooth = np.zeros_like(activity)
    level = 0.0
    for i, target in enumerate(activity):
        coef = a_att if target > level else a_rel
        level = coef * level + (1.0 - coef) * float(target)
        smooth[i] = level
    gain_db = -depth_db * smooth
    centers = (np.arange(n_hops) + 0.5) * hop
    gains = 10.0 ** (np.interp(np.arange(total_n), centers, gain_db) / 20.0)
    return gains.astype(np.float32)
