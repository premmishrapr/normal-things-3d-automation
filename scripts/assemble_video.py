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


def synthesize_all_sfx(sfx_dir: str) -> dict[str, str]:
    builders = {
        "pop": _synth_pop,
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


def generate_ass_captions(
    timing_data: dict[str, Any] | list[dict[str, Any]],
    out_ass_path: str,
    width: int = 1080,
    height: int = 1920,
) -> int:
    """Create bold centered 1-word white ASS captions with thick black outline (zero watermark)."""
    beats = timing_data["beats"] if isinstance(timing_data, dict) else timing_data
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
        f"1,0,0,0,100,100,1,0,1,{outline_px},{shadow_px},2,70,70,{margin_v},1\n\n"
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
    for idx, (st, en, text) in enumerate(chunks):
        if idx + 1 < len(chunks):
            next_st = chunks[idx + 1][0]
            # Extend slightly into tiny breath gaps, but never overlap next caption.
            en = min(next_st - 0.01, max(en, min(next_st - 0.01, en + 0.12)))
            en = max(st + 0.08, en)
        else:
            en = en + 0.25

        # Escape ASS braces if any appear in narration text
        safe_txt = text.replace("{", "(").replace("}", ")")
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
    cap_count = generate_ass_captions(timing, ass_path)
    print(f"[assemble] Generated {cap_count} centered 1-word caption events -> {ass_path}", flush=True)

    t_beats = timing["beats"] if isinstance(timing, dict) else timing
    s_beats = script["beats"]

    inputs = [*video_input_args, "-i", os.path.abspath(vo_path)]
    filter_parts: list[str] = ["[1:a]volume=1.0[vo]"]
    mix_labels: list[str] = ["[vo]"]
    input_idx = 2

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

    for i, sb in enumerate(s_beats):
        tb = t_beats[i] if i < len(t_beats) else t_beats[-1]
        sfx_name = sb.get("sfx", "pop")
        wav = sfx_paths.get(sfx_name, sfx_paths["pop"])
        t_start = float(tb["start"])
        # Align heavy drop thud with prop impact (~0.28s after beat start)
        delay_sec = t_start + (0.28 if sfx_name == "heavy_thud" else 0.02)
        delay_ms = max(0, int(round(delay_sec * 1000)))
        vol = sfx_volumes.get(sfx_name, 0.42)

        inputs += ["-i", os.path.abspath(wav)]
        label = f"[s{i}]"
        filter_parts.append(f"[{input_idx}:a]adelay={delay_ms}:all=1,volume={vol}{label}")
        mix_labels.append(label)
        input_idx += 1

    mix_expr = (
        f"{''.join(mix_labels)}amix=inputs={len(mix_labels)}:normalize=0:duration=first,"
        f"aformat=sample_rates=44100:channel_layouts=stereo,apad=pad_dur=0.5,alimiter=limit=0.94[aout]"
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
            "scale=1080:1920:flags=lanczos+accurate_rnd,"
            "unsharp=5:5:0.75:3:3:0.30,"
            "eq=contrast=1.05:saturation=1.18:gamma=0.98,"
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
