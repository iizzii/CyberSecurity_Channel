"""Phase 9: TRAPBLOCK unified visual style.

Locked HOST_WHITE_INVESTIGATOR narrator, four black & red ATTACKER_POOL archetypes, the reusable 2D
smartphone UI component (PIP + takeover) with red-flag callouts, brand HUD / karaoke captions and the
automated pre-render QA gates. Everything is bound to config/style_guide.json and the two reference
images in assets/style_guides/.
"""

from __future__ import annotations

import copy
import json
import re
from pathlib import Path

import pytest
from pydantic import ValidationError

import src.director.generate_director as gd
from src.audio.captions import WordTiming, build_kinetic_chunks, render_ass_text
from src.audio.tts_kokoro import OUTRO_TAIL_BUFFER_SEC
from src.director.longform_schema import validate_longform_file
from src.director.schema import (
    ActorAnim,
    EpisodeDirector,
    FaceExpression,
    PhoneUI,
    ScammerPersona,
    SmokeStoryboard,
    check_json_schema,
)
from src.director.style import (
    ATTACKER_POOL_IDS,
    HOST_ID,
    apply_brand_style,
    chapter_selection_storyboard,
    final_clause_issue,
    is_green_hue,
    load_style_guide,
    longform_style_report,
    phone_script_mismatches,
    phone_ui_box,
    registry_issues,
    repair_final_narration,
    select_attacker_archetype,
    style_qa_report,
)
from src.longform.narration import CHAPTER_TAIL_BUFFER_SEC
from src.qa.validator import check_brand_style

REPO_ROOT = Path(__file__).resolve().parents[1]
STAGE_DIR = REPO_ROOT / "renderer/three_stage"
SAMPLE = REPO_ROOT / "fixtures/sample_delivery_scam.json"
STYLE_SHORT = REPO_ROOT / "fixtures/style_verification_short.json"
DEC10_DOC = REPO_ROOT / "longform_drafts/2026_12_10_5_fake_text_scams_that_steal_your_credit_card_in.json"


def _js(name: str) -> str:
    return (STAGE_DIR / name).read_text(encoding="utf-8")


def _styled_short() -> dict:
    styled, _notes = apply_brand_style(json.loads(STYLE_SHORT.read_text(encoding="utf-8")))
    return SmokeStoryboard.model_validate(styled).model_dump(mode="json")


# ---------------------------------------------------------------------------
# 1. Style guide registry + reference assets
# ---------------------------------------------------------------------------


def test_style_guide_binds_reference_assets_and_registry() -> None:
    style = load_style_guide()
    for key in ("narrator", "attackers"):
        ref = REPO_ROOT / style["references"][key]
        assert ref.is_file(), f"Missing style reference image: {ref}"
        data = ref.read_bytes()
        assert data[:2] == b"\xff\xd8" and len(data) > 50_000
    assert registry_issues(style) == []
    assert style["host"]["id"] == HOST_ID and style["host"]["immutable"] is True
    assert tuple(style["attacker_pool"]) == ATTACKER_POOL_IDS
    assert style["palette"]["studio_charcoal"] == "#0B0E14"
    assert style["palette"]["electric_cyan"] == "#00E5FF"
    assert style["palette"]["crimson_red"] == "#FF0033"
    assert style["host"]["suit"] == "#F5F7FA" and style["host"]["tie"] == "#D90429"
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    assert brand["style_guide"]["config"] == "config/style_guide.json"
    assert brand["style_guide"]["host"] == HOST_ID
    assert brand["style_guide"]["attacker_pool"] == list(ATTACKER_POOL_IDS)
    for key in ("reference_narrator", "reference_attackers"):
        assert (REPO_ROOT / brand["style_guide"][key]).is_file()


