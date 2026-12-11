"""Phase 1 verification suite: brand config, pronunciation dict, Director schema, fonts, SFX bank."""

from __future__ import annotations

import json
import re
from pathlib import Path

import jsonschema
import pytest
from pydantic import ValidationError

from scripts.vendor_fonts import VENDORED_ASSETS, verify_vendored
from src.audio.generate_sfx_bank import (
    BGM_GENERATORS,
    SFX_GENERATORS,
    generate_bank,
    verify_bank,
)
from src.director.schema import (
    ActorAnim,
    ActorRole,
    CameraMove,
    EpisodeDirector,
    FaceExpression,
    MusicMood,
    PropId,
    ScreenUIType,
    SetId,
    SfxId,
    SmokeStoryboard,
    build_json_schema,
    check_json_schema,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def _make_valid_shots(count: int = 16) -> list[dict[str, object]]:
    set_cycle = [
        "front_door_delivery",
        "giant_phone_ui",
        "hacker_den",
        "bank_vault",
        "living_room_night",
        "split_screen_call",
    ]
    shots: list[dict[str, object]] = []
    for idx in range(1, count + 1):
        shot: dict[str, object] = {
            "shot_id": idx,
            "beat": "hook" if idx == 1 else ("loop_ending" if idx == count else "escalation"),
            "narration_text": f"Beat line number {idx} explains the real consumer scam mechanic clearly.",
            "duration_sec": 2.4,
            "set_id": set_cycle[(idx - 1) % len(set_cycle)],
            "camera_move": "phone_close_up" if idx == 2 else "whip_pan",
            "actors": [
                {
                    "role": "victim",
                    "slot": "left",
                    "face": "shocked" if idx % 2 else "calm",
                    "anim": "staring_at_phone",
                },
                {
                    "role": "scammer",
                    "slot": "right",
                    "face": "evil_grin",
                    "anim": "typing",
                },
            ],
            "props": ["glowing_cable"] if idx % 3 == 0 else [],
            "sfx": "record_scratch" if idx == count - 2 else "pop_msg",
            "music_mood": "freeze_cut" if idx == count - 2 else "tense_pulse",
        }
        if idx == 2:
            shot["screen_ui"] = {
                "type": "phishing_url",
                "header": "DELIVERY ALERT",
                "body": "Pay $1.99 redelivery fee at usps-track-fee.xyz",
                "highlight_red_text": "usps-track-fee.xyz",
                "amount_start": 4500.0,
                "amount_end": 0.0,
            }
        shots.append(shot)
    return shots


def _make_valid_episode(**overrides: object) -> dict[str, object]:
    payload: dict[str, object] = {
        "schema_version": "1.0.0",
        "episode_id": "2026_12_fake_delivery_text",
        "source_url": "https://consumer.ftc.gov/consumer-alerts/2026/01/example-delivery-text",
        "source_name": "FTC Consumer Alerts",
        "published_date": "2026-12-01",
        "verified_facts": [
            "Scammers send unsolicited texts claiming a package cannot be delivered due to an incomplete address.",
            "The link points to a lookalike domain asking for a small redelivery fee and full card details.",
            "Carriers like USPS do not charge via unsolicited text links to confirm a street address.",
        ],
        "title": "One Fake Delivery Text Drained $4,500 In 90 Seconds",
        "description": (
            "A dramatized real-world warning showing how lookalike delivery texts steal bank logins "
            "and the one domain check that stops them cold. "
            "Sources: FTC Consumer Alerts, BleepingComputer"
        ),
        "pinned_comment": "Have you gotten a fake delivery text this week?",
        "tags": ["scam alert", "phishing", "cybersecurity", "consumer warning"],
        "entity_tags": ["delivery_sms", "phishing_domain", "ftc"],
        "threat_level": 8,
        "hook_visual_match_check": "Shot 1 shows the victim on a front porch next to a parcel holding a buzzing phone.",
        "loop_bridge_note": "Final line flows seamlessly back into 'One missed-delivery text...'",
        "shots": _make_valid_shots(16),
    }
    payload.update(overrides)
    return payload


def test_brand_config_identity_and_safe_zones() -> None:
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    channel = brand["channel"]
    assert channel["name"] == "TrapBlock"
    assert not re.search(r"\d", channel["name"]), "Channel name must not contain numbers."
    assert "246" not in channel["tagline"]
    assert "247" not in channel["tagline"]
    assert "246" not in channel["handle"]
    assert "247" not in channel["handle"]

    safe = brand["video"]["safe_zone_9x16"]
    assert safe["top"] >= 220
    assert safe["bottom"] >= 384  # captions are locked to the 74%-80% band (1421..1536 px)
    assert safe["left"] >= 60
    assert safe["right"] >= 160
    assert safe["top"] < safe["caption_y_min"] < safe["caption_y_max"] <= (1920 - safe["bottom"])

    assert brand["llm"]["scoring_model"] == "gemini-3.5-flash-lite"
    assert brand["llm"]["director_model"] == "gemini-3.8-flash"

    banned = brand["compliance"]["banned_strings"]
    for required_ban in ("http://", "https://", "?at_medium", "News246", "News247", "#Shorts"):
        assert required_ban in banned


def test_pronunciation_dictionary_has_required_terms() -> None:
    data = json.loads((REPO_ROOT / "config/pronunciation.json").read_text(encoding="utf-8"))
    cs = data["case_sensitive_replacements"]
    ci = data["case_insensitive_replacements"]
    for raw_ok in ("CISA", "CVE", "2FA", "MFA", "SMS", "OTP", "FBI", "ATM", "AI", "IT", "QR"):
        assert raw_ok not in cs, f"{raw_ok} must stay raw (espeak spells it with natural stress)"
    for value in cs.values():
        assert not re.search(r"(?<![A-Za-z])A(?![A-Za-z'])", value), f"Lone 'A' is read as 'uh': {value!r}"
    assert cs["SIM"] == "sim"
    assert cs["PIN"] == "pin"
    assert ci["phishing"] == "fishing"
    assert ci["whatsapp"] == "Whats App"
    assert data["expand_currencies"] is True
    assert "$" in data["currency_symbols"]


def test_legacy_archive_and_disabled_workflows() -> None:
    legacy_wf_dir = REPO_ROOT / "legacy_news247/.github/workflows"
    assert legacy_wf_dir.is_dir()
    archived = list(legacy_wf_dir.glob("*.yml"))
    assert len(archived) >= 10, "Expected archived legacy workflow YAML files in legacy_news247/."

    active_wf_dir = REPO_ROOT / ".github/workflows"
    active_names = {p.name for p in active_wf_dir.glob("*.yml")}
    assert "0_ci_verify.yml" in active_names
    assert "daily.yml" not in active_names
    assert "discover_stories.yml" not in active_names


def test_enum_counts_match_spec() -> None:
    assert len(SetId) == 17
    assert len(CameraMove) == 7
    assert len(ActorRole) == 5
    assert len(FaceExpression) == 10  # 6 classic + 4 host presenter states
    assert len(ActorAnim) == 11  # 10 classic + host 'presenting'
    assert len(ScreenUIType) == 11
    assert len(PropId) == 8
    assert len(SfxId) == 10  # none + 9 active SFX
    assert len(MusicMood) == 4


def test_director_schema_valid_and_in_sync() -> None:
    schema = build_json_schema()
    jsonschema.Draft202012Validator.check_schema(schema)
    schema_path = REPO_ROOT / "src/director/director_schema.json"
    assert check_json_schema(schema_path), "src/director/director_schema.json is missing or stale."

    episode = EpisodeDirector.model_validate(_make_valid_episode())
    assert len(episode.shots) == 16
    assert len(episode.distinct_sets()) == 6
    assert episode.estimated_duration_sec() == pytest.approx(38.4)
    assert episode.total_word_count() > 50


@pytest.mark.parametrize(
    ("overrides", "match"),
    [
        ({"episode_id": "../escape"}, "episode_id"),
        ({"episode_id": "Has Spaces"}, "episode_id"),
        ({"title": "A" * 59}, "58"),
        ({"title": "Scam Alert #Shorts"}, "#Shorts"),
        ({"title": "Breaking Scam Story (+4)"}, r"\(\+4\)"),
        ({"title": "News246 Special Report"}, "news246"),
        ({"title": "News247 Special Report"}, "news247"),
        ({"description": "Watch https://example.com now. Sources: FTC"}, "https://"),
        ({"description": "Clean summary with no source credit line at all."}, "Sources:"),
        ({"description": "Tracked ?at_medium=RSS link. Sources: FTC"}, r"\?at_medium"),
        ({"description": "Contains TODO item. Sources: FTC"}, "TODO"),
        ({"verified_facts": ["Only one valid verified fact here."]}, "verified_facts"),
        ({"shots": _make_valid_shots(15)}, "shots"),
        ({"shots": _make_valid_shots(29)}, "shots"),
        ({"unexpected_llm_field": True}, "Extra inputs are not permitted"),
    ],
)
def test_director_schema_rejects_invalid_payloads(overrides: dict[str, object], match: str) -> None:
    payload = _make_valid_episode(**overrides)
    with pytest.raises(ValidationError, match=match):
        EpisodeDirector.model_validate(payload)


def test_director_rejects_too_few_distinct_sets() -> None:
    shots = _make_valid_shots(16)
    for idx, shot in enumerate(shots):
        shot["set_id"] = ("living_room_night", "hacker_den", "bank_vault")[idx % 3]
    with pytest.raises(ValidationError, match="at least 4 distinct"):
        EpisodeDirector.model_validate(_make_valid_episode(shots=shots))


def test_director_rejects_duplicate_actor_slots() -> None:
    shots = _make_valid_shots(16)
    shots[0]["actors"] = [
        {"role": "victim", "slot": "center", "face": "calm", "anim": "idle"},
        {"role": "scammer", "slot": "center", "face": "smug", "anim": "typing"},
    ]
    with pytest.raises(ValidationError, match="Duplicate actor slot"):
        EpisodeDirector.model_validate(_make_valid_episode(shots=shots))


def test_director_rejects_meta_jargon_and_accepts_semantic_screen_ui() -> None:
    shots = _make_valid_shots(16)
    shots[1]["screen_ui"] = {
        "type": "app_store_listing",
        "header": "Ads Manager Pro",
        "body": "Sponsored search ad mimicking official business tool.",
        "highlight_red_text": "SPONSORED",
        "badge_text": "FAKE DEVELOPER",
    }
    shots[2]["screen_ui"] = {
        "type": "safe_verified_site",
        "header": "OFFICIAL WEBSITE",
        "body": "facebook.com/business/tools",
        "badge_text": "VERIFIED DOMAIN",
    }
    ep = EpisodeDirector.model_validate(_make_valid_episode(shots=shots))
    assert ep.shots[1].screen_ui is not None
    assert ep.shots[1].screen_ui.badge_text == "FAKE DEVELOPER"

    bad_shots = _make_valid_shots(16)
    bad_shots[-1]["screen_ui"] = {
        "type": "alert_report",
        "header": "APP REVIEW LOOP",
        "body": "Fake app detected",
        "highlight_red_text": "LOOP WARNING",
    }
    with pytest.raises(ValidationError, match="meta jargon"):
        EpisodeDirector.model_validate(_make_valid_episode(shots=bad_shots))


def test_smoke_storyboard_allows_three_shots() -> None:
    payload = _make_valid_episode(shots=_make_valid_shots(3))
    smoke = SmokeStoryboard.model_validate(payload)
    assert len(smoke.shots) == 3


def test_vendored_fonts_verified() -> None:
    fonts_dir = REPO_ROOT / "assets/fonts"
    errors = verify_vendored(fonts_dir)
    assert errors == [], f"Vendored font verification failed: {errors}"
    assert len(VENDORED_ASSETS) == 7


def test_sfx_bank_generation_verification_and_determinism(tmp_path: Path) -> None:
    dir_a = tmp_path / "run_a"
    dir_b = tmp_path / "run_b"
    manifest_a = generate_bank(dir_a)
    manifest_b = generate_bank(dir_b)

    assert len(SFX_GENERATORS) == 9
    assert len(BGM_GENERATORS) == 4
    assert verify_bank(dir_a) == []
    assert manifest_a == manifest_b, "Procedural audio bank synthesis must be byte-deterministic."


def test_data_ledgers_initialized() -> None:
    pub = json.loads((REPO_ROOT / "data/published_history.json").read_text(encoding="utf-8"))
    comp = json.loads((REPO_ROOT / "data/compilations_history.json").read_text(encoding="utf-8"))
    assert isinstance(pub.get("episodes"), list)
    assert all(isinstance(ep, dict) and ep.get("episode_id") and ep.get("title") for ep in pub["episodes"])
    assert isinstance(comp.get("compilations"), list)
    assert all(isinstance(item, dict) for item in comp["compilations"])
