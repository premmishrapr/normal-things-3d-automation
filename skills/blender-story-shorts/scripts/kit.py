"""Blender Story Shorts kit: everything a story script needs, so the story file only describes sets and shots.

Usage inside a story script (run with: blender -b --factory-startup -P story.py -- <out_dir> [build|preview|final]):

    import kit
    kit.setup(end_t=49.0, out_dir=OUT, mode=MODE)
    from kit import *                       # F, key, pose, act, shot, marker, burst, ...
    lib = load_library(UAL_GLB, extra=["my_clips/"])   # bundled CC0 pack + your own FBX/GLB clips (Mixamo etc.)
    add_character("Leo", "assets/leo.glb", height=1.45, clips=[...])
    ...sets, props, shots...
    finish()                                 # NLA, interpolation, render settings, save, render

All times are seconds on the voiceover timeline; F(t) converts to frames.
"""
import bpy, sys, os, math, random, glob
from mathutils import Vector, Euler, Matrix
from mathutils.bvhtree import BVHTree
import rig

FPS = 30
END_T = 10.0
MODE = "preview"
OUT = ""
sc = None
rnd = random.Random(7)
INTERP = {}
ARM, BODY, HIP, HEIGHT, HEAD_OFF = {}, {}, {}, {}, {}
SITCAL, PUSHCAL = {}, {}
STRIPS = {}
CLIPS = {}          # clip name -> (action, source armature)
CLIP_ALIASES = {}   # (char_name, requested_clip) -> resolved clip key in CLIPS
SPEED_PER_HIP = {}  # clip name -> ground speed (m/s) per metre of pelvis height
AWAY = Vector((0, 0, -300))
cam = cam_d = target = None
MARKERS = {}


# ------------------------------------------------------------------ setup / timing
ASPECTS = {"9:16": (1080, 1920), "16:9": (1920, 1080), "1:1": (1080, 1080), "4:5": (1080, 1350)}
RES = ASPECTS["9:16"]


def setup(end_t, out_dir, mode="preview", fps=30, seed=7, aspect="9:16", resolution=None):
    """aspect: "9:16" (Shorts/TikTok/Reels, default), "16:9" (YouTube / long-form), "1:1", "4:5".
    resolution=(w, h) overrides the final size (e.g. (3840, 2160) for 4K). Preview renders at half size."""
    global FPS, END_T, MODE, OUT, RES, sc, rnd
    FPS, END_T, MODE, OUT = fps, end_t, mode, os.path.abspath(out_dir)
    if resolution is None and aspect not in ASPECTS:
        raise ValueError("aspect must be one of %s, or pass resolution=(w, h)" % list(ASPECTS))
    RES = tuple(resolution) if resolution else ASPECTS[aspect]
    os.makedirs(OUT, exist_ok=True)
    rnd = random.Random(seed)
    bpy.ops.wm.read_factory_settings(use_empty=True)
    sc = bpy.context.scene
    sc.render.fps = FPS
    sc.frame_start, sc.frame_end = 1, F(END_T)
    _camera_rig()


def F(t):
    return int(round(t * FPS)) + 1


# ------------------------------------------------------------------ import / place / materials
def import_any(path):
    """Import .glb/.gltf/.fbx; returns new objects. Removes glTF bone-shape spheres, switches to Euler rotation."""
    before = set(bpy.data.objects)
    ext = os.path.splitext(path)[1].lower()
    if ext in (".glb", ".gltf"):
        bpy.ops.import_scene.gltf(filepath=path)
    elif ext == ".fbx":
        bpy.ops.import_scene.fbx(filepath=path, automatic_bone_orientation=False)
    else:
        raise ValueError("unsupported file: " + path)
    new = [o for o in bpy.data.objects if o not in before]
    for o in list(new):
        if o.type == 'MESH' and o.parent is None and o.name.startswith("Icosphere") and any(x.type == 'ARMATURE' for x in new):
            new.remove(o); bpy.data.objects.remove(o, do_unlink=True)
    for o in new:
        if o.rotation_mode == 'QUATERNION':
            e = o.rotation_quaternion.to_euler(); o.rotation_mode = 'XYZ'; o.rotation_euler = e
    return new


def bbox(objs):
    pts = [o.matrix_world @ Vector(c) for o in objs if o.type == 'MESH' for c in o.bound_box]
    mn = Vector((min(p.x for p in pts), min(p.y for p in pts), min(p.z for p in pts)))
    mx = Vector((max(p.x for p in pts), max(p.y for p in pts), max(p.z for p in pts)))
    return mn, mx


def place(objs, size, loc, rot_z=0.0, axis="z"):
    """Scale an imported prop so its extent along `axis` (before rotation) is `size` metres, rotate it by rot_z
    radians and stand it on loc. Returns root objects (key/clone these)."""
    roots = [o for o in objs if o.parent is None]
    bpy.context.view_layer.update()
    mn, mx = bbox(objs)
    ext = {"x": mx.x - mn.x, "y": mx.y - mn.y, "z": mx.z - mn.z}[axis]
    s = size / max(1e-6, ext)
    for r in roots:
        r.scale = r.scale * s
        r.rotation_euler.z += rot_z
    bpy.context.view_layer.update()
    mn, mx = bbox(objs)
    c = (mn + mx) / 2
    for r in roots:
        r.location += Vector((loc[0] - c.x, loc[1] - c.y, loc[2] - mn.z))
    return roots


def prop(path, size, loc, rot_deg=0.0, axis="z"):
    objs = import_any(path)
    return objs, place(objs, size, loc, math.radians(rot_deg), axis)


