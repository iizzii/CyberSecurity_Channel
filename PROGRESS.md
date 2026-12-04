# TrapBlock Build Progress (`iizzii/news247`)

> **Execution Model:** 100% remote GitHub Actions (`ubuntu-latest`). Zero local builds, installs, scripts, or asset downloads.

| Phase | Scope | Status | Verification Run |
| :--- | :--- | :--- | :--- |
| **Phase 1** | Repo restructure, `legacy_news247/` archive, configs, Pydantic v2 Director schema, vendored OFL fonts, procedural CC0 SFX/BGM generator, `0_ci_verify.yml` | **Completed** | [Run `47309400309`](https://github.com/iizzii/news247/actions/runs/47309400309) (`success`, 29s, 26/26 pytest passed) |
| **Phase 2** | Modular Blocky 3D Stage (`Three.js` + `Playwright` SwiftShader + `FFmpeg`), 12 mini-sets gallery, 5.4s smoke render & Telegram preview sender | **Completed** | [Run `47313258402`](https://github.com/iizzii/news247/actions/runs/47313258402) (`success`, 1m 13s, 31/31 pytest passed, `11.74 fps` SwiftShader, Telegram `msg 480` & `481`) |
| **Phase 3** | Audio engine (`pronunciation.py`, `kokoro-onnx`, `faster-whisper` kinetic captions, `-14 LUFS` mixer), 6-check QA gate & full 48.7s `360p` + `1080p` sample episode | **Completed** | 360p: [Run `47325240889`](https://github.com/iizzii/news247/actions/runs/47325240889) (`success`, 2m 08s, 37/37 pytest, `15.3 fps`, 6/6 QA PASS, Telegram `msg 482`) · 1080p: [Run `47325604381`](https://github.com/iizzii/news247/actions/runs/47325604381) (`success`, 9m 42s, `3.44 fps`, 6/6 QA PASS, Telegram `msg 483`) |
| **Phase 4** | Verified primary feed ingestion, Gemini Director (`3.5-flash-lite` + `3.8-flash`), Telegram preview workflow (`1_scan_and_draft.yml`) | Not Started | — |
| **Phase 5** | YouTube Shorts & Instagram Reels publishing (`2_render_and_publish.yml`), bi-weekly `16:9` compilation (`3_compile_longform.yml`), `SETUP_SECRETS.md` | Not Started | — |

## Phase 1 Summary (Completed 2026-12-04)
- **Target repo:** `https://github.com/iizzii/news247` (`main`).
- **Commits:** `b371047`, `144f5e3` ([run `47309151955`](https://github.com/iizzii/news247/actions/runs/47309151955)), `233e355`, `c739da2`.
- **Green CI ([run `47309400309`](https://github.com/iizzii/news247/actions/runs/47309400309)):** 26/26 pytest passed, 9 SFX + 4 loopable BGM CC0 WAVs verified, 7 OFL font/license SHA256 hashes verified.

## Phase 2 Summary (Completed 2026-12-04)
- **Commits:** `762d867`, `5996a38`, `78c9146`, `14c4215`, `171e29e`, `d2cc8d1`.
- **Green CI ([run `47313258402`](https://github.com/iizzii/news247/actions/runs/47313258402), 1m 13s):** 31/31 pytest passed, 5.40s smoke MP4 (`11.74 fps`, `min_std=56.1`, `loaded_fonts=4`), all 12 modular 3D mini-sets (`min pairwise diff=36.6`), `16:9` landscape frame. Telegram: `msg 480` (MP4) & `msg 481` (4×3 grid PNG).

## Phase 3 Summary (Completed 2026-12-04)
- **Commits:**
  - `f68472c` — Implemented `src/audio/pronunciation.py`, `src/audio/tts_kokoro.py` (locked single-voice `kokoro-onnx` int8 shot-by-shot synthesis + silence trimming/internal gap compression + `timed_episode.json`), `src/audio/captions.py` (`faster-whisper` `base.en` int8 alignment + clean script reconciliation + non-overlapping 1–3 word kinetic ASS captions in `9:16` safe zone), `src/audio/mixer.py` (multi-mood ducked BGM `-20/-14 dB`, `record_scratch` 0.6s music mute, sample-accurate SFX, two-pass FFmpeg EBU R128 `-14 LUFS` `loudnorm`), `src/qa/validator.py` (all 6 pre-export QA gate checks + Telegram alert on failure), `scripts/render_episode.py`, `fixtures/sample_delivery_scam.json` (18 shots, 122 words, 9 distinct sets, 5-beat blueprint with seamless loop), `tests/test_phase3_audio_and_qa.py`, disabled 4× software MSAA at `1080p+` in `stage.js`, added periodic progress logging in `render_video.mjs`, and expanded `.github/workflows/0_ci_verify.yml` with Kokoro & HuggingFace caches.
  - `e748a04` — Added `requests==2.32.3` and pinned `huggingface-hub>=0.23.0,<1.0.0` for `faster-whisper==1.1.0` compatibility (caught on [run `47324876074`](https://github.com/iizzii/news247/actions/runs/47324876074)).
- **Green CI Verification:**
  - **`360×640 @ 15fps` Preview ([run `47325240889`](https://github.com/iizzii/news247/actions/runs/47325240889), 2m 08s):** `37 passed in 0.82s`; Kokoro `am_michael @ 1.10x` (`48.74s`, `max_internal_silence=0.230s`); `faster-whisper` `base.en` aligned `127` words → `54` kinetic chunks / `122` ASS events (`min_chunk_gap=0.030s`); broadcast mix `18 SFX` + `1 record_scratch` 0.6s mute (`-14.16 LUFS` WAV → **`-14.19 LUFS` / `-1.31 dBTP`** in final MP4); 732 frames rendered in **47.86s (`15.3 fps` — faster than real time!)**; `6.56 MB`; **6/6 QA Gate PASS**; Telegram **`message_id=482`**.
  - **`1080×1920 @ 30fps` Full HD Master ([run `47325604381`](https://github.com/iizzii/news247/actions/runs/47325604381), 9m 42s):** Reused audio & Whisper alignment cleanly; 1,463 native 1080p frames rendered in **425.40s (`3.44 fps` steady, zero memory drift)**; **`26.38 MB`** (`27,662,629 bytes`); `min_std=47.5`, `avg_diff=27.7`, `max_frozen=0.00s`, **`-14.19 LUFS` / `-1.31 dBTP`**; **6/6 QA Gate PASS**; artifact `phase3-sample-episode` uploaded (3-day retention); Telegram **`message_id=483`**.
- **All Caches Warm:** `pip`, `sfx-bank-v1`, `renderer-node-v1`, `playwright-chromium-v1`, `kokoro-onnx-v1.0-int8` (115 MiB), `faster-whisper-base-en-v1`.
