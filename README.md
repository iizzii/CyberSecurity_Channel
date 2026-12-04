# TrapBlock

> **Real scams. Exposed in 45 seconds.**

Automated, **$0/month**, 100% GitHub Actions (`ubuntu-latest`) pipeline turning verified consumer scam, phishing, AI voice-cloning, and cyber-hack alerts into fast-cut, low-poly blocky 3D micro-movies (`9:16` Shorts/Reels) and bi-weekly `16:9` long-form compilations.

> [!NOTE]
> All former `News247` / `News246` source code and workflows have been archived verbatim under [`legacy_news247/`](legacy_news247/) with all legacy cron schedules disabled.

## Architecture Overview

- **Zero Local Execution:** All installs, linting, testing, asset synthesis, headless SwiftShader WebGL rendering, TTS, alignment, QA validation, and publishing execute exclusively on GitHub Actions `ubuntu-latest`.
- **Strict Director JSON Contract:** The LLM never writes rendering code. It outputs a Pydantic v2 validated storyboard ([`src/director/schema.py`](src/director/schema.py) / [`src/director/director_schema.json`](src/director/director_schema.json)) referencing pre-built modular 3D sets, characters, expressions, animations, props, camera moves, and procedural CC0 SFX.
- **Compliance First:** Every story is framed strictly as a dramatized real-world consumer warning — never personalized financial, legal, investment, or medical advice. Descriptions never include raw URLs or tracking parameters, only plain-text `Sources:` credits.

## Repository Layout

```text
config/                  # Channel identity (brand.json) & TTS pronunciation dictionary
src/
  ingest/                # Verified primary RSS/JSON feed fetcher & virality scorer (Phase 4)
  director/              # Pydantic v2 Director schema + exported JSON Schema + generator
  audio/                 # Procedural CC0 SFX/BGM generator, Kokoro TTS, captions, mixer
  qa/                    # Automated pre-export QA gate (Phase 3)
  publish/               # Telegram human gate, YouTube Shorts, Instagram Reels (Phases 4–5)
renderer/three_stage/    # Modular Three.js + Playwright + FFmpeg 3D stage (Phase 2)
assets/
  fonts/                 # Vendored open-source OFL display + emoji/symbols fallback fonts
  audio/                 # Deterministically synthesized CC0 SFX & loopable BGM beds
drafts/                  # Pending Director JSON episodes awaiting Telegram approval
published/               # Archive of published Director JSON episodes
data/                    # Deduplication & compilation history JSON state
fixtures/                # Deterministic test fixtures for CI smoke/full renders
scripts/                 # CI maintenance helpers (e.g., pinned-SHA OFL font vendoring)
tests/                   # Automated pytest suites executed on GitHub Actions
.github/workflows/       # Active GitHub Actions pipelines (0_ci_verify.yml, etc.)
legacy_news247/          # Archived legacy News247 codebase & disabled workflows
```

## Build Progress

See [`PROGRESS.md`](PROGRESS.md) for current phase status and GitHub Actions verification runs.
