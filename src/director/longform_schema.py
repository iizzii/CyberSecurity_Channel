"""Strict Pydantic v2 contract (schema 2.x) for native 16:9 TrapBlock YouTube documentaries.

A :class:`LongformDocumentary` is organized as chapters -> narration blocks (paragraphs that are
voiced in one continuous take so prosody flows naturally) -> shots (each shot is ONE visual:
either a blocky 3D scene or a 2D documentary motion graphic such as a recreated headline,
animated stat, quote card, case file, flow diagram, timeline or checklist).

Pacing, stakes and polish rules enforced here (from the v1 creator audit):
  - Natural spoken English: stiff uncontracted phrasing like "Let us" is rejected.
  - Escalating threat meter: trap chapters must be non-decreasing in threat level.
  - Visual variety: trap chapters need >= 2 evidence graphics and >= 3 distinct 3D sets.
  - Short punchy lines are allowed, but every shot carries a real visual beat.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from enum import StrEnum
from itertools import pairwise
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from src.director.schema import (
    EPISODE_ID_PATTERN,
    TITLE_COUNT_SPAM_PATTERN,
    Actor,
    AuthorityPersona,
    CameraMove,
    PropId,
    ScammerPersona,
    ScreenUI,
    SetId,
    SfxId,
    VictimPersona,
    find_banned_terms,
)

LONGFORM_SCHEMA_VERSION = "2.0.0"
WORDS_PER_SEC_ESTIMATE = 2.4  # natural documentary narration at kokoro_speed=1.0 (~145 wpm)
STIFF_PHRASE_RE = re.compile(r"\b(let us|do not|does not|did not|cannot|it is|you are|they are|we are|that is)\b", re.I)
HARD_STIFF_RE = re.compile(r"\blet us\b", re.I)
ALLOWED_ICONS = frozenset(
    {
        "user",
        "phone",
        "laptop",
        "hacker",
        "server",
        "bank",
        "globe",
        "cookie",
        "key",
        "lock",
        "shield",
        "mail",
        "qr",
        "sim",
        "tower",
        "bot",
        "chat",
        "money",
    }
)


def _clean(value: str | None, field: str) -> str | None:
    if value is None:
        return None
    hits = find_banned_terms(value, check_shorts_tag=True)
    if hits:
        raise ValueError(f"{field} contains banned terms: {hits} ({value!r})")
    return value


class GraphicType(StrEnum):
    """2D documentary motion-graphic templates rendered by ``renderer/three_stage/graphics.js``."""

    HEADLINE = "headline"
    STAT = "stat"
    QUOTE = "quote"
    CASE_FILE = "case_file"
    FLOW = "flow"
    TIMELINE = "timeline"
    CHECKLIST = "checklist"
    PHONE = "phone"


class PhoneTemplate(StrEnum):
    """Readable 2D smartphone screens (renderer: graphics.js `phone` template)."""

    SMS = "sms"  # green-bubble SMS thread from a number / short code
    IMESSAGE = "imessage"  # blue-bubble iMessage from an iCloud email address
    PHISHING_WEB = "phishing_web"  # spoofed web page: address bar, fake agency header, fee + card fields
    BANK_ALERT = "bank_alert"  # bank OTP / wallet-provisioning alert SMS
    REPORT_SPAM = "report_spam"  # defense action: forward the scam text to 7726 (SPAM)


PHONE_FLAGS = ("sender", "url", "amount", "body")


class Graphic(BaseModel):
    """Evidence/explainer graphic. Text is auto-fit by the renderer and QA-blocked on overflow."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    type: GraphicType
    kicker: str | None = Field(default=None, max_length=48)
    title: str | None = Field(default=None, max_length=140)
    body: str | None = Field(default=None, max_length=240)
    highlight: str | None = Field(default=None, max_length=60)
    stamp: str | None = Field(default=None, max_length=18)
    source: str | None = Field(default=None, max_length=96)
    count_to: float | None = Field(default=None, ge=0.0, le=1e12)
    prefix: str = Field(default="", max_length=4)
    suffix: str = Field(default="", max_length=10)
    decimals: int = Field(default=0, ge=0, le=2)
    items: list[str] = Field(default_factory=list, max_length=6)
    item_labels: list[str] = Field(default_factory=list, max_length=6)
    item_icons: list[str] = Field(default_factory=list, max_length=6)
    attacker_index: int | None = Field(default=None, ge=0, le=5)
    accent: Literal["danger", "safe", "info"] | None = None
    # --- phone screen fields (type == "phone") ---
    phone_template: PhoneTemplate | None = None
    sender: str | None = Field(default=None, max_length=48)
    url: str | None = Field(default=None, max_length=60)
    amount: str | None = Field(default=None, max_length=20)
    flag: Literal["sender", "url", "amount", "body"] | None = None

    @field_validator("kicker", "title", "body", "highlight", "stamp", "source", "sender", "url", "amount")
    @classmethod
    def _no_banned(cls, value: str | None) -> str | None:
        return _clean(value, "graphic text")

    @field_validator("items", "item_labels")
    @classmethod
    def _items_clean(cls, values: list[str]) -> list[str]:
        out: list[str] = []
        for item in values:
            text = item.strip()
            if not text or len(text) > 90:
                raise ValueError("Graphic items/labels must be 1-90 characters.")
            _clean(text, "graphic item")
            out.append(text)
        return out

    @field_validator("item_icons")
    @classmethod
    def _icons_allowed(cls, values: list[str]) -> list[str]:
        for icon in values:
            if icon not in ALLOWED_ICONS:
                raise ValueError(f"Unknown icon {icon!r}; allowed: {sorted(ALLOWED_ICONS)}")
        return values

    @model_validator(mode="after")
    def _per_type_requirements(self) -> Graphic:
        t = self.type
        if t == GraphicType.HEADLINE:
            if not (self.kicker and self.title):
                raise ValueError("headline graphic requires kicker (source · date) and title.")
            if self.highlight and self.highlight.lower() not in f"{self.title} {self.body or ''}".lower():
                raise ValueError("headline highlight must appear verbatim in title or body.")
        elif t == GraphicType.STAT:
            if self.count_to is None or not self.title or not self.source:
                raise ValueError("stat graphic requires count_to, title (label) and source.")
        elif t == GraphicType.QUOTE:
            if not (self.body and self.source):
                raise ValueError("quote graphic requires body (quote) and source (attribution).")
        elif t == GraphicType.CASE_FILE:
            if not self.title or not (3 <= len(self.items) <= 5) or len(self.items) != len(self.item_labels):
                raise ValueError("case_file requires title and 3-5 items with matching item_labels.")
        elif t == GraphicType.FLOW:
            if not (3 <= len(self.items) <= 4):
                raise ValueError("flow graphic requires 3-4 node labels in items.")
            if any(len(i) > 22 for i in self.items):
                raise ValueError("flow node labels must be <= 22 characters.")
            if self.item_icons and len(self.item_icons) != len(self.items):
                raise ValueError("flow item_icons must match items length.")
            if self.attacker_index is not None and self.attacker_index >= len(self.items):
                raise ValueError("flow attacker_index out of range.")
        elif t == GraphicType.TIMELINE:
            if not self.title or not (3 <= len(self.items) <= 6) or len(self.items) != len(self.item_labels):
                raise ValueError("timeline requires title and 3-6 items with matching item_labels.")
        elif t == GraphicType.CHECKLIST and (not self.title or not (2 <= len(self.items) <= 6)):
            raise ValueError("checklist requires title and 2-6 items.")
        elif t == GraphicType.PHONE:
            self._phone_requirements()
        return self

    def _phone_requirements(self) -> None:
        tpl = self.phone_template
        if tpl is None:
            raise ValueError("phone graphic requires phone_template.")
        if tpl in (PhoneTemplate.SMS, PhoneTemplate.IMESSAGE, PhoneTemplate.BANK_ALERT) and not (self.sender and self.body):
            raise ValueError(f"phone '{tpl.value}' requires sender (number / email / short code) and body (message text).")
        if tpl == PhoneTemplate.IMESSAGE and self.sender and "@" not in self.sender:
            raise ValueError("phone 'imessage' sender must be the attacker's email address (e.g. parcel.alert882@icloud.com).")
        if tpl == PhoneTemplate.PHISHING_WEB and not (self.url and (self.sender or self.title)):
            raise ValueError("phone 'phishing_web' requires url (domain in the address bar) and sender/title (fake agency header).")
        if tpl == PhoneTemplate.REPORT_SPAM and not self.body:
            raise ValueError("phone 'report_spam' requires body (the scam text being forwarded).")
        if self.body and len(self.body) > 220:
            raise ValueError("phone body must be <= 220 characters so it stays readable on screen.")
        if len(self.items) > 4 or any(len(i) > 40 for i in self.items):
            raise ValueError("phone items (form fields / extra bubbles) must be <= 4 entries of <= 40 characters.")
        if self.flag:
            if tpl == PhoneTemplate.REPORT_SPAM:
                raise ValueError("report_spam is a defense screen; it cannot carry a red flag.")
            present = {
                "sender": bool(self.sender),
                "url": bool(self.url),
                "amount": bool(self.amount),
                "body": bool(self.highlight and self.body and self.highlight.lower() in self.body.lower()),
            }
            if not present[self.flag]:
                raise ValueError(
                    f"phone flag '{self.flag}' must point at visible content (set {self.flag}"
                    + (" and a highlight phrase that appears verbatim in body" if self.flag == "body" else "")
                    + ")."
                )


