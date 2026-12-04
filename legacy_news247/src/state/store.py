"""Stage 5+: Persistent JSON state store per channel (dedupe + circuit breaker)."""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any


class ChannelState:
    def __init__(self, channel_id: str, state_dir: Path = Path("state")) -> None:
        self.channel_id = channel_id
        self.path = state_dir / f"{channel_id}.json"
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.data: dict[str, Any] = self._load()

    def _load(self) -> dict[str, Any]:
        if self.path.exists():
            return json.loads(self.path.read_text(encoding="utf-8"))
        return {
            "channel_id": self.channel_id,
            "published_ids": [],
            "consecutive_failures": 0,
            "paused": False,
            "stories": [],
        }

    def save(self) -> None:
        self.path.write_text(json.dumps(self.data, indent=2, ensure_ascii=False), encoding="utf-8")

    @property
    def seen_ids(self) -> set[str]:
        return set(self.data.get("published_ids", []))

    def record_success(self, story_id: str, video_id: str, headline: str) -> None:
        if story_id not in self.data["published_ids"]:
            self.data["published_ids"].append(story_id)
        self.data["consecutive_failures"] = 0
        self.data["stories"].append({
            "story_id": story_id,
            "video_id": video_id,
            "headline": headline,
            "published_at": datetime.now(timezone.utc).isoformat(),
        })
        self.save()

    def record_failure(self) -> bool:
        """Increment failure count; return True if circuit breaker tripped (>=3)."""
        self.data["consecutive_failures"] = int(self.data.get("consecutive_failures", 0)) + 1
        if self.data["consecutive_failures"] >= 3:
            self.data["paused"] = True
        self.save()
        return bool(self.data["paused"])
