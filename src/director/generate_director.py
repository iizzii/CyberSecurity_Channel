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
    AuthorityPersona,
    BeatId,
    CameraMove,
    EpisodeDirector,
    FaceExpression,
    MusicMood,
    PhoneUI,
    PhoneUIMode,
    PhoneUITemplate,
    PropId,
    ScammerPersona,
    ScreenUIType,
    SetId,
    SfxId,
    VictimPersona,
)
from src.director.style import ATTACKER_POOL_IDS, apply_brand_style, style_qa_report
from src.gemini_keys import get_gemini_api_keys, is_quota_exhausted_error, redact_secrets
from src.ingest.feeds import strip_tracking_params

DEFAULT_DIRECTOR_MODEL = "gemini-3.8-flash"
DIRECTOR_FAILOVER_MODELS: tuple[str, ...] = (
    "gemini-3.8-flash",
    "gemini-3.5-flash",
)
# Calibrated for Kokoro am_michael @ 1.16x with 0.02s continuation gaps (~120 raw words ≈ 44-46s)
MIN_RAW_WORDS = 95
MAX_RAW_WORDS = 142
MAX_SPOKEN_WORDS = 162
MIN_DISTINCT_SETS = 5
MAX_GIANT_PHONE_SHOTS = 6
RECENT_EPISODES_WINDOW = 4

# Rotating narrative formats so consecutive Shorts never feel like the same video.
STORY_FORMATS: tuple[str, ...] = (
    "POV THRILLER: second-person present tense ('You tap the link...'), the viewer IS the victim.",
    "SCAMMER'S PLAYBOOK: the attacker's cold step-by-step plan narrated in second person about the victim "
    "('First, they text you... then they wait...'), flipped at the twist into how YOU beat it.",
    "COUNTDOWN: a ticking clock frames the story ('You have 60 seconds before your account is gone'), "
    "each beat burns time, the twist stops the clock.",
    "SPOT THE RED FLAG: challenge the viewer up front ('One detail gives this scam away - find it'), "
    "show the trap, freeze on the red flag, reveal it.",
    "CASE FILE: a fast investigator-style retelling of the real case with hard numbers, "
    "cutting between the victim, the attacker and the people who caught on.",
)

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
_OTP_DIGITS_RE = re.compile(r"\b\d{4,8}\b")
_OFFICIAL_SITE_RE = re.compile(
    r"\b(official website|official site|official domain|official url|verified link|verified site|legitimate site|real site)\b",
    re.IGNORECASE,
)
_FAKE_SITE_RE = re.compile(
    r"\b(fake|spoof|spoofed|clone|cloned|lookalike|phish|phishing|scam|malicious|fraud|imposter|impostor)\b",
    re.IGNORECASE,
)
_COOKIE_TOKEN_RE = re.compile(
    r"\b(cookie|cookies|session|c_user|xs|token|tokens|credential|credentials|password|login|hijack|takeover|account)\b",
    re.IGNORECASE,
)
_CALL_CONTEXT_SETS = frozenset({"split_screen_call"})
_CALL_CONTEXT_ANIMS = frozenset({"answering_call"})
_WIFI_STORY_RE = re.compile(r"\b(wi-?fi|hotspot|wireless|evil twin|router|public network)\b", re.IGNORECASE)
_CALL_STORY_RE = re.compile(
    r"\b(phone call|spoofed call|scam call|bank call|incoming call|caller id|robocall|voicemail|vishing|voice clone|ai voice|hang up|telemarketer)\b",
    re.IGNORECASE,
)
_DARK_FALLBACK_SETS: tuple[str, ...] = (
    "bank_vault",
    "crypto_tunnel",
    "server_rack_room",
    "hacker_den",
    "living_room_night",
)
CORPORATE_JARGON_PHRASES: tuple[str, ...] = (
    "ad utilities",
    "sponsored search result",
    "confidential account login",
    "webview container",
    "malicious webview",
    "verified vendor site",
    "automated store review",
    "browser storage",
    "business analytics tool",
    "threat actor",
    "malicious actor",
    "unauthorized third party",
    "exfiltrat",
)
KNOWN_CONSUMER_BRANDS: tuple[str, ...] = (
    "Meta",
    "Facebook",
    "Instagram",
    "WhatsApp",
    "Apple",
    "App Store",
    "iPhone",
    "Google",
    "Gmail",
    "Play Store",
    "Chrome",
    "Android",
    "Microsoft",
    "Windows",
    "Outlook",
    "Amazon",
    "PayPal",
    "Venmo",
    "Zelle",
    "Cash App",
    "Coinbase",
    "Netflix",
    "Spotify",
    "TikTok",
    "LinkedIn",
    "Discord",
    "Telegram",
    "Snapchat",
    "USPS",
    "UPS",
    "FedEx",
    "DHL",
    "Chase",
    "Bank of America",
    "Wells Fargo",
    "IRS",
    "DMV",
    "DocuSign",
    "Dropbox",
    "OpenAI",
    "ChatGPT",
)


def extract_story_brands(headline: str) -> list[str]:
    """Return recognizable consumer brands/platforms mentioned in ``headline`` (order preserved)."""
    found: list[str] = []
    lowered = str(headline or "").lower()
    for brand in KNOWN_CONSUMER_BRANDS:
        if re.search(rf"\b{re.escape(brand.lower())}\b", lowered):
            found.append(brand)
    return found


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
    recent = load_recent_visual_history(drafts_dir, published_dir, window=1)
    return recent["opening_set"], recent["top_sets"]


