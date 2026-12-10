# TrapBlock — GitHub Actions Secrets & Publishing Setup

All TrapBlock pipelines execute **100% remotely on GitHub Actions (`ubuntu-latest`)** at $0/month infrastructure cost. Add repository secrets under:
**GitHub Repo → Settings → Secrets and variables → Actions → New repository secret**.

## Required Secrets (Already Configured)

| Secret | Used By | Purpose |
|---|---|---|
| `GEMINI_API_KEY` | `1_scan_and_draft.yml` | Scores primary feeds (`gemini-3.5-flash-lite`) and generates strict Director JSON (`gemini-3.8-flash` with automatic `gemini-3.5-flash` failover). |
| `TELEGRAM_BOT_TOKEN` | `0_ci_verify.yml`, `1_scan_and_draft.yml`, `2_render_and_publish.yml`, `3_compile_longform.yml` | Sends 360p draft previews, 1080p master MP4s, QA failure alerts, and copy-paste upload metadata. |
| `TELEGRAM_CHAT_ID` | Same as above | Destination Telegram chat or private channel ID. |

## Optional Auto-Publish Secrets (Add When Ready for 1-Click Upload)

Until these are configured, run **`2_render_and_publish.yml`** with **`publish_target: artifact_only`** — you will receive the finished **1080×1920 @ 30fps** MP4 directly in Telegram and as a 30-day GitHub Actions artifact for manual upload.

### 1. YouTube Shorts & Long-Form (`src/publish/youtube_upload.py`)

| Secret | Description |
|---|---|
| `YOUTUBE_CLIENT_ID` | Google Cloud OAuth 2.0 Desktop/Web Client ID (with **YouTube Data API v3** enabled). |
| `YOUTUBE_CLIENT_SECRET` | Matching OAuth 2.0 Client Secret. |
| `YOUTUBE_REFRESH_TOKEN` | Long-lived OAuth 2.0 refresh token authorized for your TrapBlock YouTube channel. |

**Required OAuth Scopes:**
- `https://www.googleapis.com/auth/youtube.upload` (required to upload Shorts and compilations)
- `https://www.googleapis.com/auth/youtube.force-ssl` (optional — enables automatic posting of `pinned_comment` as a top-level comment; if omitted, upload still succeeds and prints a warning)

> **Tip:** Set your Google Cloud OAuth consent screen publishing status to **In production** (you do not need verification for your own account's unlisted/private testing, though unverified testing apps expire refresh tokens every 7 days).

### 2. Instagram Reels (`src/publish/instagram_upload.py`)

| Secret | Description |
|---|---|
| `INSTAGRAM_BUSINESS_ACCOUNT_ID` | Numeric Instagram Professional/Business account ID linked to a Facebook Page (e.g., `17841400000000001`). |
| `INSTAGRAM_ACCESS_TOKEN` | Long-lived Meta User/System-User Graph API access token (60-day or never-expiring Business Manager System User token). |

**Required Meta Permissions:**
- `instagram_basic`
- `instagram_content_publish`
- `pages_show_list`

> **Zero-cost public MP4 hosting:** Because Instagram's Graph API requires a public HTTPS `video_url`, `instagram_upload.py` automatically creates an ephemeral pre-release on this repo (`tmp-ig-<episode_id>-<timestamp>`) using GitHub's built-in `GITHUB_TOKEN`, polls until Instagram reports `FINISHED`, publishes the Reel, and **always deletes both the release and git tag in a `finally:` block**. *(Note: temporary GitHub Release staging requires a **public** repository; for a private repository, pass a pre-hosted HTTPS URL such as Cloudflare R2 via `--video-url`.)*

### 3. Facebook Page Reels (`src/publish/facebook_upload.py`)

Publishes **strictly to your standalone Facebook Page** (never your personal profile) via Meta's 3-phase direct binary `rupload.facebook.com` API (no temporary GitHub Release needed).

| Secret | Description |
|---|---|
| `FACEBOOK_PAGE_ID` | Numeric standalone Facebook Page ID (e.g., `1424969477373796` for `Trap Block HQ`). Once set, daily scheduled runs automatically publish to YouTube + Instagram + Facebook (`all`). |
| `FACEBOOK_ACCESS_TOKEN` *(optional)* | Never-expiring Meta System User token with **`pages_manage_posts`** enabled. If omitted, automatically reuses `INSTAGRAM_ACCESS_TOKEN`. |

**Additional Meta Permission Required:**
- `pages_manage_posts` (alongside `pages_show_list` and `pages_read_engagement`)

---

## Daily Operating Loop (4 Workflows)

1. **`0_ci_verify.yml`** *(automatic on push/PR)* — Runs `compileall`, `ruff`, JSON/schema sync, OFL font SHA256 check, SFX/BGM bank check, `pytest`, JS syntax check, and a full 360p smoke render + 6-check QA gate.
2. **`1_scan_and_draft.yml`** *(every 8 hours UTC or manual `workflow_dispatch`)* — Pulls verified primary feeds (FBI IC3, CISA, BleepingComputer, Krebs, NCSC UK, FTC), deduplicates against `data/published_history.json` & `drafts/`, scores with Gemini, generates strict Director JSON, renders a fast `360×640 @ 15fps` preview, commits `drafts/<episode_id>.json`, and sends it to Telegram for approval.
3. **`2_render_and_publish.yml`** *(manual 1-step human approval gate)* — Enter `episode_id`, pick `render_mode` (`shorts` = `1080×1920 @ 30fps`), pick `publish_target` (`artifact_only`, `youtube`, `instagram`, or `both`), and run. Blocks export if any of the 6 QA checks fail. Moves the draft to `published/` and logs to `data/published_history.json` once published.
4. **`3_compile_longform.yml`** *(1st & 15th of each month at 14:00 UTC or manual)* — Combines 8–12 uncompiled `published/` Shorts into a `1920×1080 @ 30fps` `16:9` broadcast compilation with 3s chapter cards, styled studio side panels, timestamp chapters, and `-14 LUFS` stereo audio.
5. **`6_draft_longform_documentary.yml`** *(dispatched by the Cloudflare Worker, no inputs needed)* — Default `mode=auto` = autopilot: skips if a documentary was published < 42h ago or a draft was committed < 4h ago, otherwise researches + writes a fast-paced 9–12 min documentary and triggers **`5_render_longform_episode.yml`** with **public** YouTube (+ Facebook) publishing and an auto-generated thumbnail. Pick `mode=manual` in the UI to only draft (and choose render/publish options yourself).
