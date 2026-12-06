"""Phase 6 unit tests: v2 (schema 2.x) 16:9 YouTube documentary engine.

Covers the creator-audit fixes: escalating threat meter, short spoiler-free intro, natural
contractions, evidence graphics, frame-exact timeline/storyboards, cue-based score, closed
captions, Gemini style-leak detection, YouTube chapter metadata and caption upload.
"""

from __future__ import annotations

import copy
import json
import math
import re
from itertools import pairwise
from pathlib import Path

import numpy as np
import pytest
from pydantic import ValidationError

from scripts.render_longform_episode import build_chapter_lines, build_longform_youtube_metadata
from src.audio.captions import WordTiming, align_shot_words, build_kinetic_chunks, render_ass_text
from src.director.longform_schema import LongformDocumentary, validate_longform_file
from src.longform.narration import (
    SR,
    ChapterNarration,
    ShotTiming,
    align_tokens,
    build_gemini_prompt,
    gemini_spoken,
    upsample_to_48k,
)
from src.longform.score import CUE_KINDS, CueSpec, merge_adjacent_cues, render_cue, render_score
from src.longform.timeline import (
    build_srt,
    build_storyboards,
    build_timeline,
    caption_cues,
    fast_voice_compress,
    samples_per_frame,
)
from src.publish import youtube_upload
from src.publish.youtube_upload import build_youtube_metadata, upload_captions, upload_thumbnail
from src.qa.validator import check_safe_zones

REPO_ROOT = Path(__file__).resolve().parent.parent
DOC_PATH = REPO_ROOT / "longform_drafts/2026_12_06_how_hackers_bypass_2fa_v2.json"


@pytest.fixture(scope="module")
def doc() -> LongformDocumentary:
    assert DOC_PATH.is_file(), f"Missing v2 documentary: {DOC_PATH}"
    return validate_longform_file(DOC_PATH)


@pytest.fixture(scope="module")
def raw_doc() -> dict:
    return json.loads(DOC_PATH.read_text(encoding="utf-8"))


def _fake_narrations(doc: LongformDocumentary, shot_sec: float = 1.5) -> list[ChapterNarration]:
    out: list[ChapterNarration] = []
    for chapter in doc.chapters:
        timings: list[ShotTiming] = []
        cursor = 0.0
        idx = 0
        for b_idx, block in enumerate(chapter.blocks):
            for shot in block.shots:
                dur = shot_sec + shot.hold_sec
                speech = (cursor + 0.1, cursor + shot_sec - 0.1) if shot.narration_text.strip() else (None, None)
                timings.append(ShotTiming(idx, b_idx, shot.narration_text, cursor, cursor + dur, *speech))
                cursor += dur
                idx += 1
        n = int(round(cursor * SR))
        t = np.arange(n) / SR
        audio = (0.1 * np.sin(2 * math.pi * 180.0 * t)).astype(np.float32)
        out.append(ChapterNarration(audio, timings, "kokoro", "am_michael", None, 1.0))
    return out


# ---------------------------------------------------------------------------
# Screenplay contract (audit fixes)
# ---------------------------------------------------------------------------


def test_v2_documentary_structure_and_audit_fixes(doc: LongformDocumentary) -> None:
    assert doc.schema_version.startswith("2.")
    kinds = [c.kind for c in doc.chapters]
    assert kinds[0] == "intro" and kinds[-1] == "defense"
    assert kinds.count("trap") == 5

    # Spoiler-free short intro (hits Trap 1 by ~25s)
    intro = doc.chapters[0]
    assert intro.word_count() <= 70
    assert not intro.show_title_card

    # Threat meter escalates from <= 5 up to 10
    levels = [c.threat_level for c in doc.chapters if c.kind == "trap"]
    assert levels == sorted(levels)
    assert levels[0] <= 5 and levels[-1] == 10

    # Natural contractions, no stiff "Let us"
    all_text = " ".join(s.narration_text for c in doc.chapters for s in c.all_shots())
    assert not re.search(r"\blet us\b", all_text, re.IGNORECASE)
    assert "'" in all_text or "’" in all_text  # contractions present

    # Real-world evidence graphics anchor every trap
    for ch in doc.chapters:
        if ch.kind == "trap":
            types = {s.graphic.type.value for s in ch.all_shots() if s.graphic is not None}
            assert len(types) >= 2, f"{ch.chapter_id} needs varied evidence graphics, got {types}"

    est = doc.estimated_total_duration_sec()
    assert est >= 485.0, f"Expected > 8 min, got {est}s"
    assert doc.thumbnail_path and (REPO_ROOT / doc.thumbnail_path).is_file()