def clone(roots, loc, rot_z=0.0, scale=1.0):
    """Linked duplicate of an imported hierarchy (shares mesh data). rot_z in radians, added to the original."""
    out = []
    for r in roots:
        mp = {}
        for o in [r] + list(r.children_recursive):
            c = o.copy(); sc.collection.objects.link(c); mp[o] = c
        for o, c in mp.items():
            if o.parent in mp:
                c.parent = mp[o.parent]
        c = mp[r]
        c.location = Vector(loc) + (r.location - roots[0].location)
        c.rotation_euler.z = r.rotation_euler.z + rot_z
        c.scale = r.scale * scale
        out.append(c)
    return out


def _ensure_principled(m):
    m.use_nodes = True
    nt = m.node_tree
    b = nt.nodes.get("Principled BSDF") or next((n for n in nt.nodes if n.type == 'BSDF_PRINCIPLED'), None)
    if b is None:
        b = nt.nodes.new("ShaderNodeBsdfPrincipled")
        out = next((n for n in nt.nodes if n.type == 'OUTPUT_MATERIAL'), None) or nt.nodes.new("ShaderNodeOutputMaterial")
        nt.links.new(b.outputs["BSDF"], out.inputs["Surface"])
    return nt, b


def mat(name, color, rough=0.5, emit=None, strength=0.0, alpha=1.0):
    m = bpy.data.materials.new(name)
    m.use_nodes = True
    m.diffuse_color = (color[0], color[1], color[2], alpha)
    m.roughness = rough
    _, b = _ensure_principled(m)
    if "Base Color" in b.inputs:
        b.inputs["Base Color"].default_value = (*color, 1)
    if "Roughness" in b.inputs:
        b.inputs["Roughness"].default_value = rough
    if emit:
        emit_sock = "Emission Color" if "Emission Color" in b.inputs else "Emission"
        if emit_sock in b.inputs:
            b.inputs[emit_sock].default_value = (*emit, 1)
        if "Emission Strength" in b.inputs:
            b.inputs["Emission Strength"].default_value = strength
    if alpha < 1:
        if "Alpha" in b.inputs:
            b.inputs["Alpha"].default_value = alpha
        if hasattr(m, "surface_render_method"):
            m.surface_render_method = "BLENDED"
        elif hasattr(m, "blend_method"):
            m.blend_method = "BLEND"
    return m


def snow_material():
    m = mat("Snow", (0.92, 0.94, 1.0), rough=0.55)
    nt, b = _ensure_principled(m)
    if "Subsurface Weight" in b.inputs:
        b.inputs["Subsurface Weight"].default_value = 0.2
    if "Subsurface Radius" in b.inputs:
        b.inputs["Subsurface Radius"].default_value = (0.6, 0.7, 1.0)
    noise = nt.nodes.new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = 22
    bump = nt.nodes.new("ShaderNodeBump"); bump.inputs["Strength"].default_value = 0.2
    nt.links.new(noise.outputs["Fac"], bump.inputs["Height"]); nt.links.new(bump.outputs["Normal"], b.inputs["Normal"])
    return m


def grass_material():
    m = mat("Grass", (0.18, 0.42, 0.12), rough=0.8)
    nt, b = _ensure_principled(m)
    noise = nt.nodes.new("ShaderNodeTexNoise"); noise.inputs["Scale"].default_value = 8
    ramp = nt.nodes.new("ShaderNodeValToRGB")
    ramp.color_ramp.elements[0].color = (0.12, 0.3, 0.07, 1); ramp.color_ramp.elements[1].color = (0.3, 0.55, 0.16, 1)
    nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"]); nt.links.new(ramp.outputs["Color"], b.inputs["Base Color"])
    return m


def ground(material, size=260, center=(0, 0), flat_spots=(), bumps=0.35):
    """Big ground grid with gentle dunes, kept flat (radius r) around each (x, y, r) in flat_spots."""
    bpy.ops.mesh.primitive_grid_add(x_subdivisions=160, y_subdivisions=160, size=size, location=(center[0], center[1], 0))
    g = bpy.context.object; g.name = "Ground"
    tex = bpy.data.textures.get("dunes") or bpy.data.textures.new("dunes", 'CLOUDS'); tex.noise_scale = 6.0
    if bumps > 0:
        dm = g.modifiers.new("dunes", 'DISPLACE'); dm.texture = tex; dm.strength = bumps; dm.mid_level = 0.6
        vg = g.vertex_groups.new(name="rough")
        for v in g.data.vertices:
            p = Vector((v.co.x + center[0], v.co.y + center[1])); w = 1.0
            for (x, y, r) in flat_spots:
                w = min(w, max(0.0, ((p - Vector((x, y))).length - r) / 8.0))
            vg.add([v.index], w, 'REPLACE')
        dm.vertex_group = "rough"
    g.data.materials.append(material)
    bpy.ops.object.shade_smooth()
    return g


# ------------------------------------------------------------------ sky and light
SKY = {}


