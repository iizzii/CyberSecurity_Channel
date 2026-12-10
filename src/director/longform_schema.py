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

    @field_validator("kicker", "title", "body", "highlight", "stamp", "source")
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
        return self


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
        if any(b < a for a, b in pairwise(trap_levels)):  # type: ignore[operator]
            raise ValueError(f"Trap threat levels must escalate (non-decreasing); got {trap_levels}.")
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
    args = parser.parse_args(argv)
    doc = validate_longform_file(args.validate)
    est = doc.estimated_total_duration_sec()
    print(
        f"OK: {args.validate} valid ({len(doc.chapters)} chapters, {doc.total_shot_count()} shots, "
        f"{doc.total_word_count()} words, est ~{est:.0f}s / {est / 60:.1f} min)"
    )
    for warn in stiff_phrase_report(doc):
        print(f"  STYLE WARN: {warn}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