def test_schema_rejects_audit_regressions(raw_doc: dict) -> None:
    bad = copy.deepcopy(raw_doc)
    bad["chapters"][1]["blocks"][0]["shots"][0]["narration_text"] = "Let us start with the call."
    with pytest.raises(ValidationError, match="Let's"):
        LongformDocumentary.model_validate(bad)

    bad = copy.deepcopy(raw_doc)
    traps = [c for c in bad["chapters"] if c["kind"] == "trap"]
    traps[-1]["threat_level"] = 1
    with pytest.raises(ValidationError, match="escalate"):
        LongformDocumentary.model_validate(bad)

    bad = copy.deepcopy(raw_doc)
    trap = next(c for c in bad["chapters"] if c["kind"] == "trap")
    for block in trap["blocks"]:
        block["shots"] = [s for s in block["shots"] if s.get("graphic") is None]
    trap["blocks"] = [b for b in trap["blocks"] if b["shots"]]
    with pytest.raises(ValidationError):
        LongformDocumentary.model_validate(bad)


# ---------------------------------------------------------------------------
# Timeline / storyboards / captions
# ---------------------------------------------------------------------------


@pytest.mark.parametrize("fps", [24, 30])
def test_frame_exact_timeline_and_storyboards(doc: LongformDocumentary, fps: int) -> None:
    spf = samples_per_frame(fps)
    segments, voice = build_timeline(doc, _fake_narrations(doc), fps)
    assert voice.shape[0] == segments[-1].end
    assert voice.shape[0] % spf == 0
    for a, b in pairwise(segments):
        assert a.end == b.start
    storyboards = build_storyboards(doc, segments, fps)
    assert len(storyboards) == len(doc.chapters)
    total_frames = 0
    for seg, sb in zip(segments, storyboards, strict=True):
        assert sb["storyboard_schema"] == "longform-2" and sb["longform"] is True
        assert sb["total_frames"] == seg.frame_count(fps)
        assert sum(s["frame_count"] for s in sb["shots"]) == sb["total_frames"]
        for s in sb["shots"]:
            assert (s["graphic"] is None) != (s["set_id"] is None)
            assert s["hud_label"] is None
        total_frames += sb["total_frames"]
        assert 0.0 <= sb["global_offset_sec"] < sb["documentary_total_sec"]
    assert total_frames * spf == voice.shape[0]

    first_trap = storyboards[1]
    assert first_trap["shots"][0]["graphic"]["type"] == "title_card"
    assert first_trap["shots"][0]["graphic"]["threat_to"] == doc.chapters[1].threat_level
    assert storyboards[0]["shots"][0]["kind"] == "shot"  # intro has no title card
    assert storyboards[-1]["shots"][-1]["graphic"]["type"] == "end_screen"


def test_closed_captions_srt(doc: LongformDocumentary) -> None:
    segments, _ = build_timeline(doc, _fake_narrations(doc), 24)
    cues = caption_cues(segments)
    assert len(cues) >= doc.total_shot_count() * 0.5
    for (s0, e0, text), (s1, _e1, _t) in pairwise(cues):
        assert e0 > s0 and s1 >= e0 - 1e-6
        assert len(text) <= 84
    srt = build_srt(cues)
    assert srt.startswith("1\n00:00:")
    assert "-->" in srt


# ---------------------------------------------------------------------------
# Score, mix helpers and narration alignment
# ---------------------------------------------------------------------------