def load_recent_visual_history(
    drafts_dir: Path,
    published_dir: Path,
    *,
    window: int = RECENT_EPISODES_WINDOW,
) -> dict[str, Any]:
    """Summarize the last ``window`` episodes: opening set, overused sets and personas already cast."""
    files: list[Path] = []
    for folder in (drafts_dir, published_dir):
        if folder.is_dir():
            files.extend(folder.glob("*.json"))
    latest = sorted(files, key=lambda p: p.name, reverse=True)[: max(1, window)]
    opening_set: str | None = None
    counts: dict[str, int] = {}
    latest_counts: dict[str, int] = {}
    personas: dict[str, list[str]] = {"victim": [], "scammer": [], "authority": []}
    for idx, path in enumerate(latest):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            continue
        shots = data.get("shots") or []
        if idx == 0 and shots:
            opening_set = str(shots[0].get("set_id") or "") or None
        for s in shots:
            sid = str(s.get("set_id") or "")
            if sid:
                counts[sid] = counts.get(sid, 0) + 1
                if idx == 0:
                    latest_counts[sid] = latest_counts.get(sid, 0) + 1
        for role in personas:
            val = data.get(f"{role}_persona")
            if isinstance(val, str) and val and val not in personas[role]:
                personas[role].append(val)
    top_sets = [k for k, _ in sorted(latest_counts.items(), key=lambda kv: kv[1], reverse=True)[:3]]
    overused = [k for k, v in sorted(counts.items(), key=lambda kv: kv[1], reverse=True) if v >= 2 * len(latest)][:4]
    fresh = [s.value for s in SetId if s.value not in counts and s.value != "giant_phone_ui"]
    return {
        "opening_set": opening_set,
        "top_sets": top_sets,
        "overused_sets": overused,
        "fresh_sets": fresh,
        "recent_personas": personas,
    }


def pick_story_format(episode_id: str) -> str:
    """Deterministic per-episode narrative format (stable across processes, unlike hash())."""
    return STORY_FORMATS[sum(episode_id.encode("utf-8")) % len(STORY_FORMATS)]


