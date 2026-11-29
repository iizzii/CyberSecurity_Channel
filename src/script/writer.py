"""Stage 3: News script writer and separate fact-check verifier."""

from __future__ import annotations

import json
import logging
import os
import re
import time
from typing import Any, Literal

from pydantic import BaseModel, Field

from src.config import ChannelConfig
from src.news.fetcher import NewsStory

log = logging.getLogger(__name__)

_DEFAULT_MODEL = "gemini-3.5-flash-lite"
_DEFAULT_FALLBACK_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash-lite",
    "gemini-3.5-flash",
    "gemini-3.8-flash",
)
_DEGRADED_MODELS: set[str] = set()
_VALID_ENTITY_TYPES: frozenset[str] = frozenset({"person", "organization", "place", "product"})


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


def _parse_json_payload(raw_text: str) -> dict[str, Any]:
    """Strip optional markdown code fences and parse JSON object."""
    cleaned = str(raw_text or "").strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    start = cleaned.find("{")
    end = cleaned.rfind("}")
    if start != -1 and end > start:
        cleaned = cleaned[start : end + 1]
    parsed = json.loads(cleaned)
    if not isinstance(parsed, dict):
        raise ValueError(f"Expected JSON object from Gemini, got {type(parsed).__name__}")
    return parsed


def _collect_gemini_api_keys() -> list[tuple[str, str]]:
    keys: list[tuple[str, str]] = []
    for env_name in ("GEMINI_API_KEY", "G_API_KEY", "GEMINI_API_KEY1"):
        val = os.environ.get(env_name, "").strip()
        if val and all(val != existing for _, existing in keys):
            keys.append((env_name, val))
    return keys


def _call_gemini_json(prompt: str, model: str = _DEFAULT_MODEL) -> dict[str, Any]:
    """Call Gemini with automatic 503/429 backoff, per-run degraded-model demotion, and multi-model failover."""
    api_keys = _collect_gemini_api_keys()
    if not api_keys:
        raise RuntimeError("GEMINI_API_KEY (or G_API_KEY) is not set")

    from google import genai
    from google.genai import types

    deduped: list[str] = []
    for candidate in (model, *_DEFAULT_FALLBACK_MODELS):
        name = str(candidate or "").strip()
        if name and name not in deduped:
            deduped.append(name)
    # Try healthy models before ones that already hit 503/504/404 in this run
    models_to_try = [m for m in deduped if m not in _DEGRADED_MODELS] + [
        m for m in deduped if m in _DEGRADED_MODELS
    ]

    last_exc: Exception | None = None
    for key_label, api_key in api_keys:
        client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=25_000))
        for model_name in models_to_try:
            for attempt in range(2):
                try:
                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(response_mime_type="application/json"),
                    )
                    raw_text = (resp.text or "").strip()
                    if not raw_text:
                        raise ValueError(f"Empty response text from {model_name}")
                    _DEGRADED_MODELS.discard(model_name)
                    return _parse_json_payload(raw_text)
                except Exception as exc:
                    last_exc = exc
                    err_str = str(exc)
                    log.warning(
                        "Gemini call failed (key=%s, model=%s, attempt=%d/2): %s",
                        key_label,
                        model_name,
                        attempt + 1,
                        err_str[:220],
                    )
                    if "404" in err_str or "NOT_FOUND" in err_str:
                        _DEGRADED_MODELS.add(model_name)
                        break
                    if attempt == 0:
                        time.sleep(1.5)
                    else:
                        _DEGRADED_MODELS.add(model_name)

    raise RuntimeError(f"All Gemini models failed: {last_exc}") from last_exc


def generate_script(
    story: NewsStory,
    channel: ChannelConfig,
    previous_hooks: list[str] | None = None,
    model: str = _DEFAULT_MODEL,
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
    data = dict(_call_gemini_json(prompt, model=model))
    data["headline"] = str(data.get("headline") or story.headline).strip()[:60]
    risk = str(data.get("risk_level") or "low").strip().lower()
    data["risk_level"] = risk if risk in ("low", "medium", "high") else "low"

    clean_entities: list[dict[str, str]] = []
    for ent in data.get("entities") or []:
        if isinstance(ent, dict) and str(ent.get("name") or "").strip():
            etype = str(ent.get("type") or "organization").strip().lower()
            clean_entities.append({
                "name": str(ent["name"]).strip(),
                "type": etype if etype in _VALID_ENTITY_TYPES else "organization",
            })
    data["entities"] = clean_entities

    raw_sources = data.get("sources") or []
    clean_sources = [
        {"name": str(s["name"]).strip(), "url": str(s["url"]).strip()}
        for s in raw_sources
        if isinstance(s, dict) and s.get("name") and s.get("url")
    ]
    if not clean_sources:
        clean_sources = [{"name": s.name, "url": s.url} for s in story.sources]
    data["sources"] = clean_sources

    return NewsScript.model_validate(data)


def verify_script(script: NewsScript, story: NewsStory, model: str = _DEFAULT_MODEL) -> VerificationResult:
    """Second LLM pass: verify every claim in `spoken_script` against `story.full_text`."""
    prompt = f"""Compare the SPOKEN SCRIPT against the SOURCE TEXT.
List every factual claim in the script and mark it "supported" ONLY if it is directly supported by the SOURCE TEXT, otherwise "unsupported".
Return JSON: {{"claims": [{{"claim": "...", "status": "supported|unsupported"}}]}}

SPOKEN SCRIPT:
{script.spoken_script}

SOURCE TEXT:
{story.full_text[:6000]}
"""
    data = dict(_call_gemini_json(prompt, model=model))
    clean_claims: list[dict[str, str]] = []
    for item in data.get("claims") or []:
        if isinstance(item, dict) and str(item.get("claim") or "").strip():
            st = str(item.get("status") or "unsupported").strip().lower()
            clean_claims.append({
                "claim": str(item["claim"]).strip(),
                "status": "supported" if st == "supported" else "unsupported",
            })
    data["claims"] = clean_claims
    return VerificationResult.model_validate(data)


def write_and_verify(
    story: NewsStory,
    channel: ChannelConfig,
    previous_hooks: list[str] | None = None,
    model: str = _DEFAULT_MODEL,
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
