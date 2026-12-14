# Gotchas (each one cost a render)

## Blender API (5.x)
- **glTF/FBX objects import in QUATERNION rotation mode**, so `rotation_euler` keys do nothing: characters never turn, props never rotate. `kit.import_any` switches them to Euler. Always import through it.
- **Hidden objects are not evaluated.** A source rig with `hide_viewport = True` never poses, so every retargeted clip bakes a frozen T-pose. Hide library rigs from render only.
- **Vertical video FOV:** with the default sensor fit, a 9:16 frame only sees a ~25 degree wide sliver and characters 1 m off-centre vanish. `kit` sets `sensor_fit = 'HORIZONTAL'`, `sensor_width = 30` for every aspect. Think of `lens` as horizontal: 24 = wide, 35 = medium, 45+ = close-up.
- **Switching a story from 9:16 to 16:9 is not free.** It builds and renders, but shots framed for vertical crop heads and show the world's edge. Re-frame each shot (camera back / look-at lower) and enlarge the ground.
- **Renders skip frames that already exist** (`use_overwrite` off, so `--resume` works). `kit.finish` clears the folder on a normal run; if you render with `-a` by hand, delete old frames first.
- **Posed surface is not the raw mesh.** Anything measured on a character (contact points, faces) must use the evaluated mesh (`evaluated_get(depsgraph).to_mesh()`), not `mesh.vertices`.
- **glTF meshes are split along UV seams**, so "small separate islands" are not stray parts. Never delete geometry by island size.
- **Clearing `animation_data.action` wipes object keys.** Character location/rotation keys live in the active action; bone animation lives on NLA strips. Leave the active action alone when building NLA.
- **Action slots (4.4+):** when assigning an action by script, set `ad.action_slot = action.slots[0]` if it is None.
- `bpy.data.images[...].pixels` of a PNG come back as sRGB values: linearise before using as a material colour.
- Compositor glare: `CompositorNodeGlare` inputs are sockets; Type takes the label `"Fog Glow"`, not `FOG_GLOW`.
- Many point lights (one per head marker) can overflow the shadow pool ("Shadow buffer full"). `kit.finish` raises the pool; markers' lights cast tiny shadows only.

## Characters and contact
- Characters sinking into benches / hands floating off objects: never guess offsets. `measure_seat` + `sit_root` and `pusher_root` measure the real seat and the clip's hand positions. Small or stocky characters (kids) dangle their legs on a bench; that is fine.
- `Sitting_Exit` from a raised root looks wrong. Cut away from the seated shot and start the next shot already standing.
- Root motion is not in the clips. Move characters with `pose(..., interp='LINEAR')` keys or `walk_to()`, which uses measured foot speed so feet don't skate.
- Hard cuts between shots: a character can teleport between sets at a cut (`pose()` at the shot start). Park unused characters with `away()`.
- Retargeted faces stay the painted texture. Warping faces for expressions looked bad; let body language, camera, music and the narration carry emotion.

## Shots
- Stills render at half size and follow the .blend's aspect.
- Check every shot with stills (`scripts/stills.py`) before a full render: one still per narration line, tiled into a contact sheet. Fix framing there; a final render costs 10-15 minutes.
- A camera keyed close to a character standing nearby ends up inside their head. Before placing a camera, check which characters stand between it and the subject.
- Things far away in the background look like floating slabs if they're hollow (a sloped plane, a floating plateau). Build solid shapes (a closed wedge for a hill) or hide them with trees.
- Low-angle shots of a single subject: move bystanders out of the lens path for that shot.
- Big effects (bursts, flashes) read best from behind the hero toward the target, with `fstop` 4-6 so both are sharp.

## Particles
- Particles are simulated from the start each time you render a single still; that's fine for checks.
- Falling weather must start ~10 s before frame 1 (`falling()` does) or the first shots have an empty sky.
- Particle sizes are metres: snowflakes 0.012, glitter 0.014-0.02, puffs 0.03-0.05. Bigger looks like hail.

## Audio and captions
- libass (ffmpeg subtitles) breaks on Windows paths with drive colons; `finish.py` runs it with a relative `caps.ass`.
- Short punchy lines need pauses around the climax. Insert silence into `vo.mp3` and shift `vo_timing.json` rather than re-recording (see SKILL.md step 2).