def test_score_cues_render_finite_and_exact_length() -> None:
    n = int(2.5 * SR)
    for kind in sorted(CUE_KINDS):
        audio = render_cue(kind, n, seed=7)
        assert audio.shape == (n, 2), kind
        assert np.isfinite(audio).all(), kind
        assert float(np.max(np.abs(audio))) <= 0.9, kind
    a = render_cue("tension", n, seed=3)
    b = render_cue("tension", n, seed=3)
    assert np.array_equal(a, b)  # deterministic

    merged = merge_adjacent_cues([CueSpec("defense", 0, 100, 1), CueSpec("defense", 100, 200, 2), CueSpec("card", 200, 300, 3)])
    assert [(c.kind, c.start, c.end) for c in merged] == [("defense", 0, 200), ("card", 200, 300)]

    total = int(6 * SR)
    score = render_score(
        [CueSpec("investigate", 0, int(2 * SR), 1), CueSpec("silence", int(2 * SR), int(3 * SR), 2),
         CueSpec("defense", int(3 * SR), total, 3)],
        total,
        riser_ends=[int(2 * SR)],
    )
    assert score.shape == (total, 2) and score.dtype == np.float32
    silence_rms = float(np.sqrt(np.mean(score[int(2.2 * SR) : int(2.9 * SR)] ** 2)))
    defense_rms = float(np.sqrt(np.mean(score[int(4 * SR) : int(5.5 * SR)] ** 2)))
    assert silence_rms < defense_rms * 0.1  # the "Freeze!" drop is a real tension drop


def test_voice_helpers() -> None:
    x = (0.8 * np.sin(np.linspace(0, 200 * math.pi, SR))).astype(np.float32)
    y = fast_voice_compress(x)
    assert y.shape == x.shape and float(np.max(np.abs(y))) < float(np.max(np.abs(x)))
    up = upsample_to_48k(np.zeros(24000, dtype=np.float32), 24000)
    assert up.shape[0] == 48000


def test_gemini_prompt_and_leak_detection(doc: LongformDocumentary) -> None:
    prompt = build_gemini_prompt(doc.narrator.style_notes, doc.chapters[1], ["Hello there.", "Second paragraph."])
    assert "#### TRANSCRIPT\nHello there.\n\nSecond paragraph." in prompt
    assert gemini_spoken("Lapsus$ used AiTM kits.") == "Lapsus used adversary-in-the-middle kits."

    tokens = "You did everything right".split()
    leaked = [(w, i * 0.3, i * 0.3 + 0.25) for i, w in enumerate("Narrate this in a calm voice You did everything right".split())]
    spans, stats = align_tokens(tokens, leaked, total_sec=4.0)
    assert stats["leading_extra_words"] >= 3
    assert stats["coverage"] == 1.0
    assert spans[0][0] == pytest.approx(leaked[6][1])


# ---------------------------------------------------------------------------
# Metadata, publishing
# ---------------------------------------------------------------------------


def test_longform_metadata_chapters_and_youtube_payload(doc: LongformDocumentary) -> None:
    starts = [0.0, 24.0, 120.0, 210.0, 305.0, 400.0, 520.0]
    lines = build_chapter_lines(doc, starts)
    assert lines[0].startswith("00:00 ")
    assert lines[1].startswith("00:24 ")
    meta = build_longform_youtube_metadata(doc, starts, total_duration_sec=640.0, measured_lufs=-14.02)
    assert "Chapters:\n00:00 " in meta["description"]
    assert meta["description"].index("Chapters:") < meta["description"].index("Sources:")
    assert "http://" not in meta["description"] and "https://" not in meta["description"]
    assert meta["threat_level"] == 10

    payload = build_youtube_metadata(meta, privacy_status="unlisted", allow_long_title=True)
    assert payload["snippet"]["title"] == doc.title
    assert payload["status"]["privacyStatus"] == "unlisted"
    assert "#shorts" not in payload["snippet"]["description"].lower()


