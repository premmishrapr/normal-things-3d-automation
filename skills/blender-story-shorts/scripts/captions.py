"""Word-timed captions in the Zack D. Films look: 1-3 big bold uppercase words at a time, the spoken word in yellow,
thick black outline. Vertical frames: lower-middle (above the Shorts UI). Landscape/square: lower third.
Writes an .ass file for ffmpeg/libass.
Usage: python captions.py vo_timing.json out.ass [width height]
"""
import json, sys

src, out = sys.argv[1], sys.argv[2]
W, H = (int(sys.argv[3]), int(sys.argv[4])) if len(sys.argv) > 4 else (1080, 1920)
k = min(W, H) / 1080                      # scale from the 1080-wide vertical design
vertical = H > W * 1.2
font = int(92 * k) if vertical else int(84 * k)
margin_v = int(H * 0.29) if vertical else int(H * 0.09)
lines = json.load(open(src, encoding="utf-8"))


def ts(t):
    t = max(0.0, t)
    h = int(t // 3600); m = int(t % 3600 // 60); s = t % 60
    return f"{h}:{m:02d}:{s:05.2f}"


head = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 2

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Cap,Arial Black,{font},&H00FFFFFF,&H00FFFFFF,&H00000000,&H64000000,1,0,0,0,100,100,1,0,1,{int(9 * k)},{int(4 * k)},2,{int(70 * k)},{int(70 * k)},{margin_v},1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
YEL = r"{\c&H00D7FF&}"   # BGR: yellow
WHT = r"{\c&HFFFFFF&}"
ev = []
for ln in lines:
    words = [(w.strip(), a, b) for w, a, b in ln["words"] if w.strip()]
    # chunk into groups of up to 3 words, break after punctuation
    chunks, cur = [], []
    for w in words:
        cur.append(w)
        if len(cur) == 3 or w[0][-1] in ",.!?" or (len(cur) == 2 and len(cur[0][0]) + len(cur[1][0]) > 13):
            chunks.append(cur); cur = []
    if cur:
        chunks.append(cur)
    for ci, ch in enumerate(chunks):
        end_chunk = chunks[ci + 1][0][1] if ci + 1 < len(chunks) else ch[-1][2] + 0.25
        for wi, (w, a, b) in enumerate(ch):
            st = a
            en = ch[wi + 1][1] if wi + 1 < len(ch) else end_chunk
            txt = " ".join((YEL if j == wi else WHT) + x[0].upper().strip(",.") for j, x in enumerate(ch))
            pop = r"{\fscx112\fscy112\t(0,90,\fscx100\fscy100)}" if wi == 0 else ""
            ev.append(f"Dialogue: 0,{ts(st)},{ts(en)},Cap,,0,0,0,,{pop}{txt}")
open(out, "w", encoding="utf-8").write(head + "\n".join(ev) + "\n")
print("captions", len(ev))
