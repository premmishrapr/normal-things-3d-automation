# Path: orchestrate.py
"""End-to-end and matrix-chunked orchestrator for Normal Things 3D YouTube Shorts.

Modes:
  --mode prepare      Select topic, mark In Progress, generate script + voiceover,
                      save data/chunk_manifest.json, and emit chunk_ids (~10 chunks).
  --mode render-chunk Render assigned chunk_id or frame/beat range with automatic
                      partial-gap recovery and crisp error reporting.
  --mode check-chunks Inspect downloaded output/frames/ against data/chunk_manifest.json,
                      repair tiny <=3-frame edge gaps, or mark Pending/Failed cleanly.
  --mode assemble     Stitch 30fps frames from output/frames/, interpolate 30fps->60fps,
                      upscale 1080x1920, mix audio + captions, upload to YouTube, and
                      update Google Sheet status.
  --mode mark-failed  Mark Failed on genuine failure or reset Pending on dry-run/cancel.
  --mode mark-pending Reset row Status back to Pending cleanly (e.g. prepare timeout/cancel).
  --mode full         Run prepare -> render all beats -> assemble sequentially.
"""
from __future__ import annotations

import argparse
import glob
import json
import math
import os
import shutil
import subprocess
import sys
import time
import traceback

try:
    from dotenv import load_dotenv
except ImportError:
    def load_dotenv() -> bool:  # type: ignore[misc]
        return False

REPO_ROOT = os.path.dirname(os.path.abspath(__file__))
SCRIPTS_DIR = os.path.join(REPO_ROOT, "scripts")
if SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, SCRIPTS_DIR)


def _normalize_env_aliases() -> None:
    """Support both YOUTUBE_*/GOOGLE_SHEET_ID and existing GOOGLE_*/SHORTS_SHEET_ID secret names."""
    pairs = (
        ("SHORTS_SHEET_ID", "GOOGLE_SHEET_ID"),
        ("GOOGLE_CLIENT_ID", "YOUTUBE_CLIENT_ID"),
        ("GOOGLE_CLIENT_SECRET", "YOUTUBE_CLIENT_SECRET"),
        ("GOOGLE_REFRESH_TOKEN", "YOUTUBE_REFRESH_TOKEN"),
    )
    for primary, alias in pairs:
        if not os.getenv(primary, "").strip() and os.getenv(alias, "").strip():
            os.environ[primary] = os.environ[alias].strip()
        elif not os.getenv(alias, "").strip() and os.getenv(primary, "").strip():
            os.environ[alias] = os.environ[primary].strip()


_normalize_env_aliases()

TOPIC_JSON = os.path.join("data", "topic.json")
SCRIPT_JSON = os.path.join("data", "script.json")
TIMING_JSON = os.path.join("data", "vo_timing.json")
CHUNK_MANIFEST_JSON = os.path.join("data", "chunk_manifest.json")
VO_MP3 = os.path.join("audio", "vo.mp3")
FRAMES_DIR = os.path.join("output", "frames")
CHUNKS_RAW_DIR = os.path.join("output", "chunks_raw")
LOGS_DIR = os.path.join("output", "logs")
THUMB_JPG = os.path.join("output", "thumbnail.jpg")
FINAL_MP4 = os.path.join("output", "short.mp4")
MAX_CHUNK_FRAMES = 96
MAX_PARALLEL_CHUNKS = 20
RENDER_FPS = 30


def _get_run_slot() -> str:
    raw = os.getenv("RUN_SLOT", "").strip()
    if raw:
        return raw
    return "manual"


def _find_blender() -> str:
    env_bin = os.getenv("BLENDER_BIN", "").strip()
    if env_bin and os.path.isfile(env_bin):
        return env_bin
    on_path = shutil.which("blender")
    if on_path:
        return on_path
    candidates = (
        glob.glob("/opt/blender*/blender")
        + glob.glob(os.path.expanduser("~/blender*/blender"))
        + glob.glob(os.path.expanduser("~/blender-cache/blender*/blender"))
        + glob.glob(os.path.expanduser("~/.cache/blender*/blender"))
        + glob.glob(r"C:\Program Files\Blender Foundation\Blender *\blender.exe")
    )
    for cand in sorted(candidates, reverse=True):
        if os.path.isfile(cand):
            return cand
    raise FileNotFoundError(
        "Blender executable not found. Set BLENDER_BIN or install Blender onto PATH."
    )


