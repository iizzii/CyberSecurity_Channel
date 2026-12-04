"""Viral 5-beat Director JSON generator using ``gemini-3.8-flash`` (``google-genai`` SDK).

CRITICAL ARCHITECTURE RULE:
  The LLM NEVER generates Three.js, JavaScript, or HTML code. It outputs strictly
  validated JSON matching :class:`src.director.schema.EpisodeDirector`, with
  up to 3 automatic self-correction retries feeding exact Pydantic v2 and
  editorial pacing/compliance validation errors back to Gemini.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
import time
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.audio.pronunciation import PronunciationSanitizer
from src.director.schema import (
    ActorAnim,
    ActorRole,
    ActorSlot,
    BeatId,
    CameraMove,
    EpisodeDirector,
    FaceExpression,
    MusicMood,
    PropId,
    ScreenUIType,
    SetId,
    SfxId,
)
from src.ingest.feeds import strip_tracking_params

DEFAULT_DIRECTOR_MODEL = "gemini-3.8-flash"
DIRECTOR_FAILOVER_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.5-flash",
    "gemini-3.5-flash-lite",
    "gemini-2.5-flash",
)
# Calibrated directly from Phase 3 Kokoro am_michael @ 1.10x runs (122 raw words / ~140 spoken words = 48.74s)
MIN_RAW_WORDS = 92
MAX_RAW_WORDS = 140
MAX_SPOKEN_WORDS = 158
MIN_DISTINCT_SETS = 5

WEAK_HOOK_PREFIXES: tuple[str, ...] = (
    "today we",
    "today i",
    "according to",
    "in this video",
    "hey guys",
    "welcome back",
    "have you ever wondered",
    "breaking news",
)
_SLUG_RE = re.compile(r"[^a-z0-9]+")
_URL_STRIP_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)


def make_safe_episode_id(title: str, date_str: str | None = None) -> str:
    """Build a deterministic, path-safe episode_id matching ^[a-z0-9][a-z0-9_-]{2,63}$."""
    prefix = (date_str or datetime.now(tz=UTC).strftime("%Y-%m-%d")).replace("-", "_")
    if not re.match(r"^\d{4}_\d{2}_\d{2}$", prefix):
        prefix = datetime.now(tz=UTC).strftime("%Y_%m_%d")
    slug = _SLUG_RE.sub("_", title.lower()).strip("_")
    slug = slug[:42].rstrip("_") or "scam_alert"
    ep_id = f"{prefix}_{slug}"
    return ep_id[:63].rstrip("_")


def load_recent_set_history(
    drafts_dir: Path,
    published_dir: Path,
) -> tuple[str | None, list[str]]:
    """Return opening set_id and top sets of the most recent episode to avoid visual repetition."""
    files: list[Path] = []
    for folder in (drafts_dir, published_dir):
        if folder.is_dir():
            files.extend(folder.glob("*.json"))
    if not files:
        return None, []
    latest = max(files, key=lambda p: p.name)
    try:
        data = json.loads(latest.read_text(encoding="utf-8"))
        shots = data.get("shots") or []
        if not shots:
            return None, []
        opening_set = str(shots[0].get("set_id") or "")
        counts: dict[str, int] = {}
        for s in shots:
            sid = str(s.get("set_id") or "")
            if sid:
                counts[sid] = counts.get(sid, 0) + 1
        top_sets = [k for k, _ in sorted(counts.items(), key=lambda kv: kv[1], reverse=True)[:3]]
        return opening_set or None, top_sets
    except Exception:
        return None, []


def _build_director_prompt(
    story: dict[str, Any],
    *,
    episode_id: str,
    avoid_opening_set: str | None,
    recent_top_sets: list[str],
    feedback_errors: list[str] | None = None,
) -> str:
    enum_block = (
        f"- set_id (12 exact values): {[e.value for e in SetId]}\n"
        f"- camera_move (7 exact values): {[e.value for e in CameraMove]}\n"
        f"- beat (5 exact values): {[e.value for e in BeatId]}\n"
        f"- actor.role (4 exact values): {[e.value for e in ActorRole]}\n"
        f"- actor.slot (3 exact values, UNIQUE per shot): {[e.value for e in ActorSlot]}\n"
        f"- actor.face (6 exact values): {[e.value for e in FaceExpression]}\n"
        f"- actor.anim (10 exact values): {[e.value for e in ActorAnim]}\n"
        '- actor.accessory (optional): ["none", "hoodie", "glasses", "cap", "badge", "headset"] or null\n'
        f"- screen_ui.type (7 exact values): {[e.value for e in ScreenUIType]}\n"
        f"- props (0-4 items from 8 exact values): {[e.value for e in PropId]}\n"
        f"- sfx (10 exact values): {[e.value for e in SfxId]}\n"
        f"- music_mood (4 exact values): {[e.value for e in MusicMood]}\n"
    )

    variety_note = ""
    if avoid_opening_set:
        variety_note = (
            f"\nANTI-REPETITION RULE: The previous episode opened on set_id='{avoid_opening_set}' "
            f"(heavy sets: {recent_top_sets}). Choose a DIFFERENT opening set_id for Shot 1!\n"
        )

    retry_block = ""
    if feedback_errors:
        joined = "\n".join(f"  * {err}" for err in feedback_errors[:12])
        retry_block = (
            "\nCRITICAL — YOUR PREVIOUS JSON FAILED VALIDATION. FIX EVERY SINGLE ISSUE BELOW:\n"
            f"{joined}\n"
        )

    article_excerpt = str(story.get("article_text") or story.get("summary") or "")[:3600]
    source_name = str(story.get("source_name") or "Primary Security Alert")
    source_url = str(story.get("url") or "")
    pub_date = str(story.get("published_date") or datetime.now(tz=UTC).strftime("%Y-%m-%d"))[:10]

    return (
        "You are the showrunner and visual director for TrapBlock — a high-retention, viral "
        "blocky 3D (Roblox/low-poly) storytelling Shorts channel ('Real scams. Exposed in 45 seconds.').\n"
        "NEVER write Three.js, JavaScript, HTML, or CSS code. Output ONLY ONE strict JSON object.\n\n"
        "=== MANDATORY COMPLIANCE & POLICY RULES ===\n"
        "- Frame strictly as a dramatized real-world consumer security story & educational warning.\n"
        "- NEVER give personalized financial, investment, legal, or medical advice.\n"
        "- Stay strictly faithful to facts in the verified source below — never invent fake agencies or fake stats.\n"
        "- Title: MAX 58 characters, punchy curiosity hook, NO '#Shorts', NO '(+4)' spam, NO URLs, NO 'News246'/'News247'.\n"
        f"- Description: 2 crisp sentences summarizing the warning + plain-text 'Sources: {source_name}' at the end. "
        "ZERO URLs (no http://, https://, www., ?at_medium, or tracking params) in description or narration!\n"
        "- Never include TODO, FIXME, or placeholder text anywhere.\n\n"
        "=== MANDATORY VIRAL 5-BEAT PACING BLUEPRINT (TARGET 42-49 SECONDS TOTAL!) ===\n"
        "- Generate 16 to 19 shots (sequential shot_id 1..N). Each shot duration_sec between 1.5 and 2.8.\n"
        "- STRICT WORD COUNT BUDGET: 105 to 128 TOTAL words across ALL shots combined (5 to 8 punchy words per shot!). "
        "DO NOT EXCEED 135 total words — our TTS voice speaks ~2.6 words/second so >140 words breaks the 58s YouTube Shorts limit!\n"
        "- Use AT LEAST 6 DISTINCT set_id values across the episode.\n"
        "  1. Beat 1 — hook (Shot 1): Pattern interrupt opening mid-action with concrete stakes + matching visual. "
        "NEVER start with 'Today we...', 'According to...', 'In this video...', 'Hey guys...', or 'Breaking news'.\n"
        "  2. Beat 2 — setup (Shots 2-5): How an ordinary victim gets hooked (fast cuts, realistic screen_ui).\n"
        "  3. Beat 3 — escalation (Shots 6-12): Fast blocky 3D visual metaphors (glowing_cable, ai_voice_box, "
        "cash_stacks, data_packets, bank_balance/crypto_drain counters with numeric amount_start & amount_end, "
        "caller_id, otp_alert). Include at least one 'bass_drop' sfx climax!\n"
        "  4. Beat 4 — twist_defense (Shots 13-17): MUST include one shot with sfx='record_scratch', "
        "camera_move='freeze_frame', music_mood='freeze_cut'! Zoom into the 1 exact red flag (highlight_red_text "
        "in screen_ui) and give 1 concrete actionable defense consumers can do in 10 seconds (music_mood='defense_resolve').\n"
        "  5. Beat 5 — loop_ending (Final Shot): Final line syntactically flows straight back into Shot 1's opening "
        "words (e.g. 'Skip that check, and that is how' -> loops into Shot 1) with NO period at the end, returning "
        "visually to Shot 1's set_id framing! Include a 1-line debate question in 'pinned_comment'.\n"
        f"{variety_note}\n"
        "=== EXACT ALLOWED ENUMS (DO NOT INVENT NEW KEYS OR VALUES; extra='forbid') ===\n"
        f"{enum_block}\n"
        "=== REQUIRED TOP-LEVEL JSON KEYS ===\n"
        "schema_version ('1.0.0'), episode_id, source_url, source_name, published_date (YYYY-MM-DD), "
        "verified_facts (EXACTLY 3 strings, each 15-240 chars citing concrete receipts from the article), "
        "title (<= 58 chars), description (with 'Sources: ...' and ZERO URLs), pinned_comment, "
        "tags (4-10 short lowercase tags, no '#Shorts'), entity_tags (3-8 snake_case tags), "
        "threat_level (integer 1-10), hook_visual_match_check (explains how Shot 1 visual depicts Line 1), "
        "loop_bridge_note, shots[].\n"
        "Each shot object keys (ONLY these keys allowed): shot_id, beat, narration_text, duration_sec, "
        "set_id, camera_move, actors (list of 0-3 objects with role, slot, face, anim, accessory), "
        "screen_ui (null or object with type, header, body, highlight_red_text, amount_start, amount_end), "
        "props (list of 0-4 PropId strings), sfx, music_mood, hud_label (null or short <= 28 char badge).\n"
        "Note: On giant_phone_ui shots, keep actors=[] so the floating 3D phone screen is completely unobstructed!\n"
        f"Use exact episode_id='{episode_id}', source_url='{source_url}', source_name='{source_name}', published_date='{pub_date}'.\n"
        f"{retry_block}\n"
        "=== VERIFIED PRIMARY SOURCE ARTICLE ===\n"
        f"Source: {source_name}\n"
        f"Date: {pub_date}\n"
        f"Headline: {story.get('title', '')}\n"
        f"Suggested Hook Angle: {story.get('suggested_hook_angle', '')}\n"
        f"Article Content:\n{article_excerpt}\n"
    )


def _strip_json_fences(raw_text: str) -> dict[str, Any]:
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
        raise ValueError(f"Expected JSON object from Gemini director, got {type(parsed).__name__}")
    return parsed


def _normalize_candidate_payload(
    raw: dict[str, Any],
    *,
    episode_id: str,
    source_url: str,
    source_name: str,
    published_date: str,
    fallback_entity_tags: list[str],
) -> dict[str, Any]:
    """Enforce ground-truth citation metadata and scrub accidental tracking URLs/extra keys."""
    allowed_top = {
        "schema_version",
        "episode_id",
        "source_url",
        "source_name",
        "published_date",
        "verified_facts",
        "title",
        "description",
        "pinned_comment",
        "tags",
        "entity_tags",
        "threat_level",
        "hook_visual_match_check",
        "loop_bridge_note",
        "shots",
    }
    data = {k: v for k, v in raw.items() if k in allowed_top}
    data["schema_version"] = "1.0.0"
    data["episode_id"] = episode_id
    data["source_url"] = strip_tracking_params(source_url)
    data["source_name"] = source_name.strip()[:80]
    if re.match(r"^\d{4}-\d{2}-\d{2}$", published_date):
        data["published_date"] = published_date

    # Sanitize description strictly: strip any accidental URL and guarantee plain-text Sources credit
    desc = _URL_STRIP_RE.sub("", str(data.get("description") or "")).strip()
    desc = re.sub(r"\s{2,}", " ", desc)
    if "Sources:" not in desc:
        desc = f"{desc.rstrip('.')}." if desc else "Dramatized real-world consumer security warning."
        desc = f"{desc} Sources: {data['source_name']}"
    data["description"] = desc[:980]

    # Trim accidental #Shorts from tags
    if isinstance(data.get("tags"), list):
        cleaned_tags = [
            str(t).strip().lstrip("#")[:40]
            for t in data["tags"]
            if str(t).strip() and "shorts" not in str(t).lower()
        ]
        if len(cleaned_tags) < 3:
            cleaned_tags.extend(["scam alert", "cybersecurity", "consumer warning"])
        data["tags"] = cleaned_tags[:15]

    if not data.get("entity_tags") and fallback_entity_tags:
        data["entity_tags"] = fallback_entity_tags[:10]

    # Clamp shot numeric defaults and strip unknown keys inside shots/actors/screen_ui
    allowed_shot = {
        "shot_id", "beat", "narration_text", "duration_sec", "actual_duration_sec",
        "set_id", "camera_move", "actors", "screen_ui", "props", "sfx", "music_mood", "hud_label",
    }
    allowed_actor = {"role", "slot", "face", "anim", "accessory", "color_hex"}
    allowed_ui = {"type", "header", "body", "highlight_red_text", "amount_start", "amount_end"}
    if isinstance(data.get("shots"), list):
        norm_shots = []
        for idx, shot in enumerate(data["shots"], start=1):
            if not isinstance(shot, dict):
                continue
            s = {k: v for k, v in shot.items() if k in allowed_shot}
            s["shot_id"] = idx
            if isinstance(s.get("duration_sec"), int | float):
                s["duration_sec"] = max(1.2, min(3.0, round(float(s["duration_sec"]), 2)))
            else:
                s["duration_sec"] = 2.2
            if isinstance(s.get("hud_label"), str):
                trimmed_hud = s["hud_label"].strip()[:48]
                s["hud_label"] = trimmed_hud or None
            if isinstance(s.get("actors"), list):
                s["actors"] = [
                    {k: v for k, v in a.items() if k in allowed_actor}
                    for a in s["actors"][:3]
                    if isinstance(a, dict)
                ]
            if isinstance(s.get("screen_ui"), dict):
                ui = {k: v for k, v in s["screen_ui"].items() if k in allowed_ui}
                if isinstance(ui.get("header"), str):
                    ui["header"] = ui["header"].strip()[:80]
                if isinstance(ui.get("body"), str):
                    ui["body"] = ui["body"].strip()[:280]
                if isinstance(ui.get("highlight_red_text"), str):
                    ui["highlight_red_text"] = ui["highlight_red_text"].strip()[:120] or None
                for amt_key in ("amount_start", "amount_end"):
                    raw_amt = ui.get(amt_key)
                    if isinstance(raw_amt, str):
                        cleaned_num = re.sub(r"[^0-9.-]+", "", raw_amt)
                        try:
                            ui[amt_key] = float(cleaned_num) if cleaned_num else None
                        except ValueError:
                            ui[amt_key] = None
                s["screen_ui"] = ui
            if isinstance(s.get("props"), list):
                s["props"] = s["props"][:6]
            norm_shots.append(s)
        data["shots"] = norm_shots

    if isinstance(data.get("loop_bridge_note"), str):
        data["loop_bridge_note"] = data["loop_bridge_note"].strip()[:200] or None
    if isinstance(data.get("hook_visual_match_check"), str):
        data["hook_visual_match_check"] = data["hook_visual_match_check"].strip()[:300]
    if isinstance(data.get("pinned_comment"), str):
        data["pinned_comment"] = data["pinned_comment"].strip()[:280] or None

    return data


def check_editorial_quality(
    episode: EpisodeDirector,
    sanitizer: PronunciationSanitizer,
    *,
    avoid_opening_set: str | None = None,
) -> list[str]:
    """Return editorial pacing/variety issues beyond core Pydantic v2 schema checks."""
    errors: list[str] = []
    raw_words = episode.total_word_count()
    if raw_words < MIN_RAW_WORDS:
        errors.append(
            f"Total narration too short ({raw_words} words < {MIN_RAW_WORDS}); expand slightly to hit 40-50s."
        )
    if raw_words > MAX_RAW_WORDS:
        errors.append(
            f"Total narration too long ({raw_words} words > {MAX_RAW_WORDS}); tighten each shot to 5-7 words so TTS stays under 55s."
        )

    spoken_words = sum(len(sanitizer.sanitize(s.narration_text).split()) for s in episode.shots)
    if spoken_words > MAX_SPOKEN_WORDS:
        errors.append(
            f"Expanded TTS spoken word count too long ({spoken_words} > {MAX_SPOKEN_WORDS}); shorten acronyms/numbers or trim a few filler words."
        )

    distinct_sets = episode.distinct_sets()
    if len(distinct_sets) < MIN_DISTINCT_SETS:
        errors.append(
            f"Use at least {MIN_DISTINCT_SETS} distinct set_id values for strong visual variety (got {len(distinct_sets)})."
        )

    if avoid_opening_set and episode.shots[0].set_id.value == avoid_opening_set:
        errors.append(
            f"Shot 1 repeated previous episode's opening set_id '{avoid_opening_set}'; choose a different set_id for Shot 1."
        )

    hook_lower = episode.shots[0].narration_text.strip().lower()
    for weak in WEAK_HOOK_PREFIXES:
        if hook_lower.startswith(weak):
            errors.append(
                f"Shot 1 opens with weak phrase '{weak}...'; start mid-action with concrete stakes instead."
            )

    if not any(s.sfx == SfxId.RECORD_SCRATCH for s in episode.shots):
        errors.append("Beat 4 twist missing: include at least one shot with sfx='record_scratch'.")

    return errors


def _is_retryable_api_error(exc: Exception) -> bool:
    text = str(exc).lower()
    return any(
        needle in text
        for needle in ("404", "not found", "503", "unavailable", "504", "deadline", "429", "resource_exhausted", "overloaded")
    )


_DEGRADED_DIRECTOR_MODELS: set[str] = set()


def _call_gemini_director(
    prompt: str,
    *,
    primary_model: str,
    api_key: str,
) -> tuple[dict[str, Any], str]:
    from google import genai
    from google.genai import types

    deduped: list[str] = []
    for m in (primary_model, *DIRECTOR_FAILOVER_MODELS):
        if m and m not in deduped:
            deduped.append(m)
    models_to_try = [m for m in deduped if m not in _DEGRADED_DIRECTOR_MODELS] + [
        m for m in deduped if m in _DEGRADED_DIRECTOR_MODELS
    ]

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=45_000))
    last_err: Exception | None = None

    for model_name in models_to_try:
        for attempt in range(2):
            try:
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(
                        temperature=0.55,
                        response_mime_type="application/json",
                    ),
                )
                return _strip_json_fences(resp.text or ""), model_name
            except Exception as exc:
                last_err = exc
                print(
                    f"  WARN: director model={model_name} attempt={attempt + 1} failed: "
                    f"{type(exc).__name__}: {str(exc)[:240]}",
                    file=sys.stderr,
                )
                if _is_retryable_api_error(exc):
                    _DEGRADED_DIRECTOR_MODELS.add(model_name)
                    if attempt == 0 and "404" not in str(exc) and "504" not in str(exc):
                        time.sleep(2.0)
                        continue
                break

    raise RuntimeError(
        f"All Gemini director models failed ({models_to_try}). Last error: {last_err}"
    )


def generate_director_episode(
    story_payload: dict[str, Any],
    *,
    drafts_dir: Path = Path("drafts"),
    published_dir: Path = Path("published"),
    brand_path: Path = Path("config/brand.json"),
    pronunciation_path: Path = Path("config/pronunciation.json"),
    api_key: str | None = None,
    llm_caller: Callable[[str], tuple[dict[str, Any], str]] | None = None,
) -> tuple[EpisodeDirector, Path, str]:
    """Generate, validate (up to 3 retries), and write ``drafts/<episode_id>.json``."""
    story = story_payload.get("story", story_payload)
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    llm_cfg = brand.get("llm", {})
    primary_model = str(llm_cfg.get("director_model", DEFAULT_DIRECTOR_MODEL))
    max_retries = max(1, int(llm_cfg.get("max_validation_retries", 3)))

    if llm_caller is None:
        key = (api_key or os.environ.get("GEMINI_API_KEY", "")).strip()
        if not key:
            raise RuntimeError("GEMINI_API_KEY environment variable is required to generate Director JSON.")

        def _default_caller(prompt_text: str) -> tuple[dict[str, Any], str]:
            return _call_gemini_director(prompt_text, primary_model=primary_model, api_key=key)

        caller = _default_caller
    else:
        caller = llm_caller

    pub_date = str(story.get("published_date") or datetime.now(tz=UTC).strftime("%Y-%m-%d"))[:10]
    base_ep_id = make_safe_episode_id(str(story.get("title") or "scam_alert"), pub_date)
    episode_id = base_ep_id
    suffix = 2
    while (drafts_dir / f"{episode_id}.json").exists() or (published_dir / f"{episode_id}.json").exists():
        episode_id = f"{base_ep_id[:58]}_{suffix}"
        suffix += 1

    avoid_open, recent_top = load_recent_set_history(drafts_dir, published_dir)
    sanitizer = PronunciationSanitizer.from_file(pronunciation_path)
    source_url = str(story["url"])
    source_name = str(story.get("source_name") or "Primary Security Alert")
    fallback_tags = list(story.get("entity_tags") or [])

    feedback: list[str] = []
    used_model = primary_model
    episode: EpisodeDirector | None = None

    for attempt in range(1, max_retries + 1):
        prompt = _build_director_prompt(
            story,
            episode_id=episode_id,
            avoid_opening_set=avoid_open,
            recent_top_sets=recent_top,
            feedback_errors=feedback or None,
        )
        raw_obj, used_model = caller(prompt)
        normalized = _normalize_candidate_payload(
            raw_obj,
            episode_id=episode_id,
            source_url=source_url,
            source_name=source_name,
            published_date=pub_date,
            fallback_entity_tags=fallback_tags,
        )
        try:
            candidate = EpisodeDirector.model_validate(normalized)
        except ValidationError as exc:
            feedback = [
                f"{'.'.join(str(p) for p in err['loc'])}: {err['msg']}"
                for err in exc.errors()
            ]
            print(
                f"  WARN: Director schema attempt {attempt}/{max_retries} failed ({len(feedback)} errors): "
                f"{feedback[:3]}",
                file=sys.stderr,
            )
            continue

        editorial_errors = check_editorial_quality(
            candidate,
            sanitizer,
            avoid_opening_set=avoid_open,
        )
        if editorial_errors:
            feedback = editorial_errors
            print(
                f"  WARN: Director editorial attempt {attempt}/{max_retries} failed: {editorial_errors}",
                file=sys.stderr,
            )
            continue

        episode = candidate
        break

    if episode is None:
        raise RuntimeError(
            f"Gemini director failed Pydantic/editorial validation after {max_retries} attempts. "
            f"Last issues: {feedback}"
        )

    drafts_dir.mkdir(parents=True, exist_ok=True)
    safe_name = os.path.basename(f"{episode.episode_id}.json")
    root_res = drafts_dir.resolve()
    dest = (root_res / safe_name).resolve()
    if not str(dest).startswith(str(root_res) + os.sep):
        raise ValueError(f"Refusing path outside drafts directory: {dest}")

    dest.write_text(json.dumps(episode.model_dump(mode="json"), indent=2) + "\n", encoding="utf-8")
    spoken_count = sum(len(sanitizer.sanitize(s.narration_text).split()) for s in episode.shots)
    print(
        f"OK: Generated validated draft {dest} (model={used_model}, {len(episode.shots)} shots, "
        f"{len(episode.distinct_sets())} sets, {episode.total_word_count()} raw / {spoken_count} spoken words, "
        f"title={episode.title!r})"
    )
    return episode, dest, used_model


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Generate strict Pydantic v2 Director JSON using Gemini.")
    parser.add_argument("--story", type=Path, required=True, help="Path to selected_story.json from feeds.py.")
    parser.add_argument("--drafts-dir", type=Path, default=Path("drafts"))
    parser.add_argument("--published-dir", type=Path, default=Path("published"))
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    parser.add_argument("--pronunciation", type=Path, default=Path("config/pronunciation.json"))
    parser.add_argument("--github-output", action="store_true")
    args = parser.parse_args(argv)

    story_payload = json.loads(args.story.read_text(encoding="utf-8"))
    episode, dest, used_model = generate_director_episode(
        story_payload,
        drafts_dir=args.drafts_dir,
        published_dir=args.published_dir,
        brand_path=args.brand,
        pronunciation_path=args.pronunciation,
    )
    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
            fh.write(f"episode_id={episode.episode_id}\n")
            fh.write(f"draft_path={dest}\n")
            fh.write(f"director_model={used_model}\n")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
