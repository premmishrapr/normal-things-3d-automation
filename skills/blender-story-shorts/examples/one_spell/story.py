"""Worked example: "One Spell" (48 s, 9:16). Every kid has one spell; a glowing spark over their head goes dark when
they use it. Leo saves his and spends it to save his little sister from a runaway snowball.

Run from this folder:
  blender -b --factory-startup -P story.py -- out build     (build + save .blend only)
  blender -b --factory-startup -P story.py -- out preview   (540x960 frames)
  blender -b --factory-startup -P story.py -- out final     (1080x1920 frames)
  blender -b --factory-startup -P story.py -- out_wide final 16:9   (1920x1080 landscape version; add --resume to continue)
Assets expected in ./assets: leo.glb mia.glb tyler.glb jake.glb max.glb (rigged characters), house.glb pine.glb
lamp.glb bench.glb sled.glb (props). Timing comes from vo_timing.json (line starts).
"""
import bpy, sys, os, math, json
from mathutils import Vector, Euler

HERE = os.path.dirname(os.path.abspath(__file__))
SKILL = os.path.abspath(os.path.join(HERE, "..", ".."))
sys.path.insert(0, os.path.join(SKILL, "scripts"))
import kit

argv = sys.argv[sys.argv.index("--") + 1:] if "--" in sys.argv else []
OUT = argv[0] if argv else os.path.join(HERE, "out")
MODE = argv[1] if len(argv) > 1 else "build"
ASPECT = argv[2] if len(argv) > 2 and not argv[2].startswith("--") else "9:16"   # "16:9" for a landscape version
A = lambda f: os.path.join(HERE, "assets", f)

VO = json.load(open(os.path.join(HERE, "vo_timing.json")))
T = [ln["start"] for ln in VO] + [VO[-1]["end"] + 1.3]
kit.setup(end_t=T[-1], out_dir=OUT, mode=MODE, aspect=ASPECT)
from kit import *   # noqa: E402,F401  (F, key, pose, act, shot, marker, burst, ...)

# ------------------------------------------------------------------ animation + cast
load_library(os.path.join(SKILL, "assets", "animations", "UAL1_Standard.glb"),
             extra=[os.path.join(HERE, "clips")])          # drop your own Mixamo/other clips in ./clips
CLIPS_USED = ["Idle_Loop", "Idle_Talking_Loop", "Jog_Fwd_Loop", "Sprint_Loop", "Dance_Loop", "Crouch_Idle_Loop", "Roll",
              "Push_Loop", "Fixing_Kneeling", "Death01", "Interact", "Hit_Chest", "Sitting_Idle_Loop", "Sitting_Talking_Loop",
              "Spell_Simple_Enter", "Spell_Simple_Idle_Loop", "Spell_Simple_Shoot", "Spell_Simple_Exit"]
CAST = {"Leo": ("leo.glb", 1.45), "Mia": ("mia.glb", 1.08), "Tyler": ("tyler.glb", 1.62), "Jake": ("jake.glb", 1.47), "Max": ("max.glb", 1.52)}
for n, (fn, h) in CAST.items():
    add_character(n, A(fn), h, CLIPS_USED)

# ------------------------------------------------------------------ world
SKYN = sky(sun_elevation=16, sun_heading=150)
SNOW = snow_material()
HILL_X, SLOPE = 45.0, math.radians(16)
TOP_Z = 34 * math.tan(SLOPE)


def hill_z(y):
    return max(0.0, (y + 17) * math.tan(SLOPE))


def ground_z(y):
    return TOP_Z if y >= 17.0 else hill_z(y)


ground(SNOW, center=(20, -10), flat_spots=[(0, 0, 10), (HILL_X, -26, 13), (HILL_X, 0, 9)])
# the hill: one solid wedge (slope toward -Y, flat top behind it)
import bmesh
prof = [(-17.0, 0.0), (17.0, TOP_Z), (27.0, TOP_Z), (27.0, 0.0)]
hm = bpy.data.meshes.new("Hill"); bm = bmesh.new(); W = 9.0
vs = [[bm.verts.new((HILL_X + sx * W, y, z)) for (y, z) in prof] for sx in (-1, 1)]
bm.faces.new(vs[0][::-1]); bm.faces.new(vs[1])
for i in range(4):
    j = (i + 1) % 4; bm.faces.new((vs[0][i], vs[0][j], vs[1][j], vs[1][i]))
bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:]); bm.to_mesh(hm); bm.free()
hill = bpy.data.objects.new("Hill", hm); kit.sc.collection.objects.link(hill); hill.data.materials.append(SNOW)
bev = hill.modifiers.new("soft", 'BEVEL'); bev.width = 1.2; bev.segments = 6; bev.limit_method = 'ANGLE'

# ------------------------------------------------------------------ props
_, house = prop(A("house.glb"), 8.5, (-12, 11, 0), rot_deg=20)
for loc, r in (((1.5, 13.5, 0), -20), ((14.5, 11.5, 0), -45), ((-26, 7, 0), 50), ((HILL_X + 16, -36, 0), -120), ((HILL_X - 15, -38, 0), 150)):
    clone(house, loc, rot_z=math.radians(r))
_, pine = prop(A("pine.glb"), 8.0, (-6, 22, 0))


def scatter(center, rmin, rmax, n, avoid=(), zf=None):
    for _ in range(n):
        for _try in range(30):
            a = kit.rnd.uniform(0, 2 * math.pi); r = kit.rnd.uniform(rmin, rmax)
            p = Vector((center[0] + math.cos(a) * r, center[1] + math.sin(a) * r, 0))
            if any((Vector((p.x, p.y)) - Vector(c)).length < cr for c, cr in avoid):
                continue
            if zf:
                p.z = zf(p)
            clone(pine, p, rot_z=kit.rnd.uniform(0, 6.28), scale=kit.rnd.uniform(0.7, 1.35)); break


scatter((0, 20), 6, 18, 14, avoid=[((0, 4), 8)])
scatter((HILL_X, 0), 9.5, 14, 22, avoid=[((HILL_X, 0), 9)], zf=lambda p: hill_z(p.y) if abs(p.x - HILL_X) < 8 else 0.0)
scatter((HILL_X, -28), 12, 22, 16, avoid=[((HILL_X, -26), 11), ((HILL_X, -10), 9)])
_, lamp = prop(A("lamp.glb"), 3.6, (-6.5, 4.5, 0))
for p in [(6.5, 4.5, 0), (HILL_X + 9.0, -22.0, 0), (HILL_X - 7.5, -30.0, 0)]:
    clone(lamp, p)
for p in [(-6.5, 4.5), (6.5, 4.5), (HILL_X + 9.0, -22.0), (HILL_X - 7.5, -30.0)]:
    point_light((p[0], p[1], 3.2))

BENCH, BENCH_YAW = Vector((HILL_X + 6.5, -25.5, 0)), -90.0          # bench faces -X, toward the hill run-out
bench_objs, _ = prop(A("bench.glb"), 0.95, BENCH, rot_deg=BENCH_YAW)
SEAT = measure_seat(bench_objs, BENCH, BENCH_YAW)

sled_objs, sled = prop(A("sled.glb"), 1.5, (0, 0, 0), rot_deg=-90, axis="x")
bpy.context.view_layer.update()
SLED_TOP = bbox(sled_objs)[1].z * 0.75
SLED_OFF = sled[0].location.copy()
for o in sled:
    key(o, 1, loc=SLED_OFF + AWAY, interp='CONSTANT')

# snowman: three balls, coal eyes, carrot nose
SM = Vector((HILL_X - 0.75, -26.0, 0))
CARROT = mat("Carrot", (0.9, 0.35, 0.05), rough=0.6); COAL = mat("Coal", (0.03, 0.03, 0.03), rough=0.4)
balls = []
for i, (r, z) in enumerate(((0.34, 0.30), (0.25, 0.80), (0.18, 1.17))):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=32, ring_count=16, radius=r, location=SM + Vector((0, 0, z)))
    b = bpy.context.object; b.name = f"Snowman{i}"; b.data.materials.append(SNOW); bpy.ops.object.shade_smooth(); balls.append(b)
