"""Autonomous GitHub Actions researcher & screenplay writer for TrapBlock long-form documentaries.

Produces a strictly validated schema-2.x :class:`LongformDocumentary` JSON from scratch using:
  1. Topic pick: alternates between current verified primary-feed headlines
     (``src/ingest/feeds.py::fetch_verified_feeds``) and high-search evergreen consumer-scam topics.
  2. Verified research: Gemini with Google Search grounding (falls back to an ungrounded pass).
  3. Packaging & chapter blueprint: a 7-chapter high-retention arc (cold open in medias res that
     teases only the final trap, escalating trap chapters 5/10 -> 10/10 each anchored in a distinct
     documented case, and a fast defense playbook), plus a click-worthy title & thumbnail text.
  4. Chapter-by-chapter screenplay generation: each chapter is generated, deterministically
     normalized (unknown keys stripped, graphics/actors repaired), then validated against
     :class:`LongformChapter` + editorial pacing checks with targeted retry feedback.
  5. Runtime guard: the assembled draft must be estimated >= ~8m50s (YouTube mid-roll threshold is
     8:00 and the Workflow 5 QA gate is 485s); short drafts get their thinnest trap chapter expanded.

Pacing philosophy (viewer retention): a new visual roughly every 2-4 seconds, almost no dead air,
brisk narration (kokoro_speed 1.1), short chapter cards, open loops between chapters, a mid-video
re-hook and an interactive "spot the red flag" beat in every trap.

Runs exclusively on GitHub Actions (``6_draft_longform_documentary.yml``).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from src.director.longform_schema import (
    ALLOWED_ICONS,
    LONGFORM_SCHEMA_VERSION,
    BlockMood,
    GraphicType,
    LongformChapter,
    LongformDocumentary,
    stiff_phrase_report,
)
from src.director.schema import (
    ActorAnim,
    ActorRole,
    ActorSlot,
    AuthorityPersona,
    CameraMove,
    FaceExpression,
    PropId,
    ScammerPersona,
    ScreenUIType,
    SetId,
    SfxId,
    VictimPersona,
)
from src.gemini_keys import get_gemini_api_keys, is_quota_exhausted_error, redact_secrets

DEFAULT_MODEL = "gemini-3.8-flash"
FAILOVER_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.5-flash",
)
# google-genai forwards this as the server-side deadline; long JSON chapters need > 120s.
GEMINI_TIMEOUT_MS = 300_000

THREAT_LADDER: dict[int, list[tuple[int, str]]] = {
    3: [(5, "ELEVATED"), (8, "CRITICAL"), (10, "MAXIMUM")],
    4: [(5, "ELEVATED"), (7, "SEVERE"), (8, "CRITICAL"), (10, "MAXIMUM")],
    5: [(5, "ELEVATED"), (6, "HIGH"), (7, "SEVERE"), (8, "CRITICAL"), (10, "MAXIMUM")],
}

# --- Fast-paced long-form targets -------------------------------------------------------------
NARRATOR_SPEED = 1.1  # ~160-165 wpm: brisk YouTube documentary delivery
TITLE_CARD_SEC = 3.0  # threat meter finishes lighting by ~2.4s
END_SCREEN_SEC = 10.0
MIN_ESTIMATED_SEC = 530.0  # ~8m50s planning floor (QA gate hard floor is 485s; mid-rolls need 8:00)
MAX_EXPANSION_ROUNDS = 2
MAX_WORDS_PER_SHOT = 18

# (hard_min, hard_max, prompt_min, prompt_max) narration words per chapter kind
CHAPTER_WORDS: dict[str, tuple[int, int, int, int]] = {
    "intro": (50, 95, 65, 82),
    "trap": (215, 340, 255, 300),
    "defense": (165, 280, 200, 245),
}
# Words-per-chapter bonus per trap when fewer traps are requested, so runtime stays > 8 min.
TRAP_WORD_BONUS: dict[int, int] = {5: 0, 4: 60, 3: 130}

EVERGREEN_TOPICS: tuple[str, ...] = (
    "Grandparent & AI Voice-Clone Emergency Call Scams (5 Real Traps)",
    "Fake Package Delivery Texts & Toll Smishing (5 Real Traps)",
    "QR Code Quishing & Parking Meter Scams (5 Real Traps)",
    "Gift Card Payment Scams at the Checkout (5 Real Traps)",
    "SIM Swapping & Phone Number Hijacks (5 Real Traps)",
    "Fake Tech Support & Remote Access Takeovers (5 Real Traps)",
    "Gaming Account Scams Targeting Kids & Teens (5 Real Traps)",
    "Romance Scams & Pig-Butchering Fake Trading Apps (5 Real Traps)",
    "Fake Job Offers & Task Scams on WhatsApp (5 Real Traps)",
    "Marketplace Overpayment & Fake Escrow Scams (5 Real Traps)",
    "Public Wi-Fi Evil Twin & Juice-Jacking Myths vs Real Attacks (5 Real Traps)",
    "Crypto Wallet Drainers & Fake Airdrop Approvals (5 Real Traps)",
)

_SLUG_RE = re.compile(r"[^a-z0-9]+")
_LET_US_RE = re.compile(r"\b([Ll])et\s+us\b(?!\s+know\b)")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
_NUM_RE = re.compile(r"-?\d+(?:\.\d+)?")

_BLOCK_KEYS = {"mood", "pause_after_sec", "shots"}
_SHOT_KEYS = {
    "narration_text", "hold_sec", "beat_label", "graphic", "set_id", "camera_move",
    "actors", "screen_ui", "props", "sfx",
}
_GRAPHIC_KEYS = {
    "type", "kicker", "title", "body", "highlight", "stamp", "source", "count_to", "prefix",
    "suffix", "decimals", "items", "item_labels", "item_icons", "attacker_index", "accent",
}
_GRAPHIC_LIMITS = {"kicker": 48, "title": 140, "body": 240, "highlight": 60, "stamp": 18, "source": 96}
_SCREEN_KEYS = {"type", "header", "body", "highlight_red_text", "badge_text", "amount_start", "amount_end"}
_ALT_ANIMS: tuple[str, ...] = ("pointing", "staring_at_phone", "idle", "typing", "smug_nod", "panic_wave")
_ALT_SETS: tuple[str, ...] = ("hacker_den", "server_rack_room", "living_room_night", "cyber_ops_center")


def _redact(text: str, secret: str) -> str:
    return text.replace(secret, "***REDACTED***") if secret and len(secret) >= 6 else text


def _slugify(text: str, max_len: int = 44) -> str:
    slug = _SLUG_RE.sub("_", text.lower()).strip("_")
    slug = re.sub(r"_+", "_", slug)
    return (slug[:max_len].strip("_") or "cybersecurity_deep_dive")


def _repair_json_text(text: str) -> str:
    """Cheap repairs for common LLM JSON slips (trailing commas, smart quotes around keys)."""
    out = re.sub(r",\s*([}\]])", r"\1", text)
    return out.replace("\u201c", '"').replace("\u201d", '"')


def _parse_json_response(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    obj: Any
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        candidate = text[start : end + 1]
        try:
            obj = json.loads(candidate)
        except json.JSONDecodeError:
            obj = json.loads(_repair_json_text(candidate))
    if isinstance(obj, list) and obj and isinstance(obj[0], dict):
        obj = obj[0]
    if not isinstance(obj, dict):
        raise ValueError("Expected top-level JSON object from Gemini.")
    return obj


def _call_gemini(
    prompt: str,
    *,
    api_key: str,
    primary_model: str = DEFAULT_MODEL,
    use_search: bool = False,
    json_mode: bool = True,
    temperature: float = 0.55,
    max_output_tokens: int = 16384,
) -> tuple[str, str, list[dict[str, str]]]:
    """Invoke Gemini via ``google-genai`` with model + key failover; returns (text, model, sources)."""
    from google import genai
    from google.genai import types

    models: list[str] = []
    for m in (primary_model, *FAILOVER_MODELS):
        if m and m not in models:
            models.append(m)

    keys = get_gemini_api_keys(api_key)
    if not keys:
        raise RuntimeError("GEMINI_API_KEY, GEMINI_API_KEY1, or GEMINI_API_KEY2 is required.")

    last_err = ""
    for model_name in models:
        all_quota_exhausted = True
        for key_idx, key in enumerate(keys, start=1):
            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=GEMINI_TIMEOUT_MS))
            for attempt in range(2):
                try:
                    cfg_kwargs: dict[str, Any] = {
                        "temperature": temperature,
                        "max_output_tokens": max_output_tokens,
                    }
                    if use_search:
                        cfg_kwargs["tools"] = [types.Tool(google_search=types.GoogleSearch())]
                    elif json_mode:
                        cfg_kwargs["response_mime_type"] = "application/json"

                    resp = client.models.generate_content(
                        model=model_name,
                        contents=prompt,
                        config=types.GenerateContentConfig(**cfg_kwargs),
                    )
                    text = (resp.text or "").strip()
                    if not text:
                        raise RuntimeError("Empty Gemini response.")
                    grounded: list[dict[str, str]] = []
                    cands = getattr(resp, "candidates", None) or []
                    if cands:
                        gm = getattr(cands[0], "grounding_metadata", None)
                        for chunk in (getattr(gm, "grounding_chunks", None) or []):
                            web = getattr(chunk, "web", None)
                            if web and getattr(web, "uri", None):
                                grounded.append(
                                    {
                                        "title": str(getattr(web, "title", "") or "").strip()[:80],
                                        "url": str(web.uri).strip(),
                                    }
                                )
                    return text, model_name, grounded
                except Exception as exc:
                    last_err = redact_secrets(f"{type(exc).__name__}: {str(exc)[:280]}", keys)
                    print(
                        f"  WARN: model={model_name} key#{key_idx} search={use_search} attempt={attempt + 1} failed: {last_err}",
                        file=sys.stderr,
                    )
                    if is_quota_exhausted_error(last_err):
                        break
                    all_quota_exhausted = False
                    if attempt == 0 and "404" not in last_err and "400" not in last_err:
                        time.sleep(5.0)
                        continue
                    break
        if model_name == "gemini-3.8-flash" and all_quota_exhausted:
            raise RuntimeError(
                f"gemini-3.8-flash hit 429 RESOURCE_EXHAUSTED across all {len(keys)} API key(s); stopping to preserve quality."
            )
    raise RuntimeError(f"All Gemini models failed ({models}) across {len(keys)} key(s): {last_err}")


def _call_gemini_json(
    prompt: str,
    *,
    api_key: str,
    primary_model: str,
    temperature: float,
    max_output_tokens: int = 16384,
    attempts: int = 3,
    label: str = "json",
) -> dict[str, Any]:
    """JSON-mode Gemini call that retries on malformed / truncated JSON."""
    last_exc: Exception | None = None
    for attempt in range(1, attempts + 1):
        raw, _model, _ = _call_gemini(
            prompt,
            api_key=api_key,
            primary_model=primary_model,
            json_mode=True,
            temperature=temperature,
            max_output_tokens=max_output_tokens,
        )
        try:
            return _parse_json_response(raw)
        except ValueError as exc:  # includes json.JSONDecodeError
            last_exc = exc
            print(f"  RETRY {label} attempt {attempt}/{attempts}: unparseable JSON ({exc})", file=sys.stderr)
    raise RuntimeError(f"{label}: Gemini returned unparseable JSON after {attempts} attempts: {last_exc}")


# ---------------------------------------------------------------------------
# Topic discovery & research
# ---------------------------------------------------------------------------


def _collect_covered_titles(history_path: Path, drafts_dir: Path) -> list[str]:
    titles: list[str] = []
    seen: set[str] = set()

    def add(raw_title: Any) -> None:
        t = str(raw_title or "").strip()
        if t and t.lower() not in seen:
            seen.add(t.lower())
            titles.append(t)

    if history_path.is_file():
        try:
            hist = json.loads(history_path.read_text(encoding="utf-8"))
            for entry in hist.get("documentaries", []):
                add(entry.get("title"))
        except Exception:
            pass
    if drafts_dir.is_dir():
        for p in sorted(drafts_dir.glob("*.json")):
            try:
                add(json.loads(p.read_text(encoding="utf-8")).get("title"))
            except Exception:
                continue
    return titles


def discover_topic_from_feeds(
    *,
    history_path: Path = Path("data/compilations_history.json"),
    drafts_dir: Path = Path("longform_drafts"),
    api_key: str,
    primary_model: str = DEFAULT_MODEL,
) -> str:
    """Pick one broad, high-search documentary premise (alternating news-driven and evergreen)."""
    existing_titles = _collect_covered_titles(history_path, drafts_dir)
    covered = "\n".join(f"- {t}" for t in existing_titles) or "(none)"
    use_evergreen = (len(existing_titles) % 2) == 1

    feed_lines = "(feeds unavailable)"
    if not use_evergreen:
        try:
            from src.ingest.feeds import fetch_verified_feeds

            items, warnings = fetch_verified_feeds(max_age_days=21)
            for w in warnings[:6]:
                print(f"  FEED WARN: {w}", file=sys.stderr)
            feed_lines = "\n".join(f"- [{it.source_name}] {it.title}" for it in items[:28]) or "(feeds empty)"
        except Exception as exc:  # feeds are a hint, never a hard dependency
            print(f"  WARN: verified feed fetch failed ({exc}); falling back to evergreen pool.", file=sys.stderr)
            use_evergreen = True

    covered_blob = " ".join(t.lower() for t in existing_titles)
    evergreen = [
        t for t in EVERGREEN_TOPICS
        if not any(w in covered_blob for w in _slugify(t).split("_")[:3] if len(w) >= 5)
    ] or list(EVERGREEN_TOPICS)
    pool_lines = "\n".join(f"- {t}" for t in evergreen)

    source_block = (
        f"HIGH-SEARCH EVERGREEN CANDIDATES (pick one, you may sharpen the wording):\n{pool_lines}\n"
        if use_evergreen
        else (
            f"RECENT VERIFIED SECURITY HEADLINES (FTC, FBI IC3, CISA, BleepingComputer, Krebs, NCSC):\n{feed_lines}\n\n"
            f"EVERGREEN BACKUP IDEAS (use only if the headlines are too niche/enterprise):\n{pool_lines}\n"
        )
    )
    prompt = (
        "You are the executive producer of TrapBlock, a fast-paced YouTube channel exposing real consumer scams.\n"
        "Pick ONE documentary premise for a 9-11 minute video that will get CLICKED and WATCHED by a broad audience.\n"
        "Selection criteria (in order): 1) everyone with a phone/bank account could be targeted, 2) high search demand "
        "and emotional stakes (money, family, identity), 3) at least 5 distinct, documented real-world cases exist, "
        "4) NOT enterprise-only CVEs or patch notes, 5) does not repeat or closely overlap anything already covered.\n\n"
        f"ALREADY COVERED:\n{covered}\n\n"
        f"{source_block}\n"
        'Return strict JSON: {"topic": "<concise documentary premise, <= 120 chars>", "why": "<1 sentence>"}'
    )
    try:
        obj = _call_gemini_json(prompt, api_key=api_key, primary_model=primary_model, temperature=0.4, label="topic")
        chosen = str(obj.get("topic") or "").strip()
    except Exception as exc:
        print(f"  WARN: topic pick failed ({exc}); using first uncovered evergreen topic.", file=sys.stderr)
        chosen = ""
    return chosen or evergreen[0]


def research_topic(
    topic: str,
    *,
    trap_count: int,
    api_key: str,
    primary_model: str = DEFAULT_MODEL,
) -> tuple[str, list[dict[str, str]]]:
    """Run Google-Search-grounded fact gathering for the topic (one real verified case per trap)."""
    today = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    prompt = (
        f"Today is {today}. You are a meticulous fact-checker for TrapBlock, a consumer cybersecurity documentary channel.\n"
        f"Research this documentary topic using Google Search and ONLY primary / reputable sources "
        f"(FTC, FBI IC3, CISA, DOJ, SEC, FCC, UK NCA, NCSC, Action Fraud, Microsoft/Google security blogs, "
        f"KrebsOnSecurity, BleepingComputer, court filings, major newspapers):\n\n"
        f"TOPIC: {topic}\n\n"
        f"Deliver a crisp, structured fact-check dossier containing:\n"
        f"1. COLD-OPEN MOMENT: the single most shocking, concrete real moment (who, what was lost, how fast) "
        f"that can open the video in the first 5 seconds.\n"
        f"2. INTRO HOOK STAT: 1-2 headline statistics (latest FBI IC3 / FTC annual losses or complaints) with exact year and agency.\n"
        f"3. {trap_count} DISTINCT REAL-WORLD TRAPS ordered from most common (threat 5/10) to most dangerous/hardest to stop (threat 10/10).\n"
        f"   For EACH trap provide:\n"
        f"   - Mechanism in plain English, step by step (what the victim sees, what the attacker does behind the scenes)\n"
        f"   - ONE real, documented, public case (date, location/company, exact verified figures, outcome/sentence if any)\n"
        f"   - The ONE red flag a viewer could have spotted\n"
        f"   - Concrete consumer defense backed by a named agency (FTC/CISA/FCC/FBI/Microsoft/Google)\n"
        f"   - Exact canonical primary source name + HTTPS URL\n"
        f"   - Caveats: anything unconfirmed or claimed only by attackers, so the script never overstates it.\n"
        f"4. DEFENSE PLAYBOOK EVIDENCE: 2 verified stats or short official quotes proving what stops these traps, with source, date and URL.\n\n"
        "STRICT RULES: Never invent numbers, dates, case names, quotes or URLs. If a detail isn't confirmed by search, omit it."
    )
    try:
        dossier, model, grounded = _call_gemini(
            prompt,
            api_key=api_key,
            primary_model=primary_model,
            use_search=True,
            json_mode=False,
            temperature=0.25,
            max_output_tokens=8192,
        )
        print(f"OK: Grounded research complete via {model} ({len(dossier)} chars, {len(grounded)} search refs)")
        return dossier, grounded
    except Exception as exc:
        print(f"  WARN: Search-grounded call failed ({exc}); retrying without search tool.", file=sys.stderr)
        dossier, model, _ = _call_gemini(
            prompt,
            api_key=api_key,
            primary_model=primary_model,
            use_search=False,
            json_mode=False,
            temperature=0.25,
            max_output_tokens=8192,
        )
        print(f"OK: Ungrounded research complete via {model} ({len(dossier)} chars)")
        return dossier, []


# ---------------------------------------------------------------------------
# Outline / packaging
# ---------------------------------------------------------------------------


def _valid_https(url: Any) -> bool:
    return isinstance(url, str) and url.strip().lower().startswith("https://") and " " not in url.strip()


def _normalize_outline(outline: dict[str, Any], *, trap_count: int, topic: str) -> dict[str, Any]:
    """Deterministically enforce the ladder, card settings, personas and sources on the outline."""
    ladder = THREAT_LADDER[trap_count]
    chapters = outline.get("chapters") or []
    if len(chapters) != trap_count + 2:
        raise ValueError(f"Expected {trap_count + 2} chapters in outline, got {len(chapters)}.")

    sources = [
        {"name": str(s.get("name") or "").strip()[:80], "url": str(s.get("url") or "").strip()}
        for s in (outline.get("sources") or [])
        if isinstance(s, dict) and _valid_https(s.get("url")) and len(str(s.get("name") or "").strip()) >= 2
    ]
    for ch in chapters:
        if _valid_https(ch.get("source_url")) and ch.get("source_name"):
            sources.append({"name": str(ch["source_name"]).strip()[:80], "url": str(ch["source_url"]).strip()})
    dedup: dict[str, dict[str, str]] = {}
    for s in sources:
        dedup.setdefault(s["url"], s)
    sources = list(dedup.values())
    fallback_sources = [
        {"name": "FTC Consumer Advice", "url": "https://consumer.ftc.gov/"},
        {"name": "FBI IC3", "url": "https://www.ic3.gov/"},
    ]
    for fb in fallback_sources:
        if len(sources) >= 2:
            break
        sources.append(fb)
    outline["sources"] = sources[:20]

    vp = {e.value for e in VictimPersona}
    sp = {e.value for e in ScammerPersona}
    ap = {e.value for e in AuthorityPersona}
    trap_i = 0
    for idx, ch in enumerate(chapters):
        if not _valid_https(ch.get("source_url")):
            ch["source_url"] = outline["sources"][0]["url"]
            ch["source_name"] = ch.get("source_name") or outline["sources"][0]["name"]
        ch["source_name"] = str(ch.get("source_name") or outline["sources"][0]["name"]).strip()[:80]
        facts = [str(f).strip()[:300] for f in (ch.get("verified_facts") or []) if len(str(f).strip()) >= 10]
        while len(facts) < 3:
            facts.append(f"{ch.get('chapter_title') or topic}: documented by {ch['source_name']}.")
        ch["verified_facts"] = facts[:8]
        ch["chapter_id"] = _slugify(str(ch.get("chapter_id") or f"ch{idx:02d}_{ch.get('chapter_title', 'chapter')}"), 48)
        if not ch["chapter_id"].startswith(f"ch{idx:02d}"):
            ch["chapter_id"] = f"ch{idx:02d}_{ch['chapter_id']}"[:48].strip("_")
        ch["chapter_title"] = str(ch.get("chapter_title") or f"Chapter {idx}").strip().rstrip(".")[:64]
        if len(ch["chapter_title"]) < 6:
            ch["chapter_title"] = f"{ch['chapter_title']} - Trap Files"[:64]
        ch["card_kicker"] = str(ch.get("card_kicker") or "TRAPBLOCK").strip()[:28]
        ch["card_subtitle"] = str(ch.get("card_subtitle") or ch["chapter_title"]).strip()[:120]
        ch["hud_chapter_label"] = str(ch.get("hud_chapter_label") or ch["chapter_title"]).strip()[:44]
        ch["victim_persona"] = ch.get("victim_persona") if ch.get("victim_persona") in vp else None
        ch["scammer_persona"] = ch.get("scammer_persona") if ch.get("scammer_persona") in sp else None
        ch["authority_persona"] = ch.get("authority_persona") if ch.get("authority_persona") in ap else None
        if idx == 0:
            ch["kind"] = "intro"
            ch["show_title_card"] = False
            ch["threat_level"] = None
            ch["threat_label"] = None
        elif idx == len(chapters) - 1:
            ch["kind"] = "defense"
            ch["show_title_card"] = True
            ch["threat_level"] = None
            ch["threat_label"] = None
        else:
            lvl, lbl = ladder[trap_i]
            ch["kind"] = "trap"
            ch["show_title_card"] = True
            ch["threat_level"] = lvl
            ch["threat_label"] = lbl
            trap_i += 1

    thumb = re.sub(r"\s+", " ", str(outline.get("thumbnail_text") or "")).strip().upper()
    outline["thumbnail_text"] = thumb[:32] or None
    return outline


def build_outline(
    topic: str,
    dossier: str,
    *,
    trap_count: int,
    api_key: str,
    primary_model: str = DEFAULT_MODEL,
) -> dict[str, Any]:
    """Produce packaging metadata and per-chapter verified blueprints (strict JSON)."""
    ladder = THREAT_LADDER[trap_count]
    ladder_desc = ", ".join(f"Trap {i + 1}: {lvl}/10 ({lbl})" for i, (lvl, lbl) in enumerate(ladder))
    today = datetime.now(tz=UTC).strftime("%Y-%m-%d")

    prompt = (
        "You are the showrunner for TrapBlock (fast-paced 16:9 YouTube documentaries exposing real consumer scams).\n"
        "Using ONLY the verified research dossier below, output a single JSON object defining the documentary "
        f"packaging and {trap_count + 2} chapters (1 intro + {trap_count} traps + 1 defense playbook).\n\n"
        f"TOPIC: {topic}\nDATE: {today}\nESCALATING THREAT LADDER: {ladder_desc}\n\n"
        f"VERIFIED DOSSIER:\n{dossier}\n\n"
        "PACKAGING RULES (CTR is everything):\n"
        "- title: 40-70 chars, curiosity gap + concrete stakes, front-load the searchable keyword; numbers beat words "
        "(e.g. '5 Scams That Empty Your Bank Account in Minutes', 'How Scammers Clone Your Voice in 3 Seconds'). "
        "No clickbait lies, no ALL CAPS sentences, no emojis.\n"
        "- thumbnail_text: 2-4 punchy ALL-CAPS words that ADD to the title, never repeat it (e.g. 'DON'T ANSWER', 'IT WASN'T HER').\n"
        "- description: first 150 chars must hook with the main keyword; then 2-3 short lines on what viewers learn; "
        "1-line educational disclaimer; final plain-text 'Sources: ...' line. NO URLs, NO timestamps, NO hashtags-only lines.\n"
        "- pinned_comment: 1 debate question viewers answer in one word (e.g. 'Would you have fallen for Trap #3? Yes or No').\n\n"
        "REQUIRED JSON SHAPE:\n"
        "{\n"
        '  "title": "...",\n'
        '  "thumbnail_text": "...",\n'
        '  "description": "40-1500 chars as described",\n'
        '  "pinned_comment": "<= 240 chars",\n'
        '  "tags": ["12-18 search tags, each <= 36 chars, no #Shorts"],\n'
        '  "entity_tags": ["5-12 short entity slugs"],\n'
        '  "sources": [{"name": "Agency or Outlet", "url": "https://..."} ],\n'
        '  "chapters": [\n'
        "    {\n"
        '      "chapter_id": "ch00_short_slug (lowercase a-z0-9_, <=48 chars)",\n'
        '      "kind": "intro | trap | defense",\n'
        '      "chapter_title": "6-56 chars, crisp, no ellipsis",\n'
        '      "card_kicker": "INTRO | TRAP #01..#05 | THE PLAYBOOK (<=24 chars)",\n'
        '      "card_subtitle": "10-105 chars, punchy subtitle",\n'
        '      "hud_chapter_label": "6-42 chars, e.g. TRAP 01 / 05 - SHORT NAME",\n'
        '      "show_title_card": false for intro / true for trap and defense,\n'
        '      "threat_level": null for intro/defense, exact ladder int for traps,\n'
        '      "threat_label": null for intro/defense, exact ladder label for traps,\n'
        '      "source_name": "Primary agency/outlet name",\n'
        '      "source_url": "https://canonical-url-from-dossier",\n'
        '      "verified_facts": ["3 to 6 factual bullets strictly from dossier, each 20-260 chars"],\n'
        '      "red_flag": "the ONE red flag viewers could spot in this case (traps only)",\n'
        '      "story_angle": "2-3 sentences: the real case arc, the twist, and the defense beat",\n'
        f'      "victim_persona": one of {[e.value for e in VictimPersona]} matching who was really targeted,\n'
        f'      "scammer_persona": one of {[e.value for e in ScammerPersona]} matching how the attacker posed,\n'
        f'      "authority_persona": one of {[e.value for e in AuthorityPersona]} matching who responded\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "RULES: Never invent URLs; use real agency/outlet HTTPS URLs from the dossier. "
        "Every trap must use a DIFFERENT real case and, where the facts allow, a different type of victim "
        "(e.g. senior, teen gamer, office worker, parent, shop owner) so the video never feels repetitive. "
        "The intro MUST NOT spoil all traps: its story_angle opens on the cold-open moment and teases ONLY the final trap."
    )
    outline = _call_gemini_json(
        prompt, api_key=api_key, primary_model=primary_model, temperature=0.45, label="outline", max_output_tokens=16384
    )
    return _normalize_outline(outline, trap_count=trap_count, topic=topic)


# ---------------------------------------------------------------------------
# Chapter normalization & validation
# ---------------------------------------------------------------------------


def _to_float(value: Any) -> float | None:
    if isinstance(value, bool):
        return None
    if isinstance(value, int | float):
        return float(value)
    if isinstance(value, str):
        m = _NUM_RE.search(value.replace(",", ""))
        if m:
            try:
                return float(m.group(0))
            except ValueError:
                return None
    return None


def _clean_text(value: Any, limit: int) -> str | None:
    if value is None:
        return None
    text = _URL_RE.sub("", str(value)).strip()
    return text[:limit].strip() or None


def _normalize_graphic(graphic: dict[str, Any], *, source_name: str) -> dict[str, Any] | None:
    """Repair common LLM graphic mistakes so per-type schema requirements hold."""
    g = {k: v for k, v in graphic.items() if k in _GRAPHIC_KEYS}
    for key, limit in _GRAPHIC_LIMITS.items():
        g[key] = _clean_text(g.get(key), limit)
    g["prefix"] = str(g.get("prefix") or "")[:4]
    g["suffix"] = str(g.get("suffix") or "")[:10]
    try:
        g["decimals"] = max(0, min(2, int(g.get("decimals") or 0)))
    except (TypeError, ValueError):
        g["decimals"] = 0
    if g.get("accent") not in {"danger", "safe", "info"}:
        g["accent"] = None
    cnt = _to_float(g.get("count_to"))
    g["count_to"] = cnt if cnt is not None and 0 <= cnt <= 1e12 else None
    for key in ("items", "item_labels"):
        vals = g.get(key) or []
        if not isinstance(vals, list):
            vals = [vals]
        g[key] = [t for t in (_clean_text(v, 90) for v in vals) if t][:6]
    icons = g.get("item_icons") or []
    g["item_icons"] = [ic if ic in ALLOWED_ICONS else "globe" for ic in icons if isinstance(ic, str)][:6]
    if not isinstance(g.get("attacker_index"), int) or isinstance(g.get("attacker_index"), bool):
        g["attacker_index"] = None

    t = g.get("type")
    if t == "headline":
        g["kicker"] = g.get("kicker") or source_name[:48]
        if not g.get("title"):
            return None
        if g.get("highlight"):
            hay = f"{g.get('title') or ''} {g.get('body') or ''}".lower()
            if str(g["highlight"]).lower() not in hay:
                g["highlight"] = None
    elif t == "stat":
        g["source"] = g.get("source") or source_name[:96]
        if g.get("count_to") is None or not g.get("title"):
            if g.get("title"):
                g.update({"type": "headline", "kicker": g.get("kicker") or source_name[:48], "count_to": None, "highlight": None})
            else:
                return None
    elif t == "quote":
        g["body"] = g.get("body") or g.get("title")
        g["source"] = g.get("source") or source_name[:96]
        if not g.get("body"):
            return None
        g["body"] = str(g["body"])[:240]
    elif t in ("case_file", "timeline"):
        n = min(len(g["items"]), len(g["item_labels"]))
        hi = 5 if t == "case_file" else 6
        g["items"], g["item_labels"] = g["items"][: min(n, hi)], g["item_labels"][: min(n, hi)]
        if not g.get("title"):
            g["title"] = source_name[:140]
        if len(g["items"]) < 3:
            raw_items = [x for x in (graphic.get("items") or []) if isinstance(x, str)]
            items = [t2 for t2 in (_clean_text(x, 90) for x in raw_items) if t2][:6]
            if len(items) < 2:
                return None
            g.update({"type": "checklist", "items": items, "item_labels": []})
    elif t == "flow":
        g["items"] = [str(x)[:22].strip() for x in g["items"][:4] if str(x).strip()]
        if len(g["items"]) < 3:
            return None
        if g["item_icons"]:
            icons = g["item_icons"][: len(g["items"])]
            while len(icons) < len(g["items"]):
                icons.append("globe")
            g["item_icons"] = icons
        if g.get("attacker_index") is not None and g["attacker_index"] >= len(g["items"]):
            g["attacker_index"] = len(g["items"]) - 1
    elif t == "checklist":
        if not g.get("title"):
            g["title"] = "Do this now"
        if len(g["items"]) < 2:
            return None
    else:
        return None
    return g


def _normalize_chapter_blocks(chapter_dict: dict[str, Any], *, source_name: str = "Official advisory") -> dict[str, Any]:
    """Deterministic cleanup for common LLM quirks before strict Pydantic validation."""
    out = json.loads(json.dumps(chapter_dict))
    valid_sets = {e.value for e in SetId}
    valid_cams = {e.value for e in CameraMove}
    valid_moods = {e.value for e in BlockMood}
    valid_sfx = {e.value for e in SfxId}
    valid_props = {e.value for e in PropId}
    valid_ui = {e.value for e in ScreenUIType}
    valid_gtypes = {e.value for e in GraphicType}
    roles = {e.value for e in ActorRole}
    slots = {e.value for e in ActorSlot}
    faces = {e.value for e in FaceExpression}
    anims = {e.value for e in ActorAnim}

    clean_blocks: list[dict[str, Any]] = []
    prev_key: tuple[str, str] | None = None
    for block in out.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        block = {k: v for k, v in block.items() if k in _BLOCK_KEYS}
        if block.get("mood") not in valid_moods:
            block["mood"] = "investigate"
        pause = _to_float(block.get("pause_after_sec"))
        pause = 0.3 if pause is None else pause
        # Fast pacing: tiny breaths between paragraphs; only the freeze pivot gets a real beat of silence.
        block["pause_after_sec"] = max(0.35, min(1.0, pause)) if block["mood"] == "freeze" else max(0.0, min(0.45, pause))

        shots_out: list[dict[str, Any]] = []
        for shot in block.get("shots") or []:
            if not isinstance(shot, dict):
                continue
            nar = str(shot.get("narration_text") or shot.get("narration") or shot.get("text") or "").strip()
            shot = {k: v for k, v in shot.items() if k in _SHOT_KEYS}
            nar = _LET_US_RE.sub(lambda m: f"{m.group(1)}et's", nar)
            nar = _URL_RE.sub("", nar).strip()
            shot["narration_text"] = nar[:360]
            hold = _to_float(shot.get("hold_sec"))
            hold = 0.0 if hold is None else hold
            if shot.get("sfx") not in valid_sfx:
                shot["sfx"] = "none"
            if shot.get("beat_label"):
                shot["beat_label"] = _clean_text(shot["beat_label"], 34)

            graphic = shot.get("graphic")
            fixed_graphic = None
            if isinstance(graphic, dict) and graphic.get("type") in valid_gtypes:
                fixed_graphic = _normalize_graphic(graphic, source_name=source_name)
            if fixed_graphic is not None:
                shot.update(
                    {
                        "graphic": fixed_graphic,
                        "set_id": None,
                        "camera_move": "static",
                        "actors": [],
                        "screen_ui": None,
                        "props": [],
                        "beat_label": None,
                    }
                )
                hold = max(0.0, min(0.8, hold))
                prev_key = None
            else:
                shot["graphic"] = None
                if shot.get("set_id") not in valid_sets:
                    shot["set_id"] = "living_room_night"
                if shot.get("camera_move") not in valid_cams:
                    shot["camera_move"] = "static"
                ui = shot.get("screen_ui")
                if isinstance(ui, dict) and ui.get("type") in valid_ui:
                    ui = {k: v for k, v in ui.items() if k in _SCREEN_KEYS}
                    ui["header"] = _clean_text(ui.get("header"), 80) or "Alert"
                    ui["body"] = _clean_text(ui.get("body"), 280) or ui["header"]
                    ui["highlight_red_text"] = _clean_text(ui.get("highlight_red_text"), 120)
                    ui["badge_text"] = _clean_text(ui.get("badge_text"), 36)
                    for amt in ("amount_start", "amount_end"):
                        ui[amt] = _to_float(ui.get(amt))
                    shot["screen_ui"] = ui
                else:
                    shot["screen_ui"] = None
                if shot["camera_move"] == "phone_close_up" and shot["screen_ui"] is None:
                    shot["camera_move"] = "dramatic_zoom"
                if shot["set_id"] == "giant_phone_ui":
                    shot["actors"] = []
                    shot["beat_label"] = None
                else:
                    seen_slots: set[str] = set()
                    clean_actors = []
                    for a in (shot.get("actors") or [])[:3]:
                        if not isinstance(a, dict):
                            continue
                        role = a.get("role") if a.get("role") in roles else "victim"
                        slot = a.get("slot") if a.get("slot") in slots else "center"
                        if slot in seen_slots:
                            slot = next((s for s in ("left", "right", "center") if s not in seen_slots), None)
                            if slot is None:
                                continue
                        seen_slots.add(slot)
                        clean_actors.append(
                            {
                                "role": role,
                                "slot": slot,
                                "face": a.get("face") if a.get("face") in faces else "calm",
                                "anim": a.get("anim") if a.get("anim") in anims else "idle",
                                # Accessories/outfits are cast by the renderer per chapter (seeded + persona).
                                "accessory": None,
                            }
                        )
                    shot["actors"] = clean_actors
                shot["props"] = [p for p in (shot.get("props") or []) if p in valid_props][:6]
                hold = max(0.0, min(0.6, hold))

                # Never repeat the same (set, pose) back-to-back: vary the pose or the set deterministically.
                anim = shot["actors"][0]["anim"] if shot["actors"] else "none"
                key = (shot["set_id"], anim)
                if key == prev_key and shot["set_id"] != "giant_phone_ui":
                    if shot["actors"]:
                        shot["actors"][0]["anim"] = next(a for a in _ALT_ANIMS if a != anim)
                    elif shot["screen_ui"] is not None:
                        shot["set_id"] = "giant_phone_ui"
                    else:
                        shot["set_id"] = next(s for s in _ALT_SETS if s != shot["set_id"])
                    anim = shot["actors"][0]["anim"] if shot["actors"] else "none"
                    key = (shot["set_id"], anim)
                prev_key = key

            if not shot["narration_text"]:
                hold = max(0.6, min(1.5, hold if hold > 0 else 0.8))
            shot["hold_sec"] = round(hold, 2)
            shots_out.append(shot)

        # Schema caps 14 shots per block: split oversized paragraphs instead of failing validation.
        for i in range(0, len(shots_out), 14):
            part = shots_out[i : i + 14]
            if part:
                clean_blocks.append({**block, "shots": part})
    out["blocks"] = clean_blocks[:12]
    return out


def _editorial_check_chapter(
    ch: LongformChapter, target_min: int, target_max: int
) -> tuple[list[str], list[str]]:
    """Return (hard_issues, soft_issues). Soft issues trigger retries but never fail the run."""
    hard: list[str] = []
    soft: list[str] = []
    wc = ch.word_count()
    shots = ch.all_shots()
    narrated = [s for s in shots if s.narration_text.strip()]
    if wc < target_min or wc > target_max:
        hard.append(f"Word count {wc} outside allowed range [{target_min}, {target_max}].")
    long_shots = [s for s in narrated if s.word_count() > MAX_WORDS_PER_SHOT]
    if long_shots:
        soft.append(
            f"{len(long_shots)} shot(s) exceed {MAX_WORDS_PER_SHOT} words - split them so a new visual lands every 2-4 seconds "
            f"(e.g. {long_shots[0].narration_text[:70]!r})."
        )
    if narrated and wc / len(narrated) > 11.5:
        soft.append(f"Average {wc / len(narrated):.1f} words per shot is too slow; aim for 6-10 words per shot (more, shorter shots).")
    if ch.kind == "intro":
        if not any(s.graphic and s.graphic.type == GraphicType.STAT for s in shots):
            soft.append("Intro should include a verified 'stat' graphic for the opening hook number.")
        first = narrated[0].narration_text if narrated else ""
        if re.match(r"^(today|in this video|welcome|hey|hi |hello|have you ever)", first.strip(), re.I):
            soft.append("Intro must open in medias res on the shocking moment - never 'Today', 'In this video', 'Welcome', 'Have you ever'.")
    elif ch.kind == "trap":
        gtypes = {s.graphic.type for s in shots if s.graphic is not None}
        if len(gtypes) < 2:
            hard.append(f"Trap chapter needs >= 2 distinct graphic types (e.g. headline + flow/case_file), got {sorted(gtypes)}.")
        moods = {b.mood for b in ch.blocks}
        if BlockMood.FREEZE not in moods or BlockMood.DEFENSE not in moods:
            hard.append("Trap chapter needs both a 'freeze' pivot block (spot-the-red-flag beat) and a 'defense' block.")
        if len(shots) < 20:
            soft.append(f"Only {len(shots)} shots; fast pacing needs 26-34 shots in a trap chapter.")
    elif ch.kind == "defense":
        if not any(s.graphic and s.graphic.type == GraphicType.CHECKLIST for s in shots):
            hard.append("Defense chapter must include a 'checklist' graphic.")
        if not any(b.mood == BlockMood.RESOLVE for b in ch.blocks):
            hard.append("Defense chapter must end with a 'resolve' mood block.")
    return hard, soft


def _chapter_spec(kind: str, trap_count: int, extra_words: int = 0) -> tuple[int, int, int, int, str]:
    hard_min, hard_max, p_min, p_max = CHAPTER_WORDS[kind]
    if kind == "trap":
        bonus = TRAP_WORD_BONUS.get(trap_count, 0) + extra_words
        hard_min, hard_max, p_min, p_max = hard_min + bonus, hard_max + bonus, p_min + bonus, p_max + bonus
    if kind == "intro":
        hint = (
            "9-13 shots across 2 blocks (~25-30 seconds total): "
            "cold_open = FIRST LINE (<= 12 words) drops us into the most shocking real moment with a number, name or $ amount; "
            "then a stat graphic, then rapid-fire stakes. tension = promise the escalation ('five traps, each worse than the last'), "
            "tease ONLY the final trap with an open question, then slam straight into Trap 1."
        )
    elif kind == "defense":
        hint = (
            "18-26 shots across 3-4 blocks: defense = 'the 60-second playbook' with evidence quote/stat + checklist graphic "
            "(each step concrete: what to tap, what to say, who to call); finish with a 'resolve' block that recaps in one "
            "punchy line, asks viewers which trap almost got them (comment prompt) and ends with one confident sign-off line."
        )
    else:
        hint = (
            "26-34 shots across 5-6 blocks (a new visual every 2-4 seconds): "
            "investigate (HOOK line on the moment of loss, then the real case anchor with headline/case_file/timeline graphic) -> "
            "tension (3D recreation of the attack step by step + phone screen_ui + flow graphic of how the money/data moves) -> "
            "impact (the breach/loss with exact verified numbers) -> "
            "freeze (interactive pivot: 'Pause. Can you spot the red flag?' then reveal it in one short line) -> "
            "defense (2-3 concrete agency-backed steps) ending with a one-line CLIFFHANGER bridge into the next chapter."
        )
    return hard_min, hard_max, p_min, p_max, hint


def generate_chapter(
    blueprint: dict[str, Any],
    *,
    chapter_index: int,
    total_chapters: int,
    next_title: str | None,
    dossier: str,
    api_key: str,
    primary_model: str = DEFAULT_MODEL,
    max_retries: int = 4,
    trap_count: int = 5,
    extra_words: int = 0,
    final_title: str | None = None,
) -> LongformChapter:
    """Generate and strictly validate one schema-2.x chapter with retry feedback."""
    kind = blueprint["kind"]
    hard_min, hard_max, p_min, p_max, shot_hint = _chapter_spec(kind, trap_count, extra_words)

    base_meta = {k: blueprint.get(k) for k in (
        "chapter_id", "kind", "chapter_title", "card_kicker", "card_subtitle", "hud_chapter_label",
        "show_title_card", "threat_level", "threat_label", "source_name", "source_url", "verified_facts",
        "victim_persona", "scammer_persona", "authority_persona",
    )}
    enum_ref = (
        f"SetId: {[e.value for e in SetId]}\n"
        f"CameraMove: {[e.value for e in CameraMove]}\n"
        f"ActorRole: {[e.value for e in ActorRole]} | ActorSlot: {[e.value for e in ActorSlot]}\n"
        f"FaceExpression: {[e.value for e in FaceExpression]} | ActorAnim: {[e.value for e in ActorAnim]}\n"
        f"ScreenUIType: {[e.value for e in ScreenUIType]} | PropId: {[e.value for e in PropId]} | SfxId: {[e.value for e in SfxId]}\n"
        f"BlockMood: {[e.value for e in BlockMood]}\n"
        f"GraphicType: {[e.value for e in GraphicType]} | Icons (for flow): {sorted(ALLOWED_ICONS)}"
    )
    is_mid_trap = kind == "trap" and int(blueprint.get("threat_level") or 0) in (7, 8) and final_title
    rehook = (
        f"- MID-VIDEO RE-HOOK: somewhere in this chapter add ONE short line teasing the final trap ('{final_title}') "
        "so viewers stay to the end.\n"
        if is_mid_trap
        else ""
    )

    feedback = ""
    best: tuple[LongformChapter, list[str]] | None = None
    for attempt in range(1, max_retries + 1):
        fb_block = f"FIX THESE ISSUES FROM PREVIOUS ATTEMPT:\n{feedback}\n\n" if feedback else ""
        prompt = (
            f"Write chapter {chapter_index + 1} of {total_chapters} for a fast-paced TrapBlock YouTube documentary.\n"
            f"CHAPTER BLUEPRINT:\n{json.dumps(base_meta, indent=2)}\n"
            f"STORY ANGLE: {blueprint.get('story_angle', '')}\n"
            f"RED FLAG TO TEACH: {blueprint.get('red_flag', '')}\n"
            f"NEXT CHAPTER: {next_title or '(end of video)'}\n\n"
            f"VERIFIED DOSSIER (ONLY use facts from here; attribute claims cleanly):\n{dossier[:7000]}\n\n"
            f"TARGET: {p_min}-{p_max} narration words (hard limits {hard_min}-{hard_max}). {shot_hint}\n\n"
            "RETENTION & STYLE RULES (viewers leave the moment it feels slow):\n"
            "- Narrate like a gripping, modern true-crime YouTuber: energetic, second person ('you') for recreations, present tense, "
            "zero filler, zero throat-clearing, zero repetition. Every line either raises stakes, reveals something, or teaches.\n"
            f"- ONE short clause per shot: 4-12 words, never more than {MAX_WORDS_PER_SHOT}. Chain shots into flowing sentences by "
            "omitting the final period on continuation shots. Mix 2-word punches ('Gone. All of it.') with longer lines.\n"
            "- ALWAYS use contractions (it's, don't, you're, let's, they've). NEVER write 'Let us'. No URLs, no emojis, no ALL-CAPS words.\n"
            "- Name real brands, places and dollar amounts from the dossier - specifics are what make it feel real.\n"
            f"{rehook}"
            "VISUAL CONTRACT:\n"
            "- Each shot has EITHER graphic (set_id=null, actors=[], screen_ui=null, props=[], camera_move='static') "
            "OR set_id (graphic=null). hold_sec: 0 for narrated 3D shots, 0.2-0.5 for graphics, 0.8 for a silent beat.\n"
            "- pause_after_sec: 0.1-0.3 for normal blocks; 0.6-0.9 ONLY for the freeze block.\n"
            "- Graphic rules: headline needs kicker+title (highlight must appear verbatim in title/body); stat needs count_to+title+source; "
            "quote needs body+source; case_file needs title+3-5 items+matching item_labels; flow needs 3-4 items (<=22 chars each)+item_icons+attacker_index; "
            "timeline needs title+3-6 items+matching item_labels; checklist needs title+2-6 items.\n"
            "- Alternate visuals constantly: 3D scene -> phone screen_ui close-up -> evidence graphic -> 3D reaction. "
            "Never two graphics of the same type back-to-back. Use >= 4 distinct set_ids in trap chapters and pick sets that "
            "match the story (gamer_bedroom for gaming/teen scams, checkout_counter for gift cards, parking_lot_qr for QR codes, "
            "cyber_ops_center for investigators/defense, front_door_delivery for parcels, split_screen_call for phone calls).\n"
            "- Vary camera_move every shot (whip_pan, dramatic_zoom, orbit_reveal, phone_close_up with screen_ui, shake_impact on losses, "
            "freeze_frame on the red flag). Use sfx on key beats (pop_msg, phone_buzz, cash_drain, glitch_zap, bass_drop, whoosh).\n"
            "- Never repeat the same (set_id, first actor anim) back-to-back. giant_phone_ui has actors=[]. phone_close_up requires screen_ui.\n"
            "- Actors: do NOT set accessory (the renderer casts outfits). Scammer faces: evil_grin/smug (shocked when caught).\n\n"
            f"ALLOWED ENUMS:\n{enum_ref}\n\n"
            f"{fb_block}"
            'Return strict JSON: {"blocks": [ {"mood": "...", "pause_after_sec": 0.2, "shots": [ ... ]} ] }'
        )
        try:
            parsed = _call_gemini_json(
                prompt,
                api_key=api_key,
                primary_model=primary_model,
                temperature=0.6,
                max_output_tokens=24576,
                attempts=2,
                label=f"chapter {chapter_index:02d}",
            )
            blocks = parsed.get("blocks")
            if blocks is None and isinstance(parsed.get("chapter"), dict):
                blocks = parsed["chapter"].get("blocks")
            candidate_dict = {**base_meta, "blocks": blocks or []}
            normalized = _normalize_chapter_blocks(candidate_dict, source_name=str(base_meta.get("source_name") or ""))
            ch = LongformChapter.model_validate(normalized)
            hard, soft = _editorial_check_chapter(ch, hard_min, hard_max)
            if not hard and not soft:
                print(
                    f"OK: Chapter {chapter_index:02d} ({ch.chapter_id}) validated on attempt {attempt}: "
                    f"{ch.word_count()} words, {len(ch.all_shots())} shots"
                )
                return ch
            if not hard and (best is None or len(soft) < len(best[1])):
                best = (ch, soft)
            feedback = "\n".join(f"- {x}" for x in (*hard, *soft))
        except Exception as exc:
            if is_quota_exhausted_error(str(exc)) and "stopping" in str(exc):
                raise
            feedback = f"- Validation error: {str(exc)[:1500]}"
        print(f"  RETRY ch {chapter_index:02d} attempt {attempt}/{max_retries}: {feedback[:400]}", file=sys.stderr)

    if best is not None:
        ch, soft = best
        print(
            f"OK: Chapter {chapter_index:02d} ({ch.chapter_id}) accepted with soft pacing notes: "
            f"{ch.word_count()} words, {len(ch.all_shots())} shots ({'; '.join(soft)[:240]})"
        )
        return ch
    raise RuntimeError(f"Chapter {chapter_index:02d} ({base_meta['chapter_id']}) failed after {max_retries} attempts: {feedback}")


# ---------------------------------------------------------------------------
# Assembly
# ---------------------------------------------------------------------------


def _narrator_payload() -> dict[str, Any]:
    return {
        "engine": "auto",
        "gemini_model": "gemini-3.8-flash-tts",
        "gemini_voice": "Charon",
        "style_notes": (
            "A gripping modern true-crime YouTube narrator: energetic, confident and brisk (about 165 words per "
            "minute), punchy on short lines, urgent during attacks, a tiny beat before reveals, and quick, warm "
            "reassurance on advice. Never slow, sleepy or theatrical."
        ),
        "kokoro_voice": "am_michael",
        "kokoro_speed": NARRATOR_SPEED,
    }


def _assemble_payload(
    outline: dict[str, Any], chapters: list[LongformChapter], *, thumbnail_path: str | None
) -> dict[str, Any]:
    today = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    date_slug = today.replace("-", "_")
    title = str(outline.get("title") or "Real Scams Exposed").strip()[:95]
    if len(title) < 12:
        title = f"{title} - Real Scams Exposed"[:95]
    doc_id = f"{date_slug}_{_slugify(title, max_len=48)}"[:64].strip("_")
    desc = _URL_RE.sub("", str(outline.get("description") or title)).strip()
    if "Sources:" not in desc:
        names = ", ".join(dict.fromkeys(str(s["name"]) for s in outline["sources"]))
        desc = f"{desc}\n\nSources: {names}"
    if len(desc) < 40:
        desc = f"{desc}\n\nEducational consumer-safety documentary."
    tags = [str(t).strip()[:40] for t in (outline.get("tags") or []) if str(t).strip() and "#shorts" not in str(t).lower()]
    for fallback in ("scam alert", "cybersecurity", "online safety", "scams explained", "trapblock"):
        if len(tags) >= 5:
            break
        if fallback not in tags:
            tags.append(fallback)
    return {
        "schema_version": LONGFORM_SCHEMA_VERSION,
        "documentary_id": doc_id,
        "published_date": today,
        "title": title,
        "description": desc[:3800],
        "pinned_comment": str(outline.get("pinned_comment") or "").strip()[:280] or None,
        "tags": tags[:25],
        "entity_tags": [str(t).strip()[:40] for t in (outline.get("entity_tags") or [])[:15] if str(t).strip()],
        "thumbnail_path": thumbnail_path,
        "thumbnail_text": outline.get("thumbnail_text"),
        "narrator": _narrator_payload(),
        "caption_mode": "cc_only",
        "title_card_sec": TITLE_CARD_SEC,
        "end_screen_sec": END_SCREEN_SEC,
        "sources": outline["sources"][:20],
        "chapters": [c.model_dump(mode="json") for c in chapters],
    }


def generate_documentary(
    *,
    topic: str | None,
    trap_count: int = 5,
    drafts_dir: Path = Path("longform_drafts"),
    thumbnail_path: str | None = None,
    primary_model: str = DEFAULT_MODEL,
    api_key: str | None = None,
) -> tuple[LongformDocumentary, Path]:
    """End-to-end autonomous research + validated schema-2.x documentary draft creation."""
    keys = get_gemini_api_keys(api_key)
    if not keys:
        raise RuntimeError("GEMINI_API_KEY, GEMINI_API_KEY1, or GEMINI_API_KEY2 is required for autonomous documentary generation.")
    key = keys[0]
    if trap_count not in THREAT_LADDER:
        raise ValueError(f"trap_count must be one of {sorted(THREAT_LADDER)}, got {trap_count}")

    chosen_topic = (topic or "").strip() or discover_topic_from_feeds(
        drafts_dir=drafts_dir, api_key=key, primary_model=primary_model
    )
    print(f"TOPIC: {chosen_topic}")

    dossier, _refs = research_topic(chosen_topic, trap_count=trap_count, api_key=key, primary_model=primary_model)
    outline: dict[str, Any] | None = None
    last_exc: Exception | None = None
    for attempt in range(1, 4):
        try:
            outline = build_outline(chosen_topic, dossier, trap_count=trap_count, api_key=key, primary_model=primary_model)
            break
        except Exception as exc:
            if "stopping to preserve quality" in str(exc):
                raise
            last_exc = exc
            print(f"  RETRY outline attempt {attempt}/3: {exc}", file=sys.stderr)
    if outline is None:
        raise RuntimeError(f"Outline generation failed: {last_exc}")
    print(f"OUTLINE: {outline.get('title')!r} | thumbnail_text={outline.get('thumbnail_text')!r}")

    blueprints = outline["chapters"]
    final_title = blueprints[-2]["chapter_title"] if len(blueprints) >= 3 else None
    chapters: list[LongformChapter] = []
    for idx, bp in enumerate(blueprints):
        nxt = blueprints[idx + 1]["chapter_title"] if idx + 1 < len(blueprints) else None
        chapters.append(
            generate_chapter(
                bp,
                chapter_index=idx,
                total_chapters=len(blueprints),
                next_title=nxt,
                dossier=dossier,
                api_key=key,
                primary_model=primary_model,
                trap_count=trap_count,
                final_title=final_title,
            )
        )

    doc = LongformDocumentary.model_validate(_assemble_payload(outline, chapters, thumbnail_path=thumbnail_path))

    # Runtime guard: expand the thinnest trap chapter(s) until the draft clears the 8-minute floor.
    for round_idx in range(1, MAX_EXPANSION_ROUNDS + 1):
        est = doc.estimated_total_duration_sec()
        if est >= MIN_ESTIMATED_SEC:
            break
        trap_idxs = [i for i, c in enumerate(chapters) if c.kind == "trap"]
        target = min(trap_idxs, key=lambda i: chapters[i].word_count())
        deficit_words = int((MIN_ESTIMATED_SEC - est) * 2.4 * NARRATOR_SPEED) + 30
        print(
            f"  EXPAND round {round_idx}: est {est:.0f}s < {MIN_ESTIMATED_SEC:.0f}s; regenerating chapter {target:02d} "
            f"with +{deficit_words} words",
            file=sys.stderr,
        )
        nxt = blueprints[target + 1]["chapter_title"] if target + 1 < len(blueprints) else None
        try:
            longer = generate_chapter(
                blueprints[target],
                chapter_index=target,
                total_chapters=len(blueprints),
                next_title=nxt,
                dossier=dossier,
                api_key=key,
                primary_model=primary_model,
                trap_count=trap_count,
                extra_words=min(120, deficit_words),
                final_title=final_title,
            )
        except Exception as exc:
            print(f"  WARN: expansion failed ({exc}); keeping current chapter.", file=sys.stderr)
            continue
        if longer.word_count() > chapters[target].word_count():
            chapters[target] = longer
            doc = LongformDocumentary.model_validate(_assemble_payload(outline, chapters, thumbnail_path=thumbnail_path))

    est = doc.estimated_total_duration_sec()
    if est < 485.0:
        raise RuntimeError(f"Draft too short for the 8-minute long-form floor: estimated {est:.0f}s.")

    drafts_dir.mkdir(parents=True, exist_ok=True)
    safe_name = os.path.basename(f"{doc.documentary_id}.json")
    root_res = drafts_dir.resolve()
    dest = (root_res / safe_name).resolve()
    if not str(dest).startswith(str(root_res) + os.sep):
        raise ValueError(f"Refusing path outside {root_res}: {dest}")
    dest.write_text(json.dumps(doc.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")

    print(
        f"OK: Generated validated documentary {dest} ({len(doc.chapters)} chapters, "
        f"{doc.total_shot_count()} shots, {doc.total_word_count()} words, est ~{est / 60:.1f} min)"
    )
    for warn in stiff_phrase_report(doc)[:10]:
        print(f"  STYLE WARN: {warn}")
    return doc, dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Autonomous TrapBlock long-form documentary researcher & writer.")
    parser.add_argument("--topic", type=str, default="", help="Optional topic (auto-picked if empty).")
    parser.add_argument("--trap-count", type=int, choices=[3, 4, 5], default=5)
    parser.add_argument("--drafts-dir", type=Path, default=Path("longform_drafts"))
    parser.add_argument("--thumbnail-path", type=str, default=None)
    parser.add_argument("--model", type=str, default=DEFAULT_MODEL)
    parser.add_argument("--github-output", action="store_true")
    args = parser.parse_args(argv)

    doc, dest = generate_documentary(
        topic=args.topic or None,
        trap_count=args.trap_count,
        drafts_dir=args.drafts_dir,
        thumbnail_path=args.thumbnail_path or None,
        primary_model=args.model,
    )
    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        rel_path = f"{args.drafts_dir.as_posix().rstrip('/')}/{dest.name}"
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
            fh.write(f"documentary_path={rel_path}\n")
            fh.write(f"documentary_id={doc.documentary_id}\n")
            fh.write(f"title={doc.title}\n")
            fh.write(f"estimated_sec={doc.estimated_total_duration_sec():.0f}\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
