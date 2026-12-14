"""Skeleton mapping and retargeting between humanoid rigs.

Supported rigs (auto-detected from bone names):
  * "meshy"  - Forge / Meshy auto-rig (Hips, Spine02, Spine01, Spine, neck, Head, LeftArm, ...)
  * "mixamo" - Mixamo (mixamorig:Hips ...; any "mixamorigN:" prefix)
  * "ual"    - Quaternius Universal Animation Library / UE mannequin (pelvis, spine_01, upperarm_l, ...)
  * "rigify_like"/other rigs can be added to CANON below.

Retarget method: per mapped bone, take the source bone's rotation change from its rest pose (armature/world space)
and apply it to the target bone, after aligning the target's rest direction to the source's (absorbs small T-pose /
A-pose differences). Pelvis translation is copied relative to rest and scaled by the pelvis-height ratio. World
matrices are used throughout, so object scale/rotation (e.g. 0.01-scaled Mixamo FBX imports) does not matter.
"""
import bpy
from mathutils import Matrix, Vector

# canonical bone -> {rig: bone name}
CANON = {
    "pelvis":     {"meshy": "Hips",          "mixamo": "Hips",          "ual": "pelvis"},
    "spine1":     {"meshy": "Spine02",       "mixamo": "Spine",         "ual": "spine_01"},
    "spine2":     {"meshy": "Spine01",       "mixamo": "Spine1",        "ual": "spine_02"},
    "spine3":     {"meshy": "Spine",         "mixamo": "Spine2",        "ual": "spine_03"},
    "neck":       {"meshy": "neck",          "mixamo": "Neck",          "ual": "neck_01"},
    "head":       {"meshy": "Head",          "mixamo": "Head",          "ual": "Head"},
    "clavicle_l": {"meshy": "LeftShoulder",  "mixamo": "LeftShoulder",  "ual": "clavicle_l"},
    "upperarm_l": {"meshy": "LeftArm",       "mixamo": "LeftArm",       "ual": "upperarm_l"},
    "lowerarm_l": {"meshy": "LeftForeArm",   "mixamo": "LeftForeArm",   "ual": "lowerarm_l"},
    "hand_l":     {"meshy": "LeftHand",      "mixamo": "LeftHand",      "ual": "hand_l"},
    "clavicle_r": {"meshy": "RightShoulder", "mixamo": "RightShoulder", "ual": "clavicle_r"},
    "upperarm_r": {"meshy": "RightArm",      "mixamo": "RightArm",      "ual": "upperarm_r"},
    "lowerarm_r": {"meshy": "RightForeArm",  "mixamo": "RightForeArm",  "ual": "lowerarm_r"},
    "hand_r":     {"meshy": "RightHand",     "mixamo": "RightHand",     "ual": "hand_r"},
    "thigh_l":    {"meshy": "LeftUpLeg",     "mixamo": "LeftUpLeg",     "ual": "thigh_l"},
    "calf_l":     {"meshy": "LeftLeg",       "mixamo": "LeftLeg",       "ual": "calf_l"},
    "foot_l":     {"meshy": "LeftFoot",      "mixamo": "LeftFoot",      "ual": "foot_l"},
    "ball_l":     {"meshy": "LeftToeBase",   "mixamo": "LeftToeBase",   "ual": "ball_l"},
    "thigh_r":    {"meshy": "RightUpLeg",    "mixamo": "RightUpLeg",    "ual": "thigh_r"},
    "calf_r":     {"meshy": "RightLeg",      "mixamo": "RightLeg",      "ual": "calf_r"},
    "foot_r":     {"meshy": "RightFoot",     "mixamo": "RightFoot",     "ual": "foot_r"},
    "ball_r":     {"meshy": "RightToeBase",  "mixamo": "RightToeBase",  "ual": "ball_r"},
}
ORDER = list(CANON)


def _strip(name):
    """'mixamorig:Hips' / 'mixamorig9:Hips' / 'Armature_Hips' -> 'Hips'"""
    if ":" in name:
        name = name.split(":", 1)[1]
    return name