class _Resp:
    def __init__(self, code: int, text: str, body: dict | None = None) -> None:
        self.status_code = code
        self.text = text
        self._body = body or {}

    def json(self) -> dict:
        return self._body


def test_thumbnail_and_caption_upload_mocked(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    jpg = tmp_path / "thumb.jpg"
    jpg.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 128)
    bad = tmp_path / "thumb.gif"
    bad.write_bytes(b"GIF89a")
    with pytest.raises(ValueError, match="Unsupported thumbnail extension"):
        upload_thumbnail("vid123", bad, access_token="TOK_SECRET_999")

    monkeypatch.setattr(youtube_upload.requests, "post", lambda *a, **k: _Resp(200, "{}"))
    assert upload_thumbnail("vid123", jpg, access_token="TOK_SECRET_999") is True
    monkeypatch.setattr(youtube_upload.requests, "post", lambda *a, **k: _Resp(403, "Forbidden TOK_SECRET_999"))
    assert upload_thumbnail("vid123", jpg, access_token="TOK_SECRET_999") is False

    srt = tmp_path / "captions.srt"
    srt.write_text("1\n00:00:00,000 --> 00:00:01,000\nHello.\n", encoding="utf-8")
    seen: dict = {}

    def fake_post(url: str, params=None, headers=None, data=None, timeout=0):  # type: ignore[no-untyped-def]
        seen.update(url=url, params=params, headers=headers, data=data)
        return _Resp(200, "{}", {"id": "cap1"})

    monkeypatch.setattr(youtube_upload.requests, "post", fake_post)
    assert upload_captions("vid123", srt, access_token="TOK") == "cap1"
    assert seen["url"] == youtube_upload.YOUTUBE_CAPTIONS_URL
    assert seen["params"]["uploadType"] == "multipart"
    assert seen["headers"]["Content-Type"].startswith("multipart/related; boundary=")
    assert b'"videoId": "vid123"' in seen["data"] and b"Hello." in seen["data"]

    monkeypatch.setattr(youtube_upload.requests, "post", lambda *a, **k: _Resp(403, "nope"))
    assert upload_captions("vid123", srt, access_token="TOK") is None


def test_landscape_16x9_captions_safe_zone(tmp_path: Path) -> None:
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    words = align_shot_words(
        "Modern hackers walk straight past your six-digit code.",
        [("Modern", 0.0, 0.35), ("hackers", 0.35, 0.7), ("walk", 0.7, 1.0)],
        shot_id=1,
        shot_start=0.0,
        shot_end=3.2,
    )
    chunks = build_kinetic_chunks(words, brand["video"]["safe_zone_9x16"], total_duration_sec=3.3, width=1920, height=1080)
    assert chunks and all(c.pos_x_1080 == 960 for c in chunks)
    ass = render_ass_text(chunks, width=1920, height=1080)
    assert "PlayResX: 1920" in ass
    cap_json = tmp_path / "cap.json"
    cap_json.write_text(
        json.dumps({"aspect_mode": "16x9", "chunks": [{"index": c.index, "shot_id": c.shot_id, "text": c.text,
                    "start": c.start, "end": c.end, "bbox_1080": c.bbox_1080} for c in chunks]}),
        encoding="utf-8",
    )
    assert check_safe_zones(brand, cap_json, None).passed
    wt = [WordTiming(word="2FA", start=0.1, end=0.5, shot_id=1)]
    assert len(build_kinetic_chunks(wt, {}, total_duration_sec=1.0, width=1920, height=1080)) == 1


def test_longform_workflow_v2_present() -> None:
    text = (REPO_ROOT / ".github/workflows/5_render_longform_episode.yml").read_text(encoding="utf-8")
    for needle in ("narrate", "render-chapter", "assemble", "--captions", "GEMINI_API_KEY", "artifact-url"):
        assert needle in text
    draft_wf = (REPO_ROOT / ".github/workflows/6_draft_longform_documentary.yml").read_text(encoding="utf-8")
    for needle in ("src.longform.generate_documentary", "longform_schema --validate", "5_render_longform_episode.yml"):
        assert needle in draft_wf
    pkg = json.loads((REPO_ROOT / "renderer/package.json").read_text(encoding="utf-8"))
    assert "graphics.js" in pkg["scripts"]["check"]


