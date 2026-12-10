"""Phase 7 unit tests: viral pacing for long-form + visual variety for Shorts.

Covers: long-form generator hardening (feed import fix, unknown-key stripping, graphic repair,
fast-pacing clamps, outline normalization, runtime estimate), the auto-thumbnail helpers, the
Workflow 6 autopilot mode, story personas in the Director schema, rotating Shorts narrative
formats/visual history, and renderer casting / new set coverage.
"""

from __future__ import annotations

import json
from itertools import pairwise
from pathlib import Path

import pytest
from pydantic import ValidationError

from scripts import make_longform_thumbnail as thumb
from src.director import generate_director as gd
from src.director.longform_schema import (
    LongformChapter,
    LongformDocumentary,
    validate_longform_file,
)
from src.director.schema import (
    AuthorityPersona,
    EpisodeDirector,
    ScammerPersona,
    SetId,
    VictimPersona,
    check_json_schema,
)
from src.longform import generate_documentary as gdoc

REPO_ROOT = Path(__file__).resolve().parent.parent
STAGE_DIR = REPO_ROOT / "renderer" / "three_stage"
DOC_PATH = REPO_ROOT / "longform_drafts/2026_12_06_how_hackers_bypass_2fa_v2.json"
SAMPLE = REPO_ROOT / "fixtures/sample_delivery_scam.json"


# ---------------------------------------------------------------------------
# Long-form generator
# ---------------------------------------------------------------------------


def test_feed_import_uses_existing_function() -> None:
    src = (REPO_ROOT / "src/longform/generate_documentary.py").read_text(encoding="utf-8")
    assert "fetch_all_feeds" not in src
    assert "fetch_verified_feeds" in src
    from src.ingest import feeds

    assert hasattr(feeds, "fetch_verified_feeds")