class LongformShot(BaseModel):
    """One visual beat (3D scene OR 2D graphic) carrying a sentence or clause of narration."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    narration_text: str = Field(default="", max_length=360)
    hold_sec: float = Field(default=0.0, ge=0.0, le=4.0)
    beat_label: str | None = Field(default=None, max_length=34)
    graphic: Graphic | None = None
    set_id: SetId | None = None
    camera_move: CameraMove = CameraMove.STATIC
    actors: list[Actor] = Field(default_factory=list, max_length=3)
    screen_ui: ScreenUI | None = None
    props: list[PropId] = Field(default_factory=list, max_length=6)
    sfx: SfxId = SfxId.NONE

    @field_validator("narration_text")
    @classmethod
    def _narration_clean(cls, value: str) -> str:
        _clean(value, "narration_text")
        if HARD_STIFF_RE.search(value):
            raise ValueError(f"Use natural contractions (\"Let's\", not \"Let us\"): {value!r}")
        return value

    @field_validator("beat_label")
    @classmethod
    def _label_clean(cls, value: str | None) -> str | None:
        return _clean(value, "beat_label")

    @model_validator(mode="after")
    def _visual_rules(self) -> LongformShot:
        if (self.graphic is None) == (self.set_id is None):
            raise ValueError("Each shot needs exactly one visual: either graphic OR set_id.")
        if not self.narration_text.strip() and self.hold_sec < 0.6:
            raise ValueError("Silent shots (no narration) need hold_sec >= 0.6.")
        if self.graphic is None:
            if self.camera_move == CameraMove.PHONE_CLOSE_UP and self.screen_ui is None:
                raise ValueError("camera_move='phone_close_up' requires screen_ui.")
            if self.set_id == SetId.GIANT_PHONE_UI and self.actors:
                raise ValueError("giant_phone_ui shots must have actors=[] for clean phone framing.")
            slots = [a.slot for a in self.actors]
            if len(slots) != len(set(slots)):
                raise ValueError("Duplicate actor slots in one shot.")
            if self.set_id == SetId.SPLIT_SCREEN_CALL and not {"left", "right"} <= {s.value for s in slots}:
                raise ValueError("split_screen_call needs a character on BOTH halves (slot 'left' AND slot 'right').")
            roles = {a.role.value for a in self.actors}
            if self.set_id == SetId.HOST_STUDIO and (roles != {"host"} or len(self.actors) != 1):
                raise ValueError("host_studio shots show exactly one actor: the locked channel host (role 'host').")
            if "host" in roles and self.set_id != SetId.HOST_STUDIO:
                raise ValueError("The channel host (role 'host') only appears in set 'host_studio'.")
        elif self.actors or self.screen_ui or self.props:
            raise ValueError("Graphic shots must not define actors, screen_ui, or props.")
        return self

    def word_count(self) -> int:
        return len(self.narration_text.split())


class BlockMood(StrEnum):
    """Narrative mood of a paragraph — drives the procedural score cue."""

    COLD_OPEN = "cold_open"
    INVESTIGATE = "investigate"
    TENSION = "tension"
    IMPACT = "impact"
    FREEZE = "freeze"
    DEFENSE = "defense"
    RESOLVE = "resolve"


class NarrationBlock(BaseModel):
    """A paragraph voiced in one continuous take (natural prosody) spanning several shots."""

    model_config = ConfigDict(extra="forbid")

    mood: BlockMood
    pause_after_sec: float = Field(default=0.45, ge=0.0, le=2.5)
    shots: list[LongformShot] = Field(..., min_length=1, max_length=14)

    def word_count(self) -> int:
        return sum(s.word_count() for s in self.shots)


class SourceReference(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=80)
    url: HttpUrl


class LongformChapter(BaseModel):
    """Self-contained documentary chapter (intro, trap, or defense playbook)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    chapter_id: str
    kind: Literal["intro", "trap", "defense"]
    chapter_title: str = Field(..., min_length=6, max_length=64)
    card_kicker: str = Field(..., min_length=2, max_length=28)
    card_subtitle: str = Field(..., min_length=4, max_length=120)
    hud_chapter_label: str = Field(..., min_length=4, max_length=44)
    show_title_card: bool = True
    threat_level: int | None = Field(default=None, ge=1, le=10)
    threat_label: str | None = Field(default=None, max_length=14)
    source_name: str = Field(..., min_length=2, max_length=80)
    source_url: HttpUrl
    verified_facts: list[str] = Field(..., min_length=3, max_length=8)
    victim_persona: VictimPersona | None = None
    scammer_persona: ScammerPersona | None = None
    authority_persona: AuthorityPersona | None = None
    blocks: list[NarrationBlock] = Field(..., min_length=1, max_length=12)

    @field_validator("chapter_id")
    @classmethod
    def _chapter_id(cls, value: str) -> str:
        if not EPISODE_ID_PATTERN.match(value):
            raise ValueError(f"chapter_id must match {EPISODE_ID_PATTERN.pattern}: {value!r}")
        return value

    @field_validator("chapter_title", "card_kicker", "card_subtitle", "hud_chapter_label", "threat_label")
    @classmethod
    def _text_clean(cls, value: str | None) -> str | None:
        return _clean(value, "chapter text")

    @field_validator("verified_facts")
    @classmethod
    def _facts(cls, facts: list[str]) -> list[str]:
        for idx, fact in enumerate(facts, start=1):
            if not (10 <= len(fact.strip()) <= 300):
                raise ValueError(f"verified_facts[{idx}] must be 10-300 characters.")
        return [f.strip() for f in facts]

    @model_validator(mode="after")
    def _chapter_rules(self) -> LongformChapter:
        shots = self.all_shots()
        if not (3 <= len(shots) <= 48):
            raise ValueError(f"Chapter '{self.chapter_id}' must have 3-48 shots (got {len(shots)}).")
        if self.kind == "trap":
            if self.threat_level is None:
                raise ValueError(f"Trap chapter '{self.chapter_id}' requires threat_level.")
            graphics = sum(1 for s in shots if s.graphic is not None)
            sets = {s.set_id for s in shots if s.set_id is not None}
            if graphics < 2:
                raise ValueError(f"Trap chapter '{self.chapter_id}' needs >= 2 evidence graphics (got {graphics}).")
            if len(sets) < 3:
                raise ValueError(f"Trap chapter '{self.chapter_id}' needs >= 3 distinct 3D sets (got {len(sets)}).")
        prev_key: tuple[str, str] | None = None
        role_acc: dict[str, set[str]] = {}
        for shot in shots:
            if shot.set_id is not None:
                anim = shot.actors[0].anim.value if shot.actors else "none"
                key = (shot.set_id.value, anim)
                if key == prev_key and shot.set_id != SetId.GIANT_PHONE_UI:
                    raise ValueError(
                        f"Chapter '{self.chapter_id}' repeats the same set+pose back-to-back ({key}); vary the visual."
                    )
                prev_key = key
                for actor in shot.actors:
                    role_acc.setdefault(actor.role.value, set()).add(actor.accessory or "none")
            else:
                prev_key = None
        for role, accs in role_acc.items():
            if {a for a in accs if a != "none"} and "none" in accs:
                raise ValueError(f"Chapter '{self.chapter_id}' role '{role}' drops its accessory ({sorted(accs)}).")
        if not any(s.narration_text.strip() for s in shots):
            raise ValueError(f"Chapter '{self.chapter_id}' has no narration.")
        return self

    def all_shots(self) -> list[LongformShot]:
        return [shot for block in self.blocks for shot in block.shots]

    def word_count(self) -> int:
        return sum(b.word_count() for b in self.blocks)