hd = balls[2]
for sx in (-1, 1):
    bpy.ops.mesh.primitive_uv_sphere_add(segments=12, ring_count=8, radius=0.025, location=hd.location + Vector((0.14, sx * 0.06, 0.05)))
    e = bpy.context.object; e.data.materials.append(COAL); e.parent = hd; e.matrix_parent_inverse = hd.matrix_world.inverted()
bpy.ops.mesh.primitive_cone_add(vertices=12, radius1=0.035, depth=0.2, location=hd.location + Vector((0.25, 0, 0)), rotation=(0, math.radians(90), 0))
nose = bpy.context.object; nose.data.materials.append(CARROT); nose.parent = hd; nose.matrix_parent_inverse = hd.matrix_world.inverted()

bpy.ops.mesh.primitive_uv_sphere_add(segments=48, ring_count=24, radius=1.0, location=AWAY)
ball = bpy.context.object; ball.name = "Snowball"; ball.data.materials.append(SNOW)
bd = ball.modifiers.new("lumps", 'DISPLACE'); bd.texture = bpy.data.textures["dunes"]; bd.strength = 0.06
bpy.ops.object.shade_smooth()

# ------------------------------------------------------------------ sparks over every head
LIT = mat("SparkLit", (1, 0.9, 0.6), emit=(1.0, 0.78, 0.38), strength=22.0)
DARK = mat("SparkDark", (0.05, 0.05, 0.06), rough=0.35)
for n in CAST:
    marker(n, {"lit": LIT, "dark": DARK}, light=(1.0, 0.8, 0.45))
    marker_state(n, 0, "lit")

GOLD, PURPLE, SNOWC = (1.0, 0.75, 0.3), (0.7, 0.3, 1.0), (0.95, 0.96, 1.0)
falling("Snow0", (0, 2), 36); falling("Snow1", (HILL_X, -22), 40); falling("Snow2", (HILL_X, 8), 34, height=22)


def cast(name, t_enter, t_shoot, t_exit=None, then="Idle_Loop"):
    act(name, "Spell_Simple_Enter", t_enter, blend=0.15)
    act(name, "Spell_Simple_Idle_Loop", t_enter + 0.42, blend=0.1)
    act(name, "Spell_Simple_Shoot", t_shoot, blend=0.06)
    act(name, "Spell_Simple_Exit", t_exit or (t_shoot + 0.5), blend=0.1)
    act(name, then, (t_exit or (t_shoot + 0.5)) + 0.35, blend=0.25)


# ================================================================== SHOTS (one per voiceover line)
P = {"Leo": (0.6, 0.3, 0), "Mia": (1.6, 0.9, 0), "Tyler": (-2.6, 1.4, 0), "Jake": (-3.7, 0.3, 0), "Max": (-1.7, -0.6, 0)}

# 1 "In this world, every kid is born with one spell."
for n in CAST:
    pose(n, 0, P[n], face(P[n], (0, -6)))
act("Tyler", "Idle_Talking_Loop", 0); act("Jake", "Idle_Loop", 0, offset=0.7); act("Max", "Idle_Talking_Loop", 0, offset=1.1)
act("Mia", "Idle_Loop", 0); act("Leo", "Idle_Loop", 0, offset=1.5)
shot(T[0], T[1], (2.5, -12, 8.5), (0.9, -6.2, 1.9), (0, 2, 4.0), (0.3, 0.4, 1.3), lens=30, fstop=4.0)

# 2 "Just one. Use it, and it's gone forever."
th = head_pos("Tyler", P["Tyler"])
shot(T[1], T[2], th + Vector((-1.3, -2.6, 0.1)), th + Vector((-0.7, -1.5, 0.3)), th + Vector((0, 0, 0.2)), th + Vector((0, 0, 0.35)), lens=40, fstop=2.0)

# 3 "Tyler used his to turn the whole sky purple."
for n, p in (("Jake", (-4.7, 2.9, 0)), ("Max", (-0.9, 2.7, 0)), ("Mia", (0.6, 2.2, 0)), ("Leo", (1.5, 1.6, 0))):
    pose(n, T[2], p, face(p, (-2.6, -2))); act(n, "Idle_Loop", T[2], blend=0, offset=0.4)
