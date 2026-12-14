"""<TITLE> - Blender story Short. Copy this file into the project folder as story.py and fill in the TODOs.

Run:  blender -b --factory-startup -P story.py -- out build|preview|final
Project folder layout:
  story.py  script.md  vo.mp3  vo_timing.json  mix.json
  assets/   rigged characters (.glb from Forge, or .fbx/.glb of your own) + props
  clips/    optional extra animations (Mixamo FBX 'Without Skin', In Place) - each file = one clip named after it
"""
import bpy, sys, os, math, json
from mathutils import Vector, Euler

SKILL = r"<SKILL_DIR>"                      # TODO: absolute path of the installed skill folder
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
import kit

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT, MODE = (argv + ["out", "build"])[:2]
ASPECT = "9:16"        # TODO: "9:16" Short (default), "16:9" landscape / long-form, "1:1", "4:5"
A = lambda f: os.path.join(HERE, "assets", f)
VO = json.load(open(os.path.join(HERE, "vo_timing.json")))
T = [ln["start"] for ln in VO] + [VO[-1]["end"] + 1.3]     # T[i] = start of narration line i (shot cuts land here)
kit.setup(end_t=T[-1], out_dir=os.path.join(HERE, OUT), mode=MODE, aspect=ASPECT)
from kit import *   # noqa

# ---- animation library: bundled CC0 pack + anything in ./clips
load_library(os.path.join(SKILL, "assets", "animations", "UAL1_Standard.glb"), extra=[os.path.join(HERE, "clips")])
USED = ["Idle_Loop", "Idle_Talking_Loop", "Walk_Loop"]          # TODO: every clip any character plays (see references/clips.md)
CAST = {"Hero": ("hero.glb", 1.45)}                               # TODO: name -> (file in assets/, height in metres)
for n, (fn, h) in CAST.items():
    add_character(n, A(fn), h, USED)

# ---- world
sky(sun_elevation=16, sun_heading=150)                            # golden hour; key SKY['mix'] for a magic sky
G = snow_material()                                               # or grass_material() / mat("Sand", (0.8, 0.7, 0.5))
ground(G, flat_spots=[(0, 0, 10)])
# props: objs, roots = prop(A("house.glb"), 8.5, (x, y, 0), rot_deg=20); clone(roots, (x2, y2, 0), rot_z=math.radians(-30))
# falling("Snow", (0, 0), 36)                                     # weather over a set
# marker(n, {"lit": mat(...emit...), "dark": mat(...)})            # a glowing thing over every head (the story's device)

# ---- shots: one block per narration line. 9:16: keep subjects inside ~20 deg of the look-at point; 16:9: watch for cropped heads.
P = {"Hero": (0, 0, 0)}
# 1
pose("Hero", T[0], P["Hero"], face(P["Hero"], (0, -6)))
act("Hero", "Idle_Loop", T[0])
shot(T[0], T[1], (2.0, -7, 3.0), (1.0, -4.5, 1.7), (0, 0, 1.4), (0, 0, 1.2), lens=30, fstop=4.0)
# 2 ...

finish("story")
