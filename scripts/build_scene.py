"""Real 3D Blender stylized PBR scene, character, prop, guarded camera, and chunked EEVEE-Next engine.

Run via:
  blender --background --factory-startup --python scripts/build_scene.py [-- --start-frame 1 --end-frame 96]

Supports rendering all frames or a specific frame/beat range (--start-frame,
--end-frame, --start-beat, --end-beat, --beat-indices, or env vars START_FRAME,
END_FRAME, START_BEAT, END_BEAT, BEAT_INDICES) while keeping full 3D architecture,
neighborhood cars, stylized human character animation (UAL1_Standard.glb),
multi-node procedural PBR textures, automated camera collision guardrails, and
day -> sunset -> night lighting intact. Renders 480x854 @ 24fps via CPU
BLENDER_EEVEE_NEXT into output/frames/f_XXXX.png (+ output/thumbnail.jpg).
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import re
import subprocess
import sys
import traceback
from typing import Any, Callable

import bmesh
import bpy
from mathutils import Matrix, Vector

REPO_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SKILL_DIR = os.path.join(REPO_ROOT, "skills", "blender-story-shorts")
SKILL_SCRIPTS = os.path.join(SKILL_DIR, "scripts")
UAL_GLB = os.path.join(SKILL_DIR, "assets", "animations", "UAL1_Standard.glb")

if SKILL_SCRIPTS not in sys.path:
    sys.path.insert(0, SKILL_SCRIPTS)

import kit  # noqa: E402


# Blender 4.2 LTS compatibility patch for kit._fcurves (slotted actions were added in 4.4+).
def _safe_fcurves(idb):
    if idb is None:
        return []
    try:
        ad = getattr(idb, "animation_data", None)
        if not ad or not ad.action:
            return []
        if hasattr(ad.action, "fcurves"):
            return ad.action.fcurves
        from bpy_extras import anim_utils

        cb = anim_utils.action_get_channelbag_for_slot(ad.action, ad.action_slot)
        return cb.fcurves if cb else []
    except Exception:
        return []


kit._fcurves = _safe_fcurves

FPS = 30
RENDER_W = 540
RENDER_H = 960
MAT_CACHE: dict[str, bpy.types.Material] = {}
EMIT_SOCKETS: dict[str, tuple[bpy.types.NodeSocket, bpy.types.NodeSocket, bpy.types.Material]] = {}
PROP_REVEAL_TIMES: dict[str, float] = {}

# 8 distinct architectural, neighborhood, foliage, vehicle & character style presets.
STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "colonial_cream": {
        "wall_dark": (0.82, 0.75, 0.60), "wall_light": (0.98, 0.94, 0.84),
        "roof_c1": (0.72, 0.17, 0.08), "roof_c2": (0.52, 0.12, 0.06), "roof_m": (0.24, 0.06, 0.03),
        "trim_c1": (0.80, 0.81, 0.79), "trim_c2": (0.89, 0.89, 0.87),
        "brick_c1": (0.64, 0.22, 0.16), "brick_c2": (0.44, 0.16, 0.12),
        "door": (0.78, 0.04, 0.04), "shutter": (0.06, 0.38, 0.76), "garage": (0.90, 0.92, 0.94),
        "grass": ((0.05, 0.34, 0.04), (0.14, 0.54, 0.06), (0.26, 0.64, 0.08)),
        "leaf": ((0.06, 0.42, 0.06), (0.16, 0.64, 0.09)),
        "leaf_alt": ((0.09, 0.48, 0.08), (0.24, 0.68, 0.11)),
        "fence": "picket", "tree_flip": 0,
        "cars": ((0.76, 0.04, 0.04), (0.03, 0.42, 0.72), (0.90, 0.56, 0.03)),
        "neighbors": ((0.92, 0.86, 0.62), (0.54, 0.78, 0.90), (0.80, 0.24, 0.16), (0.92, 0.90, 0.84), (0.84, 0.52, 0.22)),
        "hero_shirt": ((0.05, 0.26, 0.72), (0.10, 0.36, 0.84)),
        "hero_pants": ((0.05, 0.11, 0.26), (0.09, 0.18, 0.40)),
        "hero_shoe": (0.14, 0.20, 0.34), "hero_skin": (0.74, 0.42, 0.26),
        "hero_hair": ((0.035, 0.022, 0.012), (0.08, 0.05, 0.028)),
    },
    "modern_charcoal": {
        "wall_dark": (0.78, 0.80, 0.82), "wall_light": (0.94, 0.95, 0.96),
        "roof_c1": (0.14, 0.16, 0.19), "roof_c2": (0.08, 0.10, 0.12), "roof_m": (0.04, 0.05, 0.06),
        "trim_c1": (0.16, 0.18, 0.21), "trim_c2": (0.24, 0.26, 0.30),
        "brick_c1": (0.28, 0.30, 0.34), "brick_c2": (0.18, 0.20, 0.24),
        "door": (0.96, 0.58, 0.06), "shutter": (0.14, 0.16, 0.20), "garage": (0.20, 0.22, 0.26),
        "grass": ((0.06, 0.30, 0.06), (0.14, 0.46, 0.09), (0.24, 0.56, 0.14)),
        "leaf": ((0.06, 0.36, 0.08), (0.16, 0.54, 0.14)),
        "leaf_alt": ((0.18, 0.48, 0.10), (0.34, 0.64, 0.14)),
        "fence": "modern_slat", "tree_flip": 1,
        "cars": ((0.96, 0.96, 0.98), (0.98, 0.48, 0.04), (0.12, 0.14, 0.18)),
        "neighbors": ((0.84, 0.86, 0.88), (0.30, 0.34, 0.40), (0.92, 0.90, 0.86), (0.58, 0.62, 0.66), (0.76, 0.80, 0.82)),
        "hero_shirt": ((0.08, 0.62, 0.44), (0.14, 0.76, 0.56)),
        "hero_pants": ((0.10, 0.11, 0.14), (0.18, 0.20, 0.24)),
        "hero_shoe": (0.90, 0.46, 0.08), "hero_skin": (0.58, 0.32, 0.18),
        "hero_hair": ((0.02, 0.02, 0.025), (0.05, 0.05, 0.06)),
    },
    "coastal_sage": {
        "wall_dark": (0.50, 0.64, 0.56), "wall_light": (0.64, 0.78, 0.70),
        "roof_c1": (0.28, 0.34, 0.38), "roof_c2": (0.18, 0.22, 0.26), "roof_m": (0.10, 0.12, 0.15),
        "trim_c1": (0.88, 0.90, 0.86), "trim_c2": (0.96, 0.97, 0.94),
        "brick_c1": (0.62, 0.56, 0.48), "brick_c2": (0.48, 0.44, 0.38),
        "door": (0.96, 0.76, 0.10), "shutter": (0.08, 0.34, 0.42), "garage": (0.92, 0.94, 0.92),
        "grass": ((0.08, 0.38, 0.08), (0.16, 0.54, 0.14), (0.30, 0.66, 0.20)),
        "leaf": ((0.08, 0.46, 0.14), (0.20, 0.66, 0.22)),
        "leaf_alt": ((0.14, 0.54, 0.20), (0.28, 0.72, 0.28)),
        "fence": "split_rail", "tree_flip": 0,
        "cars": ((0.10, 0.62, 0.78), (0.94, 0.92, 0.82), (0.92, 0.36, 0.28)),
        "neighbors": ((0.64, 0.80, 0.84), (0.94, 0.88, 0.74), (0.70, 0.82, 0.76), (0.90, 0.92, 0.94), (0.86, 0.76, 0.68)),
        "hero_shirt": ((0.88, 0.26, 0.24), (0.96, 0.40, 0.36)),
        "hero_pants": ((0.18, 0.26, 0.36), (0.28, 0.38, 0.50)),
        "hero_shoe": (0.92, 0.92, 0.90), "hero_skin": (0.80, 0.52, 0.34),
        "hero_hair": ((0.22, 0.14, 0.06), (0.36, 0.24, 0.10)),
    },
    "brick_autumn": {
        "wall_dark": (0.58, 0.20, 0.14), "wall_light": (0.74, 0.28, 0.20),
        "roof_c1": (0.20, 0.16, 0.13), "roof_c2": (0.12, 0.10, 0.08), "roof_m": (0.06, 0.05, 0.04),
        "trim_c1": (0.84, 0.80, 0.72), "trim_c2": (0.94, 0.90, 0.84),
        "brick_c1": (0.54, 0.18, 0.12), "brick_c2": (0.38, 0.12, 0.09),
        "door": (0.08, 0.38, 0.22), "shutter": (0.14, 0.24, 0.18), "garage": (0.84, 0.78, 0.70),
        "grass": ((0.16, 0.30, 0.04), (0.28, 0.42, 0.06), (0.44, 0.52, 0.08)),
        "leaf": ((0.76, 0.26, 0.04), (0.96, 0.48, 0.08)),
        "leaf_alt": ((0.82, 0.56, 0.04), (0.98, 0.74, 0.12)),
        "fence": "split_rail", "tree_flip": 1,
        "cars": ((0.18, 0.36, 0.22), (0.78, 0.18, 0.12), (0.24, 0.26, 0.30)),
        "neighbors": ((0.80, 0.66, 0.48), (0.64, 0.30, 0.22), (0.86, 0.76, 0.56), (0.54, 0.50, 0.46), (0.74, 0.44, 0.24)),
        "hero_shirt": ((0.84, 0.54, 0.06), (0.96, 0.68, 0.12)),
        "hero_pants": ((0.08, 0.12, 0.20), (0.16, 0.22, 0.32)),
        "hero_shoe": (0.36, 0.18, 0.08), "hero_skin": (0.72, 0.44, 0.28),
        "hero_hair": ((0.14, 0.06, 0.03), (0.26, 0.12, 0.05)),
    },
    "craftsman_navy": {
        "wall_dark": (0.12, 0.22, 0.38), "wall_light": (0.20, 0.34, 0.54),
        "roof_c1": (0.32, 0.24, 0.18), "roof_c2": (0.20, 0.15, 0.11), "roof_m": (0.10, 0.08, 0.06),
        "trim_c1": (0.88, 0.88, 0.86), "trim_c2": (0.96, 0.96, 0.94),
        "brick_c1": (0.48, 0.42, 0.36), "brick_c2": (0.34, 0.30, 0.26),
        "door": (0.94, 0.38, 0.08), "shutter": (0.88, 0.88, 0.86), "garage": (0.88, 0.88, 0.86),
        "grass": ((0.04, 0.36, 0.06), (0.12, 0.54, 0.10), (0.24, 0.66, 0.14)),
        "leaf": ((0.05, 0.40, 0.08), (0.14, 0.60, 0.12)),
        "leaf_alt": ((0.08, 0.48, 0.10), (0.22, 0.68, 0.16)),
        "fence": "picket", "tree_flip": 0,
        "cars": ((0.92, 0.72, 0.08), (0.78, 0.80, 0.84), (0.68, 0.10, 0.16)),
        "neighbors": ((0.88, 0.82, 0.72), (0.32, 0.46, 0.64), (0.78, 0.78, 0.74), (0.92, 0.74, 0.54), (0.60, 0.68, 0.60)),
        "hero_shirt": ((0.56, 0.14, 0.68), (0.72, 0.24, 0.82)),
        "hero_pants": ((0.18, 0.16, 0.14), (0.30, 0.26, 0.22)),
        "hero_shoe": (0.16, 0.16, 0.18), "hero_skin": (0.44, 0.24, 0.14),
        "hero_hair": ((0.02, 0.015, 0.015), (0.05, 0.04, 0.03)),
    },
    "desert_stucco": {
        "wall_dark": (0.86, 0.68, 0.50), "wall_light": (0.96, 0.82, 0.66),
        "roof_c1": (0.76, 0.30, 0.12), "roof_c2": (0.58, 0.20, 0.08), "roof_m": (0.34, 0.12, 0.05),
        "trim_c1": (0.68, 0.52, 0.38), "trim_c2": (0.82, 0.66, 0.52),
        "brick_c1": (0.72, 0.44, 0.28), "brick_c2": (0.54, 0.32, 0.20),
        "door": (0.08, 0.54, 0.60), "shutter": (0.08, 0.42, 0.48), "garage": (0.88, 0.78, 0.64),
        "grass": ((0.44, 0.42, 0.18), (0.58, 0.54, 0.24), (0.72, 0.64, 0.32)),
        "leaf": ((0.22, 0.40, 0.16), (0.38, 0.56, 0.24)),
        "leaf_alt": ((0.30, 0.44, 0.18), (0.46, 0.60, 0.28)),
        "fence": "none", "tree_flip": 1,
        "cars": ((0.06, 0.56, 0.64), (0.90, 0.34, 0.14), (0.94, 0.90, 0.82)),
        "neighbors": ((0.92, 0.76, 0.58), (0.88, 0.64, 0.48), (0.96, 0.88, 0.74), (0.80, 0.66, 0.54), (0.94, 0.72, 0.52)),
        "hero_shirt": ((0.06, 0.48, 0.62), (0.12, 0.64, 0.78)),
        "hero_pants": ((0.32, 0.24, 0.16), (0.46, 0.36, 0.24)),
        "hero_shoe": (0.88, 0.36, 0.14), "hero_skin": (0.68, 0.40, 0.24),
        "hero_hair": ((0.03, 0.02, 0.015), (0.08, 0.05, 0.03)),
    },
    "pastel_mint": {
        "wall_dark": (0.58, 0.84, 0.76), "wall_light": (0.74, 0.94, 0.88),
        "roof_c1": (0.50, 0.24, 0.36), "roof_c2": (0.34, 0.16, 0.24), "roof_m": (0.18, 0.08, 0.14),
        "trim_c1": (0.92, 0.92, 0.94), "trim_c2": (0.98, 0.98, 0.99),
        "brick_c1": (0.82, 0.56, 0.58), "brick_c2": (0.68, 0.44, 0.46),
        "door": (0.96, 0.28, 0.44), "shutter": (0.96, 0.68, 0.74), "garage": (0.95, 0.95, 0.96),
        "grass": ((0.08, 0.44, 0.10), (0.18, 0.62, 0.16), (0.32, 0.74, 0.24)),
        "leaf": ((0.88, 0.42, 0.58), (0.98, 0.64, 0.76)),
        "leaf_alt": ((0.12, 0.54, 0.18), (0.28, 0.72, 0.26)),
        "fence": "picket", "tree_flip": 1,
        "cars": ((0.96, 0.34, 0.56), (0.98, 0.82, 0.18), (0.26, 0.62, 0.96)),
        "neighbors": ((0.98, 0.84, 0.74), (0.76, 0.86, 0.98), (0.98, 0.94, 0.68), (0.94, 0.78, 0.90), (0.78, 0.92, 0.82)),
        "hero_shirt": ((0.94, 0.22, 0.42), (0.98, 0.36, 0.54)),
        "hero_pants": ((0.08, 0.16, 0.32), (0.14, 0.26, 0.46)),
        "hero_shoe": (0.96, 0.78, 0.14), "hero_skin": (0.82, 0.56, 0.38),
        "hero_hair": ((0.08, 0.05, 0.03), (0.16, 0.10, 0.06)),
    },
    "emerald_cabin": {
        "wall_dark": (0.40, 0.24, 0.12), "wall_light": (0.58, 0.36, 0.18),
        "roof_c1": (0.08, 0.30, 0.18), "roof_c2": (0.04, 0.18, 0.11), "roof_m": (0.02, 0.10, 0.06),
        "trim_c1": (0.72, 0.64, 0.52), "trim_c2": (0.84, 0.76, 0.64),
        "brick_c1": (0.42, 0.38, 0.34), "brick_c2": (0.28, 0.26, 0.24),
        "door": (0.88, 0.16, 0.10), "shutter": (0.08, 0.32, 0.18), "garage": (0.50, 0.30, 0.16),
        "grass": ((0.03, 0.28, 0.05), (0.10, 0.44, 0.08), (0.20, 0.56, 0.12)),
        "leaf": ((0.03, 0.28, 0.08), (0.08, 0.46, 0.12)),
        "leaf_alt": ((0.05, 0.36, 0.06), (0.16, 0.54, 0.10)),
        "fence": "split_rail", "tree_flip": 1,
        "cars": ((0.16, 0.38, 0.18), (0.86, 0.38, 0.06), (0.62, 0.64, 0.68)),
        "neighbors": ((0.56, 0.38, 0.22), (0.46, 0.52, 0.42), (0.68, 0.48, 0.30), (0.54, 0.44, 0.36), (0.42, 0.34, 0.24)),
        "hero_shirt": ((0.76, 0.14, 0.10), (0.90, 0.24, 0.16)),
        "hero_pants": ((0.08, 0.10, 0.14), (0.14, 0.18, 0.24)),
        "hero_shoe": (0.28, 0.16, 0.08), "hero_skin": (0.76, 0.46, 0.30),
        "hero_hair": ((0.16, 0.08, 0.03), (0.28, 0.16, 0.06)),
    },
}

LIGHTING_MOODS: dict[str, dict[str, Any]] = {
    "crisp_morning": {
        "horizon": (0.52, 0.84, 1.00), "zenith": (0.08, 0.36, 0.94),
        "bg_strength": 0.90, "sun_rot": (math.radians(38), math.radians(-18), math.radians(48)),
        "sun_energy": 5.2, "sun_color": (1.00, 0.97, 0.88),
        "fill_energy": 105.0, "fill_color": (0.68, 0.88, 1.00),
        "orb_loc": (14.0, 36.0, 17.5), "orb_color": (1.00, 0.96, 0.72),
    },
    "bright_noon": {
        "horizon": (0.28, 0.70, 1.00), "zenith": (0.02, 0.22, 0.88),
        "bg_strength": 0.84, "sun_rot": (math.radians(48), math.radians(18), math.radians(-32)),
        "sun_energy": 5.4, "sun_color": (1.00, 0.95, 0.84),
        "fill_energy": 95.0, "fill_color": (0.58, 0.82, 1.00),
        "orb_loc": (-13.0, 36.0, 20.0), "orb_color": (1.00, 0.94, 0.56),
    },
    "golden_afternoon": {
        "horizon": (1.00, 0.70, 0.34), "zenith": (0.08, 0.28, 0.82),
        "bg_strength": 0.86, "sun_rot": (math.radians(56), math.radians(24), math.radians(-58)),
        "sun_energy": 5.0, "sun_color": (1.00, 0.84, 0.56),
        "fill_energy": 92.0, "fill_color": (0.76, 0.84, 1.00),
        "orb_loc": (-16.0, 34.0, 15.0), "orb_color": (1.00, 0.76, 0.36),
    },
    "warm_sunset": {
        "horizon": (1.00, 0.46, 0.20), "zenith": (0.14, 0.20, 0.68),
        "bg_strength": 0.82, "sun_rot": (math.radians(62), math.radians(14), math.radians(-40)),
        "sun_energy": 4.5, "sun_color": (1.00, 0.74, 0.42),
        "fill_energy": 100.0, "fill_color": (0.80, 0.76, 0.98),
        "orb_loc": (-6.0, 36.0, 13.8), "orb_color": (1.00, 0.56, 0.24),
    },
}

ACTIVE_STYLE: dict[str, Any] = dict(STYLE_PRESETS["colonial_cream"])
ACTIVE_MOOD: str = "bright_noon"
ACTIVE_CAM_MIRROR: int = 1
ACTIVE_CAM_VARIANT: int = 0
ACTIVE_SEED: int = 0


def resolve_episode_visuals(script: dict[str, Any]) -> None:
    """Apply deterministic per-video house/neighborhood/lighting/camera identity from script.json."""
    global ACTIVE_STYLE, ACTIVE_MOOD, ACTIVE_CAM_MIRROR, ACTIVE_CAM_VARIANT, ACTIVE_SEED
    sr_no = str(script.get("sr_no", "") or "").strip()
    topic = str(script.get("topic", "") or "").strip()
    digest = hashlib.sha256(f"{sr_no}|{topic.lower()}".encode("utf-8")).digest()
    ACTIVE_SEED = int(script.get("variation_seed") or int.from_bytes(digest[:4], "big"))
    style_keys = tuple(STYLE_PRESETS.keys())
    style_name = str(script.get("visual_style") or style_keys[digest[4] % len(style_keys)])
    if style_name not in STYLE_PRESETS:
        style_name = style_keys[digest[4] % len(style_keys)]
    ACTIVE_STYLE = dict(STYLE_PRESETS[style_name])

    mood_keys = tuple(LIGHTING_MOODS.keys())
    mood_name = str(script.get("lighting_mood") or mood_keys[digest[5] % len(mood_keys)])
    ACTIVE_MOOD = mood_name if mood_name in LIGHTING_MOODS else "bright_noon"

    raw_mirror = script.get("camera_mirror")
    ACTIVE_CAM_MIRROR = -1 if raw_mirror == -1 else (1 if raw_mirror == 1 else (1 if digest[7] % 2 == 0 else -1))
    raw_var = script.get("camera_variant")
    ACTIVE_CAM_VARIANT = int(raw_var) % 3 if isinstance(raw_var, int) else (digest[8] % 3)
    print(
        f"[blender] Visual identity: style='{style_name}', mood='{ACTIVE_MOOD}', "
        f"fence='{ACTIVE_STYLE['fence']}', cam_mirror={ACTIVE_CAM_MIRROR}, cam_variant={ACTIVE_CAM_VARIANT}",
        flush=True,
    )


# ------------------------------------------------------------------ Headless & Blender 4.2 Safety Guards
def _obj_alive(obj: bpy.types.Object | None) -> bool:
    if obj is None:
        return False
    try:
        return obj.name in bpy.data.objects
    except ReferenceError:
        return False


def _safe_key(obj: bpy.types.Object | None, frame: int, **kwargs: Any) -> None:
    if not _obj_alive(obj):
        return
    try:
        kit.key(obj, max(1, int(frame)), **kwargs)
    except Exception as exc:
        print(f"[blender][warn] key failed on {getattr(obj, 'name', '?')}@{frame}: {exc}", flush=True)


def _safe_key_socket(sock: bpy.types.NodeSocket | None, frame: int, val: Any) -> None:
    if sock is None:
        return
    try:
        kit.key_socket(sock, max(1, int(frame)), val)
    except Exception as exc:
        print(f"[blender][warn] key_socket failed on {getattr(sock, 'name', '?')}@{frame}: {exc}", flush=True)


def _sock_in(node: bpy.types.Node | None, *names: str, fallback_idx: int | None = None) -> bpy.types.NodeSocket | None:
    if node is None:
        return None
    for nm in names:
        if nm in node.inputs:
            return node.inputs[nm]
    if fallback_idx is not None and 0 <= fallback_idx < len(node.inputs):
        return node.inputs[fallback_idx]
    return None


def _sock_out(node: bpy.types.Node | None, *names: str, fallback_idx: int | None = None) -> bpy.types.NodeSocket | None:
    if node is None:
        return None
    for nm in names:
        if nm in node.outputs:
            return node.outputs[nm]
    if fallback_idx is not None and 0 <= fallback_idx < len(node.outputs):
        return node.outputs[fallback_idx]
    return None


def _safe_set_input(node: bpy.types.Node | None, val: Any, *names: str, fallback_idx: int | None = None) -> None:
    sock = _sock_in(node, *names, fallback_idx=fallback_idx)
    if sock is not None:
        try:
            sock.default_value = val
        except Exception:
            pass


def _safe_link(nt: bpy.types.NodeTree | None, out_sock: bpy.types.NodeSocket | None, in_sock: bpy.types.NodeSocket | None) -> None:
    if nt is None or out_sock is None or in_sock is None:
        return
    try:
        nt.links.new(out_sock, in_sock)
    except Exception:
        pass


def _mix_rgba_sockets(
    mix_node: bpy.types.Node,
) -> tuple[bpy.types.NodeSocket | None, bpy.types.NodeSocket | None, bpy.types.NodeSocket | None, bpy.types.NodeSocket | None]:
    fac_in = _sock_in(mix_node, "Factor", fallback_idx=0)
    rgba_ins = [s for s in mix_node.inputs if s.type == "RGBA"]
    a_in = rgba_ins[0] if len(rgba_ins) >= 1 else _sock_in(mix_node, "A", fallback_idx=6)
    b_in = rgba_ins[1] if len(rgba_ins) >= 2 else _sock_in(mix_node, "B", fallback_idx=7)
    rgba_outs = [s for s in mix_node.outputs if s.type == "RGBA"]
    res_out = rgba_outs[0] if rgba_outs else _sock_out(mix_node, "Result", fallback_idx=2)
    return fac_in, a_in, b_in, res_out


# ------------------------------------------------------------------ Multi-Node Procedural PBR Shaders
def pmat(
    name: str,
    color: tuple[float, float, float],
    rough: float = 0.50,
    metallic: float = 0.0,
    emit: tuple[float, float, float] | None = None,
    strength: float = 0.0,
    alpha: float = 1.0,
    specular: float = 0.5,
    ior: float = 1.45,
    reuse: bool = True,
) -> bpy.types.Material:
    """Create/fetch a Principled BSDF PBR material synced with Viewport display & Blender 4.2 alpha."""
    if reuse and name in MAT_CACHE:
        return MAT_CACHE[name]
    m = kit.mat(name, color, rough=rough, emit=emit, strength=strength, alpha=alpha)
    if hasattr(m, "diffuse_color"):
        m.diffuse_color = (color[0], color[1], color[2], alpha)
    if hasattr(m, "roughness"):
        m.roughness = rough
    if hasattr(m, "metallic"):
        m.metallic = metallic
    _, bsdf = kit._ensure_principled(m)
    _safe_set_input(bsdf, (*color, 1.0), "Base Color")
    _safe_set_input(bsdf, rough, "Roughness")
    _safe_set_input(bsdf, metallic, "Metallic")
    _safe_set_input(bsdf, specular, "Specular IOR Level", "Specular")
    _safe_set_input(bsdf, ior, "IOR")
    if emit is not None:
        _safe_set_input(bsdf, (*emit, 1.0), "Emission Color", "Emission")
        _safe_set_input(bsdf, strength, "Emission Strength")
    if alpha < 1.0:
        _safe_set_input(bsdf, alpha, "Alpha")
        if hasattr(m, "surface_render_method"):
            m.surface_render_method = "BLENDED"
        elif hasattr(m, "blend_method"):
            m.blend_method = "BLEND"
    if reuse:
        MAT_CACHE[name] = m
    return m


def _mapping_vec(
    nt: bpy.types.NodeTree,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.NodeSocket | None:
    tc = nt.nodes.new("ShaderNodeTexCoord")
    mp = nt.nodes.new("ShaderNodeMapping")
    _safe_set_input(mp, scale, "Scale")
    _safe_set_input(mp, rot, "Rotation")
    _safe_link(nt, _sock_out(tc, "Object", "Generated", fallback_idx=3), _sock_in(mp, "Vector", fallback_idx=0))
    return _sock_out(mp, "Vector", fallback_idx=0)


def _apply_pbr_nodes(mat: bpy.types.Material, builder_fn: Callable[[bpy.types.NodeTree, bpy.types.Node], None]) -> None:
    """Safely wire procedural PBR shader nodes, falling back to solid Principled color on any node quirk."""
    try:
        nt, bsdf = kit._ensure_principled(mat)
        builder_fn(nt, bsdf)
    except Exception as exc:
        print(f"[blender][warn] Procedural shader fallback on '{getattr(mat, 'name', '?')}': {exc}", flush=True)


def make_siding_pbr() -> bpy.types.Material:
    """Horizontal wood clapboard siding (Wave bands + wood grain Noise + ColorRamp + Bump)."""
    if "HouseWall" in MAT_CACHE:
        return MAT_CACHE["HouseWall"]
    w0, w1 = ACTIVE_STYLE["wall_dark"], ACTIVE_STYLE["wall_light"]
    m = pmat("HouseWall", w1, rough=0.55, specular=0.35, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(1.0, 1.0, 1.0))

        wave = nt.nodes.new("ShaderNodeTexWave")
        wave.wave_type = "BANDS"
        wave.bands_direction = "Z"
        wave.wave_profile = "SAW"
        wave.inputs["Scale"].default_value = 4.2
        wave.inputs["Distortion"].default_value = 0.25

        grain_vec = _mapping_vec(nt, scale=(1.5, 1.5, 14.0))
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 6.0
        noise.inputs["Detail"].default_value = 4.0

        comb = nt.nodes.new("ShaderNodeMath")
        comb.operation = "MULTIPLY_ADD"
        comb.inputs[1].default_value = 0.25
        nt.links.new(vec, wave.inputs["Vector"])
        nt.links.new(grain_vec, noise.inputs["Vector"])
        nt.links.new(noise.outputs["Fac"], comb.inputs[0])
        nt.links.new(wave.outputs["Fac"], comb.inputs[2])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.15
        ramp.color_ramp.elements[0].color = (*w0, 1.0)
        ramp.color_ramp.elements[1].position = 0.88
        ramp.color_ramp.elements[1].color = (*w1, 1.0)
        nt.links.new(comb.outputs["Value"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        r_map = nt.nodes.new("ShaderNodeMapRange")
        r_map.inputs["To Min"].default_value = 0.48
        r_map.inputs["To Max"].default_value = 0.66
        nt.links.new(noise.outputs["Fac"], r_map.inputs["Value"])
        nt.links.new(r_map.outputs["Result"], bsdf.inputs["Roughness"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.28
        bump.inputs["Distance"].default_value = 0.025
        nt.links.new(comb.outputs["Value"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE["HouseWall"] = m
    return m


def make_roof_tiles_pbr() -> bpy.types.Material:
    """Overlapping terracotta/slate roof tiles (Brick staggered rows + roughness/bump)."""
    if "HouseRoof" in MAT_CACHE:
        return MAT_CACHE["HouseRoof"]
    rc1, rc2, rm = ACTIVE_STYLE["roof_c1"], ACTIVE_STYLE["roof_c2"], ACTIVE_STYLE["roof_m"]
    m = pmat("HouseRoof", rc1, rough=0.48, specular=0.38, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(1.0, 1.0, 1.0), rot=(math.radians(32), 0.0, 0.0))

        brick = nt.nodes.new("ShaderNodeTexBrick")
        brick.offset = 0.5
        brick.inputs["Color1"].default_value = (*rc1, 1.0)
        brick.inputs["Color2"].default_value = (*rc2, 1.0)
        brick.inputs["Mortar"].default_value = (*rm, 1.0)
        brick.inputs["Scale"].default_value = 5.5
        brick.inputs["Mortar Size"].default_value = 0.03
        brick.inputs["Brick Width"].default_value = 0.45
        brick.inputs["Row Height"].default_value = 0.24
        nt.links.new(vec, brick.inputs["Vector"])

        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 10.0
        nt.links.new(vec, noise.inputs["Vector"])

        r_map = nt.nodes.new("ShaderNodeMapRange")
        r_map.inputs["To Min"].default_value = 0.42
        r_map.inputs["To Max"].default_value = 0.65
        nt.links.new(noise.outputs["Fac"], r_map.inputs["Value"])
        nt.links.new(r_map.outputs["Result"], bsdf.inputs["Roughness"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.28
        bump.inputs["Distance"].default_value = 0.025
        nt.links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(brick.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE["HouseRoof"] = m
    return m


def make_cedar_pbr() -> bpy.types.Material:
    """Warm natural cedar wood grain (Wave + stretched Noise + ColorRamp + Bump)."""
    if "CedarWood" in MAT_CACHE:
        return MAT_CACHE["CedarWood"]
    m = pmat("CedarWood", (0.62, 0.36, 0.18), rough=0.58, specular=0.32, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(1.4, 9.0, 1.6))

        wave = nt.nodes.new("ShaderNodeTexWave")
        wave.wave_type = "RINGS"
        wave.inputs["Scale"].default_value = 3.2
        wave.inputs["Distortion"].default_value = 4.5
        wave.inputs["Detail"].default_value = 3.0
        nt.links.new(vec, wave.inputs["Vector"])

        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 12.0
        nt.links.new(vec, noise.inputs["Vector"])

        comb = nt.nodes.new("ShaderNodeMath")
        comb.operation = "MULTIPLY_ADD"
        comb.inputs[1].default_value = 0.30
        nt.links.new(noise.outputs["Fac"], comb.inputs[0])
        nt.links.new(wave.outputs["Fac"], comb.inputs[2])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.20
        ramp.color_ramp.elements[0].color = (0.44, 0.23, 0.11, 1.0)
        ramp.color_ramp.elements[1].position = 0.85
        ramp.color_ramp.elements[1].color = (0.72, 0.44, 0.23, 1.0)
        nt.links.new(comb.outputs["Value"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.20
        bump.inputs["Distance"].default_value = 0.015
        nt.links.new(comb.outputs["Value"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE["CedarWood"] = m
    return m


def make_painted_trim_pbr() -> bpy.types.Material:
    """Crisp painted trim with subtle brush noise & bump."""
    if "HouseTrim" in MAT_CACHE:
        return MAT_CACHE["HouseTrim"]
    t1, t2 = ACTIVE_STYLE["trim_c1"], ACTIVE_STYLE["trim_c2"]
    m = pmat("HouseTrim", t2, rough=0.34, specular=0.45, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(8.0, 8.0, 8.0))
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 6.0
        nt.links.new(vec, noise.inputs["Vector"])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*t1, 1.0)
        ramp.color_ramp.elements[1].color = (*t2, 1.0)
        nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.06
        bump.inputs["Distance"].default_value = 0.008
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE["HouseTrim"] = m
    return m


def make_fabric_pbr(
    name: str,
    c_dark: tuple[float, float, float],
    c_light: tuple[float, float, float],
    rough: float = 0.72,
    scale: float = 28.0,
) -> bpy.types.Material:
    """Woven cloth / denim / fabric PBR material with soft weave micro-bump."""
    if name in MAT_CACHE:
        return MAT_CACHE[name]
    mid = tuple((a + b) * 0.5 for a, b in zip(c_dark, c_light))
    m = pmat(name, mid, rough=rough, specular=0.28, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(scale, scale, scale))
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 4.5
        noise.inputs["Detail"].default_value = 4.0
        nt.links.new(vec, noise.inputs["Vector"])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.25
        ramp.color_ramp.elements[0].color = (*c_dark, 1.0)
        ramp.color_ramp.elements[1].position = 0.75
        ramp.color_ramp.elements[1].color = (*c_light, 1.0)
        nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.14
        bump.inputs["Distance"].default_value = 0.008
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE[name] = m
    return m


def make_brick_pbr() -> bpy.types.Material:
    """Rich stylized brick PBR material with mortar bump for chimney and plinth."""
    if "HouseBrick" in MAT_CACHE:
        return MAT_CACHE["HouseBrick"]
    bc1, bc2 = ACTIVE_STYLE["brick_c1"], ACTIVE_STYLE["brick_c2"]
    m = pmat("HouseBrick", bc1, rough=0.76, specular=0.25, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(1.0, 1.0, 1.0))
        brick = nt.nodes.new("ShaderNodeTexBrick")
        brick.inputs["Color1"].default_value = (*bc1, 1.0)
        brick.inputs["Color2"].default_value = (*bc2, 1.0)
        brick.inputs["Mortar"].default_value = (0.76, 0.72, 0.66, 1.0)
        brick.inputs["Scale"].default_value = 4.5
        brick.inputs["Mortar Size"].default_value = 0.03
        nt.links.new(vec, brick.inputs["Vector"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.22
        bump.inputs["Distance"].default_value = 0.02
        nt.links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(brick.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE["HouseBrick"] = m
    return m


def make_grass_pbr() -> bpy.types.Material:
    """Multi-tone lush grass blending palette greens/golds with micro blade bump."""
    if "EnvGrass" in MAT_CACHE:
        return MAT_CACHE["EnvGrass"]
    g0, g1, g2 = ACTIVE_STYLE["grass"]
    m = pmat("EnvGrass", g1, rough=0.82, specular=0.18, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec_patch = _mapping_vec(nt, scale=(0.28, 0.28, 0.28))
        vec_blade = _mapping_vec(nt, scale=(4.5, 4.5, 4.5))

        patch_n = nt.nodes.new("ShaderNodeTexNoise")
        patch_n.inputs["Scale"].default_value = 3.5
        patch_n.inputs["Detail"].default_value = 4.0
        nt.links.new(vec_patch, patch_n.inputs["Vector"])

        blade_n = nt.nodes.new("ShaderNodeTexNoise")
        blade_n.inputs["Scale"].default_value = 18.0
        blade_n.inputs["Detail"].default_value = 4.0
        nt.links.new(vec_blade, blade_n.inputs["Vector"])

        mix_n = nt.nodes.new("ShaderNodeMath")
        mix_n.operation = "MULTIPLY_ADD"
        mix_n.inputs[1].default_value = 0.35
        nt.links.new(blade_n.outputs["Fac"], mix_n.inputs[0])
        nt.links.new(patch_n.outputs["Fac"], mix_n.inputs[2])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.25
        ramp.color_ramp.elements[0].color = (*g0, 1.0)
        mid_stop = ramp.color_ramp.elements.new(0.55)
        mid_stop.color = (*g1, 1.0)
        ramp.color_ramp.elements[2].position = 0.85
        ramp.color_ramp.elements[2].color = (*g2, 1.0)
        nt.links.new(mix_n.outputs["Value"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.16
        bump.inputs["Distance"].default_value = 0.02
        nt.links.new(blade_n.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE["EnvGrass"] = m
    return m


def make_foliage_pbr(name: str, c_dark: tuple[float, float, float], c_light: tuple[float, float, float]) -> bpy.types.Material:
    """Layered foliage PBR with Voronoi leaf clusters + Noise bump."""
    if name in MAT_CACHE:
        return MAT_CACHE[name]
    m = pmat(name, c_light, rough=0.72, specular=0.22, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(2.5, 2.5, 2.5))
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.feature = "F1"
        vor.inputs["Scale"].default_value = 6.0
        nt.links.new(vec, vor.inputs["Vector"])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (*c_dark, 1.0)
        ramp.color_ramp.elements[1].color = (*c_light, 1.0)
        nt.links.new(vor.outputs["Distance"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.22
        bump.inputs["Distance"].default_value = 0.03
        nt.links.new(vor.outputs["Distance"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE[name] = m
    return m


def make_asphalt_pbr() -> bpy.types.Material:
    """Textured dark asphalt (Voronoi aggregate + fine Noise bump, Roughness 0.78)."""
    if "EnvRoad" in MAT_CACHE:
        return MAT_CACHE["EnvRoad"]
    m = pmat("EnvRoad", (0.12, 0.13, 0.15), rough=0.78, specular=0.28, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(3.0, 3.0, 3.0))

        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.feature = "F1"
        vor.inputs["Scale"].default_value = 28.0
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 14.0
        nt.links.new(vec, vor.inputs["Vector"])
        nt.links.new(vec, noise.inputs["Vector"])

        comb = nt.nodes.new("ShaderNodeMath")
        comb.operation = "MULTIPLY_ADD"
        comb.inputs[1].default_value = 0.45
        nt.links.new(vor.outputs["Distance"], comb.inputs[0])
        nt.links.new(noise.outputs["Fac"], comb.inputs[2])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].color = (0.08, 0.09, 0.11, 1.0)
        ramp.color_ramp.elements[1].color = (0.16, 0.17, 0.20, 1.0)
        nt.links.new(comb.outputs["Value"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.24
        bump.inputs["Distance"].default_value = 0.015
        nt.links.new(comb.outputs["Value"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE["EnvRoad"] = m
    return m


def make_sidewalk_pbr(name: str = "EnvConcrete") -> bpy.types.Material:
    """Brushed concrete sidewalk/driveway slabs with Brick expansion joints & speckle bump."""
    if name in MAT_CACHE:
        return MAT_CACHE[name]
    m = pmat(name, (0.76, 0.75, 0.72), rough=0.74, specular=0.25, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(1.0, 1.0, 1.0))

        brick = nt.nodes.new("ShaderNodeTexBrick")
        brick.offset = 0.0
        brick.inputs["Color1"].default_value = (0.76, 0.75, 0.72, 1.0)
        brick.inputs["Color2"].default_value = (0.70, 0.69, 0.66, 1.0)
        brick.inputs["Mortar"].default_value = (0.42, 0.42, 0.40, 1.0)
        brick.inputs["Scale"].default_value = 1.6
        brick.inputs["Mortar Size"].default_value = 0.018
        brick.inputs["Brick Width"].default_value = 1.6
        brick.inputs["Row Height"].default_value = 1.6
        nt.links.new(vec, brick.inputs["Vector"])

        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 26.0
        nt.links.new(vec, noise.inputs["Vector"])

        comb = nt.nodes.new("ShaderNodeMath")
        comb.operation = "MULTIPLY_ADD"
        comb.inputs[1].default_value = 0.25
        nt.links.new(noise.outputs["Fac"], comb.inputs[0])
        nt.links.new(brick.outputs["Fac"], comb.inputs[2])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.16
        bump.inputs["Distance"].default_value = 0.015
        nt.links.new(brick.outputs["Color"], bsdf.inputs["Base Color"])
        nt.links.new(comb.outputs["Value"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE[name] = m
    return m


def make_concrete_pbr(
    name: str,
    c_dark: tuple[float, float, float],
    c_light: tuple[float, float, float],
    scale: float = 5.0,
) -> bpy.types.Material:
    """Weathered poured concrete (Noise + Voronoi pitting bump)."""
    if name in MAT_CACHE:
        return MAT_CACHE[name]
    m = pmat(name, c_light, rough=0.80, specular=0.22, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(1.0, 1.0, 1.0))

        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = scale
        noise.inputs["Detail"].default_value = 4.0
        vor = nt.nodes.new("ShaderNodeTexVoronoi")
        vor.feature = "F1"
        vor.inputs["Scale"].default_value = scale * 4.5
        nt.links.new(vec, noise.inputs["Vector"])
        nt.links.new(vec, vor.inputs["Vector"])

        comb = nt.nodes.new("ShaderNodeMath")
        comb.operation = "MULTIPLY_ADD"
        comb.inputs[1].default_value = 0.30
        nt.links.new(vor.outputs["Distance"], comb.inputs[0])
        nt.links.new(noise.outputs["Fac"], comb.inputs[2])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.elements[0].position = 0.30
        ramp.color_ramp.elements[0].color = (*c_dark, 1.0)
        ramp.color_ramp.elements[1].position = 0.75
        ramp.color_ramp.elements[1].color = (*c_light, 1.0)
        nt.links.new(noise.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.18
        bump.inputs["Distance"].default_value = 0.02
        nt.links.new(comb.outputs["Value"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE[name] = m
    return m


def make_metal_pbr(
    name: str,
    color: tuple[float, float, float],
    rough_min: float = 0.22,
    rough_max: float = 0.38,
    metallic: float = 0.88,
) -> bpy.types.Material:
    """Anisotropic brushed steel (Metallic 0.88, stretched Noise roughness 0.22-0.38, directional bump)."""
    if name in MAT_CACHE:
        return MAT_CACHE[name]
    m = pmat(name, color, rough=(rough_min + rough_max) * 0.5, metallic=metallic, specular=0.80, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(24.0, 2.0, 2.0))
        noise = nt.nodes.new("ShaderNodeTexNoise")
        noise.inputs["Scale"].default_value = 8.0
        noise.inputs["Detail"].default_value = 4.0
        nt.links.new(vec, noise.inputs["Vector"])

        r_map = nt.nodes.new("ShaderNodeMapRange")
        r_map.inputs["To Min"].default_value = rough_min
        r_map.inputs["To Max"].default_value = rough_max
        nt.links.new(noise.outputs["Fac"], r_map.inputs["Value"])
        nt.links.new(r_map.outputs["Result"], bsdf.inputs["Roughness"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.07
        bump.inputs["Distance"].default_value = 0.006
        nt.links.new(noise.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE[name] = m
    return m


def make_hazard_pbr(name: str = "HazardStripe") -> bpy.types.Material:
    """Diagonal hazard yellow-black striped industrial steel (Wave diagonal bands + ColorRamp)."""
    if name in MAT_CACHE:
        return MAT_CACHE[name]
    m = pmat(name, (0.98, 0.74, 0.04), rough=0.32, metallic=0.38, specular=0.65, reuse=False)

    def _build(nt: bpy.types.NodeTree, bsdf: bpy.types.Node) -> None:
        vec = _mapping_vec(nt, scale=(1.0, 1.0, 1.0), rot=(0.0, math.radians(45), math.radians(45)))

        wave = nt.nodes.new("ShaderNodeTexWave")
        wave.wave_type = "BANDS"
        wave.bands_direction = "X"
        wave.wave_profile = "SAW"
        wave.inputs["Scale"].default_value = 3.2
        nt.links.new(vec, wave.inputs["Vector"])

        ramp = nt.nodes.new("ShaderNodeValToRGB")
        ramp.color_ramp.interpolation = "CONSTANT"
        ramp.color_ramp.elements[0].position = 0.0
        ramp.color_ramp.elements[0].color = (0.06, 0.06, 0.08, 1.0)
        ramp.color_ramp.elements[1].position = 0.50
        ramp.color_ramp.elements[1].color = (0.98, 0.74, 0.04, 1.0)
        nt.links.new(wave.outputs["Fac"], ramp.inputs["Fac"])
        nt.links.new(ramp.outputs["Color"], bsdf.inputs["Base Color"])

        bump = nt.nodes.new("ShaderNodeBump")
        bump.inputs["Strength"].default_value = 0.08
        bump.inputs["Distance"].default_value = 0.008
        nt.links.new(wave.outputs["Fac"], bump.inputs["Height"])
        nt.links.new(bump.outputs["Normal"], bsdf.inputs["Normal"])

    _apply_pbr_nodes(m, _build)
    MAT_CACHE[name] = m
    return m


def make_glow_pbr(
    key_name: str,
    mat_name: str,
    base_color: tuple[float, float, float],
    emit_color: tuple[float, float, float],
    strength: float = 10.0,
    rough: float = 0.08,
    metallic: float = 0.10,
    ior: float = 1.50,
    alpha: float = 1.0,
) -> bpy.types.Material:
    m = pmat(
        mat_name,
        base_color,
        rough=rough,
        metallic=metallic,
        emit=emit_color,
        strength=strength,
        alpha=alpha,
        ior=ior,
        reuse=False,
    )
    _, bsdf = kit._ensure_principled(m)
    col_sock = _sock_in(bsdf, "Emission Color", "Emission")
    str_sock = _sock_in(bsdf, "Emission Strength")
    if col_sock is not None and str_sock is not None:
        EMIT_SOCKETS[key_name] = (col_sock, str_sock, m)
    return m


def make_translucent_glow_shader(
    key_name: str,
    mat_name: str,
    color: tuple[float, float, float],
    strength: float = 4.0,
    opacity: float = 0.20,
) -> bpy.types.Material:
    """True semi-transparent additive-like Blender 4.2 EEVEE/Cycles glow (never renders solid opaque)."""
    m = bpy.data.materials.get(mat_name) or bpy.data.materials.new(mat_name)
    m.use_nodes = True
    if hasattr(m, "diffuse_color"):
        m.diffuse_color = (*color, opacity)
    if hasattr(m, "surface_render_method"):
        m.surface_render_method = "BLENDED"
    elif hasattr(m, "blend_method"):
        m.blend_method = "BLEND"
    if hasattr(m, "use_backface_culling"):
        m.use_backface_culling = False
    try:
        nt = m.node_tree
        nt.nodes.clear()
        trans = nt.nodes.new("ShaderNodeBsdfTransparent")
        emit_n = nt.nodes.new("ShaderNodeEmission")
        _safe_set_input(emit_n, (*color, 1.0), "Color", fallback_idx=0)
        _safe_set_input(emit_n, strength, "Strength", fallback_idx=1)
        mix_s = nt.nodes.new("ShaderNodeMixShader")
        _safe_set_input(mix_s, max(0.02, min(0.95, opacity)), "Fac", fallback_idx=0)
        mo = nt.nodes.new("ShaderNodeOutputMaterial")
        _safe_link(nt, _sock_out(trans, "BSDF", fallback_idx=0), mix_s.inputs[1])
        _safe_link(nt, _sock_out(emit_n, "Emission", fallback_idx=0), mix_s.inputs[2])
        _safe_link(nt, _sock_out(mix_s, "Shader", fallback_idx=0), _sock_in(mo, "Surface", fallback_idx=0))
        col_sock = _sock_in(emit_n, "Color", fallback_idx=0)
        str_sock = _sock_in(emit_n, "Strength", fallback_idx=1)
        if col_sock is not None and str_sock is not None:
            EMIT_SOCKETS[key_name] = (col_sock, str_sock, m)
    except Exception as exc:
        print(f"[blender][warn] Translucent shader fallback on {mat_name}: {exc}", flush=True)
    return m


def _set_mat_color(
    m: bpy.types.Material,
    color: tuple[float, float, float],
    rough: float | None = None,
    metallic: float | None = None,
    alpha: float = 1.0,
) -> None:
    if m is None:
        return
    if hasattr(m, "diffuse_color"):
        m.diffuse_color = (color[0], color[1], color[2], alpha)
    _, bsdf = kit._ensure_principled(m)
    _safe_set_input(bsdf, (color[0], color[1], color[2], alpha), "Base Color")
    if rough is not None:
        if hasattr(m, "roughness"):
            m.roughness = rough
        _safe_set_input(bsdf, rough, "Roughness")
    if metallic is not None:
        if hasattr(m, "metallic"):
            m.metallic = metallic
        _safe_set_input(bsdf, metallic, "Metallic")


# ------------------------------------------------------------------ Mesh & Modifier Helpers
def _link_obj(obj: bpy.types.Object, parent: bpy.types.Object | None = None) -> bpy.types.Object:
    if not _obj_alive(obj):
        return obj
    if obj.name not in kit.sc.collection.objects:
        kit.sc.collection.objects.link(obj)
    if parent is not None and _obj_alive(parent):
        obj.parent = parent
    return obj


def _assign_mat(obj: bpy.types.Object, material: bpy.types.Material) -> None:
    if not _obj_alive(obj) or obj.data is None or material is None:
        return
    if obj.data.materials:
        obj.data.materials[0] = material
    else:
        obj.data.materials.append(material)


def _shade_smooth(mesh: bpy.types.Mesh | None) -> None:
    if mesh is None:
        return
    for poly in mesh.polygons:
        poly.use_smooth = True


def _add_bevel_and_normals(obj: bpy.types.Object, width: float, segments: int = 1) -> None:
    if width <= 0.008 or not _obj_alive(obj) or obj.type != "MESH" or not obj.data or not obj.data.polygons:
        return
    _shade_smooth(obj.data)
    try:
        bev = obj.modifiers.new("Bevel", "BEVEL")
        bev.width = width
        bev.segments = max(1, int(segments))
        if hasattr(bev, "limit_method"):
            bev.limit_method = "ANGLE"
        if hasattr(bev, "angle_limit"):
            bev.angle_limit = math.radians(35.0)
        if hasattr(bev, "use_clamp_overlap"):
            bev.use_clamp_overlap = True
        wn = obj.modifiers.new("WeightedNormal", "WEIGHTED_NORMAL")
        if hasattr(wn, "weight_mode"):
            wn.weight_mode = "FACE_AREA_AND_CORNER_ANGLE"
        if hasattr(wn, "keep_sharp"):
            wn.keep_sharp = True
        elif hasattr(wn, "use_keep_sharp"):
            wn.use_keep_sharp = True
    except Exception as exc:
        print(f"[blender][warn] Bevel/WeightedNormal fallback on {obj.name}: {exc}", flush=True)


def make_empty(name: str, loc: tuple[float, float, float] = (0, 0, 0)) -> bpy.types.Object:
    empty = bpy.data.objects.new(name, None)
    empty.location = loc
    empty.rotation_mode = "XYZ"
    _link_obj(empty)
    return empty


def make_box(
    name: str,
    size: tuple[float, float, float],
    loc: tuple[float, float, float],
    material: bpy.types.Material,
    parent: bpy.types.Object | None = None,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    bevel: float = 0.02,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_cube(bm, size=1.0)
    bmesh.ops.scale(bm, vec=size, verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_mode = "XYZ"
    obj.rotation_euler = rot
    _assign_mat(obj, material)
    safe_bev = min(bevel, min(size) * 0.18) if bevel > 0.0 else 0.0
    _add_bevel_and_normals(obj, safe_bev, segments=1)
    return _link_obj(obj, parent)


def make_cyl(
    name: str,
    radius: float,
    depth: float,
    loc: tuple[float, float, float],
    material: bpy.types.Material,
    parent: bpy.types.Object | None = None,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
    segments: int = 16,
    radius_top: float | None = None,
    bevel: float = 0.015,
    smooth: bool = True,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    r2 = radius if radius_top is None else radius_top
    bmesh.ops.create_cone(
        bm,
        cap_ends=True,
        cap_tris=False,
        segments=segments,
        radius1=radius,
        radius2=r2,
        depth=depth,
    )
    bm.to_mesh(mesh)
    bm.free()
    if smooth:
        _shade_smooth(mesh)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_mode = "XYZ"
    obj.rotation_euler = rot
    _assign_mat(obj, material)
    safe_bev = min(bevel, min(radius, r2 if r2 > 0 else radius, depth) * 0.16) if bevel > 0.0 else 0.0
    if safe_bev > 0.0:
        _add_bevel_and_normals(obj, safe_bev, segments=1)
    return _link_obj(obj, parent)


def make_sphere(
    name: str,
    radius: float,
    loc: tuple[float, float, float],
    material: bpy.types.Material,
    parent: bpy.types.Object | None = None,
    subdivisions: int = 2,
    scale: tuple[float, float, float] = (1.0, 1.0, 1.0),
    smooth: bool = True,
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    bmesh.ops.create_icosphere(bm, subdivisions=subdivisions, radius=radius)
    if scale != (1.0, 1.0, 1.0):
        bmesh.ops.scale(bm, vec=scale, verts=bm.verts)
    bm.to_mesh(mesh)
    bm.free()
    if smooth:
        _shade_smooth(mesh)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_mode = "XYZ"
    _assign_mat(obj, material)
    return _link_obj(obj, parent)


def make_gable_prism(
    name: str,
    width: float,
    depth: float,
    height: float,
    loc: tuple[float, float, float],
    material: bpy.types.Material,
    parent: bpy.types.Object | None = None,
    bevel: float = 0.03,
) -> bpy.types.Object:
    hw, hd = width / 2.0, depth / 2.0
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    v0 = bm.verts.new((-hw, -hd, 0.0))
    v1 = bm.verts.new((hw, -hd, 0.0))
    v2 = bm.verts.new((0.0, -hd, height))
    v3 = bm.verts.new((-hw, hd, 0.0))
    v4 = bm.verts.new((hw, hd, 0.0))
    v5 = bm.verts.new((0.0, hd, height))
    bm.faces.new((v0, v1, v2))
    bm.faces.new((v4, v3, v5))
    bm.faces.new((v0, v3, v4, v1))
    bm.faces.new((v0, v2, v5, v3))
    bm.faces.new((v1, v4, v5, v2))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    _assign_mat(obj, material)
    _add_bevel_and_normals(obj, bevel, segments=1)
    return _link_obj(obj, parent)


def make_parabolic_dish(
    name: str,
    radius: float,
    depth: float,
    loc: tuple[float, float, float],
    material: bpy.types.Material,
    parent: bpy.types.Object | None = None,
    rot: tuple[float, float, float] = (0.0, 0.0, 0.0),
) -> bpy.types.Object:
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    rings, segs = 5, 16
    center = bm.verts.new((0.0, 0.0, 0.0))
    ring_verts: list[list[bmesh.types.BMVert]] = []
    for r_i in range(1, rings + 1):
        frac = r_i / rings
        rad = radius * frac
        z = depth * (frac ** 2)
        ring = [
            bm.verts.new(
                (
                    rad * math.cos(2 * math.pi * s / segs),
                    rad * math.sin(2 * math.pi * s / segs),
                    z,
                )
            )
            for s in range(segs)
        ]
        ring_verts.append(ring)
    for s in range(segs):
        bm.faces.new((center, ring_verts[0][s], ring_verts[0][(s + 1) % segs]))
    for r_i in range(rings - 1):
        a, b = ring_verts[r_i], ring_verts[r_i + 1]
        for s in range(segs):
            ns = (s + 1) % segs
            bm.faces.new((a[s], b[s], b[ns], a[ns]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    _shade_smooth(mesh)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    obj.rotation_mode = "XYZ"
    obj.rotation_euler = rot
    _assign_mat(obj, material)
    solid = obj.modifiers.new("Thick", "SOLIDIFY")
    solid.thickness = 0.06
    return _link_obj(obj, parent)


def make_radar_wedge(
    name: str,
    radius: float,
    angle_deg: float,
    height: float,
    loc: tuple[float, float, float],
    material: bpy.types.Material,
    parent: bpy.types.Object,
) -> bpy.types.Object:
    """Translucent green radar scan sweep wedge attached to RadarSpinner."""
    mesh = bpy.data.meshes.new(name)
    bm = bmesh.new()
    half = math.radians(angle_deg * 0.5)
    segs = 6
    v_top_c = bm.verts.new((0.0, 0.0, 0.0))
    v_bot_c = bm.verts.new((0.0, 0.0, -height))
    arc_top = []
    arc_bot = []
    for i in range(segs + 1):
        a = -half + (2 * half * i / segs)
        x = math.cos(a) * radius
        y = math.sin(a) * radius
        arc_top.append(bm.verts.new((x, y, 0.1)))
        arc_bot.append(bm.verts.new((x, y, -height)))
    for i in range(segs):
        bm.faces.new((v_top_c, arc_top[i], arc_top[i + 1]))
        bm.faces.new((v_bot_c, arc_bot[i + 1], arc_bot[i]))
        bm.faces.new((arc_top[i], arc_bot[i], arc_bot[i + 1], arc_top[i + 1]))
    bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    bm.to_mesh(mesh)
    bm.free()
    _shade_smooth(mesh)
    obj = bpy.data.objects.new(name, mesh)
    obj.location = loc
    _assign_mat(obj, material)
    return _link_obj(obj, parent)


def make_car(
    name: str,
    loc: tuple[float, float, float],
    yaw_deg: float,
    paint_color: tuple[float, float, float],
    headlight_m: bpy.types.Material,
    taillight_m: bpy.types.Material,
) -> bpy.types.Object:
    """Multi-part beveled neighborhood car with bumpers, angled glass, 5-spoke wheels, mirrors & lights."""
    root = make_empty(name, loc)
    root.rotation_euler = (0.0, 0.0, math.radians(yaw_deg))
    paint_m = pmat(f"{name}_Paint", paint_color, rough=0.16, metallic=0.42, specular=0.90)
    glass_m = pmat("CarGlass", (0.05, 0.09, 0.15), rough=0.05, metallic=0.15, ior=1.50)
    tire_m = pmat("CarTire", (0.08, 0.08, 0.10), rough=0.72)
    bumper_m = pmat("CarBumper", (0.14, 0.15, 0.17), rough=0.42, metallic=0.25)
    rim_m = make_metal_pbr("CarRim", (0.82, 0.84, 0.88), rough_min=0.16, rough_max=0.26, metallic=0.90)

    # Main lower chassis + raised hood/trunk + bumpers + front grille
    make_box(f"{name}_Chassis", (3.65, 1.66, 0.56), (0.0, 0.0, 0.50), paint_m, root, bevel=0.06)
    make_box(f"{name}_Hood", (1.05, 1.54, 0.14), (1.18, 0.0, 0.78), paint_m, root, rot=(0, math.radians(5), 0), bevel=0.04)
    make_box(f"{name}_FrontBumper", (0.24, 1.70, 0.22), (1.84, 0.0, 0.34), bumper_m, root, bevel=0.04)
    make_box(f"{name}_RearBumper", (0.24, 1.70, 0.22), (-1.84, 0.0, 0.34), bumper_m, root, bevel=0.04)
    make_box(f"{name}_Grille", (0.08, 0.82, 0.20), (1.83, 0.0, 0.54), bumper_m, root, bevel=0.015)

    # Greenhouse cabin, angled windshield + rear window, side windows, roof rack & side mirrors
    make_box(f"{name}_Roof", (1.62, 1.40, 0.12), (-0.18, 0.0, 1.32), paint_m, root, bevel=0.05)
    make_box(f"{name}_CabinCore", (1.76, 1.42, 0.46), (-0.18, 0.0, 1.04), glass_m, root, bevel=0.04)
    make_box(f"{name}_Windshield", (0.48, 1.38, 0.54), (0.62, 0.0, 1.05), glass_m, root, rot=(0, math.radians(-38), 0), bevel=0.02)
    make_box(f"{name}_RearGlass", (0.46, 1.36, 0.52), (-0.98, 0.0, 1.05), glass_m, root, rot=(0, math.radians(36), 0), bevel=0.02)
    for sy in (-0.86, 0.86):
        make_box(f"{name}_Mirror_{sy}", (0.14, 0.18, 0.11), (0.58, sy, 0.88), paint_m, root, bevel=0.02)

    # Multi-part wheels (tire + alloy hub + center cap)
    for wx in (-1.08, 1.08):
        for wy in (-0.82, 0.82):
            make_cyl(f"{name}_Tire_{wx}_{wy}", 0.34, 0.24, (wx, wy, 0.34), tire_m, root, rot=(math.radians(90), 0, 0), segments=14, bevel=0.02)
            make_cyl(f"{name}_Rim_{wx}_{wy}", 0.20, 0.26, (wx, wy, 0.34), rim_m, root, rot=(math.radians(90), 0, 0), segments=12, bevel=0.01)
            make_cyl(f"{name}_Hub_{wx}_{wy}", 0.08, 0.28, (wx, wy, 0.34), bumper_m, root, rot=(math.radians(90), 0, 0), segments=8, bevel=0.005)
    for ly in (-0.58, 0.58):
        make_box(f"{name}_Head_{ly}", (0.09, 0.28, 0.15), (1.82, ly, 0.58), headlight_m, root, bevel=0.015)
        make_box(f"{name}_Tail_{ly}", (0.09, 0.28, 0.15), (-1.82, ly, 0.58), taillight_m, root, bevel=0.015)
    return root


# ------------------------------------------------------------------ Base Suburban Environment
def build_environment(total_dur: float) -> dict[str, Any]:
    grass_m = make_grass_pbr()
    hill_m = make_foliage_pbr("EnvHills", (0.06, 0.34, 0.06), (0.15, 0.54, 0.09))
    road_m = make_asphalt_pbr()
    stripe_m = pmat("EnvStripe", (0.98, 0.76, 0.06), rough=0.48, specular=0.35)
    white_paint_m = pmat("EnvRoadWhite", (0.96, 0.96, 0.94), rough=0.48)
    concrete_m = make_sidewalk_pbr("EnvConcrete")
    wall_m = make_siding_pbr()
    brick_m = make_brick_pbr()
    roof_m = make_roof_tiles_pbr()
    cedar_m = make_cedar_pbr()
    trim_m = make_painted_trim_pbr()
    door_m = pmat("HouseDoor", ACTIVE_STYLE["door"], rough=0.22, specular=0.60)
    brass_m = make_metal_pbr("HouseBrass", (0.94, 0.72, 0.18), rough_min=0.16, rough_max=0.26, metallic=0.90)
    garage_m = pmat("GarageDoor", ACTIVE_STYLE["garage"], rough=0.38, specular=0.45)
    win_m = make_glow_pbr("window", "WindowGlow", (0.04, 0.10, 0.16), (1.0, 0.78, 0.32), strength=0.0, rough=0.06, metallic=0.10, ior=1.50)
    lamp_m = make_glow_pbr("lamp", "LampGlow", (0.95, 0.94, 0.92), (1.0, 0.84, 0.36), strength=1.0, rough=0.12)
    car_head_m = make_glow_pbr("car_head", "CarHeadlight", (1.0, 0.98, 0.86), (1.0, 0.96, 0.80), strength=6.0)
    car_tail_m = make_glow_pbr("car_tail", "CarTaillight", (0.95, 0.06, 0.04), (1.0, 0.06, 0.04), strength=8.0)
    leaf_m = make_foliage_pbr("TreeLeaf", *ACTIVE_STYLE["leaf"])
    leaf2_m = make_foliage_pbr("TreeLeafAlt", *ACTIVE_STYLE["leaf_alt"])
    cloud_m = pmat("SkyCloud", (0.99, 0.99, 1.0), rough=0.90, emit=(0.95, 0.97, 1.0), strength=0.35)
    sky_orb_m = make_glow_pbr("sky_orb", "SkyOrb", (1.0, 0.90, 0.45), (1.0, 0.88, 0.45), strength=5.0, rough=0.2)
    neighbor_wall = pmat("NeighborWall", (0.86, 0.82, 0.75), rough=0.65)
    neighbor_roof = make_roof_tiles_pbr()

    # Ground lawn, concrete sidewalk, textured asphalt road, crisp lane markings, driveway, front walkway
    make_box("GroundLawn", (110.0, 110.0, 0.4), (0.0, 14.0, -0.2), grass_m, bevel=0.0)
    make_box("Sidewalk", (100.0, 1.8, 0.12), (0.0, -5.9, 0.01), concrete_m, bevel=0.0)
    make_box("RoadCurb", (100.0, 0.22, 0.16), (0.0, -6.85, 0.04), concrete_m, bevel=0.01)
    make_box("AsphaltRoad", (100.0, 7.2, 0.10), (0.0, -10.5, -0.03), road_m, bevel=0.0)
    for x in range(-38, 40, 5):
        make_box(f"RoadStripe_{x}", (2.3, 0.22, 0.03), (float(x), -10.5, 0.025), stripe_m, bevel=0.0)
    make_box("RoadEdgeLine", (100.0, 0.14, 0.03), (0.0, -7.15, 0.025), white_paint_m, bevel=0.0)
    make_box("Driveway", (3.2, 8.2, 0.08), (4.7, -1.0, 0.015), concrete_m, bevel=0.015)
    make_box("FrontWalkway", (1.6, 6.4, 0.08), (0.0, -1.8, 0.02), concrete_m, bevel=0.015)

    # Rolling background hills (lean subdivisions=1)
    for i in range(10):
        ang = (i / 10.0) * math.tau
        hx = math.cos(ang) * 36.0
        hy = 12.0 + math.sin(ang) * 26.0
        if hy < -12.0:
            continue
        make_sphere(
            f"BgHill_{i}",
            radius=9.5,
            loc=(hx, hy, -2.8),
            material=hill_m,
            subdivisions=1,
            scale=(1.65, 1.15, 0.65),
        )

    # Hollow Enterable Hero Suburban House centered at X=0, Y=5.0 facing -Y
    house = make_empty("HeroHouse", (0.0, 0.0, 0.0))
    shutter_m = pmat("HouseShutter", ACTIVE_STYLE["shutter"], rough=0.34, specular=0.48)
    ridge_m = make_concrete_pbr("RoofRidge", ACTIVE_STYLE["roof_c2"], ACTIVE_STYLE["roof_c1"], scale=8.0)
    interior_wall_m = pmat("InteriorPlaster", (0.76, 0.62, 0.44), rough=0.72, specular=0.18)
    mat_rug_m = make_fabric_pbr("EntryMat", (0.68, 0.62, 0.50), (0.78, 0.72, 0.60), rough=0.88, scale=18.0)
    interior_glow_m = make_glow_pbr("hall_bulb", "HallBulbGlow", (1.0, 0.96, 0.84), (1.0, 0.90, 0.68), strength=14.0)

    make_box("HousePlinth", (6.7, 5.1, 0.36), (0.0, 5.0, 0.18), brick_m, house, bevel=0.02)

    # Interior hardwood entryway floor, back/side hollow walls, welcome mat & ceiling joists
    make_box("InteriorFloor", (6.1, 4.5, 0.08), (0.0, 5.0, 0.38), cedar_m, house, bevel=0.01)
    make_box("EntryDoorMat", (0.98, 0.62, 0.03), (0.0, 3.16, 0.43), mat_rug_m, house, bevel=0.008)
    make_box("InteriorSideWallL", (0.18, 4.78, 2.94), (-3.11, 5.0, 1.83), wall_m, house, bevel=0.02)
    make_box("InteriorSideWallR", (0.18, 4.78, 2.94), (3.11, 5.0, 1.83), wall_m, house, bevel=0.02)
    make_box("InteriorBackWall", (6.36, 0.20, 2.94), (0.0, 7.30, 1.83), wall_m, house, bevel=0.02)
    make_box("HallInnerPlasterBack", (5.96, 0.08, 2.84), (0.0, 6.20, 1.82), interior_wall_m, house, bevel=0.0)
    make_box("HallInnerWallR", (0.10, 3.40, 2.84), (1.45, 4.45, 1.82), interior_wall_m, house, bevel=0.0)
    for jx in (-2.2, -1.1, 0.0, 1.1, 2.2):
        make_box(f"HallCeilingJoist_{jx}", (0.14, 4.5, 0.16), (jx, 4.95, 3.16), cedar_m, house, bevel=0.01)
    make_sphere("HallEntrySconce", 0.12, (0.0, 3.70, 2.75), interior_glow_m, house, subdivisions=2)

    # Front Wall built with real openable doorway cutout (X in [-0.50, 0.50], Z < 2.26) & side window bays
    make_box("FrontWallLeft", (2.70, 0.22, 2.94), (-1.85, 2.71, 1.83), wall_m, house, bevel=0.02)
    make_box("FrontWallRight", (2.70, 0.22, 2.94), (1.85, 2.71, 1.83), wall_m, house, bevel=0.02)
    make_box("FrontWallDoorHeader", (1.06, 0.22, 1.02), (0.0, 2.71, 2.79), wall_m, house, bevel=0.02)

    # Hinged bright cherry-red paneled front door (pivots +60 deg INWARD so hallway doorway stays wide open & visible!)
    door_pivot = make_empty("DoorPivot", (-0.45, 2.58, 0.24))
    door_pivot.parent = house
    door_pivot.rotation_euler = (0.0, 0.0, math.radians(60.0))
    make_box("FrontDoor", (0.90, 0.12, 1.98), (0.45, 0.0, 0.98), door_m, door_pivot, bevel=0.015)
    make_box("DoorGlassTransom", (0.58, 0.06, 0.40), (0.45, -0.04, 1.58), win_m, door_pivot, bevel=0.0)
    make_box("DoorPanelLowL", (0.30, 0.04, 0.65), (0.25, -0.05, 0.54), door_m, door_pivot, bevel=0.01)
    make_box("DoorPanelLowR", (0.30, 0.04, 0.65), (0.65, -0.05, 0.54), door_m, door_pivot, bevel=0.01)
    make_box("DoorKickplate", (0.82, 0.04, 0.16), (0.45, -0.05, 0.10), brass_m, door_pivot, bevel=0.005)
    make_sphere("DoorKnob", 0.055, (0.77, -0.09, 0.90), brass_m, door_pivot, subdivisions=1)

    # Second-floor hollow protruding Dormer Alcove & Open Window (NO roof slope crosses this bay!)
    landing = make_empty("UpstairsLanding", (0.0, 0.0, 0.0))
    landing.parent = house
    make_box("LandingFloor", (1.64, 2.55, 0.08), (0.0, 3.30, 3.24), cedar_m, landing, bevel=0.01)
    make_box("LandingBackWall", (1.64, 0.14, 1.32), (0.0, 4.55, 3.88), interior_wall_m, landing, bevel=0.01)
    make_box("LandingWallL", (0.14, 2.55, 1.32), (-0.78, 3.30, 3.88), wall_m, landing, bevel=0.01)
    make_box("LandingWallR", (0.14, 2.55, 1.32), (0.78, 3.30, 3.88), wall_m, landing, bevel=0.01)
    make_box("LandingHeader", (1.64, 0.16, 0.28), (0.0, 2.10, 4.38), wall_m, landing, bevel=0.015)
    make_box("LandingSillWall", (1.64, 0.16, 0.30), (0.0, 2.10, 3.38), wall_m, landing, bevel=0.015)
    make_box("LandingCasingL", (0.20, 0.18, 0.88), (-0.60, 2.08, 3.88), trim_m, landing, bevel=0.015)
    make_box("LandingCasingR", (0.20, 0.18, 0.88), (0.60, 2.08, 3.88), trim_m, landing, bevel=0.015)
    make_box("LandingSillLedge", (1.28, 0.24, 0.07), (0.0, 2.02, 3.51), trim_m, landing, bevel=0.01)
    make_gable_prism("LandingDormerRoof", 1.92, 2.85, 0.68, (0.0, 3.35, 4.52), roof_m, landing, bevel=0.03)
    for sx_s in (-0.82, 0.82):
        make_box(f"LandingShutter_{sx_s}", (0.28, 0.07, 0.82), (sx_s, 2.00, 3.88), shutter_m, landing, bevel=0.01)
    make_sphere("LandingChimeTarget", 0.08, (0.0, 4.35, 3.92), interior_glow_m, landing, subdivisions=1)

    # Pitched Left/Right/Rear Main House Roof Slopes leaving center dormer bay cleanly open
    roof_pitch = math.atan2(2.10, 2.85)
    make_box("HouseRoofSlopeL", (2.94, 3.60, 0.16), (-2.28, 3.575, 4.33), roof_m, house, rot=(roof_pitch, 0.0, 0.0), bevel=0.03)
    make_box("HouseRoofSlopeR", (2.94, 3.60, 0.16), (2.28, 3.575, 4.33), roof_m, house, rot=(roof_pitch, 0.0, 0.0), bevel=0.03)
    make_box("HouseRoofSlopeBack", (7.52, 3.60, 0.16), (0.0, 6.425, 4.33), roof_m, house, rot=(-roof_pitch, 0.0, 0.0), bevel=0.03)
    for gx_s in (-3.12, 3.12):
        make_box(f"SideAtticGable_{gx_s}", (0.20, 4.55, 1.35), (gx_s, 5.0, 3.72), wall_m, house, bevel=0.0)
    # Overhanging roof fascia & solid continuous ridge cap (no floating tube gaps!)
    make_box("RoofFasciaFrontL", (2.94, 0.16, 0.18), (-2.28, 2.15, 3.28), trim_m, house, bevel=0.015)
    make_box("RoofFasciaFrontR", (2.94, 0.16, 0.18), (2.28, 2.15, 3.28), trim_m, house, bevel=0.015)
    make_box("RoofFasciaBack", (7.52, 0.16, 0.18), (0.0, 7.82, 3.28), trim_m, house, bevel=0.015)
    make_box("HouseRoofRidgeCap", (7.54, 0.28, 0.22), (0.0, 5.00, 5.38), ridge_m, house, bevel=0.03)
    make_box("HouseChimney", (0.64, 0.64, 1.65), (-2.1, 5.8, 4.58), brick_m, house, bevel=0.02)
    make_box("ChimneyCap", (0.80, 0.80, 0.14), (-2.1, 5.8, 5.42), concrete_m, house, bevel=0.015)
    make_cyl("ChimneyFlue", 0.16, 0.30, (-2.1, 5.8, 5.58), brick_m, house, segments=10, bevel=0.01)

    # Attached Garage wing on +X with pitched roof & paneled ribbed garage door + header windows
    make_box("GarageBody", (3.0, 4.2, 2.55), (4.7, 5.2, 1.28), wall_m, house, bevel=0.03)
    make_gable_prism("GarageGableRoof", 3.55, 4.75, 1.05, (4.7, 5.2, 2.55), roof_m, house, bevel=0.03)
    make_box("GarageFascia", (3.55, 0.14, 0.16), (4.7, 2.86, 2.56), trim_m, house, bevel=0.015)
    make_box("GarageDoorFrame", (2.42, 0.16, 2.05), (4.7, 3.10, 1.03), trim_m, house, bevel=0.02)
    make_box("GarageDoor", (2.22, 0.12, 1.90), (4.7, 3.06, 0.98), garage_m, house, bevel=0.015)
    for gz in (0.45, 0.92, 1.38):
        make_box(f"GaragePanelRib_{gz}", (2.14, 0.04, 0.08), (4.7, 2.98, gz), trim_m, house, bevel=0.008)
    for gwx in (4.12, 4.70, 5.28):
        make_box(f"GarageWin_{gwx}", (0.42, 0.06, 0.24), (gwx, 2.99, 1.72), win_m, house, bevel=0.0)

    # Natural Cedar Front Porch with dual steps, turned columns, safety railings & hanging lantern
    make_box("PorchDeck", (3.3, 1.48, 0.24), (0.0, 1.90, 0.12), cedar_m, house, bevel=0.02)
    make_box("PorchStepBot", (1.95, 0.45, 0.10), (0.0, 0.78, 0.05), cedar_m, house, bevel=0.015)
    make_box("PorchStepTop", (1.85, 0.42, 0.18), (0.0, 1.08, 0.09), cedar_m, house, bevel=0.015)
    make_box("PorchBeamFront", (3.35, 0.18, 0.20), (0.0, 1.24, 2.42), cedar_m, house, bevel=0.02)
    make_box("PorchRoof", (3.55, 1.70, 0.20), (0.0, 1.88, 2.60), roof_m, house, bevel=0.025)
    for sx in (-1.45, -0.82, 0.82, 1.45):
        make_box(f"PorchCol_{sx}", (0.16, 0.16, 2.24), (sx, 1.26, 1.34), trim_m, house, bevel=0.015)
    # Front porch horizontal railings + vertical balusters on left & right of steps
    for rx_c in (-1.14, 1.14):
        make_box(f"PorchTopRail_{rx_c}", (0.64, 0.10, 0.08), (rx_c, 1.26, 0.96), trim_m, house, bevel=0.01)
        make_box(f"PorchBotRail_{rx_c}", (0.64, 0.09, 0.06), (rx_c, 1.26, 0.36), trim_m, house, bevel=0.01)
        for bx in (-0.20, 0.0, 0.20):
            make_box(f"PorchBal_{rx_c}_{bx}", (0.05, 0.05, 0.56), (rx_c + bx, 1.26, 0.66), trim_m, house, bevel=0.005)
    make_cyl("PorchLanternStem", 0.03, 0.22, (0.0, 1.72, 2.38), brass_m, house, segments=8, bevel=0.0)
    make_sphere("PorchLanternBulb", 0.11, (0.0, 1.72, 2.22), lamp_m, house, subdivisions=1)

    # Hollow 3-piece Doorframe trim (never blocks open doorway!) & recessed Front Windows + Shutters + Mullions
    make_box("DoorFrameL", (0.12, 0.26, 2.12), (-0.54, 2.66, 1.28), trim_m, house, bevel=0.012)
    make_box("DoorFrameR", (0.12, 0.26, 2.12), (0.54, 2.66, 1.28), trim_m, house, bevel=0.012)
    make_box("DoorFrameTop", (1.20, 0.26, 0.14), (0.0, 2.66, 2.28), trim_m, house, bevel=0.012)
    flower_a_m = pmat("WinFlowerPink", (0.92, 0.16, 0.42), rough=0.48)
    flower_b_m = pmat("WinFlowerGold", (0.98, 0.74, 0.08), rough=0.48)
    for wx in (-2.15, 2.15):
        make_box(f"WinFrame_{wx}", (1.20, 0.16, 1.20), (wx, 2.58, 1.76), trim_m, house, bevel=0.015)
        make_box(f"WinGlass_{wx}", (0.98, 0.12, 0.98), (wx, 2.60, 1.76), win_m, house, bevel=0.0)
        make_box(f"WinSill_{wx}", (1.32, 0.24, 0.10), (wx, 2.49, 1.14), cedar_m, house, bevel=0.015)
        make_box(f"WinFlowerBox_{wx}", (1.06, 0.20, 0.18), (wx, 2.44, 1.00), cedar_m, house, bevel=0.01)
        make_box(f"WinFoliage_{wx}", (0.96, 0.16, 0.14), (wx, 2.44, 1.10), leaf2_m, house, bevel=0.02)
        for fi, fox in enumerate((-0.34, -0.11, 0.12, 0.35)):
            make_sphere(f"WinBloom_{wx}_{fi}", 0.065, (wx + fox, 2.40, 1.19), flower_a_m if fi % 2 == 0 else flower_b_m, house, subdivisions=1)
        make_box(f"WinMullionV_{wx}", (0.05, 0.15, 0.98), (wx, 2.55, 1.76), trim_m, house, bevel=0.0)
        make_box(f"WinMullionH_{wx}", (0.98, 0.15, 0.05), (wx, 2.55, 1.76), trim_m, house, bevel=0.0)
        for sh_s in (-0.76, 0.76):
            make_box(f"WinShutter_{wx}_{sh_s}", (0.32, 0.08, 1.12), (wx + sh_s, 2.53, 1.76), shutter_m, house, bevel=0.012)

    # Cedar mailbox + gooseneck streetlamps + side hedges
    for hx in (-4.8, -3.6, 7.2):
        make_box(f"SideHedge_{hx}", (1.1, 0.55, 0.52), (hx, 1.9, 0.26), leaf2_m, bevel=0.05)
    make_box("MailboxPost", (0.12, 0.12, 1.0), (1.35, -4.85, 0.50), cedar_m, bevel=0.01)
    make_box("MailboxBody", (0.28, 0.44, 0.24), (1.35, -4.85, 1.05), door_m, bevel=0.02)

    lamp_metal_m = make_metal_pbr("LampMetal", (0.20, 0.22, 0.26))
    for idx, lx in enumerate((-7.2, 8.6)):
        make_cyl(f"LampBase_{idx}", 0.18, 0.45, (lx, -5.2, 0.22), lamp_metal_m, segments=10, bevel=0.015)
        make_cyl(f"LampPole_{idx}", 0.08, 3.6, (lx, -5.2, 1.80), lamp_metal_m, segments=10, bevel=0.01)
        make_box(f"LampArm_{idx}", (0.10, 0.70, 0.09), (lx, -5.52, 3.62), lamp_metal_m, rot=(math.radians(-10), 0, 0), bevel=0.01)
        make_cyl(f"LampHood_{idx}", 0.30, 0.18, (lx, -5.85, 3.60), lamp_metal_m, segments=12, radius_top=0.14, bevel=0.01)
        make_sphere(f"LampBulb_{idx}", 0.18, (lx, -5.85, 3.46), lamp_m, subdivisions=1)

    # Backed-up neighborhood cars on the street in per-video colors & slight placement offsets
    c_cols = ACTIVE_STYLE["cars"]
    car_jx = float(((ACTIVE_SEED % 5) - 2) * 0.8)
    make_car("CarRed", (-7.6 + car_jx, -8.8, 0.0), 4.0 - car_jx, c_cols[0], car_head_m, car_tail_m)
    make_car("CarTeal", (-12.5 + car_jx * 0.6, -8.9, 0.0), 2.0, c_cols[1], car_head_m, car_tail_m)
    make_car("CarSilver", (10.2 - car_jx, -11.9, 0.0), 178.0 + car_jx, c_cols[2], car_head_m, car_tail_m)

    # Distinct per-style yard fence geometry (picket / split_rail / modern_slat / none)
    fence_mode = ACTIVE_STYLE.get("fence", "picket")
    fence_m = make_painted_trim_pbr() if fence_mode != "split_rail" else cedar_m
    if fence_mode == "picket":
        for fx_s, fx_e in ((-11.0, -1.2), (6.6, 13.0)):
            make_box(f"FenceRailTop_{fx_s}", (fx_e - fx_s, 0.06, 0.06), ((fx_s + fx_e) * 0.5, -4.45, 0.76), fence_m, bevel=0.0)
            make_box(f"FenceRailBot_{fx_s}", (fx_e - fx_s, 0.06, 0.06), ((fx_s + fx_e) * 0.5, -4.45, 0.32), fence_m, bevel=0.0)
            x_p = fx_s
            while x_p <= fx_e + 0.01:
                make_box(f"FencePicket_{x_p:.2f}", (0.10, 0.04, 0.88), (x_p, -4.42, 0.44), fence_m, bevel=0.0)
                x_p += 0.45
    elif fence_mode == "modern_slat":
        for fx_s, fx_e in ((-11.0, -1.2), (6.6, 13.0)):
            for sz in (0.30, 0.54, 0.78, 1.02):
                make_box(f"FenceSlat_{fx_s}_{sz}", (fx_e - fx_s, 0.06, 0.14), ((fx_s + fx_e) * 0.5, -4.42, sz), fence_m, bevel=0.008)
            for px in (fx_s, (fx_s + fx_e) * 0.5, fx_e):
                make_box(f"FencePost_{px:.2f}", (0.12, 0.12, 1.14), (px, -4.42, 0.57), fence_m, bevel=0.01)
    elif fence_mode == "split_rail":
        for fx_s, fx_e in ((-11.0, -1.2), (6.6, 13.0)):
            for sz in (0.42, 0.84):
                make_cyl(f"FenceRailCyl_{fx_s}_{sz}", 0.055, fx_e - fx_s, ((fx_s + fx_e) * 0.5, -4.42, sz), fence_m, rot=(0, math.radians(90), 0), segments=8, bevel=0.0)
            x_p = fx_s
            while x_p <= fx_e + 0.01:
                make_box(f"FenceSplitPost_{x_p:.2f}", (0.14, 0.14, 1.02), (x_p, -4.42, 0.51), fence_m, bevel=0.01)
                x_p += 2.2

    # Neighboring houses along & across street with per-video colors & heights
    n_cols = ACTIVE_STYLE["neighbors"]
    for idx, (nx, ny, w_col) in enumerate((
        (-14.2, 7.2, n_cols[0]),
        (15.4, 7.2, n_cols[1]),
        (-12.5, -18.5, n_cols[2]),
        (0.5, -18.8, n_cols[3]),
        (13.5, -18.2, n_cols[4]),
    )):
        nw_m = pmat(f"NeighborWall_{idx}", w_col, rough=0.65)
        h_var = 2.7 + (((ACTIVE_SEED >> (idx * 2)) % 3) - 1) * 0.25
        rot_door_y = ny + (-2.32 if ny > 0 else 2.32)
        make_box(f"NeighborBody_{idx}", (5.8, 4.6, h_var), (nx, ny, h_var * 0.5), nw_m, bevel=0.03)
        make_gable_prism(f"NeighborRoof_{idx}", 6.4, 5.0, 1.65 + (idx % 2) * 0.28, (nx, ny, h_var), neighbor_roof, bevel=0.03)
        make_box(f"NeighborWin_{idx}", (1.0, 0.14, 0.95), (nx, rot_door_y, h_var * 0.57), win_m, bevel=0.0)
        make_box(f"NeighborDoor_{idx}", (0.85, 0.14, 1.85), (nx - 1.5, rot_door_y, 0.95), door_m, bevel=0.015)

    # Stylized multi-tier Pine & Oak trees framing sides and background (mix varies per style)
    flip = ACTIVE_STYLE.get("tree_flip", 0)
    tree_spots = [
        (-8.8, 2.2, 1.15, "pine" if not flip else "oak"),
        (-10.4, 9.5, 1.30, "oak" if not flip else "pine"),
        (11.4, 2.5, 1.15, "oak" if not flip else "pine"),
        (12.2, 11.2, 1.25, "pine" if not flip else "oak"),
        (-5.2, 12.6, 1.25, "pine"),
        (4.2, 13.4, 1.20, "oak"),
    ]
    for i, (tx, ty, ts, kind) in enumerate(tree_spots):
        make_cyl(f"TreeTrunk_{i}", 0.22 * ts, 1.65 * ts, (tx, ty, 0.82 * ts), cedar_m, segments=8, bevel=0.01)
        if kind == "pine":
            make_cyl(
                f"TreeConeA_{i}",
                1.30 * ts,
                1.95 * ts,
                (tx, ty, 2.10 * ts),
                leaf_m if i % 2 == 0 else leaf2_m,
                segments=8,
                radius_top=0.14,
                bevel=0.0,
                smooth=False,
            )
            make_cyl(
                f"TreeConeB_{i}",
                0.95 * ts,
                1.65 * ts,
                (tx, ty, 3.10 * ts),
                leaf2_m if i % 2 == 0 else leaf_m,
                segments=8,
                radius_top=0.08,
                bevel=0.0,
                smooth=False,
            )
        else:
            for ci, (ox, oy, oz, r) in enumerate(((0.0, 0.0, 2.35, 1.25), (-0.7, 0.3, 2.0, 0.90), (0.65, -0.3, 2.1, 0.92))):
                make_sphere(
                    f"OakCrown_{i}_{ci}",
                    r * ts,
                    (tx + ox * ts, ty + oy * ts, oz * ts),
                    leaf2_m if ci == 1 else leaf_m,
                    subdivisions=1,
                    scale=(1.1, 1.1, 0.92),
                )

    # Soft drifting stylized 3D clouds
    for ci, (cx0, cy0, cz0) in enumerate(((-12.0, 22.0, 13.0), (2.0, 25.0, 14.5), (14.0, 21.0, 12.5))):
        c_root = make_empty(f"Cloud_{ci}", (cx0, cy0, cz0))
        for si, (ox, oy, oz, r) in enumerate(((-1.2, 0, -0.1, 1.0), (0, 0.2, 0.35, 1.35), (1.3, -0.1, -0.05, 0.95))):
            make_sphere(f"CloudPuff_{ci}_{si}", r, (ox, oy, oz), cloud_m, c_root, subdivisions=1, scale=(1.2, 0.9, 0.75))
        kit.key(c_root, 1, loc=(cx0, cy0, cz0), interp="LINEAR")
        kit.key(c_root, kit.F(total_dur), loc=(cx0 + 5.5, cy0, cz0), interp="LINEAR")

    sky_orb = make_sphere("SkyOrb", 1.35, (-13.0, 36.0, 19.0), sky_orb_m, subdivisions=3)
    return {"sky_orb": sky_orb, "house": house}


# ------------------------------------------------------------------ 17 Non-Overlapping Procedural 3D Props
def _prop_doorbell(total_dur: float) -> dict[str, Any]:
    """Smart intercom doorbell outside + matching indoor wall chime box visible from hallway!"""
    root = make_empty("Prop_doorbell", (0.72, 2.44, 1.38))
    steel_m = make_metal_pbr("DoorbellMetal", (0.22, 0.24, 0.28))
    brass_m = make_metal_pbr("DoorbellBrass", (0.90, 0.72, 0.24), rough_min=0.18, rough_max=0.28, metallic=0.90)
    wood_m = make_cedar_pbr()
    ring_m = make_glow_pbr("doorbell_ring", "DoorbellRing", (0.10, 0.88, 1.0), (0.10, 0.88, 1.0), strength=12.0)
    lens_m = pmat("DoorbellLens", (0.04, 0.04, 0.06), rough=0.06, metallic=0.2, ior=1.50)

    # Smart exterior intercom plate + lens + glowing ring + chime box
    make_box("DoorbellPlate", (0.30, 0.12, 0.50), (0.0, 0.0, 0.0), steel_m, root, bevel=0.02)
    make_cyl("DoorbellRing", 0.095, 0.05, (0.0, -0.07, -0.06), ring_m, root, rot=(math.radians(90), 0, 0), segments=16, bevel=0.008)
    make_box("DoorbellButtonCore", (0.08, 0.04, 0.08), (0.0, -0.09, -0.06), steel_m, root, bevel=0.01)
    make_sphere("DoorbellCam", 0.05, (0.0, -0.08, 0.11), lens_m, root, subdivisions=1)
    make_cyl("DoorbellAnt", 0.016, 0.24, (0.10, 0.0, 0.32), brass_m, root, segments=8, bevel=0.0)

    make_box("ChimeBoxBody", (0.36, 0.16, 0.44), (0.38, -0.01, 0.36), wood_m, root, bevel=0.02)
    for sz in (-0.08, 0.0, 0.08):
        make_box(f"ChimeLouver_{sz}", (0.28, 0.04, 0.03), (0.38, -0.09, 0.44 + sz), steel_m, root, bevel=0.005)
    for tx in (-0.06, 0.06):
        make_cyl(f"ChimeTube_{tx}", 0.025, 0.36, (0.38 + tx, -0.06, 0.02), brass_m, root, segments=10, bevel=0.005)
    make_cyl("DoorbellConduitV", 0.02, 0.38, (0.19, 0.0, 0.18), steel_m, root, rot=(0, math.radians(45), 0), segments=8, bevel=0.0)

    # Interior hallway relay panel & glowing indicator mounted cleanly on the inside wall (Y = +0.44 local -> 2.88 world)
    make_box("HallChimeUnit", (0.32, 0.12, 0.46), (-0.02, 0.44, 0.18), wood_m, root, bevel=0.02)
    make_cyl("HallChimeRing", 0.085, 0.04, (-0.02, 0.51, 0.14), ring_m, root, rot=(math.radians(90), 0, 0), segments=14, bevel=0.006)
    make_cyl("HallChimeWire", 0.018, 0.85, (-0.02, 0.44, 0.82), steel_m, root, segments=8, bevel=0.0)
    return {"root": root, "style": "pop", "focus": (0.84, 2.38, 1.50)}


def _prop_leaky_tap_pipes(total_dur: float) -> dict[str, Any]:
    """Utility sink basin, chrome gooseneck faucet, hot/cold handles, copper/PVC pipes & gauges."""
    root = make_empty("Prop_leaky_tap_pipes", (-2.65, 2.02, 0.0))
    copper_m = make_metal_pbr("PipeCopper", (0.85, 0.45, 0.22), rough_min=0.22, rough_max=0.34, metallic=0.88)
    pvc_m = pmat("PipePVC", (0.88, 0.89, 0.90), rough=0.38, specular=0.4)
    chrome_m = make_metal_pbr("FaucetChrome", (0.86, 0.88, 0.92), rough_min=0.10, rough_max=0.18, metallic=0.95)
    porcelain_m = pmat("SinkPorcelain", (0.90, 0.92, 0.94), rough=0.16, specular=0.7)
    cabinet_m = make_cedar_pbr()
    valve_m = pmat("PipeValve", (0.90, 0.14, 0.12), rough=0.35, metallic=0.3)
    blue_m = pmat("PipeCold", (0.12, 0.42, 0.92), rough=0.35, metallic=0.3)
    dial_m = pmat("GaugeDial", (0.94, 0.94, 0.90), rough=0.25)
    water_m = make_glow_pbr("water_drop", "WaterDrop", (0.18, 0.78, 1.0), (0.18, 0.78, 1.0), strength=5.0, rough=0.06)

    # Sink cabinet frame & recessed porcelain sink basin (below height 0.96m so windows remain clear)
    make_box("SinkStandL", (0.14, 0.62, 0.84), (-0.42, 0.0, 0.42), cabinet_m, root, bevel=0.015)
    make_box("SinkStandR", (0.14, 0.62, 0.84), (0.42, 0.0, 0.42), cabinet_m, root, bevel=0.015)
    make_box("SinkBasinFloor", (0.92, 0.62, 0.10), (0.0, 0.0, 0.68), porcelain_m, root, bevel=0.015)
    make_box("SinkRimL", (0.10, 0.66, 0.24), (-0.45, 0.0, 0.80), porcelain_m, root, bevel=0.015)
    make_box("SinkRimR", (0.10, 0.66, 0.24), (0.45, 0.0, 0.80), porcelain_m, root, bevel=0.015)
    make_box("SinkRimF", (1.00, 0.10, 0.24), (0.0, -0.28, 0.80), porcelain_m, root, bevel=0.015)
    make_box("SinkRimB", (1.00, 0.12, 0.28), (0.0, 0.27, 0.82), porcelain_m, root, bevel=0.015)
    make_cyl("SinkDrain", 0.07, 0.04, (0.0, -0.02, 0.73), chrome_m, root, segments=12, bevel=0.005)

    # Brushed chrome Gooseneck Faucet + Hot/Cold lever handles
    make_cyl("FaucetBase", 0.048, 0.10, (0.0, 0.24, 0.99), chrome_m, root, segments=12, bevel=0.008)
    make_cyl("FaucetStem", 0.028, 0.34, (0.0, 0.24, 1.18), chrome_m, root, segments=12, bevel=0.005)
    make_cyl("FaucetArch", 0.026, 0.26, (0.0, 0.12, 1.35), chrome_m, root, rot=(math.radians(82), 0, 0), segments=10, bevel=0.005)
    make_cyl("FaucetSpout", 0.025, 0.14, (0.0, -0.01, 1.28), chrome_m, root, rot=(math.radians(-14), 0, 0), segments=10, bevel=0.005)
    for hx, hm in ((-0.16, valve_m), (0.16, blue_m)):
        make_cyl(f"FaucetHandlePost_{hx}", 0.032, 0.08, (hx, 0.24, 0.98), chrome_m, root, segments=10, bevel=0.005)
        make_box(f"FaucetLever_{hx}", (0.11, 0.035, 0.025), (hx + (0.04 if hx > 0 else -0.04), 0.24, 1.03), hm, root, bevel=0.006)

    # Exposed Copper + PVC Pipe Joints, Red Valve Wheels & Analog Pressure Gauges
    make_cyl("PipeCopperMainV", 0.065, 0.66, (-0.12, 0.08, 0.34), copper_m, root, segments=12, bevel=0.01)
    make_cyl("PipePvcDrainV", 0.078, 0.66, (0.14, 0.04, 0.34), pvc_m, root, segments=12, bevel=0.01)
    make_cyl("PipeElbowRing", 0.095, 0.08, (0.14, 0.04, 0.22), pvc_m, root, segments=12, bevel=0.01)
    make_cyl("PipeManifoldH", 0.055, 1.15, (0.15, 0.34, 0.56), copper_m, root, rot=(0, math.radians(90), 0), segments=12, bevel=0.01)
    make_cyl("PipeValveWheel", 0.15, 0.04, (-0.36, -0.06, 0.56), valve_m, root, rot=(math.radians(90), 0, 0), segments=12, bevel=0.005)
    make_cyl("GaugeCase", 0.14, 0.07, (-0.38, 0.26, 1.12), chrome_m, root, rot=(math.radians(90), 0, 0), segments=14, bevel=0.01)
    make_cyl("GaugeDial", 0.115, 0.02, (-0.38, 0.22, 1.12), dial_m, root, rot=(math.radians(90), 0, 0), segments=14, bevel=0.0)
    make_box("GaugeNeedle", (0.018, 0.02, 0.09), (-0.36, 0.20, 1.15), valve_m, root, rot=(0, math.radians(38), 0), bevel=0.0)

    drop = make_sphere("WaterDropMesh", 0.065, (0.0, -0.02, 1.16), water_m, root, subdivisions=1, scale=(0.8, 0.8, 1.4))
    return {"root": root, "style": "pop", "focus": (-2.65, 2.02, 1.05), "drop": drop}


def _prop_power_cables(total_dur: float) -> dict[str, Any]:
    """Hinged conduit junction box, hazard vents, steel conduit pipes & clamped ground cables."""
    root = make_empty("Prop_power_cables", (0.0, 0.0, 0.0))
    cable_m = pmat("CableBlack", (0.10, 0.10, 0.12), rough=0.45)
    hazard_m = make_hazard_pbr("CableHazardStripe")
    box_m = make_metal_pbr("CableJunction", (0.48, 0.52, 0.56))
    led_m = make_glow_pbr("cable_led", "CablePowerLed", (1.0, 0.72, 0.10), (1.0, 0.72, 0.10), strength=10.0)

    make_box("PowerJunction", (0.86, 0.64, 1.08), (-3.7, -0.4, 0.54), box_m, root, bevel=0.025)
    make_box("PowerDoorPanel", (0.72, 0.06, 0.86), (-3.7, -0.74, 0.52), box_m, root, bevel=0.015)
    make_box("PowerTrim", (0.88, 0.66, 0.16), (-3.7, -0.4, 0.98), hazard_m, root, bevel=0.015)
    make_sphere("PowerStatusLed", 0.045, (-3.48, -0.78, 0.82), led_m, root, subdivisions=1)
    for cx in (-3.92, -3.70, -3.48):
        make_cyl(f"ConduitStub_{cx}", 0.045, 0.50, (cx, -0.4, 1.30), box_m, root, segments=10, bevel=0.008)
    segs = [
        ((-3.5, -0.1, 0.10), (-3.0, 1.3, 0.12), 1.5, -0.32),
        ((-3.0, 1.3, 0.12), (-2.6, 2.2, 0.26), 1.0, -0.30),
        ((-3.8, -0.7, 0.10), (-4.4, -3.5, 0.08), 2.9, 0.20),
    ]
    for i, (a, b, length, yaw) in enumerate(segs):
        mid = ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2, (a[2] + b[2]) / 2)
        make_cyl(f"CableRun_{i}", 0.085, length, mid, cable_m, root, rot=(math.radians(90), 0, yaw), segments=10, bevel=0.0)
        make_cyl(f"CableBand_{i}", 0.098, 0.22, mid, hazard_m, root, rot=(math.radians(90), 0, yaw), segments=10, bevel=0.0)
    return {"root": root, "style": "pop", "focus": (-3.5, 0.2, 0.72)}


def _prop_cctv_camera(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_cctv_camera", (-1.42, 1.24, 2.38))
    pole_m = make_metal_pbr("CctvMetal", (0.84, 0.86, 0.90))
    dark_m = pmat("CctvLens", (0.04, 0.04, 0.06), rough=0.06, ior=1.50, specular=0.95)
    led_m = make_glow_pbr("cctv_led", "CctvLed", (1.0, 0.08, 0.08), (1.0, 0.06, 0.06), strength=14.0)

    make_cyl("CctvBracket", 0.06, 0.50, (0.0, 0.0, 0.24), pole_m, root, segments=10, bevel=0.008)
    head = make_empty("CctvHead", (0.0, -0.10, 0.50))
    head.parent = root
    make_box("CctvHousing", (0.28, 0.54, 0.24), (0.0, -0.18, 0.0), pole_m, head, bevel=0.02)
    make_cyl("CctvLensCyl", 0.09, 0.12, (0.0, -0.45, 0.0), dark_m, head, rot=(math.radians(90), 0, 0), segments=12, bevel=0.01)
    make_sphere("CctvRecLed", 0.035, (0.09, -0.45, 0.08), led_m, head, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (-1.42, 1.24, 2.75), "scanner": head}


def _prop_steel_bollards(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_steel_bollards", (0.0, -4.4, 0.0))
    steel_m = make_metal_pbr("BollardSteel", (0.98, 0.74, 0.08), rough_min=0.22, rough_max=0.34, metallic=0.88)
    hazard_m = make_hazard_pbr("BollardHazard")

    for i, bx in enumerate((-4.6, -3.3, -2.0, -0.95, 0.95, 2.1, 3.3, 4.7, 6.0)):
        make_cyl(f"BollardPost_{i}", 0.16, 1.12, (bx, 0.0, 0.56), steel_m, root, segments=12, bevel=0.015)
        make_cyl(f"BollardBand_{i}", 0.17, 0.26, (bx, 0.0, 0.86), hazard_m, root, segments=12, bevel=0.005)
        make_sphere(f"BollardCap_{i}", 0.16, (bx, 0.0, 1.12), steel_m, root, subdivisions=1)

    # Automated driveway road barrier arm paired with the bollards
    make_box("BarrierBox", (0.48, 0.48, 1.25), (2.7, -0.2, 0.62), hazard_m, root, bevel=0.025)
    make_cyl("BarrierArm", 0.06, 3.6, (4.5, -0.2, 1.05), hazard_m, root, rot=(0, math.radians(90), 0), segments=10, bevel=0.01)
    return {"root": root, "style": "pop", "focus": (1.5, -4.4, 0.8)}


def _prop_floodlight_tower(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_floodlight_tower", (5.8, -2.2, 0.0))
    mast_m = make_metal_pbr("FloodMast", (0.48, 0.52, 0.56))
    lamp_m = make_glow_pbr("flood_bulb", "FloodBulb", (1.0, 0.96, 0.76), (1.0, 0.95, 0.72), strength=10.0)

    make_box("FloodBase", (1.05, 1.05, 0.42), (0.0, 0.0, 0.21), mast_m, root, bevel=0.025)
    make_cyl("FloodPole", 0.13, 5.5, (0.0, 0.0, 2.95), mast_m, root, segments=10, bevel=0.01)
    make_box("FloodCrossbar", (2.1, 0.28, 0.24), (0.0, 0.0, 5.75), mast_m, root, bevel=0.02)
    for lx in (-0.75, -0.25, 0.25, 0.75):
        make_box(f"FloodHousing_{lx}", (0.40, 0.34, 0.32), (lx, -0.18, 5.92), mast_m, root, rot=(math.radians(28), 0, 0), bevel=0.015)
        make_box(f"FloodFace_{lx}", (0.32, 0.06, 0.24), (lx, -0.34, 5.82), lamp_m, root, rot=(math.radians(28), 0, 0), bevel=0.0)
    return {"root": root, "style": "pop", "focus": (5.4, -2.2, 3.6)}


def _prop_laser_fence(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_laser_fence", (0.0, 0.0, 0.0))
    post_m = make_metal_pbr("LaserPost", (0.18, 0.20, 0.24))
    beam_m = make_glow_pbr("laser_beam", "LaserBeam", (1.0, 0.06, 0.10), (1.0, 0.05, 0.10), strength=16.0)

    posts = [
        (-5.2, -3.4),
        (-1.6, -3.4),
        (1.6, -3.4),
        (6.4, -3.4),
        (6.4, 1.8),
        (-5.2, 1.8),
    ]
    for i, (px, py) in enumerate(posts):
        make_cyl(f"LaserPost_{i}", 0.10, 1.80, (px, py, 0.90), post_m, root, segments=10, bevel=0.01)
        make_sphere(f"LaserTip_{i}", 0.12, (px, py, 1.84), beam_m, root, subdivisions=1)

    spans = [(0, 1), (2, 3), (3, 4), (5, 0)]
    for si, (ia, ib) in enumerate(spans):
        ax, ay = posts[ia]
        bx, by = posts[ib]
        dx, dy = bx - ax, by - ay
        dist = math.hypot(dx, dy)
        yaw = math.atan2(dy, dx) + math.pi / 2.0
        mx, my = (ax + bx) / 2.0, (ay + by) / 2.0
        for rz in (0.52, 1.00, 1.48):
            make_cyl(
                f"LaserRay_{si}_{rz}",
                0.032,
                dist,
                (mx, my, rz),
                beam_m,
                root,
                rot=(math.radians(90), 0.0, yaw),
                segments=8,
                bevel=0.0,
            )
    return {"root": root, "style": "pop", "focus": (0.0, -3.4, 1.1)}


def _prop_industrial_hvac(total_dur: float) -> dict[str, Any]:
    """Louvered HVAC chiller unit with flanged manifold ducts, LED panel & spinning multi-blade fans."""
    root = make_empty("Prop_industrial_hvac", (7.6, 5.0, 0.0))
    body_m = make_metal_pbr("HvacSteel", (0.64, 0.68, 0.72))
    fan_m = make_metal_pbr("HvacFan", (0.16, 0.18, 0.22))
    copper_m = make_metal_pbr("HvacPipe", (0.82, 0.48, 0.24), metallic=0.88)
    hazard_m = make_hazard_pbr("HvacHazard")
    led_m = make_glow_pbr("hvac_led", "HvacPanelLed", (0.12, 0.96, 0.40), (0.12, 0.96, 0.40), strength=10.0)

    make_box("HvacUnit", (2.25, 3.05, 2.3), (0.0, 0.0, 1.15), body_m, root, bevel=0.03)
    make_box("HvacStripe", (2.30, 3.10, 0.22), (0.0, 0.0, 2.12), hazard_m, root, bevel=0.015)
    # Angled intake louver slats across front face (-Y) + control box
    for lz in (0.48, 0.72, 0.96, 1.20, 1.44):
        make_box(f"HvacLouver_{lz}", (1.55, 0.12, 0.08), (0.0, -1.54, lz), fan_m, root, rot=(math.radians(28), 0, 0), bevel=0.01)
    make_box("HvacCtrlBox", (0.55, 0.22, 0.65), (-0.65, -1.56, 1.72), fan_m, root, bevel=0.015)
    make_sphere("HvacCtrlLed", 0.045, (-0.65, -1.68, 1.86), led_m, root, subdivisions=1)

    make_cyl("HvacDuct", 0.38, 1.6, (-1.2, 0.0, 1.7), body_m, root, rot=(0, math.radians(90), 0), segments=12, bevel=0.015)
    make_cyl("HvacFlange", 0.46, 0.10, (-1.75, 0.0, 1.7), hazard_m, root, rot=(0, math.radians(90), 0), segments=12, bevel=0.01)
    make_cyl("HvacCopperPipe", 0.12, 1.5, (-1.2, 0.8, 0.95), copper_m, root, rot=(0, math.radians(90), 0), segments=10, bevel=0.01)

    fans = []
    for fi, fy in enumerate((-0.72, 0.72)):
        make_cyl(f"HvacShroud_{fi}", 0.60, 0.24, (0.0, fy, 2.40), fan_m, root, segments=14, bevel=0.01)
        fan_hub = make_empty(f"HvacSpin_{fi}", (0.0, fy, 2.44))
        fan_hub.parent = root
        make_cyl(f"HvacCenter_{fi}", 0.14, 0.12, (0.0, 0.0, 0.0), body_m, fan_hub, segments=10, bevel=0.01)
        for bi in range(4):
            make_box(
                f"HvacBlade_{fi}_{bi}",
                (0.96, 0.16, 0.04),
                (0.0, 0.0, 0.0),
                hazard_m,
                fan_hub,
                rot=(math.radians(14), 0.0, math.radians(bi * 45)),
                bevel=0.0,
            )
        fans.append(fan_hub)
    return {"root": root, "style": "drop", "focus": (7.6, 5.0, 1.8), "spinners": fans}


def _prop_hydraulic_crane(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_hydraulic_crane", (-7.8, 5.8, 0.0))
    crane_y = make_metal_pbr("CraneYellow", (0.98, 0.68, 0.06), rough_min=0.22, rough_max=0.35, metallic=0.85)
    crane_d = make_metal_pbr("CraneDark", (0.20, 0.22, 0.24))

    make_box("CraneBase", (2.1, 2.1, 0.55), (0.0, 0.0, 0.28), crane_d, root, bevel=0.03)
    make_box("CraneMast", (0.90, 0.90, 9.8), (0.0, 0.0, 5.2), crane_y, root, bevel=0.025)
    boom = make_empty("CraneBoomPivot", (0.0, 0.0, 10.1))
    boom.parent = root
    make_box("CraneJib", (8.2, 0.60, 0.60), (2.2, -1.0, 0.0), crane_y, boom, rot=(0, 0, math.radians(-20)), bevel=0.02)
    make_box("CraneCounter", (1.5, 1.0, 0.85), (-1.4, 0.5, -0.1), crane_d, boom, rot=(0, 0, math.radians(-20)), bevel=0.02)
    make_cyl("CraneCable", 0.045, 3.2, (4.8, -2.0, -1.7), crane_d, boom, segments=8, bevel=0.0)
    make_box("CraneHookBlock", (0.44, 0.44, 0.52), (4.8, -2.0, -3.3), crane_y, boom, bevel=0.02)
    return {"root": root, "style": "drop", "focus": (-5.5, 5.2, 5.5), "boom": boom}


def _prop_guard_tower(total_dur: float) -> dict[str, Any]:
    """Cross-braced guard tower with steel access ladder, perimeter railings & searchlight."""
    root = make_empty("Prop_guard_tower", (-5.6, 0.0, 0.0))
    steel_m = make_metal_pbr("TowerSteel", (0.36, 0.40, 0.44))
    booth_m = pmat("TowerBooth", (0.26, 0.34, 0.26), rough=0.45, metallic=0.35)
    glass_m = make_glow_pbr("tower_glass", "TowerGlass", (0.06, 0.12, 0.18), (1.0, 0.82, 0.36), strength=6.0, rough=0.06, ior=1.50)
    beacon_m = make_glow_pbr("tower_spot", "TowerSpot", (1.0, 0.42, 0.08), (1.0, 0.42, 0.08), strength=12.0)

    for lx in (-0.82, 0.82):
        for ly in (-0.82, 0.82):
            make_cyl(f"TowerLeg_{lx}_{ly}", 0.11, 4.5, (lx, ly, 2.25), steel_m, root, segments=8, bevel=0.01)
    # Horizontal mid-collar + cross-bracing struts
    for hz in (1.45, 3.05):
        for sy in (-0.82, 0.82):
            make_box(f"TowerCollarX_{hz}_{sy}", (1.68, 0.08, 0.08), (0.0, sy, hz), steel_m, root, bevel=0.0)
        for sx in (-0.82, 0.82):
            make_box(f"TowerCollarY_{hz}_{sx}", (0.08, 1.68, 0.08), (sx, 0.0, hz), steel_m, root, bevel=0.0)
    make_box("TowerBraceFront", (2.15, 0.07, 0.07), (0.0, -0.82, 2.25), steel_m, root, rot=(0, math.radians(44), 0), bevel=0.0)
    make_box("TowerBraceBack", (2.15, 0.07, 0.07), (0.0, 0.82, 2.25), steel_m, root, rot=(0, math.radians(-44), 0), bevel=0.0)

    # Inclined Access Ladder on +X side with rails & 8 rungs
    for ly in (-0.24, 0.24):
        make_cyl(f"TowerLadderRail_{ly}", 0.04, 4.65, (1.18, ly, 2.25), steel_m, root, rot=(0, math.radians(-10), 0), segments=8, bevel=0.0)
    for ri in range(8):
        rz = 0.45 + ri * 0.52
        rx = 1.52 - ri * 0.09
        make_cyl(f"TowerLadderRung_{ri}", 0.025, 0.48, (rx, 0.0, rz), steel_m, root, rot=(math.radians(90), 0, 0), segments=8, bevel=0.0)

    make_box("TowerDeck", (2.5, 2.5, 0.24), (0.0, 0.0, 4.5), steel_m, root, bevel=0.025)
    # Perimeter Deck Guardrails
    for ry in (-1.18, 1.18):
        make_box(f"TowerRailX_{ry}", (2.40, 0.06, 0.06), (0.0, ry, 5.20), steel_m, root, bevel=0.008)
    for rx in (-1.18, 1.18):
        make_box(f"TowerRailY_{rx}", (0.06, 2.40, 0.06), (rx, 0.0, 5.20), steel_m, root, bevel=0.008)
    for px in (-1.18, 1.18):
        for py in (-1.18, 1.18):
            make_cyl(f"TowerPost_{px}_{py}", 0.045, 0.72, (px, py, 4.86), steel_m, root, segments=8, bevel=0.005)

    make_box("TowerCabin", (1.9, 1.9, 1.70), (0.0, 0.0, 5.45), booth_m, root, bevel=0.025)
    make_box("TowerWindow", (1.98, 1.98, 0.50), (0.0, 0.0, 5.70), glass_m, root, bevel=0.0)
    make_box("TowerRoof", (2.3, 2.3, 0.20), (0.0, 0.0, 6.42), steel_m, root, bevel=0.02)
    make_cyl("TowerSearchHousing", 0.24, 0.38, (0.0, -0.98, 6.32), steel_m, root, rot=(math.radians(90), 0, 0), segments=10, bevel=0.01)
    make_sphere("TowerSpot", 0.20, (0.0, -1.16, 6.32), beacon_m, root, subdivisions=1)
    return {"root": root, "style": "drop", "focus": (-5.6, 0.0, 4.2)}


def _prop_radar_dome(total_dur: float) -> dict[str, Any]:
    """Steel lattice truss tower + railed catwalk + geodesic radome + rotating radar array."""
    root = make_empty("Prop_radar_dome", (0.0, 5.0, 4.95))
    white_m = pmat("RadarWhite", (0.90, 0.92, 0.94), rough=0.28, specular=0.6)
    base_m = make_metal_pbr("RadarBase", (0.34, 0.38, 0.42))
    accent_m = pmat("RadarOrange", (0.98, 0.42, 0.08), rough=0.32)
    scan_m = make_translucent_glow_shader("radar_scan", "RadarScanGreen", (0.14, 1.0, 0.40), strength=5.0, opacity=0.16)

    # Steel lattice truss tower legs + horizontal frames + X-bracing struts
    for lx in (-0.68, 0.68):
        for ly in (-0.68, 0.68):
            make_cyl(f"RadarLeg_{lx}_{ly}", 0.085, 1.60, (lx, ly, 0.05), base_m, root, segments=8, bevel=0.01)
    for tz in (-0.30, 0.28):
        for sy in (-0.68, 0.68):
            make_box(f"RadarTrussX_{tz}_{sy}", (1.38, 0.07, 0.07), (0.0, sy, tz), base_m, root, bevel=0.0)
        for sx in (-0.68, 0.68):
            make_box(f"RadarTrussY_{tz}_{sx}", (0.07, 1.38, 0.07), (sx, 0.0, tz), base_m, root, bevel=0.0)
    make_box("RadarCrossFrontA", (1.82, 0.06, 0.06), (0.0, -0.68, 0.05), base_m, root, rot=(0, math.radians(42), 0), bevel=0.0)
    make_box("RadarCrossFrontB", (1.82, 0.06, 0.06), (0.0, -0.68, 0.05), base_m, root, rot=(0, math.radians(-42), 0), bevel=0.0)

    make_box("RadarPlatform", (1.95, 1.95, 0.20), (0.0, 0.0, 0.86), base_m, root, bevel=0.02)
    make_box("RadarRailF", (1.92, 0.05, 0.05), (0.0, -0.94, 1.30), base_m, root, bevel=0.0)
    make_cyl("RadarPedestal", 0.92, 0.62, (0.0, 0.0, 1.24), base_m, root, segments=14, bevel=0.015)
    make_sphere("RadarRadome", 1.22, (0.0, 0.0, 2.20), white_m, root, subdivisions=2)
    spinner = make_empty("RadarSpinner", (0.0, 0.0, 3.55))
    spinner.parent = root
    make_cyl("RadarMast", 0.15, 0.52, (0.0, 0.0, -0.20), base_m, spinner, segments=10, bevel=0.01)
    make_box("RadarBar", (2.9, 0.32, 0.50), (0.0, 0.0, 0.12), accent_m, spinner, bevel=0.02)
    make_box("RadarBackFin", (1.0, 0.38, 0.32), (0.0, 0.0, 0.12), white_m, spinner, bevel=0.015)
    make_radar_wedge("RadarScanSweep", radius=6.8, angle_deg=24.0, height=0.22, loc=(0.0, 0.0, 0.08), material=scan_m, parent=spinner)
    return {"root": root, "style": "pop", "focus": (0.0, 5.0, 7.2), "spinners": [spinner]}


def _prop_satellite_dish(total_dur: float) -> dict[str, Any]:
    """Ribbed parabolic satellite dish with azimuth gimbal yoke & tripod feed horn."""
    root = make_empty("Prop_satellite_dish", (4.7, 5.2, 2.95))
    white_m = pmat("DishWhite", (0.90, 0.92, 0.94), rough=0.30, specular=0.6)
    steel_m = make_metal_pbr("DishSteel", (0.40, 0.44, 0.48))
    tip_m = make_glow_pbr("dish_tip", "DishTip", (0.94, 0.20, 0.12), (1.0, 0.22, 0.12), strength=10.0)

    make_cyl("DishBase", 0.92, 0.50, (0.0, 0.0, 0.25), steel_m, root, segments=12, bevel=0.015)
    make_cyl("DishNeck", 0.28, 1.05, (0.0, 0.0, 0.90), steel_m, root, segments=10, bevel=0.01)
    make_box("DishYoke", (1.15, 0.24, 0.22), (0.0, 0.0, 1.42), steel_m, root, bevel=0.015)
    head = make_empty("DishHead", (0.0, 0.0, 1.65))
    head.parent = root
    make_parabolic_dish(
        "DishBowl",
        radius=1.70,
        depth=0.64,
        loc=(0.0, 0.0, 0.0),
        material=white_m,
        parent=head,
        rot=(math.radians(52), 0.0, 0.0),
    )
    # Structural ribs behind the dish + tripod feed horn struts
    for ang_deg in (0, 60, 120):
        make_box(
            f"DishBackRib_{ang_deg}",
            (2.85, 0.12, 0.14),
            (0.0, 0.10, -0.06),
            steel_m,
            head,
            rot=(math.radians(52), 0.0, math.radians(ang_deg)),
            bevel=0.01,
        )
    make_cyl(
        "DishHorn",
        0.08,
        1.15,
        (0.0, -0.45, 0.36),
        steel_m,
        head,
        rot=(math.radians(52), 0.0, 0.0),
        segments=8,
        bevel=0.0,
    )
    make_sphere("DishFeed", 0.17, (0.0, -0.90, 0.70), tip_m, head, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (4.7, 5.2, 4.5), "scanner": head}


def _prop_drone_turret(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_drone_turret", (2.6, 0.4, 0.0))
    armor_m = make_metal_pbr("TurretArmor", (0.24, 0.28, 0.34))
    barrel_m = make_metal_pbr("TurretBarrel", (0.12, 0.14, 0.16), rough_min=0.18, rough_max=0.28, metallic=0.90)
    eye_m = make_glow_pbr("turret_eye", "TurretEye", (1.0, 0.14, 0.10), (1.0, 0.10, 0.08), strength=14.0)

    for a in (0, 120, 240):
        rad = math.radians(a)
        make_cyl(
            f"TurretLeg_{a}",
            0.09,
            1.05,
            (math.cos(rad) * 0.38, math.sin(rad) * 0.38, 0.42),
            armor_m,
            root,
            rot=(math.sin(rad) * 0.35, -math.cos(rad) * 0.35, 0),
            segments=8,
            bevel=0.0,
        )
    head = make_empty("TurretHead", (0.0, 0.0, 0.96))
    head.parent = root
    make_box("TurretPod", (0.70, 0.80, 0.46), (0.0, 0.0, 0.0), armor_m, head, bevel=0.025)
    make_sphere("TurretSensor", 0.15, (0.0, -0.38, 0.05), eye_m, head, subdivisions=1)
    for bx in (-0.17, 0.17):
        make_cyl(f"TurretGun_{bx}", 0.055, 0.82, (bx, -0.66, -0.02), barrel_m, head, rot=(math.radians(90), 0, 0), segments=10, bevel=0.005)

    drone_orbit = make_empty("DroneOrbit", (-2.6, 1.0, 4.4))
    drone_orbit.parent = root
    make_sphere("MiniDroneBody", 0.24, (1.8, 0.0, 0.0), armor_m, drone_orbit, subdivisions=1, scale=(1.2, 1.2, 0.6))
    make_sphere("MiniDroneEye", 0.09, (1.8, -0.22, 0.0), eye_m, drone_orbit, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (2.6, 0.4, 1.2), "scanner": head, "spinners": [drone_orbit]}


def _prop_cooling_tower(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_cooling_tower", (7.8, 13.0, 0.0))
    tower_m = make_concrete_pbr("CoolConcrete", (0.62, 0.64, 0.66), (0.76, 0.78, 0.80), scale=4.0)
    rim_m = make_hazard_pbr("CoolRimHazard")
    steam_m = make_translucent_glow_shader("cool_steam", "CoolSteamMist", (0.95, 0.97, 1.0), strength=0.45, opacity=0.22)

    make_cyl("CoolBaseCone", 3.4, 5.0, (0.0, 0.0, 2.5), tower_m, root, segments=18, radius_top=2.1, bevel=0.03)
    make_cyl("CoolTopCone", 2.1, 5.4, (0.0, 0.0, 7.7), tower_m, root, segments=18, radius_top=2.7, bevel=0.03)
    make_cyl("CoolRimRing", 2.78, 0.42, (0.0, 0.0, 10.35), rim_m, root, segments=18, bevel=0.02)

    steam_puff = make_empty("CoolSteamGroup", (0.0, 0.0, 10.6))
    steam_puff.parent = root
    for i, (sx, sy, sz, sr) in enumerate(((0, 0, 0.3, 1.15), (-0.7, 0.3, 1.2, 0.95), (0.6, -0.25, 1.9, 1.05))):
        make_sphere(f"SteamPuff_{i}", sr, (sx, sy, sz), steam_m, steam_puff, subdivisions=2, scale=(1.1, 1.1, 0.72))
    return {"root": root, "style": "drop", "focus": (7.8, 13.0, 6.2), "steam": steam_puff}


def _prop_blast_doors(total_dur: float) -> dict[str, Any]:
    """Twin armored interlocking blast door leaves, piston bolts, vault wheel & garage shield."""
    root = make_empty("Prop_blast_doors", (0.0, 0.0, 0.0))
    steel_m = make_metal_pbr("BlastSteel", (0.30, 0.34, 0.38))
    bolt_m = make_metal_pbr("BlastBolt", (0.76, 0.78, 0.82), metallic=0.92)
    hazard_m = make_hazard_pbr("BlastHazard")
    red_m = make_glow_pbr("blast_lock", "BlastLock", (0.90, 0.10, 0.10), (1.0, 0.10, 0.08), strength=10.0)

    make_box("BlastPorchFrame", (3.30, 0.50, 2.74), (0.0, 1.22, 1.37), steel_m, root, bevel=0.03)
    make_box("BlastPorchLeafL", (1.26, 0.56, 2.34), (-0.65, 1.20, 1.20), hazard_m, root, bevel=0.025)
    make_box("BlastPorchLeafR", (1.26, 0.56, 2.34), (0.65, 1.20, 1.20), hazard_m, root, bevel=0.025)
    make_box("BlastPorchCross", (2.38, 0.64, 0.28), (0.0, 1.20, 1.22), steel_m, root, bevel=0.02)
    for bz in (0.42, 2.02):
        make_cyl(f"BlastPiston_{bz}", 0.08, 2.15, (0.0, 0.90, bz), bolt_m, root, rot=(0, math.radians(90), 0), segments=10, bevel=0.01)
    make_cyl("BlastWheel", 0.34, 0.16, (0.0, 0.84, 1.22), red_m, root, rot=(math.radians(90), 0, 0), segments=14, bevel=0.015)

    make_box("BlastGarageSlab", (2.68, 0.38, 2.12), (4.7, 2.94, 1.06), steel_m, root, bevel=0.025)
    make_box("BlastGarageBar", (2.74, 0.42, 0.26), (4.7, 2.94, 1.06), hazard_m, root, bevel=0.02)
    return {"root": root, "style": "drop", "focus": (1.0, 1.5, 1.4)}


def _prop_concrete_dome(total_dur: float) -> dict[str, Any]:
    """Oversized segmented clamshell containment dome enclosing the entire house + garage without roof clipping."""
    root = make_empty("Prop_concrete_dome", (1.2, 4.4, 0.0))
    bunker_m = make_concrete_pbr("BunkerConcrete", (0.58, 0.56, 0.52), (0.74, 0.72, 0.67), scale=5.0)
    rib_m = make_metal_pbr("BunkerRib", (0.36, 0.38, 0.42))
    hazard_m = make_hazard_pbr("BunkerAirlockHazard")
    slit_m = make_glow_pbr("bunker_slit", "BunkerSlit", (0.08, 0.09, 0.11), (1.0, 0.52, 0.12), strength=8.0)

    make_cyl("BunkerLowerRing", 7.25, 3.6, (0.0, 0.0, 1.8), bunker_m, root, segments=18, radius_top=6.60, bevel=0.04)
    make_cyl("BunkerUpperDome", 6.60, 3.4, (0.0, 0.0, 5.25), bunker_m, root, segments=18, radius_top=2.95, bevel=0.04)
    make_cyl("BunkerCrownCap", 3.05, 0.68, (0.0, 0.0, 7.20), rib_m, root, segments=16, radius_top=2.10, bevel=0.03)
    make_box("BunkerPortFront", (4.1, 1.4, 3.3), (-0.8, -6.55, 1.65), rib_m, root, bevel=0.03)
    make_box("BunkerPortHazard", (3.6, 1.46, 0.38), (-0.8, -6.58, 3.08), hazard_m, root, bevel=0.02)
    make_box("BunkerSlitL", (1.5, 0.28, 0.28), (-3.5, -6.45, 2.35), slit_m, root, rot=(0, 0, math.radians(-28)), bevel=0.0)
    make_box("BunkerSlitR", (1.5, 0.28, 0.28), (2.2, -6.45, 2.35), slit_m, root, rot=(0, 0, math.radians(28)), bevel=0.0)

    for ang_deg in (30, 90, 150, 210, 270, 330):
        rad = math.radians(ang_deg)
        make_box(
            f"DomeButtress_{ang_deg}",
            (0.46, 0.92, 3.6),
            (math.sin(rad) * 7.05, -math.cos(rad) * 7.05, 1.8),
            rib_m,
            root,
            rot=(math.radians(9), 0.0, rad),
            bevel=0.03,
        )

    clamshell_ring = make_empty("ClamshellRing", (0.0, 0.0, 4.9))
    clamshell_ring.parent = root
    for ang_deg in (0, 60, 120, 180, 240, 300):
        rad = math.radians(ang_deg)
        make_box(
            f"DomeRib_{ang_deg}",
            (0.38, 0.50, 3.6),
            (math.sin(rad) * 4.85, -math.cos(rad) * 4.85, 0.25),
            rib_m,
            clamshell_ring,
            rot=(math.radians(-42), 0.0, rad),
            bevel=0.03,
        )
    return {"root": root, "style": "drop", "focus": (1.0, 4.0, 4.2), "spinners": [clamshell_ring]}


def _prop_warning_beacon(total_dur: float) -> dict[str, Any]:
    root = make_empty("Prop_warning_beacon", (0.0, 0.0, 0.0))
    pole_m = make_metal_pbr("BeaconPole", (0.20, 0.22, 0.24))
    strobe_m = make_glow_pbr("warning_strobe", "BeaconStrobe", (1.0, 0.10, 0.06), (1.0, 0.08, 0.05), strength=18.0)

    positions = [
        (-3.2, 1.2, 2.85),
        (3.2, 1.2, 2.85),
        (-5.2, -3.4, 1.98),
        (6.4, -3.4, 1.98),
    ]
    bulbs = []
    for i, (bx, by, bz) in enumerate(positions):
        make_cyl(f"BeaconBase_{i}", 0.14, 0.45, (bx, by, bz - 0.22), pole_m, root, segments=10, bevel=0.01)
        bulb = make_sphere(f"BeaconBulb_{i}", 0.26, (bx, by, bz + 0.10), strobe_m, root, subdivisions=1)
        bulbs.append(bulb)
    return {"root": root, "style": "pop", "focus": (0.0, 0.0, 2.6), "bulbs": bulbs}


def _prop_drip_shield(total_dur: float) -> dict[str, Any]:
    """Weatherproof galvanized hood & sealed junction gasket mounted over the doorbell button."""
    root = make_empty("Prop_drip_shield", (0.72, 2.40, 1.44))
    steel_m = make_metal_pbr("DripSteel", (0.58, 0.62, 0.66), rough_min=0.20, rough_max=0.32, metallic=0.88)
    rubber_m = pmat("DripRubber", (0.10, 0.11, 0.13), rough=0.82)
    make_box("DripSealBack", (0.40, 0.10, 0.58), (0.0, 0.02, -0.04), rubber_m, root, bevel=0.01)
    make_box("DripBoxSideL", (0.05, 0.24, 0.54), (-0.19, -0.05, -0.04), steel_m, root, bevel=0.008)
    make_box("DripBoxSideR", (0.05, 0.24, 0.54), (0.19, -0.05, -0.04), steel_m, root, bevel=0.008)
    make_box("DripSlopedHood", (0.46, 0.34, 0.06), (0.0, -0.08, 0.25), steel_m, root, rot=(math.radians(22), 0, 0), bevel=0.01)
    return {"root": root, "style": "pop", "focus": (0.72, 2.34, 1.48)}


def _prop_upstairs_chime(total_dur: float) -> dict[str, Any]:
    """Exterior armored conduit wire climbing into the open upstairs dormer & brass chime box."""
    root = make_empty("Prop_upstairs_chime", (0.0, 0.0, 0.0))
    cable_m = pmat("UpstairsWire", (0.10, 0.11, 0.13), rough=0.50, metallic=0.25)
    cedar_m = make_cedar_pbr()
    brass_m = make_metal_pbr("UpstairsBrass", (0.90, 0.72, 0.24), metallic=0.90)
    led_m = make_glow_pbr("upstairs_chime", "UpstairsChimeLED", (0.20, 0.85, 1.0), (0.20, 0.85, 1.0), strength=10.0)

    # Conduit wire running up right siding bay cleanly onto open dormer sill (Y=2.04, Z=3.52)
    make_cyl("UpWireLowerV", 0.026, 1.25, (0.72, 2.48, 2.05), cable_m, root, segments=8, bevel=0.0)
    make_cyl("UpWireLedgeH", 0.026, 0.68, (0.48, 2.26, 2.72), cable_m, root, rot=(math.radians(42), math.radians(38), 0), segments=8, bevel=0.0)
    make_cyl("UpWireUpperV", 0.026, 0.90, (0.24, 2.02, 3.16), cable_m, root, segments=8, bevel=0.0)
    # Upstairs landing chime unit visible right through the open dormer window
    make_box("UpstairsChimeBox", (0.48, 0.14, 0.56), (0.0, 4.44, 3.88), cedar_m, root, bevel=0.02)
    make_cyl("UpstairsChimeBell", 0.12, 0.06, (0.0, 4.35, 3.92), brass_m, root, rot=(math.radians(90), 0, 0), segments=14, bevel=0.008)
    make_sphere("UpstairsChimeGem", 0.045, (0.0, 4.32, 3.72), led_m, root, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (0.0, 3.8, 3.86)}


def _prop_security_booth(total_dur: float) -> dict[str, Any]:
    """Concrete checkpoint booth & striped boom gate blocking the suburban street."""
    root = make_empty("Prop_security_booth", (-1.8, -8.8, 0.0))
    concrete_m = make_concrete_pbr("BoothConcrete", (0.56, 0.56, 0.58), (0.72, 0.72, 0.74), scale=4.5)
    hazard_m = make_hazard_pbr("BoomHazard")
    glass_m = make_glow_pbr("booth_win", "BoothWin", (0.08, 0.14, 0.22), (1.0, 0.84, 0.42), strength=7.0, rough=0.08)

    make_box("BoothBase", (2.1, 1.8, 0.24), (0.0, 0.0, 0.12), concrete_m, root, bevel=0.02)
    make_box("BoothWalls", (1.85, 1.55, 2.15), (0.0, 0.0, 1.32), concrete_m, root, bevel=0.025)
    make_box("BoothWinBand", (1.90, 1.60, 0.66), (0.0, 0.0, 1.78), glass_m, root, bevel=0.0)
    make_box("BoothRoof", (2.25, 1.95, 0.18), (0.0, 0.0, 2.48), concrete_m, root, bevel=0.025)
    # Boom gate pedestal + striped barrier arm across road lanes
    make_box("GatePedestal", (0.45, 0.45, 1.05), (1.35, -0.6, 0.52), hazard_m, root, bevel=0.02)
    arm = make_empty("GateArmPivot", (1.35, -0.6, 0.92))
    arm.parent = root
    make_box("GateBarArm", (0.14, 5.6, 0.14), (0.0, -2.55, 0.0), hazard_m, arm, bevel=0.015)
    return {"root": root, "style": "drop", "focus": (-1.2, -9.2, 1.5), "boom": arm}


def _prop_traffic_backup(total_dur: float) -> dict[str, Any]:
    """Queue of backed-up suburban vehicles stranded along both sides of the street checkpoint."""
    root = make_empty("Prop_traffic_backup", (0.0, 0.0, 0.0))
    head_m = make_glow_pbr("traf_head", "TrafficHead", (1.0, 0.98, 0.86), (1.0, 0.96, 0.80), strength=8.0)
    tail_m = make_glow_pbr("traf_tail", "TrafficTail", (0.95, 0.08, 0.06), (1.0, 0.08, 0.06), strength=10.0)
    fleet = [
        ("TrafCar1", (-17.2, -8.8, 0.0), 1.5, (0.20, 0.48, 0.86)),
        ("TrafCar2", (-22.0, -8.7, 0.0), -2.0, (0.92, 0.64, 0.14)),
        ("TrafCar3", (-26.8, -8.9, 0.0), 3.0, (0.78, 0.80, 0.84)),
        ("TrafCar4", (-31.5, -8.8, 0.0), -1.0, (0.22, 0.64, 0.34)),
        ("TrafCar5", (5.4, -11.9, 0.0), 178.0, (0.84, 0.22, 0.20)),
        ("TrafCar6", (15.2, -12.0, 0.0), -179.0, (0.26, 0.56, 0.72)),
        ("TrafCar7", (20.2, -11.8, 0.0), 177.0, (0.90, 0.88, 0.82)),
        ("TrafCar8", (25.0, -11.9, 0.0), 180.0, (0.48, 0.24, 0.62)),
    ]
    for cname, cloc, cyaw, ccol in fleet:
        car_r = make_car(cname, cloc, cyaw, ccol, head_m, tail_m)
        car_r.parent = root
    return {"root": root, "style": "pop", "focus": (-10.0, -10.2, 1.5)}


def _prop_dome_hatch(total_dur: float) -> dict[str, Any]:
    """Twin armored upper dome clamshell hatch shields that clamp tight and slide open on finale."""
    root = make_empty("Prop_dome_hatch", (1.2, 4.4, 0.0))
    armor_m = make_concrete_pbr("HatchConcrete", (0.58, 0.56, 0.52), (0.74, 0.72, 0.67), scale=5.0)
    hazard_m = make_hazard_pbr("HatchHazard")
    hatch_l = make_box("DomeHatchL", (3.2, 6.2, 1.5), (-1.65, 0.0, 7.15), armor_m, root, rot=(0, math.radians(-14), 0), bevel=0.04)
    hatch_r = make_box("DomeHatchR", (3.2, 6.2, 1.5), (1.65, 0.0, 7.15), armor_m, root, rot=(0, math.radians(14), 0), bevel=0.04)
    make_box("DomeHatchLipL", (0.28, 6.2, 0.28), (0.0, 0.0, 7.82), hazard_m, root, bevel=0.02)
    return {"root": root, "style": "drop", "focus": (1.2, 4.4, 6.8), "hatch_l": hatch_l, "hatch_r": hatch_r}


def _prop_package_box(total_dur: float) -> dict[str, Any]:
    """Textured cardboard delivery package with cyan tape, shipping label & pulsing alert marker."""
    root = make_empty("Prop_package_box", (0.04, 1.48, 0.24))
    cardboard_m = make_cedar_pbr()
    tape_m = pmat("PackageTape", (0.08, 0.68, 0.94), rough=0.22, specular=0.65)
    label_m = pmat("PackageLabel", (0.96, 0.96, 0.94), rough=0.45)
    ink_m = pmat("PackageInk", (0.10, 0.12, 0.14), rough=0.50)
    alert_m = make_glow_pbr("pkg_alert", "PackageAlertGlow", (1.0, 0.22, 0.06), (1.0, 0.22, 0.06), strength=10.0)

    make_box("PackageCarton", (0.56, 0.44, 0.36), (0.0, 0.0, 0.18), cardboard_m, root, rot=(0, 0, math.radians(8)), bevel=0.015)
    make_box("PackageTapeTop", (0.58, 0.11, 0.38), (0.0, 0.0, 0.18), tape_m, root, rot=(0, 0, math.radians(8)), bevel=0.005)
    make_box("PackageLabel", (0.19, 0.14, 0.02), (0.12, -0.09, 0.365), label_m, root, rot=(0, 0, math.radians(8)), bevel=0.002)
    make_box("PackageBarcode", (0.12, 0.04, 0.025), (0.12, -0.09, 0.372), ink_m, root, rot=(0, 0, math.radians(8)), bevel=0.0)
    marker = make_cyl("PackageAlertArrow", 0.09, 0.22, (0.0, 0.0, 0.64), alert_m, root, radius_top=0.01, rot=(math.radians(180), 0, 0), segments=8, bevel=0.008)
    return {"root": root, "style": "pop", "focus": (0.04, 1.48, 0.48), "bulbs": [marker]}


def _prop_thermostat_wall(total_dur: float) -> dict[str, Any]:
    """Glowing digital smart wall thermostat + spinning entryway ceiling fan for HVAC/fan/bulb topics."""
    root = make_empty("Prop_thermostat_wall", (1.36, 3.65, 1.48))
    case_m = make_metal_pbr("ThermoChrome", (0.86, 0.88, 0.92), rough_min=0.14, rough_max=0.22, metallic=0.90)
    dial_m = make_glow_pbr("thermo_glow", "ThermoScreenGlow", (0.08, 0.88, 1.0), (1.0, 0.42, 0.08), strength=10.0)
    blade_m = make_cedar_pbr()

    make_cyl("ThermoRingOuter", 0.18, 0.07, (0.0, 0.0, 0.0), case_m, root, rot=(0, math.radians(90), 0), segments=18, bevel=0.01)
    ring_glow = make_cyl("ThermoGlowFace", 0.135, 0.08, (-0.01, 0.0, 0.0), dial_m, root, rot=(0, math.radians(90), 0), segments=16, bevel=0.005)
    make_box("ThermoConduit", (0.04, 0.04, 1.50), (0.02, 0.0, -0.75), case_m, root, bevel=0.005)

    # Overhead spinning ceiling fan relative to thermostat root inside hallway
    fan_hub = make_empty("EntryCeilingFan", (-1.36, 0.20, 1.48))
    fan_hub.parent = root
    make_cyl("CeilingFanMotor", 0.14, 0.14, (0.0, 0.0, 0.04), case_m, fan_hub, segments=14, bevel=0.01)
    for b_idx in range(4):
        ang = b_idx * (math.pi * 0.5)
        bx = math.cos(ang) * 0.44
        by = math.sin(ang) * 0.44
        make_box(f"CeilingFanBlade_{b_idx}", (0.68, 0.16, 0.025), (bx, by, 0.0), blade_m, fan_hub, rot=(math.radians(8), 0.0, ang), bevel=0.006)
    return {"root": root, "style": "pop", "focus": (1.36, 3.65, 1.48), "bulbs": [ring_glow], "spinners": [fan_hub]}


def _prop_trash_bin(total_dur: float) -> dict[str, Any]:
    """Tipped emerald suburban trash bin with spilled lid, cans, and glowing critter eyes."""
    root = make_empty("Prop_trash_bin", (2.45, -2.15, 0.0))
    bin_m = pmat("TrashBinGreen", (0.08, 0.54, 0.24), rough=0.38, specular=0.45)
    dark_m = pmat("TrashLidDark", (0.14, 0.16, 0.18), rough=0.50)
    can_m = make_metal_pbr("TrashCanSilver", (0.85, 0.87, 0.90), rough_min=0.18, rough_max=0.28, metallic=0.88)
    soda_m = pmat("TrashSodaRed", (0.88, 0.10, 0.12), rough=0.22, metallic=0.4)
    eye_m = make_glow_pbr("critter_eye", "CritterEyeGlow", (1.0, 0.85, 0.08), (1.0, 0.85, 0.08), strength=14.0)

    make_box("TrashBinBody", (0.68, 0.68, 0.98), (0.0, 0.0, 0.52), bin_m, root, rot=(math.radians(14), math.radians(10), math.radians(-16)), bevel=0.03)
    make_box("TrashBinLid", (0.74, 0.72, 0.09), (0.28, -0.35, 0.98), dark_m, root, rot=(math.radians(-42), math.radians(18), math.radians(24)), bevel=0.02)
    make_cyl("TrashWheelL", 0.11, 0.06, (-0.36, 0.22, 0.11), dark_m, root, rot=(0, math.radians(90), 0), segments=12, bevel=0.01)
    make_cyl("TrashWheelR", 0.11, 0.06, (0.36, 0.22, 0.11), dark_m, root, rot=(0, math.radians(90), 0), segments=12, bevel=0.01)
    make_cyl("SpilledCan1", 0.055, 0.16, (-0.52, -0.42, 0.06), soda_m, root, rot=(math.radians(82), 0, math.radians(32)), segments=10, bevel=0.005)
    make_cyl("SpilledCan2", 0.055, 0.16, (-0.28, -0.58, 0.06), can_m, root, rot=(math.radians(88), 0, math.radians(-24)), segments=10, bevel=0.005)
    eye_l = make_sphere("CritterEyeL", 0.042, (-0.06, -0.24, 0.96), eye_m, root, subdivisions=1)
    eye_r = make_sphere("CritterEyeR", 0.042, (0.09, -0.24, 0.96), eye_m, root, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (2.45, -2.15, 0.65), "bulbs": [eye_l, eye_r]}


def _prop_driveway_car(total_dur: float) -> dict[str, Any]:
    """Glossy driveway hero car with flashing red check-engine/alarm lights for car/driveway topics."""
    root = make_empty("Prop_driveway_car", (4.65, -1.15, 0.05))
    head_m = make_glow_pbr("car_alarm_head", "CarAlarmHead", (1.0, 0.92, 0.68), (1.0, 0.88, 0.55), strength=10.0)
    tail_m = make_glow_pbr("car_alarm_tail", "CarAlarmTail", (1.0, 0.08, 0.04), (1.0, 0.08, 0.04), strength=14.0)

    car_empty = make_car(
        "DrivewayHeroCar",
        (0.0, 0.0, 0.0),
        yaw_deg=-90.0,
        paint_color=(0.86, 0.05, 0.06),
        headlight_m=head_m,
        taillight_m=tail_m,
    )
    car_empty.parent = root
    beacon = make_sphere("CheckEngineBeacon", 0.13, (0.0, -1.05, 1.06), tail_m, root, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (4.65, -1.15, 0.72), "bulbs": [beacon]}


def _prop_squeaky_door(total_dur: float) -> dict[str, Any]:
    """Giant chrome oil can, pulsing squeak rings & warning brace aimed at the front door hinges."""
    root = make_empty("Prop_squeaky_door", (-0.52, 2.28, 1.18))
    chrome_m = make_metal_pbr("OilCanChrome", (0.88, 0.90, 0.94), rough_min=0.14, rough_max=0.22, metallic=0.94)
    red_m = pmat("OilCanRed", (0.94, 0.14, 0.08), rough=0.26, metallic=0.35)
    glow_m = make_glow_pbr("squeak_glow", "SqueakPulse", (1.0, 0.28, 0.06), (1.0, 0.28, 0.06), strength=14.0)

    make_cyl("OilCanBody", 0.20, 0.34, (-0.18, -0.34, -0.77), red_m, root, segments=14, bevel=0.02)
    make_cyl("OilCanSpout", 0.04, 0.42, (-0.10, -0.26, -0.49), chrome_m, root, rot=(math.radians(32), math.radians(18), 0), segments=10, radius_top=0.012, bevel=0.0)
    make_box("OilCanHandle", (0.14, 0.06, 0.24), (-0.36, -0.34, -0.75), chrome_m, root, bevel=0.01)
    h1 = make_sphere("HingeAlertTop", 0.11, (0.04, 0.08, 0.48), glow_m, root, subdivisions=1)
    h2 = make_sphere("HingeAlertBot", 0.11, (0.04, 0.08, -0.26), glow_m, root, subdivisions=1)
    make_box("DoorWedge", (0.28, 0.42, 0.16), (0.36, -0.26, -0.88), red_m, root, rot=(math.radians(12), 0, math.radians(-18)), bevel=0.015)
    return {"root": root, "style": "pop", "focus": (-0.42, 2.25, 1.15), "bulbs": [h1, h2]}


def _prop_loose_floorboard(total_dur: float) -> dict[str, Any]:
    """Popped warped cedar porch plank bouncing on a steel coil spring with hazard glow below."""
    root = make_empty("Prop_loose_floorboard", (-0.12, 1.56, 0.26))
    cedar_m = make_cedar_pbr()
    hazard_m = make_hazard_pbr("FloorHazard")
    steel_m = make_metal_pbr("FloorSpring", (0.78, 0.80, 0.84), metallic=0.92)
    glow_m = make_glow_pbr("floor_alert", "FloorCrackGlow", (1.0, 0.72, 0.06), (1.0, 0.72, 0.06), strength=12.0)

    make_box("FloorPitTrim", (1.42, 0.56, 0.06), (0.0, 0.0, 0.01), hazard_m, root, bevel=0.01)
    make_box("FloorPopPlank", (1.28, 0.36, 0.10), (0.0, 0.0, 0.28), cedar_m, root, rot=(math.radians(10), math.radians(-14), math.radians(6)), bevel=0.015)
    for sz in (0.08, 0.16, 0.24):
        make_cyl(f"FloorCoil_{sz}", 0.11, 0.04, (0.26, 0.0, sz), steel_m, root, segments=14, bevel=0.006)
    make_box("FloorCrowbar", (0.68, 0.07, 0.06), (-0.52, -0.28, 0.08), hazard_m, root, rot=(0, 0, math.radians(28)), bevel=0.008)
    orb = make_sphere("FloorAlertBeacon", 0.10, (0.48, -0.18, 0.44), glow_m, root, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (-0.10, 1.56, 0.55), "bulbs": [orb]}


def _prop_mailbox_flag(total_dur: float) -> dict[str, Any]:
    """Oversized tilted roadside mailbox with jammed flashing red flag & overflowing envelopes."""
    root = make_empty("Prop_mailbox_flag", (1.65, -3.95, 0.0))
    steel_m = make_metal_pbr("MailSteel", (0.14, 0.36, 0.78), rough_min=0.22, rough_max=0.34, metallic=0.72)
    cedar_m = make_cedar_pbr()
    paper_m = pmat("MailPaper", (0.98, 0.96, 0.92), rough=0.60)
    flag_m = make_glow_pbr("mail_flag", "MailFlagGlow", (1.0, 0.10, 0.08), (1.0, 0.10, 0.08), strength=12.0)

    make_box("HeroMailPost", (0.18, 0.18, 1.24), (0.0, 0.0, 0.62), cedar_m, root, rot=(0, math.radians(6), 0), bevel=0.015)
    make_box("HeroMailBox", (0.50, 0.86, 0.44), (0.06, 0.0, 1.32), steel_m, root, rot=(0, math.radians(6), math.radians(-10)), bevel=0.03)
    flag_obj = make_box("HeroMailFlag", (0.06, 0.24, 0.48), (0.36, -0.12, 1.62), flag_m, root, rot=(0, math.radians(-12), 0), bevel=0.008)
    for ei, (ex, ey, ez, rz) in enumerate(((-0.28, -0.26, 0.06, 18), (0.18, -0.34, 0.06, -26), (0.42, -0.18, 0.06, 42))):
        make_box(f"MailLetter_{ei}", (0.30, 0.20, 0.04), (ex, ey, ez), paper_m, root, rot=(0, 0, math.radians(rz)), bevel=0.005)
    make_box("MailSpill", (0.36, 0.28, 0.05), (0.04, -0.44, 1.24), paper_m, root, rot=(math.radians(24), 0, math.radians(-8)), bevel=0.005)
    return {"root": root, "style": "pop", "focus": (1.65, -3.95, 1.28), "bulbs": [flag_obj]}


def _prop_smoke_alarm(total_dur: float) -> dict[str, Any]:
    """Oversized chirping soffit smoke detector with pulsing red strobe ring & aluminum stepladder."""
    root = make_empty("Prop_smoke_alarm", (0.0, 1.65, 2.34))
    white_m = pmat("SmokeWhite", (0.94, 0.94, 0.92), rough=0.30)
    alum_m = make_metal_pbr("LadderAlum", (0.80, 0.82, 0.86), metallic=0.90)
    led_m = make_glow_pbr("smoke_led", "SmokeAlarmLed", (1.0, 0.06, 0.04), (1.0, 0.06, 0.04), strength=18.0)

    make_cyl("SmokeDisc", 0.34, 0.14, (0.0, 0.0, 0.0), white_m, root, segments=18, bevel=0.02)
    make_cyl("SmokeRing", 0.22, 0.06, (0.0, 0.0, -0.08), led_m, root, segments=16, bevel=0.008)
    bulb = make_sphere("SmokeStrobe", 0.10, (0.14, -0.14, -0.10), led_m, root, subdivisions=1)

    # Aluminum stepladder resting cleanly on the front porch deck (world Z=0.24)
    for sx in (-0.32, 0.32):
        make_box(f"LadderLegF_{sx}", (0.06, 0.06, 1.44), (sx, -0.44, -1.36), alum_m, root, rot=(math.radians(12), 0, 0), bevel=0.005)
        make_box(f"LadderLegB_{sx}", (0.06, 0.06, 1.44), (sx, 0.14, -1.36), alum_m, root, rot=(math.radians(-12), 0, 0), bevel=0.005)
    for rz in (-1.78, -1.36, -0.96):
        make_box(f"LadderStep_{rz}", (0.64, 0.14, 0.04), (0.0, -0.34 - (rz + 1.78) * 0.18, rz), alum_m, root, bevel=0.005)
    return {"root": root, "style": "pop", "focus": (0.0, 1.55, 2.05), "bulbs": [bulb]}


def _prop_lawn_sprinkler(total_dur: float) -> dict[str, Any]:
    """Bright yellow/orange spinning lawn sprinkler blasting glowing cyan water jets across the front yard."""
    root = make_empty("Prop_lawn_sprinkler", (-2.15, -2.55, 0.0))
    body_m = pmat("SprinklerOrange", (0.98, 0.42, 0.06), rough=0.28, specular=0.55)
    chrome_m = make_metal_pbr("SprinklerMetal", (0.86, 0.88, 0.92), metallic=0.92)
    jet_m = make_glow_pbr("sprinkler_jet", "SprinklerJetGlow", (0.14, 0.88, 1.0), (0.14, 0.88, 1.0), strength=8.0)

    make_box("SprinklerBase", (0.72, 0.46, 0.12), (0.0, 0.0, 0.06), body_m, root, bevel=0.02)
    spin = make_empty("SprinklerSpinner", (0.0, 0.0, 0.24))
    spin.parent = root
    make_cyl("SprinklerHub", 0.10, 0.26, (0.0, 0.0, 0.0), chrome_m, spin, segments=12, bevel=0.01)
    for side in (-1.0, 1.0):
        make_cyl(f"SprinklerArm_{side}", 0.045, 0.56, (side * 0.30, 0.0, 0.06), body_m, spin, rot=(0, math.radians(90), 0), segments=10, bevel=0.006)
        make_cyl(f"SprinklerJet_{side}", 0.06, 1.65, (side * 1.15, 0.0, 0.42), jet_m, spin, rot=(0, math.radians(side * 66), 0), segments=8, radius_top=0.14, bevel=0.0)
    make_cyl("SprinklerHose", 0.06, 2.2, (-1.1, 0.85, 0.06), pmat("GardenHose", (0.08, 0.64, 0.22), rough=0.45), root, rot=(math.radians(90), 0, math.radians(38)), segments=8, bevel=0.0)
    return {"root": root, "style": "pop", "focus": (-2.15, -2.55, 0.65), "spinners": [spin]}


def _prop_fridge_unit(total_dur: float) -> dict[str, Any]:
    """Humming retro patio refrigerator with cracked glowing door & oversized hazard lock bar."""
    root = make_empty("Prop_fridge_unit", (-2.45, 1.85, 0.0))
    body_m = pmat("FridgeMint", (0.78, 0.94, 0.92), rough=0.20, specular=0.72)
    chrome_m = make_metal_pbr("FridgeChrome", (0.88, 0.90, 0.94), metallic=0.92)
    hazard_m = make_hazard_pbr("FridgeHazard")
    glow_m = make_glow_pbr("fridge_glow", "FridgeInsideGlow", (0.98, 0.92, 0.56), (1.0, 0.86, 0.38), strength=14.0)

    make_box("FridgeBody", (0.94, 0.86, 1.92), (0.0, 0.0, 0.96), body_m, root, bevel=0.04)
    make_box("FridgeLightCrack", (0.14, 0.06, 1.62), (0.44, -0.42, 0.96), glow_m, root, bevel=0.0)
    make_box("FridgeDoorTop", (0.90, 0.12, 0.60), (0.04, -0.48, 1.56), body_m, root, rot=(0, 0, math.radians(-10)), bevel=0.02)
    make_box("FridgeDoorBot", (0.90, 0.12, 1.18), (0.04, -0.48, 0.64), body_m, root, rot=(0, 0, math.radians(-10)), bevel=0.02)
    make_box("FridgeHandleTop", (0.06, 0.14, 0.30), (-0.30, -0.56, 1.54), chrome_m, root, bevel=0.01)
    make_box("FridgeHandleBot", (0.06, 0.14, 0.42), (-0.30, -0.56, 0.86), chrome_m, root, bevel=0.01)
    make_box("FridgeStrap", (1.04, 0.96, 0.14), (0.0, -0.02, 1.06), hazard_m, root, bevel=0.01)
    beacon = make_sphere("FridgeAlertTop", 0.14, (0.0, 0.0, 2.06), glow_m, root, subdivisions=1)
    return {"root": root, "style": "pop", "focus": (-2.45, 1.85, 1.12), "bulbs": [beacon]}


THEME_DEFAULT_PROP: dict[str, str] = {
    "package_theft": "package_box",
    "sink_tap": "leaky_tap_pipes",
    "thermostat_hvac": "thermostat_wall",
    "trash_pest": "trash_bin",
    "car_garage": "driveway_car",
    "squeaky_door": "squeaky_door",
    "loose_floorboard": "loose_floorboard",
    "mailbox_flag": "mailbox_flag",
    "smoke_alarm": "smoke_alarm",
    "lawn_sprinkler": "lawn_sprinkler",
    "fridge_unit": "fridge_unit",
    "doorbell": "doorbell",
}

PROP_TO_THEME: dict[str, str] = {v: k for k, v in THEME_DEFAULT_PROP.items()}


def detect_opening_theme(script: dict[str, Any]) -> str:
    """Classify the episode into one of 12 distinct Beat-1 visual hero opener themes."""
    explicit_prop = str(script.get("opening_prop", "") or "").strip().lower()
    if explicit_prop in PROP_TO_THEME:
        return PROP_TO_THEME[explicit_prop]

    beats = script.get("beats", [])
    b1_text = str(beats[0].get("narration", "")) if beats else ""
    b1_props = " ".join(str(p) for p in (beats[0].get("props", []) if beats else []))
    haystack = f"{script.get('topic', '')} {b1_text} {b1_props}".lower()

    checks = (
        ("smoke_alarm", (r"smoke_alarm", r"smoke\s+alarm", r"smoke\s+detector", r"low\s+battery", r"\bchirp(?:ing)?\b", r"\bbeep(?:ing)?\b", r"\bdetector\b")),
        ("mailbox_flag", (r"mailbox_flag", r"\bmailbox\b", r"\bmail\b", r"junk\s+mail", r"\bpostbox\b", r"\bflyers?\b", r"\benvelopes?\b")),
        ("loose_floorboard", (r"loose_floorboard", r"\bfloorboards?\b", r"\bsubfloor\b", r"\bplanks?\b", r"\bstairs?\b", r"\bcreaky\b", r"\bfloor\b")),
        ("squeaky_door", (r"squeaky_door", r"\bsqueak(?:y|ing)?\b", r"\bhinges?\b", r"\bcreak(?:ing)?\b", r"front\s+door", r"door\s*knob")),
        ("lawn_sprinkler", (r"lawn_sprinkler", r"\bsprinklers?\b", r"\bhose\b", r"\blawn\b", r"\bgrass\b", r"\bhoa\b", r"\bmower\b", r"\bgarden\b")),
        ("fridge_unit", (r"fridge_unit", r"\brefrigerators?\b", r"\bfridges?\b", r"\bfreezers?\b", r"\bmicrowaves?\b", r"\btoasters?\b", r"\boven\b")),
        ("package_theft", (r"package_box", r"\bpackages?\b", r"\bparcels?\b", r"\bamazon\b", r"\bdelivery\b", r"porch\s+pirates?", r"stolen\s+box")),
        ("sink_tap", (r"leaky_tap_pipes", r"\bfaucets?\b", r"\btaps?\b", r"\bsinks?\b", r"\bdrip(?:ping)?\b", r"\bleak(?:y|ing)?\b", r"\bpipes?\b", r"\bplumbing\b", r"\bshower\b", r"\btoilet\b")),
        ("thermostat_hvac", (r"thermostat_wall", r"\bthermostats?\b", r"\bac\b", r"air\s+condition", r"ceiling\s+fan", r"\bfan\b", r"\bheater\b", r"\bvent\b")),
        ("trash_pest", (r"trash_bin", r"\btrash\b", r"\bgarbage\b", r"\bbins?\b", r"\braccoons?\b", r"\bsquirrels?\b", r"\brats?\b", r"\bmouse\b", r"\bmice\b", r"\bbugs?\b", r"\bants?\b")),
        ("car_garage", (r"driveway_car", r"\bcars?\b", r"check\s+engine", r"\bhorn\b", r"\bheadlights?\b", r"\bdriveway\b", r"\bgarage\b")),
        ("doorbell", (r"doorbell", r"\bchimes?\b", r"\bintercoms?\b", r"ding\s+dong", r"ring\s+camera")),
    )
    for theme_key, kw_list in checks:
        if any(re.search(pat, haystack) for pat in kw_list):
            return theme_key

    non_bell = [k for k in THEME_DEFAULT_PROP if k != "doorbell"]
    return non_bell[ACTIVE_SEED % len(non_bell)]


PROP_BUILDERS: dict[str, Callable[[float], dict[str, Any]]] = {
    "doorbell": _prop_doorbell,
    "package_box": _prop_package_box,
    "thermostat_wall": _prop_thermostat_wall,
    "trash_bin": _prop_trash_bin,
    "driveway_car": _prop_driveway_car,
    "squeaky_door": _prop_squeaky_door,
    "loose_floorboard": _prop_loose_floorboard,
    "mailbox_flag": _prop_mailbox_flag,
    "smoke_alarm": _prop_smoke_alarm,
    "lawn_sprinkler": _prop_lawn_sprinkler,
    "fridge_unit": _prop_fridge_unit,
    "drip_shield": _prop_drip_shield,
    "upstairs_chime": _prop_upstairs_chime,
    "leaky_tap_pipes": _prop_leaky_tap_pipes,
    "power_cables": _prop_power_cables,
    "cctv_camera": _prop_cctv_camera,
    "floodlight_tower": _prop_floodlight_tower,
    "steel_bollards": _prop_steel_bollards,
    "laser_fence": _prop_laser_fence,
    "guard_tower": _prop_guard_tower,
    "security_booth": _prop_security_booth,
    "traffic_backup": _prop_traffic_backup,
    "radar_dome": _prop_radar_dome,
    "satellite_dish": _prop_satellite_dish,
    "cooling_tower": _prop_cooling_tower,
    "blast_doors": _prop_blast_doors,
    "concrete_dome": _prop_concrete_dome,
    "dome_hatch": _prop_dome_hatch,
    "warning_beacon": _prop_warning_beacon,
    "drone_turret": _prop_drone_turret,
    "industrial_hvac": _prop_industrial_hvac,
    "hydraulic_crane": _prop_hydraulic_crane,
}


# ------------------------------------------------------------------ Animation Choreography
def _df(seconds: float, minimum: int = 1) -> int:
    return max(minimum, int(round(seconds * FPS)))


def animate_prop_entrance(
    prop_name: str,
    prop_info: dict[str, Any],
    reveal_t: float,
    total_dur: float,
) -> None:
    root: bpy.types.Object = prop_info["root"]
    style: str = prop_info["style"]
    base_loc = root.location.copy()
    f_reveal = max(2, kit.F(reveal_t))
    PROP_REVEAL_TIMES[prop_name] = reveal_t

    kit.key(root, 1, loc=base_loc, scale=1.0 if reveal_t <= 0.05 else 0.001, interp="CONSTANT")
    if reveal_t > 0.05:
        kit.key(root, f_reveal - 1, loc=base_loc, scale=0.001, interp="CONSTANT")

    if reveal_t <= 0.05:
        # Beat-1 opening hero prop starts visible on Frame 1 with a crisp visual hook pulse
        _safe_key(root, 1, loc=base_loc, scale=1.0, interp="EASE")
        _safe_key(root, 5, loc=base_loc, scale=1.10, interp="EASE")
        _safe_key(root, 9, loc=base_loc, scale=1.0, interp="CONSTANT")
    elif style == "drop":
        drop_loc = base_loc + Vector((0.0, 0.0, 11.0))
        f_land = f_reveal + _df(0.30, 2)
        f_bounce = f_land + _df(0.15, 1)
        f_settle = f_bounce + _df(0.15, 1)
        _safe_key(root, f_reveal, loc=drop_loc, scale=1.0, interp="EASEIN")
        _safe_key(root, f_land, loc=base_loc, scale=(1.08, 1.08, 0.88), interp="EASEOUT")
        _safe_key(root, f_bounce, loc=base_loc, scale=(0.97, 0.97, 1.04), interp="EASE")
        _safe_key(root, f_settle, loc=base_loc, scale=(1.0, 1.0, 1.0), interp="CONSTANT")
    else:
        f_over = f_reveal + _df(0.20, 1)
        f_under = f_over + _df(0.12, 1)
        f_settle = f_under + _df(0.12, 1)
        _safe_key(root, f_reveal, loc=base_loc, scale=0.02, interp="EASEOUT")
        _safe_key(root, f_over, loc=base_loc, scale=1.22, interp="EASE")
        _safe_key(root, f_under, loc=base_loc, scale=0.94, interp="EASE")
        _safe_key(root, f_settle, loc=base_loc, scale=1.0, interp="CONSTANT")

    f_end = kit.F(total_dur)
    for idx, sp in enumerate(prop_info.get("spinners", [])):
        if not _obj_alive(sp):
            continue
        base_rate = 0.65 if prop_name == "concrete_dome" else 4.0
        speed_rad = base_rate if idx == 0 else -base_rate
        dur_s = max(1.0, total_dur - reveal_t)
        _safe_key(sp, f_reveal, rot=(0.0, 0.0, 0.0), interp="LINEAR")
        _safe_key(sp, f_end, rot=(0.0, 0.0, speed_rad * dur_s), interp="LINEAR")

    scanner = prop_info.get("scanner")
    if _obj_alive(scanner):
        t = reveal_t
        sign = 1.0
        while t < total_dur:
            _safe_key(scanner, kit.F(t), rot=(0.0, 0.0, sign * 0.55), interp="EASE")
            t += 1.6
            sign *= -1.0

    boom = prop_info.get("boom")
    if _obj_alive(boom):
        t = reveal_t
        sign = 1.0
        while t < total_dur:
            _safe_key(boom, kit.F(t), rot=(0.0, 0.0, sign * 0.42), interp="EASE")
            t += 2.6
            sign *= -1.0

    drop = prop_info.get("drop")
    if _obj_alive(drop):
        start_loc = drop.location.copy()
        t = reveal_t + 0.2
        while t < total_dur - 0.5:
            f0 = kit.F(t)
            f_hit = f0 + _df(0.45, 2)
            _safe_key(drop, f0, loc=start_loc, scale=1.0, interp="EASEIN")
            _safe_key(drop, f_hit, loc=start_loc - Vector((0.0, 0.0, 0.78)), scale=0.8, interp="CONSTANT")
            _safe_key(drop, f_hit + 1, loc=start_loc, scale=0.01, interp="CONSTANT")
            t += 0.9

    steam = prop_info.get("steam")
    if _obj_alive(steam):
        s_loc = steam.location.copy()
        t = reveal_t + 0.2
        while t < total_dur - 0.8:
            f0 = kit.F(t)
            _safe_key(steam, f0, loc=s_loc, scale=0.5, interp="LINEAR")
            _safe_key(steam, f0 + _df(1.5, 4), loc=s_loc + Vector((0.6, 0.2, 3.8)), scale=1.45, interp="CONSTANT")
            t += 1.8

    for b_idx, bulb in enumerate(prop_info.get("bulbs", [])):
        if not _obj_alive(bulb):
            continue
        t = reveal_t
        step = 0
        while t < total_dur:
            sc_val = 1.25 if (step + b_idx) % 2 == 0 else 0.88
            _safe_key(bulb, kit.F(t), scale=sc_val, interp="EASE")
            t += 0.40
            step += 1

    # Slide oversized clamshell dome hatches open smoothly near final beat for the callback punchline reveal
    hatch_l = prop_info.get("hatch_l")
    hatch_r = prop_info.get("hatch_r")
    if _obj_alive(hatch_l) and _obj_alive(hatch_r):
        open_t = max(reveal_t + 0.8, total_dur - 4.2)
        f_closed = max(f_reveal + 2, kit.F(open_t))
        f_open = min(kit.F(total_dur) - 1, f_closed + _df(1.2, 6))
        if f_open > f_closed:
            _safe_key(hatch_l, f_closed, loc=(-1.65, 0.0, 7.15), interp="EASE")
            _safe_key(hatch_r, f_closed, loc=(1.65, 0.0, 7.15), interp="EASE")
            _safe_key(hatch_l, f_open, loc=(-4.45, 0.0, 6.85), interp="EASE")
            _safe_key(hatch_r, f_open, loc=(4.45, 0.0, 6.85), interp="EASE")


def animate_door_and_vfx(beats: list[dict[str, Any]], total_dur: float) -> None:
    """Animate openable red front door, 3D rain streaks, pulsing chime soundwaves, sparks, and intruder runner."""
    door_pivot = bpy.data.objects.get("DoorPivot")
    if _obj_alive(door_pivot):
        _safe_key(door_pivot, 1, rot=(0.0, 0.0, math.radians(60.0)), interp="EASE")
        # Close door once perimeter fortification kicks in around mid-story
        mid_close_t = beats[min(len(beats) - 1, len(beats) // 2)]["start"]
        f_close = max(2, kit.F(mid_close_t))
        _safe_key(door_pivot, f_close, rot=(0.0, 0.0, 0.0), interp="EASE")

    # 1. Rain streaks pool (shown during vfx=='rain' beats)
    rain_beats = [b for b in beats if b.get("vfx") == "rain"]
    if rain_beats:
        rain_m = make_glow_pbr("rain_drop", "RainStreak", (0.72, 0.88, 1.0), (0.80, 0.94, 1.0), strength=2.2, rough=0.10)
        rain_root = make_empty("VFX_RainRoot", (0.72, 2.15, 1.65))
        _safe_key(rain_root, 1, scale=0.001, interp="CONSTANT")
        drops = []
        for idx in range(12):
            rx = (idx % 4 - 1.5) * 0.24
            ry = (idx // 4 - 1.0) * 0.16
            rz = 0.70 - (idx % 3) * 0.35
            d = make_cyl(f"RainStreak_{idx}", 0.008, 0.24, (rx, ry, rz), rain_m, rain_root, rot=(0, math.radians(8), 0), segments=6, bevel=0.0)
            drops.append((d, rx, ry))
        for rb in rain_beats:
            f0 = max(2, kit.F(rb["start"]))
            f1 = min(kit.F(total_dur), kit.F(rb["end"]) + 8)
            _safe_key(rain_root, f0 - 1, scale=0.001, interp="CONSTANT")
            _safe_key(rain_root, f0, scale=1.0, interp="CONSTANT")
            t_cur = rb["start"]
            step = 0
            while kit.F(t_cur) < f1:
                for idx, (d, rx, ry) in enumerate(drops):
                    z_phase = 0.8 - (((step + idx * 0.35) % 1.0) * 1.45)
                    _safe_key(d, kit.F(t_cur), loc=(rx, ry, z_phase), interp="LINEAR")
                t_cur += 0.12
                step += 1
            _safe_key(rain_root, f1, scale=0.001, interp="CONSTANT")

    # 2. Pulsing white concentric acoustic soundwave rings on ding / ding_dong beats
    wave_beats = [b for b in beats if b.get("vfx") == "sound_waves" or b.get("sfx") in ("ding_dong", "ding")]
    if wave_beats:
        ring_m = make_glow_pbr("sound_wave", "SoundWaveRing", (1.0, 1.0, 1.0), (1.0, 1.0, 1.0), strength=14.0)
        # Create two wave anchors: one at front doorbell, one at upstairs landing chime
        ring_objs_door = []
        ring_objs_up = []
        for ri in range(3):
            for tag, pos, lst in (
                ("Door", (0.72, 2.34, 1.38), ring_objs_door),
                ("Up", (0.0, 4.25, 3.88), ring_objs_up),
            ):
                mesh = bpy.data.meshes.new(f"WaveRing_{tag}_{ri}")
                bm = bmesh.new()
                segs = 20
                r_in, r_out = 0.16, 0.19
                inner_v = [bm.verts.new((r_in * math.cos(2 * math.pi * k / segs), 0.0, r_in * math.sin(2 * math.pi * k / segs))) for k in range(segs)]
                outer_v = [bm.verts.new((r_out * math.cos(2 * math.pi * k / segs), 0.0, r_out * math.sin(2 * math.pi * k / segs))) for k in range(segs)]
                for k in range(segs):
                    nk = (k + 1) % segs
                    bm.faces.new((inner_v[k], outer_v[k], outer_v[nk], inner_v[nk]))
                bm.to_mesh(mesh)
                bm.free()
                robj = bpy.data.objects.new(f"WaveRing_{tag}_{ri}", mesh)
                robj.location = pos
                _assign_mat(robj, ring_m)
                _link_obj(robj)
                _safe_key(robj, 1, scale=0.001, interp="CONSTANT")
                lst.append(robj)

        for wb in wave_beats:
            shot_nm = str(wb.get("camera_shot", "")).lower()
            use_up = shot_nm in ("wire_pan_up", "window_flythrough") or wb.get("beat_index") == len(beats)
            target_rings = ring_objs_up if use_up else ring_objs_door
            t_s = float(wb["start"]) + 0.05
            for ri, robj in enumerate(target_rings):
                f_a = max(2, kit.F(t_s + ri * 0.14))
                f_b = min(kit.F(total_dur), f_a + _df(0.45, 5))
                if f_b > f_a:
                    _safe_key(robj, f_a - 1, scale=0.001, interp="CONSTANT")
                    _safe_key(robj, f_a, scale=0.35, interp="EASEOUT")
                    _safe_key(robj, f_b, scale=1.95 + ri * 0.45, interp="CONSTANT")
                    _safe_key(robj, min(kit.F(total_dur), f_b + 1), scale=0.001, interp="CONSTANT")

    # 3. Real rigged stylized human Prankster runner (uses UAL1_Standard rig — zero cube/dummy meshes)
    # Driven smoothly via kit.walk_to / kit.act during setup_prankster_character().


def _add_pt_light(name: str, loc: tuple[float, float, float], color: tuple[float, float, float]) -> bpy.types.Light:
    ld = bpy.data.lights.new(name, "POINT")
    ld.use_shadow = False
    ld.shadow_soft_size = 0.65
    ld.color = color
    ld.energy = 0.0
    lo = bpy.data.objects.new(name, ld)
    lo.location = loc
    _link_obj(lo)
    return ld


def animate_lighting(beats: list[dict[str, Any]], total_dur: float) -> None:
    """Bright studio 3-point + Sky AREA Fill + Sky Dome + Shadowless Practical Night Lights."""
    sc = kit.sc
    if sc.world is None:
        sc.world = bpy.data.worlds.new("SkyWorld")
    sc.world.use_nodes = True
    nt = sc.world.node_tree
    nt.nodes.clear()

    tc = nt.nodes.new("ShaderNodeTexCoord")
    sep = nt.nodes.new("ShaderNodeSeparateXYZ")
    map_r = nt.nodes.new("ShaderNodeMapRange")
    # Blender World TexCoord.Generated Z spans [-1, +1] (horizon=0.0, upper sky=0.0..0.38).
    map_r.inputs["From Min"].default_value = -0.02
    map_r.inputs["From Max"].default_value = 0.36
    map_r.clamp = True

    sky_mix = nt.nodes.new("ShaderNodeMix")
    sky_mix.data_type = "RGBA"
    bg = nt.nodes.new("ShaderNodeBackground")
    wo = nt.nodes.new("ShaderNodeOutputWorld")

    mix_fac, mix_a, mix_b, mix_res = _mix_rgba_sockets(sky_mix)
    _safe_link(nt, _sock_out(tc, "Generated", fallback_idx=0), _sock_in(sep, "Vector", fallback_idx=0))
    _safe_link(nt, _sock_out(sep, "Z", fallback_idx=2), _sock_in(map_r, "Value", fallback_idx=0))
    _safe_link(nt, _sock_out(map_r, "Result", fallback_idx=0), mix_fac)
    _safe_link(nt, mix_res, _sock_in(bg, "Color", fallback_idx=0))
    _safe_link(nt, _sock_out(bg, "Background", fallback_idx=0), _sock_in(wo, "Surface", fallback_idx=0))

    # Key SUN light (crisp noiseless shadow edge) + Subtle sky fill (rich saturated colors, zero milky wash)
    key_ld = bpy.data.lights.new("SunKey", "SUN")
    key_ld.use_shadow = True
    key_ld.angle = math.radians(1.2)
    key_lo = bpy.data.objects.new("SunKey", key_ld)
    key_lo.rotation_mode = "XYZ"
    _link_obj(key_lo)

    fill_ld = bpy.data.lights.new("SkyFillArea", "AREA")
    fill_ld.shape = "DISK"
    fill_ld.size = 24.0
    fill_ld.use_shadow = False
    fill_lo = bpy.data.objects.new("SkyFillArea", fill_ld)
    fill_lo.location = (0.0, -4.0, 18.0)
    fill_lo.rotation_mode = "XYZ"
    fill_lo.rotation_euler = (math.radians(18), 0.0, 0.0)
    _link_obj(fill_lo)

    porch_pt = _add_pt_light("PorchFillPt", (0.0, 1.45, 2.25), (1.0, 0.88, 0.62))
    yard_pt = _add_pt_light("YardFillPt", (-0.5, -2.6, 4.4), (0.88, 0.92, 1.00))
    flood_pt = _add_pt_light("FloodTowerPt", (4.8, -2.8, 5.2), (1.0, 0.95, 0.80))
    hall_pt = _add_pt_light("HallInteriorPt", (0.0, 4.10, 2.65), (1.0, 0.90, 0.72))
    hall_pt.energy = 75.0
    dormer_pt = _add_pt_light("DormerInteriorPt", (0.0, 3.60, 4.18), (1.0, 0.92, 0.76))
    dormer_pt.energy = 42.0

    mood_cfg = LIGHTING_MOODS.get(ACTIVE_MOOD, LIGHTING_MOODS["bright_noon"])
    presets = {
        "day": {
            "horizon": mood_cfg["horizon"],
            "zenith": mood_cfg["zenith"],
            "bg_strength": mood_cfg["bg_strength"],
            "sun_rot": mood_cfg["sun_rot"],
            "sun_energy": mood_cfg["sun_energy"],
            "sun_color": mood_cfg["sun_color"],
            "fill_energy": mood_cfg["fill_energy"],
            "fill_color": mood_cfg["fill_color"],
            "porch_pt": 28.0 if ACTIVE_MOOD == "warm_sunset" else 18.0,
            "yard_pt": 24.0 if ACTIVE_MOOD == "warm_sunset" else 0.0,
            "flood_pt": 35.0 if ACTIVE_MOOD == "warm_sunset" else 0.0,
            "win_emit": 2.4 if ACTIVE_MOOD == "warm_sunset" else 0.4,
            "lamp_emit": 3.5 if ACTIVE_MOOD == "warm_sunset" else 0.8,
            "flood_emit": 5.0 if ACTIVE_MOOD == "warm_sunset" else 3.5,
            "car_emit": 2.8 if ACTIVE_MOOD == "warm_sunset" else 1.2,
            "orb_loc": mood_cfg["orb_loc"],
            "orb_color": mood_cfg["orb_color"],
            "orb_emit": 7.5,
        },
        "sunset": {
            "horizon": (1.00, 0.50, 0.16),
            "zenith": (0.10, 0.22, 0.74),
            "bg_strength": 0.82,
            "sun_rot": (math.radians(58), math.radians(16), math.radians(-42)),
            "sun_energy": 4.6,
            "sun_color": (1.00, 0.78, 0.46),
            "fill_energy": 100.0,
            "fill_color": (0.76, 0.82, 0.98),
            "porch_pt": 35.0,
            "yard_pt": 45.0,
            "flood_pt": 75.0,
            "win_emit": 4.0,
            "lamp_emit": 5.0,
            "flood_emit": 7.0,
            "car_emit": 4.0,
            "orb_loc": (-6.0, 36.0, 15.0),
            "orb_color": (1.00, 0.60, 0.24),
            "orb_emit": 7.5,
        },
        "night": {
            "horizon": (0.12, 0.24, 0.50),
            "zenith": (0.03, 0.08, 0.24),
            "bg_strength": 0.65,
            "sun_rot": (math.radians(44), math.radians(12), math.radians(-24)),
            "sun_energy": 2.6,
            "sun_color": (0.74, 0.84, 1.00),
            "fill_energy": 85.0,
            "fill_color": (0.48, 0.64, 0.98),
            "porch_pt": 65.0,
            "yard_pt": 110.0,
            "flood_pt": 150.0,
            "win_emit": 8.0,
            "lamp_emit": 8.0,
            "flood_emit": 10.0,
            "car_emit": 7.0,
            "orb_loc": (8.0, 26.0, 14.5),
            "orb_color": (0.92, 0.96, 1.00),
            "orb_emit": 6.0,
        },
    }

    keyframes: list[tuple[int, str]] = []
    prev_mode = None
    for beat in beats:
        mode = beat.get("lighting", "day")
        if mode not in presets:
            mode = "day"
        f_start = kit.F(beat["start"])
        if prev_mode is None:
            keyframes.append((1, mode))
            prev_mode = mode
        elif mode != prev_mode:
            keyframes.append((max(1, f_start - 1), prev_mode))
            keyframes.append((min(kit.F(total_dur), f_start + _df(0.65, 3)), mode))
            prev_mode = mode

    sky_orb = bpy.data.objects.get("SkyOrb")
    bg_strength_sock = _sock_in(bg, "Strength", fallback_idx=1)
    for f_k, m_k in keyframes:
        pk = presets[m_k]
        _safe_key_socket(mix_a, f_k, (*pk["horizon"], 1.0))
        _safe_key_socket(mix_b, f_k, (*pk["zenith"], 1.0))
        _safe_key_socket(bg_strength_sock, f_k, pk["bg_strength"])

        _safe_key(key_lo, f_k, rot=pk["sun_rot"], interp="EASE")
        key_ld.energy = pk["sun_energy"]
        key_ld.keyframe_insert("energy", frame=f_k)
        key_ld.color = pk["sun_color"]
        key_ld.keyframe_insert("color", frame=f_k)

        fill_ld.energy = pk["fill_energy"]
        fill_ld.keyframe_insert("energy", frame=f_k)
        fill_ld.color = pk["fill_color"]
        fill_ld.keyframe_insert("color", frame=f_k)

        for pt_ld, key_pt in ((porch_pt, "porch_pt"), (yard_pt, "yard_pt"), (flood_pt, "flood_pt")):
            pt_ld.energy = pk[key_pt]
            pt_ld.keyframe_insert("energy", frame=f_k)

        for emit_k, val_k in (
            ("window", "win_emit"),
            ("lamp", "lamp_emit"),
            ("flood_bulb", "flood_emit"),
            ("car_head", "car_emit"),
            ("car_tail", "car_emit"),
        ):
            if emit_k in EMIT_SOCKETS:
                _safe_key_socket(EMIT_SOCKETS[emit_k][1], f_k, pk[val_k])
        if "sky_orb" in EMIT_SOCKETS:
            _safe_key_socket(EMIT_SOCKETS["sky_orb"][0], f_k, (*pk["orb_color"], 1.0))
            _safe_key_socket(EMIT_SOCKETS["sky_orb"][1], f_k, pk["orb_emit"])
        if _obj_alive(sky_orb):
            _safe_key(sky_orb, f_k, loc=pk["orb_loc"], interp="EASE")

    t_wb = PROP_REVEAL_TIMES.get("warning_beacon")
    if t_wb is not None and "warning_strobe" in EMIT_SOCKETS:
        t = t_wb
        on = True
        while t < total_dur:
            _safe_key_socket(EMIT_SOCKETS["warning_strobe"][1], kit.F(t), 18.0 if on else 4.0)
            t += 0.40
            on = not on

    t_lf = PROP_REVEAL_TIMES.get("laser_fence")
    if t_lf is not None and "laser_beam" in EMIT_SOCKETS:
        t = t_lf
        on = True
        while t < total_dur:
            _safe_key_socket(EMIT_SOCKETS["laser_beam"][1], kit.F(t), 16.0 if on else 8.0)
            t += 0.30
            on = not on


def _pick_clip(desired: str, fallback: str) -> str:
    """Pick an exact valid clip key from kit.CLIPS, matching case/pipe-suffix or falling back safely."""
    if desired in kit.CLIPS:
        return desired
    lower = desired.lower()
    for key_name, (act_obj, _) in kit.CLIPS.items():
        k_short = key_name.split("|")[-1].lower()
        a_short = act_obj.name.removeprefix("SRC_").split("|")[-1].lower()
        if lower in (key_name.lower(), k_short, a_short):
            return key_name
    for key_name in kit.CLIPS:
        if lower in key_name.lower():
            return key_name
    return fallback


def _add_bm_sphere(
    bm: bmesh.types.BMesh,
    center: Vector,
    radius: float,
    scale_xyz: tuple[float, float, float],
    right: Vector,
    fwd: Vector,
    up: Vector,
    segs: int = 12,
    rings: int = 8,
) -> None:
    basis = Matrix((right, fwd, up)).transposed().to_4x4()
    mat_xform = (
        Matrix.Translation(center)
        @ basis
        @ Matrix.Diagonal((scale_xyz[0], scale_xyz[1], scale_xyz[2], 1.0))
    )
    bmesh.ops.create_uvsphere(bm, u_segments=segs, v_segments=rings, radius=radius, matrix=mat_xform)


def _add_bm_box(
    bm: bmesh.types.BMesh,
    center: Vector,
    size_xyz: tuple[float, float, float],
    right: Vector,
    fwd: Vector,
    up: Vector,
    tilt_deg: float = 0.0,
) -> None:
    basis = Matrix((right, fwd, up)).transposed().to_4x4()
    rot_y = Matrix.Rotation(math.radians(tilt_deg), 4, fwd)
    mat_xform = (
        Matrix.Translation(center)
        @ rot_y
        @ basis
        @ Matrix.Diagonal((size_xyz[0], size_xyz[1], size_xyz[2], 1.0))
    )
    bmesh.ops.create_cube(bm, size=1.0, matrix=mat_xform)


def _find_bone_name(arm: bpy.types.Object, *aliases: str) -> str | None:
    if not _obj_alive(arm) or arm.data is None:
        return None
    by_lower = {b.name.lower(): b.name for b in arm.data.bones}
    for al in aliases:
        if al in arm.data.bones:
            return al
        found = by_lower.get(al.lower())
        if found:
            return found
    return None


def _bone_pos(arm: bpy.types.Object, *aliases: str, tail: bool = False, default: tuple[float, float, float] = (0.0, 0.0, 0.9)) -> Vector:
    bn = _find_bone_name(arm, *aliases)
    if bn is None:
        return Vector(default)
    b = arm.data.bones[bn]
    return Vector(b.tail_local if tail else b.head_local)


def _bind_bmesh_weighted(
    name: str,
    bm: bmesh.types.BMesh,
    vert_weights: list[dict[str, float]],
    arm: bpy.types.Object,
    material: bpy.types.Material,
    smooth: bool = True,
) -> bpy.types.Object | None:
    if not _obj_alive(arm) or arm.data is None:
        bm.free()
        return None
    if len(bm.faces) > 0:
        bmesh.ops.recalc_face_normals(bm, faces=bm.faces[:])
    mesh = bpy.data.meshes.new(name)
    bm.to_mesh(mesh)
    bm.free()
    if smooth:
        _shade_smooth(mesh)

    obj = bpy.data.objects.new(name, mesh)
    _assign_mat(obj, material)
    _link_obj(obj)
    obj.parent = arm
    obj.matrix_parent_inverse = Matrix.Identity(4)
    obj.location = (0.0, 0.0, 0.0)
    obj.rotation_euler = (0.0, 0.0, 0.0)
    obj.scale = (1.0, 1.0, 1.0)

    valid_bones = {b.name.lower(): b.name for b in arm.data.bones}
    vg_cache: dict[str, bpy.types.VertexGroup] = {}
    fallback_bone = _find_bone_name(arm, "pelvis", "Head") or (arm.data.bones[0].name if arm.data.bones else "")
    n_verts = len(mesh.vertices)
    for vi in range(n_verts):
        w_map = vert_weights[vi] if vi < len(vert_weights) else {}
        if not w_map and fallback_bone:
            w_map = {fallback_bone: 1.0}
        for raw_b, weight in w_map.items():
            real_b = valid_bones.get(raw_b.lower())
            if real_b is None or weight <= 1e-4:
                continue
            if real_b not in vg_cache:
                vg_cache[real_b] = obj.vertex_groups.new(name=real_b)
            vg_cache[real_b].add([vi], float(weight), "REPLACE")

    mod = obj.modifiers.new("Armature", "ARMATURE")
    mod.object = arm
    mod.use_vertex_groups = True
    return obj


def _loft_chain(
    bm: bmesh.types.BMesh,
    vert_weights: list[dict[str, float]],
    rings: list[tuple[Vector, Vector, Vector, float, float, dict[str, float]]],
    n_seg: int = 14,
    cap_start: bool = True,
    cap_end: bool = True,
) -> None:
    """Loft a smooth organic anatomical tube across (center, axis_u, axis_v, rad_u, rad_v, bone_weights)."""
    if len(rings) < 2:
        return
    ring_verts: list[list[bmesh.types.BMVert]] = []
    for c, u_ax, v_ax, ru, rv, w_dict in rings:
        u_dir = u_ax.normalized() if u_ax.length > 1e-4 else Vector((1.0, 0.0, 0.0))
        v_dir = v_ax.normalized() if v_ax.length > 1e-4 else Vector((0.0, -1.0, 0.0))
        rv_ring = []
        for s in range(n_seg):
            ang = math.tau * (s / n_seg)
            pt = c + u_dir * (math.cos(ang) * ru) + v_dir * (math.sin(ang) * rv)
            vert = bm.verts.new((pt.x, pt.y, pt.z))
            vert_weights.append(dict(w_dict))
            rv_ring.append(vert)
        ring_verts.append(rv_ring)

    for r_i in range(len(ring_verts) - 1):
        a, b = ring_verts[r_i], ring_verts[r_i + 1]
        for s in range(n_seg):
            ns = (s + 1) % n_seg
            try:
                bm.faces.new((a[s], a[ns], b[ns], b[s]))
            except ValueError:
                pass

    if cap_start:
        c0, _, _, _, _, w0 = rings[0]
        vc = bm.verts.new((c0.x, c0.y, c0.z))
        vert_weights.append(dict(w0))
        r0 = ring_verts[0]
        for s in range(n_seg):
            ns = (s + 1) % n_seg
            try:
                bm.faces.new((vc, r0[ns], r0[s]))
            except ValueError:
                pass
    if cap_end:
        c1, _, _, _, _, w1 = rings[-1]
        vc = bm.verts.new((c1.x, c1.y, c1.z))
        vert_weights.append(dict(w1))
        r1 = ring_verts[-1]
        for s in range(n_seg):
            ns = (s + 1) % n_seg
            try:
                bm.faces.new((vc, r1[s], r1[ns]))
            except ValueError:
                pass


def stylize_human_character(
    arm: bpy.types.Object,
    char_meshes: list[bpy.types.Object],
    prefix: str = "Hero",
    outfit: str = "hero",
) -> None:
    """Replace robotic UAL1 Mannequin with a seamless stylized cartoon human weighted cleanly from UAL1's anatomical oracle."""
    char_meshes = [m for m in char_meshes if _obj_alive(m) and m.data is not None]
    if not _obj_alive(arm) or arm.data is None:
        return
    body_mesh = next((m for m in char_meshes if len(m.vertex_groups) > 0), (char_meshes[0] if char_meshes else None))
    if body_mesh is None or len(body_mesh.data.vertices) == 0:
        return

    # Warm healthy stylized 3D cartoon human palette (calibrated for linear light + AgX @ exposure=0.15)
    if outfit == "prankster":
        cloth_dark, cloth_light = (0.38, 0.05, 0.06), (0.54, 0.10, 0.10)   # crimson hoodie
        pants_dark, pants_light = (0.04, 0.05, 0.08), (0.08, 0.11, 0.17)   # charcoal joggers
        hair_dark, hair_light = (0.03, 0.025, 0.02), (0.08, 0.06, 0.045)   # dark brown hair
        beanie_dark, beanie_light = (0.04, 0.04, 0.06), (0.09, 0.10, 0.14) # knit beanie
        shoe_color = (0.72, 0.12, 0.12)
        skin_base = (0.74, 0.42, 0.26)
    else:
        cloth_dark, cloth_light = ACTIVE_STYLE["hero_shirt"]
        pants_dark, pants_light = ACTIVE_STYLE["hero_pants"]
        hair_dark, hair_light = ACTIVE_STYLE["hero_hair"]
        beanie_dark, beanie_light = hair_dark, hair_light
        shoe_color = ACTIVE_STYLE["hero_shoe"]
        skin_base = ACTIVE_STYLE["hero_skin"]

    skin_m = pmat(f"{prefix}_Skin", skin_base, rough=0.52, specular=0.28)
    hair_m = make_fabric_pbr(f"{prefix}_Hair", hair_dark, hair_light, rough=0.56, scale=22.0)
    cloth_m = make_fabric_pbr(f"{prefix}_Shirt", cloth_dark, cloth_light, rough=0.68, scale=24.0)
    collar_m = pmat(f"{prefix}_Collar", (0.93, 0.92, 0.90), rough=0.64)
    pants_m = make_fabric_pbr(f"{prefix}_Pants", pants_dark, pants_light, rough=0.74, scale=28.0)
    shoe_m = pmat(f"{prefix}_Shoes", shoe_color, rough=0.44, specular=0.42)
    sole_m = pmat(f"{prefix}_Soles", (0.92, 0.92, 0.90), rough=0.52)
    beanie_m = make_fabric_pbr(f"{prefix}_Beanie", beanie_dark, beanie_light, rough=0.78, scale=30.0)
    eye_w_m = pmat(f"{prefix}_EyeWhite", (0.96, 0.95, 0.93), rough=0.14, specular=0.70)
    eye_iris_m = pmat(f"{prefix}_EyeIris", (0.20, 0.10, 0.045), rough=0.08, specular=0.88)
    eye_p_m = pmat(f"{prefix}_EyePupil", (0.02, 0.02, 0.03), rough=0.06, specular=0.92)
    lash_m = pmat(f"{prefix}_Lash", (0.03, 0.02, 0.015), rough=0.36)
    lip_m = pmat(f"{prefix}_Lips", (0.34, 0.10, 0.08), rough=0.44, specular=0.30)

    # Hide segmented robotic Mannequin mesh completely (weights/metrics retained cleanly!)
    for m in char_meshes:
        m.hide_render = True
        m.hide_viewport = True

    prev_pose = arm.data.pose_position
    arm.data.pose_position = "REST"
    bpy.context.view_layer.update()
    try:
        up = Vector((0.0, 0.0, 1.0))
        arm_inv = arm.matrix_world.inverted_safe()
        m_to_a = arm_inv @ body_mesh.matrix_world
        v_arm = [m_to_a @ v.co for v in body_mesh.data.vertices]
        idx_to_bone = {g.index: g.name for g in body_mesh.vertex_groups}

        ual_samples: list[tuple[Vector, str, dict[str, float]]] = []
        foot_pts, ball_pts, hl_pts, hr_pts = [], [], [], []
        for v in body_mesh.data.vertices:
            pt = v_arm[v.index]
            wmap: dict[str, float] = {}
            for g in v.groups:
                bn = idx_to_bone.get(g.group, "")
                if bn and g.weight > 1e-3:
                    wmap[bn] = float(g.weight)
            dom = max(wmap, key=wmap.get).lower() if wmap else ""
            if wmap:
                ual_samples.append((pt, dom, wmap))
            if "foot_" in dom:
                foot_pts.append(pt)
            elif "ball_" in dom:
                ball_pts.append(pt)
            elif dom == "hand_l":
                hl_pts.append(pt)
            elif dom == "hand_r":
                hr_pts.append(pt)

        def _idw_weights(pt: Vector, allowed: tuple[str, ...], fallback: dict[str, float]) -> dict[str, float]:
            # Exact prefix/name match (NEVER use broad suffix substrings that collide across limbs!)
            allowed_set = {a.lower() for a in allowed}
            pool = [item for item in ual_samples if item[1] in allowed_set]
            if not pool:
                return dict(fallback)
            pool.sort(key=lambda item: (item[0] - pt).length_squared)
            k_best = pool[:8]
            sigma2 = 0.025 * 0.025
            acc: dict[str, float] = {}
            for s_pt, _, wmap in k_best:
                d2 = (s_pt - pt).length_squared
                fac = 1.0 / (d2 + sigma2)
                for bn, w in wmap.items():
                    if bn.lower() in allowed_set:
                        acc[bn] = acc.get(bn, 0.0) + w * fac
            tot = sum(acc.values())
            if tot <= 1e-6:
                return dict(fallback)
            return {bn: w / tot for bn, w in acc.items() if (w / tot) > 0.01}

        def _smooth_and_bind(
            mesh_name: str,
            bm: bmesh.types.BMesh,
            raw_w: list[dict[str, float]],
            material: bpy.types.Material,
            iters: int = 4,
        ) -> None:
            bm.verts.ensure_lookup_table()
            bm.edges.ensure_lookup_table()
            bm.verts.index_update()
            bm.edges.index_update()
            n_v = len(bm.verts)
            while len(raw_w) < n_v:
                raw_w.append(dict(raw_w[-1]) if raw_w else {"pelvis": 1.0})
            nbrs: list[list[int]] = [[] for _ in range(n_v)]
            for e in bm.edges:
                i0, i1 = e.verts[0].index, e.verts[1].index
                nbrs[i0].append(i1)
                nbrs[i1].append(i0)
            cur = raw_w
            for _ in range(max(0, iters)):
                nxt: list[dict[str, float]] = []
                for vi in range(n_v):
                    acc = {k: v * 0.50 for k, v in cur[vi].items()}
                    nb = nbrs[vi]
                    if nb:
                        share = 0.50 / len(nb)
                        for nj in nb:
                            for k, v in cur[nj].items():
                                acc[k] = acc.get(k, 0.0) + v * share
                    tot = sum(acc.values())
                    if tot > 1e-6:
                        nxt.append({k: v / tot for k, v in acc.items() if (v / tot) > 0.01})
                    else:
                        nxt.append(dict(cur[vi]))
                cur = nxt
            _bind_bmesh_weighted(mesh_name, bm, cur, arm, material, smooth=True)

        fwd = Vector((0.0, -1.0, 0.0))
        if foot_pts and ball_pts:
            fv = (sum(ball_pts, Vector()) / len(ball_pts)) - (sum(foot_pts, Vector()) / len(foot_pts))
            fv.z = 0.0
            if fv.length > 1e-4:
                fwd = fv.normalized()
        right = up.cross(fwd).normalized()
        if hl_pts and hr_pts:
            rv = (sum(hl_pts, Vector()) / len(hl_pts)) - (sum(hr_pts, Vector()) / len(hr_pts))
            rv.z = 0.0
            if rv.length > 1e-4:
                right = rv.normalized()
        if abs(right.dot(fwd)) > 0.25:
            right = (right - fwd * right.dot(fwd)).normalized()

        p_pelvis = _bone_pos(arm, "pelvis", default=(0.0, 0.0, 0.92))
        p_sp1 = _bone_pos(arm, "spine_01", default=(0.0, 0.0, 1.05))
        p_sp2 = _bone_pos(arm, "spine_02", default=(0.0, 0.0, 1.18))
        p_sp3 = _bone_pos(arm, "spine_03", default=(0.0, 0.0, 1.32))
        p_neck = _bone_pos(arm, "neck_01", default=(0.0, 0.0, 1.49))
        p_head = _bone_pos(arm, "Head", "head", default=(0.0, 0.0, 1.57))

        p_sh_l = _bone_pos(arm, "upperarm_l", default=(0.19, 0.0, 1.44))
        p_sh_r = _bone_pos(arm, "upperarm_r", default=(-0.19, 0.0, 1.44))
        sh_z = 0.5 * (p_sh_l.z + p_sh_r.z)
        sh_mid = Vector((p_sp3.x, 0.5 * (p_sh_l.y + p_sh_r.y), sh_z))

        # 1. Relaxed Casual Sweatshirt / Hoodie Torso & Flush Sleeves (aligned strictly at real UAL1 shoulder Z!)
        bm_cloth = bmesh.new()
        w_cloth: list[dict[str, float]] = []
        torso_allowed = ("pelvis", "spine_01", "spine_02", "spine_03", "neck_01")
        torso_spec = [
            (p_pelvis - up * 0.04, 0.186, 0.126, {"pelvis": 0.75, "spine_01": 0.25}),
            (p_sp1, 0.162, 0.114, {"spine_01": 0.85, "pelvis": 0.15}),
            (p_sp2, 0.172, 0.118, {"spine_02": 0.85, "spine_01": 0.15}),
            (p_sp3, 0.178, 0.118, {"spine_03": 0.85, "spine_02": 0.15}),
            (sh_mid - up * 0.012, 0.178, 0.116, {"spine_03": 0.85, "neck_01": 0.15}),
            (p_neck - up * 0.004, 0.074, 0.072, {"spine_03": 0.35, "neck_01": 0.65}),
        ]
        _loft_chain(
            bm_cloth,
            w_cloth,
            [(pt, right, fwd, ru, rv, _idw_weights(pt, torso_allowed, fb)) for pt, ru, rv, fb in torso_spec],
            n_seg=18,
        )

        # Casual soft white inner crew collar bridging torso neck cleanly into skin neck
        bm_col = bmesh.new()
        w_col: list[dict[str, float]] = []
        _loft_chain(bm_col, w_col, [
            (p_neck - up * 0.012, right, fwd, 0.068, 0.066, {"spine_03": 0.45, "neck_01": 0.55}),
            (p_neck + up * 0.018, right, fwd, 0.061, 0.060, {"neck_01": 0.70, "Head": 0.30}),
        ], n_seg=16, cap_start=False, cap_end=False)
        _smooth_and_bind(f"{prefix}_CollarMesh", bm_col, w_col, collar_m, iters=2)

        skin_bm = bmesh.new()
        w_skin: list[dict[str, float]] = []

        for side in ("l", "r"):
            b_cl = _find_bone_name(arm, f"clavicle_{side}") or "spine_03"
            b_ua = _find_bone_name(arm, f"upperarm_{side}") or "spine_03"
            b_la = _find_bone_name(arm, f"lowerarm_{side}") or b_ua
            b_hd = _find_bone_name(arm, f"hand_{side}") or b_la
            b_fg = _find_bone_name(arm, f"middle_01_{side}") or b_hd

            p_sh = _bone_pos(arm, b_ua, default=(0.19 if side == "l" else -0.19, 0.0, 1.44))
            p_el = _bone_pos(arm, b_la, default=(0.46 if side == "l" else -0.46, 0.0, 1.44))
            p_wr = _bone_pos(arm, b_hd, default=(0.74 if side == "l" else -0.74, 0.0, 1.44))
            p_tip = _bone_pos(arm, b_fg, tail=True, default=(0.89 if side == "l" else -0.89, 0.0, 1.44))

            arm_dir = (p_el - p_sh)
            arm_dir = arm_dir.normalized() if arm_dir.length > 1e-4 else (right if side == "l" else -right)
            arm_u = fwd
            arm_v = arm_dir.cross(arm_u)
            arm_v = arm_v.normalized() if arm_v.length > 1e-4 else up

            # Strict per-side arm bone whitelist (ZERO cross-limb thigh/foot leakage!)
            sh_allowed = ("spine_03", f"clavicle_{side}", f"upperarm_{side}")
            arm_allowed = (f"clavicle_{side}", f"upperarm_{side}", f"lowerarm_{side}", f"hand_{side}")
            hand_allowed = (
                f"lowerarm_{side}", f"hand_{side}",
                f"thumb_01_{side}", f"thumb_02_{side}", f"thumb_03_{side}",
                f"index_01_{side}", f"index_02_{side}", f"index_03_{side}",
                f"middle_01_{side}", f"middle_02_{side}", f"middle_03_{side}",
                f"ring_01_{side}", f"pinky_01_{side}",
            )

            # Sleeve tapers smoothly inside sloping torso chest wall (zero shoulder-pad horns!)
            p_root = Vector((p_sh.x * 0.48, p_sh.y, p_sh.z - 0.046))
            sl_points = [
                (p_root, 0.042, sh_allowed, {"spine_03": 0.75, b_cl: 0.20, b_ua: 0.05}),
                (p_sh - up * 0.032, 0.045, sh_allowed, {b_cl: 0.30, b_ua: 0.70}),
                (p_sh.lerp(p_el, 0.50), 0.044, arm_allowed, {b_ua: 1.0}),
                (p_el, 0.041, arm_allowed, {b_ua: 0.45, b_la: 0.55}),
                (p_el.lerp(p_wr, 0.65), 0.038, arm_allowed, {b_la: 1.0}),
                (p_wr, 0.034, arm_allowed, {b_la: 0.70, b_hd: 0.30}),
            ]
            _loft_chain(
                bm_cloth,
                w_cloth,
                [(pt, arm_u, arm_v, r, r * 0.96, _idw_weights(pt, al, fb)) for pt, r, al, fb in sl_points],
                n_seg=12,
            )

            # Smooth unified cartoon human hands + thumb (zero mechanical skeleton fingers!)
            hd_dir = (p_tip - p_wr)
            hd_dir = hd_dir.normalized() if hd_dir.length > 1e-4 else arm_dir
            hd_v = hd_dir.cross(arm_u)
            hd_v = hd_v.normalized() if hd_v.length > 1e-4 else arm_v
            hand_spec = [
                (p_wr - hd_dir * 0.01, 0.029, 0.021, {b_la: 0.30, b_hd: 0.70}),
                (p_wr + hd_dir * 0.055, 0.039, 0.017, {b_hd: 1.0}),
                (p_wr + hd_dir * 0.115, 0.034, 0.014, {b_hd: 0.80, b_fg: 0.20}),
                (p_wr + hd_dir * 0.155, 0.023, 0.010, {b_hd: 0.65, b_fg: 0.35}),
            ]
            _loft_chain(
                skin_bm,
                w_skin,
                [(pt, arm_u, hd_v, ru, rv, _idw_weights(pt, hand_allowed, fb)) for pt, ru, rv, fb in hand_spec],
                n_seg=12,
            )
            thumb_w = _idw_weights(p_wr + hd_dir * 0.05, hand_allowed, {b_hd: 1.0})
            th_base = p_wr + hd_dir * 0.025 + arm_u * 0.024
            th_tip = p_wr + hd_dir * 0.088 + arm_u * 0.046
            _loft_chain(
                skin_bm,
                w_skin,
                [
                    (th_base, hd_dir, hd_v, 0.016, 0.013, dict(thumb_w)),
                    (th_base.lerp(th_tip, 0.55), hd_dir, hd_v, 0.014, 0.012, dict(thumb_w)),
                    (th_tip, hd_dir, hd_v, 0.010, 0.009, dict(thumb_w)),
                ],
                n_seg=8,
            )

        _smooth_and_bind(f"{prefix}_ShirtMesh", bm_cloth, w_cloth, cloth_m, iters=4)

        # 2. Relaxed Straight-Leg Jeans & Chunky Stylized Sneakers (clean overlapping waist, no box pockets!)
        bm_pants = bmesh.new()
        w_pants: list[dict[str, float]] = []
        bm_shoes = bmesh.new()
        w_shoes: list[dict[str, float]] = []
        bm_soles = bmesh.new()
        w_soles: list[dict[str, float]] = []

        hip_allowed = ("pelvis", "spine_01")
        _loft_chain(bm_pants, w_pants, [
            (p_pelvis - up * 0.05, right, fwd, 0.144, 0.102, _idw_weights(p_pelvis - up * 0.05, hip_allowed, {"pelvis": 1.0})),
            (p_pelvis + up * 0.02, right, fwd, 0.142, 0.100, _idw_weights(p_pelvis + up * 0.02, hip_allowed, {"pelvis": 0.9, "spine_01": 0.1})),
        ], n_seg=16)

        for side in ("l", "r"):
            b_th = _find_bone_name(arm, f"thigh_{side}") or "pelvis"
            b_ca = _find_bone_name(arm, f"calf_{side}") or b_th
            b_ft = _find_bone_name(arm, f"foot_{side}") or b_ca
            b_bl = _find_bone_name(arm, f"ball_{side}") or b_ft

            p_th = _bone_pos(arm, b_th, default=(0.09 if side == "l" else -0.09, 0.0, 0.93))
            p_kn = _bone_pos(arm, b_ca, default=(0.09 if side == "l" else -0.09, 0.0, 0.53))
            p_ft = _bone_pos(arm, b_ft, default=(0.09 if side == "l" else -0.09, 0.0, 0.10))
            p_bl = _bone_pos(arm, b_bl, default=(0.09 if side == "l" else -0.09, -0.11, 0.02))

            leg_allowed = ("pelvis", f"thigh_{side}", f"calf_{side}", f"foot_{side}")
            leg_spec = [
                (p_th + up * 0.010, 0.070, 0.074, {"pelvis": 0.45, b_th: 0.55}),
                (p_th.lerp(p_kn, 0.48), 0.068, 0.071, {b_th: 1.0}),
                (p_kn, 0.062, 0.063, {b_th: 0.45, b_ca: 0.55}),
                (p_kn.lerp(p_ft, 0.65), 0.058, 0.058, {b_ca: 1.0}),
                (p_ft + up * 0.04, 0.055, 0.057, {b_ca: 0.75, b_ft: 0.25}),
            ]
            _loft_chain(
                bm_pants,
                w_pants,
                [(pt, right, fwd, ru, rv, _idw_weights(pt, leg_allowed, fb)) for pt, ru, rv, fb in leg_spec],
                n_seg=14,
            )

            foot_allowed = (f"calf_{side}", f"foot_{side}", f"ball_{side}")
            foot_base_z = min(p_ft.z - 0.08, p_bl.z - 0.015)
            heel_c = Vector((p_ft.x, p_ft.y, foot_base_z + 0.055)) - fwd * 0.035
            mid_c = heel_c.lerp(Vector((p_bl.x, p_bl.y, foot_base_z + 0.052)), 0.55)
            toe_c = Vector((p_bl.x, p_bl.y, foot_base_z + 0.042)) + fwd * 0.055
            shoe_spec = [
                (heel_c, 0.048, 0.048, {b_ft: 1.0}),
                (mid_c, 0.044, 0.050, {b_ft: 0.55, b_bl: 0.45}),
                (toe_c, 0.030, 0.044, {b_bl: 1.0}),
            ]
            _loft_chain(bm_shoes, w_shoes, [(pt, up, right, ru, rv, _idw_weights(pt, foot_allowed, fb)) for pt, ru, rv, fb in shoe_spec], n_seg=12)
            sole_spec = [
                (heel_c - up * 0.030, 0.020, 0.051, {b_ft: 1.0}),
                (mid_c - up * 0.028, 0.019, 0.053, {b_ft: 0.55, b_bl: 0.45}),
                (toe_c - up * 0.022, 0.015, 0.046, {b_bl: 1.0}),
            ]
            _loft_chain(bm_soles, w_soles, [(pt, up, right, ru, rv, _idw_weights(pt, foot_allowed, fb)) for pt, ru, rv, fb in sole_spec], n_seg=12)

        _smooth_and_bind(f"{prefix}_PantsMesh", bm_pants, w_pants, pants_m, iters=4)
        _smooth_and_bind(f"{prefix}_ShoeMesh", bm_shoes, w_shoes, shoe_m, iters=3)
        _smooth_and_bind(f"{prefix}_SoleMesh", bm_soles, w_soles, sole_m, iters=3)

        # 3. Seamless Neck (pure _loft_chain in SkinMesh) + Big Expressive Cartoon Human Head (dedicated HeadMesh!)
        _loft_chain(skin_bm, w_skin, [
            (sh_mid, right, fwd, 0.058, 0.058, {"spine_03": 0.70, "neck_01": 0.30}),
            (p_neck, right, fwd, 0.054, 0.054, {"spine_03": 0.25, "neck_01": 0.60, "Head": 0.15}),
            (p_head + up * 0.03, right, fwd, 0.050, 0.052, {"neck_01": 0.35, "Head": 0.65}),
        ], n_seg=14)
        _smooth_and_bind(f"{prefix}_SkinMesh", skin_bm, w_skin, skin_m, iters=3)

        head_c = p_head + up * 0.130 + fwd * 0.012
        bm_head = bmesh.new()
        bmesh.ops.create_uvsphere(
            bm_head,
            u_segments=22,
            v_segments=14,
            radius=1.0,
            matrix=Matrix.Translation(head_c) @ Matrix.Diagonal((0.108, 0.116, 0.132, 1.0)),
        )
        bm_head.verts.ensure_lookup_table()
        for v in bm_head.verts:
            rel = v.co - head_c
            dx = rel.dot(right)
            df = rel.dot(fwd)
            dz = rel.dot(up)
            if dz < -0.025:
                chin_t = min(1.0, abs(dz + 0.025) / 0.11)
                v.co -= right * (dx * 0.24 * chin_t)
                v.co += fwd * (0.012 * chin_t * (1.0 - chin_t * 0.35))
            if df > 0.04 and -0.04 < dz < 0.01 and abs(dx) > 0.03:
                v.co += fwd * 0.008
            if df > 0.06 and 0.004 < dz < 0.042 and 0.018 < abs(dx) < 0.066:
                v.co -= fwd * 0.009

        _add_bm_sphere(bm_head, head_c + fwd * 0.114 - up * 0.012, 1.0, (0.015, 0.019, 0.017), right, fwd, up, 10, 6)
        _add_bm_sphere(bm_head, head_c + fwd * 0.107 + up * 0.006, 1.0, (0.010, 0.014, 0.018), right, fwd, up, 8, 6)
        for s_ear in (-1.0, 1.0):
            _add_bm_sphere(bm_head, head_c + right * (s_ear * 0.104) - fwd * 0.010 - up * 0.012, 1.0, (0.016, 0.022, 0.030), right, fwd, up, 10, 6)
        _bind_bmesh_weighted(f"{prefix}_HeadMesh", bm_head, [{"Head": 1.0}] * len(bm_head.verts), arm, skin_m, smooth=True)

        # 4. Structured Layered Hair / Beanie
        bm_hair = bmesh.new()
        if outfit == "prankster":
            bm_beanie = bmesh.new()
            _add_bm_sphere(bm_beanie, head_c + up * 0.048 - fwd * 0.016, 1.0, (0.118, 0.126, 0.100), right, fwd, up, 18, 10)
            _add_bm_sphere(bm_beanie, head_c + up * 0.026 - fwd * 0.016, 1.0, (0.123, 0.130, 0.038), right, fwd, up, 18, 6)
            _bind_bmesh_weighted(f"{prefix}_BeanieMesh", bm_beanie, [{"Head": 1.0}] * len(bm_beanie.verts), arm, beanie_m, smooth=True)
            _add_bm_sphere(bm_hair, head_c + up * 0.022 + fwd * 0.092 - right * 0.01, 1.0, (0.066, 0.030, 0.026), right, fwd, up, 12, 6)
        else:
            _add_bm_sphere(bm_hair, head_c + up * 0.052 - fwd * 0.014, 1.0, (0.116, 0.124, 0.095), right, fwd, up, 18, 10)
            _add_bm_sphere(bm_hair, head_c + up * 0.008 - fwd * 0.054, 1.0, (0.110, 0.078, 0.102), right, fwd, up, 14, 8)
            _add_bm_sphere(bm_hair, head_c + up * 0.092 + fwd * 0.052 - right * 0.018, 1.0, (0.084, 0.060, 0.042), right, fwd, up, 14, 8)
            _add_bm_sphere(bm_hair, head_c + up * 0.070 + fwd * 0.074 + right * 0.035, 1.0, (0.052, 0.035, 0.028), right, fwd, up, 10, 6)
            for s_sb in (-1.0, 1.0):
                _add_bm_box(bm_hair, head_c + right * (s_sb * 0.100) + fwd * 0.014 + up * 0.012, (0.022, 0.034, 0.066), right, fwd, up, tilt_deg=s_sb * 4.0)
        _bind_bmesh_weighted(f"{prefix}_HairMesh", bm_hair, [{"Head": 1.0}] * len(bm_hair.verts), arm, hair_m, smooth=True)

        # 5. Expressive Cartoon Eyes (white sclera + iris + pupil + catchlight + upper eyelid rim + brows + warm smile)
        eye_f = 0.105
        eye_z = 0.016
        eye_x = 0.041
        bm_eyew = bmesh.new()
        bm_iris = bmesh.new()
        bm_pup = bmesh.new()
        bm_lash = bmesh.new()
        bm_brows = bmesh.new()
        bm_lips = bmesh.new()
        for side_s in (-1.0, 1.0):
            ep = head_c + right * (side_s * eye_x) + fwd * eye_f + up * eye_z
            _add_bm_sphere(bm_eyew, ep, 1.0, (0.019, 0.011, 0.021), right, fwd, up, 12, 8)
            _add_bm_sphere(bm_iris, ep + fwd * 0.008, 1.0, (0.012, 0.006, 0.0135), right, fwd, up, 12, 8)
            _add_bm_sphere(bm_pup, ep + fwd * 0.012, 1.0, (0.0065, 0.0035, 0.0075), right, fwd, up, 10, 6)
            _add_bm_sphere(bm_eyew, ep + right * 0.0042 + up * 0.005 + fwd * 0.0135, 1.0, (0.0030, 0.0018, 0.0030), right, fwd, up, 6, 4)
            _add_bm_box(bm_lash, ep + fwd * 0.005 + up * 0.019, (0.034, 0.012, 0.0052), right, fwd, up, tilt_deg=side_s * -4.0)
            _add_bm_box(bm_brows, ep + fwd * 0.006 + up * 0.032, (0.032, 0.011, 0.0080), right, fwd, up, tilt_deg=side_s * -7.0)
        _add_bm_sphere(bm_lips, head_c + fwd * 0.106 - up * 0.050, 1.0, (0.030, 0.011, 0.0075), right, fwd, up, 12, 6)

        _bind_bmesh_weighted(f"{prefix}_EyeWhiteMesh", bm_eyew, [{"Head": 1.0}] * len(bm_eyew.verts), arm, eye_w_m, smooth=True)
        _bind_bmesh_weighted(f"{prefix}_EyeIrisMesh", bm_iris, [{"Head": 1.0}] * len(bm_iris.verts), arm, eye_iris_m, smooth=True)
        _bind_bmesh_weighted(f"{prefix}_EyePupilMesh", bm_pup, [{"Head": 1.0}] * len(bm_pup.verts), arm, eye_p_m, smooth=True)
        _bind_bmesh_weighted(f"{prefix}_LashMesh", bm_lash, [{"Head": 1.0}] * len(bm_lash.verts), arm, lash_m, smooth=True)
        _bind_bmesh_weighted(f"{prefix}_BrowsMesh", bm_brows, [{"Head": 1.0}] * len(bm_brows.verts), arm, hair_m, smooth=True)
        _bind_bmesh_weighted(f"{prefix}_LipsMesh", bm_lips, [{"Head": 1.0}] * len(bm_lips.verts), arm, lip_m, smooth=True)
    finally:
        arm.data.pose_position = prev_pose
        bpy.context.view_layer.update()


