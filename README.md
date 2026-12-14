# Normal Things 3D (`@NormalThings3D`) — Automated 3D Shorts Pipeline

100% free, hands-free YouTube Shorts 3D animation pipeline rendered in real 3D with Blender 4.2.3 LTS (`BLENDER_EEVEE_NEXT` via Mesa `llvmpipe`) on CPU-only GitHub Actions.

## Pipeline Stages

1. **Google Sheets Topic Tracker** (`scripts/sheets_client.py`): Scans `Shorts Topics` dynamically for the header row, picks the first `Pending` row (or `TOPIC_OVERRIDE`), and updates `Status`, `Video URL`, and `Published Date` when `DRY_RUN != "true"`.
2. **Gemini Choreography & Trending Script** (`scripts/generate_script.py` + `scripts/trending_tags.py`): Generates 10–12 tight scroll-stop hook beats (~38–48s viral Shorts pacing with seamless loop callback) via Gemini (`gemini-4-hydrogen` -> `gemini-3.8-flash` -> `gemini-3.6-flash` -> `gemini-3.5-flash-lite`), enriched with live YouTube trending Shorts keywords and hashtags.
3. **Zero-Dead-Air Voiceover & Word Timing** (`scripts/generate_voice.py`): Generates crisp `+6%` US English deadpan voiceover via `edge-tts` (`en-US-AndrewNeural` -> `en-US-ChristopherNeural`) with tight cuts (`0.14s` pause) and exact word timestamps (`data/vo_timing.json`).
4. **Parallel Sub-Beat 3D Blender Animation** (`scripts/build_scene.py`): Uses `skills/blender-story-shorts/` (`kit.py`, `rig.py`, `UAL1_Standard.glb`) to animate stylized cartoon human characters, multi-part beveled suburban house/yard/street, 17+ procedural 3D props with procedural PBR textures, wide-to-tight guarded 3D camera moves, glowing emissions, and sunny `AgX - Punchy` lighting rendered at `540x960` @ `30 FPS` (`BLENDER_EEVEE_NEXT`, `taa_render_samples = 4`) in parallel frame chunks via GitHub Actions matrix.
5. **Comedy BGM, 60 FPS Interpolation, HD Grade & Power Captions** (`scripts/assemble_video.py`): Stitches `30 FPS` frames, interpolates smooth `60 FPS` (`minterpolate`), Lanczos-upscales `540x960` -> `1080x1920` (`unsharp` + vivid grade), mixes VO + SFX + 2-stage copyright-free comedy/tension BGM ducked under speech, and burns centered bold captions with yellow escalation highlights into `output/short.mp4`.
6. **Smart US Peak-Hour Uploader & Tracker** (`scripts/upload_youtube.py` + `scripts/peak_tracker.py`): Cron jobs trigger 35 minutes before US peak windows (`25 16 * * *` -> `17:00 UTC` / `12:00 PM EST` / `9:00 AM PST`; `25 23 * * *` -> `00:00 UTC` / `7:00 PM EST` / `4:00 PM PST`) to absorb ~25–30 min rendering time; inspects channel hourly view velocity daily, snaps future peak windows via YouTube native `publishAt`, logs daily metrics to `Peak Tracker` in Google Sheets, and verifies channel match before publishing.

## Required GitHub Secrets (Public-Safe)

Store all of these under **Settings → Secrets and variables → Actions → Repository secrets** (never in Repository variables or source code) so values stay encrypted and automatically masked in public workflow logs:

- `SHORTS_SHEET_ID` (your Google Spreadsheet ID — store strictly as a secret)
- `GEMINI_API_KEY`
- `GOOGLE_SERVICE_ACCOUNT_JSON`
- `GOOGLE_CLIENT_ID`
- `GOOGLE_CLIENT_SECRET`
- `GOOGLE_REFRESH_TOKEN`

Optional non-secret repository variables:
- `SHORTS_SHEET_TAB` (defaults to `Shorts Topics`)
- `EXPECTED_CHANNEL_NAME` (defaults to `Normal Things 3D`)
