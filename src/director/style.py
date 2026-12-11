"""TRAPBLOCK unified visual style: registry binding, deterministic normalizer and pre-render QA gates.

Single source of truth: ``config/style_guide.json`` (bound to the two reference images in
``assets/style_guides/``). The renderer mirrors the same registry in
``renderer/three_stage/cast.js`` (``HOST_WHITE_INVESTIGATOR`` + ``ATTACKER_POOL``); the unit tests
keep both in sync.

Public API
----------
- :func:`select_attacker_archetype`  -> one of the four black & red attacker archetypes.
- :func:`apply_brand_style`          -> deterministic storyboard normalizer (never calls an LLM).
- :func:`style_qa_report`            -> pre-render QA gates 1-4 for 9:16 Shorts / storyboards.
- :func:`longform_style_report`      -> gates for 16:9 documentaries (incl. the continuity gate).
"""

from __future__ import annotations

import argparse
import copy
import json
import re
import sys
from functools import lru_cache
from itertools import pairwise
from pathlib import Path
from typing import Any

from pydantic import ValidationError

from src.director.schema import EpisodeDirector, PhoneUI, SmokeStoryboard

REPO_ROOT = Path(__file__).resolve().parents[2]
STYLE_GUIDE_PATH = REPO_ROOT / "config" / "style_guide.json"
HOST_ID = "HOST_WHITE_INVESTIGATOR"
HOST_SET_ID = "host_studio"
ATTACKER_POOL_IDS: tuple[str, ...] = (
    "phishing_ninja",
    "sim_box_operator",
    "otp_interceptor",
    "syndicate_boss",
)
# Sets whose in-world monitor / kiosk already shows the screen content (no floating phone needed).
EMBEDDED_SCREEN_SETS = frozenset(
    {"hacker_den", "atm_street", "office_hr_desk", "gamer_bedroom", "parking_lot_qr", "cyber_ops_center"}
)
HERO_PHONE_SET = "giant_phone_ui"
PHONE_ARROW_OVERHANG = {"pip": 0.15, "takeover": 0.07}  # red-flag arrow tail / phone width (mirrors graphics.js)
_DOMAIN_RE = re.compile(r"\b[a-z0-9][a-z0-9-]*(?:\.[a-z0-9-]+)*\.[a-z]{2,}(?:/[^\s,;]*)?", re.IGNORECASE)
_MONEY_RE = re.compile(r"[$£€]\s?\d[\d,]*(?:\.\d+)?")
_CODE_RE = re.compile(r"\b\d{4,8}\b")
_WORD_RE = re.compile(r"[A-Za-z']+")
_HEX_RE = re.compile(r"^#[0-9A-Fa-f]{6}$")


@lru_cache(maxsize=4)
def _load_style_guide(path_str: str) -> dict[str, Any]:
    return json.loads(Path(path_str).read_text(encoding="utf-8"))


def load_style_guide(path: Path | None = None) -> dict[str, Any]:
    """Load (cached) ``config/style_guide.json``."""
    return _load_style_guide(str(path or STYLE_GUIDE_PATH))


# ---------------------------------------------------------------------------
# Colour helpers
# ---------------------------------------------------------------------------


def hex_to_rgb(color: str) -> tuple[int, int, int]:
    if not _HEX_RE.match(color or ""):
        raise ValueError(f"Expected #RRGGBB colour, got {color!r}")
    return int(color[1:3], 16), int(color[3:5], 16), int(color[5:7], 16)


def is_green_hue(color: str) -> bool:
    """True for green-dominant colours (neon green, emerald, lime...); cyan and teal-blue are not green."""
    r, g, b = hex_to_rgb(color)
    return g > 60 and g > r * 1.2 and g > b * 1.2


# ---------------------------------------------------------------------------
# Attacker archetype selection
# ---------------------------------------------------------------------------


def _as_text(value: Any) -> str:
    return value.strip() if isinstance(value, str) else ""