def sky(sun_elevation=8, sun_heading=150, strength=0.3, sun_energy=5.0, sun_color=(1.0, 0.72, 0.48), tint=None):
    """Nishita sky + sun + cool fill. Golden hour by default. Returns dict with the nodes you can key
    (SKY['mix'] blends to SKY tint colour, e.g. a purple sky; SKY['bg'] strength)."""
    world = bpy.data.worlds.new("Sky"); sc.world = world
    world.use_nodes = True
    nt = world.node_tree; nt.nodes.clear()
    sk = nt.nodes.new("ShaderNodeTexSky")
    try:
        sk.sky_type = 'NISHITA'
    except Exception:
        pass
    for attr, val in (("sun_elevation", math.radians(sun_elevation)), ("sun_rotation", math.radians(sun_heading + 50)),
                      ("altitude", 100), ("air_density", 1.5), ("dust_density", 2.5), ("sun_intensity", 0.6)):
        if hasattr(sk, attr):
            setattr(sk, attr, val)
    mix = nt.nodes.new("ShaderNodeMix"); mix.data_type = 'RGBA'
    mix.inputs[7].default_value = (*(tint or (0.42, 0.08, 0.85)), 1)
    bg = nt.nodes.new("ShaderNodeBackground"); bg.inputs["Strength"].default_value = strength
    wo = nt.nodes.new("ShaderNodeOutputWorld")
    nt.links.new(sk.outputs[0], mix.inputs[6]); nt.links.new(mix.outputs[2], bg.inputs[0]); nt.links.new(bg.outputs[0], wo.inputs[0])
    sd = bpy.data.lights.new("Sun", 'SUN'); sd.energy = sun_energy; sd.color = sun_color; sd.angle = math.radians(2.5)
    so = bpy.data.objects.new("Sun", sd); sc.collection.objects.link(so)
    so.rotation_euler = (math.radians(90 - sun_elevation), 0, math.radians(sun_heading))
    fd = bpy.data.lights.new("SkyFill", 'SUN'); fd.energy = 0.6; fd.color = (0.6, 0.72, 1.0)
    fo = bpy.data.objects.new("SkyFill", fd); sc.collection.objects.link(fo)
    fo.rotation_euler = (math.radians(30), 0, math.radians(sun_heading - 180))
    SKY.update(mix=mix.inputs[0], bg=bg.inputs["Strength"], sun=sd)
    key_socket(SKY["mix"], 1, 0.0); key_socket(SKY["bg"], 1, strength)
    sd.keyframe_insert("color", frame=1)
    return SKY


def key_socket(sock, f, v):
    if sock is None:
        return
    sock.default_value = v; sock.keyframe_insert("default_value", frame=f)


def point_light(loc, energy=60, color=(1.0, 0.7, 0.4), name="Lamp"):
    ld = bpy.data.lights.new(name, 'POINT'); ld.energy = energy; ld.color = color; ld.shadow_soft_size = 0.3
    lo = bpy.data.objects.new(name, ld); sc.collection.objects.link(lo); lo.location = loc
    return lo


# ------------------------------------------------------------------ keys
def key(o, f, loc=None, rot=None, scale=None, interp='LINEAR'):
    """Key an object at frame f. interp is the interpolation of the segment AFTER this key:
    LINEAR, CONSTANT, EASE (sine in-out), EASEIN, EASEOUT."""
    if o is None or o.name not in bpy.data.objects:
        return
    if loc is not None:
        o.location = loc; o.keyframe_insert("location", frame=f)
    if rot is not None:
        o.rotation_euler = rot; o.keyframe_insert("rotation_euler", frame=f)
    if scale is not None:
        o.scale = scale if hasattr(scale, "__len__") else (scale,) * 3; o.keyframe_insert("scale", frame=f)
    INTERP[(o.name, f)] = interp


def _fcurves(idb):
    ad = idb.animation_data
    if not ad or not ad.action:
        return []
    if hasattr(ad.action, "fcurves"):
        return ad.action.fcurves
    from bpy_extras import anim_utils
    cb = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
    return cb.fcurves if cb else []


def _finalize_interp():
    for c in bpy.data.cameras:
        for fc in _fcurves(c):
            for k in fc.keyframe_points:
                k.interpolation = 'CONSTANT'
    for ld in bpy.data.lights:
        try:
            is_step = bool(ld.get("step")) if hasattr(ld, "get") else False
        except Exception:
            is_step = False
        for fc in _fcurves(ld):
            for k in fc.keyframe_points:
                k.interpolation = 'CONSTANT' if is_step else 'LINEAR'
    for o in bpy.data.objects:
        for fc in _fcurves(o):
            if fc.data_path not in ("location", "rotation_euler", "scale"):
                continue
            for k in fc.keyframe_points:
                ip = INTERP.get((o.name, int(round(k.co.x))), 'CONSTANT')
                if ip == 'EASE':
                    k.interpolation = 'SINE'; k.easing = 'EASE_IN_OUT'
                elif ip == 'EASEOUT':
                    k.interpolation = 'QUAD'; k.easing = 'EASE_OUT'
                elif ip == 'EASEIN':
                    k.interpolation = 'QUAD'; k.easing = 'EASE_IN'
                else:
                    k.interpolation = ip


# ------------------------------------------------------------------ animation library
def _clean_clip_name(raw_name):
    if "|" in raw_name:
        parts = [p.strip() for p in raw_name.split("|") if p.strip()]
        if len(parts) > 1 and parts[-1].lower() in ("armature", "mannequin", "root", "skeleton"):
            return parts[0]
        return parts[-1]
    return raw_name


