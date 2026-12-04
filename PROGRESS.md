# TrapBlock Build Progress (`iizzii/news247`)

> **Execution Model:** 100% remote GitHub Actions (`ubuntu-latest`). Zero local builds, installs, scripts, or asset downloads.

| Phase | Scope | Status | Verification Run |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Repo restructure, `legacy_news247/` archive, configs, Pydantic v2 Director schema, vendored OFL fonts, procedural CC0 SFX/BGM generator, `0_ci_verify.yml` | In Progress (awaiting CI run) | _pending_ |
| **Phase 2** | Modular Blocky 3D Stage (`Three.js` + `Playwright` SwiftShader + `FFmpeg`) & 5s 3-shot CI smoke render | Not Started | — |
| **Phase 3** | Audio engine (`pronunciation.py`, `kokoro-onnx`, `faster-whisper` kinetic captions, `-14 LUFS` mixer) & QA gate | Not Started | — |
| **Phase 4** | Verified primary feed ingestion, Gemini Director (`3.5-flash-lite` + `3.8-flash`), Telegram preview workflow (`1_scan_and_draft.yml`) | Not Started | — |
| **Phase 5** | YouTube Shorts & Instagram Reels publishing (`2_render_and_publish.yml`), bi-weekly `16:9` compilation (`3_compile_longform.yml`), `SETUP_SECRETS.md` | Not Started | — |

## Phase 1 Notes
- Target repository: `https://github.com/iizzii/news247` (all legacy code & 12 legacy workflows archived under `legacy_news247/` with cron triggers permanently disabled).
- Default brand identity: **`TrapBlock`** — *"Real scams. Exposed in 45 seconds."* (`@TrapBlockHQ`).
- Banned strings guard against both legacy names (`News246` / `246NewsRoom` and `News247` / `247NewsRoom`), raw URLs, RSS tracking params, `#Shorts`, and placeholder tokens.
- Open-source OFL fonts (`Montserrat-ExtraBold.ttf`, `Montserrat-Bold.ttf`, `NotoEmoji-Variable.ttf`, `NotoSansSymbols2-Regular.ttf` + `OFL.txt` licenses) and canonical `src/director/director_schema.json` are vendored/exported directly inside GitHub Actions from pinned upstream commits so zero assets are downloaded locally.