def _selection_text(storyboard: dict[str, Any]) -> tuple[str, str]:
    """(headline text, body text) used for threat-category keyword scoring (mirrored in cast.js)."""
    head_parts = [_as_text(storyboard.get("title")), _as_text(storyboard.get("chapter_label"))]
    for key in ("tags", "entity_tags"):
        head_parts.extend(_as_text(t) for t in storyboard.get(key) or [])
    body_parts = [_as_text(storyboard.get("description"))]
    body_parts.extend(_as_text(f) for f in storyboard.get("verified_facts") or [])
    for shot in storyboard.get("shots") or []:
        if isinstance(shot, dict):
            body_parts.extend(_as_text(shot.get(k)) for k in ("narration_text", "hud_label", "beat_label"))
    return " ".join(p for p in head_parts if p), " ".join(p for p in body_parts if p)


def select_attacker_archetype(storyboard: dict[str, Any], style: dict[str, Any] | None = None) -> str:
    """Pick the black & red attacker archetype for a storyboard from its threat category.

    Priority: explicit pool persona > keyword score (headline weighted) > legacy persona map > default.
    """
    style = style or load_style_guide()
    pool: dict[str, Any] = style["attacker_pool"]
    sel: dict[str, Any] = style["attacker_selection"]
    explicit = _as_text(storyboard.get("scammer_persona"))
    if explicit in pool:
        return explicit
    head, body = _selection_text(storyboard)
    weight = int(sel.get("headline_weight", 3))
    scores: dict[str, int] = {}
    for key, spec in pool.items():
        rx = re.compile(str(spec["keywords"]), re.IGNORECASE)
        scores[key] = weight * len(rx.findall(head)) + len(rx.findall(body))
    best = max(scores.values()) if scores else 0
    if best > 0:
        for key in sel["tiebreak_order"]:
            if scores.get(key) == best:
                return key
    legacy = sel.get("legacy_persona_map", {}).get(explicit)
    return str(legacy or sel["default"])


# ---------------------------------------------------------------------------
# Phone UI geometry (fractions of the frame) + script matching
# ---------------------------------------------------------------------------


def phone_ui_box(mode: str, aspect: str = "9x16", style: dict[str, Any] | None = None) -> dict[str, float]:
    """Visible bounding box {x0, y0, x1, y1} of the 2D phone (incl. the red-flag arrow) as frame fractions."""
    style = style or load_style_guide()
    cfg = style["phone_ui"]
    device_aspect = float(cfg["device_aspect"])
    portrait = aspect == "9x16"
    frame_aspect = (9.0 / 16.0) if portrait else (16.0 / 9.0)  # width / height
    layout = cfg["portrait" if portrait else "landscape"]
    if mode == "takeover":
        spec = layout["takeover"]
        w = float(spec["width"])
        x0 = 0.5 - w / 2.0
        y0 = float(spec["top"])
        y1 = float(spec["visible_bottom"])
    else:
        spec = layout["pip"]
        if "width" in spec:
            w = float(spec["width"])
            h = w * frame_aspect * device_aspect
        else:
            h = float(spec["height"])
            w = h / (frame_aspect * device_aspect)
        x0 = float(spec["center_x"]) - w / 2.0
        y0 = float(spec["center_y"]) - h / 2.0
        y1 = y0 + h
    # the red-flag arrow tail starts just left of the phone bezel
    arrow = PHONE_ARROW_OVERHANG["takeover" if mode == "takeover" else "pip"] * w
    return {"x0": round(x0 - arrow, 4), "y0": round(y0, 4), "x1": round(x0 + w, 4), "y1": round(y1, 4)}


def _norm_token(text: str) -> str:
    return re.sub(r"[\s,]", "", text.lower())