def setup_character(
    beats: list[dict[str, Any]],
    prop_focuses: dict[str, tuple[float, float, float]],
    opening_theme: str = "doorbell",
) -> dict[int, Vector]:
    kit.load_library(UAL_GLB)
    if not kit.CLIPS:
        raise RuntimeError(f"No animation clips loaded from {UAL_GLB}")

    available = sorted(kit.CLIPS.keys())
    print(f"[blender] Loaded {len(available)} clips; sample keys: {available[:10]}", flush=True)

    default_idle = next(
        (k for token in ("idle_loop", "idle", "stand") for k in available if token in k.lower()),
        available[0],
    )
    idle_clip = _pick_clip("Idle_Loop", default_idle)
    talk_clip = _pick_clip("Idle_Talking_Loop", idle_clip)
    walk_clip = _pick_clip("Walk_Loop", idle_clip)
    interact_clip = _pick_clip("Interact", talk_clip)
    fix_clip = _pick_clip("Fixing_Kneeling", interact_clip)
    look_up_clip = _pick_clip("Pistol_Aim_Up", interact_clip)
    shock_clips = [
        _pick_clip(name, idle_clip)
        for name in ("Hit_Chest", "Hit_Head", "Jump_Start", "Crouch_Idle_Loop")
    ]
    dance_clip = _pick_clip("Dance_Loop", talk_clip)

    desired_clips = [
        idle_clip,
        talk_clip,
        walk_clip,
        _pick_clip("Jog_Fwd_Loop", walk_clip),
        interact_clip,
        fix_clip,
        look_up_clip,
        *shock_clips,
        dance_clip,
    ]
    used_clips = [c for c in dict.fromkeys(desired_clips) if c in kit.CLIPS]

    arm = kit.add_character("Homeowner", UAL_GLB, height=1.85, clips=used_clips)
    char_meshes = [o for o in bpy.data.objects if o.type == "MESH" and (o == kit.BODY["Homeowner"] or o.parent == arm)]
    stylize_human_character(arm, char_meshes, prefix="Hero", outfit="hero")

    # Optional second real rigged human character ("Prankster") replacing legacy boxy intruder!
    run_beats = [
        b for b in beats
        if b.get("character_action") == "intruder_run" or b.get("camera_shot") == "night_intruder_porch"
    ]
    if run_beats:
        try:
            jog_clip = _pick_clip("Jog_Fwd_Loop", walk_clip)
            p_clips = list(dict.fromkeys([c for c in (idle_clip, jog_clip, walk_clip, interact_clip) if c in kit.CLIPS]))
            arm2 = kit.add_character("Prankster", UAL_GLB, height=1.74, clips=p_clips)
            p_meshes = [o for o in bpy.data.objects if o.type == "MESH" and (o == kit.BODY["Prankster"] or o.parent == arm2)]
            stylize_human_character(arm2, p_meshes, prefix="Prank", outfit="prankster")
            kit.away("Prankster", 0.0)
            for rb in run_beats:
                rt0 = float(rb["start"])
                rt1 = float(rb["end"])
                mid_t = rt0 + max(0.8, (rt1 - rt0) * 0.55)
                kit.walk_to(
                    "Prankster",
                    jog_clip,
                    rt0,
                    Vector((-3.2, -3.5, 0.04)),
                    Vector((0.25, 1.82, 0.24)),
                    then=interact_clip,
                    speed_scale=1.35,
                )
                if mid_t + 0.5 < rt1:
                    kit.walk_to(
                        "Prankster",
                        jog_clip,
                        mid_t,
                        Vector((0.25, 1.82, 0.24)),
                        Vector((-4.2, -3.9, 0.04)),
                        then=idle_clip,
                        speed_scale=1.50,
                    )
                kit.away("Prankster", rt1 + 0.05)
        except Exception as p_exc:
            print(f"[blender][warn] Prankster rig skipped safely: {p_exc}", flush=True)

    theme_first_spots = {
        "package_theft": Vector((-0.55, 1.95, 0.24)),
        "sink_tap": Vector((-1.75, 2.05, 0.04)),
        "thermostat_hvac": Vector((0.72, 3.25, 0.42)),
        "trash_pest": Vector((1.75, -1.75, 0.04)),
        "car_garage": Vector((3.45, -2.05, 0.04)),
        "squeaky_door": Vector((0.36, 1.95, 0.24)),
        "loose_floorboard": Vector((-0.92, 1.65, 0.24)),
        "mailbox_flag": Vector((0.72, -3.55, 0.04)),
        "smoke_alarm": Vector((-0.95, 0.45, 0.04)),
        "lawn_sprinkler": Vector((-0.95, -2.25, 0.04)),
        "fridge_unit": Vector((-1.42, 1.65, 0.04)),
        "doorbell": Vector((0.22, 3.45, 0.42)),
    }
    spots = [
        theme_first_spots.get(opening_theme, Vector((0.22, 3.45, 0.42))),
        Vector((-1.95, 1.15, 0.04)),  # Front-left facade beside sink/pipes
        Vector((1.35, -1.65, 0.04)),  # Front walkway right (out of prankster porch path)
        Vector((-1.65, -2.35, 0.04)), # Front yard left
        Vector((1.45, -2.65, 0.04)),  # Yard driveway view
        Vector((-0.45, -3.15, 0.04)), # Street-edge punchline view
    ]

    char_positions: dict[int, Vector] = {}
    cur_pos = spots[0]
    for i, beat in enumerate(beats):
        t0 = 0.0 if i == 0 else float(beat["start"])
        t1 = float(beat["end"])
        dur = max(0.5, t1 - t0)
        action = beat.get("character_action", "idle")
        beat_props = beat.get("props", [])
        look_target = prop_focuses.get(beat_props[0], (0.0, 2.5, 1.6)) if beat_props else (0.0, -7.0, 1.5)
        esc = i / max(1, len(beats) - 1)

        # Keep Homeowner out of the porch when Prankster dashes onto porch so characters never clip together!
        if action == "intruder_run" or beat.get("camera_shot") == "night_intruder_porch":
            cur_pos = Vector((-1.95, -1.85, 0.04))
            kit.pose("Homeowner", t0, cur_pos, kit.face(cur_pos, (0.2, 1.8)))
            kit.act("Homeowner", shock_clips[0], t0, blend=0.14)
            char_positions[i] = cur_pos.copy()
            continue

        if action == "walk" and dur >= 1.2:
            next_pos = spots[min(len(spots) - 1, (i % (len(spots) - 1)) + 1)]
            dist = (next_pos - cur_pos).length
            walk_speed = max(0.8, kit.speed("Homeowner", walk_clip))
            target_walk_dur = max(0.6, dur - 0.35)
            speed_scale = max(0.8, (dist / target_walk_dur) / walk_speed) if dist > 0.4 else 1.0
            if dist > 0.4:
                kit.walk_to(
                    "Homeowner",
                    walk_clip,
                    t0,
                    cur_pos,
                    next_pos,
                    then=interact_clip if esc < 0.5 else look_up_clip,
                    speed_scale=speed_scale,
                )
                cur_pos = next_pos
                char_positions[i] = cur_pos.copy()
                continue

        b1_look_map = {
            "package_theft": (-0.65, -0.45, 1.35),
            "sink_tap": (-2.45, -0.65, 1.35),
            "thermostat_hvac": (0.25, 4.65, 1.48),
            "trash_pest": (2.15, -4.45, 1.30),
            "car_garage": (3.95, -4.85, 1.35),
            "squeaky_door": (-0.35, 1.95, 1.25),
            "loose_floorboard": (-0.15, 1.55, 0.72),
            "mailbox_flag": (1.55, -3.95, 1.30),
            "smoke_alarm": (0.0, 1.65, 2.10),
            "lawn_sprinkler": (-2.05, -2.55, 0.85),
            "fridge_unit": (-2.35, 1.85, 1.20),
            "doorbell": (0.05, 4.95, 1.50),
        }
        b1_look = b1_look_map.get(opening_theme, (0.05, 4.95, 1.50))

        if action == "react":
            if i > 0 and i >= max(2, len(beats) - 3) and cur_pos.y > -2.1:
                cur_pos = spots[-1]
            # On Beat 1 keep Homeowner angled toward opening camera & hero prop so face + prop both read cleanly
            react_look = b1_look if i == 0 else look_target
            yaw = kit.face(cur_pos, react_look) if i < len(beats) - 1 else kit.face(cur_pos, (0.0, -8.0))
            kit.pose("Homeowner", t0, cur_pos, yaw)
            clip = interact_clip if i == 0 else shock_clips[i % len(shock_clips)]
            kit.act("Homeowner", clip, t0, blend=0.12)
            # Follow shock hit with looking up at giant incoming structures or talking to camera!
            if t0 + 1.15 < t1 and not clip.endswith("_Loop"):
                followup = look_up_clip if esc >= 0.45 else talk_clip
                kit.act("Homeowner", followup, t0 + 0.95, blend=0.18)
        else:
            if i > 0 and i == len(beats) - 1:
                cur_pos = Vector((-0.45, -3.15, 0.04))
                yaw = kit.face(cur_pos, (0.0, -9.0))
            else:
                yaw = kit.face(cur_pos, b1_look if i == 0 else look_target)
            kit.pose("Homeowner", t0, cur_pos, yaw)
            if i <= 1:
                clip = interact_clip if i == 0 else talk_clip
            elif esc >= 0.55 and i < len(beats) - 1:
                clip = look_up_clip if i % 2 == 1 else talk_clip
            else:
                clip = talk_clip
            kit.act("Homeowner", clip, t0, blend=0.16)

        char_positions[i] = cur_pos.copy()
    return char_positions


