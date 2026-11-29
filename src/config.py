"""Channel configuration loader and Pydantic v2 validator."""

from __future__ import annotations

from pathlib import Path
from typing import Literal

import yaml
from pydantic import BaseModel, Field


class RSSFeedConfig(BaseModel):
    name: str
    url: str


class ChannelSecretsConfig(BaseModel):
    client_id: str
    client_secret: str
    refresh_token: str


class ChannelConfig(BaseModel):
    id: str = Field(..., pattern=r"^[a-z0-9_]+$")
    name: str
    language: Literal["en", "hi"]
    focus: str
    anchor_name: str
    voice: str
    voice_fallback: str
    accent_color: str = Field(..., pattern=r"^#[0-9A-Fa-f]{6}$")
    category_id: int
    shorts_per_day: int = Field(default=3, ge=1, le=10)
    posting_times_ist: list[str] = Field(..., min_length=1)
    hashtags: list[str] = Field(default_factory=list)
    secrets: ChannelSecretsConfig
    rss_feeds: list[RSSFeedConfig] = Field(..., min_length=1)


def load_channel_config(path: Path) -> ChannelConfig:
    """Load and validate a single channel YAML file."""
    data = yaml.safe_load(path.read_text(encoding="utf-8"))
    return ChannelConfig.model_validate(data)


def load_all_channels(channels_dir: Path = Path("config/channels")) -> dict[str, ChannelConfig]:
    """Load and validate all channel YAML files in `channels_dir`."""
    configs: dict[str, ChannelConfig] = {}
    for p in sorted(channels_dir.glob("*.yaml")):
        cfg = load_channel_config(p)
        configs[cfg.id] = cfg
    return configs
