"""Strict Pydantic v2 contract for native 16:9 (>8 min) TrapBlock YouTube documentaries.

Each :class:`LongformDocumentary` organizes a multi-chapter investigative deep-dive
(typically 6-8 chapters, 8:30-11:00 runtime) where every chapter converts cleanly
into a strictly valid :class:`EpisodeDirector` storyboard for parallel GitHub Actions
3D rendering, Kokoro TTS synthesis, Whisper 16:9 captioning, and master assembly.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator, model_validator

from src.director.schema import (
    EPISODE_ID_PATTERN,
    TITLE_COUNT_SPAM_PATTERN,
    EpisodeDirector,
    Shot,
    find_banned_terms,
)

DEFAULT_WORDS_PER_SEC_ESTIMATE = 2.65


class SourceReference(BaseModel):
    """Primary security advisory source reference (never published as raw URL in YouTube description)."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=2, max_length=80)
    url: HttpUrl


class LongformChapter(BaseModel):
    """Single self-contained narrative chapter inside a multi-chapter YouTube documentary."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    chapter_num: int = Field(..., ge=0, le=20)
    chapter_id: str = Field(..., description="Safe lowercase chapter slug.")
    chapter_title: str = Field(..., min_length=8, max_length=58)
    card_kicker: str = Field(..., min_length=2, max_length=32)
    card_subtitle: str = Field(..., min_length=4, max_length=96)
    hud_chapter_label: str = Field(..., min_length=4, max_length=44)
    show_title_card: bool = True
    source_name: str = Field(..., min_length=2, max_length=80)
    source_url: HttpUrl
    threat_level: int = Field(default=8, ge=1, le=10)
    verified_facts: list[str] = Field(..., min_length=3, max_length=3)
    hook_visual_match_check: str = Field(..., min_length=10, max_length=300)
    shots: list[Shot] = Field(..., min_length=16, max_length=28)

    @field_validator("chapter_id")
    @classmethod
    def _validate_chapter_id(cls, value: str) -> str:
        if not EPISODE_ID_PATTERN.match(value):
            raise ValueError(f"chapter_id must match {EPISODE_ID_PATTERN.pattern}: {value!r}")
        return value

    @field_validator("chapter_title", "card_kicker", "card_subtitle", "hud_chapter_label")
    @classmethod
    def _check_clean_text(cls, value: str) -> str:
        hits = find_banned_terms(value, check_shorts_tag=True)
        if hits:
            raise ValueError(f"Chapter text contains banned terms: {hits} ({value!r})")
        return value

    @field_validator("verified_facts")
    @classmethod
    def _validate_facts(cls, facts: list[str]) -> list[str]:
        for idx, fact in enumerate(facts, start=1):
            cleaned = fact.strip()
            if len(cleaned) < 10 or len(cleaned) > 280:
                raise ValueError(f"verified_facts[{idx}] must be 10-280 characters.")
        return [f.strip() for f in facts]

    @model_validator(mode="after")
    def _validate_shots_and_continuity(self) -> LongformChapter:
        expected_ids = list(range(1, len(self.shots) + 1))
        actual_ids = [s.shot_id for s in self.shots]
        if actual_ids != expected_ids:
            raise ValueError(
                f"Chapter '{self.chapter_id}' shot_id values must be 1..{len(self.shots)}, got {actual_ids}."
            )
        distinct_sets = {s.set_id for s in self.shots}
        if len(distinct_sets) < 4:
            raise ValueError(
                f"Chapter '{self.chapter_id}' must use at least 4 distinct set_id values, got {len(distinct_sets)}."
            )
        for prev, curr in zip(self.shots, self.shots[1:], strict=False):
            if prev.narration_text.lower() == curr.narration_text.lower():
                raise ValueError(
                    f"Chapter '{self.chapter_id}' has identical adjacent narration in shots {prev.shot_id} and {curr.shot_id}."
                )
        role_acc_seen: dict[str, set[str]] = {}
        for shot in self.shots:
            if shot.camera_move.value == "phone_close_up" and shot.screen_ui is None:
                raise ValueError(
                    f"Chapter '{self.chapter_id}' shot {shot.shot_id} uses phone_close_up without screen_ui."
                )
            for actor in shot.actors:
                role_acc_seen.setdefault(actor.role.value, set()).add(actor.accessory or "none")
        for role_name, accs in role_acc_seen.items():
            real_accs = {a for a in accs if a != "none"}
            if real_accs and "none" in accs:
                raise ValueError(
                    f"Chapter '{self.chapter_id}' role '{role_name}' drops accessory mid-chapter ({sorted(accs)})."
                )
        return self

    def word_count(self) -> int:
        return sum(len(s.narration_text.split()) for s in self.shots)

    def estimated_spoken_sec(self, words_per_sec: float = DEFAULT_WORDS_PER_SEC_ESTIMATE) -> float:
        return round(self.word_count() / max(words_per_sec, 1.0), 2)

    def to_episode_storyboard(self, doc: LongformDocumentary) -> dict[str, Any]:
        """Convert this chapter into a strictly valid ``EpisodeDirector`` JSON payload."""
        desc = (
            f"{self.card_subtitle} Part of TrapBlock documentary: {doc.title}.\n\n"
            f"Sources: {self.source_name}"
        )
        payload: dict[str, Any] = {
            "schema_version": "1.0.0",
            "episode_id": self.chapter_id,
            "source_url": str(self.source_url),
            "source_name": self.source_name,
            "published_date": doc.published_date,
            "verified_facts": list(self.verified_facts),
            "title": self.chapter_title,
            "description": desc[:990],
            "pinned_comment": doc.pinned_comment,
            "tags": list(doc.tags[:15]),
            "entity_tags": list(doc.entity_tags[:12]),
            "threat_level": self.threat_level,
            "hook_visual_match_check": self.hook_visual_match_check,
            "loop_bridge_note": None,
            "shots": [s.model_dump(mode="json") for s in self.shots],
        }
        EpisodeDirector.model_validate(payload)
        return payload


class LongformDocumentary(BaseModel):
    """Multi-chapter 16:9 (>8 minute) YouTube documentary storyboard contract."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    schema_version: str = Field(default="1.0.0", pattern=r"^\d+\.\d+\.\d+$")
    documentary_id: str = Field(..., description="Safe lowercase slug for file paths and history ledger.")
    published_date: str | None = Field(default=None, pattern=r"^\d{4}-\d{2}-\d{2}$")
    title: str = Field(..., min_length=12, max_length=95)
    description: str = Field(..., min_length=40, max_length=3800)
    pinned_comment: str | None = Field(default=None, max_length=280)
    tags: list[str] = Field(..., min_length=5, max_length=25)
    entity_tags: list[str] = Field(default_factory=list, max_length=15)
    threat_level: int = Field(default=9, ge=1, le=10)
    thumbnail_path: str | None = Field(default=None, max_length=200)
    speech_speed: float = Field(default=1.08, ge=1.04, le=1.18)
    chapter_card_sec: float = Field(default=3.5, ge=2.0, le=5.0)
    outro_sec: float = Field(default=5.0, ge=0.0, le=10.0)
    sources: list[SourceReference] = Field(..., min_length=2, max_length=15)
    chapters: list[LongformChapter] = Field(..., min_length=4, max_length=12)

    @field_validator("documentary_id")
    @classmethod
    def _validate_doc_id(cls, value: str) -> str:
        if not EPISODE_ID_PATTERN.match(value):
            raise ValueError(f"documentary_id must match {EPISODE_ID_PATTERN.pattern}: {value!r}")
        return value

    @field_validator("thumbnail_path")
    @classmethod
    def _validate_thumbnail_path(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned or cleaned.startswith(("/", "\\")) or ".." in Path(cleaned).parts:
            raise ValueError(f"Unsafe thumbnail_path: {value!r}")
        return cleaned

    @field_validator("title")
    @classmethod
    def _validate_title(cls, value: str) -> str:
        hits = find_banned_terms(value, check_shorts_tag=True)
        if hits:
            raise ValueError(f"title contains banned terms: {hits}")
        if TITLE_COUNT_SPAM_PATTERN.search(value):
            raise ValueError("title must not contain aggregator count spam like '(+4)'.")
        return value

    @field_validator("description")
    @classmethod
    def _validate_description(cls, value: str) -> str:
        hits = find_banned_terms(value, check_shorts_tag=True)
        if hits:
            raise ValueError(f"description contains banned terms: {hits}")
        if "Sources:" not in value:
            raise ValueError("description must include a plain-text 'Sources:' credit line.")
        return value

    @field_validator("tags")
    @classmethod
    def _validate_tags(cls, tags: list[str]) -> list[str]:
        cleaned: list[str] = []
        for tag in tags:
            item = tag.strip()
            if not item or len(item) > 40:
                raise ValueError("Each tag must be 1-40 non-whitespace characters.")
            hits = find_banned_terms(item, check_shorts_tag=True)
            if hits:
                raise ValueError(f"tag '{item}' contains banned terms: {hits}")
            cleaned.append(item)
        return cleaned

    @model_validator(mode="after")
    def _validate_chapters_unique(self) -> LongformDocumentary:
        ids = [c.chapter_id for c in self.chapters]
        if len(set(ids)) != len(ids):
            raise ValueError("Duplicate chapter_id detected in LongformDocumentary.")
        return self

    def total_word_count(self) -> int:
        return sum(c.word_count() for c in self.chapters)

    def total_shot_count(self) -> int:
        return sum(len(c.shots) for c in self.chapters)

    def estimated_total_duration_sec(self, words_per_sec: float = DEFAULT_WORDS_PER_SEC_ESTIMATE) -> float:
        spoken = sum(c.estimated_spoken_sec(words_per_sec=words_per_sec) for c in self.chapters)
        cards = sum(self.chapter_card_sec for c in self.chapters if c.show_title_card)
        return round(spoken + cards + self.outro_sec, 2)


def validate_longform_file(path: Path) -> LongformDocumentary:
    """Load and strictly validate a ``LongformDocumentary`` JSON file."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    doc = LongformDocumentary.model_validate(payload)
    # Also verify every chapter converts cleanly to an EpisodeDirector payload
    for ch in doc.chapters:
        ch.to_episode_storyboard(doc)
    return doc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Validate TrapBlock long-form documentary JSON.")
    parser.add_argument("--validate", type=Path, required=True, help="Path to documentary JSON.")
    args = parser.parse_args(argv)
    doc = validate_longform_file(args.validate)
    est = doc.estimated_total_duration_sec()
    print(
        f"OK: {args.validate} valid ({len(doc.chapters)} chapters, {doc.total_shot_count()} shots, "
        f"{doc.total_word_count()} words, est ~{est:.1f}s / {est / 60:.2f} min)"
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