# ------------------------------------------------------------------ Camera Framing & Collision Guardrails
SHOT_MODE_MAP = {
    "interior_hallway": "interior_hallway",
    "interior_closeup": "interior_closeup",
    "wire_pan_up": "wire_pan_up",
    "window_flythrough": "window_flythrough",
    "porch_reveal": "porch_reveal",
    "night_intruder_porch": "night_intruder_porch",
    "street_checkpoint": "street_checkpoint",
    "traffic_jam_aerial": "traffic_jam_aerial",
    "aerial_neighborhood": "aerial_neighborhood",
    "dome_climax": "dome_climax",
    # Semantic compatibility with legacy Gemini shot tokens
    "close_up_pan": "interior_closeup",
    "low_angle_push": "porch_reveal",
    "wide_orbit": "street_checkpoint",
    "top_down_reveal": "aerial_neighborhood",
    "dramatic_pullback": "dome_climax",
}


def guard_camera_pos(pos: Vector, dome_active: bool = False, allow_interior: bool = False) -> Vector:
    """Automated collision/distance guardrail preventing camera clipping through walls, roofs, or dome."""
    p = Vector(pos)
    p.z = max(0.85 if allow_interior else 1.05, p.z)

    # Keep outside Hero House + Porch + Garage AABB unless explicitly staged inside the hollow entryway/landing
    if not allow_interior and -4.1 <= p.x <= 7.0 and 0.4 <= p.y <= 8.4 and p.z < 6.4:
        if p.y < 3.0 or p.z < 4.5:
            p.y = min(p.y, 0.25)
        else:
            p.z = max(p.z, 6.6)

    # Keep outside rotating clamshell containment dome shell when active (unless interior callback shot)
    if dome_active and not allow_interior:
        dome_center = Vector((1.2, 4.4, 0.0))
        horiz = Vector((p.x - dome_center.x, p.y - dome_center.y, 0.0))
        if horiz.length < 8.4 and p.z < 8.4:
            if horiz.length < 1e-3:
                horiz = Vector((0.0, -1.0, 0.0))
            pushed = dome_center + horiz.normalized() * 8.6
            p.x, p.y = pushed.x, pushed.y

    # Exclusion cylinders for tall side props (guard tower, cooling tower, hydraulic crane)
    for cx, cy, rad, max_z in ((-5.6, 0.0, 2.5, 7.2), (7.8, 13.0, 4.6, 12.0), (-7.8, 5.8, 2.7, 11.2)):
        dx, dy = p.x - cx, p.y - cy
        d = math.hypot(dx, dy)
        if d < rad and p.z < max_z:
            nx, ny = (dx / d, dy / d) if d > 1e-3 else (0.0, -1.0)
            p.x = cx + nx * (rad + 0.2)
            p.y = cy + ny * (rad + 0.2)
    return p