def _banner(step: str) -> None:
    print(f"\n{'=' * 64}\n[pipeline] {step}\n{'=' * 64}", flush=True)


def _write_github_outputs(outputs: dict[str, str]) -> None:
    gh_out = os.getenv("GITHUB_OUTPUT", "").strip()
    if not gh_out:
        return
    with open(gh_out, "a", encoding="utf-8") as f:
        for k, v in outputs.items():
            clean_v = str(v).replace("\r", "").replace("\n", "").strip()
            f.write(f"{k}={clean_v}\n")


def _load_saved_selection():
    import sheets_client

    if not os.path.isfile(TOPIC_JSON):
        return None
    with open(TOPIC_JSON, "r", encoding="utf-8") as f:
        return sheets_client.TopicSelection.from_dict(json.load(f))


def _safe_mark_failed(tracker, selection) -> None:
    if selection is None:
        return
    try:
        tracker.mark_failed(selection)
    except Exception as sheet_exc:
        print(f"[pipeline] Warning: failed to update sheet status to Failed: {sheet_exc}", file=sys.stderr)


def step_prepare(dry_run: bool) -> tuple[object, int]:
    import generate_script
    import generate_voice
    import sheets_client

    os.makedirs("data", exist_ok=True)
    os.makedirs("audio", exist_ok=True)
    os.makedirs("output", exist_ok=True)

    run_slot = _get_run_slot()
    _banner(f"Prepare 1/3 ({run_slot}): Selecting topic from Google Sheets")
    tracker = sheets_client.SheetsClient(dry_run=dry_run)
    selection = tracker.select_topic()
    with open(TOPIC_JSON, "w", encoding="utf-8") as f:
        json.dump(selection.to_dict(), f, indent=2)
    print(
        f"[pipeline] Slot={run_slot} | Selected topic (row={selection.row_index}, sr={selection.sr_no}): {selection.topic}",
        flush=True,
    )
    tracker.mark_in_progress(selection)

    try:
        _banner("Prepare 2/3: Generating 3D comedy script & choreography via Gemini")
        script = generate_script.generate_script(selection.to_dict(), output_path=SCRIPT_JSON)

        _banner("Prepare 3/3: Synthesizing Edge-TTS voiceover & word timings")
        generate_voice.generate_voiceover(
            script_path=SCRIPT_JSON,
            audio_out_path=VO_MP3,
            timing_out_path=TIMING_JSON,
        )

        beat_count = len(script["beats"])
        beat_matrix = json.dumps(list(range(1, beat_count + 1)), separators=(",", ":"))

        with open(TIMING_JSON, "r", encoding="utf-8") as f:
            timing = json.load(f)
        t_beats = timing["beats"] if isinstance(timing, dict) else timing
        last_end = float(t_beats[-1]["end"]) if t_beats else 40.0
        total_dur = (
            float(timing.get("total_duration", last_end + 0.65))
            if isinstance(timing, dict)
            else last_end + 0.65
        )
        total_dur = max(total_dur, last_end + 0.4)
        total_frames = max(1, int(round(total_dur * RENDER_FPS)) + 1)
        chunk_matrix_list = compute_frame_chunk_matrix(
            total_frames,
            max_chunk_frames=MAX_CHUNK_FRAMES,
            max_chunks=MAX_PARALLEL_CHUNKS,
        )
        chunk_ids = json.dumps([int(c["id"]) for c in chunk_matrix_list], separators=(",", ":"))
        chunk_matrix = json.dumps(chunk_matrix_list, separators=(",", ":"))

        manifest = {
            "slot": run_slot,
            "fps": RENDER_FPS,
            "total_duration": total_dur,
            "total_frames": total_frames,
            "chunks": chunk_matrix_list,
        }
        with open(CHUNK_MANIFEST_JSON, "w", encoding="utf-8") as f:
            json.dump(manifest, f, indent=2)

        _write_github_outputs(
            {
                "run_slot": run_slot,
                "beat_count": str(beat_count),
                "beat_matrix": beat_matrix,
                "chunk_count": str(len(chunk_matrix_list)),
                "chunk_ids": chunk_ids,
                "chunk_matrix": chunk_matrix,
            }
        )
        print(
            f"[pipeline] Prepared {beat_count} beats ({total_frames} frames @ {RENDER_FPS}fps) -> "
            f"{len(chunk_matrix_list)} parallel chunks (<= {MAX_CHUNK_FRAMES}f/chunk, cap={MAX_PARALLEL_CHUNKS}) [slot={run_slot}]",
            flush=True,
        )
        return selection, beat_count
    except Exception:
        _safe_mark_failed(tracker, selection)
        raise


