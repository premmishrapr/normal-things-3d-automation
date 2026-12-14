"""Free local voiceover for a story Short (no API key, runs on CPU). (Also writes CineCaps.lua for the Roblox skill; ignore it here.)

Kokoro-82M (via kokoro-onnx) speaks each narration line; faster-whisper aligns word timings.
Writes into --out:
  vo.mp3          the narration (vo.wav too)
  vo_timing.json  [{text, start, end, words: [[word, start, end], ...]}, ...]
  CineCaps.lua    caption chunks ModuleScript for Roblox

Usage:
  python voiceover.py script.md --out . [--voice am_michael] [--speed 1.05] [--names Leo,Mia] [--gap 0.3]
  python voiceover.py --list-voices
Setup once:  pip install kokoro-onnx soundfile faster-whisper   (Python 3.10-3.12)
The model (~350 MB) downloads to ~/.cache/kokoro on first run.
Good story voices: am_michael (warm, default), am_onyx (deep), am_fenrir, bm_george (British narrator), bm_fable, af_heart.
Blend two voices with --voice "am_michael:0.6,am_onyx:0.4".
"""
import argparse, os, re, subprocess, sys, urllib.request
import numpy as np

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vo_common import narration, write_outputs

BASE = "https://github.com/thewh1teagle/kokoro-onnx/releases/download/model-files-v1.0/"
FILES = ["kokoro-v1.0.onnx", "voices-v1.0.bin"]


def ensure_model(d):
    os.makedirs(d, exist_ok=True)
    for f in FILES:
        p = os.path.join(d, f)
        if not os.path.exists(p) or os.path.getsize(p) < 1_000_000:
            print(f"downloading {f} (one time) ...", flush=True)
            urllib.request.urlretrieve(BASE + f, p + ".part"); os.replace(p + ".part", p)
    return [os.path.join(d, f) for f in FILES]


def voice_style(k, spec):
    if ":" not in spec and "," not in spec:
        return spec
    parts = [p.split(":") for p in spec.split(",")]
    total = sum(float(w) for _, w in parts)
    return sum(k.get_voice_style(n.strip()) * (float(w) / total) for n, w in parts)


def trim(x, sr, thr=0.01, pad=0.04):
    idx = np.where(np.abs(x) > thr)[0]
    if len(idx) == 0: return x
    a = max(0, idx[0] - int(pad * sr)); b = min(len(x), idx[-1] + int(pad * sr))
    return x[a:b]


def norm(w): return re.sub(r"[^a-z0-9']", "", w.lower())


def align_line(words, start, end, heard):
    """Give each script word a [start,end]. heard = whisper words [(text,s,e)] inside this line."""
    n = len(words)
    # proportional fallback by character length
    lens = [max(1, len(norm(w))) for w in words]; tot = sum(lens); t = start; prop = []
    for L in lens:
        d = (end - start) * L / tot; prop.append([t, t + d]); t += d
    if not heard: return prop
    import difflib
    sm = difflib.SequenceMatcher(a=[norm(w) for w in words], b=[norm(h[0]) for h in heard], autojunk=False)
    times = [None] * n
    for blk in sm.get_matching_blocks():
        for k in range(blk.size):
            h = heard[blk.b + k]; times[blk.a + k] = [h[1], h[2]]
    # fill gaps between matched anchors proportionally
    i = 0
    while i < n:
        if times[i] is not None: i += 1; continue
        j = i
        while j < n and times[j] is None: j += 1
        a = times[i - 1][1] if i > 0 else start
        b = times[j][0] if j < n else end
        seg = lens[i:j]; s = sum(seg); t = a
        for k, L in enumerate(seg):
            d = max(0.0, b - a) * L / s; times[i + k] = [t, t + d]; t += d
        i = j
    return times


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("script", nargs="?"); ap.add_argument("--out", default=".")
    ap.add_argument("--voice", default="am_michael"); ap.add_argument("--speed", type=float, default=1.12)
    ap.add_argument("--gap", type=float, default=0.3, help="pause between lines (s)")
    ap.add_argument("--names", default=""); ap.add_argument("--model-dir", default=os.path.expanduser("~/.cache/kokoro"))
    ap.add_argument("--whisper", default="base.en"); ap.add_argument("--list-voices", action="store_true")
    a = ap.parse_args()

    from kokoro_onnx import Kokoro
    import soundfile as sf
    k = Kokoro(*ensure_model(a.model_dir))
    if a.list_voices:
        print("\n".join(k.get_voices())); return
    if not a.script: sys.exit("give the script.md path")
    lines, marked = narration(a.script)
    if not lines: sys.exit("No numbered narration lines found")
    voice = voice_style(k, a.voice)

    chunks, spans, t, sr = [], [], 0.0, 24000
    for i, ln in enumerate(lines):
        x, sr = k.create(ln, voice=voice, speed=a.speed, lang="en-us")
        x = trim(np.asarray(x, dtype=np.float32), sr)
        spans.append((t, t + len(x) / sr)); chunks.append(x); t += len(x) / sr
        gap = a.gap + (0.12 if ln.rstrip().endswith((".", "!", "?")) else 0)
        if i < len(lines) - 1:
            chunks.append(np.zeros(int(gap * sr), dtype=np.float32)); t += gap
        print(f"  spoke line {i + 1}/{len(lines)}", flush=True)
    audio = np.concatenate(chunks)
    audio = audio / max(1e-6, np.abs(audio).max()) * 0.89
    os.makedirs(a.out, exist_ok=True)
    wav = os.path.join(a.out, "vo.wav"); sf.write(wav, audio, sr)
    try:
        subprocess.run(["ffmpeg", "-loglevel", "error", "-y", "-i", wav, "-b:a", "160k", os.path.join(a.out, "vo.mp3")], check=True)
    except Exception:
        print("ffmpeg not found: keeping vo.wav only")

    heard = []
    try:
        from faster_whisper import WhisperModel
        wm = WhisperModel(a.whisper, device="cpu", compute_type="int8")
        # pass a 16 kHz array (avoids faster-whisper's file decoder, which breaks with some PyAV versions)
        n16 = int(len(audio) * 16000 / sr)
        a16 = np.interp(np.linspace(0, len(audio) - 1, n16), np.arange(len(audio)), audio).astype(np.float32)
        segs, _ = wm.transcribe(a16, word_timestamps=True, language="en")
        heard = [(w.word.strip(), w.start, w.end) for s in segs for w in (s.words or [])]
    except Exception as e:
        print(f"word alignment fell back to proportional timing ({e.__class__.__name__})")

    timing = []
    for ln, (s, e) in zip(lines, spans):
        inline = [h for h in heard if s - 0.05 <= (h[1] + h[2]) / 2 <= e + 0.05]
        words = ln.split()
        tw = align_line(words, s, e, inline)
        timing.append({"text": ln, "start": round(s, 2), "end": round(e, 2),
                       "words": [[w, round(x[0], 2), round(x[1], 2)] for w, x in zip(words, tw)]})
    names = [n.strip() for n in a.names.split(",") if n.strip()]
    write_outputs(a.out, timing, names, marked)


if __name__ == "__main__":
    main()
