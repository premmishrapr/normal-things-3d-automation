"""Gemini 3D comedy script & choreography generator for Normal Things 3D.

Reads the selected Google Sheet topic (or data/topic.json), selects a
deterministic per-video visual profile (style preset, lighting mood,
escalation arc, hero opener prop, and camera variation), invokes Gemini with
fallback (gemini-4-hydrogen -> gemini-3.8-flash -> gemini-3.6-flash ->
gemini-3.5-flash-lite) and retries, validates and normalizes all 3D props,
camera shots, lighting phases, SFX, and character actions, and writes
data/script.json.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
import hashlib
import inspect
import json
import os
import re
import time
from typing import Any

from google import genai
from google.genai import types

import trending_tags

MODEL_FALLBACK_CHAIN = [
    "gemini-4-hydrogen",
    "gemini-4-neon",
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
    "gemini-3-flash-preview",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
    "gemini-2.5-pro",
    "gemini-2.0-flash",
    "gemini-2.0-flash-lite",
    "gemini-helium",
    "gemini-4-carbon",
    "gemini-1.5-flash",
    "gemini-1.5-pro",
]
MAX_RETRIES_PER_MODEL = 2
MAX_MODEL_PASSES = 3
TRANSIENT_PASS_BACKOFF_SEC = 8.0
MAX_TOTAL_SCRIPT_SEC = 270.0
GEMINI_HTTP_TIMEOUT_MS = 45_000
GEMINI_ATTEMPT_DEADLINE_SEC = 55.0

EXCLUDED_DISCOVER_TOKENS = (
    "embedding",
    "embed",
    "tts",
    "audio",
    "live",
    "imagen",
    "veo",
    "aqa",
    "learnlm",
    "robotics",
    "computer-use",
    "deep-research",
    "nano-banana",
    "image",
    "transcribe",
    "lyria",
    "native-audio",
)

ALLOWED_CAMERA_SHOTS = (
    "interior_hallway",
    "interior_closeup",
    "wire_pan_up",
    "window_flythrough",
    "porch_reveal",
    "night_intruder_porch",
    "street_checkpoint",
    "traffic_jam_aerial",
    "aerial_neighborhood",
    "dome_climax",
    "wide_orbit",
    "low_angle_push",
    "top_down_reveal",
    "close_up_pan",
    "dramatic_pullback",
)
ALLOWED_LIGHTING = ("day", "sunset", "night")
ALLOWED_SFX = (
    "pop",
    "ding_dong",
    "ding",
    "rain",
    "zap",
    "drill",
    "shutter",
    "alarm",
    "heavy_thud",
)
ALLOWED_VFX = ("none", "rain", "sound_waves", "wire_spark", "laser_scan", "smoke")
ALLOWED_ACTIONS = ("idle", "walk", "react", "intruder_run", "look_up")

SUPPORTED_PROPS = (
    # 12 topic-specific everyday Beat-1 hero opener props
    "doorbell",
    "package_box",
    "thermostat_wall",
    "trash_bin",
    "driveway_car",
    "leaky_tap_pipes",
    "squeaky_door",
    "loose_floorboard",
    "mailbox_flag",
    "smoke_alarm",
    "lawn_sprinkler",
    "fridge_unit",
    # 20 escalation / defense / civic / industrial / climax props
    "drip_shield",
    "upstairs_chime",
    "power_cables",
    "cctv_camera",
    "floodlight_tower",
    "steel_bollards",
    "laser_fence",
    "guard_tower",
    "security_booth",
    "traffic_backup",
    "radar_dome",
    "satellite_dish",
    "cooling_tower",
    "blast_doors",
    "concrete_dome",
    "dome_hatch",
    "warning_beacon",
    "drone_turret",
    "industrial_hvac",
    "hydraulic_crane",
)

VISUAL_STYLES = (
    "colonial_cream",
    "modern_charcoal",
    "coastal_sage",
    "brick_autumn",
    "craftsman_navy",
    "desert_stucco",
    "pastel_mint",
    "emerald_cabin",
)

LIGHTING_MOODS = (
    "crisp_morning",
    "bright_noon",
    "golden_afternoon",
    "warm_sunset",
)

# 5 genuinely distinct escalation journeys & climax structures so every video
# does NOT end with the same concrete dome or follow the same doorbell sequence.
ESCALATION_ARCS: dict[str, dict[str, Any]] = {
    "concrete_lockdown": {
        "label": "Suburban Containment Bunker",
        "description": "escalate from the household fix into sealed armored doors, perimeter warnings, and a giant concrete containment dome over the house",
        "pool": (
            "power_cables",
            "cctv_camera",
            "steel_bollards",
            "blast_doors",
            "warning_beacon",
            "guard_tower",
            "floodlight_tower",
            "concrete_dome",
            "dome_hatch",
        ),
        "shots": (
            "low_angle_push",
            "close_up_pan",
            "porch_reveal",
            "wide_orbit",
            "street_checkpoint",
            "aerial_neighborhood",
            "dome_climax",
        ),
    },
    "fortress_perimeter": {
        "label": "Laser Security Fortress",
        "description": "escalate into paranoid backyard surveillance, steel bollards, glowing red laser fences, autonomous mini-drone turret, and stadium floodlights (NO concrete dome)",
        "pool": (
            "cctv_camera",
            "floodlight_tower",
            "steel_bollards",
            "laser_fence",
            "guard_tower",
            "drone_turret",
            "warning_beacon",
            "power_cables",
            "blast_doors",
        ),
        "shots": (
            "low_angle_push",
            "porch_reveal",
            "night_intruder_porch",
            "wide_orbit",
            "street_checkpoint",
            "top_down_reveal",
            "dramatic_pullback",
        ),
    },
    "neighborhood_blockade": {
        "label": "Full Avenue Traffic Blockade",
        "description": "escalate until the DIY fix spills onto the sidewalk and street, triggering a checkpoint booth, massive backed-up traffic jam, crane crew, and strobe sirens (NO concrete dome)",
        "pool": (
            "steel_bollards",
            "security_booth",
            "traffic_backup",
            "warning_beacon",
            "hydraulic_crane",
            "floodlight_tower",
            "cctv_camera",
            "guard_tower",
            "power_cables",
        ),
        "shots": (
            "low_angle_push",
            "porch_reveal",
            "street_checkpoint",
            "traffic_jam_aerial",
            "wide_orbit",
            "top_down_reveal",
            "aerial_neighborhood",
        ),
    },
    "orbital_relay": {
        "label": "Rooftop Radar & Power Grid",
        "description": "escalate into ridiculous utility overkill: heavy power cables, industrial HVAC chillers, cooling tower steam, rooftop radar array with sweeping green beam, and a giant satellite dish (NO concrete dome)",
        "pool": (
            "power_cables",
            "industrial_hvac",
            "cooling_tower",
            "radar_dome",
            "satellite_dish",
            "floodlight_tower",
            "warning_beacon",
            "drone_turret",
            "cctv_camera",
        ),
        "shots": (
            "low_angle_push",
            "close_up_pan",
            "wire_pan_up",
            "window_flythrough",
            "wide_orbit",
            "aerial_neighborhood",
            "dramatic_pullback",
        ),
    },
    "mega_compound": {
        "label": "Industrial Construction Overkill",
        "description": "escalate from a tiny annoyance into industrial machinery taking over the yard: hydraulic crane, HVAC chiller, cooling tower, armored blast doors, and a final containment drop",
        "pool": (
            "power_cables",
            "industrial_hvac",
            "hydraulic_crane",
            "cooling_tower",
            "security_booth",
            "blast_doors",
            "drone_turret",
            "concrete_dome",
            "warning_beacon",
        ),
        "shots": (
            "low_angle_push",
            "porch_reveal",
            "close_up_pan",
            "street_checkpoint",
            "traffic_jam_aerial",
            "aerial_neighborhood",
            "dome_climax",
        ),
    },
}

OPENER_KEYWORDS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("smoke_alarm", (r"smoke\s+alarm", r"smoke\s+detector", r"carbon\s+monoxide", r"fire\s+alarm", r"low\s+battery", r"\bchirp(?:ing)?\b", r"\bbeep(?:ing)?\b", r"\bdetector\b")),
    ("mailbox_flag", (r"\bmailbox\b", r"\bmail\b", r"\bpostbox\b", r"junk\s+mail", r"\benvelopes?\b", r"\bletters?\b", r"\bflyers?\b", r"\bcoupons?\b")),
    ("loose_floorboard", (r"\bfloorboards?\b", r"\bsubfloor\b", r"porch\s+board", r"\bplanks?\b", r"\bstairs?\b", r"\bcreaky\b", r"\bfloor\b", r"\btiles?\b")),
    ("squeaky_door", (r"\bsqueak(?:y|ing)?\b", r"\bhinges?\b", r"\bcreak(?:ing)?\b", r"front\s+door", r"door\s*knob", r"jammed\s+door", r"\bdraft(?:y)?\b")),
    ("lawn_sprinkler", (r"\bsprinklers?\b", r"\bhose\b", r"\blawn\b", r"\bgrass\b", r"\bgarden\b", r"\bhoa\b", r"\bmower\b", r"\bweeds?\b", r"\bhedge\b")),
    ("fridge_unit", (r"\brefrigerators?\b", r"\bfridges?\b", r"\bfreezers?\b", r"ice\s+maker", r"\bmicrowaves?\b", r"\btoasters?\b", r"\boven\b", r"\bappliances?\b")),
    ("package_box", (r"\bpackages?\b", r"\bparcels?\b", r"\bamazon\b", r"\bdelivery\b", r"porch\s+pirates?", r"stolen\s+box")),
    ("leaky_tap_pipes", (r"\bfaucets?\b", r"\btaps?\b", r"\bsinks?\b", r"\bdrip(?:ping)?\b", r"\bleak(?:y|ing)?\b", r"\bpipes?\b", r"\bplumbing\b", r"\bshower\b", r"\btoilet\b", r"\bdrain\b")),
    ("thermostat_wall", (r"\bthermostats?\b", r"\bac\b", r"air\s+condition(?:er|ing)?", r"ceiling\s+fan", r"\bfan\b", r"\bheater\b", r"\bhvac\b", r"\bvents?\b")),
    ("trash_bin", (r"\btrash\b", r"\bgarbage\b", r"\bbins?\b", r"\braccoons?\b", r"\bsquirrels?\b", r"\brats?\b", r"\bmouse\b", r"\bmice\b", r"\bbugs?\b", r"\bants?\b", r"\bcompost\b")),
    ("driveway_car", (r"\bcars?\b", r"check\s+engine", r"\bhorn\b", r"\bheadlights?\b", r"\bdriveway\b", r"\bgarage\b", r"\bwindshield\b", r"\btires?\b")),
    ("doorbell", (r"\bdoorbells?\b", r"\bchimes?\b", r"\bintercoms?\b", r"ding\s+dong", r"ring\s+camera", r"\bknocker\b", r"\bvisitors?\b")),
)

NON_DOORBELL_OPENERS = tuple(k for k, _ in OPENER_KEYWORDS if k != "doorbell")


def detect_opening_prop(topic_data: dict[str, Any], seed_int: int) -> str:
    """Match topic text with whole-word regex to one of 12 distinct Beat-1 hero props."""
    haystack = " ".join(
        str(topic_data.get(k, "") or "")
        for k in ("topic", "starting_problem", "absurd_escalation")
    ).lower()
    for prop_name, patterns in OPENER_KEYWORDS:
        if any(re.search(pat, haystack) for pat in patterns):
            return prop_name
    return NON_DOORBELL_OPENERS[seed_int % len(NON_DOORBELL_OPENERS)]


def compute_visual_profile(topic_data: dict[str, Any]) -> dict[str, Any]:
    """Derive a deterministic, high-contrast per-video visual identity from Sr. No. + topic."""
    sr_no = str(topic_data.get("sr_no", "") or "").strip()
    topic = str(topic_data.get("topic", "Everyday Object") or "").strip()
    digest = hashlib.sha256(f"{sr_no}|{topic.lower()}".encode("utf-8")).digest()
    seed_int = int.from_bytes(digest[:4], "big")
    arc_names = tuple(ESCALATION_ARCS.keys())
    opening_prop = detect_opening_prop(topic_data, seed_int)

    # Guarantee sequential numbered episodes cycle cleanly across EVERY style, mood, arc, mirror & angle.
    if sr_no.isdigit():
        n = int(sr_no)
        style_idx = (n * 3) % len(VISUAL_STYLES)
        mood_idx = n % len(LIGHTING_MOODS)
        arc_name = arc_names[(n * 2) % len(arc_names)]
        camera_mirror = 1 if (n % 2 == 0) else -1
        camera_variant = n % 3
    else:
        style_idx = digest[4] % len(VISUAL_STYLES)
        mood_idx = digest[5] % len(LIGHTING_MOODS)
        arc_name = arc_names[digest[6] % len(arc_names)]
        camera_mirror = 1 if (digest[7] % 2 == 0) else -1
        camera_variant = digest[8] % 3

    return {
        "variation_seed": seed_int,
        "visual_style": VISUAL_STYLES[style_idx],
        "lighting_mood": LIGHTING_MOODS[mood_idx],
        "escalation_arc": arc_name,
        "opening_prop": opening_prop,
        "camera_mirror": camera_mirror,
        "camera_variant": camera_variant,
    }


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _load_learnings_prompt_block() -> str:
    """Load self-learned rules and mistakes from data/learnings.json safely."""
    learnings_path = os.path.join(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
        "data",
        "learnings.json",
    )
    if not os.path.isfile(learnings_path):
        return ""
    try:
        with open(learnings_path, "r", encoding="utf-8") as fh:
            data = json.load(fh)
    except Exception:
        return ""
    if not isinstance(data, dict):
        return ""

    rules = [str(r).strip() for r in (data.get("active_rules") or []) if str(r).strip()][:12]
    mistakes = [str(m).strip() for m in (data.get("recent_mistakes") or []) if str(m).strip()][:5]
    patterns = data.get("winning_patterns") or {}
    angles = [str(a).strip() for a in (patterns.get("topic_angles") or []) if str(a).strip()][:3]
    duration_range = str(patterns.get("duration_range") or "28-38s").strip()

    if not (rules or mistakes or angles):
        return ""

    lines = [
        "\nSELF-LEARNING PERFORMANCE MEMORY (from data/learnings.json — MANDATORY):",
        f"- Target duration range: {duration_range}.",
    ]
    if rules:
        lines.append("- Active rules to APPLY:")
        lines.extend(f"  * {r}" for r in rules)
    if mistakes:
        lines.append("- Past mistakes to STRICTLY AVOID:")
        lines.extend(f"  * {m}" for m in mistakes)
    if angles:
        lines.append("- Proven high-retention angles: " + "; ".join(angles))
    return "\n".join(lines) + "\n"


def _build_prompt(topic_data: dict[str, Any], profile: dict[str, Any]) -> str:
    return _build_base_prompt(topic_data, profile) + _load_learnings_prompt_block()


def _build_base_prompt(topic_data: dict[str, Any], profile: dict[str, Any]) -> str:
    topic = topic_data.get("topic", "A squeaky front door")
    problem = topic_data.get("starting_problem", "")
    escalation = topic_data.get("absurd_escalation", "")
    punchline = topic_data.get("ironic_punchline", "")
    arc_name = profile["escalation_arc"]
    arc = ESCALATION_ARCS[arc_name]
    opener_prop = profile["opening_prop"]
    mood = profile["lighting_mood"]
    allowed_arc_props = list(dict.fromkeys([opener_prop, *arc["pool"], "power_cables", "cctv_camera", "warning_beacon"]))

    return f"""You write viral deadpan 3D over-engineering comedy Shorts for "Normal Things 3D" (@NormalThings3D), inspired by hiddenhome.3d.
