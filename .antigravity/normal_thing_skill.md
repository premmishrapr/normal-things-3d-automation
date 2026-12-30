# Normal Things 3D — Viral Shorts Skill & Memory Protocol

Channel: **Normal Things 3D** (`@NormalThings3D`)
Format: 9:16 Vertical Blender 3D Animated Comedy Shorts (US English, Deadpan Over-Engineering)

## 1. Mandatory Pre-Generation Check
Before generating any **new Shorts script** (`scripts/generate_script.py`) or **new topic batch** (`scripts/analyze_and_learn.py`):
1. Read `data/learnings.json`.
2. Enforce every rule in `active_rules` (capped at 12 crisp DOs/AVOIDs).
3. Explicitly avoid every failure mode listed in `recent_mistakes` (capped at 5).
4. Model hooks and escalation angles after `winning_patterns` while never duplicating topics in Google Sheets (`Shorts Topics`) or `published.json`.

## 2. Core Viral Shorts Formula (`Normal Things 3D`)
- **Target Duration:** **28–38 seconds** (ultra-tight 8–12 beats; fast deadpan US English delivery at `+6%` rate). Zero wasted syllables.
- **First-8-Word Hook (CRITICAL):**
  - Drop viewers immediately into high-stakes absurdity or hyper-specific everyday conflict within the first 8 words.
  - **BANNED OPENERS:** Never start with `"Did you know..."`, `"Kya aap jaante hain..."`, `"Have you ever noticed..."`, `"Welcome back..."`, `"Hey guys..."`, or slow backstory setup.
- **Mandatory 2–3 Second Sensory Reset (`[VISUAL CHANGE]` / `[ZOOM]` / `[SFX]` / `[TEXT ON SCREEN]`):**
  - Every beat runs ~2.5–3.5s and MUST force a simultaneous visual, camera, audio, and caption reset:
    - `[VISUAL CHANGE]` -> Spawn 1–3 new modular 3D props from `SUPPORTED_PROPS` (never leave the 3D scene static for >3 seconds) and shift `lighting` (`day` -> `sunset` -> `night`) + `character_action`.
    - `[ZOOM]` -> Alternate dynamic `camera_shot` framing (`interior_closeup`, `porch_reveal`, `window_flythrough`, `street_checkpoint`, `aerial_neighborhood`, `dome_climax`, etc.) so momentum visibly compounds.
    - `[SFX]` -> Sync crisp procedural sound cues (`pop`, `ding`, `drill`, `alarm`, `heavy_thud`) to every reveal/drop-in.
    - `[TEXT ON SCREEN]` -> Centered 1–2 word bold white captions (`output/short.mp4`) locked to exact voice timestamps.
- **3-Tier Comedy Escalation Curve:**
  1. **Beats 1–2 (0–6s):** Tiny relatable household annoyance + immediate disproportionate overreaction.
  2. **Beats 3–6 (6–22s):** Rapid hardware creep — copper conduits, floodlights, steel bollards, laser fences, guard towers, HVAC/crane rigs.
  3. **Beats 7–10+ (22–38s):** Neighborhood/military-grade containment dome, radar blackout, massive overkill, ending on a dry deadpan **ironic punchline** where the original tiny problem either persists or got absurdly worse—creating a natural loop back to Beat 1.

## 3. Low-Token Self-Learning Loop
- Analytics pull (YouTube Data API v3 + YouTube Analytics API v2) and deterministic classification (`WINNER`, `STUCK_1K`, `FLOP`, `AVERAGE`, `PENDING_ANALYTICS`) use **0 AI tokens**.
- Topic queue monitoring (`MIN_QUEUE_THRESHOLD = 10`, `REFILL_BATCH_SIZE = 15`, standard batch `5`) uses **0 AI tokens**.
- Only the compressed top-3 winners + bottom-3 underperformers + `data/learnings.json` summary goes to `gemini-2.5-flash` (`thinking_budget=0`) to refresh `data/learnings.json` and append deduplicated topics to the `Shorts Topics` Google Sheet tab.