def _safe_mark_pending(tracker, selection) -> None:
    if selection is None:
        return
    try:
        tracker.mark_pending(selection)
    except Exception as sheet_exc:
        print(f"[pipeline] Warning: failed to reset sheet status to Pending: {sheet_exc}", file=sys.stderr)


def compute_frame_chunk_matrix(
    total_frames: int,
    max_chunk_frames: int = MAX_CHUNK_FRAMES,
    max_chunks: int = MAX_PARALLEL_CHUNKS,
) -> list[dict[str, int]]:
    """Partition [1, total_frames] evenly across up to `max_chunks` parallel runner chunks."""
    total_frames = max(1, int(total_frames))
    n_chunks = max(1, min(int(max_chunks), math.ceil(total_frames / max(1, int(max_chunk_frames)))))
    chunks: list[dict[str, int]] = []
    cur = 1
    for idx in range(n_chunks):
        rem_frames = total_frames - cur + 1
        rem_chunks = n_chunks - idx
        span = math.ceil(rem_frames / rem_chunks)
        end_f = min(total_frames, cur + span - 1)
        chunks.append({"id": idx + 1, "start_frame": cur, "end_frame": end_f})
        cur = end_f + 1
    return chunks


def _resolve_chunk_bounds_from_manifest(chunk_id: int) -> tuple[int, int] | None:
    if not os.path.isfile(CHUNK_MANIFEST_JSON):
        return None
    with open(CHUNK_MANIFEST_JSON, "r", encoding="utf-8") as f:
        manifest = json.load(f)
    for ch in manifest.get("chunks", []):
        if int(ch["id"]) == int(chunk_id):
            return int(ch["start_frame"]), int(ch["end_frame"])
    return None


def _valid_frame_numbers(frames_dir: str = FRAMES_DIR) -> set[int]:
    if not os.path.isdir(frames_dir):
        return set()
    valid: set[int] = set()
    for fn in os.listdir(frames_dir):
        if fn.startswith("f_") and fn.endswith(".png"):
            fp = os.path.join(frames_dir, fn)
            try:
                if os.path.getsize(fp) > 0:
                    valid.add(int(fn[2:-4]))
            except (OSError, ValueError):
                pass
    return valid


def _collect_frames_from_raw(raw_dir: str = CHUNKS_RAW_DIR, frames_dir: str = FRAMES_DIR) -> int:
    if not os.path.isdir(raw_dir):
        return 0
    os.makedirs(frames_dir, exist_ok=True)
    copied = 0
    for root, _, files in os.walk(raw_dir):
        for fn in files:
            if fn.startswith("f_") and fn.endswith(".png"):
                src = os.path.join(root, fn)
                dst = os.path.join(frames_dir, fn)
                try:
                    if os.path.getsize(src) > 0:
                        shutil.copyfile(src, dst)
                        copied += 1
                except OSError:
                    pass
    return copied


def _collapse_ranges(nums: list[int]) -> list[str]:
    if not nums:
        return []
    s = sorted(nums)
    spans: list[str] = []
    a = b = s[0]
    for x in s[1:]:
        if x == b + 1:
            b = x
        else:
            spans.append(f"{a}..{b}" if a != b else f"{a}")
            a = b = x
    spans.append(f"{a}..{b}" if a != b else f"{a}")
    return spans


