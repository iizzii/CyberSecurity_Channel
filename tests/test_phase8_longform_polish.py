"""Phase 8 unit tests: long-form polish (readable phone UI, locked host, cast pools, split-screen guard,
strict escalation, chapter-tease binding, script/TTS QA gates, configurable outro)."""

from __future__ import annotations

import copy
import json
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from src.director.longform_schema import (
    Graphic,
    LongformChapter,
    LongformDocumentary,
    LongformShot,
    chapter_script_issues,
    keywords,
    script_qa_report,
    tease_issue,
    validate_longform_file,
)
from src.director.schema import ActorRole, ScammerPersona, SetId, VictimPersona
from src.longform import generate_documentary as gdoc
from src.longform.narration import ChapterNarration, ShotTiming, tts_qa_report
from src.longform.timeline import DEFAULT_END_SCREEN_SUBTITLE, end_screen_subtitle

REPO_ROOT = Path(__file__).resolve().parent.parent
STAGE_DIR = REPO_ROOT / "renderer" / "three_stage"
DOC_PATH = REPO_ROOT / "longform_drafts/2026_12_06_how_hackers_bypass_2fa_v2.json"
CLIP = REPO_ROOT / "fixtures/verification_clip_storyboard.json"


# ---------------------------------------------------------------------------
# 1. Readable phone UI
# ---------------------------------------------------------------------------


def test_phone_graphic_templates_validate_and_flags_must_point_at_content() -> None:
    sms = Graphic.model_validate(
        {"type": "phone", "phone_template": "sms", "sender": "+1 (415) 555-0193", "body": "USPS: update address",
         "url": "usps-help.top", "flag": "sender"}
    )
    assert sms.flag == "sender"
    with pytest.raises(ValidationError, match="imessage"):
        Graphic.model_validate({"type": "phone", "phone_template": "imessage", "sender": "+15550100", "body": "hi"})
    with pytest.raises(ValidationError, match="flag"):
        Graphic.model_validate({"type": "phone", "phone_template": "sms", "sender": "28777", "body": "hi", "flag": "url"})
    with pytest.raises(ValidationError, match="highlight"):
        Graphic.model_validate(
            {"type": "phone", "phone_template": "bank_alert", "sender": "Chase", "body": "Code 1 for Apple Pay",
             "flag": "body", "highlight": "Google Pay"}
        )
    with pytest.raises(ValidationError, match="red flag"):
        Graphic.model_validate({"type": "phone", "phone_template": "report_spam", "body": "Fwd scam", "flag": "body"})
    web = Graphic.model_validate(
        {"type": "phone", "phone_template": "phishing_web", "url": "toll-pay-express-us.top", "sender": "E-ZPass",
         "amount": "$11.69", "flag": "amount"}
    )
    assert web.amount == "$11.69"


def test_normalizer_repairs_phone_graphics_and_kills_blank_phone_shots() -> None:
    raw = {
        "blocks": [
            {
                "mood": "freeze",
                "shots": [
                    {"narration_text": "Look at the sender.", "graphic": {
                        "type": "phone", "phone_template": "Text", "sender": "+1 202 555 0147",
                        "body": "Toll due! Pay at https://toll-pay.top/x now", "flag": "url", "kicker": "RED FLAG"}},
                    {"narration_text": "Your phone buzzes.", "set_id": "giant_phone_ui", "camera_move": "phone_close_up"},
                    {"narration_text": "A bank code arrives.", "set_id": "giant_phone_ui", "camera_move": "static",
                     "screen_ui": {"type": "otp_alert", "header": "Chase", "body": "Code 492817 to add card to Apple Pay",
                                   "highlight_red_text": "492817"}},
                ],
            }
        ]
    }
    norm = gdoc._normalize_chapter_blocks(raw, source_name="FTC")
    s0, s1, s2 = norm["blocks"][0]["shots"]
    assert s0["graphic"]["phone_template"] == "sms" and s0["graphic"]["url"] == "toll-pay.top/x"
    assert s0["graphic"]["flag"] == "url"
    assert s1["set_id"] == "living_room_night" and s1["actors"][0]["anim"] == "staring_at_phone"
    assert s2["graphic"]["type"] == "phone" and s2["graphic"]["phone_template"] == "bank_alert"
    assert s2["set_id"] is None


def test_renderer_has_phone_template_and_lock_screen() -> None:
    gfx = (STAGE_DIR / "graphics.js").read_text(encoding="utf-8")
    for needle in ("function layoutPhone", "function drawPhone", "phone: { layout: layoutPhone", "SPOT THE RED FLAG",
                   "phoneRevealStart", "evenodd"):
        assert needle in gfx
    screen = (STAGE_DIR / "screen_ui.js").read_text(encoding="utf-8")
    assert "lock screen" in screen and "rgba(0,229,255,0.42)" not in screen


