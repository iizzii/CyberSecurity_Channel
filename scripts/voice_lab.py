"""Remote-only TrapBlock voice & pronunciation lab (GitHub Actions ubuntu-latest ONLY).

Produces objective, text-based evidence (no human listening required) to tune narration:
  1. Prints Kokoro / espeak-ng phonemes for acronym spellings so we keep spellings that yield
     letter names with natural acronym stress (e.g. ``2FA`` -> /tuː ˌɛfˈeɪ/) instead of the
     schwa-article bug (``two F A`` -> /tuː ɛf ɐ/, heard as "two eff-uh").
  2. Synthesizes short documentary samples with Gemini TTS across prompt formats and voices,
     then transcribes them with faster-whisper to detect style-instruction leaks (the model
     reading the director's notes aloud) and to measure words-per-minute.

Security: the Gemini API key is sent ONLY via the ``x-goog-api-key`` header to the allowlisted
host ``generativelanguage.googleapis.com`` and is redacted from every printed error.
"""

from __future__ import annotations

import argparse
import base64
import io
import json
import os
import re
import sys
import time
import wave
from pathlib import Path
from typing import Any
from urllib.parse import urlparse

import numpy as np
import requests

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"
ALLOWED_HOST = "generativelanguage.googleapis.com"

PHONEME_CANDIDATES: list[str] = [
    "Turn on 2FA now.",
    "Use MFA today.",
    "Text SMS codes.",
    "Read an OTP code.",
    "The FBI said.",
    "Call IC3 today.",
    "Scan a QR code.",
    "A new CVE dropped.",
    "Check the URL first.",
    "Use a VPN.",
    "An API key leaked.",
    "The AI voice called.",
    "The A.I. voice called.",
    "The eh eye voice called.",
    "Fake IT support called.",
    "Fake I.T. support called.",
    "Fake eye tee support called.",
    "Show your ID now.",
    "Show your I.D. now.",
    "Your IP address.",
    "Enter your PIN.",
    "A SIM swap.",
    "A sim swap.",
    "AiTM phishing kits.",
    "Adversary-in-the-middle phishing.",
    "The FTC warned.",
    "The SEC account.",
    "The FCC rules.",
    "The NCA said.",
    "CISA warned.",
    "See-suh warned.",
    "HSBC customers.",
    "AT&T store.",
    "A TOTP code.",
    "FIDO2 keys.",
    "An eSIM.",
    "A YubiKey.",
    "WebAuthn login.",
    "Lapsus$ hackers.",
    "Monzo and Lloyds.",
    "An ATM card.",
    "Your SSN.",
    "An OTP bot.",
    "Uber IT.",
    "The iOS app.",
    "Passkeys beat SMS.",
]

TTS_SAMPLE_SHORT = (
    "You did everything right. You turned on two-factor authentication. "
    "And yet, criminals found five ways around it."
)
TTS_SAMPLE_LONG = (
    "September 2022. Uber, a company with a huge security team, got breached. "
    "According to Uber, the attacker likely bought a contractor's password. "
    "Then they tried to log in. Again. And again. And again. "
    "Every attempt sent an approval request to the contractor's phone. "
    "Then a message arrived on WhatsApp, from someone claiming to be IT support. "
    "Accept the prompt, they said, and the alerts will stop. "
    "Exhausted, the contractor tapped approve. That one tap let the attacker in. "
    "Here's the golden rule: if you get a prompt you didn't trigger, someone already has your password. "
    "Deny it, and change that password right away."
)
STYLE_PROMPT = (
    "Narrate the following script as a gripping YouTube cybersecurity documentary narrator: "
    "confident, warm and conversational, with natural varied pacing, subtle tension in dramatic "
    "moments and calm reassurance when giving advice. Read the script exactly, word for word."
)


def build_prompt(fmt: str, text: str) -> str:
    """Return a Gemini TTS prompt in one of the candidate instruction formats."""
    if fmt == "colon":
        return f"{STYLE_PROMPT}\n\n{text}"
    if fmt == "say":
        return (
            "Say in a confident, warm, conversational documentary narrator voice with natural "
            f"pacing and subtle tension: {text}"
        )
    if fmt == "transcript":
        return (
            "### DIRECTOR'S NOTES\n"
            "Voice: a seasoned true-crime documentary narrator for a cybersecurity YouTube channel.\n"
            "Style: confident, warm and conversational; natural varied pacing; tension in dramatic "
            "moments; calm reassurance for advice. Speak ONLY the transcript below.\n\n"
            f"#### TRANSCRIPT\n{text}"
        )
    raise ValueError(f"Unknown prompt format {fmt!r}")