def _build_director_prompt(
    story: dict[str, Any],
    *,
    episode_id: str,
    avoid_opening_set: str | None,
    recent_top_sets: list[str],
    feedback_errors: list[str] | None = None,
    recent_history: dict[str, Any] | None = None,
) -> str:
    enum_block = (
        f"- set_id ({len(SetId)} exact values): {[e.value for e in SetId]}\n"
        f"- camera_move (7 exact values): {[e.value for e in CameraMove]}\n"
        f"- beat (5 exact values): {[e.value for e in BeatId]}\n"
        f"- actor.role ({len(ActorRole)} exact values; 'host' = the locked channel anchor, ONLY alone in set 'host_studio'): {[e.value for e in ActorRole]}\n"
        f"- actor.slot (3 exact values, UNIQUE per shot): {[e.value for e in ActorSlot]}\n"
        f"- actor.face ({len(FaceExpression)} exact values; 'alert', 'explaining', 'warning', 'confident' are the HOST's presenter states): {[e.value for e in FaceExpression]}\n"
        f"- actor.anim ({len(ActorAnim)} exact values; 'presenting' = the host gesturing at the floating phone): {[e.value for e in ActorAnim]}\n"
        '- actor.accessory (optional, usually omit): ["none", "hoodie", "glasses", "cap", "badge", "headset"] or null\n'
        f"- victim_persona: {[e.value for e in VictimPersona]}\n"
        f"- scammer_persona (pick ONE of the 4 black-and-red brand attacker archetypes): {list(ATTACKER_POOL_IDS)}\n"
        f"- authority_persona: {[e.value for e in AuthorityPersona]}\n"
        f"- screen_ui.type (11 exact values): {[e.value for e in ScreenUIType]}\n"
        f"- phone_ui.template ({len(PhoneUITemplate)} exact values): {[e.value for e in PhoneUITemplate]}; "
        f"phone_ui.mode: {[e.value for e in PhoneUIMode]}; phone_ui.flag: ['sender', 'url', 'amount', 'body'] or null\n"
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
    if recent_history:
        overused = recent_history.get("overused_sets") or []
        fresh = recent_history.get("fresh_sets") or []
        personas = recent_history.get("recent_personas") or {}
        if overused:
            variety_note += (
                f"- OVERUSED LATELY (viewers are bored of them): {overused}. Use each of these AT MOST 2 shots, "
                "and only if the story truly happens there.\n"
            )
        if fresh:
            variety_note += f"- FRESH SETS not seen recently (prefer them when they fit the story): {fresh}.\n"
        if any(personas.values()):
            variety_note += (
                f"- RECENTLY CAST personas {personas}: if the facts allow, cast a DIFFERENT victim/scammer type this time.\n"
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
    headline = str(story.get("title") or "")
    required_brands = extract_story_brands(headline)
    brand_rule = ""
    if required_brands:
        brand_rule = (
            f"- MANDATORY REAL BRAND NAMES: Say the REAL names viewers recognize out loud — {required_brands}! "
            "Name at least one in Shot 1 or Shot 2 AND name the real brand/site in your defense beat. "
            "NEVER hide behind vague generic words like 'ad utilities', 'official app stores', or 'verified vendor sites'!\n"
        )

    return (
        "You are the showrunner and visual director for TrapBlock — a high-retention, viral "
        "blocky 3D (Roblox/low-poly) storytelling Shorts channel ('Real scams. Exposed in 45 seconds.').\n"
        "NEVER write Three.js, JavaScript, HTML, or CSS code. Output ONLY ONE strict JSON object.\n\n"
        "=== MANDATORY COMPLIANCE & POLICY RULES ===\n"
        "- Frame strictly as a dramatized real-world consumer security story & educational warning.\n"
        "- NEVER give personalized financial, investment, legal, or medical advice.\n"
        "- Stay strictly faithful to facts in the verified source below — never invent fake agencies, fake stats, or 'dark web' clichés if the article doesn't say that.\n"
        "- Title (SEO & CTR): MAX 58 characters, punchy curiosity gap combining a specific number + real brand conflict + high-stakes outcome "
        "(e.g. '19 Fake Meta Apps Bypassed Apple & Stole 2FA Logins!'). NO '#Shorts', NO '(+4)' spam, NO URLs, NO 'News246'/'News247'.\n"
        "- Description (YouTube & Instagram Search SEO, 350-780 chars, ZERO URLs): "
        "Open with 1 urgent hook line naming the real brand/platform, then a short 3-step numbered breakdown ('How it worked: 1.. 2.. 3..') "
        "using plain natural search keywords viewers actually type, then 1 concrete 'How to stay safe:' sentence, "
        f"and end with plain-text 'Sources: {source_name}'. "
        "ZERO URLs (no http://, https://, www., ?at_medium, or tracking params) in description or narration!\n"
        "- Pinned comment (reply velocity): 1 sharp, polarizing binary debate question viewers can answer in 1 word "
        "(e.g. 'Should Apple refund hacked accounts when fake ads rank #1? Yes or No').\n"
        "- Tags (12-15 lowercase search queries, NO '#Shorts'): order MOST specific first (exact brand/scam query, attack type, device/platform) "
        "down to broad niche ('cybersecurity', 'scam alert', 'online safety', 'hacking explained', 'trapblock').\n"
        "- ZERO META JARGON ON SCREEN OR IN AUDIO: NEVER write 'LOOP WARNING', 'APP REVIEW LOOP', 'SEAMLESS LOOP', "
        "'LOOP BRIDGE', 'PATTERN INTERRUPT', 'HOOK VISUAL', 'BEAT 1..5', 'INSERT TEXT', 'CTA HERE', TODO, or FIXME "
        "inside screen_ui, hud_label, or narration_text! Even Shot N (loop_ending) MUST display realistic in-story UI.\n\n"
        "=== PLAIN HUMAN VOICE & VIRAL MICRO-THRILLER RULES (NO CORPORATE JARGON!) ===\n"
        f"{brand_rule}"
        "- Write like a friend warning you at 8th-grade spoken English — NEVER a corporate SOC memo or compliance report!\n"
        "- BANNED CORPORATE JARGON (NEVER use these phrases in narration): 'ad utilities', 'sponsored search result', "
        "'confidential account login', 'webview container', 'malicious webview', 'verified vendor site', "
        "'automated store review', 'browser storage', 'business analytics tool', 'threat actor', 'malicious actor', "
        "'unauthorized third party', 'exfiltrate' / 'exfiltrated'.\n"
        "- Use concrete human translations instead:\n"
        "    BAD: 'embedded malicious webview container'  -> GOOD: 'a fake login screen hidden inside the app'\n"
        "    BAD: 'ad utilities'                          -> GOOD: 'Meta Ads Manager'\n"
        "    BAD: 'verified vendor sites'                 -> GOOD: 'the real Meta website'\n"
        "    BAD: 'confidential account login details'    -> GOOD: 'your Facebook password'\n"
        "    BAD: 'automated store reviews'               -> GOOD: 'Apple's app review'\n"
        "- Write in gripping PRESENT TENSE, mostly second person, following the NARRATIVE FORMAT below. Check singular/plural grammar "
        "('session cookies... send them', NOT 'cookie... sends them').\n"
        f"- NARRATIVE FORMAT FOR THIS EPISODE (rotates every video so the channel never feels samey): {pick_story_format(episode_id)}\n"
        "- NO CODE TOKENS IN SPOKEN AUDIO: Never put raw snake_case variable names like 'c_user', 'datr', or 'xs' in "
        "narration_text (keep them visually on screen_ui only; speak plain English like 'hidden login tokens' or 'session cookies').\n"
        "- CONNECT CLAUSES ACROSS CUTS: Do NOT write 16 standalone choppy sentences! Chain 2–3 visual cuts into one smooth "
        "conversational sentence using bridges like 'and', 'while', 'until', 'without even checking' (omit trailing '.', '!', '?' "
        "on continuation shots so our audio engine stitches them with a 20ms gap instead of robotic stops).\n"
        "- Use sharp rhetorical questions ('?') and punchy exclamations ('!') on twists and warnings.\n"
        "- ALWAYS USE NATURAL CONTRACTIONS like a real person talking: \"Let's\", \"don't\", \"it's\", \"you're\", \"they've\", "
        "\"here's\", \"can't\". NEVER write stiff uncontracted phrasing such as 'Let us', 'do not', 'it is', 'you are'.\n\n"
        "=== MANDATORY 5-BEAT PACING BLUEPRINT (TARGET 40-47 SECONDS TOTAL!) ===\n"
        "- Generate 16 to 19 shots (sequential shot_id 1..N). Each shot duration_sec between 1.5 and 2.8.\n"
        "- STRICT WORD COUNT BUDGET: 112 to 132 TOTAL words across ALL shots combined (6 to 8 punchy words per shot!). "
        "DO NOT EXCEED 138 total words — our narrator speaks ~2.7 words/second so >142 words risks breaking the 58s Shorts limit!\n"
        "- Use AT LEAST 6 DISTINCT set_id values across the episode.\n"
        "  1. Beat 1 — hook (Shot 1): Thumb-stopping concrete stakes naming the real brand/number right away "
        "(e.g. '19 fake Meta apps just hit the App Store!'). Visual MUST be high-stakes conflict: open on "
        "set_id='host_studio' (the host presenting the fake text/alert on a phone_ui), "
        "set_id='giant_phone_ui' (showing the fake app/text/alert immediately!) OR a dark dramatic set "
        "('hacker_den', 'bank_vault', 'server_rack_room', 'front_door_delivery', 'living_room_night', 'atm_street'). "
        "NEVER open Shot 1 on the plain bright 'office_hr_desk' with screen_ui=null! "
        "NEVER start with 'Today we...', 'According to...', 'In this video...', 'Hey guys...', or 'Breaking news'.\n"
        "  2. Beat 2 — setup (Shots 2-5): Put the viewer in the victim's shoes searching, scrolling, tapping.\n"
        "  3. Beat 3 — escalation (Shots 6-12): Reveal the hidden trap in plain English — spoofed pages, fake app listings, "
        "stolen cookies/tokens, password theft, or draining balances — with exact story-matched screen_ui. "
        "Include at least one 'bass_drop' sfx climax!\n"
        "  4. Beat 4 — twist_defense (Shots 13-17): MUST include one shot with sfx='record_scratch', "
        "camera_move='freeze_frame', music_mood='freeze_cut' (e.g. 'Freeze! Check that seller name.'). "
        "Highlight the 1 exact red flag (highlight_red_text) and give 1 concrete 10-second fix naming the real site/app (music_mood='defense_resolve').\n"
        "  5. Beat 5 — loop_ending (Final Shot): a CLEAN, COMPLETE closing sentence delivered by the host in "
        "set_id='host_studio' (e.g. 'Check the sender before you tap, every single time.'). It MUST end with '.', '!' or '?' "
        "and NEVER trail off on a conjunction like 'because', 'so', 'and', 'but' or 'when' — our audio engine adds a "
        "0.4s tail and the video must end on a finished thought. NEVER REPEAT Shot 1's opening sentence "
        "inside the final shot — YouTube Shorts & Reels auto-loop will supply Shot 1 automatically! "
        "Include a 1-line debate question in 'pinned_comment'.\n\n"
        "=== SEMANTIC SCREEN_UI TEMPLATE RULES (MATCH THE STORY — NEVER FORCE WRONG TEMPLATES!) ===\n"
        "- 'app_store_listing': Fake or real App Store / Google Play listings, sponsored search ads, sketchy seller names, "
        "clone apps (set badge_text like 'SPONSORED AD', 'FAKE DEVELOPER', or '19 CLONE APPS'). Keep 'body' concise (<= 38 chars, exact app name). "
        "IMPORTANT: Put a realistic fake developer/publisher name in highlight_red_text (e.g. 'AdToolz Dev LLC', 'Unknown Studio') — "
        "NEVER status slogans like '19 FAKE APPS DETECTED' or 'SPONSORED FAKE RESULT' (because the card renders 'Publisher: <highlight_red_text>')!\n"
        "- 'cookie_hijack': Stolen session cookies/tokens (e.g. c_user, xs, OAuth token, API key, silent account takeover). "
        "NEVER use 'crypto_drain' with fake $1->$0 numbers for cookie or account theft!\n"
        "- 'safe_verified_site': Official, legitimate, or safe defense URLs (renders green padlock + OFFICIAL SITE). "
        "NEVER use 'phishing_url' on a real official website!\n"
        "- 'alert_report': Takedown updates, vendor security alerts, app removal notices, breach reports, status bulletins.\n"
        "- 'otp_alert': ONLY for actual 4–8 digit numeric one-time verification codes (put the digits in highlight_red_text, "
        "e.g. '482910'). NEVER put words like 'REMOVAL' or 'ALERT' inside otp_alert!\n"
        "- 'crypto_drain': ONLY when real crypto/wallet funds >= $10 are stolen (set real numeric amount_start >= 10 & amount_end).\n"
        "- 'bank_balance': ONLY when real fiat bank/card money >= $10 is charged or drained.\n"
        "- 'phishing_url': ONLY fake, spoofed, lookalike, or malicious web pages / webviews.\n"
        "- 'sms' / 'whatsapp' / 'caller_id': Text messages, chat lures, or spoofed incoming calls.\n"
        "- Always set screen_ui.badge_text (<= 28 chars) to a crisp story-accurate pill label when helpful.\n"
        "- Keep URLs concise in screen_ui (e.g. 'facebook.com/business/tools', NO 'https://').\n\n"
        "=== 3D BLOCKING, STORY-ACCURATE SETS & CASTING RULES ===\n"
        "- CASTING (top-level keys): set victim_persona, scammer_persona and authority_persona to match WHO this story "
        "really hits and HOW the attacker poses (e.g. senior for grandparent/voice-clone calls, gamer or teen for Roblox/"
        "Steam/Discord/Fortnite, office_worker for work email/HR/payroll, shop_owner for merchant/POS fraud, parent for "
        "school/kids lures, student for loans/jobs). For scammer_persona pick the brand attacker archetype by THREAT "
        "CATEGORY: phishing_ninja (SMS/email phishing, fake links, credential harvesting), sim_box_operator (smishing "
        "blasts, fake toll/postal texts, SIM-box farms), otp_interceptor (MFA/OTP proxy bypass, session hijacking, "
        "zero-day exploits), syndicate_boss (organized fraud rings, mobile wallet hijacks, enterprise breaches). "
        "All attackers render in matte black + crimson red; never give a scammer actor a color_hex or accessory.\n"
        "- ACCESSORIES: usually OMIT actor.accessory (the renderer casts a unique outfit per episode). If you do set one "
        "(e.g. 'headset' for a call-center scammer), keep it IDENTICAL for that role on every shot - never flip to 'none'.\n"
        "- PICK SETS THAT MATCH THE STORY: gamer_bedroom (teen/gamer room, RGB PC & console), checkout_counter (store "
        "checkout, gift-card rack, card reader), parking_lot_qr (street pay station with a QR sticker), cyber_ops_center "
        "(investigators, bank fraud team or security analysts at a wall of screens), front_door_delivery (parcels), "
        "split_screen_call (two people on a call), cafe_wifi (public Wi-Fi), atm_street (cards/ATMs), bank_vault (bank money), "
        "crypto_tunnel (crypto), office_hr_desk (work email/HR), courtroom_jail (ONLY if the source reports charges/arrest).\n"
        "- giant_phone_ui is powerful but overused: use it for AT MOST 4 shots; show other screens on in-set monitors/phones.\n"
        "- ENDINGS: never default to a police arrest. Only show courtroom_jail/authority arrests if the source reports one; "
        "otherwise end on the defense action (cyber_ops_center, safe_verified_site, the victim locking things down).\n"
        "- VILLAIN EXPRESSION LOCK: For actor.role='scammer', ONLY use face='evil_grin' or 'smug' (or 'shocked' when busted in jail). NEVER 'calm'!\n"
        "- NO UNRELATED CALL / WI-FI TEMPLATES: ONLY use set_id='split_screen_call' or anim='answering_call' if the story actually involves a PHONE CALL! "
        "ONLY use props=['wifi_waves'] if the story actually involves public Wi-Fi hacking!\n"
        "- PROP ACCURACY: Save 'lock_icon' for safe/verified/defense shots ONLY — use 'warning_stamp' or 'red_arrow' on fake/scam shots!\n"
        "- NO 'phone_close_up' WITHOUT 'screen_ui': Only use camera_move='phone_close_up' when screen_ui is non-null!\n"
        "- CLEAN PHONE FRAMING: On set_id='giant_phone_ui' shots, ALWAYS set actors=[] and use 0 or 1 prop. Never clutter phone screens.\n"
        "- DYNAMIC CAMERA VARIETY: Alternate camera_move across consecutive shots (orbit_reveal, whip_pan, "
        "dramatic_zoom, phone_close_up, shake_impact) — avoid back-to-back 'static' shots.\n"
        f"{variety_note}\n"
        "=== LOCKED BRAND STYLE (HOST, 2D PHONE UI, STATUS PILL) ===\n"
        "- THE HOST: our single narrator is the locked White Cyber Investigator (white suit, red tie, clear glasses). "
        "Use actors=[{role:'host', slot:'center', face:'alert'|'explaining'|'warning'|'confident', anim:'presenting'|'pointing'|'idle'}] "
        "ONLY in set_id='host_studio', always alone. The host MUST appear in at least 2 shots: one early shot presenting "
        "the scam message, and the FINAL shot delivering the closing line. Never set accessory or color_hex on the host.\n"
        "- 2D PHONE UI (phone_ui): whenever a text message, iMessage, phishing page, bank/OTP alert or the defense action "
        "(forwarding the scam to 7726, turning on app-based 2FA) is on screen, describe it with phone_ui instead of screen_ui: "
        "{template, mode, sender, body, url, amount, stamp, items, highlight, flag}. mode='pip' floats the phone beside "
        "the host (use it in host_studio shots); mode='takeover' fills the frame for dense payloads or 'spot the red flag' "
        "reveals. Write REAL readable content: exact sender number/name, the full message body, the spoofed domain in url "
        "(no 'https://'), the exact dollar amount. When narration calls out the red flag, set flag to the exact element "
        "('sender', 'url', 'amount', or 'body' + highlight = a phrase copied verbatim from body) — the renderer animates a "
        "red arrow and bracket onto it. Any amount, code or domain spoken in that shot MUST be visible in the phone_ui.\n"
        "- STATUS PILL (hud_label): prefer the brand vocabulary 'CRITICAL THREAT', 'PHISHING ATTACK', 'SIM BROADCAST', "
        "'AUTH BYPASSED', 'DATA DRAIN', 'DEFENSE ACTION' (or a short story-specific label).\n\n"
        "=== EXACT ALLOWED ENUMS (DO NOT INVENT NEW KEYS OR VALUES; extra='forbid') ===\n"
        f"{enum_block}\n"
        "=== REQUIRED TOP-LEVEL JSON KEYS ===\n"
        "schema_version ('1.0.0'), episode_id, source_url, source_name, published_date (YYYY-MM-DD), "
        "verified_facts (EXACTLY 3 strings, each 15-240 chars citing concrete receipts from the article), "
        "title (<= 58 chars), description (with 'Sources: ...' and ZERO URLs), pinned_comment, "
        "tags (12-15 lowercase search queries, no '#Shorts'), entity_tags (3-8 snake_case tags), "
        "threat_level (integer 1-10), hook_visual_match_check (explains how Shot 1 visual depicts Line 1), "
        "loop_bridge_note, victim_persona, scammer_persona, authority_persona, shots[].\n"
        "Each shot object keys (ONLY these keys allowed): shot_id, beat, narration_text, duration_sec, "
        "set_id, camera_move, actors (list of 0-3 objects with role, slot, face, anim, accessory), "
        "screen_ui (null or object with type, header, body, highlight_red_text, badge_text, amount_start, amount_end), "
        "phone_ui (null or object with template, mode, sender, body, url, amount, stamp, items, highlight, flag), "
        "props (list of 0-4 PropId strings), sfx, music_mood, hud_label (null or short <= 24 char badge).\n"
        f"Use exact episode_id='{episode_id}', source_url='{source_url}', source_name='{source_name}', published_date='{pub_date}'.\n"
        f"{retry_block}\n"
        "=== VERIFIED PRIMARY SOURCE ARTICLE ===\n"
        f"Source: {source_name}\n"
        f"Date: {pub_date}\n"
        f"Headline: {headline}\n"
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


def _repair_short_cast(set_id: str, actors: list[Any]) -> list[dict[str, Any]]:
    """Host only in host_studio (alone, centred); split screens always bind both halves."""
    clean = [dict(a) for a in actors if isinstance(a, dict)]
    if set_id == "giant_phone_ui":
        return []
    if set_id == "host_studio":
        src = next((a for a in clean if a.get("role") == "host"), {})
        return [{"role": "host", "slot": "center", "face": src.get("face") or "calm", "anim": src.get("anim") or "pointing"}]
    for a in clean:
        if a.get("role") == "host":
            a["role"] = "authority"
    if set_id == "split_screen_call":
        by_slot = {a.get("slot"): a for a in clean}
        center = by_slot.pop("center", None)
        if center is not None:
            want = "right" if center.get("role") == "scammer" else "left"
            if want in by_slot:
                want = "left" if want == "right" else "right"
            if want not in by_slot:
                by_slot[want] = {**center, "slot": want}
        by_slot.setdefault("left", {"role": "victim", "slot": "left", "face": "suspicious", "anim": "answering_call"})
        by_slot.setdefault("right", {"role": "scammer", "slot": "right", "face": "evil_grin", "anim": "answering_call"})
        clean = [by_slot["left"], by_slot["right"]]
    return clean


def _clean_phone_ui(raw: dict[str, Any]) -> dict[str, Any] | None:
    """Sanitize an LLM-authored phone_ui object; returns None when it cannot be made valid."""
    limits = {"sender": 48, "body": 220, "url": 60, "amount": 20, "stamp": 18, "highlight": 60}
    ui: dict[str, Any] = {}
    template = str(raw.get("template") or "").strip().lower()
    if template not in {e.value for e in PhoneUITemplate}:
        return None
    ui["template"] = template
    mode = str(raw.get("mode") or "pip").strip().lower()
    ui["mode"] = mode if mode in {e.value for e in PhoneUIMode} else "pip"
    for key, limit in limits.items():
        val = raw.get(key)
        if isinstance(val, int | float) and not isinstance(val, bool):
            val = str(val)
        if isinstance(val, str) and val.strip():
            text = val.strip()
            if key == "url":
                text = re.sub(r"^https?://", "", text, flags=re.IGNORECASE)
            ui[key] = text[:limit]
    if isinstance(raw.get("items"), list):
        ui["items"] = [str(i).strip()[:40] for i in raw["items"] if str(i).strip()][:4]
    flag = str(raw.get("flag") or "").strip().lower()
    if flag in ("sender", "url", "amount", "body") and template != "defense_action":
        present = {
            "sender": bool(ui.get("sender")),
            "url": bool(ui.get("url")),
            "amount": bool(ui.get("amount")),
            "body": bool(ui.get("highlight") and ui.get("body") and ui["highlight"].lower() in ui["body"].lower()),
        }
        if present[flag]:
            ui["flag"] = flag
    try:
        return PhoneUI.model_validate(ui).model_dump(mode="json")
    except ValidationError:
        return None


def _normalize_candidate_payload(
    raw: dict[str, Any],
    *,
    episode_id: str,
    source_url: str,
    source_name: str,
    published_date: str,
    fallback_entity_tags: list[str],
    story_context: str = "",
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
        "victim_persona",
        "scammer_persona",
        "authority_persona",
        "shots",
    }
    data = {k: v for k, v in raw.items() if k in allowed_top}
    for key, enum_cls in (
        ("victim_persona", VictimPersona),
        ("scammer_persona", ScammerPersona),
        ("authority_persona", AuthorityPersona),
    ):
        val = data.get(key)
        norm_val = str(val).strip().lower().replace(" ", "_").replace("-", "_") if isinstance(val, str) else None
        data[key] = norm_val if norm_val in {e.value for e in enum_cls} else None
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
        "set_id", "camera_move", "actors", "screen_ui", "phone_ui", "props", "sfx", "music_mood", "hud_label",
    }
    allowed_actor = {"role", "slot", "face", "anim", "accessory", "color_hex"}
    allowed_ui = {
        "type", "header", "body", "highlight_red_text", "badge_text", "amount_start", "amount_end",
    }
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
                if isinstance(ui.get("badge_text"), str):
                    ui["badge_text"] = ui["badge_text"].strip()[:36] or None
                for amt_key in ("amount_start", "amount_end"):
                    raw_amt = ui.get(amt_key)
                    if isinstance(raw_amt, str):
                        cleaned_num = re.sub(r"[^0-9.-]+", "", raw_amt)
                        try:
                            ui[amt_key] = float(cleaned_num) if cleaned_num else None
                        except ValueError:
                            ui[amt_key] = None

                # Semantic ScreenUI self-healing for known template mismatches
                ui_type = str(ui.get("type") or "")
                combined_ui = " ".join(
                    str(v)
                    for v in (
                        ui.get("header"),
                        ui.get("body"),
                        ui.get("highlight_red_text"),
                        ui.get("badge_text"),
                        s.get("hud_label"),
                    )
                    if v
                )
                if (
                    ui_type == "phishing_url"
                    and _OFFICIAL_SITE_RE.search(combined_ui)
                    and not _FAKE_SITE_RE.search(combined_ui)
                ):
                    ui["type"] = "safe_verified_site"
                    ui.setdefault("badge_text", "OFFICIAL VERIFIED SITE")
                elif ui_type == "otp_alert" and not _OTP_DIGITS_RE.search(
                    f"{ui.get('highlight_red_text') or ''} {ui.get('body') or ''}"
                ):
                    ui["type"] = "alert_report"
                elif ui_type == "crypto_drain":
                    amt_s = ui.get("amount_start")
                    if not isinstance(amt_s, int | float) or amt_s < 10.0:
                        ui["type"] = "cookie_hijack" if _COOKIE_TOKEN_RE.search(combined_ui) else "alert_report"
                        ui["amount_start"] = None
                        ui["amount_end"] = None
                elif ui_type == "bank_balance":
                    amt_s = ui.get("amount_start")
                    amt_e = ui.get("amount_end")
                    if (
                        isinstance(amt_s, int | float)
                        and 0.0 < amt_s < 10.0
                        and amt_e == 0.0
                        and _COOKIE_TOKEN_RE.search(combined_ui)
                    ):
                        ui["type"] = "cookie_hijack"
                        ui["amount_start"] = None
                        ui["amount_end"] = None
                s["screen_ui"] = ui

            if isinstance(s.get("phone_ui"), dict):
                s["phone_ui"] = _clean_phone_ui(s["phone_ui"])
            else:
                s.pop("phone_ui", None)

            # Never use phone_close_up when no screen_ui exists (avoids zooming into actor foreheads)
            if s.get("camera_move") == "phone_close_up" and not s.get("screen_ui"):
                s["camera_move"] = "dramatic_zoom"

            # Keep giant_phone_ui unobstructed and decluttered
            if s.get("set_id") == "giant_phone_ui":
                s["actors"] = []
                if isinstance(s.get("props"), list):
                    s["props"] = s["props"][:2]
            elif isinstance(s.get("props"), list):
                s["props"] = s["props"][:4]
            s["actors"] = _repair_short_cast(str(s.get("set_id") or ""), s.get("actors") or [])
            norm_shots.append(s)

        # Strip unrelated call/Wi-Fi templates, scam lock_icon, and cute calm scammer face
        narration_blob = " ".join(
            str(item.get("narration_text") or "") for item in norm_shots
        )
        full_context = f"{story_context} {data.get('description', '')} {narration_blob}"
        story_has_wifi = bool(_WIFI_STORY_RE.search(full_context))
        story_has_call = bool(_CALL_STORY_RE.search(full_context))
        used_sets = {str(item.get("set_id") or "") for item in norm_shots}
        fallback_set = next(
            (cand for cand in _DARK_FALLBACK_SETS if cand not in used_sets),
            "bank_vault",
        )
        for s in norm_shots:
            props = s.get("props")
            if isinstance(props, list):
                if not story_has_wifi and "wifi_waves" in props:
                    props = [p for p in props if p != "wifi_waves"]
                ui_obj = s.get("screen_ui")
                if isinstance(ui_obj, dict) and "lock_icon" in props:
                    ui_t = str(ui_obj.get("type") or "")
                    ui_txt = " ".join(
                        str(v)
                        for v in (ui_obj.get("header"), ui_obj.get("body"), ui_obj.get("badge_text"))
                        if v
                    )
                    is_scam_card = (
                        ui_t in ("phishing_url", "cookie_hijack")
                        or (
                            ui_t == "app_store_listing"
                            and (s.get("beat") != "twist_defense" or bool(_FAKE_SITE_RE.search(ui_txt)))
                        )
                    )
                    if is_scam_card:
                        props = ["warning_stamp" if p == "lock_icon" else p for p in props]
                # Deduplicate while preserving order
                dedup_props: list[str] = []
                for p in props:
                    if p not in dedup_props:
                        dedup_props.append(p)
                s["props"] = dedup_props
            if not story_has_call:
                if s.get("set_id") == "split_screen_call":
                    s["set_id"] = fallback_set
                    used_sets.add(fallback_set)
                    fallback_set = next(
                        (cand for cand in _DARK_FALLBACK_SETS if cand not in used_sets),
                        "server_rack_room",
                    )
                for a in s.get("actors") or []:
                    if a.get("anim") == "answering_call":
                        a["anim"] = "staring_at_phone"
            for a in s.get("actors") or []:
                if a.get("role") == "scammer" and a.get("face") == "calm":
                    a["face"] = "evil_grin"

        # Lock role accessory & color_hex continuity so glasses/hoodies never vanish mid-episode
        role_primary_acc: dict[str, str] = {}
        role_primary_color: dict[str, str] = {}
        for s in norm_shots:
            is_call_shot = s.get("set_id") in _CALL_CONTEXT_SETS
            for a in s.get("actors") or []:
                role = a.get("role")
                if not isinstance(role, str):
                    continue
                acc = a.get("accessory")
                is_call_actor = is_call_shot or a.get("anim") in _CALL_CONTEXT_ANIMS
                if (
                    role not in role_primary_acc
                    and isinstance(acc, str)
                    and acc not in ("", "none")
                    and not (acc == "headset" and is_call_actor)
                ):
                    role_primary_acc[role] = acc
                color = a.get("color_hex")
                if role not in role_primary_color and isinstance(color, str) and color:
                    role_primary_color[role] = color

        for s in norm_shots:
            is_call_shot = s.get("set_id") in _CALL_CONTEXT_SETS
            for a in s.get("actors") or []:
                role = a.get("role")
                if not isinstance(role, str):
                    continue
                if role in role_primary_acc:
                    acc = a.get("accessory")
                    is_call_actor = is_call_shot or a.get("anim") in _CALL_CONTEXT_ANIMS
                    if not (acc == "headset" and is_call_actor):
                        a["accessory"] = role_primary_acc[role]
                if role in role_primary_color and not a.get("color_hex"):
                    a["color_hex"] = role_primary_color[role]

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
    required_brands: list[str] | None = None,
) -> list[str]:
    """Return editorial pacing/variety issues beyond core Pydantic v2 schema checks."""
    errors: list[str] = []
    raw_words = episode.total_word_count()
    if raw_words < MIN_RAW_WORDS:
        errors.append(
            f"Total narration too short ({raw_words} words < {MIN_RAW_WORDS}); expand slightly to hit 42-48s."
        )
    if raw_words > MAX_RAW_WORDS:
        errors.append(
            f"Total narration too long ({raw_words} words > {MAX_RAW_WORDS}); tighten each shot to 6-8 words so TTS stays under 55s."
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

    if episode.shots[0].set_id == SetId.OFFICE_HR_DESK and episode.shots[0].screen_ui is None:
        errors.append(
            "Shot 1 opens on plain bright 'office_hr_desk' with screen_ui=null; open on 'giant_phone_ui' or a high-contrast dark set instead."
        )

    phone_hero_shots = sum(1 for s in episode.shots if s.set_id == SetId.GIANT_PHONE_UI)
    if phone_hero_shots > MAX_GIANT_PHONE_SHOTS:
        errors.append(
            f"Too many giant_phone_ui shots ({phone_hero_shots} > {MAX_GIANT_PHONE_SHOTS}); every episode looks the same. "
            "Move some screen moments into story sets (actor staring_at_phone with screen_ui, or monitors in hacker_den/office_hr_desk/cyber_ops_center)."
        )

    hook_lower = episode.shots[0].narration_text.strip().lower()
    for weak in WEAK_HOOK_PREFIXES:
        if hook_lower.startswith(weak):
            errors.append(
                f"Shot 1 opens with weak phrase '{weak}...'; start mid-action with concrete stakes instead."
            )

    all_narration_lower = " ".join(s.narration_text for s in episode.shots).lower()
    jargon_hits = [phrase for phrase in CORPORATE_JARGON_PHRASES if phrase in all_narration_lower]
    if jargon_hits:
        errors.append(
            f"Narration contains robotic corporate jargon ({jargon_hits}); rewrite in plain everyday spoken English."
        )

    if required_brands:
        matched_brands = [
            b for b in required_brands if re.search(rf"\b{re.escape(b.lower())}\b", all_narration_lower)
        ]
        opening_text = " ".join(s.narration_text for s in episode.shots[:3]).lower()
        opening_has_brand = any(
            re.search(rf"\b{re.escape(b.lower())}\b", opening_text) for b in required_brands
        )
        needed_total = min(2, len(required_brands))
        if len(matched_brands) < needed_total or not opening_has_brand:
            errors.append(
                f"Narration omits the real headline brand/platform names {required_brands} (found {matched_brands}); "
                "name at least one right in Shots 1-3 and mention the real brand/site out loud."
            )

    if not any(s.sfx == SfxId.RECORD_SCRATCH for s in episode.shots):
        errors.append("Beat 4 twist missing: include at least one shot with sfx='record_scratch'.")

    # Prevent baked-in double loops where the final shot replays Shot 1's opening line verbatim
    first_words = set(re.findall(r"[a-z0-9]+", episode.shots[0].narration_text.lower()))
    last_words = set(re.findall(r"[a-z0-9]+", episode.shots[-1].narration_text.lower()))
    if len(first_words) >= 4 and len(last_words) >= 4:
        overlap_ratio = len(first_words & last_words) / len(first_words)
        if overlap_ratio >= 0.6:
            errors.append(
                "Final shot repeats Shot 1's opening line (baked-in double loop); end the final shot on its own "
                "complete closing sentence so platform auto-loop supplies Shot 1."
            )

    snake_tokens = re.findall(r"\b[a-z]{1,8}_[a-z0-9_]{2,16}\b", " ".join(s.narration_text for s in episode.shots))
    if snake_tokens:
        errors.append(
            f"Narration contains raw snake_case code tokens ({snake_tokens[:4]}); keep technical tokens on screen_ui only and speak plain English."
        )

    if re.search(r"\blet\s+us\b(?!\s+know\b)", all_narration_lower):
        errors.append("Narration uses stiff 'Let us ...'; use the natural contraction \"Let's\" like a real narrator.")

    role_acc_seen: dict[str, set[str]] = {}
    for s in episode.shots:
        if s.camera_move == CameraMove.PHONE_CLOSE_UP and s.screen_ui is None:
            errors.append(
                f"Shot {s.shot_id} uses camera_move='phone_close_up' with screen_ui=null; attach a screen_ui or use another camera move."
            )
        for actor in s.actors:
            role_acc_seen.setdefault(actor.role.value, set()).add(actor.accessory or "none")
        ui = s.screen_ui
        if ui is not None:
            combined = " ".join(
                part
                for part in (ui.header, ui.body, ui.highlight_red_text or "", ui.badge_text or "", s.hud_label or "")
                if part
            )
            if ui.type == ScreenUIType.OTP_ALERT and not _OTP_DIGITS_RE.search(
                f"{ui.highlight_red_text or ''} {ui.body}"
            ):
                errors.append(
                    f"Shot {s.shot_id} uses screen_ui.type='otp_alert' without a 4-8 digit numeric code; use 'alert_report' instead."
                )
            if ui.type == ScreenUIType.CRYPTO_DRAIN and (ui.amount_start is None or ui.amount_start < 10.0):
                errors.append(
                    f"Shot {s.shot_id} uses screen_ui.type='crypto_drain' without real amount_start >= 10; use 'cookie_hijack' or 'alert_report'."
                )
            if (
                ui.type == ScreenUIType.PHISHING_URL
                and _OFFICIAL_SITE_RE.search(combined)
                and not _FAKE_SITE_RE.search(combined)
            ):
                errors.append(
                    f"Shot {s.shot_id} uses screen_ui.type='phishing_url' for an official website; use 'safe_verified_site'."
                )

    for role_name, accs in role_acc_seen.items():
        if {a for a in accs if a != "none"} and "none" in accs:
            errors.append(
                f"Role '{role_name}' drops accessory mid-episode ({sorted(accs)}); keep accessories consistent across all shots."
            )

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

    keys = get_gemini_api_keys(api_key)
    if not keys:
        raise RuntimeError("GEMINI_API_KEY, GEMINI_API_KEY1, or GEMINI_API_KEY2 is required.")

    last_err: Exception | None = None
    for model_name in models_to_try:
        all_quota_exhausted = True
        for key_idx, key in enumerate(keys, start=1):
            client = genai.Client(api_key=key, http_options=types.HttpOptions(timeout=45_000))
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
                    msg = redact_secrets(f"{type(exc).__name__}: {str(exc)[:240]}", keys)
                    print(
                        f"  WARN: director model={model_name} key#{key_idx} attempt={attempt + 1} failed: {msg}",
                        file=sys.stderr,
                    )
                    if is_quota_exhausted_error(exc):
                        break
                    all_quota_exhausted = False
                    if _is_retryable_api_error(exc):
                        _DEGRADED_DIRECTOR_MODELS.add(model_name)
                        if attempt == 0 and "404" not in str(exc) and "504" not in str(exc):
                            time.sleep(2.0)
                            continue
                    break
        if model_name == "gemini-3.8-flash" and all_quota_exhausted:
            raise RuntimeError(
                f"gemini-3.8-flash hit 429 RESOURCE_EXHAUSTED across all {len(keys)} API key(s); stopping to preserve quality."
            )

    raise RuntimeError(
        f"All Gemini director models failed ({models_to_try}) across {len(keys)} key(s). Last error: {last_err}"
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
        keys = get_gemini_api_keys(api_key)
        if not keys:
            raise RuntimeError("GEMINI_API_KEY, GEMINI_API_KEY1, or GEMINI_API_KEY2 environment variable is required to generate Director JSON.")
        key = keys[0]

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
    recent_history = load_recent_visual_history(drafts_dir, published_dir)
    sanitizer = PronunciationSanitizer.from_file(pronunciation_path)
    source_url = str(story["url"])
    source_name = str(story.get("source_name") or "Primary Security Alert")
    fallback_tags = list(story.get("entity_tags") or [])
    story_title = str(story.get("title") or "")
    story_context = f"{story_title} {story.get('summary') or ''} {str(story.get('article_text') or '')[:1200]}"
    required_brands = extract_story_brands(story_title)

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
            recent_history=recent_history,
        )
        raw_obj, used_model = caller(prompt)
        normalized = _normalize_candidate_payload(
            raw_obj,
            episode_id=episode_id,
            source_url=source_url,
            source_name=source_name,
            published_date=pub_date,
            fallback_entity_tags=fallback_tags,
            story_context=story_context,
        )
        # Deterministic brand style: lock the host, pick the black & red attacker archetype, upgrade
        # message screens to the 2D phone component and close any cut-off outro line.
        normalized, _style_notes = apply_brand_style(normalized)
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
            required_brands=required_brands,
        )
        editorial_errors.extend(
            f"Brand style gate: {issue}" for issue in style_qa_report(candidate.model_dump(mode="json"))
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