class NarratorConfig(BaseModel):
    """Voice configuration: expressive Gemini TTS first, deterministic Kokoro ONNX fallback."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    engine: Literal["auto", "gemini", "kokoro"] = "auto"
    gemini_model: str | None = Field(default=None, max_length=80)
    gemini_voice: str = Field(default="Charon", min_length=2, max_length=32)
    style_notes: str = Field(
        default=(
            "A seasoned true-crime documentary narrator for a cybersecurity YouTube channel: confident, "
            "warm and conversational, with natural varied pacing, quiet tension in dramatic moments, a "
            "brief pause before reveals, and calm reassurance when giving advice."
        ),
        min_length=20,
        max_length=600,
    )
    kokoro_voice: str = Field(default="am_michael", min_length=2, max_length=32)
    kokoro_speed: float = Field(default=1.0, ge=0.85, le=1.15)

    @field_validator("gemini_model")
    @classmethod
    def _model_name(cls, value: str | None) -> str | None:
        if value is not None and not re.fullmatch(r"(models/)?[a-z0-9][a-z0-9.\-]{2,70}", value):
            raise ValueError(f"Invalid gemini_model name: {value!r}")
        return value

    @field_validator("gemini_voice", "kokoro_voice")
    @classmethod
    def _voice_name(cls, value: str) -> str:
        if not re.fullmatch(r"[A-Za-z][A-Za-z0-9_]{1,31}", value):
            raise ValueError(f"Invalid voice name: {value!r}")
        return value


class LongformDocumentary(BaseModel):
    """Multi-chapter 16:9 (>8 minute) YouTube documentary storyboard contract (schema 2.x)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    schema_version: str = Field(default=LONGFORM_SCHEMA_VERSION, pattern=r"^2\.\d+\.\d+$")
    documentary_id: str
    published_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    title: str = Field(..., min_length=12, max_length=95)
    description: str = Field(..., min_length=40, max_length=3800)
    pinned_comment: str | None = Field(default=None, max_length=280)
    tags: list[str] = Field(..., min_length=5, max_length=25)
    entity_tags: list[str] = Field(default_factory=list, max_length=15)
    thumbnail_path: str | None = Field(default=None, max_length=200)
    thumbnail_text: str | None = Field(default=None, max_length=32)
    narrator: NarratorConfig = Field(default_factory=NarratorConfig)
    caption_mode: Literal["cc_only", "burned"] = "cc_only"
    title_card_sec: float = Field(default=4.2, ge=2.5, le=6.0)
    end_screen_sec: float = Field(default=12.0, ge=5.0, le=20.0)
    sources: list[SourceReference] = Field(..., min_length=2, max_length=20)
    chapters: list[LongformChapter] = Field(..., min_length=3, max_length=12)

    @field_validator("documentary_id")
    @classmethod
    def _doc_id(cls, value: str) -> str:
        if not EPISODE_ID_PATTERN.match(value):
            raise ValueError(f"documentary_id must match {EPISODE_ID_PATTERN.pattern}: {value!r}")
        return value

    @field_validator("thumbnail_path")
    @classmethod
    def _thumb(cls, value: str | None) -> str | None:
        if value is None:
            return None
        if value.startswith(("/", "\\")) or ".." in Path(value).parts or not value.lower().endswith((".jpg", ".jpeg", ".png")):
            raise ValueError(f"Unsafe or unsupported thumbnail_path: {value!r}")
        return value

    @field_validator("title")
    @classmethod
    def _title(cls, value: str) -> str:
        _clean(value, "title")
        if TITLE_COUNT_SPAM_PATTERN.search(value):
            raise ValueError("title must not contain aggregator count spam like '(+4)'.")
        return value

    @field_validator("thumbnail_text")
    @classmethod
    def _thumb_text(cls, value: str | None) -> str | None:
        if value is None or not value.strip():
            return None
        return _clean(value.strip(), "thumbnail_text")

    @field_validator("description")
    @classmethod
    def _description(cls, value: str) -> str:
        _clean(value, "description")
        if "Sources:" not in value:
            raise ValueError("description must include a plain-text 'Sources:' credit line.")
        return value

    @field_validator("tags")
    @classmethod
    def _tags(cls, tags: list[str]) -> list[str]:
        for tag in tags:
            if not tag.strip() or len(tag) > 40:
                raise ValueError("Each tag must be 1-40 characters.")
            _clean(tag, "tag")
        return [t.strip() for t in tags]

    @model_validator(mode="after")
    def _documentary_rules(self) -> LongformDocumentary:
        ids = [c.chapter_id for c in self.chapters]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate chapter_id in documentary.")
        trap_levels = [c.threat_level for c in self.chapters if c.kind == "trap"]
        if any(b <= a for a, b in pairwise(trap_levels)):  # type: ignore[operator]
            raise ValueError(f"Trap threat levels must strictly escalate (each trap worse than the last); got {trap_levels}.")
        words = self.total_word_count()
        if not (700 <= words <= 2800):
            raise ValueError(f"Documentary narration must be 700-2800 words (got {words}).")
        return self

    def total_word_count(self) -> int:
        return sum(c.word_count() for c in self.chapters)

    def total_shot_count(self) -> int:
        return sum(len(c.all_shots()) for c in self.chapters)

    def estimated_total_duration_sec(self) -> float:
        # Faster narrator speeds (kokoro_speed > 1.0) proportionally shorten the spoken runtime.
        wps = WORDS_PER_SEC_ESTIMATE * max(0.85, float(self.narrator.kokoro_speed))
        speech = self.total_word_count() / wps
        holds = sum(s.hold_sec for c in self.chapters for s in c.all_shots())
        pauses = sum(b.pause_after_sec for c in self.chapters for b in c.blocks)
        cards = sum(self.title_card_sec for c in self.chapters if c.show_title_card)
        return round(speech + holds + pauses + cards + self.end_screen_sec, 1)