Style: Calm, bone-dry, second-person ("you") matter-of-fact narrator explaining a chain of logical DIY home fixes that spin completely out of control.

INPUT TOPIC:
- Topic / Everyday Object: {topic}
- Starting Problem: {problem or "(invent a tiny relatable everyday household annoyance about this object)"}
- Absurd 3D Escalation idea: {escalation or f"({arc['description']})"}
- Ironic Punchline idea: {punchline or "(cut back to the original tiny annoyance triggering anyway, ending with a deadpan 'Congratulations...' looping into Beat 1)"}

THIS EPISODE'S UNIQUE VISUAL DIRECTION (MUST FOLLOW — DO NOT COPY PREVIOUS DOORBELL/DOME VIDEOS):
- Opening Hero Prop (MUST be in Beat 1 "props"): "{opener_prop}"
- Escalation Arc: "{arc['label']}" — {arc['description']}
- Lighting Mood: "{mood}" (keep bright, clear visibility across the entire video)
- Prioritized Props for THIS episode: {json.dumps(allowed_arc_props)}

NARRATIVE FORMULA (CRITICAL - CAUSE & CONSEQUENCE CHAIN):
Every single beat MUST flow in a crisp "If you ... / But ... / So ... / Now ..." chain where EACH fix solves one tiny problem while accidentally causing an absurdly bigger consequence in the next beat!

