"""Phase 3 unit tests: pronunciation, silence trimming, kinetic captions, ASS safety, QA gate & 42s fixture."""

from __future__ import annotations

import json
import math
from pathlib import Path

import numpy as np

from src.audio.captions import (
    WordTiming,
    align_shot_words,
    build_kinetic_chunks,
    render_ass_text,
)
from src.audio.pronunciation import PronunciationSanitizer, int_to_words
from src.audio.tts_kokoro import (
    compress_internal_silences,
    measure_max_internal_silence_sec,
    trim_edge_silence,
)
from src.director.schema import EpisodeDirector, validate_episode_file
from src.qa.validator import check_captions_and_banned_strings, check_safe_zones

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_sample_delivery_scam_fixture_validates() -> None:
    ep = validate_episode_file(REPO_ROOT / "fixtures/sample_delivery_scam.json")
    assert isinstance(ep, EpisodeDirector)
    assert 16 <= len(ep.shots) <= 28
    assert len(ep.distinct_sets()) >= 8
    words = ep.total_word_count()
    assert 110 <= words <= 140, f"Expected 110-140 words, got {words}"
    assert 38.0 <= ep.estimated_duration_sec() <= 52.0


def test_pronunciation_sanitizer_spec_examples() -> None:
    san = PronunciationSanitizer.from_file(REPO_ROOT / "config/pronunciation.json")
    assert int_to_words(4500) == "four thousand five hundred"
    assert san.sanitize("CISA warned about a CVE.") == "CISA warned about a CVE."
    assert san.sanitize("Enable 2FA on WhatsApp SMS.") == "Enable 2FA on Whats App SMS."
    assert san.sanitize("A SIM swap hit Lapsus$ targets.") == "A sim swap hit Lapsus targets."
    assert san.sanitize("Let us rewind. Let us know below.") == "Let's rewind. Let us know below."
    assert san.sanitize("This phishing scam stole $4,500!") == (
        "This fishing scam stole four thousand five hundred dollars!"
    )
    assert san.sanitize("Pay $1.99 at usps-track-fee.xyz") == (
        "Pay one dollar and ninety-nine cents at usps dash track dash fee dot X Y Z"
    )
    assert "two point five million dollars" in san.sanitize("Hackers drained $2.5M overnight.")
    assert "minus five hundred dollars" in san.sanitize("Account dropped -$500.")
    assert san.sanitize("Stolen c_user cookie inside a webview.") == "Stolen C-user cookie inside a web view."


def test_silence_trim_and_internal_gap_compression() -> None:
    sr = 48_000
    t_tone = np.arange(int(0.4 * sr)) / sr
    tone = (0.35 * np.sin(2 * math.pi * 440.0 * t_tone)).astype(np.float32)
    sil_long = np.zeros(int(0.75 * sr), dtype=np.float32)

    raw = np.concatenate([sil_long, tone, sil_long, tone, sil_long])
    trimmed, lead_cut, trail_cut = trim_edge_silence(raw, sr, lead_pad_sec=0.03, trail_pad_sec=0.04)
    assert lead_cut >= 0.65
    assert trail_cut >= 0.65

    compressed = compress_internal_silences(trimmed, sr, max_gap_sec=0.24)
    max_gap = measure_max_internal_silence_sec(compressed, sr)
    assert max_gap <= 0.30, f"Expected internal silence <= 0.30s, got {max_gap}s"


def test_caption_alignment_non_overlap_and_safe_zone() -> None:
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    safe_zone = brand["video"]["safe_zone_9x16"]

    # Deliberately pack tight whisper timestamps across 2 shots to verify >= 0.02s gap enforcement
    w1 = align_shot_words(
        "One fake delivery text drained $4,500 fast.",
        [("One", 0.0, 0.25), ("fake", 0.25, 0.55), ("delivery", 0.55, 0.95), ("text", 0.95, 1.2)],
        shot_id=1,
        shot_start=0.0,
        shot_end=2.0,
    )
    w2 = align_shot_words(
        "Freeze! Check that link right now.",
        [("Freeze", 2.0, 2.4), ("Check", 2.4, 2.7), ("that", 2.7, 2.9)],
        shot_id=2,
        shot_start=2.0,
        shot_end=3.8,
    )
    assert len(w1) == 7
    assert len(w2) == 6

    chunks = build_kinetic_chunks(w1 + w2, safe_zone, total_duration_sec=4.0)
    assert len(chunks) >= 4
    for idx, ch in enumerate(chunks):
        assert 1 <= len(ch.words) <= 3
        assert ch.end > ch.start
        assert ch.bbox_1080["left"] >= 60
        assert ch.bbox_1080["right"] <= 920
        assert ch.bbox_1080["top"] >= 1421  # karaoke band: y = 74%..80% of 1920
        assert ch.bbox_1080["bottom"] <= 1536
        if idx < len(chunks) - 1:
            gap = round(chunks[idx + 1].start - ch.end, 4)
            assert gap >= 0.02, f"Overlap/tight gap between chunk {ch.index} and next: {gap}s"

    ass_text = render_ass_text(chunks, width=1080, height=1920)
    assert "PlayResX: 1080" in ass_text
    assert "PlayResY: 1920" in ass_text
    assert "&H000AD6FF" in ass_text  # Active word: bright yellow #FFD60A in ASS BGR
    assert "&H00FFFFFF" in ass_text  # Inactive words: white
    assert "&H00FFE500" not in ass_text  # no cyan emphasis any more
    assert "&H003300FF" not in ass_text and "&H004C2EFF" not in ass_text  # no red emphasis
    assert "Dialogue:" in ass_text

    safe_words = [WordTiming(word="Verify", start=0.1, end=0.5, shot_id=1)]
    safe_chunks = build_kinetic_chunks(safe_words, safe_zone, total_duration_sec=1.0)
    safe_ass = render_ass_text(safe_chunks, width=1080, height=1920)
    assert "&H0076E600" not in safe_ass  # brand colour discipline: never green
    assert "&H000AD6FF" in safe_ass


