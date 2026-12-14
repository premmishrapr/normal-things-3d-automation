"""Shared helpers for the voiceover scripts: reading narration, caption chunks, writing outputs."""
import json, os, re

STOP = {"the", "a", "an", "and", "of", "to", "in", "on", "at", "is", "was", "his", "her", "their", "they", "he", "she",
        "it", "for", "with", "but", "then", "every", "this", "that", "into", "onto", "had", "has", "be", "can't", "them",
        "everyone", "everybody", "above", "below", "shows", "about", "there", "where", "would", "could", "should", "before",
        "after", "never", "always", "other", "while", "because", "through", "people", "until"}


def narration(path):
    """Return (spoken_lines, marked) from the numbered lines under '## Narration' (or all numbered lines).
    marked[i] = set of word indexes the author wrapped in *asterisks* (caption keywords)."""
    text = open(path, encoding="utf-8").read()
    m = re.search(r"##\s*Narration(.*?)(\n##\s|\Z)", text, re.S | re.I)
    block = m.group(1) if m else text
    raw = [re.sub(r"^\s*\d+\.\s*", "", l).strip() for l in block.splitlines() if re.match(r"^\s*\d+\.\s+\S", l)]
    marked = [{j for j, w in enumerate(l.split()) if w.strip(".,!?\"'").startswith("*")} for l in raw]
    return [l.replace("*", "") for l in raw], marked


def caption_chunks(timing, names=(), marked=None):
    """2-3 word caption chunks; keywords (marked, or guessed if nothing is marked) and names in CAPS."""
    names = {n.lower() for n in names}
    use_marks = bool(marked) and any(marked)
    caps = []
    for li, ln in enumerate(timing):
        ws, i = ln["words"], 0
        while i < len(ws):
            n = min(3, len(ws) - i)
            if len(ws) - i == 4: n = 2
            chunk = ws[i:i + n]
            for k, w in enumerate(chunk[:-1]):  # break after punctuation
                if re.search(r"[.,!?]$", w[0]): chunk = chunk[:k + 1]; break
            out = []
            for k, (w, _, _) in enumerate(chunk):
                bare = re.sub(r"[^\w'\-]", "", w)
                if use_marks:
                    key = (i + k) in marked[li] or bare.lower() in names
                else:
                    key = bare.lower() not in STOP and (len(bare) >= 6 or bare.lower() in names or bare.isdigit())
                out.append(bare.upper() if key else bare.lower())
            caps.append((round(chunk[0][1], 2), " ".join(out)))
            i += len(chunk)
    return caps


def write_outputs(out_dir, timing, names=(), marked=None):
    json.dump(timing, open(os.path.join(out_dir, "vo_timing.json"), "w", encoding="utf-8"), indent=1)
    caps = caption_chunks(timing, names, marked)
    lua = "return {\n" + ",\n".join(f'\t{{{t}, "{s}"}}' for t, s in caps) + ",\n}\n"
    open(os.path.join(out_dir, "CineCaps.lua"), "w", encoding="utf-8").write(lua)
    for i, t in enumerate(timing, 1):
        print(f"{i:2d} {t['start']:6.2f}-{t['end']:6.2f}  {t['text']}")
    print(f"total {timing[-1]['end']:.2f}s, {len(caps)} caption chunks")