ts = T[2] + 0.8
cast("Tyler", T[2] + 0.15, ts, then="Dance_Loop")
burst("PurpleUp", Vector(P["Tyler"]) + Vector((0, 0, 1.7)), ts + 0.02, 450, 0.025, 9.0, PURPLE, life=45, gravity=0.05, radius=0.15, dur=0.25, glow=8)
flash("PurpleFlash", Vector(P["Tyler"]) + Vector((0, -0.5, 2.0)), ts + 0.04, energy=1500, color=PURPLE, decay=0.8)
marker_state("Tyler", ts, "dark", pop=True)
for sock, a, b in ((SKYN["mix"], 0.0, 0.88), (SKYN["bg"], 0.3, 0.55)):
    key_socket(sock, F(ts + 0.05), a); key_socket(sock, F(ts + 0.9), b); key_socket(sock, F(T[3]) - 1, b); key_socket(sock, F(T[3]), a)
sun = SKYN["sun"]
for f, col in ((F(ts + 0.05), (1.0, 0.72, 0.48)), (F(ts + 0.9), (0.85, 0.55, 1.0)), (F(T[3]) - 1, (0.85, 0.55, 1.0)), (F(T[3]), (1.0, 0.72, 0.48))):
    sun.color = col; sun.keyframe_insert("color", frame=f)
shot(T[2], T[3], th + Vector((0.3, -2.4, -1.15)), th + Vector((0.4, -2.9, -1.2)), th + Vector((0, 0, 0.25)), th + Vector((0, 1.5, 2.6)), lens=24, fstop=4.0)

# 4 "Jake made his sled fly... for about three seconds."
for n in ("Tyler", "Max", "Mia", "Leo"):
    away(n, T[3])
t3 = T[3]
JS = Vector((HILL_X, 6.0, hill_z(6.0)))
path = [(t3, JS, 16, 0), (t3 + 0.37, JS + Vector((0, -0.6, 0.15)), 10, 0), (t3 + 1.12, Vector((HILL_X, 3.0, hill_z(3.0) + 1.6)), -4, 8),
        (t3 + 1.82, Vector((HILL_X + 0.4, 0.4, hill_z(0.4) + 2.5)), -8, -10), (t3 + 2.17, Vector((HILL_X + 0.2, -1.2, hill_z(-1.2) + 2.2)), 18, 6),
        (t3 + 2.47, Vector((HILL_X, -2.6, hill_z(-2.6))), 22, 0)]
for i, (t, p, pitch, roll) in enumerate(path):
    ip = 'EASE' if i < len(path) - 1 else 'CONSTANT'
    for o in sled:
        key(o, F(t), loc=SLED_OFF + p, rot=Euler((math.radians(pitch), math.radians(roll), o.rotation_euler.z)), interp=ip)
    pose("Jake", t, p + Vector((0, 0, SLED_TOP - 0.02)), 0, pitch_deg=pitch, roll_deg=roll, interp=ip)
act("Jake", "Crouch_Idle_Loop", t3, blend=0)
burst("SledSparkle", JS + Vector((0, 0, 0.6)), t3 + 0.22, 260, 0.02, 2.2, GOLD, life=40, gravity=-0.05, radius=0.6, dur=0.3, glow=8)
flash("SledFlash", JS + Vector((1.0, 0, 1.0)), t3 + 0.24, energy=800, color=GOLD, decay=0.7)
marker_state("Jake", t3 + 0.22, "dark", pop=True)
tc = t3 + 2.47
burst("SledCrash", Vector((HILL_X, -2.6, hill_z(-2.6) + 0.2)), tc, 160, 0.03, 3.0, SNOWC, life=30, radius=0.5, glow=0.4)
pose("Jake", tc, Vector((HILL_X + 0.2, -3.0, hill_z(-3.0))), 0, pitch_deg=16, interp='EASEOUT')
pose("Jake", tc + 0.7, Vector((HILL_X + 0.3, -5.6, hill_z(-5.6))), 0, pitch_deg=16)
act("Jake", "Roll", tc - 0.05, blend=0.08); act("Jake", "Crouch_Idle_Loop", tc + 0.75, blend=0.2)
for o in sled:
    key(o, F(T[4]), loc=SLED_OFF + AWAY, interp='CONSTANT')