def choreograph_camera(
    beats: list[dict[str, Any]],
    total_dur: float,
    prop_focuses: dict[str, tuple[float, float, float]],
    char_positions: dict[int, Vector],
    opening_theme: str = "doorbell",
) -> None:
    """@hiddenhome.3d-style interior-to-neighborhood camera rails with crisp shot cuts & guardrails."""
    n_beats = len(beats)
    dome_reveal_t = PROP_REVEAL_TIMES.get("concrete_dome", float("inf"))

    for i, beat in enumerate(beats):
        t0 = float(beat["start"])
        t1 = float(beats[i + 1]["start"]) if i + 1 < n_beats else total_dur
        raw_shot = str(beat.get("camera_shot", "porch_reveal")).strip().lower()
        shot_mode = SHOT_MODE_MAP.get(raw_shot, "porch_reveal")
        if raw_shot == "close_up_pan" and i > 1:
            shot_mode = "porch_reveal"

        sfx = beat.get("sfx", "pop")
        beat_props = beat.get("props", [])
        focus = Vector(prop_focuses.get(beat_props[0], (0.0, 2.4, 1.8))) if beat_props else Vector((0.0, 2.4, 1.8))
        c_pos = char_positions.get(i, Vector((-0.6, -1.6, 0.0)))
        esc = i / max(1, n_beats - 1)
        dome_active = t0 >= dome_reveal_t or ("concrete_dome" in beat_props)
        allow_interior = False

        # Fixed Beat-1 bug: trigger topic-specific hero framing even when Gemini picks low_angle_push (mapped to porch_reveal)!
        if i == 0 and opening_theme != "doorbell":
            if opening_theme == "package_theft":
                c0 = Vector((-1.15, -1.65, 1.62))
                c1 = Vector((-0.65, -0.65, 1.48))
                l0 = Vector((-0.22, 1.65, 1.02))
                l1 = Vector((-0.18, 1.60, 0.96))
                lens = 24
            elif opening_theme == "sink_tap":
                c0 = Vector((-2.85, -2.10, 1.55))
                c1 = Vector((-2.45, -1.05, 1.42))
                l0 = Vector((-2.22, 2.00, 1.08))
                l1 = Vector((-2.28, 2.00, 1.08))
                lens = 23
            elif opening_theme == "thermostat_hvac":
                allow_interior = True
                c0 = Vector((-0.75, 5.45, 1.62))
                c1 = Vector((-0.30, 4.75, 1.60))
                l0 = Vector((0.92, 3.45, 1.50))
                l1 = Vector((0.98, 3.48, 1.52))
                lens = 22
            elif opening_theme == "trash_pest":
                c0 = Vector((2.15, -5.85, 1.48))
                c1 = Vector((2.10, -4.65, 1.42))
                l0 = Vector((2.12, -1.95, 1.00))
                l1 = Vector((2.15, -1.98, 0.96))
                lens = 23
            elif opening_theme == "squeaky_door":
                c0 = Vector((0.95, -1.55, 1.42))
                c1 = Vector((0.45, -0.55, 1.38))
                l0 = Vector((-0.28, 2.15, 1.18))
                l1 = Vector((-0.36, 2.22, 1.16))
                lens = 24
            elif opening_theme == "loose_floorboard":
                c0 = Vector((-1.45, -1.65, 1.18))
                c1 = Vector((-0.78, -0.68, 1.08))
                l0 = Vector((-0.20, 1.52, 0.58))
                l1 = Vector((-0.14, 1.56, 0.62))
                lens = 24
            elif opening_theme == "mailbox_flag":
                c0 = Vector((0.45, -6.95, 1.52))
                c1 = Vector((1.05, -5.75, 1.45))
                l0 = Vector((1.55, -3.95, 1.24))
                l1 = Vector((1.62, -3.95, 1.32))
                lens = 24
            elif opening_theme == "smoke_alarm":
                c0 = Vector((-1.85, -2.15, 1.32))
                c1 = Vector((-1.05, -1.05, 1.48))
                l0 = Vector((-0.05, 1.55, 2.08))
                l1 = Vector((0.0, 1.65, 2.18))
                lens = 22
            elif opening_theme == "lawn_sprinkler":
                c0 = Vector((-0.35, -6.25, 1.42))
                c1 = Vector((-1.05, -4.95, 1.28))
                l0 = Vector((-1.95, -2.55, 0.72))
                l1 = Vector((-2.15, -2.55, 0.68))
                lens = 23
            elif opening_theme == "fridge_unit":
                c0 = Vector((-1.15, -2.35, 1.48))
                c1 = Vector((-1.65, -1.25, 1.42))
                l0 = Vector((-2.25, 1.85, 1.18))
                l1 = Vector((-2.42, 1.85, 1.22))
                lens = 23
            else:  # car_garage
                c0 = Vector((3.65, -6.45, 1.52))
                c1 = Vector((3.85, -5.25, 1.48))
                l0 = Vector((4.15, -1.65, 1.02))
                l1 = Vector((4.25, -1.55, 1.00))
                lens = 22
        elif shot_mode == "interior_hallway":
            # Positioned cleanly inside open hollow front entryway showing character's front/3-4 face + open red door + indoor chime!
            allow_interior = True
            c0 = Vector((-0.08, 5.28, 1.58))
            c1 = Vector((0.06, 4.55, 1.55))
            l0 = Vector((0.24, 2.85, 1.48))
            l1 = Vector((0.32, 2.85, 1.50))
            lens = 24
        elif shot_mode == "interior_closeup":
            if i == 0 and (focus.x > -0.5):
                allow_interior = True
                c0 = Vector((-0.08, 5.22, 1.58))
                c1 = Vector((0.06, 4.50, 1.55))
                l0 = Vector((0.24, 2.85, 1.48))
                l1 = Vector((0.32, 2.85, 1.50))
                lens = 24
            else:
                anchor = Vector((focus.x * 0.65 + c_pos.x * 0.35, min(focus.y, 2.4), max(1.15, min(focus.z, 1.9))))
                c0 = Vector((anchor.x - 1.15, anchor.y - 2.75, 1.48))
                c1 = Vector((anchor.x + 0.75, anchor.y - 2.95, 1.62))
                l0 = Vector((anchor.x - 0.10, anchor.y, anchor.z))
                l1 = Vector((focus.x * 0.75 + c_pos.x * 0.25, focus.y * 0.8 + c_pos.y * 0.2, max(1.15, anchor.z)))
                lens = 32
        elif shot_mode == "wire_pan_up":
            # Stay cleanly outside PorchRoof (Y < -1.8) while tilting smoothly up along wall conduit to open upstairs dormer!
            c0 = Vector((1.05, -2.85, 1.55))
            c1 = Vector((0.40, -1.95, 3.92))
            l0 = Vector((0.45, 2.25, 1.65))
            l1 = Vector((0.0, 2.15, 3.88))
            lens = 28
        elif shot_mode == "window_flythrough":
            # Smooth push toward the OPEN center dormer window (NO roof slab blocks this bay!) revealing upstairs chime!
            allow_interior = True
            c0 = Vector((0.18, -1.75, 3.88))
            c1 = Vector((0.06, 1.35, 3.88))
            l0 = Vector((0.0, 3.30, 3.88))
            l1 = Vector((0.0, 4.25, 3.88))
            lens = 34
        elif shot_mode == "night_intruder_porch":
            # 3/4 sunny/crisp yard angle catching prankster jogging onto cedar steps toward doorbell
            c0 = Vector((-3.25, -3.45, 1.58))
            c1 = Vector((-1.95, -2.05, 1.75))
            l0 = Vector((-0.45, 0.35, 1.15))
            l1 = Vector((0.20, 2.05, 1.32))
            lens = 26
        elif shot_mode == "porch_reveal":
            anchor_y = max(0.8, min(focus.y, 2.8))
            c0 = Vector((1.75, anchor_y - 6.0, 2.15))
            c1 = Vector((2.55, anchor_y - 8.2, 2.75))
            l0 = Vector((c_pos.x * 0.45, max(0.0, anchor_y * 0.55), 1.35))
            l1 = Vector((0.0, 1.4, 1.55))
            lens = 26
        elif shot_mode == "street_checkpoint":
            c0 = Vector((-5.8, -13.4, 3.45))
            c1 = Vector((5.0, -14.2, 4.15))
            l0 = Vector((-1.2, -5.5, 1.45))
            l1 = Vector((0.6, -1.0, 2.05))
            lens = 24
        elif shot_mode == "traffic_jam_aerial":
            # Dynamic drone sweep along backed-up traffic cars & roadside houses
            c0 = Vector((-15.5, -17.5, 8.6))
            c1 = Vector((6.2, -16.2, 9.6))
            l0 = Vector((-11.0, -9.5, 1.2))
            l1 = Vector((1.5, -5.0, 2.2))
            lens = 22
        elif shot_mode == "aerial_neighborhood":
            c0 = Vector((-10.8, -16.8, 10.6))
            c1 = Vector((9.5, -17.8, 11.8))
            l0 = Vector((-0.4, 2.4, 2.5))
            l1 = Vector((0.5, 3.6, 3.0))
            lens = 22
        else:  # dome_climax
            # On final callback beat, pull smoothly out from open dormer window across giant containment dome!
            if i == n_beats - 1 and (t1 - t0) >= 1.5:
                allow_interior = True
                c0 = Vector((0.10, 1.05, 3.88))
                c1 = Vector((13.0, -23.5, 14.0))
                l0 = Vector((0.0, 4.18, 3.88))
                l1 = Vector((1.0, 4.2, 3.6))
                lens = 22
            else:
                c0 = Vector((-5.5, -16.5, 5.2))
                c1 = Vector((13.2, -23.5, 14.0))
                l0 = Vector((c_pos.x * 0.4, 0.8, 2.2))
                l1 = Vector((1.0, 4.2, 3.5))
                lens = 22

        # Per-video dynamic camera rail mirror & angle/lens variation (exterior shots only so interiors never clip walls)
        if not allow_interior and not (i == 0 and opening_theme != "doorbell"):
            mir = float(ACTIVE_CAM_MIRROR)
            v_off = float(ACTIVE_CAM_VARIANT - 1)  # -1.0, 0.0, or +1.0
            c0 = Vector((c0.x * mir + v_off * 1.4, c0.y - abs(v_off) * 0.9, c0.z + v_off * 0.55))
            c1 = Vector((c1.x * mir - v_off * 1.2, c1.y - abs(v_off) * 0.6, c1.z + v_off * 0.45))
            lens = max(18, min(38, int(lens + v_off * 2)))

        c0 = guard_camera_pos(c0, dome_active=dome_active, allow_interior=allow_interior)
        c1 = guard_camera_pos(c1, dome_active=dome_active, allow_interior=allow_interior)

        kit.shot(t0, t1, c0, c1, l0, l1, lens=lens, fstop=8.0, ease="BEZIER")

        if sfx in ("heavy_thud", "alarm") and (t1 - t0) > 1.2:
            f_imp = kit.F(t0 + 0.28)
            if f_imp + 4 < kit.F(t1) - 1:
                dur_b = max(0.5, t1 - t0)
                f_mid = min(0.45, 0.28 / dur_b)
                f_end = min(0.65, 0.58 / dur_b)
                base_l = Vector(l0).lerp(Vector(l1), f_mid)
                end_l = Vector(l0).lerp(Vector(l1), f_end)
                kit.key(kit.target, f_imp, loc=base_l + Vector((0.0, 0.0, -0.20)), interp="LINEAR")
                kit.key(kit.target, f_imp + 2, loc=base_l + Vector((0.12, 0.0, 0.16)), interp="LINEAR")
                kit.key(kit.target, f_imp + 3, loc=end_l, interp="BEZIER")