def _redact(text: str, *secrets: str) -> str:
    out = str(text)
    for secret in secrets:
        if secret and len(secret) >= 6:
            out = out.replace(secret, "***REDACTED***")
    return out


def _assert_gemini_host(url: str) -> None:
    parsed = urlparse(url)
    if parsed.scheme != "https" or (parsed.hostname or "").lower() != ALLOWED_HOST:
        raise ValueError(f"Refusing non-allowlisted Gemini API host: {parsed.hostname!r}")


def phonemize_candidates(models_dir: Path) -> list[dict[str, str]]:
    """Return espeak phoneme strings for each candidate using kokoro-onnx's own tokenizer."""
    rows: list[dict[str, str]] = []
    phonemize = None
    errors: list[str] = []
    try:
        from kokoro_onnx import Kokoro

        from src.audio.tts_kokoro import ensure_kokoro_models

        model_path, voices_path = ensure_kokoro_models(models_dir)
        kokoro = Kokoro(str(model_path), str(voices_path))
        tok = getattr(kokoro, "tokenizer", None)
        if tok is not None and hasattr(tok, "phonemize"):
            phonemize = lambda txt: tok.phonemize(txt, "en-us")  # noqa: E731
    except Exception as exc:  # pragma: no cover - remote diagnostics only
        errors.append(f"kokoro tokenizer unavailable: {exc}")

    if phonemize is None:
        try:
            from kokoro_onnx.tokenizer import Tokenizer

            tok2 = Tokenizer()
            phonemize = lambda txt: tok2.phonemize(txt, "en-us")  # noqa: E731
        except Exception as exc:  # pragma: no cover
            errors.append(f"kokoro_onnx.tokenizer.Tokenizer unavailable: {exc}")

    for cand in PHONEME_CANDIDATES:
        if phonemize is None:
            rows.append({"text": cand, "phonemes": "", "error": "; ".join(errors)})
            continue
        try:
            rows.append({"text": cand, "phonemes": str(phonemize(cand))})
        except Exception as exc:  # pragma: no cover
            rows.append({"text": cand, "phonemes": "", "error": str(exc)})
    return rows


def decode_inline_audio(data_b64: str, mime: str) -> tuple[np.ndarray, int]:
    """Decode Gemini inline audio (``audio/wav`` RIFF or raw ``audio/L16`` PCM) to float32 mono."""
    raw = base64.b64decode(data_b64)
    if raw[:4] == b"RIFF" or "wav" in mime.lower():
        with wave.open(io.BytesIO(raw), "rb") as wf:
            sr = wf.getframerate()
            ch = wf.getnchannels()
            frames = wf.readframes(wf.getnframes())
        pcm = np.frombuffer(frames, dtype="<i2").astype(np.float32) / 32768.0
        if ch == 2:
            pcm = pcm.reshape(-1, 2).mean(axis=1)
        return pcm, sr
    rate_match = re.search(r"rate=(\d+)", mime)
    sr = int(rate_match.group(1)) if rate_match else 24000
    return np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0, sr


def gemini_tts(
    api_key: str,
    model: str,
    voice: str,
    prompt: str,
    *,
    timeout: float = 240.0,
) -> tuple[np.ndarray, int, dict[str, Any]]:
    model_path = model if model.startswith("models/") else f"models/{model}"
    url = f"{GEMINI_API_BASE}/{model_path}:generateContent"
    _assert_gemini_host(url)
    body = {
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "responseModalities": ["AUDIO"],
            "speechConfig": {"voiceConfig": {"prebuiltVoiceConfig": {"voiceName": voice}}},
        },
    }
    t0 = time.time()
    resp = requests.post(
        url,
        headers={"x-goog-api-key": api_key, "Content-Type": "application/json"},
        json=body,
        timeout=timeout,
    )
    elapsed = time.time() - t0
    if resp.status_code != 200:
        raise RuntimeError(f"generateContent HTTP {resp.status_code}: {_redact(resp.text[:600], api_key)}")
    payload = resp.json()
    parts = (((payload.get("candidates") or [{}])[0].get("content") or {}).get("parts")) or []
    inline = next((p.get("inlineData") for p in parts if isinstance(p, dict) and p.get("inlineData")), None)
    if not inline:
        raise RuntimeError(f"No inline audio in response: {json.dumps(payload)[:400]}")
    mime = str(inline.get("mimeType", ""))
    pcm, sr = decode_inline_audio(str(inline["data"]), mime)
    meta = {
        "mime": mime,
        "sample_rate": sr,
        "seconds": round(pcm.size / sr, 3),
        "latency_sec": round(elapsed, 2),
        "finish_reason": (payload.get("candidates") or [{}])[0].get("finishReason"),
    }
    return pcm, sr, meta