# ---------------------------------------------------------------------------
# 2-3. Locked host, cast pools, split-screen guard
# ---------------------------------------------------------------------------


def _shot(**kw) -> dict:
    base = {"narration_text": "Line.", "camera_move": "static"}
    base.update(kw)
    return base


def test_split_screen_and_host_rules_are_enforced() -> None:
    with pytest.raises(ValidationError, match="BOTH halves"):
        LongformShot.model_validate(_shot(set_id="split_screen_call", actors=[
            {"role": "scammer", "slot": "right", "face": "smug", "anim": "typing"}]))
    with pytest.raises(ValidationError, match="host"):
        LongformShot.model_validate(_shot(set_id="hacker_den", actors=[
            {"role": "host", "slot": "center", "face": "calm", "anim": "idle"}]))
    with pytest.raises(ValidationError, match="host_studio"):
        LongformShot.model_validate(_shot(set_id="host_studio", actors=[
            {"role": "victim", "slot": "center", "face": "calm", "anim": "idle"}]))
    assert ActorRole.HOST.value == "host" and SetId.HOST_STUDIO.value == "host_studio"
    assert {"homeowner", "commuter"} <= {v.value for v in VictimPersona}
    assert ScammerPersona.SYNDICATE_OPERATOR.value == "syndicate_operator"


def test_normalizer_repairs_split_screen_and_host_layout() -> None:
    assert [a["slot"] for a in gdoc._repair_cast_layout("split_screen_call", [
        {"role": "scammer", "slot": "center", "face": "smug", "anim": "typing"}])] == ["left", "right"]
    out = gdoc._repair_cast_layout("split_screen_call", [{"role": "scammer", "slot": "right", "face": "smug", "anim": "typing"}])
    assert out[0]["role"] == "victim" and out[1]["role"] == "scammer"
    host = gdoc._repair_cast_layout("host_studio", [
        {"role": "victim", "slot": "left", "face": "panicked", "anim": "running"},
        {"role": "host", "slot": "right", "face": "calm", "anim": "door_kick"}])
    assert host == [{"role": "host", "slot": "center", "face": "calm", "anim": "pointing", "accessory": None}]
    assert gdoc._repair_cast_layout("hacker_den", [{"role": "host", "slot": "center", "face": "calm", "anim": "idle"}])[0]["role"] == "authority"


def test_outline_casts_distinct_archetypes_per_trap() -> None:
    chapters = [{"chapter_title": "Cold open", "verified_facts": []}]
    chapters += [
        {"chapter_title": f"Trap number {i}", "victim_persona": "senior", "source_url": f"https://ftc.gov/{i}",
         "source_name": "FTC", "verified_facts": ["A verified fact sentence."] * 3}
        for i in range(5)
    ]
    chapters.append({"chapter_title": "Playbook", "verified_facts": []})
    out = gdoc._normalize_outline({"chapters": chapters, "sources": []}, trap_count=5, topic="Texts")
    victims = [c["victim_persona"] for c in out["chapters"] if c["kind"] == "trap"]
    assert victims[0] == "senior" and len(set(victims)) == 5
    assert all(c["scammer_persona"] in ("hoodie_hacker", "syndicate_operator") for c in out["chapters"] if c["kind"] == "trap")


def test_renderer_locks_host_and_guards_split_screen() -> None:
    cast = (STAGE_DIR / "cast.js").read_text(encoding="utf-8")
    assert "export const HOST_WHITE_INVESTIGATOR = Object.freeze" in cast
    assert "export const HOST_CHARACTER = HOST_WHITE_INVESTIGATOR" in cast
    assert '"white_suit", "red_tie", "tie_bar", "pocket_square", "clear_glasses"' in cast
    assert 'if (role === "host") return "none";' in cast and "ensureSplitScreenCast" in cast
    stage = (STAGE_DIR / "stage.js").read_text(encoding="utf-8")
    assert "ensureSplitScreenCast(rawActors)" in stage and "isHostStudio" in stage
    assert 'role === "host" || role === "scammer"' in stage and "color_hex: lockedRole ? null" in stage
    assert "isHostStudio" in (STAGE_DIR / "camera.js").read_text(encoding="utf-8")
    sets = (STAGE_DIR / "sets.js").read_text(encoding="utf-8")
    assert "function buildHostStudio" in sets and "host_studio: buildHostStudio" in sets
    assert "host:" in (STAGE_DIR / "characters.js").read_text(encoding="utf-8")


