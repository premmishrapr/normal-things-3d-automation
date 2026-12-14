# Getting characters and props

Two routes. Mix them freely (Forge characters + your own props, or the other way round).

## Route A: ForgeGUI (easiest)

Characters (each costs one model + one rig generation):
1. `generation_model_3d` with `pose_mode: "t-pose"`, `quality: "high"`, `delivery: {"mode": "direct"}` and one shared `game_style` for the whole cast, e.g. `"stylized Pixar-like 3D animated film character"`. Prompt pattern: "Full body 3D cartoon character of a <age> <who>, <hair>, <outfit colours>, <shoes>. Standing in T-pose, arms straight out, facing forward, symmetrical, whole body visible." Give every character a different dominant colour so they read at a glance.
2. Check the thumbnail (`generation_list` shows `preview_url`) before rigging.
3. `generation_rig_3d` with `source_job_id` = the model job. When done, `generation_status` → `result.result.rigged_glb` is the file to download (curl it into `assets/`). Ignore its walking/running GLBs; the bundled library is better.

Props: `generation_model_3d` without pose_mode, `game_style: "stylized Pixar-like 3D animated film prop"`, "single object, no background". Download `model_urls.glb`. Forge props arrive at arbitrary scale and facing: `prop(path, size, loc, rot_deg, axis)` scales by real-world size; check the facing with a still (front usually faces -Y).

Run model jobs in parallel; they take about a minute. Rigging takes about 30 s.

## Route B: bring your own

Characters: any rigged humanoid `.glb`/`.gltf`/`.fbx` with a Mixamo, Forge/Meshy or UE-mannequin skeleton (`scripts/rig.py` detects it from bone names).
- **Mixamo characters**: upload or pick a character → download **FBX Binary, With Skin, T-pose**. Embedded textures come with the FBX binary; if a character renders pink, its textures were not embedded.
- Ready Player Me, VRoid-to-FBX, Sketchfab rigged characters: work if the skeleton is Mixamo-named; otherwise rig them at mixamo.com first (upload, auto-rig, download).
- Characters can stand in T-pose or A-pose; the retarget aligns rest directions.

Props: any `.glb`/`.fbx` (Sketchfab CC models, Kenney, Quaternius, Poly Haven). Mind each model's licence if the video is monetised.

Animations: see `clips.md` (bundled CC0 pack + Mixamo FBX in `clips/`).

## Scale and layout tips

- Kids 1.0-1.6 m, adults 1.7-1.85 m. Houses 7-9 m tall, lamps 3.5 m, benches 0.95 m (seat ~0.45 m), sleds 1.5 m long.
- Clone props with `clone()`; they share mesh data so dozens of trees stay cheap.
- Put each "location" of the story in its own spot of the world (e.g. street at 0,0 and park at 45,-26) and cut between them. Nobody sees the gap.
