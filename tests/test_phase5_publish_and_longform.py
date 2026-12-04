"""Phase 5 unit tests: YouTube/Instagram publisher validation, secret redaction, IG cleanup & long-form chapters."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts.compile_longform import (
    build_chapter_metadata,
    format_timestamp,
    select_compilation_episodes,
)
from src.publish import instagram_upload
from src.publish.instagram_upload import build_instagram_caption, publish_reel_with_staging
from src.publish.youtube_upload import (
    _assert_google_https,
    build_youtube_metadata,
    redact_secrets,
)

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_youtube_metadata_validation_and_secret_redaction() -> None:
    sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    meta = build_youtube_metadata(sample, privacy_status="unlisted")
    assert meta["snippet"]["title"] == sample["title"]
    assert meta["status"]["privacyStatus"] == "unlisted"
    assert meta["status"]["selfDeclaredMadeForKids"] is False
    assert all("shorts" not in t.lower() for t in meta["snippet"]["tags"])
    assert any(t.lower() == "trapblock" for t in meta["snippet"]["tags"])
    assert "#trapblock" in meta["snippet"]["description"].lower()
    assert "#shorts" not in meta["snippet"]["description"].lower()

    bad = dict(sample)
    bad["description"] = "Check https://evil.example for details. Sources: FTC"
    with pytest.raises(ValueError, match="banned terms"):
        build_youtube_metadata(bad)

    with pytest.raises(ValueError, match="insecure"):
        _assert_google_https("http://www.googleapis.com/upload")
    with pytest.raises(ValueError, match="non-Google"):
        _assert_google_https("https://evil.example.com/upload")
    _assert_google_https("https://www.googleapis.com/upload/youtube/v3/videos?upload_id=abc")

    redacted = redact_secrets("token=ya29.super_secret_token failed", "ya29.super_secret_token")
    assert "super_secret_token" not in redacted
    assert "***REDACTED***" in redacted


def test_instagram_caption_and_guaranteed_release_cleanup_on_error(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    cap = build_instagram_caption(sample)
    assert sample["title"] in cap
    assert "Sources:" in cap
    assert "@trapblockhq" in cap
    assert "#trapblock" in cap
    assert "#shorts" not in cap.lower()
    assert cap.count("#") <= 5
    assert len(cap) <= 2200

    fake_mp4 = tmp_path / "reel.mp4"
    fake_mp4.write_bytes(b"ftypmp42")

    deleted: list[tuple[str, int | None, str]] = []

    def fake_create(repo: str, tag: str, path: Path, token: str) -> tuple[int, str]:
        return 999, f"https://github.com/{repo}/releases/download/{tag}/{path.name}"

    def fake_delete(repo: str, rel_id: int | None, tag: str, token: str) -> None:
        deleted.append((repo, rel_id, tag))

    def fake_container(*args: object, **kwargs: object) -> str:
        raise RuntimeError("Simulated Graph API outage")

    monkeypatch.setattr(instagram_upload, "_create_temp_github_release", fake_create)
    monkeypatch.setattr(instagram_upload, "_delete_temp_github_release", fake_delete)
    monkeypatch.setattr(instagram_upload, "_create_ig_reel_container", fake_container)

    with pytest.raises(RuntimeError, match="Simulated Graph API outage"):
        publish_reel_with_staging(
            video_path=fake_mp4,
            episode=sample,
            ig_user_id="17841400000000001",
            access_token="IG_TEST_TOKEN_SECRET",
            github_repo="iizzii/CyberSecurity_Channel",
            github_token="GH_TEST_TOKEN_SECRET",
        )

    assert len(deleted) == 1, "Temporary GitHub Release MUST be deleted even when IG upload fails."
    assert deleted[0][0] == "iizzii/CyberSecurity_Channel"
    assert deleted[0][1] == 999
    assert deleted[0][2].startswith("tmp-ig-")


def test_longform_chapter_timestamps_and_episode_selection(tmp_path: Path) -> None:
    assert format_timestamp(0) == "00:00"
    assert format_timestamp(65.2) == "01:05"
    assert format_timestamp(3661) == "1:01:01"

    pub = tmp_path / "published"
    pub.mkdir()
    for name in ("2026_12_01_case_one", "2026_12_02_case_two", "2026_12_03_case_three"):
        (pub / f"{name}.json").write_text("{}", encoding="utf-8")

    hist = tmp_path / "compilations_history.json"
    hist.write_text(
        json.dumps({"compilations": [{"episode_ids": ["2026_12_01_case_one"]}]}),
        encoding="utf-8",
    )
    selected = select_compilation_episodes(pub, hist, max_episodes=10)
    assert [p.stem for p in selected] == ["2026_12_02_case_two", "2026_12_03_case_three"]

    meta = build_chapter_metadata(
        [
            {
                "episode": {
                    "episode_id": "ep1",
                    "title": "Fake Meta Apps Hit App Store",
                    "source_name": "BleepingComputer",
                    "tags": ["meta", "facebook"],
                },
                "duration_sec": 42.0,
            },
            {
                "episode": {
                    "episode_id": "ep2",
                    "title": "Fake Delivery Text Drains Card",
                    "source_name": "FTC Consumer Advice",
                    "tags": ["smishing", "usps"],
                },
                "duration_sec": 45.0,
            },
        ],
        card_sec=3.0,
        compilation_date="December 2026",
    )
    assert meta["chapters"][0] == "00:00 Case 1: Fake Meta Apps Hit App Store"
    assert meta["chapters"][1] == "00:45 Case 2: Fake Delivery Text Drains Card"
    assert meta["total_duration_sec"] == 93.0
    assert "Sources: BleepingComputer, FTC Consumer Advice" in meta["description"]
    assert "http://" not in meta["description"] and "https://" not in meta["description"]


def test_phase5_workflows_and_meta_draft_validate() -> None:
    wf_dir = REPO_ROOT / ".github/workflows"
    assert (wf_dir / "2_render_and_publish.yml").is_file()
    assert (wf_dir / "3_compile_longform.yml").is_file()
    assert (REPO_ROOT / "SETUP_SECRETS.md").is_file()

    # Validate current committed draft(s) against strict Pydantic v2 schema
    from src.director.schema import validate_episode_file

    for draft in (REPO_ROOT / "drafts").glob("*.json"):
        validate_episode_file(draft)
