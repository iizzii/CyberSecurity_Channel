# TrapBlock Build Progress (`iizzii/CyberSecurity_Channel`)

> **Execution Model:** 100% remote GitHub Actions (`ubuntu-latest`). Zero local builds, installs, scripts, or asset downloads.

| Phase | Scope | Status | Verification Run |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Repo restructure, `legacy_news247/` archive, configs, Pydantic v2 Director schema, vendored OFL fonts, procedural CC0 SFX/BGM generator, `0_ci_verify.yml` | **Completed** | [Run `47309400309`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47309400309) (`success`, 29s, 26/26 pytest passed) |
| **Phase 2** | Modular Blocky 3D Stage (`Three.js` + `Playwright` SwiftShader + `FFmpeg`), 12 mini-sets gallery, 5.4s smoke render & Telegram preview sender | **Completed** | [Run `47313258402`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47313258402) (`success`, 1m 13s, 31/31 pytest passed, `11.74 fps` SwiftShader, Telegram `msg 480` & `481`) |
| **Phase 3** | Audio engine (`pronunciation.py`, `kokoro-onnx`, `faster-whisper` kinetic captions, `-14 LUFS` mixer), 6-check QA gate & full 48.7s `360p` + `1080p` sample episode | **Completed** | 360p: [Run `47325240889`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47325240889) (`success`, 2m 08s, 37/37 pytest, `15.3 fps`, 6/6 QA PASS, Telegram `msg 482`) · 1080p: [Run `47325604381`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47325604381) (`success`, 9m 42s, `3.44 fps`, 6/6 QA PASS, Telegram `msg 483`) |
| **Phase 4** | Verified primary feed ingestion, Gemini Director (`3.5-flash-lite` + `3.8-flash`), Telegram approval gate & live `1_scan_and_draft.yml` | **Completed** | Live scan: [Run `47328062916`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47328062916) (`success`, 6m 30s, 6/6 QA PASS, Telegram `msg 484`) · CI: [Run `47329237737`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47329237737) (`success`, 3m 16s, 45/45 pytest passed) |
| **Phase 5** | YouTube Shorts & Instagram Reels publishing (`2_render_and_publish.yml`), bi-weekly `16:9` compilation (`3_compile_longform.yml`), `SETUP_SECRETS.md` | Not Started | — |

## Phase 1 Summary (Completed 2026-12-04)
- **Commits:** `b371047`, `144f5e3` ([run `47309151955`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47309151955)), `233e355`, `c739da2`.
- **Green CI ([run `47309400309`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47309400309)):** 26/26 pytest passed, 9 SFX + 4 loopable BGM CC0 WAVs verified, 7 OFL font/license SHA256 hashes verified.

## Phase 2 Summary (Completed 2026-12-04)
- **Commits:** `762d867`, `5996a38`, `78c9146`, `14c4215`, `171e29e`, `d2cc8d1`.
- **Green CI ([run `47313258402`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47313258402), 1m 13s):** 31/31 pytest passed, 5.40s smoke MP4 (`11.74 fps`, `min_std=56.1`, `loaded_fonts=4`), all 12 modular 3D mini-sets (`min pairwise diff=36.6`), `16:9` landscape frame. Telegram: `msg 480` (MP4) & `msg 481` (4×3 grid PNG).

## Phase 3 Summary (Completed 2026-12-04)
- **Commits:** `f68472c`, `e748a04`, `a007795`.
- **Green CI:** `360×640 @ 15fps` ([run `47325240889`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47325240889), `15.3 fps`, `6.56 MB`, `-14.19 LUFS`, 6/6 QA PASS, Telegram `msg 482`) and `1080×1920 @ 30fps` master ([run `47325604381`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47325604381), `3.44 fps`, `26.38 MB`, `-14.19 LUFS`, 6/6 QA PASS, Telegram `msg 483`).

## Phase 4 Summary (Completed 2026-12-04)
- **Repository renamed:** Local remote and metadata updated from `iizzii/news247` → `iizzii/CyberSecurity_Channel`.
- **Commits:**
  - `9fb19af` — Added `src/ingest/feeds.py` (8 verified primary feeds with tracking-param stripping, dedup across `published_history.json` / `drafts/` / `published/`, `trafilatura` extraction, `gemini-3.5-flash-lite` virality scorer rejecting enterprise-only CVEs), `src/director/generate_director.py` (viral 5-beat Director JSON generator using `gemini-3.8-flash` with failover + up to 3× Pydantic/editorial self-correction retries + anti-repetition set tracking + Kokoro spoken-word calibration), extended `src/publish/telegram_bot.py` with `format_draft_approval_caption` & `--draft-json`, created `.github/workflows/1_scan_and_draft.yml` (`cron: "0 */8 * * *"` + `workflow_dispatch`), added `tests/test_phase4_ingest_and_director.py`, and scoped `0_ci_verify.yml` Telegram notify to manual dispatch.
  - `9e9a5d8` — Automated live draft commit from [run `47328062916`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47328062916): `drafts/2026_12_03_fake_meta_ads_manager_apps_in_app_store_st.json`.
  - `796c86f` — Fixed `ruff UP038` (`int | float`), added per-run degraded `503/504` Gemini model demotion (45s timeout), and added automatic currency-string coercion & note length capping in `_normalize_candidate_payload`.