def _run_blender_span(
    blender_bin: str,
    scene_script: str,
    start_frame: int | None = None,
    end_frame: int | None = None,
    start_beat: int | None = None,
    end_beat: int | None = None,
    beat_indices: str | None = None,
    log_path: str | None = None,
    engine_override: str | None = None,
) -> tuple[int, list[str]]:
    cmd = [
        blender_bin,
        "--background",
        "--factory-startup",
        "--python-exit-code",
        "1",
        "--python",
        scene_script,
    ]
    extra_args: list[str] = []
    if start_frame is not None:
        extra_args += ["--start-frame", str(start_frame)]
    if end_frame is not None:
        extra_args += ["--end-frame", str(end_frame)]
    if start_beat is not None:
        extra_args += ["--start-beat", str(start_beat)]
    if end_beat is not None:
        extra_args += ["--end-beat", str(end_beat)]
    if beat_indices:
        extra_args += ["--beat-indices", beat_indices]
    if extra_args:
        cmd += ["--", *extra_args]

    env = os.environ.copy()
    if engine_override:
        env["RENDER_ENGINE_OVERRIDE"] = engine_override
    effective_engine = (engine_override or env.get("RENDER_ENGINE_OVERRIDE", "")).strip().upper() or "BLENDER_EEVEE_NEXT"

    if effective_engine == "CYCLES":
        for xvar in (
            "DISPLAY",
            "WAYLAND_DISPLAY",
            "LIBGL_ALWAYS_SOFTWARE",
            "GALLIUM_DRIVER",
            "MESA_GL_VERSION_OVERRIDE",
            "MESA_GLSL_VERSION_OVERRIDE",
        ):
            env.pop(xvar, None)
    elif sys.platform.startswith("linux") and not env.get("DISPLAY") and shutil.which("xvfb-run"):
        cmd = ["xvfb-run", "-a", "-e", "/dev/stderr", "-s", "-screen 0 1280x720x24", *cmd]
        env.setdefault("LIBGL_ALWAYS_SOFTWARE", "1")
        env.setdefault("GALLIUM_DRIVER", "llvmpipe")

    print(f"[pipeline] Running: {' '.join(cmd)} (engine={effective_engine})", flush=True)
    tail_lines: list[str] = []
    log_f = None
    if log_path:
        os.makedirs(os.path.dirname(log_path) or ".", exist_ok=True)
        log_f = open(log_path, "a", encoding="utf-8", errors="replace")
        log_f.write(f"\n=== CMD: {' '.join(cmd)} | ENGINE={engine_override or 'auto'} ===\n")

    try:
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            bufsize=1,
            env=env,
        )
        assert proc.stdout is not None
        for line in proc.stdout:
            sys.stdout.write(line)
            sys.stdout.flush()
            if log_f is not None:
                log_f.write(line)
            stripped = line.rstrip()
            if stripped:
                tail_lines.append(stripped)
                if len(tail_lines) > 50:
                    tail_lines.pop(0)
        rc = int(proc.wait())
        if log_f is not None:
            log_f.write(f"=== EXIT CODE: {rc} ===\n")
        return rc, tail_lines
    finally:
        if log_f is not None:
            log_f.close()


def _log_frames_dir_summary(frames_dir: str = FRAMES_DIR) -> None:
    if not os.path.isdir(frames_dir):
        print(f"[chunks] Directory missing: {frames_dir}", flush=True)
        return
    entries = sorted(os.listdir(frames_dir))
    pngs = [fn for fn in entries if fn.startswith("f_") and fn.endswith(".png")]
    empty_pngs = [
        fn for fn in pngs if os.path.getsize(os.path.join(frames_dir, fn)) == 0
    ]
    sample = (
        f"{pngs[:3]} ... {pngs[-3:]}" if len(pngs) > 6 else str(pngs)
    )
    print(
        f"[chunks] Directory '{frames_dir}': total_entries={len(entries)}, "
        f"png_files={len(pngs)}, zero_byte={len(empty_pngs)}, sample={sample}",
        flush=True,
    )


