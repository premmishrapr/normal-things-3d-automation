"""Free Edge-TTS voiceover and word-level timing generator.

Synthesizes each beat of data/script.json using en-US-AndrewNeural (fallback
en-US-ChristopherNeural) at brisk deadpan rate +6%, captures WordBoundary
timestamps (with clean proportional interpolation fallback), concatenates
exact sample-accurate PCM WAV chunks with comedic pauses, encodes audio/vo.mp3,
and writes data/vo_timing.json.
"""
from __future__ import annotations

import asyncio
import difflib
import inspect
import json
import os
import re
import shutil
import subprocess
import wave
from typing import Any

import edge_tts

VOICE_CHAIN = ("en-US-AndrewNeural", "en-US-ChristopherNeural")
VOICE_RATE = "+6%"
SAMPLE_RATE = 44100
LEAD_IN_PAD_SEC = 0.05
INTER_BEAT_PAUSE_SEC = 0.14
PUNCHLINE_PAUSE_SEC = 0.28
TAIL_PAD_SEC = 0.14
TICKS_PER_SEC = 10_000_000.0


def _norm_token(text: str) -> str:
    return re.sub(r"[^a-z0-9']", "", text.lower())


def _interpolate_words(
    words: list[str], start: float, end: float
) -> list[list[Any]]:
    dur = max(0.08, end - start)
    weights = [max(1, len(_norm_token(w))) for w in words]
    total_w = sum(weights) or len(words)
    t = start
    out: list[list[Any]] = []
    for word, w in zip(words, weights):
        wdur = dur * (w / total_w)
        out.append([word, round(t, 3), round(t + wdur, 3)])
        t += wdur
    return out


def align_word_boundaries(
    text: str,
    beat_start: float,
    beat_end: float,
    boundaries: list[tuple[str, float, float]],
) -> list[list[Any]]:
    """Map WordBoundary events onto script words; interpolate cleanly for any missing words."""
    words = text.split()
    if not words:
        return []
    if not boundaries:
        return _interpolate_words(words, beat_start, beat_end)

    shifted = [
        (tok, beat_start + off, beat_start + max(off + 0.04, off + dur))
        for tok, off, dur in boundaries
    ]
    a_tokens = [_norm_token(w) for w in words]
    b_tokens = [_norm_token(h[0]) for h in shifted]

    matcher = difflib.SequenceMatcher(a=a_tokens, b=b_tokens, autojunk=False)
    mapped: list[tuple[float, float] | None] = [None] * len(words)
    for blk in matcher.get_matching_blocks():
        for k in range(blk.size):
            _, s_t, e_t = shifted[blk.b + k]
            mapped[blk.a + k] = (max(beat_start, s_t), min(beat_end, max(s_t + 0.04, e_t)))

    # If very few words matched (e.g., numbers/contractions tokenized differently),
    # distribute proportionally across the spoken span of the collected boundaries.
    matched_count = sum(1 for m in mapped if m is not None)
    if matched_count == 0:
        span_start = max(beat_start, shifted[0][1])
        span_end = min(beat_end, max(span_start + 0.1, shifted[-1][2]))
        return _interpolate_words(words, span_start, span_end)

    weights = [max(1, len(_norm_token(w))) for w in words]
    i = 0
    while i < len(words):
        if mapped[i] is not None:
            i += 1
            continue
        j = i
        while j < len(words) and mapped[j] is None:
            j += 1
        seg_start = mapped[i - 1][1] if i > 0 else max(beat_start, shifted[0][1])
        seg_end = mapped[j][0] if j < len(words) else min(beat_end, max(seg_start + 0.08, shifted[-1][2]))
        seg_dur = max(0.05, seg_end - seg_start)
        seg_weights = weights[i:j]
        seg_total = sum(seg_weights) or (j - i)
        cur_t = seg_start
        for k, w_val in enumerate(seg_weights):
            wd = seg_dur * (w_val / seg_total)
            mapped[i + k] = (cur_t, cur_t + wd)
            cur_t += wd
        i = j

    result: list[list[Any]] = []
    for word, pair in zip(words, mapped):
        assert pair is not None
        s_t, e_t = pair
        e_t = max(s_t + 0.04, e_t)
        result.append([word, round(s_t, 3), round(e_t, 3)])
    return result


async def _synth_beat_async(
    text: str, voice: str, out_mp3: str
) -> list[tuple[str, float, float]]:
    kwargs: dict[str, Any] = {"text": text, "voice": voice, "rate": VOICE_RATE}
    if "boundary" in inspect.signature(edge_tts.Communicate.__init__).parameters:
        kwargs["boundary"] = "WordBoundary"

    comm = edge_tts.Communicate(**kwargs)
    boundaries: list[tuple[str, float, float]] = []
    audio_bytes = bytearray()

    async for chunk in comm.stream():
        ctype = chunk.get("type")
        if ctype == "audio":
            audio_bytes.extend(chunk["data"])
        elif ctype == "WordBoundary":
            tok = str(chunk.get("text", "")).strip()
            off = float(chunk.get("offset", 0)) / TICKS_PER_SEC
            dur = float(chunk.get("duration", 0)) / TICKS_PER_SEC
            if tok:
                boundaries.append((tok, off, dur))

    if not audio_bytes:
        raise RuntimeError(f"Edge-TTS returned empty audio for voice {voice}.")

    with open(out_mp3, "wb") as f:
        f.write(audio_bytes)
    return boundaries


