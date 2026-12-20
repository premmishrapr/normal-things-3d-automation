"""Gemini 3D comedy script & choreography generator for Normal Things 3D.

Reads the selected Google Sheet topic (or data/topic.json), invokes Gemini
with fallback (gemini-4-hydrogen -> gemini-3.8-flash -> gemini-3.6-flash ->
gemini-3.5-flash-lite) and retries, validates and normalizes all 3D props,
camera shots, lighting phases, SFX, and character actions, and writes
data/script.json.
"""
from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, TimeoutError as FutureTimeoutError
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
    "gemini-3.8-flash",
    "gemini-3.6-flash",
    "gemini-3.5-flash-lite",
]
MAX_RETRIES_PER_MODEL = 2
GEMINI_HTTP_TIMEOUT_MS = 45_000
GEMINI_ATTEMPT_DEADLINE_SEC = 55.0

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
    "doorbell",
    "package_box",
    "thermostat_wall",
    "trash_bin",
    "driveway_car",
    "drip_shield",
    "upstairs_chime",
    "leaky_tap_pipes",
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

# Ordered escalation fallback if Gemini emits an empty or duplicate-only prop beat.
ESCALATION_PROP_ORDER = (
    "doorbell",
    "drip_shield",
    "upstairs_chime",
    "leaky_tap_pipes",
    "power_cables",
    "cctv_camera",
    "steel_bollards",
    "laser_fence",
    "security_booth",
    "traffic_backup",
    "floodlight_tower",
    "industrial_hvac",
    "hydraulic_crane",
    "guard_tower",
    "radar_dome",
    "satellite_dish",
    "drone_turret",
    "cooling_tower",
    "blast_doors",
    "concrete_dome",
    "dome_hatch",
    "warning_beacon",
)


def _strip_json_fences(raw_text: str) -> str:
    text = raw_text.strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text)
        text = re.sub(r"\s*```$", "", text)
    return text.strip()


