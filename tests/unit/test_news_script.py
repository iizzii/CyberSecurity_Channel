"""Stage 3 acceptance test: script schema, high-risk guard, and verifier."""

from datetime import datetime, timezone

from src.config import ChannelConfig, ChannelSecretsConfig, RSSFeedConfig
from src.news.fetcher import NewsStory, SourceRef
from src.script import writer


def _dummy_channel(lang: str = "en") -> ChannelConfig:
    return ChannelConfig(
        id="global" if lang == "en" else "india",
        name="News246 Global" if lang == "en" else "News247 India",
        language=lang,
        focus="World news",
        anchor_name="nova" if lang == "en" else "simha",
        voice="en-US-AndrewNeural" if lang == "en" else "hi-IN-MadhurNeural",
        voice_fallback="en-GB-RyanNeural",
        accent_color="#3B82F6",
        category_id=25,
        posting_times_ist=["09:30"],
        secrets=ChannelSecretsConfig(
            client_id="YT_GLOBAL_CLIENT_ID",
            client_secret="YT_GLOBAL_CLIENT_SECRET",
            refresh_token="YT_GLOBAL_REFRESH_TOKEN",
        ),
        rss_feeds=[RSSFeedConfig(name="BBC World", url="https://feeds.bbci.co.uk/news/world/rss.xml")],
    )


def test_write_and_verify_skips_single_source_high_risk(monkeypatch) -> None:
    story = NewsStory(
        id="abc123",
        headline="Major market crash",
        sources=[SourceRef(name="BBC World", url="https://bbc.co.uk/1")],
        published_at=datetime.now(timezone.utc),
        summary="Markets fell.",
        full_text="Markets fell 5% today according to BBC World.",
    )

    def fake_llm(prompt: str, model: str = "gemini-2.5-flash") -> dict:
        return {
            "headline": "Major market crash",
            "spoken_script": "Markets fell sharply today according to BBC World. This is News246 Global.",
            "on_screen_keywords": ["markets"],
            "entities": [{"name": "BBC World", "type": "organization"}],
            "image_queries": ["stock market"],
            "sources": [{"name": "BBC World", "url": "https://bbc.co.uk/1"}],
            "risk_level": "high",
        }

    monkeypatch.setattr(writer, "_call_gemini_json", fake_llm)
    script, ver = writer.write_and_verify(story, _dummy_channel("en"))
    assert script is None
    assert ver is None


def test_write_and_verify_passes_supported(monkeypatch) -> None:
    story = NewsStory(
        id="def456",
        headline="New solar plant opens",
        sources=[SourceRef(name="BBC World", url="https://bbc.co.uk/2")],
        published_at=datetime.now(timezone.utc),
        summary="A solar plant opened.",
        full_text="A 500MW solar plant opened in Spain today according to BBC World.",
    )
    calls = {"n": 0}

    def fake_llm(prompt: str, model: str = "gemini-2.5-flash") -> dict:
        calls["n"] += 1
        if calls["n"] == 1:
            return {
                "headline": "New solar plant opens",
                "spoken_script": "A 500MW solar plant opened in Spain today according to BBC World. This is News246 Global.",
                "on_screen_keywords": ["solar", "Spain"],
                "entities": [{"name": "Spain", "type": "place"}],
                "image_queries": ["solar power plant"],
                "sources": [{"name": "BBC World", "url": "https://bbc.co.uk/2"}],
                "risk_level": "low",
            }
        return {"claims": [{"claim": "500MW solar plant opened in Spain", "status": "supported"}]}

    monkeypatch.setattr(writer, "_call_gemini_json", fake_llm)
    script, ver = writer.write_and_verify(story, _dummy_channel("en"))
    assert script is not None
    assert ver is not None and ver.all_supported