def test_qa_validator_catches_overlap_banned_strings_and_unsafe_bbox(tmp_path: Path) -> None:
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    bad_cap = tmp_path / "bad_captions.json"
    bad_cap.write_text(
        json.dumps(
            {
                "chunks": [
                    {
                        "index": 1,
                        "shot_id": 1,
                        "text": "Visit https://evil.test",
                        "start": 0.0,
                        "end": 1.0,
                        "bbox_1080": {"left": 10, "right": 1050, "top": 100, "bottom": 1800},
                    },
                    {
                        "index": 2,
                        "shot_id": 1,
                        "text": "News247 alert",
                        "start": 0.99,
                        "end": 1.8,
                        "bbox_1080": {"left": 200, "right": 600, "top": 1300, "bottom": 1400},
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    ep_data = {"title": "Clean Title Here", "description": "Valid warning. Sources: FTC"}
    res_cap = check_captions_and_banned_strings(ep_data, bad_cap, None)
    assert not res_cap.passed
    assert any("https://" in item for item in res_cap.metrics["issues"])
    assert any("overlap" in item.lower() for item in res_cap.metrics["issues"])

    res_safe = check_safe_zones(brand, bad_cap, None)
    assert not res_safe.passed
    assert len(res_safe.metrics["issues"]) >= 3


def test_ass_escapes_curly_braces_in_tokens() -> None:
    wt = [WordTiming(word="{alert}", start=0.1, end=0.6, shot_id=1)]
    chunks = build_kinetic_chunks(wt, {"top": 220, "bottom": 420, "left": 60, "right": 160}, total_duration_sec=1.0)
    ass = render_ass_text(chunks, width=360, height=640)
    assert r"\{ALERT\}" in ass


def test_qa_validator_catches_semantic_ui_and_continuity_regressions(tmp_path: Path) -> None:
    from src.qa.validator import check_director_schema

    sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    # Introduce the exact 4 regression classes found in Phase 4 live critique
    sample["shots"][1]["camera_move"] = "phone_close_up"
    sample["shots"][1]["screen_ui"] = None
    sample["shots"][3]["actors"][0]["accessory"] = "none"
    sample["shots"][9]["screen_ui"] = {
        "type": "otp_alert",
        "header": "APP STORE REMOVAL",
        "body": "Apple pulled all nineteen fake apps.",
        "highlight_red_text": "REMOVAL",
    }
    sample["shots"][12]["screen_ui"] = {
        "type": "crypto_drain",
        "header": "COOKIE HIJACK",
        "body": "Stole c_user session token.",
        "amount_start": 1.0,
        "amount_end": 0.0,
    }
    sample["shots"][13]["screen_ui"] = {
        "type": "phishing_url",
        "header": "OFFICIAL WEBSITE",
        "body": "facebook.com/business/tools",
    }
    sample["shots"][13]["hud_label"] = "OFFICIAL DOMAIN ONLY"

    bad_ep = tmp_path / "bad_semantic.json"
    bad_ep.write_text(json.dumps(sample), encoding="utf-8")
    res, _ = check_director_schema(bad_ep)
    assert not res.passed
    joined = " | ".join(res.metrics["issues"])
    assert "phone_close_up" in joined
    assert "otp_alert" in joined
    assert "crypto_drain" in joined
    assert "safe_verified_site" in joined
    assert "drops accessory" in joined

    # Confirm the baseline sample_delivery_scam.json fixture still passes cleanly
    good_res, _ = check_director_schema(REPO_ROOT / "fixtures/sample_delivery_scam.json")
    assert good_res.passed, f"Expected fixture to pass: {good_res.detail}"