shot(T[3], T[4], (HILL_X + 4.4, 4.0, hill_z(4.0) + 1.6), (HILL_X + 4.0, -4.2, hill_z(-4.2) + 1.5),
     (HILL_X, 5.5, hill_z(5.5) + 0.9), (HILL_X, -3.2, hill_z(-3.2) + 1.0), lens=30, fstop=4.0)

# 5 "Max used his to win a snowball fight."
MX, TY = Vector((-0.4, -1.4, 0)), Vector((-3.4, 1.6, 0))
pose("Max", T[4], MX, face(MX, TY)); pose("Tyler", T[4], TY, face(TY, MX))
pose("Jake", T[4], P["Jake"], face(P["Jake"], MX)); away("Mia", T[4]); away("Leo", T[4])
act("Tyler", "Idle_Talking_Loop", T[4], blend=0); act("Jake", "Idle_Loop", T[4], blend=0)
tm = T[4] + 0.6
cast("Max", T[4], tm, then="Dance_Loop"); marker_state("Max", tm, "dark", pop=True)
bpy.ops.mesh.primitive_uv_sphere_add(segments=24, ring_count=12, radius=0.22, location=AWAY)
proj = bpy.context.object; proj.name = "MagicSnowball"; proj.data.materials.append(mat("MagicSnow", SNOWC, emit=(0.8, 0.9, 1.0), strength=2.0))
key(proj, 1, loc=AWAY, interp='CONSTANT')
key(proj, F(tm + 0.02), loc=MX + fwd(face(MX, TY)) * 0.6 + Vector((0, 0, 1.15)), interp='LINEAR')
key(proj, F(tm + 0.22), loc=TY + Vector((0, 0, 1.2)), interp='CONSTANT'); key(proj, F(tm + 0.24), loc=AWAY, interp='CONSTANT')
burst("SnowBlast", TY + Vector((0, 0, 1.2)), tm + 0.22, 380, 0.035, 3.6, SNOWC, life=34, radius=0.35, glow=0.5)
act("Tyler", "Death01", tm + 0.2, blend=0.05)
mid = (MX + TY) / 2
shot(T[4], T[5], mid + Vector((3.4, 3.1, 1.5)), mid + Vector((2.9, 2.6, 1.4)), mid + Vector((0, 0, 0.9)), mid + Vector((0.3, -0.3, 0.8)), lens=28, fstop=4.0)

# 6 "Their sparks went dark. They didn't care."
B6 = {"Tyler": (-2.4, 1.2, 0), "Jake": (-3.6, 0.2, 0), "Max": (-1.2, 0.4, 0)}
for n, p in B6.items():
    pose(n, T[5], p, face(p, (-2.0, -6)))
act("Tyler", "Idle_Talking_Loop", T[5], blend=0); act("Jake", "Dance_Loop", T[5], blend=0); act("Max", "Dance_Loop", T[5], blend=0, offset=0.4)
shot(T[5], T[6], (-2.5, -3.8, 1.55), (-2.3, -3.0, 1.7), (-2.4, 0.6, 1.55), (-2.4, 0.6, 1.75), lens=30, fstop=3.2)

# 7 "But Leo never used his."  (alone on the bench)
for n in ("Tyler", "Jake", "Max"):
    away(n, T[6])
LS = sit_root("Leo", SEAT, along=0.3, yaw_deg=BENCH_YAW)
pose("Leo", T[6], LS, BENCH_YAW); act("Leo", "Sitting_Idle_Loop", T[6], blend=0)
lf = fwd(BENCH_YAW); LB = Vector((LS.x, LS.y, 0))
shot(T[6], T[7], LB + lf * 3.0 + Vector((0.6, -0.9, 1.0)), LB + lf * 2.2 + Vector((0.4, -0.6, 1.05)), LB + Vector((0, 0, 0.95)), LB + Vector((0, 0, 1.05)), lens=35, fstop=2.2)

# 8 "They called him Saving Leo."
BT = {"Tyler": LB + lf * 2.4 + Vector((0, 0.2, 0)), "Jake": LB + lf * 2.7 + Vector((0, -1.1, 0)), "Max": LB + lf * 2.5 + Vector((0, 1.3, 0))}
for n, p in BT.items():
    pose(n, T[7], p, face(p, LB))
