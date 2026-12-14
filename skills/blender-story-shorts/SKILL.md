---
name: blender-story-shorts
description: Make narrated 3D animated story videos (Pixar / Zack D. Films look) fully automatically in Blender: vertical Shorts/TikToks/Reels (9:16, the default), landscape YouTube videos and long-form stories (16:9), or square/4:5 posts. Pipeline - story script, voiceover with word timings, characters and props from ForgeGUI (optional) or the user's own models (Mixamo, Sketchfab...), a bundled free CC0 animation library retargeted onto any humanoid rig, sets, camera shots, magic/particle effects, captions, music and SFX, rendered to a finished MP4 with no screen recording. Use whenever someone wants an animated story short or video, a 3D cartoon video or episode, an "In this world..." story, a faceless animated channel video, or asks Claude to animate characters or build a scene in Blender, even if they don't say "skill" or name the tools.
compatibility: Claude Code (or the Claude desktop app Code tab) with shell access. Needs Blender 4.4+ (tested on 5.2), ffmpeg, Python 3.10-3.12 for the free voice. ForgeGUI connector optional (characters/props/music); without it the user supplies models (e.g. Mixamo).
---

# Blender Story Shorts

You are the director, animator and editor. The output is a finished MP4 rendered by Blender (vertical 9:16 by default; 16:9 landscape, 1:1 or 4:5 on request): no OBS, no manual editing. Everything is a Python script that Blender runs headless, so it is repeatable: change a line, rebuild.

Skill folder layout:
- `scripts/kit.py`: the toolkit every story imports (setup, import/place props, animation library, characters + retargeting, timeline acting, camera shots, head markers, particles, sky, render). Read its docstrings.
- `scripts/rig.py`: skeleton detection (Forge/Meshy, Mixamo, UE/Quaternius) and retargeting.
- `scripts/voiceover.py` (free local Kokoro voice), `scripts/vo_elevenlabs.py` (optional paid voice), `scripts/captions.py`, `scripts/finish.py` (captions + audio mix + encode), `scripts/stills.py` (render chosen moments for checking).
- `assets/animations/UAL1_Standard.glb`: 43 CC0 animation clips (Quaternius Universal Animation Library, free tier).
- `templates/story_template.py`: start every new story from this.
- `examples/one_spell/story.py`: a complete 17-shot story built with the kit (read it before writing your own; it shows sitting on a bench, two characters pushing a ball, a sled flight, spell bursts, a glowing marker over every head, a sky colour change and a crane-up ending).
- `references/clips.md` (what each clip is good for + adding Mixamo clips), `references/assets.md` (Forge route and bring-your-own route), `references/gotchas.md` (read before step 5).

Blender path: find it once (`where blender`, `C:\Program Files\Blender Foundation\Blender */blender.exe`, `/Applications/Blender.app/Contents/MacOS/Blender`). Run everything with `blender -b --factory-startup -P <script> -- <args>`.

## 1. Story and script (get approval before spending anything)

Write the story around what the animation library does well, not the other way round. Read `references/clips.md` first. Strong beats: walking, running, sprinting, sitting and talking, kneeling to build, pushing, flinching, falling over, rolling, dancing/celebrating, casting a spell, crouching in fear. Weak beats (avoid or keep tiny): swimming, diving, climbing, hugging, pointing, crying, anything needing hand contact you can't measure. Faces don't change expression, so emotion comes from bodies, framing, music and the narration.

Format that works: "In this world, [everyone has X]" → the rule and its cost → others waste it in quick funny beats → the hero is different and gets mocked → danger → the hero spends their one thing → a one-line moral that echoes the opening. Give the world a visible device that floats over every head (a number, a glowing spark, a heart) built with `marker()`.

Pick the format first and say it back to the user: **Short** (9:16, 45-60 s, the default), **landscape video** (16:9, 1-3 min), or **long-form** (16:9, 3+ min). Long-form = several Short-sized scenes back to back, each with its own set and its own hook; plan it as a list of scenes, then lines per scene.

Write `script.md` with numbered lines under `## Narration` (a Short: 15-18 lines, about 120 words, 45-55 s; longer videos: about 150 words and ~20 shots per minute), plus a cast list (name, age, look, one dominant colour each) and a shot list (one shot per line: who does which clip where, camera idea). Show the user the format, script, cast, asset list and the Forge credit estimate (characters cost model + rig each, props one each) and wait for approval.

## 2. Voiceover with word timings

- Free (default): `python scripts/voiceover.py script.md --out <project> --voice am_michael` (Kokoro, local, first run downloads ~350 MB; voices: am_michael, am_onyx, bm_george, af_heart).
- If the user has ElevenLabs: `python scripts/vo_elevenlabs.py script.md --out <project>` with `ELEVENLABS_API_KEY` set or `--key-file <file>` (never print keys). Long scripts are sent in chunks automatically and joined.

Both write `vo.mp3` and `vo_timing.json` (line starts/ends and word times). Read the line starts: every shot cuts on one. If the climax lines are crammed together, insert silence: split `vo.mp3` with ffmpeg `atrim` + `anullsrc` + `concat` at the gap times and add the same offsets to every timing after them.

## 3. Assets