def resolve_clip(name, char_name=None):
    """Resolve a clip name against CLIPS (or action values), falling back safely to a valid clip."""
    if char_name and (char_name, name) in CLIP_ALIASES:
        return CLIP_ALIASES[(char_name, name)]
    if not CLIPS:
        raise KeyError(f"CLIPS library is empty; cannot resolve clip '{name}'")
    if name in CLIPS:
        return name
    lower = name.lower()
    # Check case-insensitive key, pipe-stripped segment, or underlying action name
    for k, (act_obj, _) in CLIPS.items():
        k_short = _clean_clip_name(k)
        a_raw = act_obj.name[4:] if act_obj.name.startswith("SRC_") else act_obj.name
        a_short = _clean_clip_name(a_raw)
        if lower in (k.lower(), k_short.lower(), a_raw.lower(), a_short.lower()):
            return k
    # Substring match (e.g. 'Idle_Loop' inside 'Armature|Idle_Loop.001')
    for k in CLIPS:
        if lower in k.lower():
            return k
    # Fallback to an idle clip or the first valid clip in CLIPS
    for token in ("idle_loop", "idle", "stand", "tpose"):
        for k in CLIPS:
            if token in k.lower():
                return k
    return next(iter(CLIPS))


def load_library(ual_glb=None, extra=()):
    """Load animation clips. ual_glb: the bundled CC0 Universal Animation Library (in-place version).
    extra: files or folders of .fbx/.glb/.gltf clips (Mixamo 'Without Skin' + 'In Place' works). A file with one
    action becomes a clip named after the file; several actions become '<file>_<action>'."""
    def _register(objs, stem=None):
        arm = next(o for o in objs if o.type == 'ARMATURE')
        for o in objs:
            if o.type == 'MESH':
                bpy.data.objects.remove(o, do_unlink=True)
        arm.hide_render = True   # keep it visible to the depsgraph, or its pose never evaluates
        if arm.animation_data:
            arm.animation_data.action = None
            for tr in list(arm.animation_data.nla_tracks):
                arm.animation_data.nla_tracks.remove(tr)
        acts = [a for a in bpy.data.actions if a not in seen]
        for a in acts:
            seen.add(a)
            if stem is None:
                nm = _clean_clip_name(a.name)
            else:
                nm = stem if len(acts) == 1 else f"{stem}_{_clean_clip_name(a.name)}"
            if nm in CLIPS:
                nm = a.name
            a.name = "SRC_" + nm
            CLIPS[nm] = (a, arm)
    seen = set(bpy.data.actions)
    if ual_glb:
        _register(import_any(ual_glb))
    files = []
    for e in extra:
        if os.path.isdir(e):
            for ext in ("*.fbx", "*.glb", "*.gltf"):
                files += glob.glob(os.path.join(e, ext))
        elif os.path.exists(e):
            files.append(e)
    for fpath in sorted(files):
        _register(import_any(fpath), os.path.splitext(os.path.basename(fpath))[0])
    for nm, (a, arm) in CLIPS.items():
        SPEED_PER_HIP[nm] = _measure_speed(arm, a)
    print("LIBRARY", len(CLIPS), "clips")
    return CLIPS