def validate_longform_file(path: Path) -> LongformDocumentary:
    """Load and strictly validate a schema-2.x documentary JSON file."""
    return LongformDocumentary.model_validate(json.loads(path.read_text(encoding="utf-8")))


# ---------------------------------------------------------------------------
# Pre-render script QA (continuity, teasers, filler, on-screen references)
# ---------------------------------------------------------------------------

_KW_STOP = frozenset(
    """
    about after again against also always another because before being between both cannot could
    does doing down during each even every from further have having here into just like more most
    much must never next only other over same should since some such than that their them then
    there these they this those through under until very what when where which while will with
    without would your yours you're it's that's here's there's we're they're don't
    scam scams scammer scammers trap traps text texts fake real hacker hackers attack attacks
    criminal criminals victim victims step steps chapter final first second third watch look
    see let's lets know need want make takes take time minutes seconds today right going
    the and for you are its but not how why who all one two now new our out get got can any way
    has had was were his her him she one's yet off own too did does via per
    """.split()
)
_DEFENSE_HINTS = frozenset(
    {"defense", "defend", "playbook", "protect", "protected", "shield", "stop", "block", "safe", "checklist", "neutralize", "lock", "beat"}
)
FILLER_RE = re.compile(
    r"(there's this thing|difference between an expert and a novice|as an ai\b|in this video\b|"
    r"lorem ipsum|\bum+\b|\buh+\b|you know what i mean|blah blah|insert (?:line|text)|\[.*?\])",
    re.I,
)
SCREEN_REF_RE = re.compile(
    r"\b(look(?: closely)? at|notice|spot|see|read)\s+(?:the|that|this|those)\s+(?:[\w'-]+\s+){0,2}"
    r"(sender|web ?address|url|link|domain|number|amount|email|address bar|code|charge)\b",
    re.I,
)