def test_renderer_cast_registry_mirrors_style_guide() -> None:
    style = load_style_guide()
    cast_js = _js("cast.js")
    host = style["host"]
    host_block = cast_js[
        cast_js.index("export const HOST_WHITE_INVESTIGATOR") : cast_js.index("export const HOST_CHARACTER")
    ]
    assert f'id: "{HOST_ID}"' in host_block
    for field in ("skin", "hair", "suit", "trousers", "shirt", "tie", "tie_bar", "pocket_square", "shoes", "glasses_frame"):
        assert host[field] in host_block, f"cast.js host is missing {field}={host[field]}"
    assert f'hair: "{host["hair_style"]}"' in host_block
    for extra in host["extras"]:
        assert f'"{extra}"' in host_block
    assert "export const HOST_CHARACTER = HOST_WHITE_INVESTIGATOR;" in cast_js

    keys = list(style["attacker_pool"])
    for idx, key in enumerate(keys):
        start = cast_js.index(f"  {key}: Object.freeze({{")
        end = (
            cast_js.index(f"  {keys[idx + 1]}: Object.freeze({{")
            if idx + 1 < len(keys)
            else cast_js.index("export const ATTACKER_POOL_IDS")
        )
        block = cast_js[start:end]
        spec = style["attacker_pool"][key]
        assert f'id: "{spec["id"]}"' in block and f'statusPill: "{spec["status_pill"]}"' in block
        for field in ("skin", "hair", "torso", "legs", "shoes", "accent"):
            assert spec[field] in block, f"cast.js {key} is missing {field}={spec[field]}"
        for extra in spec["extras"]:
            assert f'"{extra}"' in block
        assert f'signature: "{spec["signature"]}"' in block
        assert f"keywords: {json.dumps(spec['keywords'])}" in block
        outfit_hexes = [h for h in re.findall(r"#[0-9A-Fa-f]{6}", block) if h.upper() != spec["skin"].upper()]
        assert outfit_hexes and not any(is_green_hue(h) for h in outfit_hexes)
        assert {h.upper() for h in outfit_hexes} <= {"#111318", "#0C0D11", "#15161B", "#FF0033"}
    for legacy, target in style["attacker_selection"]["legacy_persona_map"].items():
        assert f'{legacy}: "{target}"' in cast_js
    assert json.dumps(style["attacker_selection"]["tiebreak_order"]) in cast_js
    assert "Math.random()" not in cast_js
    # Brand lighting grades only: no green / magenta episode tints.
    assert "emerald_hack" not in cast_js and "neon_noir" not in cast_js
    # Attackers and the host ignore Director accessories.
    assert 'if (role === "scammer") return "none";' in cast_js


def test_schema_exposes_style_enums_and_phone_ui() -> None:
    assert {"alert", "explaining", "warning", "confident"} <= {f.value for f in FaceExpression}
    assert ActorAnim.PRESENTING.value == "presenting"
    assert set(ATTACKER_POOL_IDS) <= {p.value for p in ScammerPersona}
    assert check_json_schema(REPO_ROOT / "src/director/director_schema.json")
    schema = json.loads((REPO_ROOT / "src/director/director_schema.json").read_text(encoding="utf-8"))
    assert {"PhoneUI", "PhoneUIMode", "PhoneUITemplate"} <= set(schema["$defs"])
    assert "phone_ui" in schema["$defs"]["Shot"]["properties"]


# ---------------------------------------------------------------------------
# 2. Attacker archetype auto-selection
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("storyboard", "expected"),
    [
        ({"scammer_persona": "syndicate_boss", "title": "USPS toll text blast"}, "syndicate_boss"),
        (
            {"title": "Fake E-ZPass toll texts hit drivers", "shots": [{"narration_text": "A smishing blast lands."}]},
            "sim_box_operator",
        ),
        ({"title": "How hackers bypass 2FA with an OTP proxy"}, "otp_interceptor"),
        ({"title": "Mobile wallet hijack ring drains Apple Pay"}, "syndicate_boss"),
        ({"title": "Fake login page steals your password"}, "phishing_ninja"),
        ({"scammer_persona": "fake_courier", "title": "A stranger at the door"}, "sim_box_operator"),
        ({"scammer_persona": "cyber_gang"}, "syndicate_boss"),
        ({"scammer_persona": "fake_agent"}, "otp_interceptor"),
        ({}, "phishing_ninja"),
    ],
)
def test_attacker_archetype_selection(storyboard: dict, expected: str) -> None:
    assert select_attacker_archetype(storyboard) == expected


