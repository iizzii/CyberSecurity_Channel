# TRAPBLOCK style guides

These two reference images are the visual source of truth for every TRAPBLOCK video
(9:16 Shorts / Reels and 16:9 long-form). They are bound to the pipeline through
[`config/style_guide.json`](../../config/style_guide.json).

| File | What it locks |
| --- | --- |
| `reference_a_host_white_investigator.jpg` | **Reference A (Narrator)** - the single persistent host `HOST_WHITE_INVESTIGATOR` (white suit, white shirt, crimson tie + silver tie bar, crimson pocket square, clear-lens glasses), the floating 2D smartphone UI with the red arrow / bracket red-flag callout, the `TRAPBLOCK \| SHORT` badge, the status pill, the neon-grid cyber studio and the yellow / white karaoke captions. |
| `reference_b_attacker_pool.jpg` | **Reference B (Attackers)** - the four matte-black + crimson-red attacker archetypes of `ATTACKER_POOL`: `phishing_ninja`, `sim_box_operator`, `otp_interceptor`, `syndicate_boss`. |

## Where the style lives in code

| Layer | File |
| --- | --- |
| Registry / single source of truth | `config/style_guide.json` (mirrored in `config/brand.json -> style_guide`) |
| Deterministic normalizer + pre-render QA gates | `src/director/style.py` |
| Renderer registry (host, attackers, victims, lighting grades) | `renderer/three_stage/cast.js` |
| Character outfits, faces, signature props and poses | `renderer/three_stage/characters.js` |
| Cyber studio set + attacker lair colours | `renderer/three_stage/sets.js` |
| Reusable 2D smartphone UI (PIP + takeover) and red-flag callout | `renderer/three_stage/graphics.js` |
| Brand badge + status pill | `renderer/three_stage/hud.js` |
| Karaoke captions (74%-80% band, #FFD60A active word) | `src/audio/captions.py` |

## QA gates (block the render when violated)

1. **Host lock** - every narrator scene uses `HOST_WHITE_INVESTIGATOR` alone in `host_studio`, never recoloured.
2. **Attacker palette** - the attacker is one of the four `ATTACKER_POOL` archetypes, with zero colour / accessory overrides (no green).
3. **Phone safe-zone & legibility** - the phone box stays inside `[6%..94%] x [12%..82%]` on 9:16, never overlaps the caption band, has real text, and shows every amount / code / domain spoken in that shot.
4. **Complete-sentence audio** - the final spoken line ends on a complete clause (no trailing `because` / `so` / `and`) and a 0.4 s audio tail is appended.
5. **Long-form continuity (16:9)** - the threat meter strictly escalates and each chapter teases `chapters[i + 1]`.

Run them by hand on GitHub Actions with workflow **7 - Style Verification Clips**, or in CI via
`python -m src.director.style --check <episode.json>` / `--longform <documentary.json>`.