def _stem(word: str) -> str:
    w = re.sub(r"[^a-z0-9]", "", word.lower())
    if len(w) > 4 and w.endswith("ies"):
        return w[:-3] + "y"
    if len(w) > 4 and w.endswith("s") and not w.endswith("ss"):
        return w[:-1]
    return w


def keywords(text: str) -> set[str]:
    """Salient lowercase stems (>= 3 chars, no stop words) used for teaser / topic matching."""
    out: set[str] = set()
    for raw in re.findall(r"[A-Za-z0-9']+", text or ""):
        if raw.lower() in _KW_STOP:
            continue
        stem = _stem(raw)
        if len(stem) >= 3 and stem not in _KW_STOP and not stem.isdigit():
            out.add(stem)
    return out


def chapter_vocabulary(chapter: LongformChapter) -> set[str]:
    return keywords(f"{chapter.chapter_title} {chapter.card_subtitle} {chapter.hud_chapter_label}")


def tease_issue(
    chapters: list[LongformChapter], index: int, tail_text: str | None = None
) -> str | None:
    """Return a problem if chapter[index]'s outro does not tease chapter[index + 1] (or teases a later one)."""
    if index + 1 >= len(chapters):
        return None
    ch, nxt = chapters[index], chapters[index + 1]
    if tail_text is None:
        narrated = [s.narration_text for s in ch.all_shots() if s.narration_text.strip()]
        tail_text = " ".join(narrated[-2:])
    tail = keywords(tail_text)
    next_kw = chapter_vocabulary(nxt) | (_DEFENSE_HINTS if nxt.kind == "defense" else set())
    later: set[str] = set()
    for c in chapters[index + 2 :]:
        later |= chapter_vocabulary(c)
    later -= next_kw | chapter_vocabulary(ch)
    if tail & later:
        return (
            f"'{ch.chapter_id}' outro teases a LATER chapter ({sorted(tail & later)}) instead of the next one "
            f"('{nxt.chapter_title}')."
        )
    if not tail & next_kw:
        return f"'{ch.chapter_id}' outro does not tease the next chapter '{nxt.chapter_title}' (needs one of {sorted(next_kw)[:8]})."
    return None