# ---------------------------------------------------------------------------
# 3. Deterministic brand normalizer on a legacy episode
# ---------------------------------------------------------------------------


def test_apply_brand_style_upgrades_legacy_episode() -> None:
    raw = json.loads(SAMPLE.read_text(encoding="utf-8"))
    assert raw["scammer_persona"] == "fake_courier"
    assert not any(s["set_id"] == "host_studio" for s in raw["shots"])
    styled, notes = apply_brand_style(raw)
    assert notes
    assert raw["scammer_persona"] == "fake_courier", "apply_brand_style must not mutate its input"
    assert styled["scammer_persona"] in ATTACKER_POOL_IDS

    episode = EpisodeDirector.model_validate(styled)
    payload = episode.model_dump(mode="json")
    assert style_qa_report(payload) == []

    # Host outro + complete closing sentence. The legacy fixture ended mid-clause on "Skip that check,
    # and that's how": trimming it to "Skip that check." would invert the advice, so the neutral brand
    # sign-off is used instead.
    last = payload["shots"][-1]
    assert last["set_id"] == "host_studio"
    assert [a["role"] for a in last["actors"]] == ["host"]
    assert last["actors"][0]["anim"] == "idle", "no floating phone beside the host -> no 'presenting' gesture"
    assert last["narration_text"] == "Stay sharp. Stay safe."
    assert final_clause_issue(last["narration_text"]) is None

    # Attackers and host never keep Director outfit overrides.
    for shot in payload["shots"]:
        for actor in shot["actors"]:
            if actor["role"] in ("host", "scammer"):
                assert actor["accessory"] is None and actor["color_hex"] is None

    # Message screens are upgraded to the readable 2D phone component (hero phones -> takeover).
    phones = [s for s in payload["shots"] if s.get("phone_ui")]
    assert phones
    for shot in phones:
        assert PhoneUI.model_validate(shot["phone_ui"])
        if shot["set_id"] == "giant_phone_ui":
            assert shot["phone_ui"]["mode"] == "takeover"
        assert phone_script_mismatches(shot["narration_text"], shot["phone_ui"]) == []
    assert any(s["phone_ui"].get("flag") for s in phones)

    # Idempotent.
    again, _ = apply_brand_style(payload)
    assert EpisodeDirector.model_validate(again).model_dump(mode="json") == payload


# ---------------------------------------------------------------------------
# 4. Pre-render QA gates
# ---------------------------------------------------------------------------


def test_style_gates_pass_on_verification_short_and_catch_violations() -> None:
    base = _styled_short()
    assert style_qa_report(base) == []

    host_actor = {"role": "host", "slot": "center", "face": "alert", "anim": "presenting"}

    bad = copy.deepcopy(base)
    bad["shots"][2]["actors"] = [dict(host_actor)]
    assert any(i.startswith("Host lock") for i in style_qa_report(bad))

    bad = copy.deepcopy(base)
    bad["shots"][0]["actors"][0]["color_hex"] = "#1F2937"
    assert any("Host lock" in i and "white suit" in i for i in style_qa_report(bad))

    bad = copy.deepcopy(base)
    bad["shots"][2]["actors"][0]["color_hex"] = "#22C55E"
    issues = style_qa_report(bad)
    assert any(i.startswith("Attacker palette") and "green" in i for i in issues)

    bad = copy.deepcopy(base)
    bad["scammer_persona"] = "hoodie_hacker"
    assert any("not in ATTACKER_POOL" in i for i in style_qa_report(bad))

    bad = copy.deepcopy(base)
    bad["shots"][0]["narration_text"] = "They demanded $950 right now."
    assert any(i.startswith("Phone legibility") and "$950" in i for i in style_qa_report(bad))

    bad = copy.deepcopy(base)
    bad["shots"][-1]["narration_text"] = "Stay sharp because"
    assert any(i.startswith("Complete-sentence audio gate") for i in style_qa_report(bad))

    clipped_style = copy.deepcopy(load_style_guide())
    clipped_style["phone_ui"]["portrait"]["pip"]["center_x"] = 0.9
    assert any(i.startswith("Phone safe-zone") for i in style_qa_report(base, style=clipped_style))

    green_style = copy.deepcopy(load_style_guide())
    green_style["attacker_pool"]["phishing_ninja"]["accent"] = "#00E676"
    assert any("Attacker palette" in i for i in registry_issues(green_style))


