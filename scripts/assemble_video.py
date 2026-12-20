"""Procedural WAV SFX synthesizer, FFmpeg audio mixer, and viral ASS caption burner.

Reads:
  - output/raw_3d.mp4
  - audio/vo.mp3
  - data/script.json
  - data/vo_timing.json

Synthesizes clean procedural SFX (pop, ding, drill, alarm, heavy_thud) using
Python's wave/math/struct modules (zero external downloads), mixes VO + beat-synced
SFX, generates centered 1-2 word bold white captions with thick black outline,
and encodes output/short.mp4 (H.264 yuv420p, AAC, +faststart).
"""
from __future__ import annotations

import json
import math
import os
import random
import struct
import subprocess
import wave
from typing import Any

SFX_SAMPLE_RATE = 44100

POWER_CAPTION_WORDS: frozenset[str] = frozenset(
    {
        "MISTAKE",
        "WRONG",
        "NEVER",
        "CONCRETE",
        "DOME",
        "RADAR",
        "LASER",
        "LASERS",
        "CHECKPOINT",
        "SECURITY",
        "TOWER",
        "TRAFFIC",
        "FLOODLIGHT",
        "FLOODLIGHTS",
        "ALARM",
        "SIRENS",
        "CONGRATULATIONS",
        "LOCKDOWN",
        "DRONE",
        "DRONES",
        "COOLING",
        "BUNKER",
        "BLAST",
        "STOPPED",
        "EXPLODED",
        "SHORTS",
        "BOLLARDS",
        "TURBINE",
        "TURBINES",
        "FIXED",
        "UPGRADE",
    }
)


def _write_wav(path: str, samples: list[float], sr: int = SFX_SAMPLE_RATE) -> None:
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    peak = max((abs(s) for s in samples), default=1.0)
    scale = 0.90 / max(1e-6, peak)
    pcm = bytearray()
    for s in samples:
        val = max(-1.0, min(1.0, s * scale))
        pcm.extend(struct.pack("<h", int(val * 32767.0)))
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(bytes(pcm))