def chapter_tease_report(doc: LongformDocumentary) -> list[str]:
    """Every chapter's final lines must bridge into chapters[i + 1] - never an out-of-order teaser."""
    chapters = list(doc.chapters)
    return [msg for i in range(len(chapters) - 1) if (msg := tease_issue(chapters, i))]


def chapter_script_issues(chapter: LongformChapter) -> list[str]:
    """Deterministic per-chapter script QA: filler/non-sequitur phrases and unreadable screen references."""
    issues: list[str] = []
    shots = chapter.all_shots()
    for i, shot in enumerate(shots):
        text = shot.narration_text
        if text and FILLER_RE.search(text):
            issues.append(f"'{chapter.chapter_id}' filler / non-sequitur line: {text[:90]!r}")
        if shot.set_id == SetId.GIANT_PHONE_UI and shot.screen_ui is None:
            issues.append(f"'{chapter.chapter_id}' giant_phone_ui shot has no screen content (use a 'phone' graphic).")
        if text and SCREEN_REF_RE.search(text):
            window = shots[max(0, i - 1) : i + 2]
            if not any(
                (s.graphic is not None and s.graphic.type in (GraphicType.PHONE, GraphicType.HEADLINE))
                or s.screen_ui is not None
                for s in window
            ):
                issues.append(
                    f"'{chapter.chapter_id}' narration points at an on-screen detail but no readable phone screen is shown: {text[:90]!r}"
                )
    return issues


