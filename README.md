# Normal Things 3D (`@NormalThings3D`) — Automated 3D Shorts Pipeline

100% free, hands-free YouTube Shorts 3D animation pipeline rendered in real 3D with Blender 4.2.3 LTS (`BLENDER_EEVEE_NEXT` via Mesa `llvmpipe`) on CPU-only GitHub Actions.

## Pipeline Stages

1. **Google Sheets Topic Tracker** (`scripts/sheets_client.py`): Scans `Shorts Topics` dynamically for the header row, picks the first `Pending` row (or `TOPIC_OVERRIDE`), and updates `Status`, `Video URL`, and `Published Date` when `DRY_RUN != "true"`.
2. **Gemini Choreography & Script** (`scripts/generate_script.py`): Generates 8–10 deadpan escalation beats (`gemini-4-hydrogen` -> `gemini-3.8-flash` -> `gemini-3.6-flash` -> `gemini-3.5-flash-lite`) mapped strictly to the 17 procedural 3D props, 5 camera shots, 3 lighting phases, and character actions.
3. **Voiceover & Word Timing** (`scripts/generate_voice.py`): Generates brisk `+6%` US English voiceover via `edge-tts` (`en-US-AndrewNeural` -> `en-US-ChristopherNeural`) with exact beat and word timestamps (`data/vo_timing.json`).
4. **Parallel Sub-Beat 3D Blender Animation** (`scripts/build_scene.py`): Uses `skills/blender-story-shorts/` (`kit.py`, `rig.py`, `UAL1_Standard.glb`) to animate stylized cartoon human characters, multi-part beveled suburban house/yard/street, 17+ procedural 3D props with procedural PBR textures, wide-to-tight guarded 3D camera moves, glowing emissions, and sunny `AgX - Punchy` lighting rendered at `540x960` @ `30 FPS` (`BLENDER_EEVEE_NEXT`, `taa_render_samples = 4`) in parallel frame chunks via GitHub Actions matrix.
5. **Chunk Stitching, 60 FPS Motion Interpolation & HD Grade** (`scripts/assemble_video.py`): Stitches rendered `30 FPS` chunk frames from `output/frames/`, applies FFmpeg motion-compensated interpolation (`minterpolate`) to `60 FPS`, Lanczos-upscales `540x960` -> `1080x1920` with `unsharp` detail sharpening and vibrant color grade, mixes `audio/vo.mp3` + procedural SFX, and burns centered 1-word bold white captions into `output/short.mp4` (no watermark).
6. **YouTube Uploader** (`scripts/upload_youtube.py`): Verifies authenticated channel matches `EXPECTED_CHANNEL_NAME` (`Normal Things 3D`) before uploading `output/short.mp4` and `output/thumbnail.jpg`.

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