- **Live End-to-End Verification ([run `47328062916`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47328062916), 6m 30s):**
  - **Feeds:** 43 fresh items fetched across `fbi_ic3_psa` (3), `cisa_advisories` (6), `cisa_kev` (6), `bleepingcomputer` (12), `krebsonsecurity` (8), `ncsc_uk` (8). (`ftc_*` returned HTTP 403 Akamai WAF on Azure runner IP and was skipped cleanly with warning.)
  - **Selected #1 Story (`95/100` via `gemini-3.5-flash-lite`):** *Fake Meta Ads Manager apps in App Store stole Facebook accounts* (BleepingComputer, `3,821` extracted chars).
  - **Draft JSON:** `drafts/2026_12_03_fake_meta_ads_manager_apps_in_app_store_st.json` — `"Fake App Store Ads Are Stealing Facebook Accounts!"` (17 shots, 6 sets, 119 raw / 119 spoken words; `gemini-3.8-flash` hit transient 504/503 → failed over to `gemini-3.5-flash`, self-corrected on attempt 2/3).
  - **Preview Render & QA Gate:** `49.61s`, `745 frames` (`360×640 @ 15fps`, `8.97 fps`), `5.63 MB`, `57` kinetic chunks / `119` ASS events (`min_chunk_gap=0.030s`), `14 SFX` + `1 record_scratch` 0.6s mute, **`-14.35 LUFS` / `-1.32 dBTP`**, `max_speech_silence=0.220s`, **6/6 QA Gate PASS**.
  - **Telegram Approval Preview:** Delivered LIVE (`message_id=484`).
- **CI Verification ([run `47329237737`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/47329237737), 3m 16s):** `ruff check`, `compileall`, JSON/schema `$id` sync, fonts, SFX bank, JS syntax, **`45 passed in 1.69s`**, and 360p sample episode **6/6 QA Gate PASS**.

## Phase 7 Summary — Long-Form Fix, Viral Pacing & Shorts Variety (2026-12-10)
- **Root cause of missing long-form posts:** every `6_draft_longform_documentary.yml` run since 2026-12-06 crashed with `ImportError: fetch_all_feeds` (function is `fetch_verified_feeds`), and Cloudflare-dispatched runs never set `auto_render`/`publish_youtube`, so nothing reached Workflow 5. Fixed + new `mode=auto` autopilot (alternate-day + in-flight guards, auto render, public publish).
- **Generator hardening:** 300s Gemini deadline (fixes 504s), JSON repair/retries, unknown-key stripping, graphic auto-repair, hard vs soft editorial issues, runtime guard (est >= 8m50s).
- **Viral pacing:** kokoro 1.1x brisk narrator, 26–34 shots per trap (visual every 2–4s), tiny pauses, 3s cards, cold open, spot-the-red-flag beat, cliffhangers, mid-video re-hook; auto 1280x720 thumbnail (`scripts/make_longform_thumbnail.py`).
- **Shorts variety:** victim/scammer/authority personas, renderer casting (`renderer/three_stage/cast.js`: skin, hair, outfits, build, extras), per-episode lighting grades, 4 new sets (`gamer_bedroom`, `checkout_counter`, `parking_lot_qr`, `cyber_ops_center`), rotating narrative formats, overused-set history, giant_phone_ui cap.
- **Verification:** CI [run `48505736133`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/48505736133) (`success`, 81/81 pytest, sample render QA PASS) · Draft [run `48506694556`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/48506694556) (1682 words, 164 shots, 7 chapters) · Render [run `48511247414`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/48511247414) (**12:18 runtime**, 4/4 long-form QA PASS, -14.23 LUFS, 0s frozen/black, thumbnail generated).

## Phase 9 Summary — Unified Visual Style & Character Pipeline (2026-12-11)
- **Single source of truth:** `config/style_guide.json` bound to `assets/style_guides/reference_a_host_white_investigator.jpg` and `reference_b_attacker_pool.jpg`; mirrored in `renderer/three_stage/cast.js` and enforced by `src/director/style.py`.
- **Locked narrator `HOST_WHITE_INVESTIGATOR`:** white suit and trousers, white shirt, crimson tie with tie bar, crimson pocket square, clear-lens glasses, presenter faces (`alert`, `explaining`, `warning`, `confident`) and a `presenting` pose; new charcoal / cyan / crimson cyber studio (`host_studio`).
- **`ATTACKER_POOL`:** `phishing_ninja`, `sim_box_operator`, `otp_interceptor`, `syndicate_boss` in matte black + crimson, auto-selected from the threat category; legacy scammer personas map onto the pool; attackers and host ignore Director colour / accessory overrides.
- **Reusable 2D phone UI (`phone_ui`):** `sms_thread`, `imessage_thread`, `phishing_webpage`, `bank_otp_alert`, `defense_action` in `pip` and `takeover` modes for 9:16 and 16:9, with the red arrow + bracket red-flag callout; legacy `screen_ui` message screens are upgraded automatically.
- **HUD and captions:** `TRAPBLOCK | SHORT` badge, crimson status pill (cyan for defense), karaoke captions with `#FFD60A` active word, white inactive words, 4 px outline, locked to y = 74%–80%.
- **Pre-render QA gates:** host lock, attacker palette, phone safe-zone and legibility, complete-sentence outro + 0.4 s audio tail, long-form continuity; QA gate is now 7 checks (`7_brand_style_gates`).
- **Verification:** CI on `main` [run `48747522892`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/48747522892) (`success`, 123 pytest, sample episode and style Short 7/7 QA) · 1080×1920 style Short from `main` [run `48747545626`](https://github.com/iizzii/CyberSecurity_Channel/actions/runs/48747545626) (14.17 s, 7/7 QA, −14.30 LUFS, Telegram `685`–`686`).
- **Not yet verified:** a full-length 16:9 documentary render in the new style (only the 30 s polish clip and the graphics smoke render have run).