def test_autonomous_generator_normalizer() -> None:
    from src.longform.generate_documentary import _normalize_chapter_blocks, _slugify

    assert _slugify("How Hackers Bypass 2FA (5 Traps)!") == "how_hackers_bypass_2fa_5_traps"
    raw_ch = {
        "blocks": [
            {
                "mood": "tension",
                "pause_after_sec": 9.9,
                "shots": [
                    {
                        "narration_text": "Let us see https://evil.test in action.",
                        "set_id": "giant_phone_ui",
                        "camera_move": "phone_close_up",
                        "actors": [{"role": "victim", "slot": "center", "face": "calm", "anim": "idle"}],
                        "screen_ui": None,
                        "props": [],
                    },
                    {
                        "narration_text": "Flow diagram check.",
                        "extra_llm_field": "drop me",
                        "set_id": "hacker_den",
                        "actors": [{"role": "scammer", "slot": "left", "face": "smug", "anim": "typing"}],
                        "graphic": {
                            "type": "flow",
                            "items": ["Victim", "Proxy", "Bank"],
                            "item_icons": ["user", "bogus_icon", "bank"],
                            "attacker_index": 9,
                        },
                    },
                    {
                        "narration": "Third shot uses alias key.",
                        "set_id": "living_room_night",
                        "actors": [{"role": "victim", "slot": "center", "face": "worried", "anim": "idle"}],
                    },
                    {
                        "narration": "Fourth shot would repeat set+pose without fix.",
                        "set_id": "living_room_night",
                        "actors": [{"role": "victim", "slot": "center", "face": "worried", "anim": "idle"}],
                    },
                ],
            }
        ]
    }
    norm = _normalize_chapter_blocks(raw_ch)
    s0, s1, s2, s3 = norm["blocks"][0]["shots"]
    assert norm["blocks"][0]["pause_after_sec"] == 2.5
    assert s0["narration_text"].startswith("Let's see") and "http" not in s0["narration_text"]
    assert s0["actors"] == [] and s0["camera_move"] == "dramatic_zoom"
    assert s1["set_id"] is None and s1["actors"] == [] and "extra_llm_field" not in s1
    assert s1["graphic"]["item_icons"] == ["user", "globe", "bank"]
    assert s1["graphic"]["attacker_index"] == 2
    assert s2["narration_text"] == "Third shot uses alias key."
    assert s3["actors"][0]["anim"] != s2["actors"][0]["anim"]


def test_discover_topic_alternates_news_and_evergreen(tmp_path: Path, monkeypatch) -> None:
    from src.ingest import feeds as feeds_mod
    from src.longform import generate_documentary as gd

    hist = tmp_path / "compilations_history.json"
    drafts = tmp_path / "longform_drafts"
    drafts.mkdir()

    prompts_seen: list[str] = []
    monkeypatch.setattr(feeds_mod, "fetch_verified_feeds", lambda max_age_days=21: ([], []))

    def fake_gemini(prompt: str, **kwargs):
        prompts_seen.append(prompt)
        return '{"topic": "Mock Selected Topic", "why": "test"}', "mock", []

    monkeypatch.setattr(gd, "_call_gemini", fake_gemini)

    # 0 covered -> trending news mode
    hist.write_text('{"documentaries": []}', encoding="utf-8")
    gd.discover_topic_from_feeds(history_path=hist, drafts_dir=drafts, api_key="k")
    assert "RECENT PRIMARY SECURITY HEADLINES" in prompts_seen[-1]

    # 1 covered -> evergreen mode
    hist.write_text('{"documentaries": [{"title": "Doc 1"}]}', encoding="utf-8")
    gd.discover_topic_from_feeds(history_path=hist, drafts_dir=drafts, api_key="k")
    assert "HIGH-SEARCH EVERGREEN CANDIDATES" in prompts_seen[-1]

