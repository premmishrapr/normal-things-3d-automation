"""Optional paid voiceover through ElevenLabs (character timestamps -> word timings; long scripts are sent in chunks).

Usage: python vo_elevenlabs.py script.md --out . [--voice nPczCjzI2devNBz1zQrb] [--speed 1.08]
Key: env ELEVENLABS_API_KEY, or a file given with --key-file. Never print the key.
Writes vo.mp3 and vo_timing.json in the same format as voiceover.py (the free local Kokoro voice).
"""
import argparse, base64, json, os, subprocess, sys, urllib.request

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from vo_common import narration

ap = argparse.ArgumentParser()
ap.add_argument("script"); ap.add_argument("--out", default=".")
ap.add_argument("--voice", default="nPczCjzI2devNBz1zQrb", help="default: Brian (premade)")
ap.add_argument("--speed", type=float, default=1.08); ap.add_argument("--key-file")
ap.add_argument("--chunk-chars", type=int, default=2500, help="max characters per request (long scripts are split)")
a = ap.parse_args()
key = os.environ.get("ELEVENLABS_API_KEY") or (open(os.path.expanduser(a.key_file)).read().strip() if a.key_file else None)
if not key:
    sys.exit("Set ELEVENLABS_API_KEY or pass --key-file")
lines, _ = narration(a.script)
os.makedirs(a.out, exist_ok=True)

# Long scripts (long-form videos) are sent in chunks of whole lines (the API caps text per request); each chunk gets
# the previous text for natural continuity, then the audio is joined and the timings offset.
NL = chr(10); SEP = NL + NL
chunks, cur = [], []
for ln in lines:
    if cur and len(SEP.join(cur + [ln])) > a.chunk_chars:
        chunks.append(cur); cur = []
    cur.append(ln)
chunks.append(cur)


def tts(text, prev):
    payload = {"text": text, "model_id": "eleven_multilingual_v2",
               "voice_settings": {"stability": 0.45, "similarity_boost": 0.8, "style": 0.35, "speed": a.speed}}
    if prev:
        payload["previous_text"] = prev[-1000:]
    req = urllib.request.Request(f"https://api.elevenlabs.io/v1/text-to-speech/{a.voice}/with-timestamps?output_format=mp3_44100_128",
                                 data=json.dumps(payload).encode(), headers={"xi-api-key": key, "Content-Type": "application/json"})
    return json.load(urllib.request.urlopen(req))


def words_of(al, off):
    words, cur, ws, pe = [], "", None, 0
    for c, s, e in zip(al["characters"], al["character_start_times_seconds"], al["character_end_times_seconds"]):
        if c.isspace():
            if cur:
                words.append((cur, ws + off, pe + off)); cur = ""
        else:
            if not cur:
                ws = s
            cur += c; pe = e
    if cur:
        words.append((cur, ws + off, pe + off))
    return words


words, parts, off, prev = [], [], 0.0, ""
for i, ch in enumerate(chunks):
    text = SEP.join(ch)
    d = tts(text, prev)
    part = os.path.join(a.out, f"_vo_part{i}.mp3")
    open(part, "wb").write(base64.b64decode(d["audio_base64"]))
    parts.append(part)
    words += words_of(d["alignment"], off)
    dur = float(subprocess.run(["ffprobe", "-v", "error", "-show_entries", "format=duration", "-of", "csv=p=0", part],
                               capture_output=True, text=True).stdout.strip() or 0) if len(chunks) > 1 else 0
    off += dur; prev += " " + text
    if len(chunks) > 1:
        print(f"  chunk {i + 1}/{len(chunks)} done", flush=True)
vo = os.path.join(a.out, "vo.mp3")
if len(parts) == 1:
    os.replace(parts[0], vo)
else:
    lst = os.path.join(a.out, "_vo_parts.txt")
    open(lst, "w").write("".join("file '" + os.path.abspath(p).replace("\\", "/") + "'" + NL for p in parts))
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-f", "concat", "-safe", "0", "-i", lst, "-c:a", "libmp3lame", "-b:a", "128k", vo], check=True)
    for p in parts + [lst]:
        os.remove(p)
out, wi = [], 0
for ln in lines:
    n = len(ln.split()); seg = words[wi:wi + n]; wi += n
    out.append({"text": ln, "start": round(seg[0][1], 2), "end": round(seg[-1][2], 2), "words": [[w, round(x, 2), round(y, 2)] for w, x, y in seg]})
json.dump(out, open(os.path.join(a.out, "vo_timing.json"), "w"), indent=1)
for o in out:
    print(o["start"], o["text"])