def phone_script_mismatches(narration: str, phone: dict[str, Any]) -> list[str]:
    """On-screen proof check: amounts, codes and domains spoken in the shot must be visible on the phone."""
    visible = _norm_token(
        " ".join(
            _as_text(phone.get(k)) for k in ("sender", "body", "url", "amount", "highlight")
        )
        + " "
        + " ".join(_as_text(i) for i in phone.get("items") or [])
    )
    missing: list[str] = []
    spoken = narration or ""
    for match in _MONEY_RE.findall(spoken):
        if _norm_token(match) not in visible:
            missing.append(match)
    if phone.get("template") == "bank_otp_alert":
        for match in _CODE_RE.findall(spoken):
            if match not in visible:
                missing.append(match)
    for match in _DOMAIN_RE.findall(spoken):
        if _norm_token(match).rstrip(".") not in visible:
            missing.append(match)
    return missing


def _looks_like_url(text: str) -> bool:
    return bool(text) and " " not in text.strip() and bool(_DOMAIN_RE.fullmatch(text.strip().rstrip(".")))


def phone_ui_from_screen_ui(shot: dict[str, Any]) -> dict[str, Any] | None:
    """Upgrade a legacy 3D ``screen_ui`` message screen to the brand 2D ``phone_ui`` (or None to keep it)."""
    ui = shot.get("screen_ui")
    if not isinstance(ui, dict):
        return None
    set_id = _as_text(shot.get("set_id"))
    actors = [a for a in shot.get("actors") or [] if isinstance(a, dict)]
    if set_id in EMBEDDED_SCREEN_SETS or len(actors) >= 2:
        return None
    mode = "takeover" if set_id == HERO_PHONE_SET else "pip"
    ui_type = _as_text(ui.get("type"))
    header = _as_text(ui.get("header"))
    body = _as_text(ui.get("body"))
    hl = _as_text(ui.get("highlight_red_text"))
    phone: dict[str, Any] | None = None
    if ui_type in ("sms", "whatsapp"):
        phone = {"template": "sms_thread", "mode": mode, "sender": header[:48], "body": body[:220]}
        if hl and len(hl) <= 60 and hl.lower() in phone["body"].lower():
            phone.update({"highlight": hl, "flag": "body"})
        elif _looks_like_url(hl) and len(hl) <= 60:
            phone.update({"url": hl.rstrip("."), "flag": "url"})
    elif ui_type == "otp_alert":
        text = body
        if hl and hl.lower() not in text.lower():
            text = f"{text.rstrip('.: ')}: {hl}"
        phone = {"template": "bank_otp_alert", "mode": mode, "sender": header[:48], "body": text[:220]}
        if hl and len(hl) <= 60 and hl.lower() in phone["body"].lower():
            phone.update({"highlight": hl, "flag": "body"})
    elif ui_type == "phishing_url":
        url = hl if _looks_like_url(hl) else ""
        if not url:
            found = _DOMAIN_RE.search(f"{body} {header}")
            url = found.group(0) if found else ""
        url = url.rstrip(".")
        if not url or len(url) > 60:
            return None
        phone = {"template": "phishing_webpage", "mode": mode, "sender": header[:48], "url": url, "flag": "url"}
        if body and not _looks_like_url(body):
            phone["body"] = body[:220]
    if phone is None:
        return None
    try:
        model = PhoneUI.model_validate(phone)
    except ValidationError:
        return None
    if phone_script_mismatches(_as_text(shot.get("narration_text")), phone):
        return None
    return model.model_dump(mode="json")


# ---------------------------------------------------------------------------
# Complete-sentence audio gate helpers
# ---------------------------------------------------------------------------


def _trailing_conjunctions(style: dict[str, Any]) -> frozenset[str]:
    """Conjunctions that may never end the final line, even with a period after them."""
    return frozenset(str(w).lower() for w in style["audio"]["trailing_conjunctions"])


