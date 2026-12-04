"""Phase 4 unit tests: verified feed ingestion, tracking-param stripping, dedup, Director retry & Telegram caption."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from src.director.generate_director import (
    _normalize_candidate_payload,
    check_editorial_quality,
    generate_director_episode,
    make_safe_episode_id,
)
from src.director.schema import EpisodeDirector
from src.ingest.feeds import (
    ALLOWED_SOURCE_HOSTS,
    VERIFIED_FEEDS,
    FeedCandidate,
    compute_topic_fingerprint,
    deduplicate_candidates,
    load_seen_index,
    select_ranked_candidates,
    strip_tracking_params,
)
from src.publish.telegram_bot import MAX_CAPTION_LEN, format_draft_approval_caption

REPO_ROOT = Path(__file__).resolve().parent.parent


def test_verified_feeds_are_https_primary_sources_only() -> None:
    assert len(VERIFIED_FEEDS) >= 6
    banned_social = ("reddit.com", "x.com", "twitter.com", "tiktok.com", "facebook.com")
    for feed in VERIFIED_FEEDS:
        assert feed.url.startswith("https://")
        assert not any(dom in feed.url for dom in banned_social)
    assert "consumer.ftc.gov" in ALLOWED_SOURCE_HOSTS
    assert "www.bleepingcomputer.com" in ALLOWED_SOURCE_HOSTS
    assert "krebsonsecurity.com" in ALLOWED_SOURCE_HOSTS
    assert "www.cisa.gov" in ALLOWED_SOURCE_HOSTS


def test_strip_tracking_params_removes_rss_and_utm_noise() -> None:
    dirty = "https://www.bleepingcomputer.com/news/security/fake-toll-texts/?at_medium=RSS&traffic_source=rss&utm_source=feed&id=42"
    clean = strip_tracking_params(dirty)
    assert clean == "https://www.bleepingcomputer.com/news/security/fake-toll-texts?id=42"
    assert "at_medium" not in clean
    assert "traffic_source" not in clean
    assert "utm_source" not in clean

    with pytest.raises(ValueError, match="Invalid source URL"):
        strip_tracking_params("javascript:alert(1)")


def test_deduplication_checks_history_drafts_published_and_jaccard(tmp_path: Path) -> None:
    history = tmp_path / "published_history.json"
    history.write_text(
        json.dumps(
            {
                "episodes": [
                    {
                        "source_url": "https://consumer.ftc.gov/blog/toll-text-scam",
                        "title": "Fake unpaid highway toll texts draining bank cards",
                        "topic_fingerprint": "abcd1234abcd1234",
                        "entity_tags": ["toll_text", "smishing", "ftc"],
                    }
                ]
            }
        ),
        encoding="utf-8",
    )
    drafts = tmp_path / "drafts"
    drafts.mkdir()
    (drafts / "2026_12_01_whatsapp_job.json").write_text(
        json.dumps(
            {
                "source_url": "https://www.bleepingcomputer.com/news/whatsapp-job-scam",
                "title": "Fake WhatsApp remote job offers steal crypto deposits",
            }
        ),
        encoding="utf-8",
    )
    seen = load_seen_index(history, drafts_dir=drafts)

    c_dup_url = FeedCandidate(
        feed_id="ftc",
        source_name="FTC",
        title="Completely new headline text",
        url="https://consumer.ftc.gov/blog/toll-text-scam",
        published_date="2026-12-04",
        summary="...",
        topic_fingerprint=compute_topic_fingerprint("Completely new headline text"),
    )
    c_dup_topic = FeedCandidate(
        feed_id="bc",
        source_name="BleepingComputer",
        title="Fake unpaid highway toll texts draining victim bank cards",
        url="https://www.bleepingcomputer.com/news/toll-wave",
        published_date="2026-12-04",
        summary="...",
        topic_fingerprint=compute_topic_fingerprint("Fake unpaid highway toll texts draining victim bank cards"),
    )
    c_dup_draft = FeedCandidate(
        feed_id="bc",
        source_name="BleepingComputer",
        title="Another headline",
        url="https://www.bleepingcomputer.com/news/whatsapp-job-scam",
        published_date="2026-12-04",
        summary="...",
        topic_fingerprint=compute_topic_fingerprint("Another headline"),
    )
    c_fresh = FeedCandidate(
        feed_id="krebs",
        source_name="Krebs on Security",
        title="AI voice cloning bank caller trap steals retirement savings",
        url="https://krebsonsecurity.com/2026/12/ai-voice-bank-trap",
        published_date="2026-12-04",
        summary="...",
        topic_fingerprint=compute_topic_fingerprint("AI voice cloning bank caller trap steals retirement savings"),
    )

    unique = deduplicate_candidates([c_dup_url, c_dup_topic, c_dup_draft, c_fresh], seen)
    assert [c.url for c in unique] == [c_fresh.url]


def test_select_ranked_candidates_rejects_enterprise_only_cves() -> None:
    enterprise = FeedCandidate(
        feed_id="cisa_kev",
        source_name="CISA KEV",
        title="Enterprise BGP appliance RCE CVE-2026-9999",
        url="https://www.cisa.gov/kev",
        published_date="2026-12-04",
        summary="...",
        topic_fingerprint="1111",
        virality_score=95,
        is_enterprise_only_cve=True,
    )
    consumer = FeedCandidate(
        feed_id="ftc",
        source_name="FTC",
        title="Fake QR parking meter stickers drain cards",
        url="https://consumer.ftc.gov/qr",
        published_date="2026-12-04",
        summary="...",
        topic_fingerprint="2222",
        virality_score=84,
        is_enterprise_only_cve=False,
    )
    ranked = select_ranked_candidates([enterprise, consumer])
    assert [c.title for c in ranked] == [consumer.title]


def test_make_safe_episode_id_and_payload_normalization() -> None:
    ep_id = make_safe_episode_id("../../Fake QR Code!! $5,000 Scam???", "2026-12-04")
    assert ep_id.startswith("2026_12_04_")
    assert ".." not in ep_id
    assert "/" not in ep_id
    assert len(ep_id) <= 63

    norm = _normalize_candidate_payload(
        {
            "description": "Read more at https://evil.test/track?at_medium=RSS right now.",
            "tags": ["#Shorts", "phishing", "scam"],
            "hallucinated_key": "drop me",
            "shots": [],
        },
        episode_id=ep_id,
        source_url="https://consumer.ftc.gov/blog/qr-scam?utm_source=rss",
        source_name="FTC Consumer Advice",
        published_date="2026-12-04",
        fallback_entity_tags=["qr_scam"],
    )
    assert "hallucinated_key" not in norm
    assert "https://" not in norm["description"]
    assert "Sources: FTC Consumer Advice" in norm["description"]
    assert all("shorts" not in t.lower() for t in norm["tags"])
    assert norm["source_url"] == "https://consumer.ftc.gov/blog/qr-scam"


def test_generate_director_retries_on_validation_failure_and_writes_draft(tmp_path: Path) -> None:
    sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    calls: list[str] = []

    def fake_caller(prompt: str) -> tuple[dict[str, object], str]:
        calls.append(prompt)
        if len(calls) == 1:
            bad = dict(sample)
            bad["title"] = "Invalid #Shorts Title That Is Also Way Too Long For The 58 Char Limit"
            return bad, "gemini-3.8-flash"
        return sample, "gemini-3.8-flash"

    story = {
        "story": {
            "title": "Fake delivery text campaign steals bank codes",
            "source_name": "FTC Consumer Advice",
            "url": "https://consumer.ftc.gov/articles/fake-delivery-2026?at_medium=RSS",
            "published_date": "2026-12-04",
            "summary": "Scammers send fake delivery texts.",
            "article_text": "Scammers send fake delivery texts demanding a small fee.",
            "entity_tags": ["delivery_sms", "phishing"],
        }
    }
    drafts_dir = tmp_path / "drafts"
    published_dir = tmp_path / "published"
    ep, dest, model = generate_director_episode(
        story,
        drafts_dir=drafts_dir,
        published_dir=published_dir,
        brand_path=REPO_ROOT / "config/brand.json",
        pronunciation_path=REPO_ROOT / "config/pronunciation.json",
        llm_caller=fake_caller,
    )
    assert len(calls) == 2, "Expected automatic self-correction retry on attempt 2."
    assert "FAILED VALIDATION" in calls[1]
    assert model == "gemini-3.8-flash"
    assert dest.is_file()
    assert dest.parent == drafts_dir.resolve()
    assert isinstance(ep, EpisodeDirector)
    assert "at_medium" not in str(ep.source_url)


def test_editorial_quality_flags_weak_hook_and_repeated_opening_set() -> None:
    from src.audio.pronunciation import PronunciationSanitizer

    sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    sample["shots"][0]["narration_text"] = "Today we are talking about fake texts."
    ep = EpisodeDirector.model_validate(sample)
    san = PronunciationSanitizer.from_file(REPO_ROOT / "config/pronunciation.json")
    errs = check_editorial_quality(ep, san, avoid_opening_set="front_door_delivery")
    assert any("weak phrase" in e for e in errs)
    assert any("repeated previous episode" in e for e in errs)


def test_telegram_draft_approval_caption_respects_limit_and_contains_required_fields() -> None:
    sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    caption = format_draft_approval_caption(
        sample,
        repo_slug="iizzii/CyberSecurity_Channel",
        qa_report={"passed": True, "checks_passed": 6, "checks_total": 6},
        mix_report={"duration_sec": 48.7, "measured_lufs": -14.16},
        run_url="https://github.com/iizzii/CyberSecurity_Channel/actions/runs/12345",
    )
    assert len(caption) <= MAX_CAPTION_LEN
    assert sample["episode_id"] in caption
    assert sample["title"] in caption
    assert sample["source_url"] in caption
    assert "2_render_and_publish.yml" in caption
    assert "1." in caption and "2." in caption and "3." in caption
    assert "QA 6/6 PASS" in caption


def test_payload_normalization_heals_screen_ui_and_locks_accessories() -> None:
    raw = {
        "description": "Dramatized warning. Sources: BleepingComputer",
        "tags": ["scam", "apps", "facebook"],
        "shots": [
            {
                "shot_id": 1,
                "set_id": "office_hr_desk",
                "camera_move": "phone_close_up",
                "screen_ui": None,
                "actors": [{"role": "victim", "slot": "center", "face": "calm", "anim": "typing", "accessory": "glasses"}],
                "props": [],
            },
            {
                "shot_id": 2,
                "set_id": "living_room_night",
                "camera_move": "static",
                "actors": [{"role": "victim", "slot": "center", "face": "shocked", "anim": "panic_wave", "accessory": "none"}],
                "screen_ui": {
                    "type": "crypto_drain",
                    "header": "SESSION STOLEN",
                    "body": "Grabbed c_user cookie and auth token.",
                    "badge_text": "SESSION HIJACK",
                    "amount_start": 1.0,
                    "amount_end": 0.0,
                },
                "props": [],
            },
            {
                "shot_id": 3,
                "set_id": "giant_phone_ui",
                "camera_move": "phone_close_up",
                "actors": [{"role": "victim", "slot": "center", "face": "calm", "anim": "idle"}],
                "screen_ui": {
                    "type": "otp_alert",
                    "header": "APP STORE UPDATE",
                    "body": "Apple removed nineteen listings.",
                    "highlight_red_text": "APP STORE",
                },
                "props": ["warning_stamp", "red_arrow", "data_packets"],
            },
            {
                "shot_id": 4,
                "set_id": "giant_phone_ui",
                "camera_move": "dramatic_zoom",
                "hud_label": "OFFICIAL DOMAIN ONLY",
                "screen_ui": {
                    "type": "phishing_url",
                    "header": "OFFICIAL WEBSITE",
                    "body": "facebook.com/business/tools",
                },
                "props": ["lock_icon"],
            },
        ],
    }
    norm = _normalize_candidate_payload(
        raw,
        episode_id="2026_12_04_meta_ads_v2",
        source_url="https://www.bleepingcomputer.com/news/security/fake-meta-ads/",
        source_name="BleepingComputer",
        published_date="2026-12-04",
        fallback_entity_tags=["meta_ads"],
    )
    shots = norm["shots"]
    assert shots[0]["camera_move"] == "dramatic_zoom"
    assert shots[1]["actors"][0]["accessory"] == "glasses"
    assert shots[1]["screen_ui"]["type"] == "cookie_hijack"
    assert shots[1]["screen_ui"]["badge_text"] == "SESSION HIJACK"
    assert shots[1]["screen_ui"]["amount_start"] is None
    assert shots[2]["actors"] == []
    assert len(shots[2]["props"]) == 2
    assert shots[2]["screen_ui"]["type"] == "alert_report"
    assert shots[3]["screen_ui"]["type"] == "safe_verified_site"


def test_brand_extraction_jargon_and_story_accurate_props() -> None:
    from src.audio.pronunciation import PronunciationSanitizer
    from src.director.generate_director import extract_story_brands

    brands = extract_story_brands("Fake Meta Ads Manager apps in App Store stole Facebook accounts")
    assert brands == ["Meta", "Facebook", "App Store"]

    # Non-call, non-wifi story strips wifi_waves, replaces answering_call/split_screen_call & scam lock_icon, fixes calm scammer
    norm = _normalize_candidate_payload(
        {
            "description": "Warning. Sources: BleepingComputer",
            "tags": ["meta", "facebook", "apps"],
            "shots": [
                {
                    "shot_id": 1,
                    "set_id": "giant_phone_ui",
                    "beat": "setup",
                    "camera_move": "phone_close_up",
                    "screen_ui": {
                        "type": "app_store_listing",
                        "header": "Meta Ads Manager",
                        "body": "Fake Ad Clone",
                        "badge_text": "FAKE DEVELOPER",
                    },
                    "props": ["lock_icon", "wifi_waves"],
                },
                {
                    "shot_id": 2,
                    "set_id": "split_screen_call",
                    "beat": "escalation",
                    "camera_move": "whip_pan",
                    "actors": [
                        {"role": "victim", "slot": "left", "face": "panicked", "anim": "answering_call", "accessory": "glasses"},
                        {"role": "scammer", "slot": "right", "face": "calm", "anim": "cash_flying", "accessory": "hoodie"},
                    ],
                    "props": ["cash_stacks"],
                },
            ],
        },
        episode_id="2026_12_04_meta_v3",
        source_url="https://www.bleepingcomputer.com/news/security/fake-meta-ads/",
        source_name="BleepingComputer",
        published_date="2026-12-04",
        fallback_entity_tags=["meta"],
        story_context="Fake Meta Ads Manager apps in App Store stole Facebook session cookies.",
    )
    assert "wifi_waves" not in norm["shots"][0]["props"]
    assert "lock_icon" not in norm["shots"][0]["props"]
    assert "warning_stamp" in norm["shots"][0]["props"]
    assert norm["shots"][1]["set_id"] != "split_screen_call"
    assert norm["shots"][1]["actors"][0]["anim"] == "staring_at_phone"
    assert norm["shots"][1]["actors"][1]["face"] == "evil_grin"

    # Editorial checker rejects corporate jargon, flat bright office Shot 1, and omitted headline brands
    sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    sample["shots"][0]["set_id"] = "office_hr_desk"
    sample["shots"][0]["screen_ui"] = None
    sample["shots"][4]["narration_text"] = "An embedded malicious webview container stole it."
    ep = EpisodeDirector.model_validate(sample)
    san = PronunciationSanitizer.from_file(REPO_ROOT / "config/pronunciation.json")
    errs = check_editorial_quality(ep, san, required_brands=["Meta", "Facebook", "App Store"])
    joined = " | ".join(errs)
    assert "office_hr_desk" in joined
    assert "jargon" in joined.lower()
    assert "brand" in joined.lower()

    # Editorial checker rejects baked-in double loops and spoken snake_case tokens like c_user
    loop_sample = json.loads((REPO_ROOT / "fixtures/sample_delivery_scam.json").read_text(encoding="utf-8"))
    loop_sample["shots"][-1]["narration_text"] = loop_sample["shots"][0]["narration_text"]
    loop_sample["shots"][5]["narration_text"] = "Tokens like c_user give scammers access."
    loop_ep = EpisodeDirector.model_validate(loop_sample)
    loop_errs = check_editorial_quality(loop_ep, san)
    loop_joined = " | ".join(loop_errs).lower()
    assert "double loop" in loop_joined
    assert "snake_case" in loop_joined
