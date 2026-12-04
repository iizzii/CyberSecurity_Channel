# Procedural CC0 Audio Bank (`assets/audio/`)

All sound effects (`*.wav`) and seamless loopable underscore beds (`bgm_*.wav`) are **100% procedurally synthesized** via deterministic NumPy DSP (`src/audio/generate_sfx_bank.py`) under **CC0-1.0** (zero third-party samples, 100% Content-ID free).

Binary `.wav` outputs are intentionally gitignored and generated/cached remotely on GitHub Actions (`ubuntu-latest`) in `< 1s` using:

```bash
python -m src.audio.generate_sfx_bank --output-dir assets/audio --verify
```

## Bank Contents (48 kHz, 16-bit PCM Stereo)

### Shot SFX (`SfxId`)
- `phone_buzz.wav` — Dual-pulse smartphone haptic buzz
- `pop_msg.wav` — Ascending notification bubble pop + chime
- `typing_fast.wav` — Rapid mechanical keyboard typing burst
- `cash_drain.wav` — Descending digital counter ticks + sweep
- `glitch_zap.wav` — Cyber electric arc / bit-crushed zap
- `record_scratch.wav` — Vinyl rewind pullback chirp + crackle
- `alarm_ping.wav` — Urgent dual security alert sonar ping
- `bass_drop.wav` — Cinematic sub-bass impact sweep
- `whoosh.wav` — Stereo whip-pan transition whoosh

### Seamless Loopable Underscore Beds (`MusicMood`, 8.0s @ 120 BPM)
- `bgm_tense_pulse.wav` — Minimal muted dark synth ostinato
- `bgm_escalation_drive.wav` — Driving arpeggiated tension underscore
- `bgm_freeze_cut.wav` — Subtle low room-tone tension hold
- `bgm_defense_resolve.wav` — Clean resolving chord pulse