def _measure_speed(arm, action):
    """Ground speed of a locomotion clip from planted feet, per metre of pelvis height (0 for non-moving clips)."""
    try:
        bm = rig.bone_map(arm)
    except ValueError:
        return 0.0
    if "ball_l" not in bm or "pelvis" not in bm:
        return 0.0
    ad = arm.animation_data or arm.animation_data_create(); ad.action = action
    try:
        if ad.action_slot is None and len(action.slots):
            ad.action_slot = action.slots[0]
    except Exception:
        pass
    f0, f1 = (int(v) for v in action.frame_range)
    mw = arm.matrix_world
    hip_h = (mw @ arm.data.bones[bm["pelvis"]].matrix_local).translation.z
    sp = []
    for side in ("ball_l", "ball_r"):
        pts = []
        for f in range(f0, f1 + 1):
            sc.frame_set(f); pts.append(mw @ arm.pose.bones[bm[side]].matrix.translation)
        zmin = min(p.z for p in pts)
        for a_, b_ in zip(pts, pts[1:]):
            if a_.z < zmin + 0.015 * hip_h / 0.9 and b_.z < zmin + 0.015 * hip_h / 0.9:
                sp.append((Vector((b_.x - a_.x, b_.y - a_.y))).length * FPS)
    sp.sort()
    v = sp[len(sp) // 2] if sp else 0.0
    return v / max(1e-6, hip_h) if v > 0.08 * hip_h else 0.0


def speed(name, clip):
    """World ground speed (m/s) of `clip` on character `name`."""
    rk = resolve_clip(clip, name) if CLIPS else clip
    return SPEED_PER_HIP.get(rk, SPEED_PER_HIP.get(clip, 0.0)) * HIP[name]


# ------------------------------------------------------------------ characters
def add_character(name, path, height, clips):
    """Import a rigged character (.glb from Forge/Meshy, .fbx from Mixamo, ...), retarget `clips` onto it,
    scale it to `height` metres and measure sit/push contact points."""
    objs = import_any(path)
    arm = next(o for o in objs if o.type == 'ARMATURE')
    arm.name = name
    meshes = [o for o in objs if o.type == 'MESH']
    for i, o in enumerate(meshes):
        o.name = name + ("_body" if i == 0 else f"_part{i}")
    if arm.animation_data:
        arm.animation_data.action = None
        for tr in list(arm.animation_data.nla_tracks):
            arm.animation_data.nla_tracks.remove(tr)
    # bake object transforms (FBX imports come rotated 90 deg and scaled 0.01) so we can animate location/rotation
    if arm.rotation_euler[:] != (0, 0, 0) or tuple(arm.scale) != (1, 1, 1):
        act_obj = getattr(bpy.context, "active_object", None) or bpy.context.object
        if act_obj and getattr(act_obj, "mode", "OBJECT") != 'OBJECT':
            try:
                bpy.ops.object.mode_set(mode='OBJECT')
            except Exception:
                pass
        vl = getattr(bpy.context, "view_layer", None)
        if vl is not None and hasattr(vl, "objects"):
            for ob in list(vl.objects):
                try:
                    ob.select_set(False)
                except Exception:
                    pass
        targets = [o for o in [arm] + meshes if o is not None]
        for o in targets:
            try:
                o.select_set(True)
            except Exception:
                pass
        if vl is not None and hasattr(vl, "objects"):
            vl.objects.active = arm
        try:
            if hasattr(bpy.context, "temp_override"):
                with bpy.context.temp_override(
                    object=arm,
                    active_object=arm,
                    selected_objects=targets,
                    selected_editable_objects=targets,
                ):
                    bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
            else:
                bpy.ops.object.transform_apply(location=False, rotation=True, scale=True)
        except Exception as exc:
            print(f"[kit][warn] transform_apply fallback ({exc}); baking scale/rot manually skipped.", flush=True)
    resolved_clips = []
    for c in clips:
        rk = resolve_clip(c)
        if rk != c:
            print(f"[kit] Clip '{c}' not found in CLIPS; falling back to '{rk}'", flush=True)
        CLIP_ALIASES[(name, c)] = rk
        if rk not in resolved_clips:
            resolved_clips.append(rk)
            a, src = CLIPS[rk]
            rig.retarget(src, arm, a, sc, name=f"{name}|{rk}")
    bpy.context.view_layer.update()
    mn, mx = bbox(meshes)
    s = height / max(1e-4, mx.z - mn.z)
    arm.scale = (s, s, s)
    arm.location = (0, 0, 0)
    bpy.context.view_layer.update()
    bm = rig.bone_map(arm)
    ARM[name] = arm; BODY[name] = meshes[0]; HEIGHT[name] = height
    HIP[name] = (arm.matrix_world @ arm.data.bones[bm["pelvis"]].head_local).z
    head_tail = (arm.matrix_world @ arm.data.bones[bm["head"]].tail_local).z
    HEAD_OFF[name] = bbox(meshes)[1].z - head_tail
    STRIPS[name] = []
    _calibrate(name, resolved_clips)
    return arm


def _eval_clip(name, clip, frac):
    rk = resolve_clip(clip, name) if CLIPS else clip
    arm = ARM[name]; a = bpy.data.actions[f"{name}|{rk}"]
    ad = arm.animation_data or arm.animation_data_create(); ad.action = a
    try:
        if ad.action_slot is None and len(a.slots):
            ad.action_slot = a.slots[0]
    except Exception:
        pass
    a0, a1 = a.frame_range
    sc.frame_set(int(round(a0 + frac * (a1 - a0))))
    bpy.context.view_layer.update()


def _calibrate(name, clips):
    arm = ARM[name]; body = BODY[name]; h = HEIGHT[name]; bm = rig.bone_map(arm)
    sit = next((c for c in clips if c.lower().startswith("sitting_idle") or "sit" in c.lower() and "loop" in c.lower()), None)
    if sit:
        _eval_clip(name, clips[0], 0.0); _eval_clip(name, sit, 0.3); _eval_clip(name, sit, 0.3)
        dg = bpy.context.evaluated_depsgraph_get()
        hips = arm.matrix_world @ arm.pose.bones[bm["pelvis"]].head
        head = arm.matrix_world @ arm.pose.bones[bm["head"]].tail
        ev = body.evaluated_get(dg); me = ev.to_mesh()
        pts = [ev.matrix_world @ v.co for v in me.vertices]; ev.to_mesh_clear()
        gi = body.vertex_groups[bm["pelvis"]].index if bm["pelvis"] in body.vertex_groups else -1
        near = [pts[v.index] for v in body.data.vertices if any(g.group == gi and g.weight > 0.2 for g in v.groups) and pts[v.index].z < hips.z]
        if len(near) < 20:
            near = [q for q in pts if math.hypot(q.x - hips.x, q.y - hips.y) < 0.09 * h and q.z < hips.z]
        butt = min(q.z for q in near)
        back = max(q.y for q in near if q.z < butt + 0.06 * h)
        SITCAL[name] = (Vector((hips.x, back, 0)), butt, head.copy())
    push = next((c for c in clips if c.lower().startswith("push")), None)
    if push:
        fs, hs = [], []
        for k in range(10):
            _eval_clip(name, push, k / 10)
            hm = (arm.matrix_world @ arm.pose.bones[bm["hand_l"]].tail + arm.matrix_world @ arm.pose.bones[bm["hand_r"]].tail) / 2
            fs.append(-hm.y); hs.append(hm.z)
        fs.sort(); hs.sort()
        PUSHCAL[name] = (fs[5], hs[5])
    if arm.animation_data:
        arm.animation_data.action = None
    sc.frame_set(1)


# ------------------------------------------------------------------ acting on the timeline
def act(name, clip, t0, t1=None, blend=0.18, offset=0.0, scale=1.0):
    """Play `clip` on `name` from t0 (seconds). Loops (names ending _Loop or extra clips you mark) repeat until
    t1 or the next act(); one-shots hold their last frame. blend = crossfade seconds; offset = start into the clip;
    scale > 1 slows the clip down."""
    STRIPS[name].append((clip, t0, t1, blend, offset, scale))


def _build_nla():
    for name, items in STRIPS.items():
        arm = ARM[name]
        ad = arm.animation_data or arm.animation_data_create()
        items = sorted(items, key=lambda x: x[1])
        for i, (clip, t0, t1, blend, offset, scale) in enumerate(items):
            if t1 is None:
                t1 = items[i + 1][1] if i + 1 < len(items) else END_T
            rk = resolve_clip(clip, name) if CLIPS else clip
            act_name = f"{name}|{rk}"
            if act_name not in bpy.data.actions:
                act_name = next((an for an in bpy.data.actions.keys() if an.startswith(f"{name}|")), None)
                if not act_name:
                    continue
            a = bpy.data.actions[act_name]
            a0, a1 = a.frame_range
            tr = ad.nla_tracks.new(); tr.name = f"{i:02d}_{rk}"
            st = tr.strips.new(rk, F(t0), a)
            st.extrapolation = 'HOLD_FORWARD'
            st.action_frame_start = a0 + offset * FPS
            st.action_frame_end = a1
            st.scale = scale
            if "loop" in rk.lower():
                need = (F(t1) - F(t0) + 12) / scale
                st.repeat = max(1.0, need / max(1.0, a1 - st.action_frame_start))
            if i > 0 and blend > 0:
                st.blend_in = int(blend * FPS)


def pose(name, t, loc, yaw_deg=0.0, pitch_deg=0.0, roll_deg=0.0, interp='CONSTANT'):
    """Place character `name` at time t. yaw 0 faces -Y. interp is how it moves toward its NEXT pose."""
    key(ARM[name], F(t), loc=Vector(loc), rot=Euler((math.radians(pitch_deg), math.radians(roll_deg), math.radians(yaw_deg))), interp=interp)


def away(name, t):
    pose(name, t, AWAY)


def face(frm, to):
    """yaw (deg) that makes a character standing at frm face the point to."""
    return math.degrees(math.atan2(to[0] - frm[0], -(to[1] - frm[1])))


def fwd(yaw_deg):
    a = math.radians(yaw_deg)
    return Vector((math.sin(a), -math.cos(a), 0))


def rot2(v, yaw_deg):
    c, s_ = math.cos(math.radians(yaw_deg)), math.sin(math.radians(yaw_deg))
    return Vector((v.x * c - v.y * s_, v.x * s_ + v.y * c, 0))


def walk_to(name, clip, t0, a, b, then="Idle_Loop", speed_scale=1.0):
    """Move from a to b with a locomotion clip at its measured speed; returns arrival time."""
    a, b = Vector(a), Vector(b)
    v = speed(name, clip) * speed_scale or 1.0
    t1 = t0 + (b - a).length / v
    y = face(a, b)
    pose(name, t0, a, y, interp='LINEAR'); pose(name, t1, b, y)
    act(name, clip, t0, t1, scale=1 / speed_scale)
    if then:
        act(name, then, t1 - 0.1, blend=0.3)
    return t1


def head_pos(name, base, frac=0.93):
    return Vector(base) + Vector((0, 0, HEIGHT[name] * frac))


# ---- contact helpers: seats and pushing
def measure_seat(seat_objs, center, facing_deg):
    """Probe a bench/chair: returns (seat_top_z, back_edge_point). facing_deg = direction the seat faces (yaw)."""
    bpy.context.view_layer.update()
    dg = bpy.context.evaluated_depsgraph_get(); vs, fs = [], []
    for o in [o for o in seat_objs if o.type == 'MESH']:
        e = o.evaluated_get(dg); m_ = e.to_mesh(); base = len(vs)
        vs += [e.matrix_world @ v.co for v in m_.vertices]; fs += [[base + i for i in p.vertices] for p in m_.polygons]
        e.to_mesh_clear()
    bvh = BVHTree.FromPolygons(vs, fs)
    f = fwd(facing_deg); hits = []
    for i in range(-40, 41):
        p = Vector(center) - f * (i * 0.02)
        loc, nrm, _, _ = bvh.ray_cast(Vector((p.x, p.y, 3.0)), Vector((0, 0, -1)))
        if loc is not None and nrm.z > 0.7 and 0.2 < loc.z < 0.9:
            hits.append(loc)
    hits.sort(key=lambda q: q.z)
    top = hits[len(hits) // 2].z
    seat = [q for q in hits if abs(q.z - top) < 0.06]
    back = max(seat, key=lambda q: -(q - Vector(center)).dot(f))
    return top, Vector((back.x, back.y, 0))


def sit_root(name, seat, along=0.0, yaw_deg=0.0):
    """Root position so `name` sits on `seat` (from measure_seat), shifted `along` metres sideways on the bench."""
    top, back = seat
    backv, butt, _ = SITCAL[name]
    side = rot2(Vector((1, 0, 0)), yaw_deg)
    root = back + fwd(yaw_deg) * 0.05 + side * along - rot2(backv, yaw_deg)
    root.z = top - butt + 0.005
    return root


def sit_head(name, seat, along=0.0, yaw_deg=0.0):
    _, _, hd = SITCAL[name]
    return sit_root(name, seat, along, yaw_deg) + rot2(hd, yaw_deg) + Vector((0, 0, hd.z))


def pusher_root(name, yaw_deg, center, radius, ground_z=0.0):
    """Root so `name` (Push clip) has its hands on a ball of `radius` centred at `center`."""
    d_f, h_h = PUSHCAL[name]
    horiz = math.sqrt(max(0.0, radius * radius - (h_h - radius) ** 2))
    return Vector((center[0], center[1], ground_z)) - fwd(yaw_deg) * (horiz + d_f - 0.03)


# ------------------------------------------------------------------ head markers (numbers, sparks, hearts...)
def marker(owner, states, size=None, offset=None, light=None):
    """Something floating above a head. states: {"lit": material, "dark": material} or {"9": text...}.
    Each state is an object; switch with marker_state(). Text states: pass ("text", "9", material)."""
    h = HEIGHT[owner]; size = size or (0.045 * h / 1.45 + 0.012); off = offset if offset is not None else HEAD_OFF[owner] + 0.12 * h / 1.45 + 0.05
    arm = ARM[owner]; hb = rig.bone(arm, "head")
    out = {}
    for st, spec in states.items():
        if isinstance(spec, tuple) and spec[0] == "text":
            cu = bpy.data.curves.new(f"M_{owner}_{st}", 'FONT'); cu.body = spec[1]
            for fp in ("C:/Windows/Fonts/ariblk.ttf", "/System/Library/Fonts/Supplemental/Arial Black.ttf", "/usr/share/fonts/truetype/msttcorefonts/Arial_Black.ttf"):
                if os.path.exists(fp):
                    cu.font = bpy.data.fonts.load(fp, check_existing=True); break
            cu.align_x = 'CENTER'; cu.align_y = 'CENTER'; cu.size = size * 6; cu.extrude = 0.02
            o = bpy.data.objects.new(f"M_{owner}_{st}", cu); sc.collection.objects.link(o)
            o.data.materials.append(spec[2])
            t = o.constraints.new('TRACK_TO'); t.target = cam; t.track_axis = 'TRACK_Z'; t.up_axis = 'UP_Y'
        else:
            bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=3, radius=size, location=(0, 0, 0))
            o = bpy.context.object; o.name = f"M_{owner}_{st}"; o.data.materials.append(spec)
            bpy.ops.object.shade_smooth()
        c = o.constraints.new('COPY_LOCATION'); c.target = arm; c.subtarget = hb; c.head_tail = 1.0; c.use_offset = True
        if o.constraints[0].type == 'TRACK_TO':
            o.constraints.move(1, 0)
        o.location = (0, 0, off)
        out[st] = o
    if light:
        ld = bpy.data.lights.new(f"MarkerLight_{owner}", 'POINT'); ld.color = light; ld.shadow_soft_size = 0.05; ld["step"] = True
        lo = bpy.data.objects.new(f"MarkerLight_{owner}", ld); sc.collection.objects.link(lo)
        c = lo.constraints.new('COPY_LOCATION'); c.target = arm; c.subtarget = hb; c.head_tail = 1.0; c.use_offset = True
        lo.location = (0, 0, off)
        out["_light"] = ld
    MARKERS[owner] = out
    return out


def marker_state(owner, t, state, pop=False, light_on=None):
    f = F(t); m = MARKERS[owner]
    for st, o in m.items():
        if st.startswith("_"):
            continue
        o.hide_render = (st != state); o.keyframe_insert("hide_render", frame=f)
    if "_light" in m:
        lit = light_on if light_on is not None else state in ("lit", "on")
        m["_light"].energy = 6.0 if lit else 0.0; m["_light"].keyframe_insert("energy", frame=f)
    if pop:
        o = m[state]
        key(o, f, scale=1.8, interp='EASEOUT'); key(o, f + 10, scale=1.0, interp='CONSTANT')


def marker_flicker(owner, t0, t1, a, b):
    """Flicker between states a and b, ending on b."""
    t, i = t0, 0
    while t < t1:
        marker_state(owner, t, a if i % 2 else b)
        t += 0.11 * rnd.uniform(0.6, 1.7); i += 1
    marker_state(owner, t1, b, pop=True)


# ------------------------------------------------------------------ effects
def burst(name, loc, t, count, size, speed_, color, life=40, gravity=1.0, radius=0.3, dur=0.15, normal=(0, 0, 1),
          glow=3.0, rand=0.6, brown=0.0):
    """One-off particle burst (sparkles, snow puffs, splashes...). glow = emission strength."""
    bpy.ops.mesh.primitive_circle_add(vertices=16, radius=radius, fill_type='NGON', location=loc)
    em = bpy.context.object; em.name = name
    em.rotation_euler = Vector((0, 0, 1)).rotation_difference(Vector(normal).normalized()).to_euler()
    m_ = mat(name + "M", color, rough=0.4, emit=color, strength=glow)
    ps = em.modifiers.new(name, 'PARTICLE_SYSTEM').particle_system.settings
    ps.count = count; ps.frame_start = F(t); ps.frame_end = max(F(t) + 1, F(t + dur)); ps.lifetime = life
    ps.normal_factor = speed_; ps.factor_random = speed_ * rand; ps.effector_weights.gravity = gravity
    ps.brownian_factor = brown; ps.particle_size = size; ps.size_random = 0.6; ps.render_type = 'OBJECT'
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=1, location=(0, 0, -400))
    blob = bpy.context.object; blob.name = name + "_blob"; blob.data.materials.append(m_)
    ps.instance_object = blob
    em.show_instancer_for_render = False
    return em


