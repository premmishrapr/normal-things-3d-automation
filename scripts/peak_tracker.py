"""Daily YouTube peak-hour analyzer, smart publishAt scheduler & Google Sheets tracker.

Analyzes recent uploads on the authenticated channel via YouTube Data API v3
(`publishedAt` UTC hour vs age-weighted view/engagement velocity), decides the
best peak UTC hour for the current slot (`slot1_0900est` or `slot2_1700est`),
schedules future peak hours via YouTube native `publishAt` when >= 15 min ahead,
and logs daily metrics into the Google Sheets 'Peak Tracker' tab (only when DRY_RUN != 'true').
"""
from __future__ import annotations

import json
import os
from datetime import datetime, timedelta, timezone
from typing import Any

# Target US-wide baseline peak hours in UTC paired with -35m pre-shifted GitHub cron windows:
# - Slot 1 (US Midday/Lunch): 17:00 UTC (12:00 PM EST / 9:00 AM PST | 1:00 PM EDT / 10:00 AM PDT) -> cron 25 16 * * *
# - Slot 2 (US Prime Evening): 00:00 UTC (7:00 PM EST / 4:00 PM PST  | 8:00 PM EDT / 5:00 PM PDT)  -> cron 25 23 * * *
SLOT_CONFIG: dict[str, dict[str, Any]] = {
    "slot1_us_midday": {
        "baseline_utc_hour": 17,
        "candidate_hours": (16, 17, 18, 19),
        "current_cron_hour": 16,
        "current_cron_minute": 25,
    },
    "slot2_us_evening": {
        "baseline_utc_hour": 0,
        "candidate_hours": (22, 23, 0, 1, 2),
        "current_cron_hour": 23,
        "current_cron_minute": 25,
    },
}
SLOT_ALIASES: dict[str, str] = {
    "slot1_0900est": "slot1_us_midday",
    "slot2_1700est": "slot2_us_evening",
}
DEFAULT_SLOT = "slot2_us_evening"
PEAK_REPORT_JSON = os.path.join("data", "peak_report.json")
PEAK_SHEET_TAB = "Peak Tracker"
IMPROVEMENT_THRESHOLD = 1.15  # Candidate hour must beat baseline by >= 15% with >= 2 samples
MIN_PUBLISH_AT_LEAD_MIN = 15.0
MAX_PUBLISH_AT_LEAD_MIN = 180.0


def _parse_yt_iso(ts: str) -> datetime | None:
    if not ts:
        return None
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone(timezone.utc)
    except ValueError:
        return None


def _utc_to_us_label(utc_hour: int) -> str:
    est_h = (utc_hour - 5) % 24
    pst_h = (utc_hour - 8) % 24
    return f"{utc_hour:02d}:00 UTC ({est_h:02d}:00 EST / {pst_h:02d}:00 PST)"


