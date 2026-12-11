"""Automated Pre-Export QA Gate for TrapBlock videos (Section 6).

Blocks publishing (exits non-zero) and optionally sends a failure alert to
Telegram if ANY of the 6 mandatory quality/compliance checks fails:
  1. Director JSON schema validity, >= 16 shots, >= 4 distinct set_ids.
  2. Shorts runtime within [35.0s, 58.0s].
  3. Zero overlapping caption timestamps (>= 0.02s gap) & zero banned strings.
  4. Pixel variance check: zero black/flat frames > 0.5s, zero unintended frozen
     frames > 2.5s (and intentional freeze_frame shots <= 1.5s static hold).
  5. Stereo audio stream (48 kHz, 2ch), integrated loudness in [-16, -12] LUFS,
     and zero internal silence gaps > 0.35s inside speech.
  6. 9:16 safe-zone bounding check (top >= 220, bottom >= 384, left >= 60, right >= 160).
  7. Brand style gates (config/style_guide.json): locked HOST_WHITE_INVESTIGATOR, black & red
     ATTACKER_POOL, 2D phone UI safe-zone / legibility, complete-sentence outro and the
     karaoke caption band (y = 74%..80% on 9:16).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
import wave
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np

from src.audio.mixer import measure_loudness
from src.audio.tts_kokoro import measure_max_internal_silence_sec
from src.director.schema import EpisodeDirector, find_banned_terms, validate_episode_file
from src.director.style import load_style_guide, style_qa_report
from src.publish.telegram_bot import send_message

ASS_DIALOGUE_RE = re.compile(
    r"^Dialogue:\s*\d+,\s*(\d+:\d{2}:\d{2}\.\d{2}),\s*(\d+:\d{2}:\d{2}\.\d{2}),[^,]*,[^,]*,\d+,\d+,\d+,[^,]*,(.*)$"
)
ASS_POS_RE = re.compile(r"\\pos\((\d+),(\d+)\)")
ASS_TAG_RE = re.compile(r"\{[^}]*\}")
PLAYRES_X_RE = re.compile(r"^PlayResX:\s*(\d+)", re.MULTILINE)
PLAYRES_Y_RE = re.compile(r"^PlayResY:\s*(\d+)", re.MULTILINE)
OTP_DIGITS_RE = re.compile(r"\b\d{4,8}\b")
OFFICIAL_SITE_RE = re.compile(
    r"\b(official website|official site|official domain|official url|verified link|verified site|legitimate site)\b",
    re.IGNORECASE,
)
FAKE_SITE_RE = re.compile(
    r"\b(fake|spoof|spoofed|clone|cloned|lookalike|phish|phishing|scam|malicious|fraud)\b",
    re.IGNORECASE,
)


@dataclass
class CheckResult:
    name: str
    passed: bool
    detail: str
    metrics: dict[str, Any]


def _parse_ass_time(ts: str) -> float:
    h_str, m_str, rest = ts.split(":")
    s_str, cs_str = rest.split(".")
    return int(h_str) * 3600 + int(m_str) * 60 + int(s_str) + int(cs_str) / 100.0


def _ffprobe(media_path: Path) -> dict[str, Any]:
    proc = subprocess.run(
        [
            "ffprobe",
            "-v",
            "error",
            "-show_format",
            "-show_streams",
            "-of",
            "json",
            str(media_path),
        ],
        capture_output=True,
        text=True,
        check=True,
    )
    return json.loads(proc.stdout)


def _sample_video_frames(mp4_path: Path, sample_fps: float = 2.0, w: int = 180, h: int = 320) -> np.ndarray:
    proc = subprocess.run(
        [
            "ffmpeg",
            "-v",
            "error",
            "-i",
            str(mp4_path),
            "-vf",
            f"fps={sample_fps},scale={w}:{h}:flags=fast_bilinear",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgb24",
            "pipe:1",
        ],
        capture_output=True,
        check=True,
    )
    fb = w * h * 3
    count = len(proc.stdout) // fb
    if count <= 0:
        raise RuntimeError(f"FFmpeg decoded 0 frames from {mp4_path}.")
    trimmed = proc.stdout[: count * fb]
    return np.frombuffer(trimmed, dtype=np.uint8).reshape((count, h, w, 3))


def check_director_schema(episode_path: Path, *, smoke: bool = False) -> tuple[CheckResult, Any]:
    try:
        model = validate_episode_file(episode_path, smoke=smoke)
    except Exception as exc:
        return CheckResult("1_director_schema", False, f"Schema validation failed: {exc}", {}), None

    shot_count = len(model.shots)
    distinct_sets = sorted({s.set_id.value for s in model.shots})
    issues: list[str] = []
    if not smoke and isinstance(model, EpisodeDirector):
        if shot_count < 16 or len(distinct_sets) < 4:
            issues.append(
                f"Insufficient variety: {shot_count} shots, {len(distinct_sets)} distinct sets"
            )
        # Semantic ScreenUI, camera blocking & accessory continuity guardrails
        role_acc_seen: dict[str, set[str]] = {}
        for shot in model.shots:
            if shot.camera_move.value == "phone_close_up" and shot.screen_ui is None:
                issues.append(
                    f"Shot {shot.shot_id} uses camera_move='phone_close_up' with screen_ui=null."
                )
            for actor in shot.actors:
                acc_val = actor.accessory or "none"
                role_acc_seen.setdefault(actor.role.value, set()).add(acc_val)
            ui = shot.screen_ui
            if ui is not None:
                combined = " ".join(
                    part
                    for part in (ui.header, ui.body, ui.highlight_red_text or "", ui.badge_text or "", shot.hud_label or "")
                    if part
                )
                if ui.type.value == "otp_alert" and not OTP_DIGITS_RE.search(
                    f"{ui.highlight_red_text or ''} {ui.body}"
                ):
                    issues.append(
                        f"Shot {shot.shot_id} uses otp_alert without a 4-8 digit numeric code."
                    )
                if ui.type.value == "crypto_drain" and (ui.amount_start is None or ui.amount_start < 10.0):
                    issues.append(
                        f"Shot {shot.shot_id} uses crypto_drain without real amount_start >= 10."
                    )
                if (
                    ui.type.value == "phishing_url"
                    and OFFICIAL_SITE_RE.search(combined)
                    and not FAKE_SITE_RE.search(combined)
                ):
                    issues.append(
                        f"Shot {shot.shot_id} labels an official/verified site with phishing_url instead of safe_verified_site."
                    )
        for role_name, accs in role_acc_seen.items():
            real_accs = {a for a in accs if a != "none"}
            if real_accs and "none" in accs:
                issues.append(
                    f"Role '{role_name}' drops accessory mid-episode ({sorted(accs)})."
                )
    elif shot_count < 1 or len(distinct_sets) < 1:
        issues.append(f"Empty smoke storyboard: {shot_count} shots.")

    ok = len(issues) == 0
    detail = f"{shot_count} shots, {len(distinct_sets)} distinct sets ({', '.join(distinct_sets)})"
    return (
        CheckResult(
            "1_director_schema",
            ok,
            detail if ok else "; ".join(issues[:4]),
            {
                "shot_count": shot_count,
                "distinct_set_count": len(distinct_sets),
                "sets": distinct_sets,
                "issues": issues,
            },
        ),
        model,
    )


def check_runtime(
    probe: dict[str, Any],
    *,
    min_sec: float = 35.0,
    max_sec: float = 58.0,
) -> CheckResult:
    duration = float(probe["format"]["duration"])
    v_stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "video"), None)
    if not v_stream:
        return CheckResult("2_runtime_and_video_stream", False, "Missing video stream.", {})
    codec = str(v_stream.get("codec_name", ""))
    pix_fmt = str(v_stream.get("pix_fmt", ""))
    width = int(v_stream.get("width", 0))
    height = int(v_stream.get("height", 0))
    ok = (min_sec <= duration <= max_sec) and codec == "h264" and pix_fmt == "yuv420p"
    detail = f"duration={duration:.2f}s (allowed [{min_sec:.1f}s, {max_sec:.1f}s]), {codec}/{pix_fmt} {width}x{height}"
    return CheckResult(
        "2_runtime_and_video_stream",
        ok,
        detail,
        {"duration_sec": round(duration, 3), "codec": codec, "pix_fmt": pix_fmt, "width": width, "height": height},
    )


def check_captions_and_banned_strings(
    episode_data: dict[str, Any],
    captions_json_path: Path,
    ass_path: Path | None,
) -> CheckResult:
    issues: list[str] = []
    cap = json.loads(captions_json_path.read_text(encoding="utf-8"))
    chunks = cap.get("chunks", [])
    if not chunks:
        issues.append("captions.json has zero chunks.")

    min_gap_found = 999.0
    for i in range(len(chunks)):
        c = chunks[i]
        if float(c["end"]) <= float(c["start"]):
            issues.append(f"Chunk {c['index']} has non-positive duration ({c['start']}..{c['end']}).")
        hits = find_banned_terms(str(c["text"]), check_shorts_tag=False)
        if hits:
            issues.append(f"Chunk {c['index']} contains banned terms: {hits}")
        if i < len(chunks) - 1:
            gap = round(float(chunks[i + 1]["start"]) - float(c["end"]), 4)
            if gap < min_gap_found:
                min_gap_found = gap
            if gap < 0.019:
                issues.append(
                    f"Caption overlap/tight gap between chunk {c['index']} and {chunks[i + 1]['index']}: {gap:.4f}s (< 0.02s)"
                )

    # Also verify ASS Dialogue lines never overlap
    ass_dialogue_count = 0
    if ass_path and ass_path.is_file():
        prev_end = -1.0
        for line_no, line in enumerate(ass_path.read_text(encoding="utf-8").splitlines(), start=1):
            m = ASS_DIALOGUE_RE.match(line)
            if not m:
                continue
            ass_dialogue_count += 1
            start_s = _parse_ass_time(m.group(1))
            end_s = _parse_ass_time(m.group(2))
            plain = ASS_TAG_RE.sub("", m.group(3)).strip()
            if end_s <= start_s:
                issues.append(f"ASS line {line_no} non-positive duration: {start_s}..{end_s}")
            if prev_end >= 0 and start_s < prev_end - 1e-4:
                issues.append(f"ASS overlap at line {line_no}: {start_s:.2f}s < prev end {prev_end:.2f}s")
            prev_end = end_s
            hits = find_banned_terms(plain, check_shorts_tag=False)
            if hits:
                issues.append(f"ASS line {line_no} banned terms: {hits}")

    # Check episode title, description, hud_label, and screen_ui text for banned strings / meta jargon
    title_hits = find_banned_terms(str(episode_data.get("title", "")), check_shorts_tag=True)
    if title_hits:
        issues.append(f"Title banned terms: {title_hits}")
    desc_hits = find_banned_terms(str(episode_data.get("description", "")), check_shorts_tag=True)
    if desc_hits:
        issues.append(f"Description banned terms: {desc_hits}")
    if "Sources:" not in str(episode_data.get("description", "")):
        issues.append("Description missing plain-text 'Sources:' credit line.")

    for shot in episode_data.get("shots", []):
        if not isinstance(shot, dict):
            continue
        sid = shot.get("shot_id", "?")
        hud = shot.get("hud_label")
        if isinstance(hud, str) and hud.strip():
            hud_hits = find_banned_terms(hud, check_shorts_tag=True)
            if hud_hits:
                issues.append(f"Shot {sid} hud_label banned terms: {hud_hits}")
        ui = shot.get("screen_ui")
        if isinstance(ui, dict):
            for field_name in ("header", "body", "highlight_red_text", "badge_text"):
                val = ui.get(field_name)
                if isinstance(val, str) and val.strip():
                    ui_hits = find_banned_terms(val, check_shorts_tag=False)
                    if ui_hits:
                        issues.append(f"Shot {sid} screen_ui.{field_name} banned terms: {ui_hits}")

    ok = len(issues) == 0
    return CheckResult(
        "3_captions_and_banned_strings",
        ok,
        f"{len(chunks)} chunks, {ass_dialogue_count} ASS events, min_chunk_gap={min_gap_found:.3f}s"
        if ok
        else "; ".join(issues[:5]),
        {
            "chunk_count": len(chunks),
            "ass_dialogue_count": ass_dialogue_count,
            "min_chunk_gap_sec": round(min_gap_found, 4) if chunks else 0.0,
            "issues": issues,
        },
    )


def check_visual_motion_and_black_frames(
    mp4_path: Path,
    episode_data: dict[str, Any],
    *,
    sample_fps: float = 2.0,
) -> CheckResult:
    frames = _sample_video_frames(mp4_path, sample_fps=sample_fps)
    dt = 1.0 / sample_fps

    # Map freeze_frame shot time ranges so we apply the strict <= 1.5s hold check
    freeze_ranges: list[tuple[float, float]] = []
    cursor = 0.0
    for shot in episode_data.get("shots", []):
        dur = float(shot.get("actual_duration_sec") or shot.get("duration_sec") or 2.0)
        if shot.get("camera_move") == "freeze_frame":
            freeze_ranges.append((cursor, cursor + dur))
        cursor += dur

    def _in_freeze(t_sec: float) -> bool:
        return any(a <= t_sec <= b for a, b in freeze_ranges)

    max_black_run = 0.0
    cur_black_run = 0.0
    min_std = 999.0
    min_mean = 999.0

    for f in frames:
        arr = f.astype(np.float32)
        s = float(arr.std())
        m = float(arr.mean())
        min_std = min(min_std, s)
        min_mean = min(min_mean, m)
        if s < 12.0 or m < 8.0:
            cur_black_run += dt
            max_black_run = max(max_black_run, cur_black_run)
        else:
            cur_black_run = 0.0

    max_frozen_normal = 0.0
    max_frozen_intentional = 0.0
    cur_frozen = 0.0
    cur_is_freeze_shot = False
    diffs: list[float] = []

    for i in range(1, frames.shape[0]):
        diff = float(np.abs(frames[i].astype(np.float32) - frames[i - 1].astype(np.float32)).mean())
        diffs.append(diff)
        t_sec = i * dt
        if diff < 0.35:
            if cur_frozen == 0.0:
                cur_is_freeze_shot = _in_freeze(t_sec)
            cur_frozen += dt
            if cur_is_freeze_shot:
                max_frozen_intentional = max(max_frozen_intentional, cur_frozen)
            else:
                max_frozen_normal = max(max_frozen_normal, cur_frozen)
        else:
            cur_frozen = 0.0

    issues: list[str] = []
    if max_black_run > 0.5:
        issues.append(f"Black/flat frame run {max_black_run:.2f}s exceeds 0.5s limit.")
    if max_frozen_normal > 2.5:
        issues.append(f"Frozen frame run {max_frozen_normal:.2f}s exceeds 2.5s limit.")
    if max_frozen_intentional > 1.5:
        issues.append(f"Intentional freeze_frame hold {max_frozen_intentional:.2f}s exceeds 1.5s limit.")

    ok = len(issues) == 0
    avg_diff = float(np.mean(diffs)) if diffs else 0.0
    return CheckResult(
        "4_pixel_variance_and_motion",
        ok,
        (
            f"sampled={frames.shape[0]} frames, min_std={min_std:.1f}, min_mean={min_mean:.1f}, "
            f"avg_diff={avg_diff:.1f}, max_frozen={max_frozen_normal:.2f}s, "
            f"max_freeze_hold={max_frozen_intentional:.2f}s"
        )
        if ok
        else "; ".join(issues),
        {
            "sampled_frames": int(frames.shape[0]),
            "min_std": round(min_std, 2),
            "min_mean": round(min_mean, 2),
            "avg_frame_diff": round(avg_diff, 2),
            "max_black_run_sec": round(max_black_run, 2),
            "max_frozen_normal_sec": round(max_frozen_normal, 2),
            "max_frozen_intentional_sec": round(max_frozen_intentional, 2),
        },
    )


def check_audio_loudness_and_silence(
    mp4_path: Path,
    probe: dict[str, Any],
    *,
    narration_wav: Path | None = None,
    lufs_min: float = -16.0,
    lufs_max: float = -12.0,
    max_silence_sec: float = 0.35,
) -> CheckResult:
    a_stream = next((s for s in probe.get("streams", []) if s.get("codec_type") == "audio"), None)
    if not a_stream:
        return CheckResult("5_audio_loudness_and_silence", False, "Missing audio stream.", {})

    channels = int(a_stream.get("channels", 0))
    sr = int(a_stream.get("sample_rate", 0))
    loud = measure_loudness(mp4_path)
    lufs = loud["input_i"]
    tp = loud["input_tp"]

    issues: list[str] = []
    if channels != 2:
        issues.append(f"Expected stereo (2ch) audio, got {channels}ch.")
    if sr != 48_000:
        issues.append(f"Expected 48000 Hz audio, got {sr} Hz.")
    if not (lufs_min <= lufs <= lufs_max):
        issues.append(f"Loudness {lufs:.2f} LUFS outside [{lufs_min:.1f}, {lufs_max:.1f}] LUFS.")
    if tp > -0.5:
        issues.append(f"True peak {tp:.2f} dBTP exceeds -0.5 dBTP ceiling.")

    max_speech_gap = 0.0
    if narration_wav and narration_wav.is_file():
        with wave.open(str(narration_wav), "rb") as wf:
            nar_sr = wf.getframerate()
            nar_ch = wf.getnchannels()
            raw = wf.readframes(wf.getnframes())
        arr = np.frombuffer(raw, dtype="<i2").astype(np.float32) / 32768.0
        if nar_ch == 2:
            arr = arr.reshape((-1, 2)).mean(axis=1)
        max_speech_gap = measure_max_internal_silence_sec(arr, nar_sr, threshold_db=-44.0)
        if max_speech_gap > max_silence_sec:
            issues.append(
                f"Internal speech silence gap {max_speech_gap:.3f}s exceeds {max_silence_sec:.2f}s."
            )

    ok = len(issues) == 0
    return CheckResult(
        "5_audio_loudness_and_silence",
        ok,
        (
            f"stereo {sr}Hz, loudness={lufs:.2f} LUFS, TP={tp:.2f} dBTP, "
            f"max_speech_silence={max_speech_gap:.3f}s"
        )
        if ok
        else "; ".join(issues),
        {
            "channels": channels,
            "sample_rate": sr,
            "loudness_lufs": round(lufs, 2),
            "true_peak_dbtp": round(tp, 2),
            "max_speech_silence_sec": round(max_speech_gap, 4),
        },
    )


def check_safe_zones(
    brand: dict[str, Any],
    captions_json_path: Path,
    ass_path: Path | None,
) -> CheckResult:
    issues: list[str] = []
    cap = json.loads(captions_json_path.read_text(encoding="utf-8"))
    is_landscape = str(cap.get("aspect_mode") or "") == "16x9"
    if not is_landscape and ass_path and ass_path.is_file():
        ass_head = ass_path.read_text(encoding="utf-8")
        mx = PLAYRES_X_RE.search(ass_head)
        my = PLAYRES_Y_RE.search(ass_head)
        if mx and my and int(mx.group(1)) > int(my.group(1)):
            is_landscape = True

    if is_landscape:
        for c in cap.get("chunks", []):
            bbox = c.get("bbox_1080", {})
            if bbox.get("left", 0) < 80:
                issues.append(f"Chunk {c['index']} left={bbox.get('left')} < 80px (16:9)")
            if bbox.get("right", 1920) > 1840:
                issues.append(f"Chunk {c['index']} right={bbox.get('right')} > 1840px (16:9)")
            if bbox.get("top", 0) < 60:
                issues.append(f"Chunk {c['index']} top={bbox.get('top')} < 60px (16:9)")
            if bbox.get("bottom", 1080) > 1020:
                issues.append(f"Chunk {c['index']} bottom={bbox.get('bottom')} > 1020px (16:9)")

        if ass_path and ass_path.is_file():
            text = ass_path.read_text(encoding="utf-8")
            mx = PLAYRES_X_RE.search(text)
            my = PLAYRES_Y_RE.search(text)
            res_x = int(mx.group(1)) if mx else 1920
            res_y = int(my.group(1)) if my else 1080
            for m in ASS_POS_RE.finditer(text):
                x_1920 = int(m.group(1)) * (1920.0 / res_x)
                y_1080 = int(m.group(2)) * (1080.0 / res_y)
                if not (80 <= x_1920 <= 1840 and 60 <= y_1080 <= 1020):
                    issues.append(
                        f"ASS \\pos({m.group(1)},{m.group(2)}) maps outside 16:9 safe zone ({x_1920:.0f},{y_1080:.0f})."
                    )
                    break

        ok = len(issues) == 0
        return CheckResult(
            "6_safe_zone_bounds",
            ok,
            f"All {len(cap.get('chunks', []))} caption bounds inside 16:9 safe zone [L>=80, R<=1840, T>=60, B<=1020]"
            if ok
            else "; ".join(issues[:5]),
            {"aspect_mode": "16x9", "issues": issues[:10]},
        )

    safe = brand.get("video", {}).get("safe_zone_9x16", {})
    top_m = int(safe.get("top", 0))
    bottom_m = int(safe.get("bottom", 0))
    left_m = int(safe.get("left", 0))
    right_m = int(safe.get("right", 0))
    if top_m < 220 or bottom_m < 384 or left_m < 60 or right_m < 160:
        issues.append(
            f"brand.json safe_zone_9x16 below platform minimums: {safe}"
        )

    for c in cap.get("chunks", []):
        bbox = c.get("bbox_1080", {})
        if bbox.get("left", 0) < 60:
            issues.append(f"Chunk {c['index']} left={bbox.get('left')} < 60px")
        if bbox.get("right", 1080) > 1080 - 160:
            issues.append(f"Chunk {c['index']} right={bbox.get('right')} > 920px")
        if bbox.get("top", 0) < 220:
            issues.append(f"Chunk {c['index']} top={bbox.get('top')} < 220px")
        if bbox.get("bottom", 1920) > 1920 - 384:
            issues.append(f"Chunk {c['index']} bottom={bbox.get('bottom')} > 1536px")

    if ass_path and ass_path.is_file():
        text = ass_path.read_text(encoding="utf-8")
        mx = PLAYRES_X_RE.search(text)
        my = PLAYRES_Y_RE.search(text)
        res_x = int(mx.group(1)) if mx else 1080
        res_y = int(my.group(1)) if my else 1920
        for m in ASS_POS_RE.finditer(text):
            x_1080 = int(m.group(1)) * (1080.0 / res_x)
            y_1920 = int(m.group(2)) * (1920.0 / res_y)
            if not (60 <= x_1080 <= 920 and 220 <= y_1920 <= 1536):
                issues.append(
                    f"ASS \\pos({m.group(1)},{m.group(2)}) maps outside 9:16 safe zone ({x_1080:.0f},{y_1920:.0f})."
                )
                break

    ok = len(issues) == 0
    return CheckResult(
        "6_safe_zone_bounds",
        ok,
        f"All {len(cap.get('chunks', []))} caption bounds inside 9:16 safe zone [L>=60, R<=920, T>=220, B<=1536]"
        if ok
        else "; ".join(issues[:5]),
        {"safe_zone_9x16": safe, "issues": issues[:10]},
    )


def check_brand_style(
    episode_data: dict[str, Any],
    captions_json_path: Path | None,
    ass_path: Path | None = None,
) -> CheckResult:
    """Brand style gates: host lock, attacker palette, phone safe-zone / legibility, clean outro, caption band."""
    style = load_style_guide()
    cap: dict[str, Any] = {}
    if captions_json_path and captions_json_path.is_file():
        cap = json.loads(captions_json_path.read_text(encoding="utf-8"))
    is_landscape = str(cap.get("aspect_mode") or "") == "16x9"
    if not is_landscape and ass_path and ass_path.is_file():
        ass_head = ass_path.read_text(encoding="utf-8")
        mx = PLAYRES_X_RE.search(ass_head)
        my = PLAYRES_Y_RE.search(ass_head)
        is_landscape = bool(mx and my and int(mx.group(1)) > int(my.group(1)))
    issues = style_qa_report(episode_data, aspect="16x9" if is_landscape else "9x16", style=style)

    band = style["captions"]["portrait_y_range"]
    band_top = float(band[0]) * 1920.0
    band_bottom = float(band[1]) * 1920.0
    if not is_landscape:
        for c in cap.get("chunks", []):
            bbox = c.get("bbox_1080", {})
            if bbox.get("top", band_top) < band_top - 1 or bbox.get("bottom", band_bottom) > band_bottom + 1:
                issues.append(
                    f"Caption band: chunk {c.get('index')} y={bbox.get('top')}..{bbox.get('bottom')} leaves the "
                    f"{band_top:.0f}..{band_bottom:.0f}px (74%-80%) karaoke band."
                )
                break
    persona = episode_data.get("scammer_persona")
    ok = len(issues) == 0
    return CheckResult(
        "7_brand_style_gates",
        ok,
        f"host={style['host']['id']}, attacker={persona or 'n/a'}, phone UI + outro + caption band OK"
        if ok
        else "; ".join(issues[:5]),
        {"host": style["host"]["id"], "scammer_persona": persona, "issues": issues[:12]},
    )


def run_longform_qa_gate(
    *,
    video_path: Path,
    metadata: dict[str, Any],
    brand_path: Path = Path("config/brand.json"),
    report_out: Path | None = None,
    min_duration_sec: float = 485.0,
    max_duration_sec: float = 1200.0,
) -> dict[str, Any]:
    """Execute pre-publish QA checks for a 16:9 (>8 min) YouTube long-form master MP4."""
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    audio_cfg = brand.get("audio", {})
    results: list[CheckResult] = []

    # 1. Video stream & >8 minute runtime check
    if not video_path.is_file():
        results.append(CheckResult("1_longform_video_stream", False, f"Missing video: {video_path}", {}))
        probe: dict[str, Any] | None = None
    else:
        probe = _ffprobe(video_path)
        rt = check_runtime(probe, min_sec=min_duration_sec, max_sec=max_duration_sec)
        w = int(rt.metrics.get("width", 0))
        h = int(rt.metrics.get("height", 0))
        dim_ok = (w == 1920 and h == 1080)
        results.append(
            CheckResult(
                "1_longform_video_stream",
                rt.passed and dim_ok,
                rt.detail if dim_ok else f"{rt.detail}; expected 1920x1080",
                rt.metrics,
            )
        )

    # 2. YouTube long-form metadata, timestamp chapters & banned terms
    meta_issues: list[str] = []
    title = str(metadata.get("title") or "").strip()
    desc = str(metadata.get("description") or "").strip()
    chapters = list(metadata.get("chapters") or [])
    if not (10 <= len(title) <= 95):
        meta_issues.append(f"Title length {len(title)} outside 10..95 chars.")
    if find_banned_terms(title, check_shorts_tag=True):
        meta_issues.append(f"Title contains banned terms: {find_banned_terms(title, check_shorts_tag=True)}")
    if find_banned_terms(desc, check_shorts_tag=True):
        meta_issues.append(f"Description contains banned terms: {find_banned_terms(desc, check_shorts_tag=True)}")
    if "Sources:" not in desc:
        meta_issues.append("Description missing 'Sources:' line.")
    if "00:00" not in desc:
        meta_issues.append("Description missing '00:00' YouTube chapter anchor.")
    if len(chapters) < 4:
        meta_issues.append(f"Expected >= 4 chapters, got {len(chapters)}.")
    results.append(
        CheckResult(
            "2_longform_metadata_and_chapters",
            len(meta_issues) == 0,
            f"title={len(title)}ch, {len(chapters)} chapters, clean Sources:"
            if not meta_issues
            else "; ".join(meta_issues),
            {"title_len": len(title), "chapter_count": len(chapters), "issues": meta_issues},
        )
    )

    if probe is not None:
        # 3. Pixel variance & motion check sampled at 1.0 fps across full video
        frames = _sample_video_frames(video_path, sample_fps=1.0, w=320, h=180)
        dt = 1.0
        max_black = 0.0
        cur_black = 0.0
        max_frozen = 0.0
        cur_frozen = 0.0
        diffs: list[float] = []
        for idx, frame in enumerate(frames):
            arr = frame.astype(np.float32)
            if float(arr.std()) < 10.0 or float(arr.mean()) < 7.0:
                cur_black += dt
                max_black = max(max_black, cur_black)
            else:
                cur_black = 0.0
            if idx > 0:
                diff = float(np.abs(arr - frames[idx - 1].astype(np.float32)).mean())
                diffs.append(diff)
                if diff < 0.30:
                    cur_frozen += dt
                    max_frozen = max(max_frozen, cur_frozen)
                else:
                    cur_frozen = 0.0
        vis_issues: list[str] = []
        if max_black > 1.0:
            vis_issues.append(f"Black/flat run {max_black:.1f}s > 1.0s")
        if max_frozen > 3.0:
            vis_issues.append(f"Frozen frame run {max_frozen:.1f}s > 3.0s")
        results.append(
            CheckResult(
                "3_longform_visual_motion",
                len(vis_issues) == 0,
                f"sampled={frames.shape[0]} frames, avg_diff={float(np.mean(diffs)) if diffs else 0.0:.2f}, max_black={max_black:.1f}s, max_frozen={max_frozen:.1f}s"
                if not vis_issues
                else "; ".join(vis_issues),
                {
                    "sampled_frames": int(frames.shape[0]),
                    "avg_frame_diff": round(float(np.mean(diffs)) if diffs else 0.0, 2),
                    "max_black_sec": round(max_black, 2),
                    "max_frozen_sec": round(max_frozen, 2),
                },
            )
        )

        # 4. Broadcast loudness & stereo 48 kHz check
        results.append(
            check_audio_loudness_and_silence(
                video_path,
                probe,
                narration_wav=None,
                lufs_min=float(audio_cfg.get("lufs_min", -16.0)),
                lufs_max=float(audio_cfg.get("lufs_max", -12.0)),
            )
        )

    overall_passed = all(r.passed for r in results)
    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "documentary_id": metadata.get("documentary_id", "unknown"),
        "video": str(video_path),
        "video_bytes": video_path.stat().st_size if video_path.is_file() else 0,
        "passed": overall_passed,
        "checks_passed": sum(1 for r in results if r.passed),
        "checks_total": len(results),
        "checks": [asdict(r) for r in results],
    }
    if report_out:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for r in results:
        tag = "PASS" if r.passed else "FAIL"
        print(f"[{tag}] {r.name}: {r.detail}")
    return report


def run_qa_gate(
    *,
    video_path: Path,
    episode_path: Path,
    captions_json_path: Path,
    ass_path: Path | None = None,
    narration_wav: Path | None = None,
    brand_path: Path = Path("config/brand.json"),
    report_out: Path | None = None,
    min_duration_sec: float = 35.0,
    max_duration_sec: float = 58.0,
    smoke: bool = False,
    notify_telegram_on_fail: bool = False,
) -> dict[str, Any]:
    """Execute all automated pre-export QA checks (6 core + brand style gates) and return structured report."""
    brand = json.loads(brand_path.read_text(encoding="utf-8"))
    episode_raw = json.loads(episode_path.read_text(encoding="utf-8"))
    audio_cfg = brand.get("audio", {})

    results: list[CheckResult] = []
    c1, _ = check_director_schema(episode_path, smoke=smoke)
    results.append(c1)

    if not video_path.is_file():
        results.append(CheckResult("2_runtime_and_video_stream", False, f"Missing video: {video_path}", {}))
        probe: dict[str, Any] | None = None
    else:
        probe = _ffprobe(video_path)
        results.append(check_runtime(probe, min_sec=min_duration_sec, max_sec=max_duration_sec))

    results.append(check_captions_and_banned_strings(episode_raw, captions_json_path, ass_path))

    if probe is not None:
        results.append(check_visual_motion_and_black_frames(video_path, episode_raw))
        results.append(
            check_audio_loudness_and_silence(
                video_path,
                probe,
                narration_wav=narration_wav,
                lufs_min=float(audio_cfg.get("lufs_min", -16.0)),
                lufs_max=float(audio_cfg.get("lufs_max", -12.0)),
                max_silence_sec=float(audio_cfg.get("max_internal_silence_sec", 0.35)),
            )
        )

    results.append(check_safe_zones(brand, captions_json_path, ass_path))
    results.append(check_brand_style(episode_raw, captions_json_path, ass_path))

    overall_passed = all(r.passed for r in results)
    report: dict[str, Any] = {
        "schema_version": "1.0.0",
        "episode_id": episode_raw.get("episode_id", "unknown"),
        "video": str(video_path),
        "video_bytes": video_path.stat().st_size if video_path.is_file() else 0,
        "passed": overall_passed,
        "checks_passed": sum(1 for r in results if r.passed),
        "checks_total": len(results),
        "checks": [asdict(r) for r in results],
    }

    if report_out:
        report_out.parent.mkdir(parents=True, exist_ok=True)
        report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    for r in results:
        tag = "PASS" if r.passed else "FAIL"
        print(f"[{tag}] {r.name}: {r.detail}")

    if not overall_passed and notify_telegram_on_fail:
        token = os.environ.get("TELEGRAM_BOT_TOKEN", "").strip()
        chat_id = os.environ.get("TELEGRAM_CHAT_ID", "").strip()
        if token and chat_id:
            failed_lines = "\n".join(f"- {r.name}: {r.detail}" for r in results if not r.passed)
            send_message(
                f"TrapBlock QA Gate BLOCKED export for '{report['episode_id']}':\n{failed_lines}",
                token=token,
                chat_id=chat_id,
            )

    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run TrapBlock 6-check pre-export QA gate.")
    parser.add_argument("--video", type=Path, required=True)
    parser.add_argument("--episode", type=Path, required=True)
    parser.add_argument("--captions-json", type=Path, required=True)
    parser.add_argument("--ass", type=Path, default=None)
    parser.add_argument("--narration", type=Path, default=None)
    parser.add_argument("--brand", type=Path, default=Path("config/brand.json"))
    parser.add_argument("--report-out", type=Path, default=None)
    parser.add_argument("--min-duration", type=float, default=35.0)
    parser.add_argument("--max-duration", type=float, default=58.0)
    parser.add_argument("--smoke", action="store_true")
    parser.add_argument("--notify-telegram-on-fail", action="store_true")
    args = parser.parse_args(argv)

    report = run_qa_gate(
        video_path=args.video,
        episode_path=args.episode,
        captions_json_path=args.captions_json,
        ass_path=args.ass,
        narration_wav=args.narration,
        brand_path=args.brand,
        report_out=args.report_out,
        min_duration_sec=args.min_duration,
        max_duration_sec=args.max_duration,
        smoke=args.smoke,
        notify_telegram_on_fail=args.notify_telegram_on_fail,
    )
    if not report["passed"]:
        print("ERROR: QA Gate failed — export blocked.", file=sys.stderr)
        return 1
    print(f"OK: QA Gate PASSED ({report['checks_passed']}/{report['checks_total']} checks).")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