# ------------------------------------------------------------------ Chunked EEVEE Next Render
def compute_beat_frame_ranges(
    beats: list[dict[str, Any]], total_frame_end: int, fps: int = FPS
) -> list[tuple[int, int, int]]:
    """Partition [1, total_frame_end] into contiguous (beat_num, start_frame, end_frame) slices."""
    def _to_frame(t: float) -> int:
        return int(round(t * fps)) + 1

    n = len(beats)
    ranges: list[tuple[int, int, int]] = []
    for i in range(n):
        f_start = 1 if i == 0 else max(1, _to_frame(float(beats[i]["start"])))
        if ranges and f_start <= ranges[-1][2]:
            f_start = ranges[-1][2] + 1
        if i == n - 1:
            f_end = max(f_start, total_frame_end)
        else:
            next_start = _to_frame(float(beats[i + 1]["start"]))
            f_end = max(f_start, next_start - 1)
        ranges.append((i + 1, f_start, f_end))
    return ranges


def _parse_chunk_args() -> tuple[int | None, int | None, int | None, int | None, list[int] | None]:
    argv = sys.argv[sys.argv.index("--") + 1 :] if "--" in sys.argv else []
    ap = argparse.ArgumentParser(add_help=False)
    ap.add_argument("--start-frame", type=int, default=None)
    ap.add_argument("--end-frame", type=int, default=None)
    ap.add_argument("--start-beat", type=int, default=None)
    ap.add_argument("--end-beat", type=int, default=None)
    ap.add_argument("--beat-indices", type=str, default=None)
    ns, _ = ap.parse_known_args(argv)

    start_frame = ns.start_frame
    end_frame = ns.end_frame
    start_beat = ns.start_beat
    end_beat = ns.end_beat
    beat_indices_raw = ns.beat_indices

    if start_frame is None and os.getenv("START_FRAME", "").strip():
        start_frame = int(os.getenv("START_FRAME", "").strip())
    if end_frame is None and os.getenv("END_FRAME", "").strip():
        end_frame = int(os.getenv("END_FRAME", "").strip())
    if start_beat is None and os.getenv("START_BEAT", "").strip():
        start_beat = int(os.getenv("START_BEAT", "").strip())
    if end_beat is None and os.getenv("END_BEAT", "").strip():
        end_beat = int(os.getenv("END_BEAT", "").strip())
    if beat_indices_raw is None and os.getenv("BEAT_INDICES", "").strip():
        beat_indices_raw = os.getenv("BEAT_INDICES", "").strip()

    beat_indices: list[int] | None = None
    if beat_indices_raw:
        beat_indices = sorted({int(tok.strip()) for tok in beat_indices_raw.split(",") if tok.strip()})
    return start_frame, end_frame, start_beat, end_beat, beat_indices