HARD CONSTRAINTS:
1. Output strictly valid JSON (no markdown, no comments) matching this schema:
{{
  "youtube_title": "string (high-CTR curiosity gap, <= 58 chars, MUST include #Shorts)",
  "youtube_description": "string (1 witty hook line + 1 fun question for comments + hashtags including #Shorts)",
  "youtube_tags": ["array", "of", "8-14", "high-reach", "relevant", "tags"],
  "beats": [
    {{
      "beat_index": 1,
      "narration": "string (8-14 words, punchy deadpan second-person 'you', no emojis/stage directions; Beat 1 MUST start mid-chaos or with an immediate absurd high-stakes consequence!)",
      "camera_shot": "interior_hallway | interior_closeup | wire_pan_up | window_flythrough | porch_reveal | night_intruder_porch | street_checkpoint | traffic_jam_aerial | aerial_neighborhood | dome_climax | wide_orbit | low_angle_push | top_down_reveal | close_up_pan | dramatic_pullback",
      "lighting": "day | sunset | night",
      "sfx": "pop | ding_dong | ding | rain | zap | drill | shutter | alarm | heavy_thud",
      "vfx": "none | rain | sound_waves | wire_spark | laser_scan | smoke",
      "character_action": "idle | walk | react | intruder_run | look_up",
      "props": ["1 to 2 NEW prop names from the catalog introduced in this beat"]
    }}
  ]
}}
2. Beat count MUST be between 9 and 12 beats (prefer 9–11 crisp 2.5–3.5s beats with mandatory visual, camera zoom, SFX, and caption shifts every 2–3s).
3. Total narration word count across all beats MUST be between 92 and 118 words so the finished Short hits the viral 28–38 second fast deadpan retention & loop sweet spot (hook in the first 8 words; strictly BAN 'Did you know...', 'Kya aap jaante hain...', or slow intros).
4. Pacing & cinematography arc:
   - Beat 1 (0–2s MID-CHAOS HOOK): NEVER open with a mundane setup. Start IMMEDIATELY mid-chaos or with an absurd high-stakes consequence referencing "{topic}"! Use "low_angle_push" or "interior_closeup" and put "{opener_prop}" in "props".
   - Beats 2-4: Rapidly escalate directly from "{topic}" (do NOT invent a doorbell or upstairs chime unless the topic is literally about a doorbell). Vary shots with "close_up_pan", "porch_reveal", "wide_orbit", or "walk" beats.
   - Beats 5-8: Spill into the yard, driveway, rooftop, or street using props from THIS episode's Escalation Arc ("{arc['label']}").
   - Beats 9-N: Build to THIS episode's specific climax ({arc['description']}), then deliver a quiet ironic callback ending with "Congratulations..." phrased so the last words bridge smoothly back into Beat 1 when looped.