def _dangling_words(style: dict[str, Any]) -> frozenset[str]:
    """Conjunctions + function words that mark a cut-off (unpunctuated) final line."""
    audio = style["audio"]
    return frozenset(
        str(w).lower() for w in [*audio["trailing_conjunctions"], *audio.get("dangling_words", [])]
    )


def _has_terminal_punctuation(text: str) -> bool:
    return text.rstrip("\"')”’").endswith((".", "!", "?"))


def final_clause_issue(text: str, style: dict[str, Any] | None = None) -> str | None:
    """Return a problem if ``text`` (the final spoken segment) does not end on a complete clause."""
    style = style or load_style_guide()
    stripped = (text or "").strip()
    words = _WORD_RE.findall(stripped.replace("\u2019", "'"))
    if not words:
        return "final narration is empty"
    last = words[-1].lower()
    if last in _trailing_conjunctions(style):
        return f"final narration ends on the trailing conjunction '{last}': {stripped[-70:]!r}"
    if not _has_terminal_punctuation(stripped):
        return f"final narration is cut off (no terminal punctuation): {stripped[-70:]!r}"
    return None


def _bare_word(word: str) -> str:
    return re.sub(r"[^a-z']", "", word.lower().replace("\u2019", "'"))


def repair_final_narration(text: str, style: dict[str, Any] | None = None) -> str:
    """Deterministically close a cut-off outro line without ever changing what it means.

    Only a single trailing reason/result conjunction is trimmed, because the main clause before it
    stands on its own:

        '...account now, because'         -> '...account now.'

    Any other cut ("Skip that check, and that's how", "You're safe if") depends on words that were
    never written, so trimming could invert the advice. Those lines are replaced by the neutral brand
    sign-off from the style guide (``audio.fallback_outro_line``).
    """
    style = style or load_style_guide()
    audio = style["audio"]
    strict = _trailing_conjunctions(style)
    dangling_set = _dangling_words(style)
    safe = frozenset(str(w).lower() for w in audio.get("safe_trim_conjunctions", []))
    fallback = str(audio.get("fallback_outro_line") or "Stay sharp. Stay safe.")

    stripped = (text or "").strip()
    words = stripped.split()
    if not words:
        return fallback
    cut_off = not _has_terminal_punctuation(stripped)
    last = _bare_word(words[-1])
    if last in (dangling_set if cut_off else strict):
        if last in safe and len(words) > 2 and _bare_word(words[-2]) not in dangling_set:
            out = " ".join(words[:-1]).rstrip(" ,;:-\u2013\u2014")
            return out if _has_terminal_punctuation(out) else f"{out}."
        return fallback
    if cut_off:
        return stripped.rstrip(" ,;:-\u2013\u2014") + "."
    return stripped


def _last_narrated_shot(shots: list[dict[str, Any]]) -> dict[str, Any] | None:
    for shot in reversed(shots):
        if _as_text(shot.get("narration_text")):
            return shot
    return None


# ---------------------------------------------------------------------------
# Deterministic brand normalizer
# ---------------------------------------------------------------------------


def _host_actor(face: str = "confident", anim: str = "presenting") -> dict[str, Any]:
    return {"role": "host", "slot": "center", "face": face, "anim": anim, "accessory": None, "color_hex": None}