def _select_frame_spans(
    beat_ranges: list[tuple[int, int, int]],
    total_frame_end: int,
    start_frame: int | None,
    end_frame: int | None,
    start_beat: int | None,
    end_beat: int | None,
    beat_indices: list[int] | None,
) -> tuple[list[int], list[tuple[int, int]]]:
    if start_frame is not None or end_frame is not None:
        sf = 1 if start_frame is None else max(1, min(total_frame_end, start_frame))
        ef = total_frame_end if end_frame is None else max(1, min(total_frame_end, end_frame))
        if ef < sf:
            raise ValueError(f"Invalid frame range: start_frame={sf} > end_frame={ef}")
        overlapping = [b for b, b0, b1 in beat_ranges if b1 >= sf and b0 <= ef]
        return overlapping, [(sf, ef)]

    n = len(beat_ranges)
    if beat_indices:
        selected = sorted({b for b in beat_indices if 1 <= b <= n})
        if not selected:
            raise ValueError(f"BEAT_INDICES {beat_indices} outside valid 1..{n} beat range.")
    elif start_beat is not None or end_beat is not None:
        sb = 1 if start_beat is None else max(1, min(n, start_beat))
        eb = n if end_beat is None else max(1, min(n, end_beat))
        if eb < sb:
            raise ValueError(f"Invalid beat range: start_beat={sb} > end_beat={eb}")
        selected = list(range(sb, eb + 1))
    else:
        selected = list(range(1, n + 1))

    range_by_beat = {b: (f0, f1) for b, f0, f1 in beat_ranges}
    spans: list[tuple[int, int]] = []
    for b in selected:
        f0, f1 = range_by_beat[b]
        if spans and f0 <= spans[-1][1] + 1:
            spans[-1] = (spans[-1][0], max(spans[-1][1], f1))
        else:
            spans.append((f0, f1))
    return selected, spans


