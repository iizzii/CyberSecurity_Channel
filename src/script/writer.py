"""Stage 3: News script writer and separate fact-check verifier."""

from __future__ import annotations

import json
import os
from typing import Literal

from pydantic import BaseModel, Field

from src.config import ChannelConfig
from src.news.fetcher import NewsStory


class ScriptEntity(BaseModel):
    name: str
    type: Literal["person", "organization", "place", "product"]


class SourceItem(BaseModel):
    name: str
    url: str


class NewsScript(BaseModel):
    headline: str = Field(..., max_length=60)
    spoken_script: str
    on_screen_keywords: list[str] = Field(default_factory=list)
    entities: list[ScriptEntity] = Field(default_factory=list)
    image_queries: list[str] = Field(default_factory=list)
    sources: list[SourceItem] = Field(default_factory=list)
    risk_level: Literal["low", "medium", "high"] = "low"


class ClaimCheck(BaseModel):
    claim: str
    status: Literal["supported", "unsupported"]


class VerificationResult(BaseModel):
    claims: list[ClaimCheck] = Field(default_factory=list)

    @property
    def all_supported(self) -> bool:
        return bool(self.claims) and all(c.status == "supported" for c in self.claims)


def _call_gemini_json(prompt: str, model: str = "gemini-3.8-flash") -> dict:
    api_key = os.environ.get("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY is not set")
    from google import genai
    from google.genai import types

    client = genai.Client(api_key=api_key)
    import time

    last_exc: Exception | None = None
    for attempt in range(3):
        try:
            resp = client.models.generate_content(
                model=model,
                contents=prompt,
                config=types.GenerateContentConfig(response_mime_type="application/json"),
            )
            return json.loads(resp.text)
        except Exception as exc:
            last_exc = exc
            if attempt < 2:
                time.sleep(2 ** (attempt + 1))
    raise last_exc  # type: ignore[misc]


def generate_script(
    story: NewsStory,
    channel: ChannelConfig,
    previous_hooks: list[str] | None = None,
    model: str = "gemini-3.8-flash",
) -> NewsScript:
    """Generate a 45-60s neutral newsroom script JSON from `story.full_text`."""
    lang_note = (
        "Write spoken_script natively in Devanagari Hindi (plain spoken newsroom Hindi, 100-130 words). "
        "Expand abbreviations and symbols so TTS reads them naturally."
        if channel.language == "hi"
        else "Write spoken_script in English (110-140 words)."
    )
    hooks_note = (
        f"Do NOT open like any of these previous hooks: {previous_hooks}"
        if previous_hooks
        else ""
    )
    prompt = f"""You are a neutral, professional newsreader for {channel.name}.
Use ONLY facts found in the SOURCE TEXT below. Never add facts from memory.
Attribute claims ("according to {story.sources[0].name}", "officials said").
Structure: 1-sentence hook, 2-3 sentences on what happened, 1-2 sentences on why it matters, short sign-off with "{channel.name}".
{lang_note}
{hooks_note}

Return JSON matching:
{{
  "headline": "<=60 chars banner headline",
  "spoken_script": "...",
  "on_screen_keywords": ["..."],
  "entities": [{{"name": "...", "type": "person|organization|place|product"}}],
  "image_queries": ["..."],
  "sources": [{{"name": "{story.sources[0].name}", "url": "{story.sources[0].url}"}}],
  "risk_level": "low|medium|high"
}}

HEADLINE: {story.headline}
SOURCE TEXT:
{story.full_text[:6000]}
"""
    data = _call_gemini_json(prompt, model=model)
    data["headline"] = str(data.get("headline", story.headline))[:60]
    return NewsScript.model_validate(data)


def verify_script(script: NewsScript, story: NewsStory, model: str = "gemini-3.8-flash") -> VerificationResult:
    """Second LLM pass: verify every claim in `spoken_script` against `story.full_text`."""
    prompt = f"""Compare the SPOKEN SCRIPT against the SOURCE TEXT.
List every factual claim in the script and mark it "supported" ONLY if it is directly supported by the SOURCE TEXT, otherwise "unsupported".
Return JSON: {{"claims": [{{"claim": "...", "status": "supported|unsupported"}}]}}

SPOKEN SCRIPT:
{script.spoken_script}

SOURCE TEXT:
{story.full_text[:6000]}
"""
    data = _call_gemini_json(prompt, model=model)
    return VerificationResult.model_validate(data)


def write_and_verify(
    story: NewsStory,
    channel: ChannelConfig,
    previous_hooks: list[str] | None = None,
    model: str = "gemini-3.8-flash",
) -> tuple[NewsScript | None, VerificationResult | None]:
    """Generate script, enforce high-risk multi-source rule, and verify (1 rewrite max)."""
    script = generate_script(story, channel, previous_hooks=previous_hooks, model=model)
    if script.risk_level == "high" and len(story.sources) < 2:
        return None, None
    ver = verify_script(script, story, model=model)
    if ver.all_supported:
        return script, ver
    # Rewrite once
    script = generate_script(story, channel, previous_hooks=previous_hooks, model=model)
    if script.risk_level == "high" and len(story.sources) < 2:
        return None, None
    ver = verify_script(script, story, model=model)
    if ver.all_supported:
        return script, ver
    return None, ver
