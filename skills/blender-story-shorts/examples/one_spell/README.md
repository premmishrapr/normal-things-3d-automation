# Example: One Spell

`story.py` builds the whole 48 s Short. Models are not included (too big); make them with Forge or use your own.

Put these in `assets/`:

| File | Forge prompt (generation_model_3d, game_style "stylized Pixar-like 3D animated film character/prop") | Then |
|---|---|---|
| leo.glb | 12 year old boy, dark messy brown hair, orange puffer jacket, dark jeans, brown boots, T-pose | rig, use `rigged_glb` |
| mia.glb | cute 7 year old girl, two brown pigtails, pink puffy winter coat, white knit beanie with pom-pom, white mittens, dark leggings, brown snow boots, T-pose | rig |
| tyler.glb | cocky 13 year old boy, spiky blond hair, red and white varsity jacket over grey hoodie, blue jeans, white sneakers, T-pose | rig |
| jake.glb | chubby playful 12 year old boy, curly black hair under a green beanie, freckles, green zip hoodie, black cargo pants, orange sneakers, T-pose | rig |
| max.glb | skinny 12 year old boy, dark brown skin, backwards blue cap, blue and yellow winter jacket, grey sweatpants, red sneakers, T-pose | rig |
| house.glb | cozy snowy two-storey wooden house with warm glowing windows | - |
| pine.glb | snow-covered pine tree | - |
| lamp.glb | old-fashioned black iron street lamp with a warm glowing lantern | - |
| bench.glb | wooden park bench with dark green cast iron legs, a little snow on the seat | - |
| sled.glb | classic wooden sled with red metal runners and a rope handle | - |

Then: `vo.mp3` + `vo_timing.json` from `script.md` (step 2 of SKILL.md), optional music/SFX listed in `mix.json` under `audio/`.

```
blender -b --factory-startup -P story.py -- out build
blender -b --factory-startup -P story.py -- out final
blender -b --factory-startup -P story.py -- out_wide final 16:9     # landscape version (builds, but shots were framed for 9:16)
python ../../scripts/finish.py out out/one_spell.mp4 --vo vo.mp3 --timing vo_timing.json --mix mix.json --sheet
```
The timing file shipped here matches the original voiceover; if you record your own, the shots follow its line starts automatically.