def format_recommended_cron(peak_utc_hour: int, lead_minutes: int = 35) -> str:
    """Compute cron triggering `lead_minutes` ahead of `peak_utc_hour:00` for render time."""
    total_min = ((int(peak_utc_hour) % 24) * 60) - lead_minutes
    if total_min < 0:
        total_min += 1440
    cron_h = (total_min // 60) % 24
    cron_m = total_min % 60
    return f"{cron_m} {cron_h} * * *"


def fetch_channel_hourly_metrics(
    youtube: Any,
    max_videos: int = 50,
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Collect hourly view & engagement velocity from recent channel uploads."""
    now = now_utc or datetime.now(timezone.utc)
    hourly_buckets: dict[int, list[dict[str, Any]]] = {}

    if youtube is None:
        return {"analyzed_videos": 0, "hourly_stats": {}}

    try:
        ch_resp = youtube.channels().list(part="contentDetails,snippet", mine=True).execute()
        items = ch_resp.get("items", [])
        if not items:
            return {"analyzed_videos": 0, "hourly_stats": {}}
        uploads_id = (
            items[0]
            .get("contentDetails", {})
            .get("relatedPlaylists", {})
            .get("uploads", "")
        )
        if not uploads_id:
            return {"analyzed_videos": 0, "hourly_stats": {}}

        pl_resp = (
            youtube.playlistItems()
            .list(part="contentDetails,snippet", playlistId=uploads_id, maxResults=min(50, max_videos))
            .execute()
        )
        video_ids = [
            it.get("contentDetails", {}).get("videoId", "")
            for it in pl_resp.get("items", [])
            if it.get("contentDetails", {}).get("videoId")
        ]
        if not video_ids:
            return {"analyzed_videos": 0, "hourly_stats": {}}

        v_resp = (
            youtube.videos()
            .list(part="snippet,statistics", id=",".join(video_ids[:50]))
            .execute()
        )
    except Exception as exc:
        print(f"[peak] Warning: YouTube metrics lookup skipped ({exc})", flush=True)
        return {"analyzed_videos": 0, "hourly_stats": {}}

    analyzed = 0
    for vid in v_resp.get("items", []):
        snip = vid.get("snippet", {})
        stats = vid.get("statistics", {})
        pub_dt = _parse_yt_iso(str(snip.get("publishedAt", "")))
        if pub_dt is None:
            continue
        views = int(stats.get("viewCount", 0) or 0)
        likes = int(stats.get("likeCount", 0) or 0)
        comments = int(stats.get("commentCount", 0) or 0)
        age_hours = max(1.0, (now - pub_dt).total_seconds() / 3600.0)
        velocity = (views + (8.0 * likes) + (15.0 * comments)) / (age_hours ** 0.7)
        hourly_buckets.setdefault(pub_dt.hour, []).append(
            {"views": views, "likes": likes, "comments": comments, "velocity": velocity}
        )
        analyzed += 1

    hourly_stats: dict[int, dict[str, Any]] = {}
    for hour, rows in sorted(hourly_buckets.items()):
        cnt = len(rows)
        avg_views = round(sum(r["views"] for r in rows) / cnt, 1)
        avg_vel = round(sum(r["velocity"] for r in rows) / cnt, 2)
        hourly_stats[hour] = {
            "count": cnt,
            "avg_views": avg_views,
            "avg_velocity": avg_vel,
        }

    return {"analyzed_videos": analyzed, "hourly_stats": hourly_stats}


def choose_slot_peak_hour(
    hourly_stats: dict[int, dict[str, Any]],
    run_slot: str,
) -> dict[str, Any]:
    """Pick optimal peak UTC hour for the current slot without thrashing on 1-video noise."""
    resolved_slot = SLOT_ALIASES.get(run_slot, run_slot)
    if resolved_slot not in SLOT_CONFIG:
        resolved_slot = DEFAULT_SLOT
    cfg = SLOT_CONFIG[resolved_slot]
    baseline_h = int(cfg["baseline_utc_hour"])
    candidates: tuple[int, ...] = tuple(cfg["candidate_hours"])
    base_entry = hourly_stats.get(baseline_h, {})
    base_count = int(base_entry.get("count", 0) or 0)
    base_vel = float(base_entry.get("avg_velocity", 0.0) or 0.0)

    best_hour = baseline_h
    best_vel = base_vel
    reason = f"Baseline peak {_utc_to_us_label(baseline_h)} retained"

    for h in candidates:
        st = hourly_stats.get(h)
        if not st or int(st.get("count", 0)) < 2:
            continue
        vel = float(st.get("avg_velocity", 0.0))
        if base_count < 2 and vel > best_vel:
            best_hour = h
            best_vel = vel
            reason = f"Hour {h:02d}:00 UTC selected ({st['count']} samples, avg_vel={vel})"
        elif base_vel > 0 and vel >= base_vel * IMPROVEMENT_THRESHOLD and vel > best_vel:
            best_hour = h
            best_vel = vel
            pct = int(round(((vel / base_vel) - 1.0) * 100))
            reason = f"Shifted peak to {h:02d}:00 UTC (+{pct}% higher velocity vs {baseline_h:02d}:00 UTC)"

    top_global_hour = None
    top_global_vel = -1.0
    for h, st in hourly_stats.items():
        if int(st.get("count", 0)) >= 2 and float(st.get("avg_velocity", 0.0)) > top_global_vel:
            top_global_vel = float(st["avg_velocity"])
            top_global_hour = h

    rec_cron = format_recommended_cron(best_hour, lead_minutes=35)
    current_cron = f"{cfg['current_cron_minute']} {cfg['current_cron_hour']} * * *"
    return {
        "slot": resolved_slot,
        "baseline_utc_hour": baseline_h,
        "selected_utc_hour": best_hour,
        "selected_label": _utc_to_us_label(best_hour),
        "selected_velocity": round(best_vel, 2),
        "top_global_hour": top_global_hour,
        "recommended_cron": rec_cron,
        "cron_matches_peak": rec_cron == current_cron,
        "reason": reason,
    }


def compute_publish_schedule(
    target_utc_hour: int,
    privacy_status: str = "public",
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Use YouTube publishAt when target peak is 15..180 min ahead; else publish immediately."""
    now = now_utc or datetime.now(timezone.utc)
    if privacy_status != "public":
        return {
            "upload_privacy": privacy_status,
            "publish_at": None,
            "mode": f"immediate_{privacy_status}",
            "delta_min": 0.0,
        }

    anchor = now.replace(hour=int(target_utc_hour) % 24, minute=0, second=0, microsecond=0)
    candidates = [anchor - timedelta(days=1), anchor, anchor + timedelta(days=1)]
    nearest = min(candidates, key=lambda dt: abs((dt - now).total_seconds()))
    delta_min = (nearest - now).total_seconds() / 60.0

    if MIN_PUBLISH_AT_LEAD_MIN <= delta_min <= MAX_PUBLISH_AT_LEAD_MIN:
        return {
            "upload_privacy": "private",
            "publish_at": nearest.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "mode": "scheduled_publish_at",
            "delta_min": round(delta_min, 1),
        }

    return {
        "upload_privacy": "public",
        "publish_at": None,
        "mode": "immediate_public",
        "delta_min": round(delta_min, 1),
    }


def record_peak_report(
    report: dict[str, Any],
    video_url: str | None = None,
    dry_run: bool = False,
    report_path: str = PEAK_REPORT_JSON,
) -> None:
    """Persist data/peak_report.json, write Actions summary, and log to 'Peak Tracker' sheet when live."""
    full_report = dict(report)
    if video_url:
        full_report["video_url"] = video_url

    os.makedirs(os.path.dirname(report_path) or ".", exist_ok=True)
    with open(report_path, "w", encoding="utf-8") as f:
        json.dump(full_report, f, indent=2)

    rec = full_report.get("recommendation", {})
    sched = full_report.get("schedule", {})
    print(
        f"[peak] Slot={rec.get('slot')} | Analyzed={full_report.get('analyzed_videos', 0)} videos | "
        f"Selected Peak={rec.get('selected_label')} | Publish={sched.get('mode')} "
        f"(publishAt={sched.get('publish_at') or 'now'}) | {rec.get('reason')}",
        flush=True,
    )
    if not rec.get("cron_matches_peak", True):
        print(
            f"[peak] CRON UPDATE ADVISED: Set workflow schedule for {rec.get('slot')} to "
            f"'{rec.get('recommended_cron')}' so renders finish right before winning peak hour.",
            flush=True,
        )

    summary_file = os.getenv("GITHUB_STEP_SUMMARY", "").strip()
    if summary_file:
        try:
            with open(summary_file, "a", encoding="utf-8") as sf:
                sf.write(
                    "\n### Daily Peak Hour Tracker\n"
                    f"- **Slot**: `{rec.get('slot')}`\n"
                    f"- **Analyzed Channel Videos**: {full_report.get('analyzed_videos', 0)}\n"
                    f"- **Selected Peak**: {rec.get('selected_label')}\n"
                    f"- **Publish Mode**: `{sched.get('mode')}` (`{sched.get('publish_at') or 'immediate'}`)\n"
                    f"- **Recommended Pre-Render Cron**: `{rec.get('recommended_cron')}`\n"
                    f"- **Reason**: {rec.get('reason')}\n"
                )
        except OSError:
            pass

    if dry_run:
        print("[peak] DRY_RUN=true -> skipping 'Peak Tracker' Google Sheet update.", flush=True)
        return

    sheet_id = os.getenv("SHORTS_SHEET_ID", "").strip()
    has_sa = bool(os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip())
    if not sheet_id or not has_sa:
        return

    try:
        import sheets_client

        info = sheets_client._load_service_account_info()
        creds = sheets_client.Credentials.from_service_account_info(info, scopes=sheets_client.SCOPES)
        client = sheets_client.gspread.authorize(creds)
        ss = client.open_by_key(sheet_id)

        headers = [
            "Date UTC",
            "Slot",
            "Analyzed Videos",
            "Selected Peak",
            "Publish Mode",
            "Scheduled publishAt",
            "Peak Velocity",
            "Recommended Cron",
            "Hourly Stats",
            "Video URL",
        ]
        try:
            ws = ss.worksheet(PEAK_SHEET_TAB)
        except sheets_client.gspread.WorksheetNotFound:
            ws = ss.add_worksheet(title=PEAK_SHEET_TAB, rows=200, cols=len(headers))
            ws.append_row(headers, value_input_option="USER_ENTERED")

        hourly_compact = ", ".join(
            f"{int(h):02d}h:{st['avg_views']}v(n={st['count']})"
            for h, st in sorted(full_report.get("hourly_stats", {}).items(), key=lambda kv: int(kv[0]))
        )[:450]

        ws.append_row(
            [
                datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M"),
                str(rec.get("slot", "")),
                int(full_report.get("analyzed_videos", 0)),
                str(rec.get("selected_label", "")),
                str(sched.get("mode", "")),
                str(sched.get("publish_at") or "immediate"),
                str(rec.get("selected_velocity", 0)),
                str(rec.get("recommended_cron", "")),
                hourly_compact or "insufficient_history",
                str(video_url or ""),
            ],
            value_input_option="USER_ENTERED",
        )
        print(f"[peak] Logged daily peak metrics to Google Sheet tab '{PEAK_SHEET_TAB}'.", flush=True)
    except Exception as exc:
        safe_msg = str(exc)
        if len(sheet_id) >= 6:
            safe_msg = safe_msg.replace(sheet_id, "[REDACTED_SHEET_ID]")
        print(f"[peak] Warning: could not log to '{PEAK_SHEET_TAB}' sheet tab ({safe_msg})", flush=True)


def plan_peak_publish(
    youtube: Any,
    run_slot: str = DEFAULT_SLOT,
    privacy_status: str = "public",
    now_utc: datetime | None = None,
) -> dict[str, Any]:
    """Analyze channel hourly stats and compute optimal immediate vs publishAt upload plan."""
    now = now_utc or datetime.now(timezone.utc)
    metrics = fetch_channel_hourly_metrics(youtube, max_videos=50, now_utc=now)
    rec = choose_slot_peak_hour(metrics["hourly_stats"], run_slot)
    schedule = compute_publish_schedule(
        int(rec["selected_utc_hour"]),
        privacy_status=privacy_status,
        now_utc=now,
    )
    return {
        "analyzed_at_utc": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "analyzed_videos": metrics["analyzed_videos"],
        "hourly_stats": {str(k): v for k, v in metrics["hourly_stats"].items()},
        "recommendation": rec,
        "schedule": schedule,
    }