def step_render_chunk(
    chunk_id: int | None = None,
    start_frame: int | None = None,
    end_frame: int | None = None,
    start_beat: int | None = None,
    end_beat: int | None = None,
    beat_indices: str | None = None,
) -> None:
    for req in (SCRIPT_JSON, TIMING_JSON):
        if not os.path.isfile(req):
            raise FileNotFoundError(f"Missing {req}; run '--mode prepare' first.")

    if chunk_id is None and os.getenv("CHUNK_ID", "").strip():
        chunk_id = int(os.getenv("CHUNK_ID", "").strip())

    if chunk_id is not None and start_frame is None and end_frame is None:
        bounds = _resolve_chunk_bounds_from_manifest(chunk_id)
        if bounds is None:
            print(
                f"[pipeline] Chunk {chunk_id} not present in {CHUNK_MANIFEST_JSON} (no work needed for this worker).",
                flush=True,
            )
            return
        start_frame, end_frame = bounds

    if start_frame is None and os.getenv("START_FRAME", "").strip():
        start_frame = int(os.getenv("START_FRAME", "").strip())
    if end_frame is None and os.getenv("END_FRAME", "").strip():
        end_frame = int(os.getenv("END_FRAME", "").strip())
    if start_beat is None and os.getenv("START_BEAT", "").strip():
        start_beat = int(os.getenv("START_BEAT", "").strip())
    if end_beat is None and os.getenv("END_BEAT", "").strip():
        end_beat = int(os.getenv("END_BEAT", "").strip())
    if beat_indices is None and os.getenv("BEAT_INDICES", "").strip():
        beat_indices = os.getenv("BEAT_INDICES", "").strip()

    if start_frame is not None or end_frame is not None:
        desc = f"chunk={chunk_id or 'custom'} frames={start_frame or 1}..{end_frame or 'end'}"
    elif beat_indices:
        desc = f"beats={beat_indices}"
    elif start_beat or end_beat:
        desc = f"beats={start_beat or 1}..{end_beat or 'end'}"
    else:
        desc = "all beats"
    run_slot = _get_run_slot()
    _banner(f"Render Chunk [{run_slot}]: Blender 3D ({desc})")

    os.makedirs(FRAMES_DIR, exist_ok=True)
    os.makedirs(LOGS_DIR, exist_ok=True)

    chunk_tag = (
        str(chunk_id)
        if chunk_id is not None
        else (
            os.getenv("CHUNK_ID", "").strip()
            or os.getenv("CHUNK_INDEX", "").strip()
            or (f"{start_frame}_{end_frame}" if (start_frame is not None and end_frame is not None) else "full")
        )
    )
    log_path = os.path.join(LOGS_DIR, f"chunk_{run_slot}_{chunk_tag}.log")

    blender_bin = _find_blender()
    scene_script = os.path.join("scripts", "build_scene.py")
    explicit_engine = os.getenv("RENDER_ENGINE_OVERRIDE", "").strip().upper()
    active_engine = explicit_engine or None

    rc, tail = _run_blender_span(
        blender_bin,
        scene_script,
        start_frame=start_frame,
        end_frame=end_frame,
        start_beat=start_beat,
        end_beat=end_beat,
        beat_indices=beat_indices,
        log_path=log_path,
        engine_override=active_engine,
    )

    expected = (
        list(range(start_frame, end_frame + 1))
        if (start_frame is not None and end_frame is not None)
        else []
    )
    present = _valid_frame_numbers(FRAMES_DIR)
    produced_in_span = [f for f in expected if f in present] if expected else sorted(present)

    if rc != 0 and not produced_in_span and not explicit_engine:
        print(
            f"[pipeline][WARN] Primary render engine failed (rc={rc}) with 0 frames rendered ({desc}). "
            "Falling back cleanly to CPU CYCLES (true 3D PBR raytracing without OpenGL dependency)...",
            flush=True,
        )
        active_engine = "CYCLES"
        rc, tail = _run_blender_span(
            blender_bin,
            scene_script,
            start_frame=start_frame,
            end_frame=end_frame,
            start_beat=start_beat,
            end_beat=end_beat,
            beat_indices=beat_indices,
            log_path=log_path,
            engine_override=active_engine,
        )
        present = _valid_frame_numbers(FRAMES_DIR)
        produced_in_span = [f for f in expected if f in present] if expected else sorted(present)

    if expected:
        missing = [f for f in expected if f not in present]
        if missing and (rc != 0 or len(missing) < len(expected)):
            r0, r1 = missing[0], missing[-1]
            print(
                f"[pipeline] Chunk {desc} missing {len(missing)}/{len(expected)} frame(s) "
                f"({_collapse_ranges(missing)}); running 1 recovery pass ({r0}..{r1})...",
                flush=True,
            )
            rc, tail = _run_blender_span(
                blender_bin,
                scene_script,
                start_frame=r0,
                end_frame=r1,
                log_path=log_path,
                engine_override=active_engine,
            )
            present = _valid_frame_numbers(FRAMES_DIR)
            missing = [f for f in expected if f not in present]
        if missing:
            _log_frames_dir_summary(FRAMES_DIR)
            print("[pipeline][ERROR] Last Blender log lines:\n" + "\n".join(tail[-25:]), file=sys.stderr, flush=True)
            raise RuntimeError(
                f"Render chunk failed ({desc}, blender_exit={rc}, engine={active_engine or 'EEVEE_NEXT'}): "
                f"produced {len(expected) - len(missing)}/{len(expected)} frames; missing={_collapse_ranges(missing)}"
            )
        if rc != 0:
            print(
                f"[pipeline] Warning: Blender exited {rc} after writing all {len(expected)} expected frames.",
                flush=True,
            )
        print(
            f"[pipeline] Chunk complete: {len(expected)}/{len(expected)} PNG frames ({desc}, engine={active_engine or 'EEVEE_NEXT'})",
            flush=True,
        )
        return

    rendered = sorted(present)
    if rc != 0 or not rendered:
        _log_frames_dir_summary(FRAMES_DIR)
        print("[pipeline][ERROR] Last Blender log lines:\n" + "\n".join(tail[-25:]), file=sys.stderr, flush=True)
        raise RuntimeError(
            f"Render chunk failed ({desc}, blender_exit={rc}): {len(rendered)} PNG frames in {FRAMES_DIR}"
        )
    print(f"[pipeline] Chunk complete: {len(rendered)} PNG frames in {FRAMES_DIR}", flush=True)


