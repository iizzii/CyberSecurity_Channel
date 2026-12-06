"""Autonomous GitHub Actions researcher & screenplay writer for TrapBlock long-form documentaries.

Produces a strictly validated schema-2.x :class:`LongformDocumentary` JSON from scratch using:
  1. Verified research: Gemini with Google Search grounding (plus fallback to primary feeds
     in ``src/ingest/feeds.py`` when no explicit topic is supplied or search is unavailable).
  2. Packaging & chapter blueprint: builds a 7-chapter documentary arc (short <=65-word cold-open
     intro teasing only the final trap, escalating trap chapters from 5/10 to 10/10 each anchored
     in a distinct documented case, and a concrete defense playbook).
  3. Chapter-by-chapter screenplay generation: generates and validates each chapter independently
     against :class:`LongformChapter` + editorial checks (contractions, evidence graphics variety,
     3D set variety, accessory continuity, pacing rhythm) with targeted retry feedback.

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
    CameraMove,
    FaceExpression,
    PropId,
    ScreenUIType,
    SetId,
    SfxId,
)

DEFAULT_MODEL = "gemini-3.5-flash"
FAILOVER_MODELS: tuple[str, ...] = (
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-3.8-flash",
)
ROLE_DEFAULT_ACC: dict[str, str] = {
    "victim": "glasses",
    "scammer": "hoodie",
    "authority": "badge",
    "bystander": "cap",
}
THREAT_LADDER: dict[int, list[tuple[int, str]]] = {
    3: [(5, "ELEVATED"), (8, "CRITICAL"), (10, "MAXIMUM")],
    4: [(5, "ELEVATED"), (7, "SEVERE"), (8, "CRITICAL"), (10, "MAXIMUM")],
    5: [(5, "ELEVATED"), (6, "HIGH"), (7, "SEVERE"), (8, "CRITICAL"), (10, "MAXIMUM")],
}
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_LET_US_RE = re.compile(r"\b([Ll])et\s+us\b(?!\s+know\b)")
_URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)


def _redact(text: str, secret: str) -> str:
    return text.replace(secret, "***REDACTED***") if secret and len(secret) >= 6 else text


def _slugify(text: str, max_len: int = 44) -> str:
    slug = _SLUG_RE.sub("_", text.lower()).strip("_")
    slug = re.sub(r"_+", "_", slug)
    return (slug[:max_len].strip("_") or "cybersecurity_deep_dive")


def _parse_json_response(raw: str) -> dict[str, Any]:
    text = raw.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    try:
        obj = json.loads(text)
    except json.JSONDecodeError:
        start, end = text.find("{"), text.rfind("}")
        if start == -1 or end <= start:
            raise
        obj = json.loads(text[start : end + 1])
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
    max_output_tokens: int = 8192,
) -> tuple[str, str, list[dict[str, str]]]:
    """Invoke Gemini via ``google-genai`` with model failover; returns (text, model, sources)."""
    from google import genai
    from google.genai import types

    models: list[str] = []
    for m in (primary_model, *FAILOVER_MODELS):
        if m and m not in models:
            models.append(m)

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=110_000))
    last_err = ""
    for model_name in models:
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
                last_err = _redact(f"{type(exc).__name__}: {str(exc)[:280]}", api_key)
                print(
                    f"  WARN: model={model_name} search={use_search} attempt={attempt + 1} failed: {last_err}",
                    file=sys.stderr,
                )
                if (
                    attempt == 0
                    and "404" not in last_err
                    and "400" not in last_err
                    and "429" not in last_err
                ):
                    time.sleep(2.0)
                    continue
                break
    raise RuntimeError(f"All Gemini models failed ({models}): {last_err}")


EVERGREEN_TOPICS: tuple[str, ...] = (
    "SIM Swapping & Port-Out Hijacks (5 Real Traps)",
    "Fake Banking & Loan Apps (5 Real Traps)",
    "Public Wi-Fi Evil Twin & Rogue Hotspot Attacks (5 Real Traps)",
    "AI Voice Cloning & Deepfake Family Scams (5 Real Traps)",
    "Password Vault & Browser Infostealer Breaches (5 Real Traps)",
    "QR Code Quishing & Parking Meter Scams (5 Real Traps)",
    "Remote Access & Fake Tech Support Takeovers (5 Real Traps)",
    "Crypto Wallet Drainers & Fake Airdrop Approvals (5 Real Traps)",
    "Home Router & Smart Device Botnet Hijacks (5 Real Traps)",
    "Pig-Butchering & Fake Trading App Scams (5 Real Traps)",
)


def _collect_covered_titles(history_path: Path, drafts_dir: Path) -> list[str]:
    titles: list[str] = []
    seen: set[str] = set()

    def add(raw_title: str) -> None:
        t = str(raw_title or "").strip()
        key = t.lower()
        if t and key not in seen:
            seen.add(key)
            titles.append(t)

    if history_path.is_file():
        hist = json.loads(history_path.read_text(encoding="utf-8"))
        for entry in hist.get("documentaries", []):
            add(entry.get("title", ""))
    if drafts_dir.is_dir():
        for p in sorted(drafts_dir.glob("*.json")):
            try:
                add(json.loads(p.read_text(encoding="utf-8")).get("title", ""))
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
    """Alternate between current verified news-feed topics and high-search evergreen cyber topics."""
    existing_titles = _collect_covered_titles(history_path, drafts_dir)
    covered = "\n".join(f"- {t}" for t in existing_titles) or "(none)"
    use_evergreen = (len(existing_titles) % 2) == 1

    if use_evergreen:
        covered_blob = " ".join(t.lower() for t in existing_titles)
        candidates = [
            t for t in EVERGREEN_TOPICS
            if not any(w in covered_blob for w in _slugify(t).split("_")[:2] if len(w) >= 4)
        ] or list(EVERGREEN_TOPICS)
        pool_lines = "\n".join(f"- {t}" for t in candidates)
        prompt = (
            "You are the executive producer for TrapBlock, a YouTube consumer-cybersecurity documentary channel.\n"
            "Pick ONE high-search evergreen documentary topic from the candidates below that has NOT been covered yet.\n\n"
            f"ALREADY COVERED:\n{covered}\n\n"
            f"HIGH-SEARCH EVERGREEN CANDIDATES:\n{pool_lines}\n\n"
            'Return strict JSON: {"topic": "<concise clear documentary premise, <= 120 chars>", "why": "<1 sentence>"}'
        )
        raw, _model, _ = _call_gemini(prompt, api_key=api_key, primary_model=primary_model, json_mode=True, temperature=0.3)
        chosen = str(_parse_json_response(raw).get("topic") or "").strip() or candidates[0]
        return chosen

    from src.ingest.feeds import fetch_verified_feeds

    items, _warnings = fetch_verified_feeds(max_age_days=21)
    items = items[:24]
    feed_lines = "\n".join(f"- [{it.source_name}] {it.title}" for it in items) or "(feeds empty)"
    prompt = (
        "You are the executive producer for TrapBlock, a YouTube consumer-cybersecurity documentary channel.\n"
        "Pick ONE high-stakes, broadly clickable >8-minute documentary topic about real consumer scams or hacks "
        "(e.g., '5 Real Traps' or 'How Criminals ...') inspired by current verified security news below.\n"
        "Do NOT repeat or closely overlap already-covered documentaries.\n\n"
        f"ALREADY COVERED:\n{covered}\n\n"
        f"RECENT PRIMARY SECURITY HEADLINES (FTC, FBI IC3, CISA, BleepingComputer, Krebs, NCSC):\n{feed_lines}\n\n"
        'Return strict JSON: {"topic": "<concise clear documentary premise, <= 120 chars>", "why": "<1 sentence>"}'
    )
    raw, _model, _ = _call_gemini(prompt, api_key=api_key, primary_model=primary_model, json_mode=True, temperature=0.4)
    chosen = str(_parse_json_response(raw).get("topic") or "").strip()
    if not chosen:
        raise RuntimeError("Could not pick a documentary topic from feeds.")
    return chosen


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
        f"(FTC, FBI IC3, CISA, DOJ, SEC, FCC, UK NCA, NCSC, Microsoft/Google security blogs, KrebsOnSecurity, BleepingComputer, court filings):\n\n"
        f"TOPIC: {topic}\n\n"
        f"Deliver a crisp, structured fact-check dossier containing:\n"
        f"1. INTRO HOOK STAT: 1–2 headline statistics (e.g. FBI IC3 or FTC latest annual loss/complaint numbers) with exact year and agency.\n"
        f"2. {trap_count} DISTINCT REAL-WORLD TRAPS ordered from most common/accessible (threat 5/10) to most dangerous/hardest to stop (threat 10/10).\n"
        f"   For EACH trap provide:\n"
        f"   - Mechanism in plain English\n"
        f"   - ONE real, documented, public case (date, location/company, exact verified figures, outcome/sentence if any)\n"
        f"   - Concrete consumer defense backed by a named agency (FTC/CISA/FCC/Microsoft/Google)\n"
        f"   - Exact canonical primary source name + HTTPS URL\n"
        f"   - Caveats: explicitly note anything unconfirmed or claimed only by attackers so the script never overstates it.\n"
        f"3. DEFENSE PLAYBOOK EVIDENCE: 2 verified stats or direct short official quotes proving what stops these traps, with source name, date and URL.\n\n"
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
            max_output_tokens=6000,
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
            max_output_tokens=6000,
        )
        return dossier, []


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
        "You are the showrunner for TrapBlock (16:9 YouTube cybersecurity documentaries).\n"
        "Using ONLY the verified research dossier below, output a single JSON object defining the documentary "
        f"packaging and {trap_count + 2} chapters (1 intro + {trap_count} traps + 1 defense playbook).\n\n"
        f"TOPIC: {topic}\nDATE: {today}\nESCALATING THREAT LADDER: {ladder_desc}\n\n"
        f"VERIFIED DOSSIER:\n{dossier}\n\n"
        "REQUIRED JSON SHAPE:\n"
        "{\n"
        '  "title": "12-95 chars, high-curiosity educational title, NO URLs, NO #Shorts",\n'
        '  "description": "40-1500 chars, compelling summary + 1-line educational disclaimer + plain-text Sources: line, NO URLs, NO timestamps, NO #Shorts",\n'
        '  "pinned_comment": "1 engaging debate question <= 240 chars",\n'
        '  "tags": ["10-18 search tags, each <= 36 chars, no #Shorts"],\n'
        '  "entity_tags": ["5-12 short entity slugs"],\n'
        '  "sources": [{"name": "Agency or Outlet", "url": "https://..."} ],\n'
        '  "chapters": [\n'
        "    {\n"
        '      "chapter_id": "ch00_short_slug (lowercase a-z0-9_, <=48 chars)",\n'
        '      "kind": "intro | trap | defense",\n'
        '      "chapter_title": "6-56 chars, crisp, no ellipsis",\n'
        '      "card_kicker": "INTRO | TRAP #01..#05 | THE PLAYBOOK (<=24 chars)",\n'
        '      "card_subtitle": "10-105 chars, punchy subtitle",\n'
        '      "hud_chapter_label": "6-42 chars, e.g. TRAP 01 / 05 · SHORT NAME",\n'
        '      "show_title_card": false for intro / true for trap and defense,\n'
        '      "threat_level": null for intro/defense, exact ladder int for traps,\n'
        '      "threat_label": null for intro/defense, exact ladder label for traps,\n'
        '      "source_name": "Primary agency/outlet name",\n'
        '      "source_url": "https://canonical-url-from-dossier",\n'
        '      "verified_facts": ["3 to 6 factual bullets strictly from dossier, each 20-260 chars"],\n'
        '      "story_angle": "2-3 sentences explaining the real case arc and defense beat for this chapter"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "RULES: Never invent URLs; use real agency root/report HTTPS URLs from the dossier. "
        "Intro MUST NOT spoil all traps — its story_angle must tease ONLY the final trap."
    )
    last_outline_err: Exception | None = None
    outline: dict[str, Any] = {}
    chapters: list[dict[str, Any]] = []
    for _attempt in range(3):
        raw, _model, _ = _call_gemini(
            prompt,
            api_key=api_key,
            primary_model=primary_model,
            json_mode=True,
            temperature=0.45,
            max_output_tokens=16384,
        )
        try:
            outline = _parse_json_response(raw)
            chapters = outline.get("chapters") or []
            if len(chapters) != trap_count + 2:
                raise ValueError(f"Expected {trap_count + 2} chapters in outline, got {len(chapters)}.")
            break
        except Exception as exc:
            last_outline_err = exc
            print(f"  RETRY outline parse: {exc}", file=sys.stderr)
    else:
        raise ValueError(f"Failed to parse valid documentary outline after 3 attempts: {last_outline_err}")
    # Enforce exact threat ladder & intro card settings deterministically
    trap_i = 0
    for idx, ch in enumerate(chapters):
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
    return outline


def _normalize_graphic(graphic: dict[str, Any], default_source: str) -> dict[str, Any] | None:
    """Normalize a raw graphic dict to satisfy Graphic schema bounds & required fields."""
    valid_gtypes = {e.value for e in GraphicType}
    gtype = graphic.get("type")
    if gtype not in valid_gtypes:
        return None
    allowed_keys = {
        "type", "kicker", "title", "body", "highlight", "stamp", "source",
        "count_to", "prefix", "suffix", "decimals", "items", "item_labels",
        "item_icons", "attacker_index", "accent",
    }
    g: dict[str, Any] = {k: graphic[k] for k in allowed_keys if k in graphic and graphic[k] is not None}
    for fld, cap in (("kicker", 48), ("title", 140), ("body", 240), ("highlight", 60), ("stamp", 18), ("source", 96)):
        if fld in g:
            val = _URL_RE.sub("", str(g[fld])).strip()[:cap]
            g[fld] = val or None
    for fld, cap in (("prefix", 4), ("suffix", 10)):
        if fld in g:
            g[fld] = str(g[fld]).strip()[:cap]
    if g.get("accent") not in {"danger", "safe", "info"}:
        g["accent"] = None
    if "decimals" in g:
        try:
            g["decimals"] = max(0, min(2, int(g["decimals"])))
        except (TypeError, ValueError):
            g["decimals"] = 0
    if "count_to" in g:
        try:
            g["count_to"] = max(0.0, min(1e12, float(g["count_to"])))
        except (TypeError, ValueError):
            g["count_to"] = None

    items = [str(x).strip()[:90] for x in (g.get("items") or []) if str(x).strip()]
    labels = [str(x).strip()[:90] for x in (g.get("item_labels") or []) if str(x).strip()]
    if gtype == "headline":
        g["title"] = g.get("title") or g.get("body")
        g["kicker"] = g.get("kicker") or (g.get("source") or default_source)[:48] or "VERIFIED REPORT"
        if not g.get("title"):
            return None
        if g.get("highlight"):
            hay = f"{g.get('title') or ''} {g.get('body') or ''}".lower()
            if str(g["highlight"]).lower() not in hay:
                g["highlight"] = None
    elif gtype == "stat":
        if g.get("count_to") is None:
            return None
        g["title"] = g.get("title") or "Verified Security Metric"
        g["source"] = g.get("source") or default_source or "Primary Report"
    elif gtype == "quote":
        g["source"] = g.get("source") or default_source or "Primary Report"
        if not g.get("body"):
            return None
    elif gtype == "case_file":
        items = items[:5]
        if len(items) < 3:
            return None
        while len(labels) < len(items):
            labels.append(f"Item {len(labels) + 1}")
        g["title"] = g.get("title") or "Case File"
        g["items"] = items
        g["item_labels"] = labels[: len(items)]
    elif gtype == "timeline":
        items = items[:6]
        if len(items) < 3:
            return None
        while len(labels) < len(items):
            labels.append(f"Step {len(labels) + 1}")
        g["title"] = g.get("title") or "Attack Timeline"
        g["items"] = items
        g["item_labels"] = labels[: len(items)]
    elif gtype == "checklist":
        items = items[:6]
        if len(items) < 2:
            return None
        g["title"] = g.get("title") or "Defense Checklist"
        g["items"] = items
        g["item_labels"] = []
    elif gtype == "flow":
        items = [x[:22] for x in items[:4] if x[:22]]
        if len(items) < 3:
            return None
        g["items"] = items
        g["item_labels"] = []
        if g.get("item_icons"):
            icons = [ic if ic in ALLOWED_ICONS else "globe" for ic in g["item_icons"][: len(items)]]
            while len(icons) < len(items):
                icons.append("globe")
            g["item_icons"] = icons
        if isinstance(g.get("attacker_index"), int) and g["attacker_index"] >= len(items):
            g["attacker_index"] = len(items) - 1
    return g


def _normalize_chapter_blocks(chapter_dict: dict[str, Any]) -> dict[str, Any]:
    """Deterministic cleanup for common LLM quirks before strict Pydantic validation."""
    out = json.loads(json.dumps(chapter_dict))
    allowed_ch_keys = {
        "chapter_id", "kind", "chapter_title", "card_kicker", "card_subtitle",
        "hud_chapter_label", "show_title_card", "threat_level", "threat_label",
        "source_name", "source_url", "verified_facts", "blocks",
    }
    out = {k: v for k, v in out.items() if k in allowed_ch_keys}
    out["chapter_title"] = str(out.get("chapter_title") or "Cyber Trap Breakdown").strip()[:64]
    out["card_kicker"] = str(out.get("card_kicker") or "TRAP").strip()[:28]
    out["card_subtitle"] = str(out.get("card_subtitle") or "Real consumer defense breakdown").strip()[:120]
    out["hud_chapter_label"] = str(out.get("hud_chapter_label") or out["chapter_title"]).strip()[:44]
    if out.get("threat_label") is not None:
        out["threat_label"] = str(out["threat_label"]).strip()[:14] or None
    out["source_name"] = str(out.get("source_name") or "Primary Security Report").strip()[:80]
    facts = [str(f).strip()[:300] for f in (out.get("verified_facts") or []) if len(str(f).strip()) >= 10]
    while len(facts) < 3:
        facts.append("Verified consumer protection guidance documented by primary security agencies.")
    out["verified_facts"] = facts[:8]

    valid_sets = [e.value for e in SetId]
    valid_set_set = set(valid_sets)
    valid_cams = {e.value for e in CameraMove}
    valid_moods = {e.value for e in BlockMood}
    valid_sfx = {e.value for e in SfxId}
    valid_props = {e.value for e in PropId}
    valid_ui = {e.value for e in ScreenUIType}
    valid_roles = {e.value for e in ActorRole}
    valid_slots = {e.value for e in ActorSlot}
    valid_faces = {e.value for e in FaceExpression}
    valid_anims = [e.value for e in ActorAnim]
    valid_anim_set = set(valid_anims)

    raw_blocks = out.get("blocks") or []
    clean_blocks: list[dict[str, Any]] = []
    for block in raw_blocks:
        if not isinstance(block, dict):
            continue
        mood = block.get("mood") if block.get("mood") in valid_moods else "investigate"
        pause_sec = max(0.0, min(2.5, float(block.get("pause_after_sec", 0.45))))
        cleaned_shots: list[dict[str, Any]] = []
        for raw_shot in block.get("shots") or []:
            if not isinstance(raw_shot, dict):
                continue
            nar = str(
                raw_shot.get("narration_text")
                or raw_shot.get("narration")
                or raw_shot.get("text")
                or raw_shot.get("voiceover")
                or raw_shot.get("spoken_text")
                or raw_shot.get("script")
                or raw_shot.get("line")
                or ""
            ).strip()
            nar = _LET_US_RE.sub(lambda m: f"{m.group(1)}et's", nar)
            nar = _URL_RE.sub("", nar).strip()[:360]
            hold = max(0.0, min(4.0, float(raw_shot.get("hold_sec", 0.0))))
            if not nar and hold < 0.6:
                hold = 0.8
            sfx = raw_shot.get("sfx") if raw_shot.get("sfx") in valid_sfx else "none"
            beat_label = str(raw_shot.get("beat_label") or "").strip()[:34] or None

            shot: dict[str, Any] = {
                "narration_text": nar,
                "hold_sec": hold,
                "beat_label": beat_label,
                "sfx": sfx,
            }
            raw_g = raw_shot.get("graphic")
            norm_g = _normalize_graphic(raw_g, out["source_name"]) if isinstance(raw_g, dict) else None
            if norm_g is not None:
                shot["graphic"] = norm_g
                shot["set_id"] = None
                shot["camera_move"] = "static"
                shot["actors"] = []
                shot["screen_ui"] = None
                shot["props"] = []
                shot["beat_label"] = None
            else:
                shot["graphic"] = None
                shot["set_id"] = raw_shot.get("set_id") if raw_shot.get("set_id") in valid_set_set else "living_room_night"
                cam = raw_shot.get("camera_move") or raw_shot.get("camera")
                shot["camera_move"] = cam if cam in valid_cams else "static"
                ui = raw_shot.get("screen_ui")
                if isinstance(ui, dict) and ui.get("type") in valid_ui:
                    hdr = str(ui.get("header") or "").strip()[:80]
                    bdy = str(ui.get("body") or "").strip()[:280]
                    if hdr and bdy:
                        norm_ui: dict[str, Any] = {"type": ui["type"], "header": hdr, "body": bdy}
                        if ui.get("highlight_red_text"):
                            norm_ui["highlight_red_text"] = str(ui["highlight_red_text"]).strip()[:120] or None
                        if ui.get("badge_text"):
                            norm_ui["badge_text"] = str(ui["badge_text"]).strip()[:36] or None
                        for amt_k in ("amount_start", "amount_end"):
                            if ui.get(amt_k) is not None:
                                try:
                                    norm_ui[amt_k] = float(ui[amt_k])
                                except (TypeError, ValueError):
                                    pass
                        shot["screen_ui"] = norm_ui
                    else:
                        shot["screen_ui"] = None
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
                    for a in (raw_shot.get("actors") or [])[:3]:
                        if not isinstance(a, dict):
                            continue
                        role = a.get("role") if a.get("role") in valid_roles else "victim"
                        slot = a.get("slot") if a.get("slot") in valid_slots else "center"
                        if slot in seen_slots:
                            continue
                        seen_slots.add(slot)
                        face = a.get("face") if a.get("face") in valid_faces else "calm"
                        anim = a.get("anim") if a.get("anim") in valid_anim_set else "idle"
                        clean_actors.append(
                            {
                                "role": role,
                                "slot": slot,
                                "face": face,
                                "anim": anim,
                                "accessory": ROLE_DEFAULT_ACC.get(role, "none"),
                            }
                        )
                    shot["actors"] = clean_actors
                shot["props"] = [p for p in (raw_shot.get("props") or []) if p in valid_props][:6]
            cleaned_shots.append(shot)

        for start in range(0, len(cleaned_shots), 14):
            clean_blocks.append({"mood": mood, "pause_after_sec": pause_sec, "shots": cleaned_shots[start : start + 14]})

    # Deterministically resolve back-to-back identical (set_id, first actor anim) poses.
    prev_key: tuple[str, str] | None = None
    for block in clean_blocks:
        for shot in block["shots"]:
            if shot.get("set_id") is None:
                prev_key = None
                continue
            actors = shot.get("actors") or []
            anim = actors[0]["anim"] if actors else "none"
            key = (shot["set_id"], anim)
            if key == prev_key and shot["set_id"] != SetId.GIANT_PHONE_UI.value:
                if actors:
                    alt_anim = next((a for a in valid_anims if a != anim), "idle")
                    actors[0]["anim"] = alt_anim
                    key = (shot["set_id"], alt_anim)
                else:
                    alt_set = next((s for s in valid_sets if s != shot["set_id"] and s != SetId.GIANT_PHONE_UI.value), "dark_alley")
                    shot["set_id"] = alt_set
                    key = (alt_set, "none")
            prev_key = key

    out["blocks"] = clean_blocks[:12]
    return out


def _editorial_check_chapter(ch: LongformChapter, target_min: int, target_max: int) -> list[str]:
    issues: list[str] = []
    wc = ch.word_count()
    if wc < target_min or wc > target_max:
        issues.append(f"Word count {wc} outside target [{target_min}, {target_max}].")
    if ch.kind == "intro":
        if wc > 68:
            issues.append(f"Intro must be <= 65 words (hits Trap #1 by 25s), got {wc}.")
        if not any(s.graphic and s.graphic.type == GraphicType.STAT for s in ch.all_shots()):
            issues.append("Intro should open with a verified 'stat' graphic for the opening hook number.")
    elif ch.kind == "trap":
        gtypes = {s.graphic.type for s in ch.all_shots() if s.graphic is not None}
        if len(gtypes) < 2:
            issues.append(f"Trap chapter needs >= 2 distinct graphic types (e.g. headline + flow/case_file), got {gtypes}.")
        moods = {b.mood for b in ch.blocks}
        if BlockMood.FREEZE not in moods or BlockMood.DEFENSE not in moods:
            issues.append("Trap chapter needs both a 'freeze' pivot block (silence drop) and a 'defense' block.")
    elif ch.kind == "defense":
        if not any(s.graphic and s.graphic.type == GraphicType.CHECKLIST for s in ch.all_shots()):
            issues.append("Defense chapter must include a 'checklist' graphic.")
        if not any(b.mood == BlockMood.RESOLVE for b in ch.blocks):
            issues.append("Defense chapter must end with a 'resolve' mood block.")
    return issues


def generate_chapter(
    blueprint: dict[str, Any],
    *,
    chapter_index: int,
    total_chapters: int,
    next_title: str | None,
    dossier: str,
    api_key: str,
    primary_model: str = DEFAULT_MODEL,
    max_retries: int = 5,
) -> LongformChapter:
    """Generate and strictly validate one schema-2.x chapter with retry feedback."""
    kind = blueprint["kind"]
    if kind == "intro":
        target_min, target_max = 38, 68
        shot_hint = "4-6 shots across 2 blocks: cold_open (hook + stat graphic) and tension (tease ONLY the final trap, then launch Trap 1)."
    elif kind == "defense":
        target_min, target_max = 155, 245
        shot_hint = "11-16 shots across 3-4 blocks: defense (evidence quote/stat + checklist graphic) ending with a 'resolve' block."
    else:
        target_min, target_max = 170, 260
        shot_hint = (
            "15-22 shots across 5 blocks: investigate (real case anchor with headline/case_file/timeline graphic) -> "
            "tension (3D recreation + phone screen_ui + flow graphic) -> impact (the breach/loss) -> "
            "freeze (short music-cut pivot line!) -> defense (agency-backed steps + 1-line bridge to next chapter)."
        )

    base_meta = {k: blueprint[k] for k in (
        "chapter_id", "kind", "chapter_title", "card_kicker", "card_subtitle", "hud_chapter_label",
        "show_title_card", "threat_level", "threat_label", "source_name", "source_url", "verified_facts",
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

    feedback = ""
    for attempt in range(1, max_retries + 1):
        fb_block = f"FIX THESE ISSUES FROM PREVIOUS ATTEMPT:\n{feedback}\n\n" if feedback else ""
        prompt = (
            f"Write chapter {chapter_index + 1} of {total_chapters} for a TrapBlock YouTube documentary.\n"
            f"CHAPTER BLUEPRINT:\n{json.dumps(base_meta, indent=2)}\n"
            f"STORY ANGLE: {blueprint.get('story_angle', '')}\n"
            f"NEXT CHAPTER: {next_title or '(end of video)'}\n\n"
            f"VERIFIED DOSSIER (ONLY use facts from here; attribute claims cleanly):\n{dossier[:6500]}\n\n"
            f"TARGET: {target_min}-{target_max} narration words. {shot_hint}\n\n"
            "STYLE & CONTRACT RULES:\n"
            "- Write like a gripping true-crime documentary narrator. Vary sentence length (2-word punches + flowing 22-word sentences).\n"
            "- ALWAYS use natural contractions (it's, don't, you're, let's, they've). NEVER write 'Let us'. No URLs, no emojis, no ALL-CAPS shouting.\n"
            "- Each shot has EITHER graphic (set_id=null, actors=[], screen_ui=null, props=[], camera_move='static') "
            "OR set_id (graphic=null). Graphic shots usually have hold_sec 0.7-1.2.\n"
            "- Graphic rules: headline needs kicker+title (highlight must appear verbatim in title/body); stat needs count_to+title+source; "
            "quote needs body+source; case_file needs title+3-5 items+matching item_labels; flow needs 3-4 items (<=22 chars each)+item_icons+attacker_index; "
            "timeline needs title+3-6 items+matching item_labels; checklist needs title+2-6 items.\n"
            "- Never repeat the same (set_id, first actor anim) back-to-back. giant_phone_ui has actors=[]. phone_close_up requires screen_ui.\n"
            "- Trap chapters need >= 3 distinct set_ids and >= 2 evidence graphics of different types.\n\n"
            f"ALLOWED ENUMS:\n{enum_ref}\n\n"
            f"{fb_block}"
            'Return strict JSON: {"blocks": [ {"mood": "...", "pause_after_sec": 0.45, "shots": [ ... ]} ] }'
        )
        raw, _model, _ = _call_gemini(
            prompt, api_key=api_key, primary_model=primary_model, json_mode=True, temperature=0.55, max_output_tokens=16384
        )
        try:
            parsed = _parse_json_response(raw)
            candidate_dict = {**base_meta, "blocks": parsed.get("blocks") or []}
            normalized = _normalize_chapter_blocks(candidate_dict)
            ch = LongformChapter.model_validate(normalized)
            ed_issues = _editorial_check_chapter(ch, target_min, target_max)
            if not ed_issues:
                print(
                    f"OK: Chapter {chapter_index:02d} ({ch.chapter_id}) validated on attempt {attempt}: "
                    f"{ch.word_count()} words, {len(ch.all_shots())} shots"
                )
                return ch
            feedback = "\n".join(f"- {x}" for x in ed_issues)
        except Exception as exc:
            feedback = f"- Validation error: {exc}"
        print(f"  RETRY ch {chapter_index:02d} attempt {attempt}/{max_retries}: {feedback[:220]}", file=sys.stderr)
    raise RuntimeError(f"Chapter {chapter_index:02d} ({base_meta['chapter_id']}) failed after {max_retries} attempts: {feedback}")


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
    key = (api_key or os.environ.get("GEMINI_API_KEY") or "").strip()
    if not key:
        raise RuntimeError("GEMINI_API_KEY is required for autonomous documentary generation.")
    if trap_count not in THREAT_LADDER:
        raise ValueError(f"trap_count must be one of {sorted(THREAT_LADDER)}, got {trap_count}")

    chosen_topic = (topic or "").strip() or discover_topic_from_feeds(
        drafts_dir=drafts_dir, api_key=key, primary_model=primary_model
    )
    print(f"TOPIC: {chosen_topic}")

    dossier, _refs = research_topic(chosen_topic, trap_count=trap_count, api_key=key, primary_model=primary_model)
    outline = build_outline(chosen_topic, dossier, trap_count=trap_count, api_key=key, primary_model=primary_model)

    blueprints = outline["chapters"]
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
            )
        )

    today = datetime.now(tz=UTC).strftime("%Y-%m-%d")
    date_slug = today.replace("-", "_")
    doc_id = f"{date_slug}_{_slugify(str(outline['title']), max_len=48)}"[:64].strip("_")
    desc = _URL_RE.sub("", str(outline["description"])).strip()
    if "Sources:" not in desc:
        names = ", ".join(dict.fromkeys(str(s["name"]) for s in outline["sources"]))
        desc = f"{desc}\n\nSources: {names}"

    tags = [str(t).strip()[:40] for t in (outline.get("tags") or [])[:25] if str(t).strip()]
    for fallback_tag in ("cybersecurity", "scam prevention", "online safety", "fraud alert", "TrapBlock"):
        if len(tags) >= 5:
            break
        if fallback_tag not in tags:
            tags.append(fallback_tag)

    raw_sources = [
        {"name": str(s.get("name") or "").strip()[:80], "url": str(s.get("url") or "").strip()}
        for s in (outline.get("sources") or [])
        if isinstance(s, dict) and str(s.get("name") or "").strip() and str(s.get("url") or "").startswith(("http://", "https://"))
    ]
    if len(raw_sources) < 2:
        for ch in chapters:
            u = str(ch.source_url)
            if not any(r["url"] == u for r in raw_sources):
                raw_sources.append({"name": ch.source_name[:80], "url": u})

    payload = {
        "schema_version": LONGFORM_SCHEMA_VERSION,
        "documentary_id": doc_id,
        "published_date": today,
        "title": str(outline["title"]).strip()[:95],
        "description": desc,
        "pinned_comment": str(outline.get("pinned_comment") or "").strip()[:280] or None,
        "tags": tags,
        "entity_tags": [str(t).strip()[:40] for t in (outline.get("entity_tags") or [])[:15] if str(t).strip()],
        "thumbnail_path": thumbnail_path,
        "narrator": {
            "engine": "auto",
            "gemini_model": "gemini-3.8-flash-tts",
            "gemini_voice": "Charon",
            "kokoro_voice": "am_michael",
            "kokoro_speed": 1.0,
        },
        "caption_mode": "cc_only",
        "title_card_sec": 4.2,
        "end_screen_sec": 12.0,
        "sources": raw_sources[:20],
        "chapters": [c.model_dump(mode="json") for c in chapters],
    }
    doc = LongformDocumentary.model_validate(payload)

    drafts_dir.mkdir(parents=True, exist_ok=True)
    safe_name = os.path.basename(f"{doc.documentary_id}.json")
    root_res = drafts_dir.resolve()
    dest = (root_res / safe_name).resolve()
    if not str(dest).startswith(str(root_res) + os.sep):
        raise ValueError(f"Refusing path outside {root_res}: {dest}")
    dest.write_text(json.dumps(doc.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")

    est = doc.estimated_total_duration_sec()
    print(
        f"OK: Generated validated documentary {dest} ({len(doc.chapters)} chapters, "
        f"{doc.total_shot_count()} shots, {doc.total_word_count()} words, est ~{est / 60:.1f} min)"
    )
    for warn in stiff_phrase_report(doc)[:10]:
        print(f"  STYLE WARN: {warn}")
    return doc, dest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Autonomous TrapBlock long-form documentary researcher & writer.")
    parser.add_argument("--topic", type=str, default="", help="Optional topic (auto-picked from feeds if empty).")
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
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