def test_phone_ui_schema_and_safe_zone_geometry() -> None:
    style = load_style_guide()
    ok = PhoneUI.model_validate(
        {"template": "sms_thread", "sender": "+44 7911 123456", "body": "Pay the fee now:", "url": "toll-pay.top/x", "flag": "url"}
    )
    assert ok.mode.value == "pip"
    with pytest.raises(ValidationError, match="visible content"):
        PhoneUI.model_validate({"template": "sms_thread", "sender": "Bank", "body": "Hello there", "flag": "url"})
    with pytest.raises(ValidationError, match="email"):
        PhoneUI.model_validate({"template": "imessage_thread", "sender": "Parcel Team", "body": "Hello there"})
    with pytest.raises(ValidationError, match="red flag"):
        PhoneUI.model_validate({"template": "defense_action", "sender": "7726", "body": "Fwd", "flag": "sender"})
    with pytest.raises(ValidationError):
        PhoneUI.model_validate({"template": "bank_otp_alert", "sender": "Chase"})

    portrait = style["phone_ui"]["portrait"]
    pip = portrait["pip"]
    assert pip["center_x_range"][0] <= pip["center_x"] <= pip["center_x_range"][1]
    assert pip["center_y_range"][0] <= pip["center_y"] <= pip["center_y_range"][1]
    cap_top = style["captions"]["portrait_y_range"][0]
    for mode in ("pip", "takeover"):
        box = phone_ui_box(mode, "9x16")
        assert portrait["safe_box"]["x"][0] <= box["x0"] < box["x1"] <= portrait["safe_box"]["x"][1]
        assert portrait["safe_box"]["y"][0] <= box["y0"] < box["y1"] <= portrait["safe_box"]["y"][1]
        assert box["y1"] <= cap_top, "the phone must never overlap the karaoke caption band"
    landscape = style["phone_ui"]["landscape"]
    for mode in ("pip", "takeover"):
        box = phone_ui_box(mode, "16x9")
        assert landscape["safe_box"]["x"][0] <= box["x0"] < box["x1"] <= landscape["safe_box"]["x"][1]
        assert landscape["safe_box"]["y"][0] <= box["y0"] < box["y1"] <= landscape["safe_box"]["y"][1]
    assert portrait["takeover"]["width"] == pytest.approx(0.72)
    assert landscape["takeover"]["width"] == pytest.approx(0.40)
    assert 0.28 <= style["host"]["framing"]["portrait_with_phone_anchor_x"] <= 0.35


def test_complete_sentence_gate_and_audio_tail_buffer() -> None:
    assert repair_final_narration("Protect your account now, because") == "Protect your account now."
    assert repair_final_narration("Lock it down because.") == "Lock it down."
    assert repair_final_narration("Stay sharp. Stay safe.") == "Stay sharp. Stay safe."
    assert repair_final_narration("Check the sender first") == "Check the sender first."
    # Cuts whose meaning depends on unwritten words are never trimmed (that could invert the advice).
    fallback = load_style_guide()["audio"]["fallback_outro_line"]
    for risky in ("Skip that check, and that's how", "You're safe if", "It looks real, but", "Tap the link unless"):
        assert repair_final_narration(risky) == fallback
    assert final_clause_issue(fallback) is None
    assert final_clause_issue("Stay sharp. Stay safe.") is None
    assert final_clause_issue("That's when the trap closes.") is None
    assert final_clause_issue("Know who you're talking to.") is None
    assert final_clause_issue("Lock it down so") is not None
    assert final_clause_issue("Lock it down because.") is not None
    assert final_clause_issue("Check the sender and") is not None
    style = load_style_guide()
    assert {"because", "so", "and"} <= set(style["audio"]["trailing_conjunctions"])
    assert style["audio"]["tail_buffer_sec"] == pytest.approx(0.4)
    assert OUTRO_TAIL_BUFFER_SEC >= 0.4 and abs(OUTRO_TAIL_BUFFER_SEC - 0.4) < 1e-9
    assert abs(CHAPTER_TAIL_BUFFER_SEC - 0.4) < 1e-9
    tts_src = (REPO_ROOT / "src/audio/tts_kokoro.py").read_text(encoding="utf-8")
    assert "gap_after = outro_tail_sec" in tts_src