def inspect_rendered_chunks(
    manifest_path: str | None = None,
    frames_dir: str | None = None,
) -> dict[str, object]:
    """Compare downloaded output/frames/ against data/chunk_manifest.json and report coverage."""
    manifest_path = manifest_path or CHUNK_MANIFEST_JSON
    frames_dir = frames_dir or FRAMES_DIR
    present = _valid_frame_numbers(frames_dir)
    if os.path.isfile(manifest_path):
        with open(manifest_path, "r", encoding="utf-8") as f:
            manifest = json.load(f)
        total_frames = int(manifest.get("total_frames", max(present, default=0)))
        chunks = manifest.get("chunks", [])
    else:
        total_frames = max(present, default=0)
        chunks = [{"id": 1, "start_frame": 1, "end_frame": total_frames}] if total_frames else []

    expected = list(range(1, total_frames + 1)) if total_frames > 0 else []
    missing_all = [f for f in expected if f not in present]
    complete_ids: list[int] = []
    partial_reports: list[str] = []
    failed_reports: list[str] = []

    for ch in chunks:
        cid = int(ch["id"])
        s0, s1 = int(ch["start_frame"]), int(ch["end_frame"])
        span = list(range(s0, s1 + 1))
        ch_missing = [f for f in span if f not in present]
        if not ch_missing:
            complete_ids.append(cid)
        elif len(ch_missing) == len(span):
            failed_reports.append(f"Chunk {cid} (frames {s0}..{s1}): 0/{len(span)} frames [MISSING]")
        else:
            partial_reports.append(
                f"Chunk {cid} (frames {s0}..{s1}): {len(span) - len(ch_missing)}/{len(span)} frames "
                f"(missing {_collapse_ranges(ch_missing)})"
            )

    return {
        "total_frames": total_frames,
        "present_count": len([f for f in expected if f in present]),
        "present_set": present,
        "missing_frames": missing_all,
        "chunk_count": len(chunks),
        "complete_chunks": complete_ids,
        "partial_reports": partial_reports,
        "failed_reports": failed_reports,
    }


def _repair_tiny_frame_gaps(frames_dir: str, total_frames: int, max_repair_frames: int = 3) -> list[int]:
    """Repair <=3 isolated missing edge/boundary frames by copying nearest valid neighbor."""
    present = _valid_frame_numbers(frames_dir)
    missing = [f for f in range(1, total_frames + 1) if f not in present]
    if not missing or len(missing) > max_repair_frames or not present:
        return missing

    sorted_present = sorted(present)
    repaired: list[int] = []
    for mf in missing:
        nearest = min(sorted_present, key=lambda pf: (abs(pf - mf), -pf if pf < mf else pf))
        src = os.path.join(frames_dir, f"f_{nearest:04d}.png")
        dst = os.path.join(frames_dir, f"f_{mf:04d}.png")
        shutil.copyfile(src, dst)
        repaired.append(mf)
    print(f"[chunks] Repaired {len(repaired)} tiny boundary frame gap(s) in {frames_dir}: {repaired}", flush=True)
    return []