def test_discover_topic_uses_verified_feeds_and_falls_back(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    from src.ingest import feeds as feeds_mod

    calls: list[int] = []

    def fake_fetch(max_age_days: int = 45):
        calls.append(max_age_days)
        return [], ["ftc 403"]

    prompts: list[str] = []

    def fake_json(prompt: str, **kwargs):
        prompts.append(prompt)
        return {"topic": "Fake Toll Texts: 5 Real Traps", "why": "everyone drives"}

    monkeypatch.setattr(feeds_mod, "fetch_verified_feeds", fake_fetch)
    monkeypatch.setattr(gdoc, "_call_gemini_json", fake_json)
    hist = tmp_path / "hist.json"
    hist.write_text(json.dumps({"documentaries": []}), encoding="utf-8")
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    topic = gdoc.discover_topic_from_feeds(history_path=hist, drafts_dir=drafts, api_key="k")
    assert topic == "Fake Toll Texts: 5 Real Traps"
    assert calls == [21]
    assert "RECENT VERIFIED SECURITY HEADLINES" in prompts[0]

    # Feed failure + Gemini failure -> evergreen fallback, never a crash.
    def boom(**_kwargs):
        raise RuntimeError("network down")

    def gemini_down(*_args, **_kwargs):
        raise RuntimeError("gemini down")

    monkeypatch.setattr(feeds_mod, "fetch_verified_feeds", boom)
    monkeypatch.setattr(gdoc, "_call_gemini_json", gemini_down)
    topic2 = gdoc.discover_topic_from_feeds(history_path=hist, drafts_dir=drafts, api_key="k")
    assert topic2 in gdoc.EVERGREEN_TOPICS


def test_parse_json_response_repairs_common_slips() -> None:
    assert gdoc._parse_json_response('```json\n{"a": [1, 2,],}\n```') == {"a": [1, 2]}
    assert gdoc._parse_json_response('noise {"blocks": []} trailing') == {"blocks": []}
    assert gdoc._parse_json_response('[{"x": 1}]') == {"x": 1}


def _shot(text: str, **kw) -> dict:
    base = {"narration_text": text, "set_id": "hacker_den", "camera_move": "whip_pan", "actors": []}
    base.update(kw)
    return base


def test_normalizer_strips_unknown_keys_and_repairs_graphics() -> None:
    raw = {
        "blocks": [
            {
                "mood": "freeze",
                "pause_after_sec": 3.0,
                "narration": "block level text the schema forbids",
                "shots": [
                    {"narration": "Your phone rings.", "set_id": "living_room_night", "camera_move": "orbit_reveal",
                     "actors": [{"role": "victim", "slot": "center", "face": "shocked", "anim": "answering_call",
                                 "accessory": "glasses", "mood": "x"}], "visual_note": "drop me", "hold_sec": 3.5},
                    {"narration_text": "Case file.", "graphic": {"type": "case_file", "title": "The case",
                     "items": ["a", "b", "c", "d"], "item_labels": ["1", "2"], "bogus": 1}},
                    {"narration_text": "Big number.", "graphic": {"type": "stat", "title": "Lost in 2025",
                     "count_to": "$4.2 billion", "source": "https://www.ic3.gov/report"}},
                ],
            }
        ]
    }
    norm = gdoc._normalize_chapter_blocks(raw, source_name="FBI IC3")
    block = norm["blocks"][0]
    assert set(block) == {"mood", "pause_after_sec", "shots"}
    assert block["pause_after_sec"] == 1.0  # freeze beat capped
    s0, s1, s2 = block["shots"]
    assert "narration" not in s0 and "visual_note" not in s0
    assert s0["narration_text"] == "Your phone rings."
    assert s0["actors"][0]["accessory"] is None and "mood" not in s0["actors"][0]
    assert s0["hold_sec"] <= 0.6
    assert s1["graphic"]["type"] == "checklist"  # mismatched labels -> safe checklist
    assert s2["graphic"]["count_to"] == 4.2 and "http" not in s2["graphic"]["source"]


def test_normalizer_splits_oversized_blocks_and_varies_repeated_pose() -> None:
    shots = [
        _shot(f"Line {i}.", actors=[{"role": "scammer", "slot": "center", "face": "smug", "anim": "typing"}])
        for i in range(16)
    ]
    norm = gdoc._normalize_chapter_blocks({"blocks": [{"mood": "tension", "shots": shots}]})
    assert [len(b["shots"]) for b in norm["blocks"]] == [14, 2]
    flat = [s for b in norm["blocks"] for s in b["shots"]]
    keys = [(s["set_id"], s["actors"][0]["anim"]) for s in flat]
    assert all(a != b for a, b in pairwise(keys))


def _valid_chapter_dict(words_per_shot: int = 6, shots: int = 24) -> dict:
    text = " ".join(["word"] * (words_per_shot - 1)) + " it's."
    shot_list = []
    for i in range(shots):
        if i % 6 == 0:
            shot_list.append({"narration_text": text, "graphic": {"type": "headline", "kicker": "FBI - 2025", "title": "Case"}})
        elif i % 6 == 3:
            shot_list.append({"narration_text": text, "graphic": {"type": "flow", "items": ["You", "Link", "Bank"]}})
        else:
            sets = ["hacker_den", "living_room_night", "bank_vault", "gamer_bedroom"]
            anims = ["typing", "idle", "pointing", "staring_at_phone"]
            shot_list.append(
                {
                    "narration_text": text,
                    "set_id": sets[i % 4],
                    "camera_move": "whip_pan",
                    "actors": [{"role": "victim", "slot": "center", "face": "calm", "anim": anims[i % 4]}],
                }
            )
    shot_list[14] = {
        "narration_text": text,
        "graphic": {
            "type": "phone", "phone_template": "sms", "sender": "+1 (415) 555-0193",
            "body": "USPS: package on hold. Update your address:", "url": "usps-help.top", "flag": "sender",
        },
    }
    blocks = [
        {"mood": "investigate", "shots": shot_list[:8]},
        {"mood": "tension", "shots": shot_list[8:14]},
        {"mood": "freeze", "shots": shot_list[14:16]},
        {"mood": "defense", "shots": shot_list[16:]},
    ]
    return {
        "chapter_id": "ch01_test_trap",
        "kind": "trap",
        "chapter_title": "The Test Trap",
        "card_kicker": "TRAP #01",
        "card_subtitle": "A test subtitle here",
        "hud_chapter_label": "TRAP 01 / 05",
        "show_title_card": True,
        "threat_level": 5,
        "threat_label": "ELEVATED",
        "source_name": "FBI IC3",
        "source_url": "https://www.ic3.gov/",
        "verified_facts": ["Fact one is long enough.", "Fact two is long enough.", "Fact three is long enough."],
        "victim_persona": "senior",
        "blocks": blocks,
    }


def test_editorial_check_splits_hard_and_soft_issues() -> None:
    ch = LongformChapter.model_validate(gdoc._normalize_chapter_blocks(_valid_chapter_dict()))
    hard, soft = gdoc._editorial_check_chapter(ch, 100, 400)
    assert hard == []
    assert ch.victim_persona == VictimPersona.SENIOR
    slow = LongformChapter.model_validate(gdoc._normalize_chapter_blocks(_valid_chapter_dict(words_per_shot=20)))
    hard2, soft2 = gdoc._editorial_check_chapter(slow, 100, 800)
    assert hard2 == []
    assert any("exceed" in s for s in soft2)
    _, _, p_min, p_max, hint = gdoc._chapter_spec("trap", 5)
    assert 250 <= p_min < p_max <= 310 and "26-34 shots" in hint
    assert gdoc._chapter_spec("trap", 3)[2] > p_min  # fewer traps -> longer chapters to stay > 8 min


def test_outline_normalization_enforces_ladder_personas_and_sources() -> None:
    chapters = [
        {"chapter_id": "intro", "chapter_title": "Cold open", "source_url": "not a url", "verified_facts": ["x"],
         "victim_persona": "senior", "scammer_persona": "wizard"},
        *[
            {"chapter_id": f"trap_{i}", "chapter_title": f"Trap number {i}", "source_name": "FTC",
             "source_url": f"https://consumer.ftc.gov/{i}", "verified_facts": ["A verified fact sentence."] * 3}
            for i in range(5)
        ],
        {"chapter_id": "ch06_defense", "chapter_title": "Playbook", "verified_facts": []},
    ]
    out = gdoc._normalize_outline(
        {"chapters": chapters, "sources": [], "thumbnail_text": "it wasn't her"}, trap_count=5, topic="Voice clones"
    )
    chs = out["chapters"]
    assert [c["kind"] for c in chs] == ["intro", "trap", "trap", "trap", "trap", "trap", "defense"]
    assert [c["threat_level"] for c in chs[1:6]] == [4, 6, 7, 9, 10]
    assert chs[0]["victim_persona"] == "senior" and chs[0]["scammer_persona"] is None
    assert all(c["source_url"].startswith("https://") and len(c["verified_facts"]) >= 3 for c in chs)
    assert all(c["chapter_id"].startswith(f"ch{i:02d}") for i, c in enumerate(chs))
    assert len(out["sources"]) >= 2 and out["thumbnail_text"] == "IT WASN'T HER"


def test_runtime_estimate_is_speed_aware_and_payload_is_fast() -> None:
    doc = validate_longform_file(DOC_PATH)
    raw = json.loads(DOC_PATH.read_text(encoding="utf-8"))
    raw["narrator"]["kokoro_speed"] = 1.1
    faster = LongformDocumentary.model_validate(raw)
    assert faster.estimated_total_duration_sec() < doc.estimated_total_duration_sec()
    narrator = gdoc._narrator_payload()
    assert narrator["kokoro_speed"] == gdoc.NARRATOR_SPEED >= 1.08
    assert "brisk" in narrator["style_notes"]
    assert gdoc.MIN_ESTIMATED_SEC >= 500 and gdoc.TITLE_CARD_SEC <= 3.2 and gdoc.GEMINI_TIMEOUT_MS >= 240_000


# ---------------------------------------------------------------------------
# Thumbnail
# ---------------------------------------------------------------------------


def test_thumbnail_helpers(tmp_path: Path) -> None:
    assert thumb.wrap_words("DON'T ANSWER THAT CALL") == ["DON'T", "ANSWER THAT", "CALL"]
    assert thumb.fallback_text("How Scammers Clone Your Voice in 3 Seconds") == "SCAMMERS CLONE VOICE"
    assert 64 <= thumb.font_size_for(["IT WASN'T", "HER"]) <= 150
    sb_dir = tmp_path / "sb"
    sb_dir.mkdir()
    sb = {
        "fps": 24,
        "threat_level": 10,
        "global_offset_sec": 100.0,
        "chapter_label": "TRAP 05",
        "shots": [
            {"kind": "card", "start_frame": 0, "frame_count": 72},
            {"kind": "shot", "start_frame": 72, "frame_count": 48, "set_id": "giant_phone_ui", "actors": []},
            {"kind": "shot", "start_frame": 120, "frame_count": 48, "set_id": "bank_vault", "camera_move": "shake_impact",
             "mood": "impact", "actors": [{"role": "victim", "face": "panicked"}]},
        ],
    }
    (sb_dir / "chapter_05.json").write_text(json.dumps(sb), encoding="utf-8")
    t, label, set_id = thumb.pick_frame_time(sb_dir)
    assert set_id == "bank_vault" and label == "TRAP 05"
    assert 100.0 + 120 / 24 < t < 100.0 + 168 / 24
    vf = thumb.build_filter(tmp_path, ["IT WASN'T", "HER"], "5 REAL TRAPS")
    assert "textfile=" in vf and "drawtext" in vf and "'" not in vf
    assert (tmp_path / "thumb_line_0.txt").read_text(encoding="utf-8") == "IT WASN'T"


def test_workflows_autopilot_and_thumbnail_wiring() -> None:
    wf6 = (REPO_ROOT / ".github/workflows/6_draft_longform_documentary.yml").read_text(encoding="utf-8")
    assert 'default: "auto"' in wf6 and "timeout-minutes: 60" in wf6
    assert "steps.alt_guard.outputs.auto_render == 'true'" in wf6
    assert "already drafted today" in wf6
    wf5 = (REPO_ROOT / ".github/workflows/5_render_longform_episode.yml").read_text(encoding="utf-8")
    assert "scripts.make_longform_thumbnail" in wf5 and "--thumbnail out/thumbnail.jpg" in wf5


# ---------------------------------------------------------------------------
# Shorts variety: personas, formats, history, renderer casting & sets
# ---------------------------------------------------------------------------


def test_personas_validate_and_schema_json_in_sync() -> None:
    data = json.loads(SAMPLE.read_text(encoding="utf-8"))
    ep = EpisodeDirector.model_validate(data)
    assert ep.victim_persona == VictimPersona.YOUNG_ADULT
    assert ep.scammer_persona == ScammerPersona.FAKE_COURIER
    bad = dict(data, victim_persona="wizard")
    with pytest.raises(ValidationError):
        EpisodeDirector.model_validate(bad)
    assert check_json_schema(REPO_ROOT / "src/director/director_schema.json")
    assert {"gamer_bedroom", "checkout_counter", "parking_lot_qr", "cyber_ops_center"} <= {s.value for s in SetId}


def test_director_normalizer_keeps_valid_personas_only() -> None:
    norm = gd._normalize_candidate_payload(
        {"description": "x Sources: FTC", "tags": ["a", "b", "c"], "victim_persona": "Senior",
         "scammer_persona": "fake-agent", "authority_persona": "superhero", "shots": []},
        episode_id="2026_12_10_test",
        source_url="https://consumer.ftc.gov/x",
        source_name="FTC",
        published_date="2026-12-10",
        fallback_entity_tags=[],
    )
    assert norm["victim_persona"] == "senior"
    assert norm["scammer_persona"] == "fake_agent"
    assert norm["authority_persona"] is None


def test_story_formats_rotate_and_prompt_drops_legacy_lock(tmp_path: Path) -> None:
    formats = {gd.pick_story_format(f"2026_12_{i:02d}_episode_{i}") for i in range(30)}
    assert len(formats) >= 3
    assert gd.pick_story_format("abc") == gd.pick_story_format("abc")
    drafts = tmp_path / "drafts"
    pub = tmp_path / "published"
    drafts.mkdir()
    pub.mkdir()
    for i in range(4):
        payload = {
            "victim_persona": ["senior", "teen", "senior", "parent"][i],
            "shots": [{"set_id": "giant_phone_ui"}] * 5 + [{"set_id": "living_room_night"}] * 3,
        }
        (pub / f"2026_12_0{i + 1}_ep.json").write_text(json.dumps(payload), encoding="utf-8")
    hist = gd.load_recent_visual_history(drafts, pub)
    assert hist["opening_set"] == "giant_phone_ui"
    assert "giant_phone_ui" in hist["overused_sets"]
    assert "cyber_ops_center" in hist["fresh_sets"]
    assert hist["recent_personas"]["victim"] == ["parent", "senior", "teen"]
    prompt = gd._build_director_prompt(
        {"title": "Fake toll texts", "url": "https://consumer.ftc.gov/x", "source_name": "FTC"},
        episode_id="2026_12_10_fake_toll_texts",
        avoid_opening_set=hist["opening_set"],
        recent_top_sets=hist["top_sets"],
        recent_history=hist,
    )
    assert "victim='glasses' in EVERY victim shot" not in prompt
    for needle in ("victim_persona", "parking_lot_qr", "NARRATIVE FORMAT", "OVERUSED LATELY", "never default to a police arrest"):
        assert needle in prompt


def test_renderer_cast_covers_every_persona_and_new_sets() -> None:
    cast_js = (STAGE_DIR / "cast.js").read_text(encoding="utf-8")
    for enum_cls in (VictimPersona, ScammerPersona, AuthorityPersona):
        for member in enum_cls:
            assert f"{member.value}:" in cast_js, f"cast.js missing persona '{member.value}'"
    for needle in ("buildEpisodeCast", "pickEpisodeGrade", "applyGradeToSet", "resolveAccessory"):
        assert needle in cast_js
    assert "Math.random()" not in cast_js  # renders must stay frame-deterministic
    stage_js = (STAGE_DIR / "stage.js").read_text(encoding="utf-8")
    assert './cast.js"' in stage_js and "applyGradeToSet(miniSet" in stage_js
    chars_js = (STAGE_DIR / "characters.js").read_text(encoding="utf-8")
    assert "function addHair" in chars_js and "function addOutfitExtras" in chars_js
    sets_js = (STAGE_DIR / "sets.js").read_text(encoding="utf-8")
    for sid in ("gamer_bedroom", "checkout_counter", "parking_lot_qr", "cyber_ops_center"):
        assert f'"{sid}"' in sets_js and f"{sid}:" in sets_js
    pkg = json.loads((REPO_ROOT / "renderer/package.json").read_text(encoding="utf-8"))
    assert "cast.js" in pkg["scripts"]["check"]
