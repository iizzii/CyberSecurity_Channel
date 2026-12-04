# Agent Operating Rules (`TrapBlock` / `iizzii/news247`)

CURRENT_HOST_MODE = OFFICE_MAC

## UNBREAKABLE RULE #0: ZERO LOCAL EXECUTION
- **STRICTLY FORBIDDEN LOCALLY:** Do **NOT** create or use `.venv`, run `python`, `python3`, `pip`, `uv`, `node`, `npm`, `npx`, `pytest`, `ruff`, `playwright`, `ffmpeg`, or download any media/fonts/models locally on this machine.
- **ALLOWED LOCALLY:** Reading and editing repository files directly, running `git` (`status`, `mv`, `add`, `commit`, `push`, `pull`, `fetch`, `log`), and running GitHub CLI `gh` (`workflow run`, `run list`, `run watch`, `run view --log`, `run view --log-failed`, `api`, `secret list`).
- **ALL EXECUTION HAPPENS REMOTELY ON GITHUB ACTIONS (`ubuntu-latest`):** Every dependency install, lint check, unit test, font vendoring, SFX generation, 3D smoke render, draft preview render, master render, and publish step runs strictly on `ubuntu-latest`.

## Engineering Rules
- Legacy code and disabled legacy workflows are archived verbatim under `legacy_news247/`. Do not modify legacy files or re-enable legacy cron triggers.
- The LLM must **never** generate Three.js code — only strict Pydantic v2 validated Director JSON matching `src/director/director_schema.json`.
- Never place raw URLs, RSS tracking query params (`?at_medium=RSS`, `traffic_source=rss`), `#Shorts`, or legacy names (`News246`, `News247`, `246NewsRoom`, `247NewsRoom`) in captions, titles, or YouTube descriptions.
- Update `PROGRESS.md` at the end of every phase after confirming green GitHub Actions verification.
- Never hardcode secrets or print tokens in logs.