5. Keep weather BRIGHT & CLEAR across the entire video: use "day" for Beats 1 through N-2, and "day" or warm sunny "sunset" for the final beats (never gloomy dark "night" fog).
6. Props MUST be strictly chosen from ONLY this exact catalog (exact snake_case spellings, NEW props per beat without repeating earlier beats):
{json.dumps(list(SUPPORTED_PROPS))}
7. Every beat MUST have 1 or 2 props in "props" matching the narration!
"""


def _normalize_enum(value: Any, allowed: tuple[str, ...], default: str) -> str:
    if isinstance(value, str):
        cleaned = value.strip().lower().replace(" ", "_").replace("-", "_")
        if cleaned in allowed:
            return cleaned
    return default


def _format_title(raw_title: str, topic: str) -> str:
    title = " ".join(str(raw_title or "").split()).strip()
    if not title:
        title = f"Fixing {topic} Properly #Shorts"
    if "#shorts" not in title.lower():
        title = f"{title} #Shorts"
    if len(title) <= 70:
        return title
    base = re.sub(r"\s*#shorts\b", "", title, flags=re.IGNORECASE).strip(" -|:")
    suffix = " #Shorts"
    max_base = 70 - len(suffix)
    trimmed = base[:max_base].rsplit(" ", 1)[0].strip(" -|:,")
    if not trimmed:
        trimmed = base[:max_base].strip()
    return f"{trimmed}{suffix}"[:70]


def validate_and_normalize_script(
    payload: dict[str, Any],
    topic_data: dict[str, Any],
    profile: dict[str, Any] | None = None,
) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Gemini output JSON must be an object.")

    raw_beats = payload.get("beats")
    if not isinstance(raw_beats, list) or not (9 <= len(raw_beats) <= 14):
        count = len(raw_beats) if isinstance(raw_beats, list) else 0
        raise ValueError(f"Expected 9-14 beats, got {count}.")

    profile = profile or compute_visual_profile(topic_data)
    arc = ESCALATION_ARCS[profile["escalation_arc"]]
    arc_pool: tuple[str, ...] = tuple(arc["pool"])
    arc_shots: tuple[str, ...] = tuple(arc["shots"])
    opener_prop = str(profile["opening_prop"])

    topic = str(topic_data.get("topic", "Everyday Object")).strip()
    used_props: set[str] = set()
    normalized_beats: list[dict[str, Any]] = []
    lighting_order = {"day": 0, "sunset": 1, "night": 2}
    max_lighting_stage = 0
    total_words = 0

    for idx, beat in enumerate(raw_beats, start=1):
        if not isinstance(beat, dict):
            raise ValueError(f"Beat {idx} is not an object.")

        narration = " ".join(str(beat.get("narration", "")).split()).strip()
        if not narration or len(narration.split()) < 3:
            raise ValueError(f"Beat {idx} narration is empty or too short: {narration!r}")
        total_words += len(narration.split())

        shot_pos = min(len(arc_shots) - 1, int((idx - 1) * len(arc_shots) / max(1, len(raw_beats))))
        default_shot = arc_shots[-1] if idx == len(raw_beats) else arc_shots[shot_pos]
        camera_shot = _normalize_enum(beat.get("camera_shot"), ALLOWED_CAMERA_SHOTS, default_shot)

        raw_light = _normalize_enum(beat.get("lighting"), ALLOWED_LIGHTING, "day")
        if idx <= max(2, len(raw_beats) - 2):
            lighting = "day"
        else:
            lighting = "sunset" if raw_light in ("sunset", "night") else "day"
        if lighting_order[lighting] < max_lighting_stage:
            lighting = ALLOWED_LIGHTING[max_lighting_stage]
        else:
            max_lighting_stage = lighting_order[lighting]

        default_sfx = (
            "pop"
            if idx == 1
            else (
                "heavy_thud"
                if idx >= len(raw_beats) - 2
                else ("zap" if idx % 3 == 0 else ("alarm" if idx % 4 == 0 else "drill"))
            )
        )
        sfx = _normalize_enum(beat.get("sfx"), ALLOWED_SFX, default_sfx)
        default_vfx = (
            "rain"
            if sfx == "rain"
            else (
                "wire_spark"
                if sfx == "zap"
                else (
                    "sound_waves"
                    if sfx in ("ding_dong", "ding")
                    else ("laser_scan" if idx >= len(raw_beats) - 4 else "none")
                )
            )
        )
        vfx = _normalize_enum(beat.get("vfx"), ALLOWED_VFX, default_vfx)
        default_action = (
            "intruder_run"
            if camera_shot == "night_intruder_porch"
            else ("look_up" if idx >= len(raw_beats) - 3 else ("react" if idx > 2 else "walk" if idx == 2 else "idle"))
        )
        action = _normalize_enum(beat.get("character_action"), ALLOWED_ACTIONS, default_action)

        raw_props = beat.get("props")
        if isinstance(raw_props, str):
            raw_props = [raw_props]
        if not isinstance(raw_props, list):
            raw_props = []

        beat_props: list[str] = []
        if idx == 1 and opener_prop in SUPPORTED_PROPS:
            beat_props.append(opener_prop)
            used_props.add(opener_prop)

        for p in raw_props:
            norm_p = str(p).strip().lower().replace(" ", "_").replace("-", "_")
            if norm_p in SUPPORTED_PROPS and norm_p not in used_props and norm_p not in beat_props:
                # Never leak doorbell-specific props into unrelated topics.
                if opener_prop != "doorbell" and norm_p in ("doorbell", "drip_shield", "upstairs_chime"):
                    continue
                # Honor non-dome arcs by avoiding forcing concrete_dome when the arc excludes it.
                if "concrete_dome" not in arc_pool and norm_p in ("concrete_dome", "dome_hatch") and idx >= len(raw_beats) - 2:
                    continue
                beat_props.append(norm_p)
                used_props.add(norm_p)
            if len(beat_props) >= 2:
                break

        if not beat_props:
            start_pos = min(len(arc_pool) - 1, int((idx - 1) * len(arc_pool) / max(1, len(raw_beats))))
            candidates = list(arc_pool[start_pos:]) + list(arc_pool[:start_pos])
            picked = next((c for c in candidates if c not in used_props), None)
            if picked is None:
                fallback_all = [
                    p
                    for p in SUPPORTED_PROPS
                    if p not in used_props
                    and ("concrete_dome" in arc_pool or p not in ("concrete_dome", "dome_hatch"))
                    and (opener_prop == "doorbell" or p not in ("doorbell", "drip_shield", "upstairs_chime"))
                ]
                picked = fallback_all[0] if fallback_all else arc_pool[min(idx - 1, len(arc_pool) - 1)]
            beat_props.append(picked)
            used_props.add(picked)

        normalized_beats.append(
            {
                "beat_index": idx,
                "narration": narration,
                "camera_shot": camera_shot,
                "lighting": lighting,
                "sfx": sfx,
                "vfx": vfx,
                "character_action": action,
                "props": beat_props,
            }
        )

    if normalized_beats[-1]["lighting"] == "night":
        normalized_beats[-1]["lighting"] = "sunset"

    if total_words < 90 or total_words > 240:
        raise ValueError(
            f"Total narration word count ({total_words}) is out of target Shorts range (90-240 words)."
        )

    title = _format_title(str(payload.get("youtube_title", "")), topic)
    raw_description = str(payload.get("youtube_description", "")).strip()
    raw_tags = payload.get("youtube_tags", [])
    if not isinstance(raw_tags, list):
        raw_tags = []
    cleaned_base = [str(t).strip().lstrip("#") for t in raw_tags if str(t).strip()]

    use_live_trends = os.getenv("DISABLE_TREND_FETCH", "").strip().lower() != "true"
    trend_meta = trending_tags.select_trending_metadata(
        topic=topic,
        base_tags=cleaned_base,
        youtube_client=None,
        enable_network=use_live_trends,
    )
    description = trending_tags.format_trending_description(
        raw_description,
        topic=topic,
        hashtags=trend_meta["hashtags"],
    )
    tags = trend_meta["tags"]

    return {
        "topic": topic,
        "sr_no": topic_data.get("sr_no", ""),
        "youtube_title": title,
        "youtube_description": description,
        "youtube_tags": tags[:15],
        "youtube_hashtags": trend_meta["hashtags"],
        "trending_source": trend_meta["source"],
        "total_words": total_words,
        # Deterministic per-video 3D visual identity consumed by scripts/build_scene.py
        "variation_seed": profile["variation_seed"],
        "visual_style": profile["visual_style"],
        "lighting_mood": profile["lighting_mood"],
        "escalation_arc": profile["escalation_arc"],
        "opening_prop": opener_prop,
        "camera_mirror": profile["camera_mirror"],
        "camera_variant": profile["camera_variant"],
        "beats": normalized_beats,
    }


def _redact_secrets(text: str, api_key: str = "") -> str:
    cleaned = str(text)
    if api_key and len(api_key) >= 6:
        cleaned = cleaned.replace(api_key, "[REDACTED]")
    cleaned = re.sub(r"AIza[0-9A-Za-z_-]{20,}", "[REDACTED_API_KEY]", cleaned)
    cleaned = re.sub(r"([?&]key=)[^&\s]+", r"\1[REDACTED]", cleaned)
    return cleaned


def _should_fallback_immediately(exc: Exception) -> bool:
    if isinstance(exc, (TimeoutError, FutureTimeoutError)):
        return True
    code = getattr(exc, "code", None)
    if code in (400, 403, 404, 429, 503, 504):
        return True
    msg = str(exc).lower()
    markers = (
        "404",
        "not found",
        "not_found",
        "is not supported",
        "429",
        "503",
        "504",
        "quota",
        "resource_exhausted",
        "rate limit",
        "ratelimit",
        "permission_denied",
        "timed out",
        "timeout",
        "overloaded",
        "unavailable",
    )
    return any(marker in msg for marker in markers)


def _create_genai_client(api_key: str) -> Any:
    client_cls = genai.Client
    try:
        params = inspect.signature(client_cls.__init__).parameters
        if "http_options" in params:
            http_opts = types.HttpOptions(
                timeout=GEMINI_HTTP_TIMEOUT_MS,
                retry_options=types.HttpRetryOptions(attempts=1),
            )
            return client_cls(api_key=api_key, http_options=http_opts)
    except Exception:
        pass
    return client_cls(api_key=api_key)


def _call_model_with_deadline(
    client: Any,
    model_name: str,
    prompt: str,
    deadline_sec: float = GEMINI_ATTEMPT_DEADLINE_SEC,
) -> Any:
    def _invoke() -> Any:
        return client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.85,
            ),
        )

    pool = ThreadPoolExecutor(max_workers=1)
    fut = pool.submit(_invoke)
    try:
        return fut.result(timeout=deadline_sec)
    except FutureTimeoutError:
        fut.cancel()
        raise TimeoutError(
            f"Gemini model '{model_name}' exceeded {deadline_sec:.0f}s request deadline"
        ) from None
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


def _resolve_model_chain() -> list[str]:
    env_raw = os.getenv("GEMINI_MODELS", "").strip()
    if env_raw:
        custom = [m.strip().removeprefix("models/") for m in env_raw.split(",") if m.strip()]
        return list(dict.fromkeys([*custom, *MODEL_FALLBACK_CHAIN]))
    return list(MODEL_FALLBACK_CHAIN)


def _discover_extra_models(client: Any, existing: set[str]) -> list[str]:
    """Query Gemini API models.list() once to pick up any extra active text models on this key."""
    extras: list[str] = []
    try:
        for model in client.models.list():
            name = str(getattr(model, "name", "") or "").removeprefix("models/").strip()
            if not name or name in existing:
                continue
            low = name.lower()
            if not (low.startswith("gemini-") or low.startswith("gemma-")):
                continue
            if any(tok in low for tok in EXCLUDED_DISCOVER_TOKENS):
                continue
            actions = [str(a).lower() for a in (getattr(model, "supported_actions", None) or [])]
            if actions and not any("generatecontent" in a for a in actions):
                continue
            extras.append(name)
            existing.add(name)
    except Exception as exc:
        print(f"[script] Dynamic model discovery skipped safely: {_redact_secrets(str(exc))}", flush=True)
    # Prefer flash / lite variants first so JSON generation stays fast under load.
    extras.sort(key=lambda m: (0 if "flash-lite" in m else (1 if "flash" in m else (2 if "gemini-" in m else 3)), m))
    return extras[:12]


def generate_script(
    topic_data: dict[str, Any],
    output_path: str = os.path.join("data", "script.json"),
) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is required.")

    profile = compute_visual_profile(topic_data)
    print(
        f"[script] Visual profile: style={profile['visual_style']}, mood={profile['lighting_mood']}, "
        f"arc={profile['escalation_arc']}, opener={profile['opening_prop']}, "
        f"cam_mirror={profile['camera_mirror']}, cam_variant={profile['camera_variant']}",
        flush=True,
    )

    client = _create_genai_client(api_key)
    prompt = _build_prompt(topic_data, profile)
    model_chain = _resolve_model_chain()
    last_error: Exception | None = None
    dead_models: set[str] = set()
    discovered_extra = False
    t_overall = time.monotonic()

    for pass_num in range(1, MAX_MODEL_PASSES + 1):
        if time.monotonic() - t_overall >= MAX_TOTAL_SCRIPT_SEC:
            break
        active_chain = [m for m in model_chain if m not in dead_models]
        if not active_chain:
            break
        saw_transient = False
        if pass_num > 1:
            if not discovered_extra:
                discovered_extra = True
                extras = _discover_extra_models(client, set(model_chain) | dead_models)
                if extras:
                    print(f"[script] Discovered {len(extras)} extra active Gemini/Gemma model(s): {extras}", flush=True)
                    model_chain.extend(extras)
                    active_chain = [m for m in model_chain if m not in dead_models]
            wait_sec = TRANSIENT_PASS_BACKOFF_SEC * (pass_num - 1)
            print(
                f"[script] Transient Gemini overload on pass {pass_num - 1}; waiting {wait_sec:.0f}s before retry pass {pass_num}/{MAX_MODEL_PASSES}...",
                flush=True,
            )
            time.sleep(wait_sec)

        for idx, model_name in enumerate(active_chain):
            if time.monotonic() - t_overall >= MAX_TOTAL_SCRIPT_SEC:
                print(f"[script] Reached {MAX_TOTAL_SCRIPT_SEC:.0f}s overall script deadline; stopping retries.", flush=True)
                break
            next_model = active_chain[idx + 1] if idx + 1 < len(active_chain) else None
            for attempt in range(1, MAX_RETRIES_PER_MODEL + 1):
                t_req = time.monotonic()
                try:
                    print(
                        f"[script] Calling {model_name} (pass {pass_num}/{MAX_MODEL_PASSES}, attempt {attempt}/{MAX_RETRIES_PER_MODEL})...",
                        flush=True,
                    )
                    resp = _call_model_with_deadline(
                        client,
                        model_name,
                        prompt,
                        deadline_sec=GEMINI_ATTEMPT_DEADLINE_SEC,
                    )
                    raw = _strip_json_fences(resp.text or "")
                    parsed = json.loads(raw)
                    validated = validate_and_normalize_script(parsed, topic_data, profile=profile)
                    validated["model_used"] = model_name

                    os.makedirs(os.path.dirname(output_path) or ".", exist_ok=True)
                    with open(output_path, "w", encoding="utf-8") as f:
                        json.dump(validated, f, indent=2)

                    elapsed = time.monotonic() - t_req
                    print(
                        f"[script] Generated {len(validated['beats'])} beats "
                        f"({validated['total_words']} words) using {model_name} in {elapsed:.1f}s. "
                        f"Title: {validated['youtube_title']}",
                        flush=True,
                    )
                    return validated
                except Exception as exc:
                    elapsed = time.monotonic() - t_req
                    safe_exc_msg = _redact_secrets(str(exc), api_key)
                    last_error = RuntimeError(safe_exc_msg)
                    code = getattr(exc, "code", None)
                    low_msg = safe_exc_msg.lower()
                    if code == 404 or "not found" in low_msg or "not_found" in low_msg or "is not supported" in low_msg:
                        dead_models.add(model_name)
                    if code in (429, 503, 504) or any(m in low_msg for m in ("503", "504", "429", "overloaded", "unavailable", "quota", "timeout", "timed out")):
                        saw_transient = True
                    if _should_fallback_immediately(exc):
                        target_msg = f"falling back to '{next_model}'" if next_model else "no fallback models remaining in this pass"
                        print(
                            f"[script] Model '{model_name}' unavailable/quota/timeout error "
                            f"after {elapsed:.1f}s (code={code}): {safe_exc_msg} -> {target_msg}",
                            flush=True,
                        )
                        break
                    print(
                        f"[script] {model_name} attempt {attempt}/{MAX_RETRIES_PER_MODEL} failed "
                        f"in {elapsed:.1f}s: {safe_exc_msg}",
                        flush=True,
                    )
                    if attempt < MAX_RETRIES_PER_MODEL:
                        time.sleep(1.5 * attempt)
                    elif next_model:
                        print(
                            f"[script] Exhausted retries for '{model_name}'; falling back to '{next_model}'.",
                            flush=True,
                        )
        if not saw_transient:
            break

    raise RuntimeError(f"All Gemini models failed to produce a valid script: {last_error}")


def main() -> None:
    topic_path = os.path.join("data", "topic.json")
    if not os.path.isfile(topic_path):
        raise FileNotFoundError(
            f"Missing {topic_path}. Run scripts/sheets_client.py first."
        )
    with open(topic_path, "r", encoding="utf-8") as f:
        topic_data = json.load(f)
    generate_script(topic_data)


if __name__ == "__main__":
    main()