def _synth_pop(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.14
    n = int(sr * dur)
    phase = 0.0
    out = []
    for i in range(n):
        t = i / sr
        u = i / n
        freq = 280.0 + 920.0 * (u ** 0.7)
        phase += math.tau * freq / sr
        env = min(1.0, t / 0.008) * math.exp(-18.0 * u)
        out.append(math.sin(phase) * env)
    return out


def _synth_ding(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.48
    n = int(sr * dur)
    out = []
    for i in range(n):
        t = i / sr
        env = min(1.0, t / 0.005) * math.exp(-7.5 * t)
        val = (
            0.65 * math.sin(math.tau * 1046.5 * t)
            + 0.25 * math.sin(math.tau * 1568.0 * t)
            + 0.12 * math.sin(math.tau * 2093.0 * t)
        )
        out.append(val * env)
    return out


def _synth_drill(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.52
    n = int(sr * dur)
    rng = random.Random(42)
    out = []
    phase = 0.0
    for i in range(n):
        t = i / sr
        u = i / n
        attack = min(1.0, t / 0.03)
        release = min(1.0, (dur - t) / 0.06)
        mod = 1.0 + 0.15 * math.sin(math.tau * 28.0 * t)
        freq = (165.0 + 65.0 * u) * mod
        phase += math.tau * freq / sr
        # Harmonic buzz + subtle mechanical grit
        buzz = 0.55 * math.sin(phase) + 0.28 * math.sin(2.0 * phase) + 0.15 * math.sin(3.0 * phase)
        grit = 0.16 * rng.uniform(-1.0, 1.0) * (0.5 + 0.5 * math.sin(math.tau * 34.0 * t))
        out.append((buzz + grit) * attack * release)
    return out


def _synth_alarm(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.62
    n = int(sr * dur)
    out = []
    for i in range(n):
        t = i / sr
        pulse = 1.0 if (t < 0.24 or 0.32 <= t < 0.58) else 0.0
        freq = 880.0 if int(t / 0.08) % 2 == 0 else 660.0
        tone = 0.70 * math.sin(math.tau * freq * t) + 0.25 * math.sin(math.tau * 2.0 * freq * t)
        env = pulse * min(1.0, (t % 0.32) / 0.015) * (0.85 if t < 0.55 else max(0.0, (dur - t) / 0.07))
        out.append(tone * env)
    return out


def _synth_heavy_thud(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.48
    n = int(sr * dur)
    rng = random.Random(99)
    phase = 0.0
    out = []
    for i in range(n):
        t = i / sr
        freq = 36.0 + 115.0 * math.exp(-16.0 * t)
        phase += math.tau * freq / sr
        sub = math.sin(phase) * math.exp(-6.5 * t)
        transient = 0.45 * rng.uniform(-1.0, 1.0) * math.exp(-42.0 * t)
        env = min(1.0, t / 0.004)
        out.append((sub + transient) * env)
    return out


def _synth_ding_dong(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.72
    n = int(sr * dur)
    out = []
    for i in range(n):
        t = i / sr
        v1 = (
            0.70 * math.sin(math.tau * 783.99 * t) + 0.22 * math.sin(math.tau * 1567.98 * t)
        ) * (min(1.0, t / 0.006) * math.exp(-7.0 * t))
        dt = t - 0.25
        v2 = (
            (
                0.72 * math.sin(math.tau * 659.25 * dt) + 0.20 * math.sin(math.tau * 1318.51 * dt)
            )
            * (min(1.0, dt / 0.006) * math.exp(-5.5 * dt))
            if dt >= 0.0
            else 0.0
        )
        out.append(v1 + v2)
    return out


def _synth_rain(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 1.15
    n = int(sr * dur)
    rng = random.Random(101)
    out = []
    lp = 0.0
    for i in range(n):
        t = i / sr
        attack = min(1.0, t / 0.12)
        release = min(1.0, (dur - t) / 0.18)
        w = rng.uniform(-1.0, 1.0)
        lp = 0.86 * lp + 0.14 * w
        drizzle = (w - lp * 0.75) * 0.55
        sparkle = 0.45 * math.sin(math.tau * 2400.0 * t) * math.exp(-45.0 * (t % 0.17)) if (i % 7350) < 350 else 0.0
        out.append((drizzle + sparkle) * attack * release)
    return out


def _synth_zap(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.34
    n = int(sr * dur)
    rng = random.Random(77)
    out = []
    for i in range(n):
        t = i / sr
        env = min(1.0, t / 0.005) * math.exp(-11.0 * t)
        buzz = 0.48 * math.sin(math.tau * 120.0 * t) + 0.30 * math.sin(math.tau * 360.0 * t)
        arc = 0.65 * rng.uniform(-1.0, 1.0) * (1.0 if int(t * 48) % 2 == 0 else 0.35)
        out.append((buzz + arc) * env)
    return out


def _synth_shutter(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    dur = 0.18
    n = int(sr * dur)
    rng = random.Random(55)
    out = []
    for i in range(n):
        t = i / sr
        c1 = math.exp(-110.0 * t) * (0.65 * rng.uniform(-1.0, 1.0) + 0.35 * math.sin(math.tau * 1850.0 * t))
        dt = t - 0.065
        c2 = math.exp(-120.0 * dt) * (0.60 * rng.uniform(-1.0, 1.0) + 0.35 * math.sin(math.tau * 1500.0 * dt)) if dt >= 0 else 0.0
        out.append(c1 + c2)
    return out


def synthesize_comedy_bgm(
    out_wav_path: str,
    beats: list[dict[str, Any]],
    script_beats: list[dict[str, Any]] | None = None,
    total_duration: float = 45.0,
    sr: int = SFX_SAMPLE_RATE,
) -> str:
    """Synthesize a 100% copyright-free 2-stage comedy marimba/tension BGM bed ducked under VO.

    - Stage 1 (<48%): Bouncy cheeky comedy pizzicato/marimba groove + soft bass @ 126 BPM.
    - Stage 2 (>=48%): Driving escalation bass pulse + percussive tick + subtle harmonic shimmer.
    - Risers: 0.35s breath-whoosh sweep right before heavy_thud / alarm beats.
    - Auto-ducking: Smoothly lowers gain to ~0.15 during speech and rises to ~0.34 in gaps.
    """
    dur = max(1.5, float(total_duration) + 0.35)
    n = int(sr * dur)
    speech_windows = [
        (float(b.get("start", 0.0)), float(b.get("end", 0.0)))
        for b in beats
        if float(b.get("end", 0.0)) > float(b.get("start", 0.0))
    ]
    riser_targets: list[float] = []
    if script_beats:
        for i, sb in enumerate(script_beats):
            if sb.get("sfx") in ("heavy_thud", "alarm") and i < len(beats):
                t_st = float(beats[i].get("start", 0.0))
                if t_st >= 0.45:
                    riser_targets.append(t_st + 0.05)

    split_t = dur * 0.48
    step_sec = 60.0 / 126.0 / 2.0  # 8th-note grid (~0.238s)
    # Cheeky C-major -> Am -> F -> G pizzicato motif (Hz)
    motif_s1 = (523.25, 659.25, 783.99, 659.25, 587.33, 698.46, 880.00, 783.99, 523.25, 659.25, 587.33, 493.88)
    bass_s1 = (130.81, 130.81, 110.00, 110.00, 174.61, 174.61, 196.00, 196.00)
    # Driving escalation chromatic tension pattern
    motif_s2 = (523.25, 622.25, 659.25, 783.99, 587.33, 698.46, 783.99, 987.77)
    bass_s2 = (130.81, 130.81, 146.83, 155.56, 174.61, 174.61, 196.00, 207.65)

    rng = random.Random(2026)
    samples = [0.0] * n
    w_idx = 0
    num_w = len(speech_windows)
    env_gain = 0.24
    duck_alpha = 1.0 - math.exp(-1.0 / (0.045 * sr))  # 45ms smooth ducking ramp

    for i in range(n):
        t = i / sr
        step_idx = int(t / step_sec)
        dt = t - step_idx * step_sec

        # Advance active speech window pointer monotonically
        while w_idx < num_w and t > speech_windows[w_idx][1] + 0.03:
            w_idx += 1
        in_speech = w_idx < num_w and (speech_windows[w_idx][0] - 0.02) <= t <= (speech_windows[w_idx][1] + 0.02)
        target_gain = 0.145 if in_speech else 0.34
        env_gain += (target_gain - env_gain) * duck_alpha

        # Master intro/outro fade
        master_env = min(1.0, t / 0.12) * min(1.0, max(0.0, (dur - t) / 0.22))

        if t < split_t:
            f_mel = motif_s1[step_idx % len(motif_s1)]
            f_bass = bass_s1[(step_idx // 2) % len(bass_s1)]
            pluck = (
                0.55 * math.sin(math.tau * f_mel * dt) + 0.20 * math.sin(math.tau * (f_mel * 2.0) * dt)
            ) * math.exp(-16.0 * dt)
            bass = (0.65 * math.sin(math.tau * f_bass * dt)) * math.exp(-7.5 * (t % (step_sec * 2.0)))
            tick = 0.12 * rng.uniform(-1.0, 1.0) * math.exp(-85.0 * dt) if step_idx % 2 == 1 else 0.0
            raw = 0.48 * pluck + 0.42 * bass + tick
        else:
            f_mel = motif_s2[step_idx % len(motif_s2)]
            f_bass = bass_s2[(step_idx // 2) % len(bass_s2)]
            pluck = (
                0.52 * math.sin(math.tau * f_mel * dt) + 0.24 * math.sin(math.tau * (f_mel * 1.5) * dt)
            ) * math.exp(-20.0 * dt)
            # Driving 8th-note bass pulse
            bass = (0.72 * math.sin(math.tau * f_bass * dt) + 0.22 * math.sin(math.tau * f_bass * 2.0 * dt)) * math.exp(-11.0 * dt)
            tick = 0.20 * rng.uniform(-1.0, 1.0) * math.exp(-110.0 * dt)
            raw = 0.44 * pluck + 0.50 * bass + tick

        # Subtle pre-impact riser before heavy_thud / alarm beats
        riser = 0.0
        for rt in riser_targets:
            rem = rt - t
            if 0.0 <= rem <= 0.36:
                u = 1.0 - (rem / 0.36)
                riser_f = 220.0 + 760.0 * (u ** 1.7)
                riser += (0.28 * math.sin(math.tau * riser_f * t) + 0.25 * rng.uniform(-1.0, 1.0)) * (u ** 1.5)

        samples[i] = (raw * env_gain + riser * 0.45) * master_env

    _write_wav(out_wav_path, samples, sr=sr)
    return out_wav_path


def _synth_hook_hit(sr: int = SFX_SAMPLE_RATE) -> list[float]:
    """Crisp 0.24s whoosh + pop impact hit for Frame 1 (0.00s)."""
    dur = 0.24
    n = int(sr * dur)
    rng = random.Random(101)
    phase = 0.0
    out = []
    for i in range(n):
        t = i / sr
        u = i / n
        freq = 220.0 + 980.0 * (u ** 0.55)
        phase += math.tau * freq / sr
        pop_tone = math.sin(phase) * math.exp(-14.0 * u)
        whoosh = 0.42 * rng.uniform(-1.0, 1.0) * math.sin(math.pi * min(1.0, u * 1.4)) * math.exp(-8.0 * u)
        env = min(1.0, t / 0.004)
        out.append((pop_tone + whoosh) * env)
    return out


def synthesize_all_sfx(sfx_dir: str) -> dict[str, str]:
    builders = {
        "pop": _synth_pop,
        "hook_hit": _synth_hook_hit,
        "ding_dong": _synth_ding_dong,
        "ding": _synth_ding,
        "rain": _synth_rain,
        "zap": _synth_zap,
        "drill": _synth_drill,
        "shutter": _synth_shutter,
        "alarm": _synth_alarm,
        "heavy_thud": _synth_heavy_thud,
    }
    paths: dict[str, str] = {}
    for name, fn in builders.items():
        wav_path = os.path.join(sfx_dir, f"{name}.wav")
        _write_wav(wav_path, fn())
        paths[name] = wav_path
    return paths


def _ass_timestamp(sec: float) -> str:
    sec = max(0.0, sec)
    h = int(sec // 3600)
    m = int((sec % 3600) // 60)
    s = sec % 60.0
    return f"{h}:{m:02d}:{s:05.2f}"


def _is_power_caption_word(word: str) -> bool:
    stripped = "".join(ch for ch in word if ch.isalnum() or ch in ("$", "%", "!")).upper()
    core = stripped.rstrip("!")
    if not core:
        return False
    if any(ch.isdigit() for ch in core) or "$" in word or "!" in word:
        return True
    return core in POWER_CAPTION_WORDS


def _compute_beat_escalation_cost(beat_idx: int, total_beats: int, props: list[str] | None = None) -> tuple[str, str]:
    """Return formatted dollar figure & ASS BGR color for the escalation cost HUD."""
    tier_ladder = (
        12,
        180,
        950,
        4_500,
        28_000,
        145_000,
        680_000,
        1_950_000,
        4_850_000,
        9_200_000,
        14_500_000,
        24_000_000,
    )
    if total_beats <= 1:
        val = 15
    else:
        frac = beat_idx / max(1, total_beats - 1)
        pos = int(round(frac * (len(tier_ladder) - 3)))
        val = tier_ladder[min(pos, len(tier_ladder) - 1)]
        if beat_idx >= total_beats - 1 or (props and "concrete_dome" in props):
            val = max(val, 4_850_000)

    if val < 500:
        color = "&H0066FF88&"  # Fresh green
    elif val < 15_000:
        color = "&H00FFFFFF&"  # Crisp white
    elif val < 250_000:
        color = "&H0000E6FF&"  # Punchy yellow
    elif val < 2_000_000:
        color = "&H00008CFF&"  # Vibrant orange
    else:
        color = "&H002626FF&"  # Red alert
    return f"${val:,}", color


def generate_ass_captions(
    timing_data: dict[str, Any] | list[dict[str, Any]],
    out_ass_path: str,
    width: int = 1080,
    height: int = 1920,
    script_data: dict[str, Any] | None = None,
) -> int:
    """Create bold centered captions + top-center Escalation Cost HUD in ASS (zero watermark)."""
    beats = timing_data["beats"] if isinstance(timing_data, dict) else timing_data
    s_beats = (script_data or {}).get("beats", [])
    font_name = os.getenv("CAPTION_FONT", "DejaVu Sans")
    font_size = 102
    outline_px = 11
    shadow_px = 3
    margin_v = 600  # Horizontally centered in the clean 9:16 Shorts safe zone

    header = (
        "[Script Info]\n"
        "ScriptType: v4.00+\n"
        f"PlayResX: {width}\n"
        f"PlayResY: {height}\n"
        "WrapStyle: 2\n"
        "ScaledBorderAndShadow: yes\n\n"
        "[V4+ Styles]\n"
        "Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, "
        "BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, "
        "BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding\n"
        f"Style: Cap,{font_name},{font_size},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,"
        f"1,0,0,0,100,100,1,0,1,{outline_px},{shadow_px},2,70,70,{margin_v},1\n"
        f"Style: CostHud,{font_name},46,&H00FFFFFF,&H00FFFFFF,&H00000000,&H99000000,"
        f"1,0,0,0,100,100,1,0,1,7,2,8,40,40,145,1\n"
        f"Style: HookFlash,{font_name},74,&H0000E6FF,&H0000E6FF,&H00000000,&H99000000,"
        f"1,0,0,0,100,100,1,0,1,10,3,8,60,60,305,1\n\n"
        "[Events]\n"
        "Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text\n"
    )

    chunks: list[tuple[float, float, str]] = []
    for beat in beats:
        for w, s, e in beat.get("words", []):
            word = str(w).strip()
            if not word:
                continue
            s_t = float(s)
            e_t = max(s_t + 0.10, float(e))
            chunks.append((s_t, e_t, word.upper()))

    events: list[str] = []
    # Bold 2-4 word Frame-1 curiosity headline flash (0.00s - 2.00s, instant pop, upper-middle safe zone)
    raw_hook_src = str(
        (script_data or {}).get("youtube_title")
        or (beats[0].get("text") if beats else "")
        or "BIGGEST MISTAKE!"
    )
    hook_clean = " ".join(w for w in raw_hook_src.replace("#Shorts", "").replace("#shorts", "").split() if w)
    hook_words = [w.strip(".,:;\"'") for w in hook_clean.split() if w.strip(".,:;\"'")][:4]
    if len(hook_words) < 2:
        hook_words = ["BIGGEST", "MISTAKE", "EVER!"]
    hook_txt = " ".join(hook_words).upper().replace("{", "(").replace("}", ")")
    events.append(
        rf"Dialogue: 2,0:00:00.00,0:00:02.00,HookFlash,,0,0,0,,{{\fscx118\fscy118\t(0,85,\fscx100\fscy100)}}{hook_txt}"
    )

    # Top-center Project Cost Counter escalating beat-by-beat (safe clear of notches & bottom UI)
    total_dur = (
        float(timing_data.get("total_duration", beats[-1].get("end", 4.0) if beats else 4.0))
        if isinstance(timing_data, dict)
        else float(beats[-1].get("end", 4.0) if beats else 4.0)
    )
    for bi, beat in enumerate(beats):
        w_list = beat.get("words", [])
        b_start = float(beat.get("start", w_list[0][1] if w_list else 0.0))
        if bi == 0:
            b_start = 0.0
        if bi + 1 < len(beats):
            nw = beats[bi + 1].get("words", [])
            b_end = float(beats[bi + 1].get("start", nw[0][1] if nw else total_dur))
        else:
            b_end = max(b_start + 0.5, total_dur)
        if b_end <= b_start + 0.05:
            continue
        b_props = s_beats[bi].get("props", []) if bi < len(s_beats) and isinstance(s_beats[bi], dict) else []
        cost_str, cost_col = _compute_beat_escalation_cost(bi, len(beats), b_props)
        hud_tag = rf"{{\fscx114\fscy114\t(0,95,\fscx100\fscy100)}}"
        hud_txt = rf"COST: {{\c{cost_col}}}{cost_str}"
        events.append(
            f"Dialogue: 1,{_ass_timestamp(b_start)},{_ass_timestamp(b_end)},CostHud,,0,0,0,,{hud_tag}{hud_txt}"
        )

    for idx, (st, en, text) in enumerate(chunks):
        if idx + 1 < len(chunks):
            next_st = chunks[idx + 1][0]
            # Extend slightly into tiny breath gaps, but never overlap next caption.
            en = min(next_st - 0.01, max(en, min(next_st - 0.01, en + 0.12)))
            en = max(st + 0.08, en)
        else:
            en = en + 0.16

        # Escape ASS braces if any appear in narration text
        safe_txt = text.replace("{", "(").replace("}", ")")
        if _is_power_caption_word(safe_txt):
            # Bright punchy yellow (&H0000E6FF BGR) + bolder pop scale for key escalation words
            pop_tag = r"{\c&H0000E6FF&\fscx114\fscy114\t(0,75,\fscx103\fscy103)}"
        else:
            pop_tag = r"{\fscx108\fscy108\t(0,65,\fscx100\fscy100)}"
        events.append(
            f"Dialogue: 0,{_ass_timestamp(st)},{_ass_timestamp(en)},Cap,,0,0,0,,{pop_tag}{safe_txt}"
        )

    os.makedirs(os.path.dirname(out_ass_path) or ".", exist_ok=True)
    with open(out_ass_path, "w", encoding="utf-8") as f:
        f.write(header + "\n".join(events) + "\n")
    return len(events)


def assemble_video(
    frames_dir: str | None = os.path.join("output", "frames"),
    raw_video_path: str = os.path.join("output", "raw_3d.mp4"),
    vo_path: str = os.path.join("audio", "vo.mp3"),
    script_path: str = os.path.join("data", "script.json"),
    timing_path: str = os.path.join("data", "vo_timing.json"),
    output_path: str = os.path.join("output", "short.mp4"),
    thumbnail_path: str = os.path.join("output", "thumbnail.jpg"),
    input_fps: int = 30,
    output_fps: int = 60,
) -> str:
    for required in (vo_path, script_path, timing_path):
        if not os.path.isfile(required):
            raise FileNotFoundError(f"Missing required input file: {required}")

    frame_files = (
        sorted(
            (fn for fn in os.listdir(frames_dir) if fn.startswith("f_") and fn.endswith(".png")),
            key=lambda fn: int(fn[2:-4]),
        )
        if frames_dir and os.path.isdir(frames_dir)
        else []
    )
    if frame_files:
        frame_nums = [int(fn[2:-4]) for fn in frame_files]
        first_frame, last_frame = frame_nums[0], frame_nums[-1]
        expected_count = last_frame - first_frame + 1
        if len(frame_nums) != expected_count:
            missing = sorted(set(range(first_frame, last_frame + 1)) - set(frame_nums))
            raise RuntimeError(
                f"Missing rendered chunk frames in {frames_dir}: expected {expected_count} "
                f"({first_frame}..{last_frame}), found {len(frame_nums)}. Missing sample: {missing[:10]}"
            )
        video_input_args = [
            "-framerate",
            str(input_fps),
            "-start_number",
            str(first_frame),
            "-i",
            os.path.join(os.path.abspath(frames_dir), "f_%04d.png"),
        ]
        print(
            f"[assemble] Stitching {len(frame_files)} PNG frames ({first_frame}..{last_frame}) "
            f"@ {input_fps}fps -> {output_fps}fps 1080x1920",
            flush=True,
        )
        peak_png = os.path.join(frames_dir, frame_files[int(len(frame_files) * 0.82)])
        os.makedirs(os.path.dirname(thumbnail_path) or ".", exist_ok=True)
        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                peak_png,
                "-vf",
                "scale=1080:1920:flags=lanczos+accurate_rnd,unsharp=5:5:0.75:3:3:0.30,eq=contrast=1.05:saturation=1.18:gamma=0.98",
                "-q:v",
                "2",
                thumbnail_path,
            ],
            check=True,
        )
        print(f"[assemble] Generated vibrant HD thumbnail -> {thumbnail_path}", flush=True)
    elif os.path.isfile(raw_video_path):
        video_input_args = ["-i", os.path.abspath(raw_video_path)]
    else:
        raise FileNotFoundError(
            f"Missing rendered frames in {frames_dir!r} and fallback video {raw_video_path!r}."
        )

    with open(script_path, "r", encoding="utf-8") as f:
        script = json.load(f)
    with open(timing_path, "r", encoding="utf-8") as f:
        timing = json.load(f)

    sfx_dir = os.path.join("audio", "sfx")
    sfx_paths = synthesize_all_sfx(sfx_dir)

    out_dir = os.path.dirname(os.path.abspath(output_path))
    os.makedirs(out_dir, exist_ok=True)
    ass_path = os.path.join(out_dir, "captions.ass")
    cap_count = generate_ass_captions(timing, ass_path, script_data=script)
    print(f"[assemble] Generated {cap_count} centered 1-word caption events -> {ass_path}", flush=True)

    t_beats = timing["beats"] if isinstance(timing, dict) else timing
    s_beats = script["beats"]
    total_dur = (
        float(timing.get("total_duration", t_beats[-1]["end"] if t_beats else 40.0))
        if isinstance(timing, dict)
        else float(t_beats[-1]["end"] if t_beats else 40.0)
    )
    vo_dir = os.path.dirname(os.path.abspath(vo_path)) or "audio"
    bgm_path = os.path.join(vo_dir, "bgm.wav")
    synthesize_comedy_bgm(bgm_path, t_beats, s_beats, total_duration=total_dur)

    inputs = [
        *video_input_args,
        "-i",
        os.path.abspath(vo_path),
        "-i",
        os.path.abspath(bgm_path),
    ]
    filter_parts: list[str] = ["[1:a]volume=1.0[vo]", "[2:a]volume=0.82[bgm]"]
    mix_labels: list[str] = ["[vo]", "[bgm]"]
    input_idx = 3

    sfx_volumes = {
        "pop": 0.45,
        "ding_dong": 0.50,
        "ding": 0.42,
        "rain": 0.30,
        "zap": 0.40,
        "drill": 0.34,
        "shutter": 0.44,
        "alarm": 0.36,
        "heavy_thud": 0.58,
    }

    # Frame-1 (0.00s) attention-grabbing SFX punch
    inputs += ["-i", os.path.abspath(sfx_paths["hook_hit"])]
    filter_parts.append(f"[{input_idx}:a]adelay=0:all=1,volume=0.55[shook]")
    mix_labels.append("[shook]")
    input_idx += 1

    for i, sb in enumerate(s_beats):
        tb = t_beats[i] if i < len(t_beats) else t_beats[-1]
        sfx_name = sb.get("sfx", "pop")
        wav = sfx_paths.get(sfx_name, sfx_paths["pop"])
        t_start = float(tb["start"])
        # Start Beat 1 SFX immediately at 0.00s; align heavy drop thud on later beats
        delay_sec = 0.0 if i == 0 else t_start + (0.28 if sfx_name == "heavy_thud" else 0.02)
        delay_ms = max(0, int(round(delay_sec * 1000)))
        vol = sfx_volumes.get(sfx_name, 0.42)

        inputs += ["-i", os.path.abspath(wav)]
        label = f"[s{i}]"
        filter_parts.append(f"[{input_idx}:a]adelay={delay_ms}:all=1,volume={vol}{label}")
        mix_labels.append(label)
        input_idx += 1

    mix_expr = (
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:normalize=0:duration=first,"
        f"aformat=sample_rates=44100:channel_layouts=stereo,alimiter=limit=0.94[aout]"
    )
    filter_parts.append(mix_expr)
    filter_complex = ";".join(filter_parts)

    # Run FFmpeg from out_dir with relative captions.ass so libass avoids Windows drive-colon issues.
    # Shot-aware 30->60fps interpolation, crisp 1080x1920 Lanczos + unsharp detail boost, vibrant color grade,
    # clean centered 1-word captions (no watermark), and high-profile CRF 20 H.264 encode (crisp HD, compact size).
    cmd = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        *inputs,
        "-filter_complex",
        filter_complex,
        "-vf",
        (
            f"minterpolate=fps={output_fps}:mi_mode=mci:mc_mode=aobmc:me_mode=bidir:vsbmc=1:scd=fdiff:scd_threshold=8,"
            "crop=w='if(lt(t,2.5),iw*(1-0.10*exp(-1.8*t)),iw)':h='if(lt(t,2.5),ih*(1-0.10*exp(-1.8*t)),ih)':"
            "x='(iw-ow)/2+if(lt(t,1.2),14*sin(t*42)*exp(-2.2*t),0)':y='(ih-oh)/2+if(lt(t,1.2),10*cos(t*37)*exp(-2.2*t),0)',"
            "scale=1080:1920:flags=lanczos+accurate_rnd,"
            "unsharp=5:5:0.75:3:3:0.30,"
            "eq=contrast=1.08:saturation=1.22:gamma=0.98,"
            "subtitles=captions.ass,format=yuv420p"
        ),
        "-map",
        "0:v",
        "-map",
        "[aout]",
        "-c:v",
        "libx264",
        "-profile:v",
        "high",
        "-level:v",
        "4.2",
        "-preset",
        "medium",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-c:a",
        "aac",
        "-b:a",
        "192k",
        "-movflags",
        "+faststart",
        "-shortest",
        os.path.abspath(output_path),
    ]
    subprocess.run(cmd, check=True, cwd=out_dir)
    print(f"[assemble] Built final video: {output_path}", flush=True)
    return output_path


def main() -> None:
    assemble_video()


if __name__ == "__main__":
    main()