act("Tyler", "Idle_Talking_Loop", T[7], blend=0, offset=0.3); act("Jake", "Dance_Loop", T[7], blend=0); act("Max", "Interact", T[7], blend=0)
shot(T[7], T[8], LB - lf * 1.1 + Vector((0.3, 0.5, 1.45)), LB - lf * 0.9 + Vector((0.25, 0.4, 1.4)), BT["Tyler"] + Vector((0, 0, 1.1)), BT["Tyler"] + Vector((0, 0, 1.2)), lens=30, fstop=2.8)

# 9 "Then one afternoon, his little sister Mia built a snowman at the bottom of the hill."
for n in ("Tyler", "Jake", "Max"):
    away(n, T[8])
MK = SM + Vector((0.85, 0.05, 0))
pose("Mia", T[8], MK, face(MK, SM)); act("Mia", "Fixing_Kneeling", T[8], blend=0, offset=0.6)
pops = (T[8], T[8] + 1.7, T[8] + 3.3)
for i, b in enumerate(balls):
    key(b, 1, scale=0.001, interp='CONSTANT')
    if i == 0:
        key(b, F(pops[0]) - 1, scale=1.0, interp='CONSTANT')
    else:
        key(b, F(pops[i]), scale=0.001, interp='EASEOUT'); key(b, F(pops[i]) + 8, scale=1.0, interp='CONSTANT')
        burst(f"SnowmanPuff{i}", b.location, pops[i], 60, 0.02, 1.2, SNOWC, life=22, radius=0.25, glow=0.4)
tsplit = T[8] + 2.4
shot(T[8], tsplit, (HILL_X + 2.9, -30.6, 1.25), (HILL_X + 2.5, -30.0, 1.3), (HILL_X - 0.3, -24.0, 1.8), (HILL_X - 0.3, -25.0, 1.2), lens=26, fstop=5.6)
shot(tsplit, T[9], MK + Vector((-0.2, -1.9, 0.55)), MK + Vector((-0.25, -1.45, 0.5)), MK + Vector((-0.45, 0, 0.5)), MK + Vector((-0.45, 0, 0.55)), lens=35, fstop=2.2)

# 10 "At the top, the boys rolled a snowball. Just for fun."  two boys, hands on the ball
BALL_Y0, BALL_Y1, R0, R1, PUSH_D = 19.2, -20.2, 0.75, 2.0, 0.5
T_ROLL, T_BURST = T[9] + 1.45, T[13] + 0.42
PUSHERS = (("Tyler", -26.0), ("Max", 26.0))
C0 = Vector((HILL_X, BALL_Y0, TOP_Z + R0)); C1 = C0 - Vector((0, PUSH_D, 0))
P_END = {}
for n, yw in PUSHERS:
    r0, r1 = pusher_root(n, yw, C0, R0, TOP_Z), pusher_root(n, yw, C1, R0, TOP_Z)
    pose(n, T[9], r0, yw, interp='LINEAR'); pose(n, T_ROLL, r1, yw, interp='EASEOUT')
    P_END[n] = r1 + fwd(yw) * 0.35; pose(n, T_ROLL + 0.5, P_END[n], yw)
    act(n, "Push_Loop", T[9], blend=0, offset=0.4 if n == "Max" else 0.0)
    act(n, "Dance_Loop" if n == "Max" else "Idle_Talking_Loop", T_ROLL + 0.35, blend=0.3)
key(ball, 1, loc=AWAY, scale=R0, interp='CONSTANT')


def ball_state(t):
    if t < T_ROLL:
        return BALL_Y0 - PUSH_D * max(0.0, t - T[9]) / (T_ROLL - T[9]), R0
    q = (t - T_ROLL) / (T_BURST - T_ROLL)
    return BALL_Y0 - PUSH_D - (BALL_Y0 - PUSH_D - BALL_Y1) * q ** 1.6, R0 + (R1 - R0) * q ** 1.2


def ball_at(t):
    y, r = ball_state(t)
    return Vector((HILL_X, y, ground_z(y) + r))