def step_check_chunks(dry_run: bool) -> None:
    import sheets_client

    _banner("Inspecting downloaded chunk frames against manifest")
    if os.path.isdir(CHUNKS_RAW_DIR):
        copied = _collect_frames_from_raw(CHUNKS_RAW_DIR, FRAMES_DIR)
        print(f"[chunks] Synced {copied} PNG frame(s) from '{CHUNKS_RAW_DIR}' into '{FRAMES_DIR}'.", flush=True)

    _log_frames_dir_summary(FRAMES_DIR)
    report = inspect_rendered_chunks(CHUNK_MANIFEST_JSON, FRAMES_DIR)
    total_f = int(report["total_frames"])
    present_c = int(report["present_count"])
    missing = list(report["missing_frames"])  # type: ignore[arg-type]
    chunk_c = int(report["chunk_count"])
    complete_c = len(report["complete_chunks"])  # type: ignore[arg-type]
    partial = list(report["partial_reports"])  # type: ignore[arg-type]
    failed = list(report["failed_reports"])  # type: ignore[arg-type]
    matrix_result = os.getenv("MATRIX_RESULT", "").strip().lower()

    print(
        f"[chunks] Coverage: {present_c}/{total_f} frames present across "
        f"{complete_c}/{chunk_c} complete chunks (matrix_result={matrix_result or 'unknown'})",
        flush=True,
    )
    for line in partial + failed:
        print(f"[chunks]   - {line}", flush=True)

    if total_f > 0 and missing and len(missing) <= 3 and not failed and present_c >= max(10, total_f - 3):
        missing = _repair_tiny_frame_gaps(FRAMES_DIR, total_f, max_repair_frames=3)

    if total_f > 0 and not missing:
        print(f"[chunks] Verified all {total_f} frames ready for 60fps assembly.", flush=True)
        return

    if os.path.isdir(LOGS_DIR):
        log_files = sorted(fn for fn in os.listdir(LOGS_DIR) if fn.endswith(".log"))
        print(f"[chunks] Found {len(log_files)} chunk log file(s) in {LOGS_DIR}. Printing failure excerpts:", flush=True)
        for lf in log_files[:4]:
            lp = os.path.join(LOGS_DIR, lf)
            try:
                with open(lp, "r", encoding="utf-8", errors="replace") as f:
                    lines = [ln.rstrip() for ln in f.readlines()]
                print(f"--- {lf} (last 25 lines) ---", flush=True)
                for ln in lines[-25:]:
                    print(f"  {ln}", flush=True)
            except Exception as exc:
                print(f"[chunks] Could not read {lp}: {exc}", flush=True)
    else:
        print(f"[chunks] Directory missing: {LOGS_DIR} (workers exited before writing Blender logs)", flush=True)

    tracker = sheets_client.SheetsClient(dry_run=dry_run)
    selection = _load_saved_selection()
    reset_on_retry = os.getenv("RESET_ON_RETRY", "").strip().lower() == "true"

    if dry_run:
        print("[chunks] DRY_RUN=true -> resetting/keeping row Status='Pending' (never marked Failed).", flush=True)
        _safe_mark_pending(tracker, selection)
    elif matrix_result == "cancelled" or reset_on_retry:
        print(
            f"[chunks] Non-fatal/retryable chunk abort (matrix_result={matrix_result}) -> resetting sheet Status to 'Pending'.",
            flush=True,
        )
        _safe_mark_pending(tracker, selection)
    else:
        print("[chunks] Genuine render chunk failure detected -> marking sheet Status as 'Failed'.", flush=True)
        _safe_mark_failed(tracker, selection)

    missing_desc = _collapse_ranges(missing) if missing else ["none"]
    raise RuntimeError(
        f"Chunk frame verification failed: {present_c}/{total_f} frames present; "
        f"missing frames={missing_desc}; failed_chunks={len(failed)}; partial_chunks={len(partial)}"
    )