def detect(arm):
    names = {_strip(b.name) for b in arm.data.bones}
    best, score = None, -1
    for rig in ("meshy", "mixamo", "ual"):
        sc = sum(1 for c in CANON.values() if c[rig] in names)
        if any(b.name.lower().startswith("mixamorig") for b in arm.data.bones) and rig == "mixamo":
            sc += 5
        if sc > score:
            best, score = rig, sc
    if score < 12:
        raise ValueError(f"Unrecognised skeleton on {arm.name}: bones {sorted(names)[:12]}...")
    return best


def bone_map(arm):
    """canonical -> actual bone name on this armature (only bones that exist)."""
    rig = detect(arm)
    actual = {_strip(b.name): b.name for b in arm.data.bones}
    return {c: actual[m[rig]] for c, m in CANON.items() if m[rig] in actual}


def bone(arm, canon):
    return bone_map(arm).get(canon)


def _depth(b):
    d = 0
    while b.parent:
        d += 1; b = b.parent
    return d


def _dir(mat):
    return (mat.to_3x3() @ Vector((0, 1, 0))).normalized()


def retarget(src, tgt, action, scene, name):
    """Bake `action` (playing on armature `src`) onto armature `tgt` as a new action called `name`."""
    smap, tmap = bone_map(src), bone_map(tgt)
    pairs = {tmap[c]: smap[c] for c in ORDER if c in smap and c in tmap}
    root_t = tmap["pelvis"]; root_s = smap["pelvis"]
    ad_s = src.animation_data or src.animation_data_create()
    ad_s.action = action
    try:
        if ad_s.action_slot is None and len(action.slots):
            ad_s.action_slot = action.slots[0]
    except Exception:
        pass
    f0, f1 = (int(round(v)) for v in action.frame_range)
    sw, tw = src.matrix_world, tgt.matrix_world
    twi = tw.inverted()
    tbones = sorted(tgt.data.bones, key=_depth)
    rest_w = {b.name: tw @ b.matrix_local for b in tbones}
    align, srest_q = {}, {}
    for tn, sn in pairs.items():
        srest = sw @ src.data.bones[sn].matrix_local
        srest_q[tn] = srest.to_quaternion()
        align[tn] = _dir(rest_w[tn]).rotation_difference(_dir(srest))
    s_hip_rest = (sw @ src.data.bones[root_s].matrix_local).translation
    hip_ratio = rest_w[root_t].translation.z / max(1e-6, s_hip_rest.z)

    act = bpy.data.actions.new(name)
    act.use_fake_user = True
    ad_t = tgt.animation_data or tgt.animation_data_create()
    prev_action = ad_t.action
    ad_t.action = act
    for pb in tgt.pose.bones:
        pb.rotation_mode = 'QUATERNION'
    prev_q = {}
    for f in range(f0, f1 + 1):
        scene.frame_set(f)
        posed = {}
        for b in tbones:
            parent_pose = posed.get(b.parent.name) if b.parent else None
            chain = (parent_pose @ rest_w[b.parent.name].inverted() @ rest_w[b.name]) if parent_pose is not None else rest_w[b.name]
            if b.name not in pairs:
                posed[b.name] = chain
                continue
            sp = sw @ src.pose.bones[pairs[b.name]].matrix
            delta = sp.to_quaternion() @ srest_q[b.name].inverted()
            rot = delta @ align[b.name] @ rest_w[b.name].to_quaternion()
            pos = rest_w[b.name].translation + (sp.translation - s_hip_rest) * hip_ratio if b.name == root_t else chain.translation
            M = Matrix.LocRotScale(pos, rot, None)
            posed[b.name] = M
            ref = (twi @ chain) if parent_pose is not None else b.matrix_local
            basis = ref.inverted() @ (twi @ M)
            loc, q, _ = basis.decompose()
            if b.name in prev_q:
                q.make_compatible(prev_q[b.name])
            prev_q[b.name] = q
            pb = tgt.pose.bones[b.name]
            pb.rotation_quaternion = q
            pb.keyframe_insert("rotation_quaternion", frame=f - f0, group=b.name)
            if b.name == root_t:
                pb.location = loc
                pb.keyframe_insert("location", frame=f - f0, group=b.name)
    ad_t.action = prev_action
    return act