t, rot, prev_y = T[9] - 0.05, 0.0, BALL_Y0
while t <= T_BURST + 0.001:
    y, r = ball_state(t)
    rot += (prev_y - y) / max(r, 0.1); prev_y = y
    key(ball, F(t), loc=Vector((HILL_X, y, ground_z(y) + r)), rot=Euler((rot, 0, 0)), scale=r, interp='LINEAR')
    t += 0.1
key(ball, F(T_BURST) + 1, loc=AWAY, scale=0.001, interp='CONSTANT')
pm = (P_END["Tyler"] + P_END["Max"]) / 2
shot(T[9], T_ROLL + 0.6, (HILL_X + 2.7, BALL_Y0 + 2.9, TOP_Z + 1.2), (HILL_X + 2.4, BALL_Y0 + 2.4, TOP_Z + 1.15),
     (HILL_X, BALL_Y0 + 0.2, TOP_Z + 0.85), (HILL_X, BALL_Y0 - 0.4, TOP_Z + 0.8), lens=34, fstop=4.0)
shot(T_ROLL + 0.6, T[10], pm + Vector((2.0, -3.4, 1.1)), pm + Vector((1.7, -3.0, 1.2)), pm + Vector((0, 0, 1.1)), pm + Vector((0, 0, 1.2)), lens=30, fstop=3.2)

# 11 "It got bigger. And faster. Straight toward Mia."
tm11 = T[10] + 1.86
cy = 1.0
shot(T[10], tm11, (HILL_X + 1.8, cy, hill_z(cy) + 0.5), (HILL_X + 1.9, cy - 0.6, hill_z(cy - 0.6) + 0.45), ball_at(T[10]), ball_at(tm11), lens=28, fstop=4.0, ease='LINEAR')
pose("Mia", tm11, MK, face(MK, (HILL_X, -12)))
act("Mia", "Hit_Chest", tm11 + 0.05, blend=0.1); act("Mia", "Crouch_Idle_Loop", tm11 + 0.35, blend=0.25)
shot(tm11, T[11], MK + Vector((0.9, -1.9, 0.75)), MK + Vector((0.8, -1.7, 0.7)), ball_at(tm11) + Vector((0, 0, 0.4)), ball_at(T[11]) + Vector((0, 0, 0.2)), lens=30, fstop=5.6)

# 12 "Nobody had a spell left."  (Tyler tries; sad fizzle)
for n, yw in PUSHERS:
    pose(n, T[11], P_END[n], 0); act(n, "Idle_Loop", T[11], blend=0, offset=kit.rnd.uniform(0, 1))
cast("Tyler", T[11] + 0.06, T[11] + 0.66, then="Idle_Loop")
burst("Fizzle", P_END["Tyler"] + Vector((0, -0.7, 1.15)), T[11] + 0.71, 18, 0.012, 0.6, (0.4, 0.4, 0.42), life=18, radius=0.08, glow=0.2)
shot(T[11], T[12], pm + Vector((1.0, -3.2, 1.0)), pm + Vector((0.8, -2.6, 1.1)), pm + Vector((0, 0, 1.4)), pm + Vector((0, 0, 1.5)), lens=30, fstop=2.8)

# 13 "Except Leo."  close on his glowing spark, then the sprint
LP = Vector((HILL_X + 1.5, -22.9, 0))
lh = sit_head("Leo", SEAT, along=0.3, yaw_deg=BENCH_YAW) - Vector((0, 0, 0.12))
tsp = T[12] + 0.8
shot(T[12], tsp, lh + lf * 1.4 + Vector((0.2, -0.35, 0.15)), lh + lf * 1.05 + Vector((0.15, -0.25, 0.2)), lh + Vector((0, 0, 0.2)), lh + Vector((0, 0, 0.32)), lens=40, fstop=1.8)
L_START = LB + lf * 0.6
t_arrive = tsp + (L_START - LP).length / max(0.1, speed("Leo", "Sprint_Loop"))
pose("Leo", tsp, L_START, face(L_START, LP), interp='LINEAR'); pose("Leo", t_arrive, LP, face(L_START, LP), interp='EASEOUT')
LY = face(LP, (HILL_X, BALL_Y1))
pose("Leo", t_arrive + 0.15, LP, LY)
act("Leo", "Sprint_Loop", tsp, blend=0)
shot(tsp, T[13], (HILL_X + 6.4, -30.2, 1.3), (HILL_X + 5.6, -29.4, 1.35), (HILL_X + 3.0, -23.0, 1.1), (HILL_X + 1.8, -21.5, 1.6), lens=24, fstop=4.0)