def step_assemble(dry_run: bool, selection=None) -> None:
    import assemble_video
    import sheets_client
    import upload_youtube

    tracker = sheets_client.SheetsClient(dry_run=dry_run)
    if selection is None:
        selection = _load_saved_selection()

    try:
        render_fps = RENDER_FPS
        if os.path.isfile(CHUNK_MANIFEST_JSON):
            try:
                with open(CHUNK_MANIFEST_JSON, "r", encoding="utf-8") as mf:
                    render_fps = int(json.load(mf).get("fps", RENDER_FPS))
            except Exception:
                render_fps = RENDER_FPS
        _banner(f"Assemble 1/2: Stitching {render_fps}fps frames, interpolating 60fps, upscaling 1080x1920 & burning captions")
        assemble_video.assemble_video(
            frames_dir=FRAMES_DIR,
            vo_path=VO_MP3,
            script_path=SCRIPT_JSON,
            timing_path=TIMING_JSON,
            output_path=FINAL_MP4,
            thumbnail_path=THUMB_JPG,
            input_fps=render_fps,
            output_fps=60,
        )
        if not os.path.isfile(FINAL_MP4) or os.path.getsize(FINAL_MP4) < 10_000:
            raise RuntimeError(f"Final video assembly failed: {FINAL_MP4}")
        if not os.path.isfile(THUMB_JPG):
            raise RuntimeError(f"Thumbnail missing after assembly: {THUMB_JPG}")

        _banner("Assemble 2/2: Uploading Short & updating Google Sheet")
        video_url = upload_youtube.upload_short(
            video_path=FINAL_MP4,
            script_path=SCRIPT_JSON,
            thumbnail_path=THUMB_JPG,
        )
        if video_url and selection is not None:
            tracker.mark_published(selection, video_url)

        if os.getenv("KEEP_FRAMES", "").lower() != "true":
            shutil.rmtree(FRAMES_DIR, ignore_errors=True)
    except Exception:
        _safe_mark_failed(tracker, selection)
        raise


def main() -> None:
    os.chdir(REPO_ROOT)
    load_dotenv()

    ap = argparse.ArgumentParser(description="Normal Things 3D YouTube Shorts pipeline orchestrator")
    ap.add_argument(
        "--mode",
        choices=("full", "prepare", "render-chunk", "check-chunks", "assemble", "mark-failed", "mark-pending"),
        default=os.getenv("PIPELINE_MODE", "full").strip() or "full",
    )
    ap.add_argument("--chunk-id", type=int, default=None)
    ap.add_argument("--start-frame", type=int, default=None)
    ap.add_argument("--end-frame", type=int, default=None)
    ap.add_argument("--start-beat", type=int, default=None)
    ap.add_argument("--end-beat", type=int, default=None)
    ap.add_argument("--beat-indices", type=str, default=None)
    args = ap.parse_args()

    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    privacy = os.getenv("PRIVACY_STATUS", "public").strip().lower() or "public"
    run_slot = _get_run_slot()
    print(
        f"[pipeline] Slot={run_slot} | Mode={args.mode} | DRY_RUN={dry_run} | PRIVACY_STATUS={privacy}",
        flush=True,
    )

    t0 = time.monotonic()
    try:
        if args.mode == "prepare":
            step_prepare(dry_run)
        elif args.mode == "render-chunk":
            step_render_chunk(
                chunk_id=args.chunk_id,
                start_frame=args.start_frame,
                end_frame=args.end_frame,
                start_beat=args.start_beat,
                end_beat=args.end_beat,
                beat_indices=args.beat_indices,
            )
        elif args.mode == "check-chunks":
            step_check_chunks(dry_run)
        elif args.mode == "assemble":
            step_assemble(dry_run)
        elif args.mode == "mark-failed":
            import sheets_client

            tracker = sheets_client.SheetsClient(dry_run=dry_run)
            selection = _load_saved_selection()
            matrix_result = os.getenv("MATRIX_RESULT", "").strip().lower()
            if dry_run or matrix_result == "cancelled":
                _safe_mark_pending(tracker, selection)
            else:
                _safe_mark_failed(tracker, selection)
        elif args.mode == "mark-pending":
            import sheets_client

            tracker = sheets_client.SheetsClient(dry_run=dry_run)
            selection = _load_saved_selection()
            _safe_mark_pending(tracker, selection)
        else:
            selection, _ = step_prepare(dry_run)
            step_render_chunk(
                chunk_id=args.chunk_id,
                start_frame=args.start_frame,
                end_frame=args.end_frame,
                start_beat=args.start_beat,
                end_beat=args.end_beat,
                beat_indices=args.beat_indices,
            )
            step_assemble(dry_run, selection=selection)

        elapsed = time.monotonic() - t0
        print(f"\n[pipeline] {args.mode.upper()} SUCCESS in {elapsed:.1f}s", flush=True)
    except Exception as exc:
        print(f"\n[pipeline] FAILED: {exc}", file=sys.stderr, flush=True)
        traceback.print_exc()
        sys.exit(1)


if __name__ == "__main__":
    main()