# ---------------------------------------------------------------------------
# 5. Karaoke captions + HUD spec
# ---------------------------------------------------------------------------


def test_karaoke_captions_follow_brand_spec() -> None:
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    style = load_style_guide()
    assert brand["colors"]["caption_active_primary"] == style["captions"]["active"] == "#FFD60A"
    safe_zone = brand["video"]["safe_zone_9x16"]
    band = style["captions"]["portrait_y_range"]
    assert safe_zone["caption_y_min"] == round(band[0] * 1920) and safe_zone["caption_y_max"] == round(band[1] * 1920)

    words = [
        WordTiming(word="That's", start=0.0, end=0.3, shot_id=1),
        WordTiming(word="when", start=0.3, end=0.55, shot_id=1),
        WordTiming(word="the", start=0.55, end=0.7, shot_id=1),
        WordTiming(word="$1,200", start=0.7, end=1.2, shot_id=1),
        WordTiming(word="TRAP", start=1.2, end=1.5, shot_id=1),
        WordTiming(word="closes.", start=1.5, end=2.0, shot_id=1),
    ]
    chunks = build_kinetic_chunks(words, safe_zone, total_duration_sec=2.4)
    for chunk in chunks:
        assert chunk.bbox_1080["top"] >= band[0] * 1920 - 1
        assert chunk.bbox_1080["bottom"] <= band[1] * 1920 + 1
        assert chunk.bbox_1080["left"] >= 60 and chunk.bbox_1080["right"] <= 920
    ass = render_ass_text(chunks, width=1080, height=1920, primary_accent_hex=brand["colors"]["caption_active_primary"])
    colours = set(re.findall(r"\\c(&H[0-9A-F]{8})", ass))
    assert colours == {"&H000AD6FF", "&H00FFFFFF"}, colours  # active yellow #FFD60A + inactive white only
    style_line = next(line for line in ass.splitlines() if line.startswith("Style: Kinetic"))
    assert ",1,4.0," in style_line, "9:16 karaoke captions use a 4px black outline at 1080px wide"
    assert "THAT'S" in ass and "CLOSES." in ass  # bold ALL-CAPS


def test_brand_style_qa_check_includes_caption_band(tmp_path: Path) -> None:
    base = _styled_short()
    good = tmp_path / "captions_good.json"
    good.write_text(
        json.dumps({"aspect_mode": "9x16", "chunks": [{"index": 1, "bbox_1080": {"left": 200, "right": 800, "top": 1432, "bottom": 1524}}]}),
        encoding="utf-8",
    )
    res = check_brand_style(base, good)
    assert res.passed and res.name == "7_brand_style_gates"
    assert res.metrics["host"] == HOST_ID and res.metrics["scammer_persona"] == "phishing_ninja"

    bad = tmp_path / "captions_bad.json"
    bad.write_text(
        json.dumps({"aspect_mode": "9x16", "chunks": [{"index": 1, "bbox_1080": {"left": 200, "right": 800, "top": 1320, "bottom": 1410}}]}),
        encoding="utf-8",
    )
    res_bad = check_brand_style(base, bad)
    assert not res_bad.passed and "Caption band" in res_bad.detail


# ---------------------------------------------------------------------------
# 6. Verification Short fixture
# ---------------------------------------------------------------------------