def write_wav(path: Path, mono: np.ndarray, sr: int) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    pcm = np.round(np.clip(mono, -0.98, 0.98) * 32767.0).astype("<i2")
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(pcm.tobytes())


def transcribe(path: Path) -> str:
    from faster_whisper import WhisperModel

    model = WhisperModel("base.en", device="cpu", compute_type="int8")
    segments, _ = model.transcribe(str(path), language="en", beam_size=1, vad_filter=False)
    return " ".join(seg.text.strip() for seg in segments).strip()


def _norm_words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower())


def leading_extra_words(heard: str, script: str) -> int:
    """Count whisper words spoken BEFORE the script's first 3 words appear (style-leak detector)."""
    heard_w = _norm_words(heard)
    anchor = _norm_words(script)[:3]
    for i in range(max(len(heard_w) - 2, 0)):
        if heard_w[i : i + 3] == anchor:
            return i
    return len(heard_w)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TrapBlock remote voice & pronunciation lab.")
    parser.add_argument("--out-dir", type=Path, default=Path("out/voice_lab"))
    parser.add_argument("--models-dir", type=Path, default=Path("models/kokoro"))
    parser.add_argument("--voices", type=str, default="Charon,Sadaltager")
    parser.add_argument("--formats", type=str, default="colon,say,transcript")
    parser.add_argument("--gemini-model", type=str, default="models/gemini-3.8-flash-tts")
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {"phonemes": phonemize_candidates(args.models_dir)}
    print("=== KOKORO / ESPEAK PHONEMES ===")
    for row in report["phonemes"]:
        print(f"{row['text']!r:44} -> {row.get('phonemes') or row.get('error')}")

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    gemini: dict[str, Any] = {"available": False, "model": args.gemini_model}
    if not api_key:
        gemini["error"] = "GEMINI_API_KEY not configured"
    else:
        samples: list[dict[str, Any]] = []
        voices = [v.strip() for v in args.voices.split(",") if v.strip()]
        formats = [f.strip() for f in args.formats.split(",") if f.strip()]
        for voice in voices:
            for fmt in formats:
                text = TTS_SAMPLE_LONG if (voice == voices[0] and fmt == "transcript") else TTS_SAMPLE_SHORT
                try:
                    pcm, sr, meta = gemini_tts(api_key, args.gemini_model, voice, build_prompt(fmt, text))
                    wav_path = args.out_dir / f"gemini_{voice.lower()}_{fmt}.wav"
                    write_wav(wav_path, pcm, sr)
                    heard = transcribe(wav_path)
                    words = len(text.split())
                    extra = leading_extra_words(heard, text)
                    meta.update(
                        {
                            "voice": voice,
                            "format": fmt,
                            "wav": wav_path.name,
                            "script_words": words,
                            "wpm": round(words / max(meta["seconds"], 0.1) * 60.0, 1),
                            "leading_extra_words": extra,
                            "style_leak": extra >= 3,
                            "whisper_heard": heard,
                        }
                    )
                    samples.append(meta)
                    gemini["available"] = True
                    print(f"=== GEMINI {voice}/{fmt} === {json.dumps(meta)[:700]}")
                except Exception as exc:
                    samples.append({"voice": voice, "format": fmt, "error": _redact(str(exc), api_key)})
                    print(f"GEMINI {voice}/{fmt} FAILED: {_redact(str(exc), api_key)}")
                time.sleep(12)
        gemini["samples"] = samples
    report["gemini"] = gemini

    (args.out_dir / "voice_lab_report.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"OK: Voice lab report -> {args.out_dir / 'voice_lab_report.json'}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
