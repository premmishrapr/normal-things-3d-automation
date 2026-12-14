# Animation clips

## Bundled: Quaternius Universal Animation Library (Standard, CC0)

43 in-place clips in `assets/animations/UAL1_Standard.glb`. Names ending `_Loop` repeat; the rest play once and hold their last frame. Root motion is not baked in: `walk_to()` moves the character at the clip's measured foot speed.

| Clip | Good for |
|---|---|
| Idle_Loop | standing, listening, waiting (use `offset=` so a group doesn't move in sync) |
| Idle_Talking_Loop | talking, explaining, teasing, arguing |
| Walk_Loop, Walk_Formal_Loop | walking (formal = stiff, upright) |
| Jog_Fwd_Loop | running to someone (slow it with `speed_scale=0.8` for kids) |
| Sprint_Loop | panic run, hero dash |
| Crouch_Idle_Loop | cowering, hiding, riding a sled, scared |
| Crouch_Fwd_Loop | sneaking |
| Dance_Loop | celebrating, laughing, showing off |
| Sitting_Enter / Sitting_Idle_Loop / Sitting_Talking_Loop / Sitting_Exit | benches and chairs (use `measure_seat` + `sit_root`) |
| Fixing_Kneeling | kneeling to build, repair, plant, comfort someone on the ground |
| PickUp_Table, Interact | picking something up, pressing, handing over, pointing-ish gesture |
| Push_Loop | pushing a heavy thing (use `pusher_root` so hands touch it) |
| Hit_Chest, Hit_Head | flinch, being hit, shock reaction |
| Death01 | falling over backwards (comedic knock-down or dramatic collapse) |
| Roll | tumbling, crash landing, dodge |
| Jump_Start / Jump_Loop / Jump_Land | jumps (move the root yourself along an arc) |
| Spell_Simple_Enter / Idle_Loop / Shoot / Exit | magic casting, throwing energy, big gesture (shoot frame is ~0.15 s in) |
| Pistol_*, Sword_*, Punch_Jab, Punch_Cross | action and fight beats |
| Idle_Torch_Loop | holding a torch or lantern up (night, caves) |
| Driving_Loop | sitting and steering (car, kart, boat) |
| Swim_Idle_Loop, Swim_Fwd_Loop | treading water / swimming (looks rough on stocky characters, avoid as a hero beat) |
| A_TPose | rest pose (not for shots) |

Missing from the free pack: pointing, waving, crying, hugging, clapping, laughing-out-loud, sitting on the ground. Get these from Mixamo (or the paid 120+ clip UAL Pro) and drop them in `clips/`.

## Your own clips (Mixamo and others)

- Mixamo: pick an animation, tick **In Place** for anything that moves, download **FBX Binary, Without Skin, 30 fps**. Save as `clips/Waving.fbx`; the clip is then called `Waving`.
- Any `.fbx`/`.glb` with a Mixamo, Forge/Meshy or UE-mannequin skeleton works. One action per file → named after the file; several → `<file>_<action>`.
- Clip names containing `loop` (any case) repeat to fill their time; others hold the last frame. Rename to `Waving_Loop.fbx` if you want it to repeat.
- Speeds for locomotion are measured automatically from the planted feet (`speed(name, clip)`).