**Default to ForgeGUI.** If the Forge connector is available, use Route A for every character and prop unless the user says they want to use their own files. Only fall back to Route B when Forge isn't connected, runs out of credits, or the user supplies models.
- **Route A, ForgeGUI (preferred)**: generate the cast in T-pose and rig them, generate props, and generate music and SFX too. Exact calls in `references/assets.md`. Launch all model jobs in parallel; show thumbnails before rigging.
- **Route B, own files (fallback)**: the user puts rigged characters (Mixamo FBX "With Skin", or any GLB/FBX with a Mixamo, Forge or UE skeleton) and props in `assets/`, and optional extra animations (Mixamo FBX "Without Skin", In Place) in `clips/`. Routes can be mixed (Forge cast + a user's own prop).

Music and SFX: Forge `generation_music` / `generation_sound_effect` first, otherwise files the user provides (YouTube Audio Library, Pixabay, Freesound). The render works without them.

## 4. Write the story script

Copy `templates/story_template.py` to `<project>/story.py`, set `SKILL` and `ASPECT` (`"9:16"`, `"16:9"`, `"1:1"`, `"4:5"`; or `resolution=(w, h)` in `kit.setup` for e.g. 4K), and build it up shot by shot, following `examples/one_spell/story.py`. The kit in one screen:

| Need | Call |
|---|---|
| format | `kit.setup(end_t, out_dir, mode, aspect="16:9")` (default `"9:16"`) |
| frames from seconds | `F(t)`; shot times come from `T[i]` (narration line starts) |
| props | `objs, roots = prop(path, size_m, (x,y,z), rot_deg, axis)`; `clone(roots, loc, rot_z_rad, scale)` |
| ground, sky, weather | `ground(snow_material() or grass_material(), flat_spots=[(x,y,r)])`, `sky(...)` (key `SKY['mix']` to tint it), `falling(...)` |
| cast | `load_library(UAL, extra=[clips_dir])`, then `add_character(name, path, height_m, clips)` |
| place / move | `pose(name, t, loc, yaw_deg, pitch, roll, interp)`, `walk_to(name, clip, t0, a, b)`, `away(name, t)`, `face(a, b)`, `fwd(yaw)` |
| animate | `act(name, clip, t0, t1=None, blend, offset, scale)` (loops fill until the next act) |
| contact | `seat = measure_seat(bench_objs, center, facing)` → `sit_root(name, seat, along, yaw)`; `pusher_root(name, yaw, ball_center, radius, ground_z)` |
| head device | `marker(name, {"lit": mat, "dark": mat}, light=color)`, `marker_state(name, t, "dark", pop=True)`, `marker_flicker(...)`; text states `("text", "9", mat)` |
| effects | `burst(...)` sparkles/puffs/splashes, `flash(...)` light pops, `key(obj, f, loc, rot, scale, interp)` for anything else |
| camera | `shot(t0, t1, cam_from, cam_to, look_from, look_to, lens, fstop)` (hard cut at t0) |
| done | `finish(name)` builds NLA, sets interpolation and render settings, saves, renders in preview/final mode |

Rules that save renders (details in `references/gotchas.md`):
- One shot per narration line (split long lines into two shots). `lens` is horizontal in every format (24 wide, 35 medium, 45+ close). In 9:16 keep the subject within ~20 degrees of the look-at point; in 16:9 the frame is short, so pull the camera back or lower the look-at point so heads aren't cropped, and use the width for two-shots and wide establishing shots.
- Landscape frames see the horizon: use `ground(size=600)` or more, and trees/hills/fog so the world's edge never shows.
- Never place a camera where another character stands. Park characters not in a set with `away()`.
- Use measured contact (`sit_root`, `pusher_root`) instead of guessed offsets. Build hills and terrain as solid shapes.
- Each story location can live in its own patch of the world; cut between them.

## 5. Check with stills, fix, repeat

1. Build only: `blender -b --factory-startup -P story.py -- out build` (seconds). Read any traceback and fix.
2. Stills: `blender -b out/<name>.blend -P <skill>/scripts/stills.py -- out/stills <t1> <t2> ...` with one time per shot (mid-shot) plus every contact moment (sitting, pushing, impacts). Tile them with ffmpeg (`tile=9x2`) and look at the sheet.
3. Fix framing, staging, scale, facing; rebuild; re-check only the changed shots. Expect 2-4 rounds. Zoom into crops when judging contact.

## 6. Render

- Optional preview: `-- out preview` (half size, about a third of the final time) to check motion and timing.
- Final: `-- out final` (1080x1920 for 9:16, 1920x1080 for 16:9; 30 fps, Eevee). Roughly 15 minutes per minute of video on a modern GPU (16:9 is the same pixel count as 9:16). Run it in the background.
- Long renders: add `--resume` to continue a stopped or crashed render (finished frames are kept); without it the frames folder is cleared first. For long-form, render scene by scene (`blender -b out/<name>.blend -s <first> -e <last> -a`) and check each before the next.

## 7. Finish

`python <skill>/scripts/finish.py out/final <project>/<name>.mp4 --vo vo.mp3 --timing vo_timing.json --mix mix.json --sheet`

`mix.json` lists music pieces (start/end/volume, e.g. playful music until the turn, emotional after) and SFX at story times (whoosh on casts and throws, a pop when a marker changes, impacts). Look at the `_sheet.jpg`, then hand over the MP4 with a one-paragraph summary of what's in it and anything you'd still improve.