def _build_prompt(topic_data: dict[str, Any]) -> str:
    topic = topic_data.get("topic", "A squeaky front door")
    problem = topic_data.get("starting_problem", "")
    escalation = topic_data.get("absurd_escalation", "")
    punchline = topic_data.get("ironic_punchline", "")

    return f"""You write viral deadpan 3D over-engineering comedy Shorts for "Normal Things 3D" (@NormalThings3D), inspired by hiddenhome.3d.
Style: Calm, bone-dry, second-person ("you") matter-of-fact narrator explaining a chain of logical DIY home fixes that spin completely out of control into industrial/military containment.

INPUT TOPIC:
- Topic / Everyday Object: {topic}
- Starting Problem: {problem or "(invent a tiny relatable everyday household annoyance about this object)"}
- Absurd 3D Escalation idea: {escalation or "(escalate step by step: weather/room inconvenience -> wiring -> upstairs fix -> prankster/intruder -> street checkpoint -> traffic backup -> radar/lasers -> concrete dome)"}
- Ironic Punchline idea: {punchline or "(cut right back inside to the original tiny annoyance triggering anyway, ending with a deadpan 'Congratulations...')"}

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
      "camera_shot": "interior_hallway | interior_closeup | wire_pan_up | window_flythrough | porch_reveal | night_intruder_porch | street_checkpoint | traffic_jam_aerial | aerial_neighborhood | dome_climax",
      "lighting": "day | sunset | night",
      "sfx": "pop | ding_dong | ding | rain | zap | drill | shutter | alarm | heavy_thud",
      "vfx": "none | rain | sound_waves | wire_spark | laser_scan | smoke",
      "character_action": "idle | walk | react | intruder_run | look_up",
      "props": ["1 to 2 NEW prop names from the catalog introduced in this beat"]
    }}
  ]
}}
2. Beat count MUST be between 10 and 12 beats (prefer 10–11 tight beats).
3. Total narration word count across all beats MUST be between 105 and 145 words so the finished Short hits the viral 38–48 second retention & replay sweet spot.
4. Pacing & cinematography arc (SUNNY, CLEAR DAYLIGHT + HOOK + SEAMLESS LOOP):
   - Beat 1 (0–2s MID-CHAOS HOOK): NEVER open with a mundane setup like "I tried to fix one squeaky floorboard." Start IMMEDIATELY mid-chaos or with an absurd high-stakes consequence (e.g., "Fixing one squeaky floorboard accidentally collapsed your entire house—" or "Never pull up a loose floorboard at 2 AM unless you want a concrete bunker."). Use a dramatic camera angle ("low_angle_push" or "interior_closeup", "day", "pop" or "zap").
   - Beats 2-3 (Wire & upstairs escalation): Splash/short triggers wiring up the facade toward the open upstairs window ("wire_pan_up" -> "window_flythrough", "upstairs_chime", "sound_waves" vfx).
   - Beats 4-6 (Cheeky intruder / sunny suburban perimeter escalation): A mischievous kid or neighbor dashes up onto the bright sunny porch ("day" lighting, "night_intruder_porch" or "porch_reveal", "intruder_run" action, "ding_dong" sfx), prompting cameras, steel bollards & laser/perimeter defense ("cctv_camera", "steel_bollards", "laser_fence").
   - Beats 7-9 (Neighborhood chaos & aerial overkill): Road security booth & backed-up cars down the whole sunny avenue ("street_checkpoint" -> "traffic_jam_aerial", "security_booth", "traffic_backup"), roof radar truss with sweeping green beam, stadium floodlight towers, cooling tower & turbines ("aerial_neighborhood", "radar_dome", "floodlight_tower", "laser_scan" vfx).
   - Beats 10-11+ (Concrete dome + Ironic Seamless Loop): Clamp the giant concrete containment dome ("concrete_dome", "blast_doors", "dome_hatch", "heavy_thud"), then deliver a quiet ironic callback ending with "Congratulations..." phrased so the last words bridge smoothly right back into Beat 1 when looped ("dome_climax", "day" or warm sunny "sunset", "ding_dong" or "ding").
5. Keep weather BRIGHT & SUNNY across the entire video: use "day" for Beats 1 through N-2, and ONLY "day" or warm golden sunny "sunset" for the final beats (never dark gloomy "night" fog).
6. Props MUST be strictly chosen from ONLY this exact catalog (use exact snake_case spellings, introduce NEW props per beat without repeating earlier beats):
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
    # Preserve #Shorts while truncating cleanly under 70 characters.
    base = re.sub(r"\s*#shorts\b", "", title, flags=re.IGNORECASE).strip(" -|:")
    suffix = " #Shorts"
    max_base = 70 - len(suffix)
    trimmed = base[:max_base].rsplit(" ", 1)[0].strip(" -|:,")
    if not trimmed:
        trimmed = base[:max_base].strip()
    return f"{trimmed}{suffix}"[:70]


def validate_and_normalize_script(payload: dict[str, Any], topic_data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(payload, dict):
        raise ValueError("Gemini output JSON must be an object.")

    raw_beats = payload.get("beats")
    if not isinstance(raw_beats, list) or not (10 <= len(raw_beats) <= 14):
        count = len(raw_beats) if isinstance(raw_beats, list) else 0
        raise ValueError(f"Expected 10-14 beats, got {count}.")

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

        if idx == len(raw_beats):
            default_shot = "dome_climax"
        elif idx == 1:
            default_shot = "low_angle_push"
        elif idx == 2:
            default_shot = "wire_pan_up"
        elif idx == 3:
            default_shot = "window_flythrough"
        elif idx <= 5:
            default_shot = "night_intruder_porch" if idx == 4 else "porch_reveal"
        elif idx <= 8:
            default_shot = "street_checkpoint" if idx <= 7 else "traffic_jam_aerial"
        else:
            default_shot = "aerial_neighborhood"
        camera_shot = _normalize_enum(beat.get("camera_shot"), ALLOWED_CAMERA_SHOTS, default_shot)

        # Keep bright clear sunny skies throughout the video (optional warm golden-hour sunset only at climax).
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
            "ding_dong"
            if (idx in (1, 3, 4) or idx == len(raw_beats))
            else ("heavy_thud" if idx >= len(raw_beats) - 2 else ("rain" if idx == 2 else "drill"))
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
            else ("look_up" if idx >= len(raw_beats) - 3 else ("react" if idx > 2 else "idle"))
        )
        action = _normalize_enum(beat.get("character_action"), ALLOWED_ACTIONS, default_action)

        raw_props = beat.get("props")
        if isinstance(raw_props, str):
            raw_props = [raw_props]
        if not isinstance(raw_props, list):
            raw_props = []

        beat_props: list[str] = []
        for p in raw_props:
            norm_p = str(p).strip().lower().replace(" ", "_").replace("-", "_")
            if norm_p in SUPPORTED_PROPS and norm_p not in used_props and norm_p not in beat_props:
                beat_props.append(norm_p)
                used_props.add(norm_p)
            if len(beat_props) >= 2:
                break

        if not beat_props:
            # Pick next unused prop aligned to current beat index in escalation order.
            start_pos = min(len(ESCALATION_PROP_ORDER) - 1, int((idx - 1) * len(ESCALATION_PROP_ORDER) / len(raw_beats)))
            candidates = list(ESCALATION_PROP_ORDER[start_pos:]) + list(ESCALATION_PROP_ORDER[:start_pos])
            picked = next((c for c in candidates if c not in used_props), None)
            if picked is None:
                picked = ESCALATION_PROP_ORDER[min(idx - 1, len(ESCALATION_PROP_ORDER) - 1)]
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

    # Keep the ending sunny or warm golden-hour sunny rather than dark murky night.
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

    # Enrich with high-velocity trending Shorts keywords & hashtags (with safe offline fallback)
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
        "beats": normalized_beats,
    }


def _redact_secrets(text: str, api_key: str = "") -> str:
    """Redact API keys or query credentials from error output on public runners."""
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
    """Create Gemini client with explicit 45s HTTP timeout & single-attempt SDK mode."""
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
    """Execute generate_content bounded by a hard wall-clock deadline so prepare never hangs."""
    def _invoke() -> Any:
        return client.models.generate_content(
            model=model_name,
            contents=prompt,
            config=types.GenerateContentConfig(
                response_mime_type="application/json",
                temperature=0.8,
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


def generate_script(
    topic_data: dict[str, Any],
    output_path: str = os.path.join("data", "script.json"),
) -> dict[str, Any]:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("GEMINI_API_KEY environment variable is required.")

    client = _create_genai_client(api_key)
    prompt = _build_prompt(topic_data)
    last_error: Exception | None = None

    for idx, model_name in enumerate(MODEL_FALLBACK_CHAIN):
        next_model = MODEL_FALLBACK_CHAIN[idx + 1] if idx + 1 < len(MODEL_FALLBACK_CHAIN) else None
        for attempt in range(1, MAX_RETRIES_PER_MODEL + 1):
            t_req = time.monotonic()
            try:
                print(
                    f"[script] Calling {model_name} (attempt {attempt}/{MAX_RETRIES_PER_MODEL})...",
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
                validated = validate_and_normalize_script(parsed, topic_data)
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
                if _should_fallback_immediately(exc):
                    target_msg = f"falling back to '{next_model}'" if next_model else "no fallback models remaining"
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
