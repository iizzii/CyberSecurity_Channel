"""Unit tests for pre-rendered artifact publishing and daily skip-date guards."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.prepare_artifact_publish import build_artifact_metadata, prepare_artifact_publish

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_brand_schedule_skip_dates_are_valid_iso_dates() -> None:
    brand = json.loads((REPO_ROOT / "config/brand.json").read_text(encoding="utf-8"))
    dates = (brand.get("schedule") or {}).get("skip_auto_publish_dates_ist")
    assert isinstance(dates, list)
    assert "2026-12-10" in dates
    for entry in dates:
        assert isinstance(entry, str)
        parts = entry.split("-")
        assert len(parts) == 3 and all(p.isdigit() for p in parts)


def test_prepare_artifact_publish_reconstructs_metadata_from_tts_manifest(tmp_path: Path) -> None:
    ep_id = "2026_12_09_what_social_engineering_attacks_in_2026_ta"
    art = tmp_path / "downloaded" / f"master-{ep_id}-shorts"
    (art / "out" / f"work_{ep_id}" / "audio").mkdir(parents=True)
    (art / "out" / f"{ep_id}_1080p_master.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (art / "out" / f"work_{ep_id}" / "qa_report_1080x1920.json").write_text(
        json.dumps({"passed": True, "checks_passed": 6, "checks_total": 6}),
        encoding="utf-8",
    )
    (art / "out" / f"work_{ep_id}" / "audio" / "mix_report.json").write_text(
        json.dumps({"duration_sec": 47.3, "measured_lufs": -14.11}),
        encoding="utf-8",
    )
    (art / "out" / f"work_{ep_id}" / "audio" / "tts_manifest.json").write_text(
        json.dumps(
            {
                "episode_id": ep_id,
                "shots": [
                    {"shot_id": 1, "raw_text": "One hundred US companies hired deepfake IT workers."},
                    {"shot_id": 2, "raw_text": "Verify every remote hire on live video before granting access."},
                    {"shot_id": 3, "raw_text": "and that is how"},
                ],
            }
        ),
        encoding="utf-8",
    )

    out_dir = tmp_path / "out"
    res = prepare_artifact_publish(
        artifact_dir=tmp_path / "downloaded",
        out_dir=out_dir,
        drafts_dir=tmp_path / "drafts",
        published_dir=tmp_path / "published",
        brand_path=REPO_ROOT / "config/brand.json",
        override={
            "title": "100 US Companies Hired Deepfake IT Workers Stole $5M!",
            "source_name": "BleepingComputer",
            "source_url": "https://www.bleepingcomputer.com/news/security/what-social-engineering-attacks-in-2026-taught-us-about-identity-security",
            "pinned_comment": "Could you spot a live AI deepfake on a video call? Yes or No",
            "tags": ["deepfake scam", "social engineering", "cybersecurity"],
            "entity_tags": ["deepfake", "social_engineering"],
        },
    )

    assert res["episode_id"] == ep_id
    assert res["is_full_storyboard"] is False
    assert res["from_drafts"] is False
    assert res["width"] == 1080 and res["height"] == 1920
    assert Path(res["mp4_path"]).is_file()
    assert Path(res["qa_path"]).is_file()
    assert (out_dir / f"work_{ep_id}" / "audio" / "mix_report.json").is_file()

    meta = json.loads(Path(res["json_path"]).read_text(encoding="utf-8"))
    assert meta["title"] == "100 US Companies Hired Deepfake IT Workers Stole $5M!"
    assert "Sources: BleepingComputer" in meta["description"]
    assert "and that is how" not in meta["description"]
    assert "One hundred US companies hired deepfake IT workers." in meta["description"]


def test_prepare_artifact_publish_prefers_bundled_full_storyboard(tmp_path: Path) -> None:
    ep_id = "2026_12_10_bundled_story_test"
    art = tmp_path / "downloaded" / f"master-{ep_id}-shorts"
    (art / "out").mkdir(parents=True)
    (art / "drafts").mkdir(parents=True)
    (art / "out" / f"{ep_id}_1080p_master.mp4").write_bytes(b"\x00\x00\x00\x18ftypmp42")
    (art / "drafts" / f"{ep_id}.json").write_text(
        json.dumps(
            {
                "episode_id": ep_id,
                "title": "Fake Bank Alert Drained Accounts In Seconds!",
                "description": "Scammers spoof bank alerts. Sources: FTC",
                "shots": [{"shot_id": 1, "narration_text": "Watch out."}],
            }
        ),
        encoding="utf-8",
    )

    res = prepare_artifact_publish(
        artifact_dir=tmp_path / "downloaded",
        out_dir=tmp_path / "out",
        drafts_dir=tmp_path / "drafts",
        published_dir=tmp_path / "published",
        brand_path=REPO_ROOT / "config/brand.json",
    )

    assert res["is_full_storyboard"] is True
    assert Path(res["json_path"]).is_file()


def test_build_artifact_metadata_requires_title_and_rejects_banned_terms() -> None:
    with pytest.raises(ValueError, match="title"):
        build_artifact_metadata(
            episode_id="2026_12_10_missing_title",
            manifest=None,
            override={},
            brand_path=REPO_ROOT / "config/brand.json",
        )

    with pytest.raises(ValueError, match="banned terms"):
        build_artifact_metadata(
            episode_id="2026_12_10_bad_desc",
            manifest=None,
            override={
                "title": "Real Scam Alert Exposed Fast!",
                "description": "Read more at https://example.com right now. Sources: FTC",
            },
            brand_path=REPO_ROOT / "config/brand.json",
        )