def apply_brand_style(
    storyboard: dict[str, Any],
    *,
    style: dict[str, Any] | None = None,
    ensure_host_outro: bool = True,
) -> tuple[dict[str, Any], list[str]]:
    """Return ``(styled_storyboard, notes)``: locks the host, the attacker archetype, upgrades message
    screens to the 2D phone component, fills brand status pills and closes a cut-off outro line."""
    style = style or load_style_guide()
    sb = copy.deepcopy(storyboard)
    notes: list[str] = []
    shots = [s for s in sb.get("shots") or [] if isinstance(s, dict)]

    archetype = select_attacker_archetype(sb, style)
    if sb.get("scammer_persona") != archetype:
        notes.append(f"scammer_persona {sb.get('scammer_persona')!r} -> '{archetype}' (ATTACKER_POOL)")
        sb["scammer_persona"] = archetype
    attacker_pill = str(style["attacker_pool"][archetype]["status_pill"])

    # Guaranteed host outro for full episodes that never show the locked narrator.
    full_episode = len(shots) >= 16
    if ensure_host_outro and full_episode and not any(s.get("set_id") == HOST_SET_ID for s in shots):
        last = shots[-1]
        last["set_id"] = HOST_SET_ID
        last["actors"] = [_host_actor()]
        last["props"] = []
        if last.get("camera_move") in ("phone_close_up", "freeze_frame", "shake_impact"):
            last["camera_move"] = "dramatic_zoom"
        if isinstance(last.get("screen_ui"), dict) and phone_ui_from_screen_ui(last) is None:
            last["screen_ui"] = None
        notes.append(f"shot {last.get('shot_id')}: outro moved to host_studio with {HOST_ID}")

    pill_done = {"attacker": False, "defense": False}
    for idx, shot in enumerate(shots):
        actors = [a for a in shot.get("actors") or [] if isinstance(a, dict)]
        set_id = shot.get("set_id")
        if set_id == HOST_SET_ID:
            src = next((a for a in actors if a.get("role") == "host"), {})
            actors = [_host_actor(src.get("face") or "explaining", src.get("anim") or "presenting")]
        else:
            for actor in actors:
                if actor.get("role") == "host":
                    actor["role"] = "authority"
        for actor in actors:
            if actor.get("role") in ("host", "scammer"):
                if actor.get("color_hex") or actor.get("accessory") not in (None, "none"):
                    notes.append(f"shot {shot.get('shot_id')}: cleared {actor.get('role')} outfit override")
                actor["accessory"] = None
                actor["color_hex"] = None
        if "actors" in shot or actors:
            shot["actors"] = actors
        roles = {a.get("role") for a in actors}

        if shot.get("phone_ui") is None:
            derived = phone_ui_from_screen_ui(shot)
            if derived is not None:
                shot["phone_ui"] = derived
                notes.append(f"shot {shot.get('shot_id')}: screen_ui upgraded to 2D phone_ui ({derived['template']})")
        phone = shot.get("phone_ui")
        if isinstance(phone, dict) and phone.get("mode", "pip") == "pip" and len(actors) >= 2:
            phone["mode"] = "takeover"
        # The 'presenting' pose gestures at the floating phone, so it needs one beside the host.
        has_pip_phone = isinstance(phone, dict) and phone.get("mode", "pip") == "pip"
        if set_id == HOST_SET_ID and actors and actors[0].get("anim") == "presenting" and not has_pip_phone:
            actors[0]["anim"] = "idle"

        if not _as_text(shot.get("hud_label")):
            label: str | None = None
            if roles == {"host"} and (idx == 0 or shot.get("beat") == "hook"):
                label = "CRITICAL THREAT"
            elif roles == {"scammer"} and not pill_done["attacker"]:
                label = attacker_pill
                pill_done["attacker"] = True
            elif roles == {"host"} and shot.get("music_mood") == "defense_resolve" and not pill_done["defense"]:
                label = "DEFENSE ACTION"
                pill_done["defense"] = True
            if label:
                shot["hud_label"] = label

    final = _last_narrated_shot(shots)
    if final is not None and final_clause_issue(_as_text(final.get("narration_text")), style):
        fixed = repair_final_narration(_as_text(final.get("narration_text")), style)
        if len(fixed) >= 2 and fixed != final.get("narration_text"):
            notes.append(f"shot {final.get('shot_id')}: closed cut-off outro line -> {fixed[-60:]!r}")
            final["narration_text"] = fixed
    return sb, notes


# ---------------------------------------------------------------------------
# Pre-render QA gates (Shorts / single storyboards)
# ---------------------------------------------------------------------------


