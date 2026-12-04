# TrapBlock Build Progress (`iizzii/news247`)

> **Execution Model:** 100% remote GitHub Actions (`ubuntu-latest`). Zero local builds, installs, scripts, or asset downloads.

| Phase | Scope | Status | Verification Run |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Repo restructure, `legacy_news247/` archive, configs, Pydantic v2 Director schema, vendored OFL fonts, procedural CC0 SFX/BGM generator, `0_ci_verify.yml` | **Completed** | [Run `47309400309`](https://github.com/iizzii/news247/actions/runs/47309400309) (`success`, 29s, 26/26 pytest passed) |
| **Phase 2** | Modular Blocky 3D Stage (`Three.js` + `Playwright` SwiftShader + `FFmpeg`), 12 mini-sets gallery, 5.4s smoke render & Telegram preview sender | **Completed** | [Run `47313258402`](https://github.com/iizzii/news247/actions/runs/47313258402) (`success`, 1m 13s, 31/31 pytest passed, `11.74 fps` SwiftShader, Telegram `msg 480` & `481`) |
| **Phase 3** | Audio engine (`pronunciation.py`, `kokoro-onnx`, `faster-whisper` kinetic captions, `-14 LUFS` mixer) & QA gate | Not Started | — |
| **Phase 4** | Verified primary feed ingestion, Gemini Director (`3.5-flash-lite` + `3.8-flash`), Telegram preview workflow (`1_scan_and_draft.yml`) | Not Started | — |
| **Phase 5** | YouTube Shorts & Instagram Reels publishing (`2_render_and_publish.yml`), bi-weekly `16:9` compilation (`3_compile_longform.yml`), `SETUP_SECRETS.md` | Not Started | — |

## Phase 1 Summary (Completed 2026-12-04)
- **Target repo:** `https://github.com/iizzii/news247` (`main`).
- **Commits:** `b371047` (archive to `legacy_news247/` + configs/schema/SFX/CI), `144f5e3` (CI-vendored 7 pinned-SHA OFL font/license files + canonical `director_schema.json` via [run `47309151955`](https://github.com/iizzii/news247/actions/runs/47309151955)), `233e355` (quarter-sine `synth_phone_buzz` envelope fix), `c739da2` (`PROGRESS.md`).
- **Green CI ([run `47309400309`](https://github.com/iizzii/news247/actions/runs/47309400309)):** 26/26 pytest passed in 0.98s, 9 SFX + 4 loopable BGM CC0 WAVs verified, 7 OFL font/license SHA256 hashes verified.

## Phase 2 Summary (Completed 2026-12-04)
- **Commits:**
  - `762d867` — Built modular Three.js r170 + Playwright 1.49.1 SwiftShader + FFmpeg 3D stage (`renderer/three_stage/{index.html,stage.css,materials.js,screen_ui.js,characters.js,props.js,sets.js,camera.js,hud.js,stage.js,render_video.mjs,render_set_gallery.mjs}`), `renderer/package.json`, `fixtures/smoke_3shot.json`, `scripts/verify_phase2_render.py`, `src/publish/telegram_bot.py`, `tests/test_phase2_stage.py`, and expanded `.github/workflows/0_ci_verify.yml`.
  - `5996a38` — Split aliased import in `tests/test_phase2_stage.py` (`ruff I001` caught on [run `47312288802`](https://github.com/iizzii/news247/actions/runs/47312288802)).
  - `78c9146` — Installed `ffmpeg` (`8.0.1-3ubuntu2`) via `apt-get` on `ubuntu-latest` (caught `ENOENT` on [run `47312406901`](https://github.com/iizzii/news247/actions/runs/47312406901)).
  - `14c4215` — Invoked verifier via `python -m scripts.verify_phase2_render` (caught on [run `47312635770`](https://github.com/iizzii/news247/actions/runs/47312635770)).
  - `171e29e` — Converted piped MJPEG/PNG frames to TV-range BT.709 `yuv420p` (avoiding deprecated `yuvj420p` caught on [run `47312951162`](https://github.com/iizzii/news247/actions/runs/47312951162)).
- **Green CI Verification ([run `47313258402`](https://github.com/iizzii/news247/actions/runs/47313258402), 1m 13s on `ubuntu-latest`):**
  - `ruff check`, `compileall`, JSON/schema checks, `npm run check` (all 10 ES modules), `pytest`: **31 passed in 0.83s**.
  - **5.40s 3-shot smoke MP4** (`360×640 @ 15fps`, 81 frames, BT.709 `yuv420p` H.264 + 48 kHz stereo AAC with procedural CC0 SFX preview mix): rendered in **6.90s (`11.74 fps`)**, `979,355 bytes`, `min_std=56.1`, `max_diff=89.9`, `loaded_fonts=4`, zero browser/WebGL/CSP errors.
  - **All 12 modular 3D mini-sets gallery** (`4×3` grid PNG, `1,232,484 bytes`) + **`1280×720` (`16:9`) landscape check frame**: rendered in **4.07s**, `min pairwise diff=36.6` (every set visually distinct and non-blank).
  - **Artifact uploaded:** `phase2-smoke-render` (3-day retention).
  - **Caches populated:** pip, `sfx-bank-v1`, `renderer-node-v1`, `playwright-chromium-v1`.
  - **Telegram previews delivered:** `smoke_3shot.mp4` (`message_id=480`) and `trapblock_12sets_gallery.png` (`message_id=481`).
- **Configured secrets verified:** `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`. (`GEMINI_API_KEY`, YouTube, and Instagram/R2 secrets will be needed starting in Phases 4–5.)