def script_qa_report(doc: LongformDocumentary) -> list[str]:
    """Pre-render gate: filler lines, duplicated sentences, unreadable screen references, broken teasers."""
    issues: list[str] = []
    seen: set[str] = set()
    for chapter in doc.chapters:
        issues.extend(chapter_script_issues(chapter))
        for shot in chapter.all_shots():
            key = re.sub(r"\W+", " ", shot.narration_text.lower()).strip()
            if len(key.split()) >= 6:
                if key in seen:
                    issues.append(f"'{chapter.chapter_id}' repeats an earlier line verbatim: {shot.narration_text[:80]!r}")
                seen.add(key)
    issues.extend(chapter_tease_report(doc))
    return issues


def stiff_phrase_report(doc: LongformDocumentary) -> list[str]:
    """Advisory list of uncontracted phrases (soft warnings; 'Let us' is a hard error)."""
    hits: list[str] = []
    for chapter in doc.chapters:
        for shot in chapter.all_shots():
            for match in STIFF_PHRASE_RE.finditer(shot.narration_text):
                hits.append(f"{chapter.chapter_id}: '{match.group(0)}' in {shot.narration_text[:60]!r}")
    return hits


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate a TrapBlock long-form documentary (schema 2.x).")
    parser.add_argument("--validate", type=Path, required=True)
    parser.add_argument(
        "--strict", action="store_true", help="Fail on script QA issues (filler lines, broken teasers, unreadable screens)."
    )
    args = parser.parse_args(argv)
    doc = validate_longform_file(args.validate)
    est = doc.estimated_total_duration_sec()
    print(
        f"OK: {args.validate} valid ({len(doc.chapters)} chapters, {doc.total_shot_count()} shots, "
        f"{doc.total_word_count()} words, est ~{est:.0f}s / {est / 60:.1f} min)"
    )
    for warn in stiff_phrase_report(doc):
        print(f"  STYLE WARN: {warn}")
    qa = script_qa_report(doc)
    for issue in qa:
        print(f"  SCRIPT QA {'FAIL' if args.strict else 'WARN'}: {issue}")
    # Brand style gates (config/style_guide.json): host lock, attacker pool, clean outro, continuity.
    # Local import: style.py imports this module lazily, so a top-level import would be circular.
    from src.director.style import longform_style_report

    style_issues = longform_style_report(doc)
    for issue in style_issues:
        print(f"  STYLE QA {'FAIL' if args.strict else 'WARN'}: {issue}")
    if args.strict and (qa or style_issues):
        print(
            f"ERROR: {len(qa)} script QA + {len(style_issues)} brand style issue(s); refusing to render.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