def registry_issues(style: dict[str, Any] | None = None) -> list[str]:
    """Static checks of the style registry itself (host spec + attacker palette discipline)."""
    style = style or load_style_guide()
    issues: list[str] = []
    host = style["host"]
    pal = style["palette"]
    if host.get("id") != HOST_ID or not host.get("immutable"):
        issues.append(f"Host lock: style guide host must be the immutable {HOST_ID}.")
    if str(host.get("suit", "")).upper() != pal["host_white"].upper() or str(host.get("trousers", "")).upper() != pal["host_white"].upper():
        issues.append("Host lock: narrator must wear the white suit and trousers (#F5F7FA).")
    if str(host.get("tie", "")).upper() != pal["host_tie_red"].upper():
        issues.append("Host lock: narrator tie must be crimson red (#D90429).")
    for needed in ("white_suit", "red_tie", "tie_bar", "pocket_square", "clear_glasses"):
        if needed not in host.get("extras", []):
            issues.append(f"Host lock: narrator look is missing '{needed}'.")
    pool = style["attacker_pool"]
    if tuple(pool) != ATTACKER_POOL_IDS:
        issues.append(f"Attacker palette: ATTACKER_POOL must be exactly {list(ATTACKER_POOL_IDS)}.")
    for key, spec in pool.items():
        if str(spec.get("torso", "")).upper() != pal["attacker_black"].upper():
            issues.append(f"Attacker palette: '{key}' torso must be matte black {pal['attacker_black']}.")
        if str(spec.get("accent", "")).upper() != pal["crimson_red"].upper():
            issues.append(f"Attacker palette: '{key}' accent must be crimson {pal['crimson_red']}.")
        for field in ("hair", "torso", "legs", "shoes", "accent"):
            value = str(spec.get(field, ""))
            if _HEX_RE.match(value) and is_green_hue(value):
                issues.append(f"Attacker palette: '{key}' {field} {value} is green (forbidden on attackers).")
    return issues