# ---------------------------------------------------------------------------
# 4. Escalation, teasers, script QA, TTS QA, outro copy
# ---------------------------------------------------------------------------


def test_threat_levels_must_strictly_escalate() -> None:
    raw = json.loads(DOC_PATH.read_text(encoding="utf-8"))
    traps = [c for c in raw["chapters"] if c["kind"] == "trap"]
    traps[2]["threat_level"] = traps[1]["threat_level"]
    with pytest.raises(ValidationError, match="strictly escalate"):
        LongformDocumentary.model_validate(raw)
    assert [lvl for lvl, _ in gdoc.THREAT_LADDER[5]] == [4, 6, 7, 9, 10]


def test_tease_binding_flags_out_of_order_teasers_and_patch_fixes_them() -> None:
    doc = validate_longform_file(DOC_PATH)
    chapters = list(doc.chapters)
    later = chapters[3]
    bad_tail = f"But wait until you see {later.chapter_title}."
    msg = tease_issue(chapters, 1, tail_text=bad_tail)
    assert msg and "LATER" in msg
    good_tail = f"Next up: {chapters[2].chapter_title}."
    assert tease_issue(chapters, 1, tail_text=good_tail) is None
    stubs = gdoc._chapter_stubs([c.model_dump(mode="json") for c in chapters])
    data = chapters[1].model_dump(mode="json")
    data["blocks"][-1]["shots"][-1]["narration_text"] = bad_tail
    patched = gdoc._patch_outro(LongformChapter.model_validate(data), stubs, 1)
    assert gdoc._outro_problem(patched, stubs, 1) is None
    assert keywords("The Mobile Wallet Hijack!") >= {"mobile", "wallet", "hijack"}


def _mini_trap(texts: list[str]) -> LongformChapter:
    sets = ["hacker_den", "living_room_night", "bank_vault"]
    anims = ["typing", "idle", "pointing"]
    shots = [
        {"narration_text": t, "set_id": sets[i], "camera_move": "whip_pan",
         "actors": [{"role": "victim", "slot": "center", "face": "calm", "anim": anims[i]}]}
        for i, t in enumerate(texts)
    ]
    shots += [
        {"narration_text": "The case file.", "graphic": {"type": "headline", "kicker": "FBI - 2025", "title": "Case"}},
        {"narration_text": "How it flows.", "graphic": {"type": "flow", "items": ["You", "Link", "Bank"]}},
    ]
    return LongformChapter.model_validate({
        "chapter_id": "ch01_mini", "kind": "trap", "chapter_title": "Mini Trap", "card_kicker": "TRAP #01",
        "card_subtitle": "Mini subtitle", "hud_chapter_label": "TRAP 01 / 05", "threat_level": 4,
        "threat_label": "ELEVATED", "source_name": "FTC", "source_url": "https://consumer.ftc.gov/",
        "verified_facts": ["Fact one is long enough.", "Fact two is long enough.", "Fact three is long enough."],
        "blocks": [{"mood": "tension", "shots": shots}],
    })


def test_script_qa_catches_filler_and_unreadable_screen_references() -> None:
    ch = _mini_trap([
        "And there's this thing about what's the difference between an expert and a novice.",
        "Look closely at the incoming text sender.",
        "Your card is charged instantly.",
    ])
    issues = chapter_script_issues(ch)
    assert any("filler" in i for i in issues)
    assert any("on-screen detail" in i for i in issues)
    clean = _mini_trap(["Your phone buzzes at dinner.", "You tap without thinking.", "Your card is charged instantly."])
    assert chapter_script_issues(clean) == []
    dup = json.loads(DOC_PATH.read_text(encoding="utf-8"))
    line = dup["chapters"][1]["blocks"][0]["shots"][0]["narration_text"]
    dup["chapters"][2]["blocks"][0]["shots"][0]["narration_text"] = line
    assert any("repeats" in i for i in script_qa_report(LongformDocumentary.model_validate(dup)))