def test_style_verification_short_fixture_covers_the_brief() -> None:
    raw = json.loads(STYLE_SHORT.read_text(encoding="utf-8"))
    SmokeStoryboard.model_validate(raw)
    styled = _styled_short()
    shots = styled["shots"]
    assert styled["scammer_persona"] in ("phishing_ninja", "otp_interceptor")

    # (a) locked host + uncropped floating SMS phone with a red-flag highlight
    first, second = shots[0], shots[1]
    for shot in (first, second):
        assert shot["set_id"] == "host_studio" and [a["role"] for a in shot["actors"]] == ["host"]
        assert shot["phone_ui"]["template"] == "sms_thread" and shot["phone_ui"]["mode"] == "pip"
    assert second["phone_ui"]["flag"] == "url" and second["phone_ui"]["url"]
    # (b) cut to a black & red attacker
    assert any({a["role"] for a in s["actors"]} == {"scammer"} for s in shots)
    # defense action + clean, complete outro delivered by the host
    assert any(s.get("phone_ui") and s["phone_ui"]["template"] == "defense_action" for s in shots)
    assert shots[-1]["set_id"] == "host_studio" and final_clause_issue(shots[-1]["narration_text"]) is None
    vocab = set(load_style_guide()["hud"]["status_pill"]["vocabulary"])
    assert {s["hud_label"] for s in shots if s.get("hud_label")} <= vocab
    words = sum(len(s["narration_text"].split()) for s in shots)
    assert 30 <= words <= 48, f"~15 second target, got {words} words"


# ---------------------------------------------------------------------------
# 7. Renderer sources implement the style
# ---------------------------------------------------------------------------


def test_renderer_sources_implement_host_attackers_phone_and_hud() -> None:
    style = load_style_guide()
    chars = _js("characters.js")
    extras = set(style["host"]["extras"])
    for spec in style["attacker_pool"].values():
        extras |= set(spec["extras"])
    for extra in sorted(extras):
        assert f'case "{extra}"' in chars, f"characters.js does not build outfit piece '{extra}'"
    for needle in ("function drawHostFace", 'case "presenting"', "function makeSkullTexture", "interceptor_device",
                   "arms_crossed", '"investigator"'):
        assert needle in chars

    gfx = _js("graphics.js")
    for needle in ("export function drawPhoneOverlay", "export function prepassPhoneOverlays",
                   "function drawRedFlagCallout", "PHONE_TEMPLATE_ALIASES", "leaves the safe zone",
                   "L.arrowAnchorX", "opts.anchorLeft"):
        assert needle in gfx
    for name, internal in style["phone_ui"]["templates"].items():
        assert f'{name}: "{internal}"' in gfx
    p = style["phone_ui"]["portrait"]
    assert f"pip: Object.freeze({{ width: {p['pip']['width']}, centerX: {p['pip']['center_x']}, centerY: {p['pip']['center_y']} }})" in gfx
    assert (
        f"takeover: Object.freeze({{ width: {p['takeover']['width']}, top: {p['takeover']['top']}, "
        f"visibleBottom: {p['takeover']['visible_bottom']} }})" in gfx
    )
    assert f"actorAnchorX: {style['host']['framing']['portrait_with_phone_anchor_x']}" in gfx

    hud = _js("hud.js")
    assert "| SHORT" in hud and "drawMidLayer" in hud
    assert f"STATUS_PILL_TOP_9X16 = {style['hud']['status_pill']['portrait_top']}" in hud
    assert f"BRAND_BADGE_Y_9X16 = {style['hud']['brand_badge']['portrait_y']}" in hud

    stage = _js("stage.js")
    for needle in ("prepassPhoneOverlays", "drawPhoneOverlay", "hidePhone: hasPhoneUi", "0xff0033", "host_lock",
                   "split_screen"):
        assert needle in stage
    assert "actorAnchorX" in _js("camera.js")

    sets = _js("sets.js")
    assert "STUDIO_CHARCOAL = 0x0b0e14" in sets and "STUDIO_CRIMSON = 0xff0033" in sets
    attacker_sets = sets[sets.index("// 2. hacker_den") : sets.index("// 3. giant_phone_ui")]
    assert "0x00e676" not in attacker_sets, "attacker lair must not use green"
    for js_file in STAGE_DIR.glob("*.js"):
        assert "ff2e4c" not in js_file.read_text(encoding="utf-8").lower(), f"legacy red left in {js_file.name}"


# ---------------------------------------------------------------------------
# 8. Pipeline wiring (director, renderer entry points, workflows)
# ---------------------------------------------------------------------------