def flash(name, loc, t, energy=3000, color=(1.0, 0.8, 0.5), decay=0.6, size=1.0):
    ld = bpy.data.lights.new(name, 'POINT'); ld.color = color; ld.shadow_soft_size = size
    lo = bpy.data.objects.new(name, ld); sc.collection.objects.link(lo); lo.location = loc
    for tt, e in ((0, 0), (t - 0.04, 0), (t + 0.04, energy), (t + decay, 0)):
        ld.energy = e; ld.keyframe_insert("energy", frame=max(1, F(tt)))


def falling(name, center, size, height=16, density=8, flake=0.012, color=(1, 1, 1), glow=1.5, start=None, gravity=0.015, life=500):
    """Snow / glitter / petals falling over a square area. Pre-simulated from 10 s before the start."""
    bpy.ops.mesh.primitive_plane_add(size=size, location=(center[0], center[1], height))
    em = bpy.context.object; em.name = name
    ps = em.modifiers.new(name, 'PARTICLE_SYSTEM').particle_system.settings
    t0 = F(start) if start is not None else -300
    ps.count = int(size * size * density); ps.frame_start = t0; ps.frame_end = F(END_T); ps.lifetime = life
    ps.normal_factor = 0; ps.effector_weights.gravity = gravity
    ps.brownian_factor = 0.15; ps.particle_size = flake; ps.size_random = 0.5; ps.render_type = 'OBJECT'
    bpy.ops.mesh.primitive_ico_sphere_add(subdivisions=1, radius=1, location=(0, 0, -400))
    fl = bpy.context.object; fl.name = name + "_flake"; fl.data.materials.append(mat(name + "M", color, emit=color, strength=glow))
    ps.instance_object = fl
    em.show_instancer_for_render = False
    pc = em.particle_systems[0].point_cache; pc.frame_start = t0; pc.frame_end = F(END_T)
    return em


