"""Remote-only TrapBlock voice & pronunciation lab (GitHub Actions ubuntu-latest ONLY).

Produces objective, text-based evidence (no human listening required) to tune narration:
  1. Prints Kokoro / espeak-ng phonemes for acronym spelling candidates (e.g. '2FA', 'MFA', 'SMS')
     so we can pick spellings that yield letter names (/eɪ/) instead of the schwa article (/ə/, /ɐ/).
  2. Probes Gemini TTS availability (models.list -> *tts* models), synthesizes short documentary
     samples with prebuilt voices, and transcribes them with faster-whisper to confirm the model
     read ONLY the script (never the style instructions) and to measure words-per-minute.

Security: the Gemini API key is sent ONLY via the ``x-goog-api-key`` header to the allowlisted
host ``generativelanguage.googleapis.com`` and is redacted from every printed error.
"""

from __future__ import annotations

import argparse
import base64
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
    "Turn on two F A now.",
    "Turn on two eff ay now.",
    "Turn on two eff eh now.",
    "Turn on two eff eigh now.",
    "Turn on two-F-A now.",
    "Turn on two F. A. now.",
    "Turn on two-factor now.",
    "Use M F A today.",
    "Use em eff ay today.",
    "Use em eff eh today.",
    "Text S M S codes.",
    "Text ess em ess codes.",
    "Read an O T P code.",
    "Read an oh tee pee code.",
    "The F B I said.",
    "The eff bee eye said.",
    "Scan a Q R code.",
    "Scan a cue are code.",
    "Scan a Q-R code.",
    "Call I C three.",
    "Call eye see three.",
    "A I T M phishing.",
    "ay eye tee em phishing.",
    "Let us start.",
    "Let's start.",
    "It's a SIM swap.",
    "Use passkeys and FIDO keys.",
    "Use passkeys and fye-doh keys.",
    "Plug in a YubiKey.",
    "Plug in a you-bee-key.",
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


def list_tts_models(api_key: str) -> list[dict[str, Any]]:
    url = f"{GEMINI_API_BASE}/models"
    _assert_gemini_host(url)
    found: list[dict[str, Any]] = []
    page_token = ""
    for _ in range(10):
        params: dict[str, str] = {"pageSize": "200"}
        if page_token:
            params["pageToken"] = page_token
        resp = requests.get(url, headers={"x-goog-api-key": api_key}, params=params, timeout=30)
        if resp.status_code != 200:
            raise RuntimeError(f"models.list HTTP {resp.status_code}: {_redact(resp.text[:400], api_key)}")
        payload = resp.json()
        for model in payload.get("models", []):
            name = str(model.get("name", ""))
            methods = list(model.get("supportedGenerationMethods") or [])
            if "tts" in name.lower():
                found.append({"name": name, "methods": methods, "display": model.get("displayName")})
        page_token = str(payload.get("nextPageToken") or "")
        if not page_token:
            break
    return found


def gemini_tts(
    api_key: str,
    model: str,
    voice: str,
    text: str,
    *,
    style: str = STYLE_PROMPT,
    timeout: float = 240.0,
) -> tuple[np.ndarray, int, dict[str, Any]]:
    model_path = model if model.startswith("models/") else f"models/{model}"
    url = f"{GEMINI_API_BASE}/{model_path}:generateContent"
    _assert_gemini_host(url)
    body = {
        "contents": [{"role": "user", "parts": [{"text": f"{style}\n\n{text}"}]}],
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
    rate_match = re.search(r"rate=(\d+)", mime)
    sr = int(rate_match.group(1)) if rate_match else 24000
    pcm = np.frombuffer(base64.b64decode(inline["data"]), dtype="<i2").astype(np.float32) / 32768.0
    meta = {
        "mime": mime,
        "sample_rate": sr,
        "seconds": round(pcm.size / sr, 3),
        "latency_sec": round(elapsed, 2),
        "finish_reason": (payload.get("candidates") or [{}])[0].get("finishReason"),
        "usage": payload.get("usageMetadata"),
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


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="TrapBlock remote voice & pronunciation lab.")
    parser.add_argument("--out-dir", type=Path, default=Path("out/voice_lab"))
    parser.add_argument("--models-dir", type=Path, default=Path("models/kokoro"))
    parser.add_argument("--voices", type=str, default="Charon,Algenib,Sadaltager,Orus")
    args = parser.parse_args(argv)
    args.out_dir.mkdir(parents=True, exist_ok=True)

    report: dict[str, Any] = {"phonemes": phonemize_candidates(args.models_dir)}
    print("=== KOKORO / ESPEAK PHONEMES ===")
    for row in report["phonemes"]:
        print(f"{row['text']!r:44} -> {row.get('phonemes') or row.get('error')}")

    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    gemini: dict[str, Any] = {"available": False}
    if not api_key:
        gemini["error"] = "GEMINI_API_KEY not configured"
    else:
        try:
            models = list_tts_models(api_key)
            gemini["tts_models"] = models
            print("=== GEMINI TTS MODELS ===")
            for m in models:
                print(f"{m['name']}  methods={m['methods']}")
            usable = [m["name"] for m in models if "generateContent" in m["methods"]]
            usable.sort(key=lambda n: (0 if "flash" in n else 1, 0 if "preview" not in n else 1, n))
            gemini["chosen_model"] = usable[0] if usable else None
            samples: list[dict[str, Any]] = []
            if usable:
                for idx, voice in enumerate([v.strip() for v in args.voices.split(",") if v.strip()]):
                    text = TTS_SAMPLE_LONG if idx == 0 else TTS_SAMPLE_SHORT
                    try:
                        pcm, sr, meta = gemini_tts(api_key, usable[0], voice, text)
                        wav_path = args.out_dir / f"gemini_{voice.lower()}.wav"
                        write_wav(wav_path, pcm, sr)
                        heard = transcribe(wav_path)
                        words = len(text.split())
                        meta.update(
                            {
                                "voice": voice,
                                "wav": wav_path.name,
                                "script_words": words,
                                "wpm": round(words / max(meta["seconds"], 0.1) * 60.0, 1),
                                "whisper_heard": heard,
                                "style_leak": bool(re.search(r"narrat|documentary narrator|word for word", heard, re.I)),
                            }
                        )
                        samples.append(meta)
                        gemini["available"] = True
                        print(f"=== GEMINI {voice} === {json.dumps(meta)[:900]}")
                    except Exception as exc:
                        samples.append({"voice": voice, "error": _redact(str(exc), api_key)})
                        print(f"GEMINI {voice} FAILED: {_redact(str(exc), api_key)}")
                    time.sleep(22)  # respect conservative free-tier RPM
            gemini["samples"] = samples
        except Exception as exc:
            gemini["error"] = _redact(str(exc), api_key)
            print(f"GEMINI PROBE FAILED: {gemini['error']}")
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
