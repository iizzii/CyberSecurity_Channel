# TrapBlock Build Progress (`iizzii/news247`)

> **Execution Model:** 100% remote GitHub Actions (`ubuntu-latest`). Zero local builds, installs, scripts, or asset downloads.

| Phase | Scope | Status | Verification Run |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Repo restructure, `legacy_news247/` archive, configs, Pydantic v2 Director schema, vendored OFL fonts, procedural CC0 SFX/BGM generator, `0_ci_verify.yml` | **Completed** | [Run `47309400309`](https://github.com/iizzii/news247/actions/runs/47309400309) (`success`, 29s, 26/26 pytest passed) |
| **Phase 2** | Modular Blocky 3D Stage (`Three.js` + `Playwright` SwiftShader + `FFmpeg`) & 5s 3-shot CI smoke render | Not Started | — |
| **Phase 3** | Audio engine (`pronunciation.py`, `kokoro-onnx`, `faster-whisper` kinetic captions, `-14 LUFS` mixer) & QA gate | Not Started | — |
| **Phase 4** | Verified primary feed ingestion, Gemini Director (`3.5-flash-lite` + `3.8-flash`), Telegram preview workflow (`1_scan_and_draft.yml`) | Not Started | — |
| **Phase 5** | YouTube Shorts & Instagram Reels publishing (`2_render_and_publish.yml`), bi-weekly `16:9` compilation (`3_compile_longform.yml`), `SETUP_SECRETS.md` | Not Started | — |

## Phase 1 Summary (Completed 2026-12-04)
- **Target repo:** `https://github.com/iizzii/news247` (`main`).
- **Commits:**
  - `b371047` — Archived legacy News247 codebase & all 12 legacy workflows into `legacy_news247/` (permanently disabling legacy cron triggers); created new directory tree, `config/brand.json`, `config/pronunciation.json`, `src/director/schema.py`, `src/audio/generate_sfx_bank.py`, `scripts/vendor_fonts.py`, `tests/test_phase1_schema_and_sfx.py`, `data/` ledgers, and `.github/workflows/0_ci_verify.yml`.
  - `144f5e3` — Automated CI commit from [run `47309151955`](https://github.com/iizzii/news247/actions/runs/47309151955) vendoring 4 pinned-SHA OFL fonts (`Montserrat-ExtraBold.ttf`, `Montserrat-Bold.ttf`, `NotoEmoji-Variable.ttf`, `NotoSansSymbols2-Regular.ttf`) + 3 `OFL.txt` licenses + `assets/fonts/MANIFEST.json`, and exporting canonical Pydantic v2 `src/director/director_schema.json`.
  - `233e355` — Fixed `synth_phone_buzz` attack/release ramp (`sin(pi)` -> `sin(0.5 * pi)`) caught by `_normalize_peak` on run `47309151955`.
- **Green CI Verification ([run `47309400309`](https://github.com/iizzii/news247/actions/runs/47309400309)):**
  - Directory tree & legacy workflow archival check: **PASS**
  - `python -m compileall -q src scripts tests` & `ruff check`: **PASS**
  - Draft 2020-12 JSON Schema & Pydantic v2 sync (`director_schema.json`): **PASS**
  - Vendored OFL fonts magic bytes & SHA256 verification (7 files): **PASS**
  - Procedural CC0-1.0 audio bank synthesis & verification (9 SFX + 4 loopable BGM WAVs @ 48 kHz stereo 16-bit): **PASS** (cached via `actions/cache`)
  - `python -m pytest -v tests/`: **26 passed in 0.98s**
  - Runner toolchain check: Node `v24.22.3`, FFmpeg preinstalled on `ubuntu-latest`.
- **Artifact uploaded:** `phase1-manifests` (`assets/fonts/MANIFEST.json`, `assets/audio/MANIFEST.json`, `src/director/director_schema.json`, 3-day retention).
- **Heads-up for Phase 4–5:** `gh secret list` currently reports zero repository secrets on `iizzii/news247`; `GEMINI_API_KEY`, Telegram, YouTube, and Instagram/R2 secrets will be required once we reach Phases 4 and 5 (Phase 2 & 3 require zero secrets).