# ------------------------------------------------------------------ camera
def _camera_rig():
    global cam, cam_d, target
    cam_d = bpy.data.cameras.new("Cam")
    cam = bpy.data.objects.new("Cam", cam_d); sc.collection.objects.link(cam); sc.camera = cam
    target = bpy.data.objects.new("CamTarget", None); sc.collection.objects.link(target)
    trk = cam.constraints.new('TRACK_TO'); trk.target = target; trk.track_axis = 'TRACK_NEGATIVE_Z'; trk.up_axis = 'UP_Y'
    cam_d.dof.use_dof = True; cam_d.dof.focus_object = target; cam_d.dof.aperture_fstop = 2.8
    # fit the sensor to the frame WIDTH for every aspect, so `lens` always means the same horizontal view
    # (otherwise a vertical 9:16 frame only sees a ~25 degree sliver)
    cam_d.sensor_fit = 'HORIZONTAL'; cam_d.sensor_width = 30; cam_d.clip_start = 0.05


def shot(t0, t1, c0, c1, l0, l1, lens=35, fstop=2.8, ease='EASE'):
    """Camera moves c0->c1 while looking from l0->l1 between t0 and t1 (hard cut at t0)."""
    if cam is None or target is None:
        return
    f0 = max(1, F(t0))
    f1 = max(f0 + 1, F(t1) - 1)
    key(cam, f0, loc=Vector(c0), interp=ease); key(cam, f1, loc=Vector(c1), interp='CONSTANT')
    key(target, f0, loc=Vector(l0), interp=ease); key(target, f1, loc=Vector(l1), interp='CONSTANT')
    cam_d.lens = lens; cam_d.keyframe_insert("lens", frame=f0)
    cam_d.dof.aperture_fstop = fstop; cam_d.dof.keyframe_insert("aperture_fstop", frame=f0)


