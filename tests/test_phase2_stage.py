"""Phase 2 static contract tests for the blocky 3D stage, fixtures, security hygiene, and Telegram client."""

from __future__ import annotations

import json
import re
from pathlib import Path

from src.director.schema import (
    ActorAnim,
    ActorRole,
    CameraMove,
    FaceExpression,
    PropId,
    ScreenUIType,
    SetId,
    SmokeStoryboard,
    validate_episode_file,
)
from src.publish.telegram_bot import _redact, _truncate
from src.publish.telegram_bot import main as telegram_main

REPO_ROOT = Path(__file__).resolve().parent.parent
STAGE_DIR = REPO_ROOT / "renderer/three_stage"


def test_smoke_3shot_fixture_validates() -> None:
    fixture = REPO_ROOT / "fixtures/smoke_3shot.json"
    sb = validate_episode_file(fixture, smoke=True)
    assert isinstance(sb, SmokeStoryboard)
    assert len(sb.shots) == 3
    total = sum(s.duration_sec for s in sb.shots)
    assert 4.8 <= total <= 6.0


def test_renderer_package_json_pins_dependencies() -> None:
    pkg = json.loads((REPO_ROOT / "renderer/package.json").read_text(encoding="utf-8"))
    assert pkg["type"] == "module"
    deps = pkg["dependencies"]
    for name in ("three", "playwright"):
        ver = deps[name]
        assert re.match(r"^\d+\.\d+\.\d+$", ver), f"{name} version should be exact-pinned, got {ver}"


def test_three_stage_covers_all_schema_enums() -> None:
    sets_js = (STAGE_DIR / "sets.js").read_text(encoding="utf-8")
    for s in SetId:
        assert s.value in sets_js, f"SetId '{s.value}' missing from sets.js"

    chars_js = (STAGE_DIR / "characters.js").read_text(encoding="utf-8")
    for role in ActorRole:
        assert role.value in chars_js, f"ActorRole '{role.value}' missing from characters.js"
    for face in FaceExpression:
        assert face.value in chars_js, f"FaceExpression '{face.value}' missing from characters.js"
    for anim in ActorAnim:
        assert anim.value in chars_js, f"ActorAnim '{anim.value}' missing from characters.js"

    screen_js = (STAGE_DIR / "screen_ui.js").read_text(encoding="utf-8")
    for ui_type in ScreenUIType:
        assert ui_type.value in screen_js, f"ScreenUIType '{ui_type.value}' missing from screen_ui.js"

    props_js = (STAGE_DIR / "props.js").read_text(encoding="utf-8")
    for prop in PropId:
        assert prop.value in props_js, f"PropId '{prop.value}' missing from props.js"

    cam_js = (STAGE_DIR / "camera.js").read_text(encoding="utf-8")
    for move in CameraMove:
        assert move.value in cam_js, f"CameraMove '{move.value}' missing from camera.js"


def test_stage_frontend_security_hygiene() -> None:
    html = (STAGE_DIR / "index.html").read_text(encoding="utf-8")
    assert "http://" not in html and "https://" not in html, "Stage HTML must not load external CDNs."
    assert not re.search(r"<script(?![^>]*\bsrc=)", html), "Inline scripts forbidden under strict CSP."

    unsafe_dom = ("innerHTML", "outerHTML", "document.write", "insertAdjacentHTML", "eval(")
    for js_file in STAGE_DIR.glob("*.js"):
        src = js_file.read_text(encoding="utf-8")
        for sink in unsafe_dom:
            assert sink not in src, f"Unsafe sink '{sink}' found in {js_file.name}"

    render_mjs = (STAGE_DIR / "render_video.mjs").read_text(encoding="utf-8")
    assert '"127.0.0.1"' in render_mjs
    assert '"0.0.0.0"' not in render_mjs
    assert "shell: false" in render_mjs
    assert "--use-angle=swiftshader" in render_mjs
    assert "window.renderFrame" in (STAGE_DIR / "stage.js").read_text(encoding="utf-8")


def test_telegram_helpers_redact_and_skip_unconfigured(monkeypatch) -> None:
    secret = "123456:ABC-DEF_secret_token"
    msg = f"POST https://api.telegram.org/bot{secret}/sendVideo failed"
    redacted = _redact(msg, secret)
    assert secret not in redacted
    assert "***REDACTED***" in redacted

    assert len(_truncate("x" * 2000, 1024)) == 1024

    monkeypatch.delenv("TELEGRAM_BOT_TOKEN", raising=False)
    monkeypatch.delenv("TELEGRAM_CHAT_ID", raising=False)
    rc = telegram_main(["--message", "hello", "--skip-if-unconfigured"])
    assert rc == 0