def style_qa_report(
    storyboard: dict[str, Any],
    *,
    aspect: str = "9x16",
    style: dict[str, Any] | None = None,
) -> list[str]:
    """Run the pre-render brand QA gates on one (already styled) storyboard. Empty list == pass."""
    style = style or load_style_guide()
    issues = registry_issues(style)
    shots = [s for s in storyboard.get("shots") or [] if isinstance(s, dict)]
    pool = style["attacker_pool"]
    portrait = aspect == "9x16"
    safe = style["phone_ui"]["portrait" if portrait else "landscape"]["safe_box"]
    cap_top = float(style["captions"]["portrait_y_range"][0])
    has_scammer = False

    for shot in shots:
        sid = shot.get("shot_id", "?")
        actors = [a for a in shot.get("actors") or [] if isinstance(a, dict)]
        roles = [a.get("role") for a in actors]
        # Gate 1: host lock
        if "host" in roles:
            if shot.get("set_id") != HOST_SET_ID or len(actors) != 1:
                issues.append(f"Host lock: shot {sid} shows the narrator outside a solo '{HOST_SET_ID}' scene.")
            for actor in actors:
                if actor.get("role") == "host" and (
                    actor.get("color_hex") or actor.get("accessory") not in (None, "none")
                ):
                    issues.append(f"Host lock: shot {sid} overrides the {HOST_ID} outfit (white suit + red tie).")
        elif shot.get("set_id") == HOST_SET_ID and actors:
            issues.append(f"Host lock: shot {sid} puts a non-host character in '{HOST_SET_ID}'.")
        # Gate 2: attacker palette
        for actor in actors:
            if actor.get("role") != "scammer":
                continue
            has_scammer = True
            color = actor.get("color_hex")
            if color:
                kind = "green " if _HEX_RE.match(str(color)) and is_green_hue(str(color)) else ""
                issues.append(f"Attacker palette: shot {sid} has a {kind}color override ({color}) on the attacker.")
            if actor.get("accessory") not in (None, "none"):
                issues.append(f"Attacker palette: shot {sid} overrides the ATTACKER_POOL outfit with an accessory.")
        # Gate 3: phone safe-zone & legibility
        phone = shot.get("phone_ui")
        if isinstance(phone, dict):
            try:
                PhoneUI.model_validate(phone)
            except ValidationError as exc:
                issues.append(f"Phone legibility: shot {sid} phone_ui is invalid ({exc.errors()[0]['msg']}).")
                continue
            mode = str(phone.get("mode") or "pip")
            box = phone_ui_box(mode, aspect, style)
            if not (
                box["x0"] >= safe["x"][0] and box["x1"] <= safe["x"][1] and box["y0"] >= safe["y"][0] and box["y1"] <= safe["y"][1]
            ):
                issues.append(f"Phone safe-zone: shot {sid} {mode} phone box {box} leaves the safe area {safe}.")
            if portrait and box["y1"] > cap_top:
                issues.append(f"Phone safe-zone: shot {sid} phone overlaps the caption band (y > {cap_top}).")
            text = " ".join(_as_text(phone.get(k)) for k in ("sender", "body", "url"))
            if len(text.strip()) < 6:
                issues.append(f"Phone legibility: shot {sid} phone screen has no readable message text.")
            missing = phone_script_mismatches(_as_text(shot.get("narration_text")), phone)
            if missing:
                issues.append(
                    f"Phone legibility: shot {sid} narration mentions {missing} but the phone screen does not show it."
                )

    if has_scammer and storyboard.get("scammer_persona") not in pool:
        issues.append(
            f"Attacker palette: scammer_persona {storyboard.get('scammer_persona')!r} is not in ATTACKER_POOL "
            f"{list(ATTACKER_POOL_IDS)}."
        )

    # Gate 4: complete-sentence audio gate + tail buffer
    final = _last_narrated_shot(shots)
    if final is not None:
        problem = final_clause_issue(_as_text(final.get("narration_text")), style)
        if problem:
            issues.append(f"Complete-sentence audio gate: shot {final.get('shot_id', '?')} {problem}")
    if float(style["audio"]["tail_buffer_sec"]) < 0.4:
        issues.append("Complete-sentence audio gate: audio.tail_buffer_sec must be >= 0.4s.")
    return issues


# ---------------------------------------------------------------------------
# Long-form (16:9) gates
# ---------------------------------------------------------------------------


def chapter_selection_storyboard(chapter: Any) -> dict[str, Any]:
    """Minimal storyboard view of a LongformChapter for attacker archetype selection."""
    return {
        "title": f"{chapter.chapter_title} {chapter.card_subtitle}",
        "chapter_label": chapter.hud_chapter_label,
        "scammer_persona": chapter.scammer_persona.value if chapter.scammer_persona else None,
        "verified_facts": list(chapter.verified_facts),
        "shots": [{"narration_text": s.narration_text, "beat_label": s.beat_label} for s in chapter.all_shots()],
    }


