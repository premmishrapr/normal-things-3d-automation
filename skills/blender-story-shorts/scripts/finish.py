"""Turn rendered frames into the finished video (any aspect; captions adapt to the frame size): word captions burned in, voiceover, music and SFX mixed.

Usage:
  python finish.py FRAMES_DIR OUT.mp4 --vo vo.mp3 --timing vo_timing.json [--mix mix.json] [--no-captions] [--sheet]

mix.json (all optional):
  {"music": [{"file": "music_a.mp3", "start": 0, "end": 29, "volume": 0.2},
             {"file": "music_b.mp3", "start": 28.6, "end": 49, "volume": 0.24}],
   "sfx":   [{"file": "whoosh.mp3", "t": 6.9, "volume": 0.7}, ...]}
Music pieces fade in/out over ~1.5 s at their start/end. Paths are relative to mix.json.
Needs ffmpeg on PATH. --sheet also writes OUT_sheet.jpg (one frame per second) for a quick review.
"""
import argparse, json, os, subprocess, sys

HERE = os.path.dirname(os.path.abspath(__file__))


def run(cmd):
    subprocess.run(cmd, check=True)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("frames"); ap.add_argument("out")
    ap.add_argument("--vo", required=True); ap.add_argument("--timing", required=True)
    ap.add_argument("--mix"); ap.add_argument("--fps", type=int, default=30)
    ap.add_argument("--no-captions", action="store_true"); ap.add_argument("--sheet", action="store_true")
    a = ap.parse_args()
    frames = sorted(f for f in os.listdir(a.frames) if f.startswith("f_") and f.endswith((".jpg", ".png")))
    if not frames:
        sys.exit("no f_####.jpg frames in " + a.frames)
    ext = os.path.splitext(frames[0])[1]
    first = int(frames[0][2:-len(ext)])
    from_img = os.path.join(a.frames, "f_%04d" + ext)
    # frame size -> caption canvas
    probe = subprocess.run(["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries", "stream=width,height", "-of", "csv=p=0",
                            os.path.join(a.frames, frames[0])], capture_output=True, text=True).stdout.strip().split(",")
    w, h = int(probe[0]), int(probe[1])
    out = os.path.abspath(a.out)
    tmp_v = out + ".video.mp4"
    vf = "format=yuv420p"
    cwd = None
    if not a.no_captions:
        cwd = os.path.dirname(out)
        run([sys.executable, os.path.join(HERE, "captions.py"), os.path.abspath(a.timing), os.path.join(cwd, "caps.ass"), str(w), str(h)])
        vf = "subtitles=caps.ass," + vf            # libass wants a simple relative path (Windows drive colons break it)
    subprocess.run(["ffmpeg", "-y", "-loglevel", "error", "-framerate", str(a.fps), "-start_number", str(first), "-i", os.path.abspath(from_img),
                    "-vf", vf, "-c:v", "libx264", "-preset", "slow", "-crf", "17", "-pix_fmt", "yuv420p", tmp_v], check=True, cwd=cwd)
    # audio
    mix = json.load(open(a.mix)) if a.mix else {}
    base = os.path.dirname(os.path.abspath(a.mix)) if a.mix else "."
    inputs = ["-i", tmp_v, "-i", os.path.abspath(a.vo)]
    fc, labels, n = "", ["[1:a]"], 2
    for i, m in enumerate(mix.get("music", [])):
        inputs += ["-i", os.path.join(base, m["file"])]
        st, en, vol = float(m.get("start", 0)), float(m["end"]), float(m.get("volume", 0.2))
        dur = en - st; ms = int(st * 1000)
        fc += (f"[{n}:a]atrim=0:{dur},volume={vol},afade=t=in:st=0:d=1.2,afade=t=out:st={max(0, dur - 1.6)}:d=1.6,"
               f"adelay={ms}|{ms}[m{i}];")
        labels.append(f"[m{i}]"); n += 1
    for i, s in enumerate(mix.get("sfx", [])):
        inputs += ["-i", os.path.join(base, s["file"])]
        ms = int(float(s["t"]) * 1000)
        fc += f"[{n}:a]adelay={ms}|{ms},volume={float(s.get('volume', 0.6))}[s{i}];"
        labels.append(f"[s{i}]"); n += 1
    fc += "".join(labels) + f"amix=inputs={len(labels)}:normalize=0:duration=first,apad=pad_dur=1.0,alimiter=limit=0.95[a]"
    run(["ffmpeg", "-y", "-loglevel", "error", *inputs, "-filter_complex", fc, "-map", "0:v", "-map", "[a]",
         "-c:v", "copy", "-c:a", "aac", "-b:a", "192k", "-shortest", out])
    os.remove(tmp_v)
    if a.sheet:
        run(["ffmpeg", "-y", "-loglevel", "error", "-i", out, "-vf", "fps=1,scale=180:-1,tile=10x5", "-frames:v", "1",
             os.path.splitext(out)[0] + "_sheet.jpg"])
    print("wrote", out)


if __name__ == "__main__":
    main()