# 14 "He used it."  the spell bursts the snowball into glitter
cast("Leo", T[13] - 0.05, T_BURST - 0.1, t_exit=T_BURST + 0.55, then="Idle_Loop")
burst("LeoBeam", LP + fwd(LY) * 0.55 + Vector((0, 0, 1.0)), T_BURST - 0.1, 220, 0.02, 7.0, GOLD, life=14, gravity=0, radius=0.08, dur=0.12, normal=fwd(LY) + Vector((0, 0, 0.15)), glow=10, rand=0.25)
BP = ball_at(T_BURST)
burst("Glitter", BP, T_BURST, 900, 0.02, 6.0, GOLD, life=90, gravity=0.04, radius=1.4, dur=0.1, glow=9, brown=0.4)
burst("SnowBurst", BP, T_BURST, 600, 0.05, 5.0, SNOWC, life=40, gravity=0.6, radius=1.6, dur=0.1, glow=0.4)
flash("BurstFlash", BP + Vector((0, -1.0, 0.5)), T_BURST, energy=40000, color=(1.0, 0.85, 0.55), decay=1.2, size=2.0)
shot(T[13], T[14], LP + Vector((1.0, -2.3, 0.95)), LP + Vector((0.75, -1.8, 0.9)), BP + Vector((0, 0, 0.2)), BP + Vector((0, 0, 0.5)), lens=26, fstop=5.6)

# 15 "His spark went dark. Forever."
marker_flicker("Leo", T[14] + 0.3, T[14] + 1.1, "lit", "dark")
lh2 = LP + Vector((0, 0, HEIGHT["Leo"] * 0.93)); lfa = fwd(LY)
shot(T[14], T[15], lh2 + lfa * 1.45 + Vector((0.35, 0, 0)), lh2 + lfa * 1.1 + Vector((0.25, 0, 0.1)), lh2 + Vector((0, 0, 0.2)), lh2 + Vector((0, 0, 0.32)), lens=42, fstop=1.8)

# 16 "And the snow fell around them like glitter."
falling("GlitterFall", (LP.x - 0.6, LP.y - 0.8), 9, height=6.5, density=27, flake=0.014, color=GOLD, glow=12, start=T_BURST + 0.25, gravity=0.03, life=260)
M_END = LP + Vector((-0.85, -0.55, 0))
pose("Mia", T[15], MK, face(MK, M_END))
walk_to("Mia", "Jog_Fwd_Loop", T[15] + 0.3, MK, M_END, then="Idle_Talking_Loop", speed_scale=0.8)
pose("Leo", T[15] + 0.6, LP, face(LP, M_END))
mid = (LP + M_END) / 2
shot(T[15], T[16], mid + Vector((2.2, -1.7, 1.15)), mid + Vector((1.8, -1.35, 1.2)), mid + Vector((0, 0, 0.95)), mid + Vector((0, 0, 1.0)), lens=30, fstop=2.8)

# 17 "Some kids spend their magic on themselves. Leo saved his for someone else."
pose("Leo", T[16], sit_root("Leo", SEAT, along=0.3, yaw_deg=BENCH_YAW), BENCH_YAW)
pose("Mia", T[16], sit_root("Mia", SEAT, along=-0.32, yaw_deg=BENCH_YAW), BENCH_YAW)
act("Leo", "Sitting_Talking_Loop", T[16], blend=0); act("Mia", "Sitting_Idle_Loop", T[16], blend=0)
bc = BENCH + lf * 0.1
shot(T[16], T[17], bc + lf * 2.6 + Vector((0.4, -0.5, 1.0)), bc + lf * 6.0 + Vector((1.0, -1.8, 3.0)), bc + Vector((0, 0, 0.85)), bc + Vector((0, 0, 1.4)), lens=32, fstop=5.6)

finish("one_spell")