def longform_style_report(doc: Any, style: dict[str, Any] | None = None) -> list[str]:
    """Brand gates for a validated LongformDocumentary (host lock, attackers, outro, continuity)."""
    # Local import: longform_schema's CLI imports this module, so a top-level import would be circular.
    from src.director.longform_schema import chapter_tease_report

    style = style or load_style_guide()
    issues = registry_issues(style)
    pool = style["attacker_pool"]
    for chapter in doc.chapters:
        for shot in chapter.all_shots():
            roles = [a.role.value for a in shot.actors]
            if "host" in roles and (shot.set_id is None or shot.set_id.value != HOST_SET_ID or len(roles) != 1):
                issues.append(f"Host lock: '{chapter.chapter_id}' shows the narrator outside a solo host_studio scene.")
            for actor in shot.actors:
                if actor.role.value in ("host", "scammer") and actor.color_hex:
                    issues.append(
                        f"{'Host lock' if actor.role.value == 'host' else 'Attacker palette'}: "
                        f"'{chapter.chapter_id}' overrides the {actor.role.value} outfit colour ({actor.color_hex})."
                    )
        if chapter.kind == "trap" and select_attacker_archetype(chapter_selection_storyboard(chapter), style) not in pool:
            issues.append(f"Attacker palette: '{chapter.chapter_id}' does not resolve to an ATTACKER_POOL archetype.")
    # Complete-sentence audio gate: the last spoken line before the end card.
    narrated = [s.narration_text for s in doc.chapters[-1].all_shots() if s.narration_text.strip()]
    if narrated:
        problem = final_clause_issue(narrated[-1], style)
        if problem:
            issues.append(f"Complete-sentence audio gate: {problem}")
    # Long-form continuity gate: monotonically increasing threat meter + next-chapter teasers.
    levels = [c.threat_level for c in doc.chapters if c.kind == "trap" and c.threat_level is not None]
    if any(b <= a for a, b in pairwise(levels)):
        issues.append(f"Long-form continuity gate: threat meter must strictly escalate, got {levels}.")
    issues.extend(f"Long-form continuity gate: {msg}" for msg in chapter_tease_report(doc))
    return issues


# ---------------------------------------------------------------------------
# File helpers + CLI
# ---------------------------------------------------------------------------


def style_episode_file(episode_path: Path, out_path: Path, *, smoke: bool = False, aspect: str = "9x16") -> dict[str, Any]:
    """Apply the brand style to an episode JSON, validate it, write it and run the QA gates."""
    raw = json.loads(episode_path.read_text(encoding="utf-8"))
    styled, notes = apply_brand_style(raw)
    model_cls = SmokeStoryboard if smoke else EpisodeDirector
    model = model_cls.model_validate(styled)
    payload = model.model_dump(mode="json")
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    issues = style_qa_report(payload, aspect=aspect)
    return {"path": str(out_path), "notes": notes, "issues": issues, "scammer_persona": payload.get("scammer_persona")}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Apply / verify the TRAPBLOCK unified visual style.")
    parser.add_argument("--check", type=Path, help="Shorts / smoke episode JSON to style-check.")
    parser.add_argument("--smoke", action="store_true", help="Use relaxed SmokeStoryboard bounds with --check.")
    parser.add_argument("--aspect", choices=("9x16", "16x9"), default="9x16")
    parser.add_argument("--out", type=Path, default=None, help="Write the styled episode JSON here.")
    parser.add_argument("--longform", type=Path, help="Long-form documentary JSON to style-check.")
    args = parser.parse_args(argv)
    if not (args.check or args.longform):
        parser.error("Specify --check or --longform.")

    failed = False
    reg = registry_issues()
    for issue in reg:
        print(f"  STYLE QA FAIL: {issue}")
    failed = failed or bool(reg)

    if args.check:
        out = args.out or Path("out") / "styled" / args.check.name
        result = style_episode_file(args.check, out, smoke=args.smoke, aspect=args.aspect)
        for note in result["notes"]:
            print(f"  STYLE APPLY: {note}")
        for issue in result["issues"]:
            print(f"  STYLE QA FAIL: {issue}")
        failed = failed or bool(result["issues"])
        print(
            f"{'ERROR' if result['issues'] else 'OK'}: {args.check} brand style "
            f"(host={HOST_ID}, attacker={result['scammer_persona']}, styled -> {result['path']})"
        )
    if args.longform:
        from src.director.longform_schema import validate_longform_file

        doc = validate_longform_file(args.longform)
        issues = longform_style_report(doc)
        for issue in issues:
            print(f"  STYLE QA FAIL: {issue}")
        failed = failed or bool(issues)
        print(f"{'ERROR' if issues else 'OK'}: {args.longform} long-form brand style gates")
    return 1 if failed else 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
