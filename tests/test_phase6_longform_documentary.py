"""Phase 6 unit tests: >8-minute 16:9 YouTube documentary schema, 16:9 captions/QA & thumbnail upload."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.render_longform_episode import build_longform_youtube_metadata
from src.audio.captions import WordTiming, align_shot_words, build_kinetic_chunks, render_ass_text
from src.director.longform_schema import validate_longform_file
from src.publish import youtube_upload
from src.publish.youtube_upload import build_youtube_metadata, upload_thumbnail
from src.qa.validator import check_director_schema, check_safe_zones

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_longform_documentary_screenplay_validates_and_exceeds_8_minutes(tmp_path: Path) -> None:
    doc_path = REPO_ROOT / "longform_drafts/2026_12_05_how_hackers_bypass_2fa_5_real_traps.json"
    assert doc_path.is_file()

    doc = validate_longform_file(doc_path)
    assert len(doc.chapters) == 7
    assert doc.total_shot_count() >= 110
    assert doc.total_word_count() >= 1350
    est_sec = doc.estimated_total_duration_sec()
    assert est_sec >= 485.0, f"Expected >8 min (>= 485s) documentary, got {est_sec}s"

    # Thumbnail asset must exist and stay well under YouTube's 2 MiB hard limit
    assert doc.thumbnail_path is not None
    thumb = REPO_ROOT / doc.thumbnail_path
    assert thumb.is_file()
    assert 10_000 <= thumb.stat().st_size <= 2 * 1024 * 1024

    # Verify every single chapter passes strict EpisodeDirector + semantic QA guardrails
    all_sets: set[str] = set()
    for ch in doc.chapters:
        ep_payload = ch.to_episode_storyboard(doc)
        ep_file = tmp_path / f"{ch.chapter_id}.json"
        ep_file.write_text(json.dumps(ep_payload), encoding="utf-8")
        res, _ = check_director_schema(ep_file)
        assert res.passed, f"Chapter {ch.chapter_id} failed semantic QA: {res.detail}"
        for shot in ch.shots:
            all_sets.add(shot.set_id.value)

    assert len(all_sets) >= 10, f"Expected broad 3D set variety across documentary, got {sorted(all_sets)}"


def test_landscape_16x9_captions_and_safe_zone_validator(tmp_path: Path) -> None:
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    safe_zone = brand["video"]["safe_zone_9x16"]

    w1 = align_shot_words(
        "Modern hackers walk straight past your six-digit code using five real traps.",
        [
            ("Modern", 0.0, 0.35),
            ("hackers", 0.35, 0.7),
            ("walk", 0.7, 1.0),
            ("straight", 1.0, 1.35),
            ("past", 1.35, 1.65),
        ],
        shot_id=1,
        shot_start=0.0,
        shot_end=4.2,
    )
    chunks = build_kinetic_chunks(
        w1,
        safe_zone,
        total_duration_sec=4.3,
        width=1920,
        height=1080,
    )
    assert len(chunks) >= 3
    for idx, ch in enumerate(chunks):
        assert 1 <= len(ch.words) <= 5
        assert ch.pos_x_1080 == 960
        assert 880 <= ch.pos_y_1080 <= 970
        assert ch.bbox_1080["left"] >= 80
        assert ch.bbox_1080["right"] <= 1840
        assert ch.bbox_1080["bottom"] <= 1020
        if idx < len(chunks) - 1:
            assert round(chunks[idx + 1].start - ch.end, 4) >= 0.02

    ass_text = render_ass_text(chunks, width=1920, height=1080)
    assert "PlayResX: 1920" in ass_text
    assert "PlayResY: 1080" in ass_text
    assert r"\pos(960," in ass_text

    cap_json = tmp_path / "captions_16x9.json"
    cap_json.write_text(
        json.dumps(
            {
                "aspect_mode": "16x9",
                "chunks": [
                    {
                        "index": c.index,
                        "shot_id": c.shot_id,
                        "text": c.text,
                        "start": c.start,
                        "end": c.end,
                        "bbox_1080": c.bbox_1080,
                    }
                    for c in chunks
                ],
            }
        ),
        encoding="utf-8",
    )
    ass_path = tmp_path / "captions_1920x1080.ass"
    ass_path.write_text(ass_text, encoding="utf-8")

    res = check_safe_zones(brand, cap_json, ass_path)
    assert res.passed, f"Expected 16:9 captions to pass safe-zone check: {res.detail}"

    # Verify landscape check catches out-of-bounds bottom placement
    bad_json = tmp_path / "bad_16x9.json"
    bad_json.write_text(
        json.dumps(
            {
                "aspect_mode": "16x9",
                "chunks": [
                    {
                        "index": 1,
                        "shot_id": 1,
                        "text": "Too low",
                        "start": 0.0,
                        "end": 1.0,
                        "bbox_1080": {"left": 800, "right": 1120, "top": 980, "bottom": 1060},
                    }
                ],
            }
        ),
        encoding="utf-8",
    )
    bad_res = check_safe_zones(brand, bad_json, None)
    assert not bad_res.passed


def test_longform_metadata_timestamps_and_youtube_payload() -> None:
    doc = validate_longform_file(
        REPO_ROOT / "longform_drafts/2026_12_05_how_hackers_bypass_2fa_5_real_traps.json"
    )
    entries = []
    for idx, ch in enumerate(doc.chapters):
        entries.append(
            {
                "index": idx,
                "chapter_num": ch.chapter_num,
                "chapter_id": ch.chapter_id,
                "chapter_title": ch.chapter_title,
                "card_kicker": ch.card_kicker,
                "show_title_card": ch.show_title_card,
                "card_duration_sec": 3.5 if ch.show_title_card else 0.0,
                "chapter_duration_sec": 75.0,
                "outro_duration_sec": 5.0 if idx == len(doc.chapters) - 1 else 0.0,
            }
        )
    meta = build_longform_youtube_metadata(doc, entries, measured_lufs=-14.05)
    assert meta["chapters"][0].startswith("00:00 ")
    assert meta["chapters"][1].startswith("01:15 TRAP #01:")
    assert meta["total_duration_sec"] == 551.0
    assert "Chapters:\n00:00 " in meta["description"]
    assert "Sources:" in meta["description"]
    assert "http://" not in meta["description"] and "https://" not in meta["description"]

    yt_payload = build_youtube_metadata(meta, privacy_status="public", allow_long_title=True)
    assert yt_payload["snippet"]["title"] == doc.title
    assert "#trapblock" in yt_payload["snippet"]["description"].lower()
    assert "#shorts" not in yt_payload["snippet"]["description"].lower()
    assert "00:00 " in yt_payload["snippet"]["description"]


def test_youtube_thumbnail_upload_validation_and_mocked_post(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    jpg = tmp_path / "thumb.jpg"
    jpg.write_bytes(b"\xff\xd8\xff\xe0" + b"\x00" * 128)

    bad_ext = tmp_path / "thumb.gif"
    bad_ext.write_bytes(b"GIF89a")
    with pytest.raises(ValueError, match="Unsupported thumbnail extension"):
        upload_thumbnail("vid123", bad_ext, access_token="TOK_SECRET_999")

    too_big = tmp_path / "huge.jpg"
    too_big.write_bytes(b"\xff" * (2 * 1024 * 1024 + 10))
    with pytest.raises(ValueError, match="Thumbnail size"):
        upload_thumbnail("vid123", too_big, access_token="TOK_SECRET_999")

    seen: dict[str, object] = {}

    class _Resp:
        def __init__(self, code: int, text: str) -> None:
            self.status_code = code
            self.text = text

    def fake_post(
        url: str,
        params: dict[str, str] | None = None,
        headers: dict[str, str] | None = None,
        data: bytes | None = None,
        timeout: float = 0,
    ) -> _Resp:
        seen["url"] = url
        seen["params"] = params
        seen["headers"] = headers
        seen["len"] = len(data or b"")
        return _Resp(200, '{"items":[]}')

    monkeypatch.setattr(youtube_upload.requests, "post", fake_post)
    assert upload_thumbnail("vid123", jpg, access_token="TOK_SECRET_999") is True
    assert seen["url"] == youtube_upload.YOUTUBE_THUMBNAIL_URL
    assert seen["params"] == {"videoId": "vid123", "uploadType": "media"}
    assert seen["headers"]["Content-Type"] == "image/jpeg"
    assert seen["len"] == jpg.stat().st_size

    # Verify non-fatal graceful return on HTTP 403
    monkeypatch.setattr(youtube_upload.requests, "post", lambda *a, **k: _Resp(403, "Forbidden TOK_SECRET_999"))
    assert upload_thumbnail("vid123", jpg, access_token="TOK_SECRET_999") is False


def test_longform_workflow_present() -> None:
    wf = REPO_ROOT / ".github/workflows/5_render_longform_episode.yml"
    assert wf.is_file()
    text = wf.read_text(encoding="utf-8")
    assert "render-chapter" in text
    assert "assemble-and-publish" in text
    assert "--thumbnail" in text

    # Also validate WordTiming import sanity for 16:9 edge case
    wt = [WordTiming(word="2FA", start=0.1, end=0.5, shot_id=1)]
    chunks = build_kinetic_chunks(wt, {}, total_duration_sec=1.0, width=1920, height=1080)
    assert len(chunks) == 1
    assert chunks[0].pos_x_1080 == 960