def test_director_prompt_and_normalizer_speak_the_brand_style() -> None:
    prompt = gd._build_director_prompt(
        {"title": "Fake bank alert texts", "url": "https://consumer.ftc.gov/x", "source_name": "FTC"},
        episode_id="2026_12_11_fake_bank_alert_texts",
        avoid_opening_set=None,
        recent_top_sets=[],
    )
    for needle in ("phone_ui", "host_studio", "phishing_ninja", "sim_box_operator", "otp_interceptor",
                   "syndicate_boss", "CLEAN, COMPLETE closing sentence", "CRITICAL THREAT", "presenting"):
        assert needle in prompt
    assert "HARD-CUT mid-clause" not in prompt

    cleaned = gd._clean_phone_ui(
        {"template": "SMS_Thread", "mode": "PIP", "sender": "Bank Alert", "body": "Pay now:",
         "url": "https://bank-fraud-alert.com/cancel", "flag": "url", "junk": 1}
    )
    assert cleaned is not None and cleaned["template"] == "sms_thread" and cleaned["flag"] == "url"
    assert cleaned["url"] == "bank-fraud-alert.com/cancel"
    assert gd._clean_phone_ui({"template": "hologram", "body": "x"}) is None
    assert gd._clean_phone_ui({"template": "sms_thread", "sender": "Bank", "body": "Hi", "flag": "amount"})["flag"] is None

    norm = gd._normalize_candidate_payload(
        {
            "description": "x Sources: FTC",
            "tags": ["a", "b", "c"],
            "scammer_persona": "phishing_ninja",
            "shots": [
                {
                    "narration_text": "Look at this text.",
                    "set_id": "host_studio",
                    "camera_move": "static",
                    "actors": [{"role": "host", "slot": "center", "face": "alert", "anim": "presenting"}],
                    "phone_ui": {"template": "sms_thread", "sender": "Bank Alert", "body": "Pay now:", "url": "x.top/pay"},
                }
            ],
        },
        episode_id="2026_12_11_test",
        source_url="https://consumer.ftc.gov/x",
        source_name="FTC",
        published_date="2026-12-11",
        fallback_entity_tags=[],
    )
    assert norm["scammer_persona"] == "phishing_ninja"
    assert norm["shots"][0]["phone_ui"]["template"] == "sms_thread"
    assert norm["shots"][0]["actors"][0]["face"] == "alert"


def test_pipeline_and_workflows_wire_the_style_gates() -> None:
    render_py = (REPO_ROOT / "scripts/render_episode.py").read_text(encoding="utf-8")
    assert "style_episode_file" in render_py and "Brand style pre-render QA gate failed" in render_py
    validator_py = (REPO_ROOT / "src/qa/validator.py").read_text(encoding="utf-8")
    assert "7_brand_style_gates" in validator_py
    timeline_py = (REPO_ROOT / "src/longform/timeline.py").read_text(encoding="utf-8")
    assert "select_attacker_archetype(chapter_selection_storyboard(chapter))" in timeline_py
    lf_schema = (REPO_ROOT / "src/director/longform_schema.py").read_text(encoding="utf-8")
    assert "longform_style_report" in lf_schema
    wf7 = (REPO_ROOT / ".github/workflows/7_verification_clip.yml").read_text(encoding="utf-8")
    assert "fixtures/style_verification_short.json" in wf7 and "--mode shorts" in wf7 and "--smoke" in wf7
    ci = (REPO_ROOT / ".github/workflows/0_ci_verify.yml").read_text(encoding="utf-8")
    assert "src.director.style --check fixtures/style_verification_short.json" in ci
    assert "src.director.style --longform" in ci
    assert "assets/style_guides/reference_a_host_white_investigator.jpg" in ci


# ---------------------------------------------------------------------------
# 9. Long-form (16:9) gates
# ---------------------------------------------------------------------------


def test_longform_documentary_passes_brand_gates_and_casts_pool_attackers() -> None:
    doc = validate_longform_file(DEC10_DOC)
    assert longform_style_report(doc) == []
    traps = [c for c in doc.chapters if c.kind == "trap"]
    archetypes = [select_attacker_archetype(chapter_selection_storyboard(c)) for c in traps]
    assert set(archetypes) <= set(ATTACKER_POOL_IDS)
    assert len(set(archetypes)) >= 2, f"each threat category should pick its own attacker, got {archetypes}"