# ------------------------------------------------------------------ finish / render
def finish(name="story", exposure=-0.3, look='AgX - Punchy', glow=True):
    _build_nla()
    _finalize_interp()
    engines = {e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items}
    sc.render.engine = 'BLENDER_EEVEE' if 'BLENDER_EEVEE' in engines else 'BLENDER_EEVEE_NEXT'
    ee = sc.eevee
    sc.view_settings.view_transform = 'AgX'
    sc.view_settings.look = look
    sc.view_settings.exposure = exposure
    try:
        ee.shadow_pool_size = '1024'
    except Exception:
        pass
    w, h = RES
    if MODE == "final":
        sc.render.resolution_x, sc.render.resolution_y = w, h; ee.taa_render_samples = 32
    else:
        sc.render.resolution_x, sc.render.resolution_y = w // 2, h // 2; ee.taa_render_samples = 12
    sc.render.resolution_percentage = 100
    # resumable renders: frames already on disk are skipped, so a crashed or stopped long render continues where it
    # stopped, and several Blender processes can render the same sequence in parallel
    sc.render.use_overwrite = False; sc.render.use_placeholder = True
    sc.render.image_settings.file_format = 'JPEG'; sc.render.image_settings.quality = 92
    sc.render.filepath = os.path.join(OUT, "f_")
    if glow:
        try:
            ng = bpy.data.node_groups.new("Comp", 'CompositorNodeTree'); sc.compositing_node_group = ng
            ng.interface.new_socket("Image", in_out='OUTPUT', socket_type='NodeSocketColor')
            rl = ng.nodes.new('CompositorNodeRLayers'); gl = ng.nodes.new('CompositorNodeGlare'); go = ng.nodes.new('NodeGroupOutput')
            for k, v in (("Type", "Fog Glow"), ("Threshold", 1.2), ("Strength", 0.45), ("Size", 0.55), ("Quality", "Medium")):
                try:
                    gl.inputs[k].default_value = v
                except Exception:
                    pass
            ng.links.new(rl.outputs["Image"], gl.inputs["Image"]); ng.links.new(gl.outputs[0], go.inputs[0])
        except Exception as e:
            print("glow skipped:", e)
    bpy.ops.wm.save_as_mainfile(filepath=os.path.join(OUT, name + ".blend"))
    print("BUILD DONE")
    if MODE in ("preview", "final"):
        # fresh render by default: old frames would be skipped (use_overwrite off). Pass --resume on the command line
        # to continue a stopped render instead; empty placeholder files left by a crash are re-rendered.
        resume = "--resume" in sys.argv
        for fn in os.listdir(OUT):
            fp = os.path.join(OUT, fn)
            if fn.startswith("f_") and (not resume or os.path.getsize(fp) == 0):
                os.remove(fp)
        bpy.ops.render.render(animation=True)
        print("RENDER DONE")