def test_tts_qa_gate_flags_duration_mismatch_and_low_coverage() -> None:
    doc = validate_longform_file(DOC_PATH)
    narrs = []
    for ch in doc.chapters:
        timings = []
        cursor = 0.0
        for b_idx, block in enumerate(ch.blocks):
            for shot in block.shots:
                dur = max(0.4, shot.word_count() / 2.6)
                sp = (cursor, cursor + dur) if shot.narration_text.strip() else (None, None)
                timings.append(ShotTiming(0, b_idx, shot.narration_text, cursor, cursor + dur, *sp))
                cursor += dur
        narrs.append(ChapterNarration(np.zeros(10, dtype=np.float32), timings, "kokoro", "am_michael", None, 1.0))
    assert tts_qa_report(doc, narrs) == []
    bad = copy.copy(narrs)
    first = bad[1]
    stretched = [ShotTiming(t.shot_index, t.block_index, t.text, t.visual_start * 4, t.visual_end * 4,
                            None if t.speech_start is None else t.speech_start * 4,
                            None if t.speech_end is None else t.speech_end * 4) for t in first.shots]
    bad[1] = ChapterNarration(first.audio, stretched, "gemini", "Charon", "m", 0.7)
    issues = tts_qa_report(doc, bad)
    assert any("coverage" in i for i in issues) and any("words/sec" in i for i in issues)


def test_outro_copy_is_configurable(tmp_path: Path) -> None:
    assert "every week" in DEFAULT_END_SCREEN_SUBTITLE
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    assert brand["video"]["longform"]["end_screen_subtitle"] == end_screen_subtitle()
    custom = tmp_path / "brand.json"
    custom.write_text(json.dumps({"video": {"longform": {"end_screen_subtitle": "New drops Mon/Wed/Fri."}}}), encoding="utf-8")
    assert end_screen_subtitle(custom) == "New drops Mon/Wed/Fri."
    assert end_screen_subtitle(tmp_path / "missing.json") == DEFAULT_END_SCREEN_SUBTITLE
    tl = (REPO_ROOT / "src/longform/timeline.py").read_text(encoding="utf-8")
    assert "every day" not in tl


# ---------------------------------------------------------------------------
# 5. Verification clip + pipeline wiring
# ---------------------------------------------------------------------------


def test_verification_clip_fixture_covers_host_split_and_red_flags() -> None:
    sb = json.loads(CLIP.read_text(encoding="utf-8"))
    shots = sb["shots"]
    assert abs(sum(s["duration_sec"] for s in shots) - 30.0) < 1e-6
    assert sum(1 for s in shots if s["set_id"] == "host_studio") >= 2
    split = next(s for s in shots if s["set_id"] == "split_screen_call")
    assert len(split["actors"]) == 1  # deliberately one-sided: the renderer guard must bind both halves
    flags = [Graphic.model_validate(s["graphic"]) for s in shots if s.get("graphic")]
    assert {g.phone_template.value for g in flags} >= {"sms", "bank_alert", "phishing_web"}
    assert all(g.flag for g in flags)


def test_workflows_wire_the_new_gates() -> None:
    wf5 = (REPO_ROOT / ".github/workflows/5_render_longform_episode.yml").read_text(encoding="utf-8")
    wf6 = (REPO_ROOT / ".github/workflows/6_draft_longform_documentary.yml").read_text(encoding="utf-8")
    wf7 = (REPO_ROOT / ".github/workflows/7_verification_clip.yml").read_text(encoding="utf-8")
    ci = (REPO_ROOT / ".github/workflows/0_ci_verify.yml").read_text(encoding="utf-8")
    assert "--strict" in wf5 and "--strict" in wf6
    assert "verification_clip_storyboard.json" in wf7 and "verification_clip_storyboard.json" in ci
    render_py = (REPO_ROOT / "scripts/render_longform_episode.py").read_text(encoding="utf-8")
    assert "tts_qa_report" in render_py and "TTS QA gate failed" in render_py


def test_recreated_dec10_text_scams_documentary_passes_strict_phase8_gates() -> None:
    path = REPO_ROOT / "longform_drafts/2026_12_10_5_fake_text_scams_that_steal_your_credit_card_in.json"
    doc = validate_longform_file(path)
    assert script_qa_report(doc) == []
    assert [c.threat_level for c in doc.chapters if c.kind == "trap"] == [4, 6, 7, 9, 10]
    all_shots = [s for ch in doc.chapters for s in ch.all_shots()]
    assert not any(s.set_id == SetId.GIANT_PHONE_UI for s in all_shots)
    assert sum(1 for s in all_shots if s.set_id == SetId.HOST_STUDIO) >= 10
    phone_graphics = [s.graphic for s in all_shots if s.graphic and s.graphic.type.value == "phone"]
    assert {g.phone_template.value for g in phone_graphics if g.phone_template} == {
        "sms",
        "imessage",
        "phishing_web",
        "bank_alert",
        "report_spam",
    }
    assert sum(1 for g in phone_graphics if g.flag) >= 5
    assert doc.estimated_total_duration_sec() >= 485.0