def _finalize_curves_blender42() -> None:
    kit._finalize_interp()
    for obj in list(bpy.data.objects):
        if not _obj_alive(obj):
            continue
        for fc in _safe_fcurves(obj):
            for k in fc.keyframe_points:
                if k.interpolation == "BEZIER":
                    if hasattr(k, "handle_left_type"):
                        k.handle_left_type = "AUTO_CLAMPED"
                    if hasattr(k, "handle_right_type"):
                        k.handle_right_type = "AUTO_CLAMPED"
    for datablocks in (bpy.data.worlds, bpy.data.materials, bpy.data.lights):
        for db in datablocks:
            for fc in _safe_fcurves(db):
                for k in fc.keyframe_points:
                    if k.interpolation == "BEZIER":
                        k.interpolation = "LINEAR"


def _set_prop_safe(target: Any, attr: str, value: Any) -> None:
    if target is not None and hasattr(target, attr):
        try:
            setattr(target, attr, value)
        except Exception as exc:
            print(f"[blender][warn] Could not set {attr}={value!r}: {exc}", flush=True)


def configure_eevee_and_render(
    frames_dir: str,
    thumb_path: str,
    beats: list[dict[str, Any]],
    total_frame_end: int,
) -> None:
    sc = kit.sc
    req_engine = os.getenv("RENDER_ENGINE_OVERRIDE", "").strip().upper()
    if req_engine == "CYCLES":
        try:
            import addon_utils
            addon_utils.enable("cycles", default_set=False)
        except Exception:
            pass
    engines = {e.identifier for e in sc.render.bl_rna.properties["engine"].enum_items}
    if req_engine and req_engine in engines:
        sc.render.engine = req_engine
    else:
        sc.render.engine = (
            "BLENDER_EEVEE_NEXT"
            if "BLENDER_EEVEE_NEXT" in engines
            else ("BLENDER_EEVEE" if "BLENDER_EEVEE" in engines else next(iter(engines)))
        )

    if sc.render.engine == "CYCLES":
        cyc = getattr(sc, "cycles", None)
        _set_prop_safe(cyc, "device", "CPU")
        _set_prop_safe(cyc, "samples", 5)
        _set_prop_safe(cyc, "use_adaptive_sampling", True)
        _set_prop_safe(cyc, "adaptive_threshold", 0.08)
        _set_prop_safe(cyc, "use_denoising", True)
        _set_prop_safe(cyc, "denoiser", "OPENIMAGEDENOISE")
        _set_prop_safe(cyc, "max_bounces", 2)
        _set_prop_safe(cyc, "diffuse_bounces", 1)
        _set_prop_safe(cyc, "glossy_bounces", 1)
        _set_prop_safe(cyc, "transmission_bounces", 1)
        _set_prop_safe(cyc, "transparent_max_bounces", 2)
        _set_prop_safe(cyc, "sample_clamp_indirect", 8.0)
        _set_prop_safe(cyc, "caustics_reflective", False)
        _set_prop_safe(cyc, "caustics_refractive", False)
        active_samples = 5
    else:
        ee = getattr(sc, "eevee", None)
        _set_prop_safe(ee, "taa_render_samples", 4)
        if not hasattr(ee, "taa_render_samples"):
            _set_prop_safe(ee, "taa_samples", 4)
        _set_prop_safe(ee, "use_shadows", True)
        _set_prop_safe(ee, "shadow_ray_count", 1)
        _set_prop_safe(ee, "shadow_step_count", 4)
        _set_prop_safe(ee, "shadow_resolution_scale", 0.85)
        _set_prop_safe(ee, "use_raytracing", False)
        _set_prop_safe(ee, "use_fast_gi", False)
        _set_prop_safe(ee, "use_gtao", False)
        _set_prop_safe(ee, "use_volumetric_lights", False)
        _set_prop_safe(ee, "use_shadow_jitter_overblur", False)
        active_samples = 4

    try:
        # Note: static bl_rna enum_items reports ['NONE'] for dynamic OCIO transforms/looks in Blender 4.2,
        # so assign directly inside try/except!
        for vt in ("AgX", "Filmic", "Standard"):
            try:
                sc.view_settings.view_transform = vt
                break
            except Exception:
                continue
        for cand in ("AgX - Punchy", "AgX - High Contrast", "AgX - Medium High Contrast", "Punchy", "High Contrast", "None"):
            try:
                sc.view_settings.look = cand
                break
            except Exception:
                continue
        _set_prop_safe(sc.view_settings, "exposure", 0.08)
    except Exception as exc:
        print(f"[blender][warn] Color management setup fallback: {exc}", flush=True)

    sc.render.resolution_x = RENDER_W
    sc.render.resolution_y = RENDER_H
    sc.render.resolution_percentage = 100
    sc.render.fps = FPS
    sc.render.use_overwrite = True
    sc.render.use_placeholder = False
    _set_prop_safe(sc.render, "use_file_extension", True)
    _set_prop_safe(sc.render, "use_persistent_data", False)
    sc.render.image_settings.file_format = "PNG"
    sc.render.image_settings.color_mode = "RGB"
    sc.render.filepath = os.path.join(frames_dir, "f_####")

    os.makedirs(frames_dir, exist_ok=True)
    start_frame, end_frame, start_beat, end_beat, beat_indices = _parse_chunk_args()
    beat_ranges = compute_beat_frame_ranges(beats, total_frame_end, fps=FPS)
    selected_beats, spans = _select_frame_spans(
        beat_ranges, total_frame_end, start_frame, end_frame, start_beat, end_beat, beat_indices
    )

    for f0, f1 in spans:
        for fn in range(f0, f1 + 1):
            fp = os.path.join(frames_dir, f"f_{fn:04d}.png")
            if os.path.isfile(fp):
                os.remove(fp)

    total_chunk_frames = sum(f1 - f0 + 1 for f0, f1 in spans)
    print(
        f"[blender] Rendering beats {selected_beats} ({total_chunk_frames} frames across {spans}, "
        f"{RENDER_W}x{RENDER_H} @ {FPS}fps, vt={sc.view_settings.view_transform}/{sc.view_settings.look}, "
        f"exposure=0.08, samples={active_samples}) via {sc.render.engine}...",
        flush=True,
    )
    for f0, f1 in spans:
        sc.frame_start = f0
        sc.frame_end = f1
        bpy.ops.render.render(animation=True)

    missing_rendered: list[int] = []
    for f0, f1 in spans:
        for fn in range(f0, f1 + 1):
            fp = os.path.join(frames_dir, f"f_{fn:04d}.png")
            if not os.path.isfile(fp) or os.path.getsize(fp) == 0:
                missing_rendered.append(fn)
    if missing_rendered:
        raise RuntimeError(
            f"Blender animation render finished with missing/empty frames: {missing_rendered[:20]} "
            f"(total missing={len(missing_rendered)}/{total_chunk_frames})"
        )
    print(f"[blender] Verified {total_chunk_frames}/{total_chunk_frames} rendered PNG frame(s).", flush=True)

    peak_beat_num = max(1, len(beats) - 1)
    _, p_f0, p_f1 = beat_ranges[peak_beat_num - 1]
    peak_frame = (p_f0 + p_f1) // 2
    if any(f0 <= peak_frame <= f1 for f0, f1 in spans):
        peak_png = os.path.join(frames_dir, f"f_{peak_frame:04d}.png")
        if os.path.isfile(peak_png):
            os.makedirs(os.path.dirname(thumb_path) or ".", exist_ok=True)
            try:
                subprocess.run(
                    [
                        "ffmpeg",
                        "-y",
                        "-loglevel",
                        "error",
                        "-i",
                        peak_png,
                        "-vf",
                        "scale=1080:1920:flags=lanczos",
                        "-q:v",
                        "2",
                        thumb_path,
                    ],
                    check=True,
                )
                print(f"[blender] Saved peak-escalation thumbnail to {thumb_path} (frame {peak_frame})", flush=True)
            except Exception as thumb_exc:
                print(f"[blender][warn] Non-fatal thumbnail export skip (assemble will fallback): {thumb_exc}", flush=True)


