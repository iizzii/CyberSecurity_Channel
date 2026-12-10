"""Prepare a pre-rendered Workflow 2 artifact for direct social publishing.

Enables publishing the exact 1080p master MP4 from an earlier ``artifact_only``
render (without re-rendering) across YouTube Shorts, Instagram Reels, and
Facebook Page Reels.

If the artifact (or ``drafts/`` / ``published/``) contains the full Director
storyboard JSON, that file is used verbatim. Otherwise (for older artifacts that
only uploaded the MP4 + ``tts_manifest.json`` + QA/mix reports), this helper
builds strictly policy-validated publish metadata from ``tts_manifest.json`` and
any caller-supplied overrides, then validates it against all three uploaders
before exiting.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import sys
from pathlib import Path
from typing import Any

from src.director.schema import EPISODE_ID_PATTERN, find_banned_terms
from src.publish.facebook_upload import build_facebook_caption
from src.publish.instagram_upload import build_instagram_caption
from src.publish.youtube_upload import build_youtube_metadata

DEFAULT_DISCLAIMER = (
    "Dramatized real-world consumer security story for awareness only — "
    "not financial, legal, investment, or medical advice."
)
DEFAULT_TAGS: tuple[str, ...] = (
    "cybersecurity",
    "scam alert",
    "online safety",
    "social engineering",
    "trapblock",
)
URL_RE = re.compile(r"https?://\S+|www\.\S+", re.IGNORECASE)
WHITESPACE_RE = re.compile(r"\s+")


def _find_first(root: Path, patterns: tuple[str, ...]) -> Path | None:
    for pattern in patterns:
        matches = sorted(p for p in root.rglob(pattern) if p.is_file())
        if matches:
            return matches[0]
    return None


def _derive_episode_id(
    mp4_path: Path,
    manifest: dict[str, Any] | None,
    override: dict[str, Any],
) -> str:
    candidates = [
        str(override.get("episode_id") or "").strip(),
        str((manifest or {}).get("episode_id") or "").strip(),
        re.sub(r"_(1080p_master|360p_preview)$", "", mp4_path.stem),
    ]
    for cand in candidates:
        if cand and EPISODE_ID_PATTERN.match(cand):
            return cand
    raise ValueError(
        f"Could not resolve a valid episode_id from artifact MP4 {mp4_path.name!r} "
        f"(candidates={candidates!r})."
    )


def _clean_narration_summary(manifest: dict[str, Any] | None) -> str:
    """Join spoken lines from ``tts_manifest.json`` into clean complete sentences."""
    if not manifest:
        return ""
    lines = [
        str(shot.get("raw_text") or "").strip()
        for shot in manifest.get("shots") or []
        if str(shot.get("raw_text") or "").strip()
    ]
    if not lines:
        return ""
    # TrapBlock Shorts often end mid-sentence on the final shot to loop back into Shot 1.
    while lines and lines[-1][-1] not in ".!?":
        trimmed = re.sub(r"[^.!?]+$", "", lines[-1]).strip()
        if trimmed:
            lines[-1] = trimmed
            break
        lines.pop()
    text = WHITESPACE_RE.sub(" ", " ".join(lines)).strip()
    text = URL_RE.sub("", text)
    text = re.sub(r"#shorts\b", "", text, flags=re.IGNORECASE)
    return WHITESPACE_RE.sub(" ", text).strip()


def _load_framing_disclaimer(brand_path: Path) -> str:
    if brand_path.is_file():
        brand = json.loads(brand_path.read_text(encoding="utf-8"))
        val = str((brand.get("compliance") or {}).get("framing_disclaimer") or "").strip()
        if val:
            return val
    return DEFAULT_DISCLAIMER


def build_artifact_metadata(
    *,
    episode_id: str,
    manifest: dict[str, Any] | None,
    override: dict[str, Any],
    brand_path: Path = Path("config/brand.json"),
) -> dict[str, Any]:
    """Build and strictly validate publish metadata for a pre-rendered Short artifact."""
    title = str(override.get("title") or "").strip()
    if not title:
        raise ValueError(
            "Storyboard JSON was not found in the artifact or repo; provide at least "
            "'title' in --override-json so social metadata can be built accurately."
        )

    source_name = str(override.get("source_name") or "BleepingComputer").strip()
    source_url = str(override.get("source_url") or "").strip() or None
    disclaimer = _load_framing_disclaimer(brand_path)

    raw_desc = str(override.get("description") or "").strip()
    if not raw_desc:
        narration = _clean_narration_summary(manifest)
        parts = [p for p in (narration, disclaimer, f"Sources: {source_name}") if p]
        description = "\n\n".join(parts)
    else:
        description = raw_desc
        if "Sources:" not in description:
            description = f"{description}\n\nSources: {source_name}"

    hits = find_banned_terms(description, check_shorts_tag=True)
    if hits:
        raise ValueError(f"Reconstructed description contains banned terms: {hits}")

    raw_tags = override.get("tags")
    if isinstance(raw_tags, list) and raw_tags:
        tags = [str(t).strip() for t in raw_tags if str(t).strip()]
    else:
        tags = list(DEFAULT_TAGS)

    raw_entities = override.get("entity_tags")
    entity_tags = (
        [str(e).strip() for e in raw_entities if str(e).strip()]
        if isinstance(raw_entities, list)
        else []
    )

    pinned_comment = str(override.get("pinned_comment") or "").strip()

    episode: dict[str, Any] = {
        "episode_id": episode_id,
        "title": title,
        "description": description,
        "pinned_comment": pinned_comment,
        "tags": tags,
        "entity_tags": entity_tags,
        "source_name": source_name,
        "source_url": source_url,
    }

    # Validate against all three platform uploaders before any network call.
    build_youtube_metadata(episode, privacy_status="public")
    build_instagram_caption(episode)
    build_facebook_caption(episode)
    return episode


def prepare_artifact_publish(
    *,
    artifact_dir: Path,
    out_dir: Path = Path("out"),
    drafts_dir: Path = Path("drafts"),
    published_dir: Path = Path("published"),
    brand_path: Path = Path("config/brand.json"),
    override: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Unpack downloaded Workflow 2 artifact files into standard ``out/`` paths."""
    if not artifact_dir.is_dir():
        raise FileNotFoundError(f"Artifact directory does not exist: {artifact_dir}")
    override_dict = dict(override or {})

    mp4_src = _find_first(artifact_dir, ("*_1080p_master.mp4", "*_360p_preview.mp4", "*.mp4"))
    if mp4_src is None:
        raise FileNotFoundError(f"No rendered MP4 found inside {artifact_dir}")

    manifest_src = _find_first(artifact_dir, ("tts_manifest.json",))
    manifest = (
        json.loads(manifest_src.read_text(encoding="utf-8"))
        if manifest_src is not None
        else None
    )

    episode_id = _derive_episode_id(mp4_src, manifest, override_dict)
    is_preview = "360p_preview" in mp4_src.name
    width, height, tag = (360, 640, "360p_preview") if is_preview else (1080, 1920, "1080p_master")

    out_dir.mkdir(parents=True, exist_ok=True)
    work_dir = out_dir / f"work_{episode_id}"
    audio_dir = work_dir / "audio"
    audio_dir.mkdir(parents=True, exist_ok=True)

    mp4_dst = out_dir / f"{episode_id}_{tag}.mp4"
    shutil.copy2(mp4_src, mp4_dst)

    qa_dst = work_dir / f"qa_report_{width}x{height}.json"
    qa_src = _find_first(artifact_dir, (f"qa_report_{width}x{height}.json", "qa_report_*.json"))
    if qa_src is not None:
        shutil.copy2(qa_src, qa_dst)

    mix_src = _find_first(artifact_dir, ("mix_report.json",))
    if mix_src is not None:
        shutil.copy2(mix_src, audio_dir / "mix_report.json")
    if manifest_src is not None:
        shutil.copy2(manifest_src, audio_dir / "tts_manifest.json")

    # Resolve full storyboard JSON if bundled or present in repo; else build validated metadata.
    from_drafts = False
    is_full_storyboard = False
    bundled_sb = _find_first(artifact_dir, (f"{episode_id}.json",))
    draft_sb = drafts_dir / f"{episode_id}.json"
    pub_sb = published_dir / f"{episode_id}.json"

    json_path: Path
    if bundled_sb is not None:
        raw_sb = json.loads(bundled_sb.read_text(encoding="utf-8"))
        if isinstance(raw_sb, dict) and raw_sb.get("shots") and raw_sb.get("title"):
            json_path = out_dir / f"artifact_storyboard_{episode_id}.json"
            shutil.copy2(bundled_sb, json_path)
            is_full_storyboard = True

    if not is_full_storyboard and draft_sb.is_file():
        json_path = draft_sb
        from_drafts = True
        is_full_storyboard = True
    elif not is_full_storyboard and pub_sb.is_file():
        json_path = pub_sb
        is_full_storyboard = True
    elif not is_full_storyboard:
        metadata = build_artifact_metadata(
            episode_id=episode_id,
            manifest=manifest,
            override=override_dict,
            brand_path=brand_path,
        )
        json_path = out_dir / f"artifact_metadata_{episode_id}.json"
        json_path.write_text(json.dumps(metadata, indent=2) + "\n", encoding="utf-8")

    return {
        "episode_id": episode_id,
        "json_path": json_path.as_posix(),
        "from_drafts": from_drafts,
        "is_full_storyboard": is_full_storyboard,
        "width": width,
        "height": height,
        "tag": tag,
        "mp4_path": mp4_dst.as_posix(),
        "qa_path": qa_dst.as_posix(),
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Prepare pre-rendered Workflow 2 artifact for publishing.")
    parser.add_argument("--artifact-dir", type=Path, required=True)
    parser.add_argument("--out-dir", type=Path, default=Path("out"))
    parser.add_argument("--drafts-dir", type=Path, default=Path("drafts"))
    parser.add_argument("--published-dir", type=Path, default=Path("published"))
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    parser.add_argument("--override-json", type=str, default="")
    parser.add_argument("--github-output", action="store_true")
    args = parser.parse_args(argv)

    raw_override = args.override_json.strip()
    override: dict[str, Any] = json.loads(raw_override) if raw_override else {}
    if not isinstance(override, dict):
        raise ValueError("--override-json must decode to a JSON object.")

    result = prepare_artifact_publish(
        artifact_dir=args.artifact_dir,
        out_dir=args.out_dir,
        drafts_dir=args.drafts_dir,
        published_dir=args.published_dir,
        brand_path=args.brand,
        override=override,
    )
    if args.github_output and os.environ.get("GITHUB_OUTPUT"):
        with Path(os.environ["GITHUB_OUTPUT"]).open("a", encoding="utf-8") as fh:
            for key, val in result.items():
                if isinstance(val, bool):
                    fh.write(f"{key}={'true' if val else 'false'}\n")
                else:
                    fh.write(f"{key}={val}\n")

    print(
        f"OK: Prepared pre-rendered artifact {result['mp4_path']} "
        f"(episode_id={result['episode_id']}, metadata={result['json_path']}, "
        f"full_storyboard={result['is_full_storyboard']})."
    )
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except Exception as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        raise SystemExit(1) from None