def _synth_beat_with_fallback(
    text: str, out_mp3: str
) -> tuple[str, list[tuple[str, float, float]]]:
    last_err: Exception | None = None
    for voice in VOICE_CHAIN:
        for attempt in range(1, 3):
            try:
                boundaries = asyncio.run(asyncio.wait_for(_synth_beat_async(text, voice, out_mp3), timeout=30.0))
                return voice, boundaries
            except Exception as exc:
                last_err = exc
                print(
                    f"[voice] {voice} attempt {attempt} failed: {exc}",
                    flush=True,
                )
    raise RuntimeError(f"All Edge-TTS voices failed: {last_err}")


def _mp3_to_pcm_wav(mp3_path: str, wav_path: str) -> bytes:
    subprocess.run(
        [
            "ffmpeg",
            "-y",
            "-loglevel",
            "error",
            "-i",
            mp3_path,
            "-af",
            "silenceremove=start_periods=1:start_silence=0.02:start_threshold=-45dB,areverse,"
            "silenceremove=start_periods=1:start_silence=0.04:start_threshold=-45dB,areverse",
            "-ar",
            str(SAMPLE_RATE),
            "-ac",
            "1",
            "-sample_fmt",
            "s16",
            wav_path,
        ],
        check=True,
    )
    with wave.open(wav_path, "rb") as wf:
        return wf.readframes(wf.getnframes())


def generate_voiceover(
    script_path: str = os.path.join("data", "script.json"),
    audio_out_path: str = os.path.join("audio", "vo.mp3"),
    timing_out_path: str = os.path.join("data", "vo_timing.json"),
) -> dict[str, Any]:
    with open(script_path, "r", encoding="utf-8") as f:
        script = json.load(f)

    beats = script.get("beats", [])
    if not beats:
        raise ValueError("No beats found in script.json.")

    tmp_dir = os.path.join(os.path.dirname(audio_out_path) or "audio", "_tmp_beats")
    os.makedirs(tmp_dir, exist_ok=True)
    os.makedirs(os.path.dirname(audio_out_path) or ".", exist_ok=True)
    os.makedirs(os.path.dirname(timing_out_path) or ".", exist_ok=True)

    pcm_chunks: list[bytes] = []
    timed_beats: list[dict[str, Any]] = []
    voices_used: list[str] = []
    lead_samples = int(round(LEAD_IN_PAD_SEC * SAMPLE_RATE))
    if lead_samples > 0:
        pcm_chunks.append(b"\x00\x00" * lead_samples)
    cursor_samples = lead_samples

    try:
        for i, beat in enumerate(beats):
            beat_idx = int(beat.get("beat_index", i + 1))
            text = " ".join(str(beat["narration"]).split()).strip()
            mp3_p = os.path.join(tmp_dir, f"beat_{beat_idx:02d}.mp3")
            wav_p = os.path.join(tmp_dir, f"beat_{beat_idx:02d}.wav")

            voice, boundaries = _synth_beat_with_fallback(text, mp3_p)
            voices_used.append(voice)
            pcm = _mp3_to_pcm_wav(mp3_p, wav_p)

            n_samples = len(pcm) // 2
            beat_start = cursor_samples / SAMPLE_RATE
            beat_end = (cursor_samples + n_samples) / SAMPLE_RATE

            words = align_word_boundaries(text, beat_start, beat_end, boundaries)
            timed_beats.append(
                {
                    "beat_index": beat_idx,
                    "text": text,
                    "start": round(beat_start, 3),
                    "end": round(beat_end, 3),
                    "words": words,
                }
            )
            pcm_chunks.append(pcm)
            cursor_samples += n_samples

            if i < len(beats) - 1:
                pause_sec = PUNCHLINE_PAUSE_SEC if i == len(beats) - 2 else INTER_BEAT_PAUSE_SEC
            else:
                pause_sec = TAIL_PAD_SEC

            pad_samples = int(round(pause_sec * SAMPLE_RATE))
            if pad_samples > 0:
                pcm_chunks.append(b"\x00\x00" * pad_samples)
                cursor_samples += pad_samples

            print(
                f"[voice] Beat {beat_idx}/{len(beats)} ({voice}): "
                f"{beat_start:.2f}s - {beat_end:.2f}s | {len(words)} words",
                flush=True,
            )

        master_wav = os.path.join(tmp_dir, "vo_master.wav")
        with wave.open(master_wav, "wb") as wf:
            wf.setnchannels(1)
            wf.setsampwidth(2)
            wf.setframerate(SAMPLE_RATE)
            wf.writeframes(b"".join(pcm_chunks))

        subprocess.run(
            [
                "ffmpeg",
                "-y",
                "-loglevel",
                "error",
                "-i",
                master_wav,
                "-af",
                "loudnorm=I=-16:TP=-1.5:LRA=9",
                "-c:a",
                "libmp3lame",
                "-b:a",
                "192k",
                audio_out_path,
            ],
            check=True,
        )
    finally:
        shutil.rmtree(tmp_dir, ignore_errors=True)

    total_duration = round(cursor_samples / SAMPLE_RATE, 3)
    timing_payload = {
        "total_duration": total_duration,
        "voice": voices_used[0] if voices_used else VOICE_CHAIN[0],
        "beats": timed_beats,
    }
    with open(timing_out_path, "w", encoding="utf-8") as f:
        json.dump(timing_payload, f, indent=2)

    print(
        f"[voice] Saved {audio_out_path} and {timing_out_path} (total {total_duration:.2f}s)",
        flush=True,
    )
    return timing_payload


def main() -> None:
    generate_voiceover()


if __name__ == "__main__":
    main()