def main() -> None:
    script_path = os.path.join(REPO_ROOT, "data", "script.json")
    timing_path = os.path.join(REPO_ROOT, "data", "vo_timing.json")
    output_dir = os.path.join(REPO_ROOT, "output")
    frames_dir = os.path.join(output_dir, "frames")
    thumb_path = os.path.join(output_dir, "thumbnail.jpg")

    with open(script_path, "r", encoding="utf-8") as f:
        script = json.load(f)
    with open(timing_path, "r", encoding="utf-8") as f:
        timing = json.load(f)

    t_beats = timing["beats"] if isinstance(timing, dict) else timing
    s_beats = script["beats"]
    merged_beats: list[dict[str, Any]] = []
    for i, sb in enumerate(s_beats):
        tb = t_beats[i] if i < len(t_beats) else t_beats[-1]
        merged = dict(sb)
        merged["start"] = float(tb["start"])
        merged["end"] = float(tb["end"])
        merged_beats.append(merged)

    total_dur = (
        float(timing.get("total_duration", merged_beats[-1]["end"] + 0.65))
        if isinstance(timing, dict)
        else float(merged_beats[-1]["end"] + 0.65)
    )
    total_dur = max(total_dur, merged_beats[-1]["end"] + 0.4)

    manifest_path = os.path.join(REPO_ROOT, "data", "chunk_manifest.json")
    manifest_total_frames: int | None = None
    if os.path.isfile(manifest_path):
        try:
            with open(manifest_path, "r", encoding="utf-8") as mf:
                manifest = json.load(mf)
            if manifest.get("total_frames"):
                manifest_total_frames = int(manifest["total_frames"])
        except Exception as m_exc:
            print(f"[blender][warn] Could not read {manifest_path}: {m_exc}", flush=True)

    kit.setup(end_t=total_dur, out_dir=output_dir, mode="final", fps=FPS, aspect="9:16")
    if manifest_total_frames is not None and manifest_total_frames > 0:
        kit.sc.frame_end = manifest_total_frames
    total_frame_end = kit.sc.frame_end

    resolve_episode_visuals(script)
    build_environment(total_dur)

    opening_theme = detect_opening_theme(script)
    theme_prop = THEME_DEFAULT_PROP.get(opening_theme, "doorbell")
    print(f"[blender] Beat-1 opening visual theme: '{opening_theme}' (opener_prop='{theme_prop}')", flush=True)

    prop_focuses: dict[str, tuple[float, float, float]] = {}
    built_props: set[str] = set()
    if merged_beats and theme_prop not in merged_beats[0].get("props", []):
        opener_builder = PROP_BUILDERS.get(theme_prop)
        if opener_builder is not None:
            try:
                info = opener_builder(total_dur)
                animate_prop_entrance(theme_prop, info, 0.0, total_dur)
                prop_focuses[theme_prop] = info["focus"]
                built_props.add(theme_prop)
            except Exception as op_exc:
                print(f"[blender][warn] Opening prop '{theme_prop}' skipped safely: {op_exc}", flush=True)

    for beat_idx_i, beat in enumerate(merged_beats):
        reveal_t = 0.0 if beat_idx_i == 0 else float(beat["start"])
        for prop_name in beat.get("props", []):
            if prop_name in built_props:
                continue
            builder = PROP_BUILDERS.get(prop_name)
            if builder is None:
                continue
            try:
                info = builder(total_dur)
                animate_prop_entrance(prop_name, info, reveal_t, total_dur)
                prop_focuses[prop_name] = info["focus"]
                built_props.add(prop_name)
            except Exception as prop_exc:
                print(
                    f"[blender][warn] Prop '{prop_name}' failed safely (skipping prop): {prop_exc}",
                    flush=True,
                )

    char_positions: dict[int, Vector] = {}
    try:
        char_positions = setup_character(merged_beats, prop_focuses, opening_theme=opening_theme)
    except Exception as char_exc:
        print(f"[blender][warn] Character setup degraded cleanly (rendering without hero rig): {char_exc}", flush=True)

    try:
        animate_door_and_vfx(merged_beats, total_dur)
    except Exception as vfx_exc:
        print(f"[blender][warn] Door/VFX animation skipped safely: {vfx_exc}", flush=True)

    try:
        animate_lighting(merged_beats, total_dur)
    except Exception as light_exc:
        print(f"[blender][warn] Lighting animation fallback: {light_exc}", flush=True)

    try:
        choreograph_camera(merged_beats, total_dur, prop_focuses, char_positions, opening_theme=opening_theme)
    except Exception as cam_exc:
        print(f"[blender][warn] Camera choreography fallback shot used: {cam_exc}", flush=True)
        kit.shot(0.0, total_dur, (-5.5, -14.5, 4.2), (4.5, -15.5, 5.2), (0.0, 2.5, 2.0), (0.0, 3.0, 2.2), lens=24, ease="BEZIER")

    try:
        kit._build_nla()
    except Exception as nla_exc:
        print(f"[blender][warn] NLA build skipped safely: {nla_exc}", flush=True)
    try:
        _finalize_curves_blender42()
    except Exception as fc_exc:
        print(f"[blender][warn] Curve finalization fallback: {fc_exc}", flush=True)
    kit.sc.frame_set(1)
    configure_eevee_and_render(frames_dir, thumb_path, merged_beats, total_frame_end)


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        traceback.print_exc()
        print(f"[blender][FATAL] build_scene.py failed: {exc}", file=sys.stderr, flush=True)
        sys.exit(1)
