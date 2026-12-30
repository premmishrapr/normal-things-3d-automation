# Path: scripts/analyze_and_learn.py
"""Zero/low-token analytics pull, deterministic classification, self-learning,
and automatic Google Sheet topic-queue replenisher for Normal Things 3D.

Usage:
  python scripts/analyze_and_learn.py
  python scripts/analyze_and_learn.py --dry-run
  python scripts/analyze_and_learn.py --dry-run --mock
  python scripts/analyze_and_learn.py --refill-if-below 5
"""
from __future__ import annotations

import argparse
import datetime as dt
import difflib
import json
import os
import random
import re
import statistics
import sys
import tempfile
import time
import traceback
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(Path(__file__).resolve().parent) not in sys.path:
    sys.path.insert(0, str(Path(__file__).resolve().parent))

LEARNINGS_PATH = REPO_ROOT / "data" / "learnings.json"
SKILL_PATH = REPO_ROOT / ".antigravity" / "normal_thing_skill.md"
PUBLISHED_JSON_CANDIDATES = (
    REPO_ROOT / "published.json",
    REPO_ROOT / "data" / "published.json",
)

MIN_QUEUE_THRESHOLD = 10
REFILL_BATCH_SIZE = 15
NORMAL_BATCH_SIZE = 5
MAX_ACTIVE_RULES = 12
MAX_RECENT_MISTAKES = 5
MIN_AGE_HOURS = 48
HTTP_TIMEOUT_SEC = 30
MAX_RETRIES = 3

DEFAULT_BRAIN_MODELS = ["gemini-2.5-flash", "gemini-2.5-flash-lite"]
DEFAULT_SHEET_TAB = "Shorts Topics"
DEFAULT_ANALYTICS_TAB = "Analytics"
DEFAULT_CHANNEL_NAME = "Normal Things 3D"

ANALYTICS_HEADERS = [
    "Video ID",
    "Title",
    "Published At",
    "Duration (s)",
    "Views",
    "Likes",
    "Comments",
    "Avg View Duration (s)",
    "Avg View %",
    "Subscribers Gained",
    "Classification",
    "Analyzed At",
]

TOPIC_COLUMN_MAP = {
    "sr": "Sr. No.",
    "topic": "Topic / Everyday Object",
    "starting_problem": "Starting Problem",
    "absurd_escalation": "Absurd 3D Escalation",
    "ironic_punchline": "Ironic Punchline",
    "status": "Status",
    "video_url": "Video URL",
    "published_date": "Published Date",
}

_ISO_DURATION_RE = re.compile(
    r"^P(?:(?P<days>\d+)D)?(?:T(?:(?P<hours>\d+)H)?(?:(?P<minutes>\d+)M)?(?:(?P<seconds>\d+)S)?)?$"
)
_STOPWORDS = frozenset({"a", "an", "the", "my", "our", "your", "this", "that", "for", "with", "on", "in"})


# ---------------------------------------------------------------------------
# Environment loading & secret redaction
# ---------------------------------------------------------------------------
def load_env_stdlib(env_path: Path | None = None) -> None:
    """Load key=value pairs from .env using stdlib only without overriding set vars."""
    target = env_path or (REPO_ROOT / ".env")
    if not target.is_file():
        return
    try:
        lines = target.read_text(encoding="utf-8", errors="ignore").splitlines()
    except OSError:
        return
    for raw in lines:
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        if line.startswith("export "):
            line = line[7:].strip()
        key, val = line.split("=", 1)
        key = key.strip()
        val = val.strip()
        if len(val) >= 2 and val[0] == val[-1] and val[0] in ('"', "'"):
            val = val[1:-1]
        if key and key not in os.environ:
            os.environ[key] = val


def _env_first(*names: str, default: str = "") -> str:
    for name in names:
        val = os.getenv(name, "").strip()
        if val:
            return val
    return default


def _collect_sensitive_values() -> list[str]:
    vals: list[str] = []
    for name in (
        "GEMINI_API_KEY",
        "YOUTUBE_CLIENT_ID",
        "YOUTUBE_CLIENT_SECRET",
        "YOUTUBE_REFRESH_TOKEN",
        "GOOGLE_CLIENT_ID",
        "GOOGLE_CLIENT_SECRET",
        "GOOGLE_REFRESH_TOKEN",
        "GOOGLE_SHEET_ID",
        "SHORTS_SHEET_ID",
        "GOOGLE_SERVICE_ACCOUNT_JSON",
    ):
        v = os.getenv(name, "").strip()
        if v and len(v) >= 8:
            vals.append(v)
    return vals


def redact_secrets(text: str) -> str:
    """Scrub secret strings and credential patterns from log output."""
    out = str(text or "")
    for val in _collect_sensitive_values():
        if val in out:
            out = out.replace(val, "[REDACTED]")
    out = re.sub(r"AIza[0-9A-Za-z\-_]{16,}", "[REDACTED_API_KEY]", out)
    out = re.sub(r"GOCSPX-[0-9A-Za-z\-_]{12,}", "[REDACTED_CLIENT_SECRET]", out)
    out = re.sub(r"1//[0-9A-Za-z\-_]{16,}", "[REDACTED_REFRESH_TOKEN]", out)
    out = re.sub(r"ya29\.[0-9A-Za-z\-_\.]{16,}", "[REDACTED_ACCESS_TOKEN]", out)
    return out


def _log(msg: str) -> None:
    print(f"[self-learn] {redact_secrets(msg)}", flush=True)


# ---------------------------------------------------------------------------
# Retries & API Client Builders (30s HTTP timeout)
# ---------------------------------------------------------------------------
def _extract_http_status(exc: Exception) -> int | None:
    resp = getattr(exc, "resp", None)
    if resp is not None:
        status = getattr(resp, "status", None)
        if status is not None:
            return int(status)
    code = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if isinstance(code, int):
        return code
    m = re.search(r"\b(400|401|403|404|429|500|502|503|504)\b", str(exc))
    return int(m.group(1)) if m else None


def retry_call(
    fn: Any,
    *,
    label: str,
    max_retries: int = MAX_RETRIES,
    retry_statuses: tuple[int, ...] = (429, 500, 502, 503, 504),
) -> Any:
    """Execute fn with bounded exponential backoff on transient HTTP/network errors."""
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            return fn()
        except Exception as exc:
            last_exc = exc
            status = _extract_http_status(exc)
            msg_low = str(exc).lower()
            is_transient = (
                (status in retry_statuses)
                or ("timed out" in msg_low)
                or ("timeout" in msg_low)
                or ("connection" in msg_low)
                or ("rate limit" in msg_low)
                or ("quota" in msg_low and status == 429)
            )
            if not is_transient or attempt >= max_retries:
                raise
            delay = min(20.0, (2 ** attempt) * 1.5 + random.uniform(0.1, 0.8))
            _log(f"{label} hit transient error ({status or type(exc).__name__}); retrying in {delay:.1f}s...")
            time.sleep(delay)
    if last_exc is not None:
        raise last_exc


def _authorized_http(creds: Any) -> Any:
    import google_auth_httplib2
    import httplib2

    return google_auth_httplib2.AuthorizedHttp(creds, http=httplib2.Http(timeout=HTTP_TIMEOUT_SEC))


def build_sheets_service() -> Any:
    """Build Google Sheets API v4 service from GOOGLE_SERVICE_ACCOUNT_JSON with 30s timeout."""
    from google.oauth2 import service_account
    from googleapiclient.discovery import build

    raw_sa = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw_sa:
        raise RuntimeError("Missing GOOGLE_SERVICE_ACCOUNT_JSON secret.")

    if raw_sa.startswith("{"):
        info = json.loads(raw_sa)
        creds = service_account.Credentials.from_service_account_info(
            info, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
    elif os.path.isfile(raw_sa):
        creds = service_account.Credentials.from_service_account_file(
            raw_sa, scopes=["https://www.googleapis.com/auth/spreadsheets"]
        )
    else:
        raise RuntimeError("GOOGLE_SERVICE_ACCOUNT_JSON is neither valid JSON nor an existing file path.")

    return build("sheets", "v4", http=_authorized_http(creds), cache_discovery=False)


def build_youtube_services() -> tuple[Any, Any] | tuple[None, None]:
    """Build YouTube Data API v3 + Analytics API v2 services from OAuth refresh token."""
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from googleapiclient.discovery import build

    client_id = _env_first("YOUTUBE_CLIENT_ID", "GOOGLE_CLIENT_ID")
    client_secret = _env_first("YOUTUBE_CLIENT_SECRET", "GOOGLE_CLIENT_SECRET")
    refresh_token = _env_first("YOUTUBE_REFRESH_TOKEN", "GOOGLE_REFRESH_TOKEN")

    if not (client_id and client_secret and refresh_token):
        return None, None

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    retry_call(lambda: creds.refresh(Request(timeout=HTTP_TIMEOUT_SEC)), label="YouTube OAuth refresh")

    yt_data = build("youtube", "v3", http=_authorized_http(creds), cache_discovery=False)
    yt_analytics = build("youtubeAnalytics", "v2", http=_authorized_http(creds), cache_discovery=False)
    return yt_data, yt_analytics


# ---------------------------------------------------------------------------
# Helpers: Dates, Durations, Normalization & Fuzzy Deduplication
# ---------------------------------------------------------------------------
def parse_iso_duration_sec(iso_dur: str) -> int:
    m = _ISO_DURATION_RE.match((iso_dur or "").strip())
    if not m:
        return 0
    days = int(m.group("days") or 0)
    hours = int(m.group("hours") or 0)
    minutes = int(m.group("minutes") or 0)
    seconds = int(m.group("seconds") or 0)
    return ((days * 24 + hours) * 60 + minutes) * 60 + seconds


def parse_published_at(published_at: str) -> dt.datetime | None:
    raw = (published_at or "").strip()
    if not raw:
        return None
    if raw.endswith("Z"):
        raw = raw[:-1] + "+00:00"
    try:
        parsed = dt.datetime.fromisoformat(raw)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=dt.timezone.utc)
        return parsed.astimezone(dt.timezone.utc)
    except ValueError:
        return None


def normalize_topic_text(text: str) -> str:
    cleaned = re.sub(r"#shorts\b", " ", (text or "").lower())
    cleaned = re.sub(r"[^a-z0-9\s]", " ", cleaned)
    tokens = [tok for tok in cleaned.split() if tok and tok not in _STOPWORDS]
    return " ".join(tokens)


def is_fuzzy_duplicate(candidate: str, existing_norms: list[str]) -> tuple[bool, str]:
    """Detect exact, normalized substring, token-Jaccard (>=0.72), or SequenceMatcher (>=0.78) dupes."""
    cand_norm = normalize_topic_text(candidate)
    if not cand_norm:
        return True, "empty topic"
    cand_tokens = set(cand_norm.split())
    for ex_norm in existing_norms:
        if not ex_norm:
            continue
        if cand_norm == ex_norm:
            return True, ex_norm
        if len(cand_norm) >= 10 and len(ex_norm) >= 10 and (cand_norm in ex_norm or ex_norm in cand_norm):
            return True, ex_norm
        ex_tokens = set(ex_norm.split())
        if cand_tokens and ex_tokens:
            jaccard = len(cand_tokens & ex_tokens) / len(cand_tokens | ex_tokens)
            if jaccard >= 0.72:
                return True, ex_norm
        ratio = difflib.SequenceMatcher(None, cand_norm, ex_norm).ratio()
        if ratio >= 0.78:
            return True, ex_norm
    return False, ""


def load_published_topics() -> list[str]:
    """Load previously published titles/topics from published.json if present."""
    found: list[str] = []
    for cand in PUBLISHED_JSON_CANDIDATES:
        if not cand.is_file():
            continue
        try:
            payload = json.loads(cand.read_text(encoding="utf-8"))
        except Exception as exc:
            _log(f"Warning: could not parse {cand.name}: {exc}")
            continue
        if isinstance(payload, list):
            for item in payload:
                if isinstance(item, str) and item.strip():
                    found.append(item.strip())
                elif isinstance(item, dict):
                    val = str(item.get("topic") or item.get("title") or "").strip()
                    if val:
                        found.append(val)
        elif isinstance(payload, dict):
            items = payload.get("videos") or payload.get("published") or payload.get("topics") or []
            if isinstance(items, list):
                for item in items:
                    if isinstance(item, str) and item.strip():
                        found.append(item.strip())
                    elif isinstance(item, dict):
                        val = str(item.get("topic") or item.get("title") or "").strip()
                        if val:
                            found.append(val)
            else:
                for val in payload.values():
                    if isinstance(val, dict):
                        t = str(val.get("topic") or val.get("title") or "").strip()
                        if t:
                            found.append(t)
    return found


def deduplicate_topics(
    candidates: list[dict[str, str]],
    existing_topics: list[str],
) -> tuple[list[dict[str, str]], list[str]]:
    """Filter out candidates closely matching existing Sheet rows, analytics, or published.json."""
    existing_norms = [normalize_topic_text(t) for t in existing_topics if normalize_topic_text(t)]
    accepted: list[dict[str, str]] = []
    skipped: list[str] = []
    for cand in candidates:
        title = str(cand.get("topic") or "").strip()
        is_dup, matched = is_fuzzy_duplicate(title, existing_norms)
        if is_dup:
            skipped.append(f"{title} (~ {matched})")
            continue
        accepted.append(cand)
        existing_norms.append(normalize_topic_text(title))
    return accepted, skipped


# ---------------------------------------------------------------------------
# Learnings I/O (atomic save + bounded schema)
# ---------------------------------------------------------------------------
def default_learnings() -> dict[str, Any]:
    return {
        "active_rules": [
            "Hook inside the first 8 words with immediate everyday conflict or absurd cost—ban 'Did you know' and 'Kya aap jaante hain'.",
            "Target 28-38s tight deadpan pacing with zero filler transitions.",
            "Trigger a 3D prop reveal, camera shift, and SFX cue every 2-3 seconds.",
            "Escalate cleanly across 3 tiers: household annoyance -> industrial overkill -> military containment.",
            "End with an ironic understatement where the original tiny problem survives or worsens.",
        ],
        "winning_patterns": {
            "hook_types": [
                "minor-problem-instant-overreaction",
                "absurd-dollar-cost-opener",
            ],
            "duration_range": "28-38s",
            "topic_angles": [
                "Tiny household annoyance solved with bunker-grade hardware",
                "Petty neighbor annoyance escalated to neighborhood radar lockdown",
            ],
        },
        "last_updated": dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "analyzed_videos_count": 0,
        "recent_mistakes": [
            "Slow explanatory openers longer than 8 words lose early Shorts retention.",
        ],
    }


def load_learnings(path: Path = LEARNINGS_PATH) -> dict[str, Any]:
    base = default_learnings()
    if not path.is_file():
        return base
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(loaded, dict):
            base.update(loaded)
    except Exception as exc:
        _log(f"Warning: failed to read {path}: {exc}; using defaults.")
    base["active_rules"] = [str(x).strip() for x in base.get("active_rules", []) if str(x).strip()][:MAX_ACTIVE_RULES]
    base["recent_mistakes"] = [str(x).strip() for x in base.get("recent_mistakes", []) if str(x).strip()][:MAX_RECENT_MISTAKES]
    return base


def save_learnings_atomic(learnings: dict[str, Any], path: Path = LEARNINGS_PATH) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    learnings["active_rules"] = [str(x).strip() for x in learnings.get("active_rules", []) if str(x).strip()][:MAX_ACTIVE_RULES]
    learnings["recent_mistakes"] = [str(x).strip() for x in learnings.get("recent_mistakes", []) if str(x).strip()][:MAX_RECENT_MISTAKES]
    learnings["last_updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    payload = json.dumps(learnings, indent=2, ensure_ascii=False) + "\n"
    fd, tmp_name = tempfile.mkstemp(prefix=".learnings_", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(payload)
        os.replace(tmp_name, path)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.remove(tmp_name)
            except OSError:
                pass


# ---------------------------------------------------------------------------
# Step A: Analytics Pull & Sheet Upsert (0 AI tokens)
# ---------------------------------------------------------------------------
def fetch_recent_shorts_metrics(
    yt_data: Any,
    yt_analytics: Any,
    *,
    expected_channel_name: str = DEFAULT_CHANNEL_NAME,
    max_videos: int = 30,
) -> tuple[list[dict[str, Any]], list[str]]:
    """Fetch >=48h old Shorts metadata (Data API v3) and retention stats (Analytics API v2)."""
    notes: list[str] = []
    chan_resp = retry_call(
        lambda: yt_data.channels().list(part="snippet,contentDetails", mine=True).execute(),
        label="YouTube channels.list",
    )
    items = chan_resp.get("items") or []
    if not items:
        raise RuntimeError("No YouTube channel returned for OAuth token (channels.list mine=True empty).")

    chan_title = str(items[0].get("snippet", {}).get("title") or "").strip()
    if expected_channel_name and chan_title.lower() != expected_channel_name.lower():
        raise RuntimeError(
            f"OAuth token channel mismatch: expected '{expected_channel_name}', got '{chan_title}'. "
            "Re-run scripts/get_youtube_token.py and select the Brand Account."
        )

    uploads_id = items[0].get("contentDetails", {}).get("relatedPlaylists", {}).get("uploads", "")
    if not uploads_id:
        return [], ["Uploads playlist not found."]

    pl_resp = retry_call(
        lambda: yt_data.playlistItems().list(
            part="contentDetails,snippet", playlistId=uploads_id, maxResults=min(50, max_videos)
        ).execute(),
        label="YouTube playlistItems.list",
    )
    video_ids = [
        it.get("contentDetails", {}).get("videoId")
        for it in (pl_resp.get("items") or [])
        if it.get("contentDetails", {}).get("videoId")
    ]
    if not video_ids:
        return [], ["No uploaded videos found yet."]

    vids_resp = retry_call(
        lambda: yt_data.videos().list(
            part="snippet,contentDetails,statistics", id=",".join(video_ids[:50])
        ).execute(),
        label="YouTube videos.list",
    )

    now = dt.datetime.now(dt.timezone.utc)
    shorts_rows: dict[str, dict[str, Any]] = {}
    oldest_dt: dt.datetime | None = None

    for v in vids_resp.get("items") or []:
        vid = str(v.get("id") or "")
        snip = v.get("snippet") or {}
        stats = v.get("statistics") or {}
        cdet = v.get("contentDetails") or {}

        title = str(snip.get("title") or "").strip()
        desc = str(snip.get("description") or "").lower()
        duration_sec = parse_iso_duration_sec(str(cdet.get("duration") or ""))
        is_short = (0 < duration_sec <= 75) or ("#shorts" in title.lower()) or ("#shorts" in desc)
        if not is_short:
            continue

        pub_str = str(snip.get("publishedAt") or "")
        pub_dt = parse_published_at(pub_str)
        age_hours = ((now - pub_dt).total_seconds() / 3600.0) if pub_dt else 0.0
        if age_hours < MIN_AGE_HOURS:
            continue

        if pub_dt and (oldest_dt is None or pub_dt < oldest_dt):
            oldest_dt = pub_dt

        shorts_rows[vid] = {
            "video_id": vid,
            "title": title,
            "published_at": pub_str,
            "age_hours": round(age_hours, 1),
            "duration": duration_sec,
            "views": int(stats.get("viewCount") or 0),
            "likes": int(stats.get("likeCount") or 0),
            "comments": int(stats.get("commentCount") or 0),
            "averageViewDuration": 0.0,
            "averageViewPercentage": 0.0,
            "subscribersGained": 0,
            "has_analytics": False,
        }

    if not shorts_rows:
        return [], [f"No Shorts >= {MIN_AGE_HOURS}h old found yet."]

    if yt_analytics is not None and oldest_dt is not None:
        start_date = (oldest_dt - dt.timedelta(days=1)).strftime("%Y-%m-%d")
        end_date = now.strftime("%Y-%m-%d")
        vid_list = list(shorts_rows.keys())[:50]
        try:
            qa = retry_call(
                lambda: yt_analytics.reports().query(
                    ids="channel==MINE",
                    startDate=start_date,
                    endDate=end_date,
                    metrics="views,likes,comments,averageViewDuration,averageViewPercentage,subscribersGained",
                    dimensions="video",
                    filters=f"video=={','.join(vid_list)}",
                ).execute(),
                label="YouTube Analytics reports.query",
            )
            col_names = [h.get("name") for h in (qa.get("columnHeaders") or [])]
            for row in qa.get("rows") or []:
                rmap = dict(zip(col_names, row))
                vid = str(rmap.get("video") or "")
                if vid not in shorts_rows:
                    continue
                rec = shorts_rows[vid]
                if rmap.get("views") is not None:
                    rec["views"] = max(rec["views"], int(float(rmap["views"])))
                if rmap.get("likes") is not None:
                    rec["likes"] = max(rec["likes"], int(float(rmap["likes"])))
                if rmap.get("comments") is not None:
                    rec["comments"] = max(rec["comments"], int(float(rmap["comments"])))
                rec["averageViewDuration"] = round(float(rmap.get("averageViewDuration") or 0.0), 2)
                rec["averageViewPercentage"] = round(float(rmap.get("averageViewPercentage") or 0.0), 2)
                rec["subscribersGained"] = int(float(rmap.get("subscribersGained") or 0))
                rec["has_analytics"] = True
        except Exception as exc:
            status = _extract_http_status(exc)
            if status in (401, 403):
                notes.append(
                    "YouTube Analytics API returned 401/403 (missing yt-analytics.readonly scope or delayed data). "
                    "Re-run scripts/get_youtube_token.py for the Brand Account if Analytics permissions were added recently."
                )
            else:
                notes.append(f"YouTube Analytics API unavailable ({status or type(exc).__name__}); using Data API metrics.")
            _log(notes[-1])

    records = sorted(shorts_rows.values(), key=lambda r: r["published_at"], reverse=True)
    return records, notes


def ensure_analytics_tab_and_upsert(
    sheets_svc: Any,
    sheet_id: str,
    analytics_tab: str,
    records: list[dict[str, Any]],
) -> int:
    """Create Analytics tab if missing and upsert metric rows keyed by Video ID with RAW input."""
    if not records:
        return 0

    meta = retry_call(
        lambda: sheets_svc.spreadsheets().get(spreadsheetId=sheet_id).execute(),
        label="Sheets get metadata",
    )
    existing_titles = [
        str((s.get("properties") or {}).get("title") or "") for s in (meta.get("sheets") or [])
    ]
    if analytics_tab not in existing_titles:
        retry_call(
            lambda: sheets_svc.spreadsheets().batchUpdate(
                spreadsheetId=sheet_id,
                body={"requests": [{"addSheet": {"properties": {"title": analytics_tab}}}]},
            ).execute(),
            label=f"Sheets addSheet {analytics_tab}",
        )

    existing_resp = retry_call(
        lambda: sheets_svc.spreadsheets().values().get(
            spreadsheetId=sheet_id, range=f"'{analytics_tab}'!A1:L1000"
        ).execute(),
        label=f"Sheets read {analytics_tab}",
    )
    rows = existing_resp.get("values") or []
    if not rows or rows[0][:len(ANALYTICS_HEADERS)] != ANALYTICS_HEADERS:
        retry_call(
            lambda: sheets_svc.spreadsheets().values().update(
                spreadsheetId=sheet_id,
                range=f"'{analytics_tab}'!A1:L1",
                valueInputOption="RAW",
                body={"values": [ANALYTICS_HEADERS]},
            ).execute(),
            label=f"Sheets write {analytics_tab} headers",
        )
        rows = [ANALYTICS_HEADERS]

    id_to_row: dict[str, int] = {}
    for idx, row in enumerate(rows[1:], start=2):
        if row and str(row[0]).strip():
            id_to_row[str(row[0]).strip()] = idx

    now_iso = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    updates: list[dict[str, Any]] = []
    appends: list[list[Any]] = []

    for rec in records:
        values = [
            rec["video_id"],
            rec["title"],
            rec["published_at"],
            int(rec["duration"]),
            int(rec["views"]),
            int(rec["likes"]),
            int(rec["comments"]),
            float(rec["averageViewDuration"]),
            float(rec["averageViewPercentage"]),
            int(rec["subscribersGained"]),
            rec.get("classification", "AVERAGE"),
            now_iso,
        ]
        target_row = id_to_row.get(rec["video_id"])
        if target_row is not None:
            updates.append({"range": f"'{analytics_tab}'!A{target_row}:L{target_row}", "values": [values]})
        else:
            appends.append(values)

    if updates:
        retry_call(
            lambda: sheets_svc.spreadsheets().values().batchUpdate(
                spreadsheetId=sheet_id,
                body={"valueInputOption": "RAW", "data": updates},
            ).execute(),
            label=f"Sheets batchUpdate {analytics_tab}",
        )
    if appends:
        retry_call(
            lambda: sheets_svc.spreadsheets().values().append(
                spreadsheetId=sheet_id,
                range=f"'{analytics_tab}'!A1:L1",
                valueInputOption="RAW",
                insertDataOption="INSERT_ROWS",
                body={"values": appends},
            ).execute(),
            label=f"Sheets append {analytics_tab}",
        )
    return len(updates) + len(appends)


# ---------------------------------------------------------------------------
# Step B: Deterministic Video Classification (0 AI tokens)
# ---------------------------------------------------------------------------
def classify_videos(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], dict[str, float]]:
    """Classify >=48h Shorts purely deterministically using views and retention."""
    views_list = [int(r.get("views") or 0) for r in records if float(r.get("age_hours", 48)) >= MIN_AGE_HOURS]
    median_views = float(statistics.median(views_list)) if views_list else 0.0
    avg_views = (sum(views_list) / len(views_list)) if views_list else 0.0
    baseline_views = max(median_views, avg_views, 1.0)

    avps = [float(r["averageViewPercentage"]) for r in records if float(r.get("averageViewPercentage") or 0) > 0]
    avg_avp = (sum(avps) / len(avps)) if avps else 0.0

    for rec in records:
        views = int(rec.get("views") or 0)
        avp = float(rec.get("averageViewPercentage") or 0.0)
        age_hours = float(rec.get("age_hours", MIN_AGE_HOURS))
        has_analytics = bool(rec.get("has_analytics", avp > 0.0))

        if age_hours < MIN_AGE_HOURS:
            label = "PENDING_ANALYTICS"
        elif (views >= 2.0 * baseline_views and views >= 100) or (has_analytics and avp >= 75.0):
            label = "WINNER"
        elif (400 <= views <= 1500) and has_analytics and (avp < 65.0):
            label = "STUCK_1K"
        elif views < 400 and (has_analytics or age_hours >= MIN_AGE_HOURS):
            label = "FLOP"
        elif not has_analytics and views == 0:
            label = "PENDING_ANALYTICS"
        else:
            label = "AVERAGE"
        rec["classification"] = label

    summary = {
        "median_views": round(median_views, 1),
        "avg_views": round(avg_views, 1),
        "baseline_views": round(baseline_views, 1),
        "avg_avp": round(avg_avp, 1),
    }
    return records, summary


def select_learning_sample(records: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Select compact top-3 WINNER and bottom-3 STUCK_1K/FLOP examples for Gemini."""
    winners = sorted(
        [r for r in records if r.get("classification") == "WINNER"],
        key=lambda r: (float(r.get("averageViewPercentage") or 0), int(r.get("views") or 0)),
        reverse=True,
    )[:3]

    underperformers = sorted(
        [r for r in records if r.get("classification") in ("STUCK_1K", "FLOP")],
        key=lambda r: (
            0 if r.get("classification") == "STUCK_1K" else 1,
            float(r.get("averageViewPercentage") or 999.0),
            int(r.get("views") or 0),
        ),
    )[:3]
    return winners, underperformers


# ---------------------------------------------------------------------------
# Step C: Dynamic Queue Inspection & Topic Appending (0 AI tokens)
# ---------------------------------------------------------------------------
def _col_idx_to_a1(idx: int) -> str:
    n = idx + 1
    letters = ""
    while n > 0:
        n, rem = divmod(n - 1, 26)
        letters = chr(65 + rem) + letters
    return letters


def find_header_row_values(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    """Locate header row dynamically (top rows contain banner/KPI scorecard, not table headers)."""
    for row_idx, row in enumerate(rows):
        lowered = [str(c).strip().lower() for c in row]
        if "topic / everyday object" in lowered and "status" in lowered:
            col_map: dict[str, int] = {}
            for col_idx, cell in enumerate(row):
                norm = str(cell).strip().lower()
                for key, expected_name in TOPIC_COLUMN_MAP.items():
                    if norm == expected_name.lower():
                        col_map[key] = col_idx
            return row_idx, col_map
    raise RuntimeError(
        "Could not locate table header row containing 'Topic / Everyday Object' and 'Status' in Google Sheet."
    )


def inspect_topic_queue(
    sheets_svc: Any,
    sheet_id: str,
    sheet_tab: str,
) -> dict[str, Any]:
    """Read Shorts Topics tab, count Pending topics, collect all existing topics for dedup."""
    resp = retry_call(
        lambda: sheets_svc.spreadsheets().values().get(
            spreadsheetId=sheet_id, range=f"'{sheet_tab}'!A1:Z1000"
        ).execute(),
        label=f"Sheets read {sheet_tab}",
    )
    rows = resp.get("values") or []
    header_idx, col_map = find_header_row_values(rows)

    existing_topics: list[str] = []
    pending_count = 0
    max_sr_no = 0
    last_data_row_1based = header_idx + 1

    for offset, row in enumerate(rows[header_idx + 1 :], start=header_idx + 2):
        def _cell(k: str) -> str:
            ci = col_map.get(k)
            if ci is None or ci >= len(row):
                return ""
            return str(row[ci]).strip()

        topic = _cell("topic")
        status = _cell("status").lower()
        sr_raw = _cell("sr")
        if topic or status or sr_raw:
            last_data_row_1based = offset
        if sr_raw.isdigit():
            max_sr_no = max(max_sr_no, int(sr_raw))
        if topic:
            existing_topics.append(topic)
            if status == "pending":
                pending_count += 1

    return {
        "header_idx": header_idx,
        "col_map": col_map,
        "existing_topics": existing_topics,
        "pending_count": pending_count,
        "max_sr_no": max_sr_no,
        "last_data_row": last_data_row_1based,
    }


def append_topics_to_sheet(
    sheets_svc: Any,
    sheet_id: str,
    sheet_tab: str,
    queue_info: dict[str, Any],
    accepted_topics: list[dict[str, str]],
) -> int:
    """Write deduplicated topics into exact dynamic columns right after the last occupied row."""
    if not accepted_topics:
        return 0

    col_map: dict[str, int] = queue_info["col_map"]
    max_col = max(col_map.values())
    next_sr = int(queue_info["max_sr_no"]) + 1
    start_row = int(queue_info["last_data_row"]) + 1

    rows_payload: list[list[Any]] = []
    for item in accepted_topics:
        row_vals: list[Any] = [""] * (max_col + 1)
        hook = str(item.get("hook") or "").strip()
        problem = str(item.get("starting_problem") or "").strip()
        combined_problem = problem
        if hook and hook.lower() not in problem.lower():
            combined_problem = f"{hook} — {problem}" if problem else hook

        values_by_key = {
            "sr": next_sr,
            "topic": str(item.get("topic") or "").strip(),
            "starting_problem": combined_problem,
            "absurd_escalation": str(item.get("absurd_escalation") or "").strip(),
            "ironic_punchline": str(item.get("ironic_punchline") or "").strip(),
            "status": "Pending",
            "video_url": "",
            "published_date": "",
        }
        for k, v in values_by_key.items():
            ci = col_map.get(k)
            if ci is not None:
                row_vals[ci] = v
        rows_payload.append(row_vals)
        next_sr += 1

    end_col_letter = _col_idx_to_a1(max_col)
    end_row = start_row + len(rows_payload) - 1
    target_range = f"'{sheet_tab}'!A{start_row}:{end_col_letter}{end_row}"

    retry_call(
        lambda: sheets_svc.spreadsheets().values().update(
            spreadsheetId=sheet_id,
            range=target_range,
            valueInputOption="RAW",
            body={"values": rows_payload},
        ).execute(),
        label=f"Sheets append {len(rows_payload)} topics",
    )
    return len(rows_payload)


# ---------------------------------------------------------------------------
# Step D: Low-Token Gemini Brain (gemini-2.5-flash, thinking_budget=0)
# ---------------------------------------------------------------------------
def _compact_video_line(v: dict[str, Any]) -> dict[str, Any]:
    return {
        "title": v.get("title", ""),
        "views": int(v.get("views") or 0),
        "avp_pct": float(v.get("averageViewPercentage") or 0.0),
        "avg_dur_s": float(v.get("averageViewDuration") or 0.0),
        "dur_s": int(v.get("duration") or 0),
        "subs": int(v.get("subscribersGained") or 0),
        "label": v.get("classification", ""),
    }


def build_brain_prompt(
    learnings: dict[str, Any],
    winners: list[dict[str, Any]],
    underperformers: list[dict[str, Any]],
    stats_summary: dict[str, float],
    needed_topics: int,
    recent_existing_topics: list[str],
) -> str:
    compact_ctx = {
        "channel": "Normal Things 3D (@NormalThings3D) — US English deadpan 3D over-engineering comedy Shorts",
        "target_duration": "28-38s",
        "baseline": stats_summary,
        "top_winners": [_compact_video_line(v) for v in winners],
        "bottom_underperformers": [_compact_video_line(v) for v in underperformers],
        "current_learnings": {
            "active_rules": learnings.get("active_rules", [])[:MAX_ACTIVE_RULES],
            "recent_mistakes": learnings.get("recent_mistakes", [])[:MAX_RECENT_MISTAKES],
            "winning_patterns": learnings.get("winning_patterns", {}),
        },
        "avoid_recent_topics": recent_existing_topics[-40:],
        "needed_topics": needed_topics,
    }
    return (
        "You are the strategist for 'Normal Things 3D'. Analyze this compact metrics snapshot and "
        "return STRICT JSON ONLY matching this exact schema:\n"
        "{\n"
        '  "active_rules": ["max 12 crisp DO/AVOID rules optimized for 28-38s 3D comedy retention"],\n'
        '  "recent_mistakes": ["max 5 failure patterns seen in underperformers to avoid"],\n'
        '  "winning_patterns": {\n'
        '    "hook_types": ["short slug names"],\n'
        '    "duration_range": "28-38s",\n'
        '    "topic_angles": ["3-5 high-retention comedy premises"]\n'
        "  },\n"
        f'  "next_topics": [\n'
        "    {\n"
        '      "topic": "Short 2-5 word everyday household/suburban annoyance (NEVER duplicate avoid_recent_topics)",\n'
        '      "hook": "Deadpan 6-8 word immediate conflict hook (BANNED: Did you know, Kya aap jaante hain)",\n'
        '      "starting_problem": "Normal relatable everyday problem",\n'
        '      "absurd_escalation": "Step-by-step industrial/military 3D hardware overkill (cables, bollards, radar, containment dome)",\n'
        '      "ironic_punchline": "Deadpan ironic twist ending"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        f"Generate EXACTLY {needed_topics} distinct, fresh entries in next_topics.\n\n"
        f"DATA:\n{json.dumps(compact_ctx, ensure_ascii=False)}"
    )


def _extract_json_object(raw_text: str) -> dict[str, Any]:
    text = (raw_text or "").strip()
    if text.startswith("```"):
        text = re.sub(r"^```(?:json)?\s*", "", text, flags=re.I)
        text = re.sub(r"\s*```$", "", text)
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            return parsed
    except json.JSONDecodeError:
        pass
    start = text.find("{")
    end = text.rfind("}")
    if start != -1 and end > start:
        parsed = json.loads(text[start : end + 1])
        if isinstance(parsed, dict):
            return parsed
    raise ValueError("Gemini response did not contain a valid JSON object.")


def call_gemini_brain(prompt: str) -> dict[str, Any]:
    """Call gemini-2.5-flash (thinking_budget=0) with fallback model and 30s timeout."""
    from google import genai
    from google.genai import types

    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError("Missing GEMINI_API_KEY secret.")

    custom_models = [m.strip() for m in os.getenv("GEMINI_BRAIN_MODELS", "").split(",") if m.strip()]
    models = custom_models or list(DEFAULT_BRAIN_MODELS)

    client = genai.Client(api_key=api_key, http_options=types.HttpOptions(timeout=HTTP_TIMEOUT_SEC * 1000))
    last_exc: Exception | None = None

    for model_name in models:
        use_thinking_cfg = "2.5" in model_name
        for attempt in range(MAX_RETRIES + 1):
            try:
                cfg_kwargs: dict[str, Any] = {
                    "temperature": 0.7,
                    "max_output_tokens": 3200,
                    "response_mime_type": "application/json",
                }
                if use_thinking_cfg:
                    cfg_kwargs["thinking_config"] = types.ThinkingConfig(thinking_budget=0)
                resp = client.models.generate_content(
                    model=model_name,
                    contents=prompt,
                    config=types.GenerateContentConfig(**cfg_kwargs),
                )
                return _extract_json_object(getattr(resp, "text", "") or "")
            except Exception as exc:
                last_exc = exc
                status = _extract_http_status(exc)
                msg_low = str(exc).lower()
                if use_thinking_cfg and status == 400 and "thinking" in msg_low:
                    use_thinking_cfg = False
                    continue
                if status == 404 or "not found" in msg_low:
                    _log(f"Model {model_name} unavailable; falling back.")
                    break
                if status == 429 or "rate" in msg_low or "timeout" in msg_low or status in (500, 502, 503, 504):
                    if attempt < MAX_RETRIES:
                        delay = min(20.0, (2 ** attempt) * 2.0 + random.uniform(0.2, 0.8))
                        _log(f"{model_name} hit {status or type(exc).__name__}; retrying in {delay:.1f}s...")
                        time.sleep(delay)
                        continue
                _log(f"Model {model_name} failed ({type(exc).__name__}); trying next model.")
                break

    raise RuntimeError(f"All Gemini brain models failed: {redact_secrets(str(last_exc))}")


def merge_brain_output(
    current: dict[str, Any],
    brain: dict[str, Any],
    analyzed_count: int,
) -> tuple[dict[str, Any], list[dict[str, str]]]:
    updated = dict(current)
    raw_rules = brain.get("active_rules")
    if isinstance(raw_rules, list) and raw_rules:
        updated["active_rules"] = [str(r).strip() for r in raw_rules if str(r).strip()][:MAX_ACTIVE_RULES]

    raw_mistakes = brain.get("recent_mistakes")
    if isinstance(raw_mistakes, list) and raw_mistakes:
        updated["recent_mistakes"] = [str(m).strip() for m in raw_mistakes if str(m).strip()][:MAX_RECENT_MISTAKES]

    raw_patterns = brain.get("winning_patterns")
    if isinstance(raw_patterns, dict) and raw_patterns:
        merged_pat = dict(updated.get("winning_patterns") or {})
        for k in ("hook_types", "duration_range", "topic_angles"):
            if raw_patterns.get(k):
                merged_pat[k] = raw_patterns[k]
        updated["winning_patterns"] = merged_pat

    updated["analyzed_videos_count"] = max(int(updated.get("analyzed_videos_count") or 0), analyzed_count)
    updated["last_updated"] = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

    clean_topics: list[dict[str, str]] = []
    for item in brain.get("next_topics") or []:
        if not isinstance(item, dict):
            continue
        topic = str(item.get("topic") or "").strip()
        if not topic:
            continue
        clean_topics.append(
            {
                "topic": topic,
                "hook": str(item.get("hook") or "").strip(),
                "starting_problem": str(item.get("starting_problem") or "").strip(),
                "absurd_escalation": str(item.get("absurd_escalation") or "").strip(),
                "ironic_punchline": str(item.get("ironic_punchline") or "").strip(),
            }
        )
    return updated, clean_topics


# ---------------------------------------------------------------------------
# Dual-Scenario Mock / Dry-Run Verification Harness
# ---------------------------------------------------------------------------
def _build_mock_records() -> list[dict[str, Any]]:
    now = dt.datetime.now(dt.timezone.utc)
    def _pub(hours_ago: int) -> str:
        return (now - dt.timedelta(hours=hours_ago)).strftime("%Y-%m-%dT%H:%M:%SZ")

    return [
        {
            "video_id": "vid_win_01",
            "title": "A Squeaky Porch Hinge Locked Down The Block #Shorts",
            "published_at": _pub(96),
            "age_hours": 96.0,
            "duration": 33,
            "views": 18400,
            "likes": 910,
            "comments": 44,
            "averageViewDuration": 28.4,
            "averageViewPercentage": 86.1,
            "subscribersGained": 62,
            "has_analytics": True,
        },
        {
            "video_id": "vid_win_02",
            "title": "One Mosquito Triggered Orbital Defense #Shorts",
            "published_at": _pub(140),
            "age_hours": 140.0,
            "duration": 35,
            "views": 9500,
            "likes": 430,
            "comments": 21,
            "averageViewDuration": 27.6,
            "averageViewPercentage": 78.9,
            "subscribersGained": 29,
            "has_analytics": True,
        },
        {
            "video_id": "vid_win_03",
            "title": "I Spent 4 Million Fixing My Dripping Tap #Shorts",
            "published_at": _pub(190),
            "age_hours": 190.0,
            "duration": 31,
            "views": 6400,
            "likes": 280,
            "comments": 15,
            "averageViewDuration": 24.1,
            "averageViewPercentage": 77.7,
            "subscribersGained": 18,
            "has_analytics": True,
        },
        {
            "video_id": "vid_stuck_01",
            "title": "Understanding Loose Mailbox Screws #Shorts",
            "published_at": _pub(72),
            "age_hours": 72.0,
            "duration": 44,
            "views": 1120,
            "likes": 29,
            "comments": 2,
            "averageViewDuration": 24.5,
            "averageViewPercentage": 55.7,
            "subscribersGained": 1,
            "has_analytics": True,
        },
        {
            "video_id": "vid_flop_01",
            "title": "Did You Know Drafty Windows Waste Energy #Shorts",
            "published_at": _pub(120),
            "age_hours": 120.0,
            "duration": 46,
            "views": 240,
            "likes": 5,
            "comments": 0,
            "averageViewDuration": 18.2,
            "averageViewPercentage": 39.6,
            "subscribersGained": 0,
            "has_analytics": True,
        },
        {
            "video_id": "vid_new_01",
            "title": "Sunlight Glare Hit My TV Screen #Shorts",
            "published_at": _pub(12),
            "age_hours": 12.0,
            "duration": 34,
            "views": 510,
            "likes": 22,
            "comments": 1,
            "averageViewDuration": 0.0,
            "averageViewPercentage": 0.0,
            "subscribersGained": 0,
            "has_analytics": False,
        },
    ]


def _build_mock_brain_response(needed_topics: int, duplicate_seed: str) -> dict[str, Any]:
    pool = [
        ("Wi-Fi Dead Zone Behind Sofa", "One missing bar bankrupted the living room.", "Router drops on coffee table.", "Runs submarine fiber trunks, steel telecom mast, rooftop radar dish, and perimeter laser jammer.", "Phone still falls back to 1-bar LTE."),
        ("Warm Pillow Side at 2 AM", "Flipping my pillow deployed Arctic reactor cooling.", "Pillow feels lukewarm after ten minutes.", "Installs cryogenic condenser loops, outdoor cooling tower, floodlight masts, and concrete containment dome.", "Bedroom freezes solid before sunrise."),
        ("Neighbor's Leaf Blowing Onto Lawn", "One stray maple leaf triggered border lockdown.", "Single leaf lands inside front grass.", "Erects steel bollards, laser perimeter fence, guard tower, and wind-deflecting blast doors.", "Another leaf blows straight through the chimney."),
        ("Wobbly Kitchen Barstool Leg", "A two-millimeter wobble required seismic foundations.", "Breakfast stool tilts slightly on tile.", "Jacks up the house with hydraulic crane, pours concrete dome slab, and wires stress radar.", "Countertop cracks immediately from over-torquing."),
        ("Ant Crawling Near Pantry", "Spotting one ant initiated perimeter thermonuclear quarantine.", "Tiny sugar ant crosses kitchen baseboard.", "Deploys laser fence, drone turrets, high-voltage power cables, and concrete bunker seals.", "Ant calmly walks out on delivery box."),
        ("Noisy Ceiling Fan Click", "Every fan click summoned acoustic containment engineering.", "Bedroom fan ticks once per spin.", "Mounts acoustic guard tower, rooftop dampening array, industrial HVAC turbines, and red beacons.", "New HVAC turbines drown out sleep forever."),
        ("Cracked Driveway Expansion Joint", "A hairline driveway crack justified subterranean shields.", "Tiny weed pops through concrete seam.", "Drives blast doors across street, lays armored power cables, and erects radar dome.", "Dandelion sprouts cleanly through steel seam."),
        ("Foggy Bathroom Mirror", "Mirror steam triggered atmospheric re-entry ventilation.", "Post-shower mirror mists for thirty seconds.", "Links three industrial HVAC units, rooftop cooling tower, crane truss, and laser exhaust grid.", "Bath towel gets sucked into intake turbine."),
        ("Squeaky Fridge Crisper Drawer", "The vegetable drawer demanded heavy hydraulic rams.", "Plastic drawer catches slightly on rail.", "Bolts hydraulic crane overhead, steel bollards around kitchen island, and floodlights.", "Lettuce freezes into an armored brick."),
        ("Crooked Wall Picture Frame", "A tilted hallway frame launched orbital gyro-stabilization.", "Frame hangs two degrees off level.", "Builds satellite uplink dish, laser alignment fence, power cables, and guard tower.", "Wall studs snap under gyroscope torque."),
        ("Flickering Porch Light Bug", "One moth circling the porch drew automated defense.", "Single moth bumps the amber bulb.", "Pops drone turrets, high-beam floodlight towers, radar dome, and concrete dome shell.", "Moth nests happily inside red beacon."),
        ("Stiff Garden Hose Nozzle", "A stuck hose trigger escalated to municipal hydraulics.", "Water sprays weakly onto petunias.", "Taps leaky pipe megamain, cooling tower reservoir, blast doors, and steel crane.", "Flowerbed blasts into neighbor's gutter."),
        ("Slow Toaster Pop-Up", "Burnt sourdough forced automated thermal ejection silos.", "Toaster lever sticks for two extra seconds.", "Installs concrete silo dome, drone fire turrets, alarm beacons, and industrial vent stacks.", "Toast launches cleanly through kitchen ceiling."),
        ("Missing Left Sock", "Losing one sock locked the laundry under martial law.", "Dryer returns nine socks instead of ten.", "Deploys CCTV wall grid, RFID radar dome, steel bollards, and armored containment dome.", "Missing sock was inside own hoodie sleeve."),
        ("Squeaking Shopping Cart Wheel", "Bringing groceries home meant armored suspension upgrades.", "Porch utility cart squeaks on one wheel.", "Wires heavy hydraulics, perimeter laser scan, floodlights, and dual cooling towers.", "Right wheel locks permanently at doorstep."),
        ("Clogged Bathroom Drain", "Slow drain flow triggered offshore pumping platforms.", "Sink drains half a second slower.", "Routes leaky tap megapiper, industrial HVAC suction, power trunks, and containment bunker.", "Bathroom turns into pressurized submarine."),
    ]
    topics: list[dict[str, str]] = []
    if duplicate_seed:
        topics.append(
            {
                "topic": duplicate_seed,
                "hook": "Duplicate test topic should be skipped cleanly.",
                "starting_problem": "Duplicate starting problem.",
                "absurd_escalation": "Duplicate escalation.",
                "ironic_punchline": "Duplicate punchline.",
            }
        )
    for item in pool[: max(needed_topics, 1)]:
        topics.append(
            {
                "topic": item[0],
                "hook": item[1],
                "starting_problem": item[2],
                "absurd_escalation": item[3],
                "ironic_punchline": item[4],
            }
        )
    return {
        "active_rules": default_learnings()["active_rules"]
        + ["Keep Beat 1 conflict crisp under 8 words so swipe rate stays low."],
        "recent_mistakes": [
            "Avoid 'Did you know' or slow descriptive phrasing (caused FLOP retention drop to 39.6%).",
            "Keep runtime under 38s instead of dragging past 44s on STUCK_1K uploads.",
        ],
        "winning_patterns": {
            "hook_types": ["instant-cost-overreaction", "minor-annoyance-lockdown"],
            "duration_range": "28-38s",
            "topic_angles": [
                "Suburban/porch annoyances escalating to military dome containment",
                "Kitchen plumbing or pest nuisances turned into industrial megastructures",
            ],
        },
        "next_topics": topics[: needed_topics + (1 if duplicate_seed else 0)],
    }


def run_mock_dry_run_scenarios() -> int:
    """Verify low-queue (15 refill), normal-queue (5 append), analytics & dedup without mutating disk/Sheets."""
    _log("=== MOCK DRY-RUN VERIFICATION (NO SECRETS / NO MUTATIONS) ===")
    learnings = load_learnings()
    published = load_published_topics()

    mock_records = _build_mock_records()
    classified, summary = classify_videos(mock_records)
    winners, underperformers = select_learning_sample(classified)
    _log(
        f"Step B classification OK: baseline={summary['baseline_views']} views, avg_avp={summary['avg_avp']}%, "
        f"winners={len(winners)}, stuck/flops={len(underperformers)}, pending={sum(1 for r in classified if r['classification']=='PENDING_ANALYTICS')}"
    )
    for rec in classified:
        _log(f"  - {rec['video_id']} | {rec['classification']:<17} | views={rec['views']:<6} | avp={rec['averageViewPercentage']}%")

    existing_sheet_base = [
        "Leaky Kitchen Faucet",
        "Squeaky Front Door",
        "Loose Toilet Seat",
        "Slow Closet Light",
    ]
    all_existing = existing_sheet_base + published + [r["title"] for r in classified]

    for scenario_name, pending_count in (("LOW_QUEUE", 4), ("NORMAL_QUEUE", 12)):
        needed = REFILL_BATCH_SIZE if pending_count < MIN_QUEUE_THRESHOLD else NORMAL_BATCH_SIZE
        _log(f"\n--- Scenario {scenario_name}: pending={pending_count} (threshold={MIN_QUEUE_THRESHOLD}) -> request {needed} topics ---")
        prompt = build_brain_prompt(
            learnings=learnings,
            winners=winners,
            underperformers=underperformers,
            stats_summary=summary,
            needed_topics=needed,
            recent_existing_topics=all_existing,
        )
        dup_seed = "My Leaky Kitchen Faucet"
        brain = _build_mock_brain_response(needed, dup_seed)
        updated_learnings, cand_topics = merge_brain_output(learnings, brain, len(classified))
        accepted, skipped = deduplicate_topics(cand_topics, all_existing)
        _log(
            f"Scenario {scenario_name} OK: prompt_chars={len(prompt)}, "
            f"rules={len(updated_learnings['active_rules'])}<={MAX_ACTIVE_RULES}, "
            f"mistakes={len(updated_learnings['recent_mistakes'])}<={MAX_RECENT_MISTAKES}, "
            f"candidates={len(cand_topics)}, accepted={len(accepted)}, dedup_skipped={len(skipped)}"
        )
        if not skipped:
            raise AssertionError(f"Expected deduplication to skip seeded duplicate '{dup_seed}'.")
        if scenario_name == "LOW_QUEUE" and len(accepted) != REFILL_BATCH_SIZE:
            raise AssertionError(f"Expected {REFILL_BATCH_SIZE} accepted topics in LOW_QUEUE, got {len(accepted)}")
        if scenario_name == "NORMAL_QUEUE" and len(accepted) != NORMAL_BATCH_SIZE:
            raise AssertionError(f"Expected {NORMAL_BATCH_SIZE} accepted topics in NORMAL_QUEUE, got {len(accepted)}")
        _log(f"  Dedup skipped: {skipped}")
        _log(f"  First accepted sample: {accepted[0]['topic']} | hook='{accepted[0]['hook']}'")

    _log("\n[dry-run] Simulation verified BOTH 15-topic refill and 5-topic append + deduplication. 0 files written.")
    return 0


# ---------------------------------------------------------------------------
# Main Pipeline Execution
# ---------------------------------------------------------------------------
def run_pipeline(
    *,
    dry_run: bool = False,
    mock: bool = False,
    refill_if_below: int | None = None,
) -> int:
    load_env_stdlib()

    if mock:
        return run_mock_dry_run_scenarios()

    sheet_id = _env_first("GOOGLE_SHEET_ID", "SHORTS_SHEET_ID")
    sheet_tab = _env_first("SHORTS_SHEET_TAB", "GOOGLE_SHEET_TAB", default=DEFAULT_SHEET_TAB)
    analytics_tab = _env_first("ANALYTICS_SHEET_TAB", default=DEFAULT_ANALYTICS_TAB)
    expected_channel = _env_first("EXPECTED_CHANNEL_NAME", default=DEFAULT_CHANNEL_NAME)

    has_sa = bool(os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip())
    has_gemini = bool(os.getenv("GEMINI_API_KEY", "").strip())

    if dry_run and not (sheet_id and has_sa and has_gemini):
        _log("Missing live Sheet/Gemini credentials in --dry-run environment; running dual-scenario mock verification.")
        return run_mock_dry_run_scenarios()

    if not sheet_id:
        raise RuntimeError("Missing GOOGLE_SHEET_ID or SHORTS_SHEET_ID secret.")
    sheets_svc = build_sheets_service()

    # Step C check early if --refill-if-below mode is used in daily workflow
    queue_info = inspect_topic_queue(sheets_svc, sheet_id, sheet_tab)
    pending_count = int(queue_info["pending_count"])
    _log(f"Queue check ({sheet_tab}): pending={pending_count}, existing_total={len(queue_info['existing_topics'])}")

    if refill_if_below is not None:
        if pending_count >= refill_if_below:
            _log(f"Pending queue ({pending_count}) >= {refill_if_below}; skipping auto-refill (0 AI tokens used).")
            return 0
        _log(f"Pending queue ({pending_count}) < {refill_if_below}; triggering {REFILL_BATCH_SIZE}-topic auto-refill!")

    learnings = load_learnings()
    records: list[dict[str, Any]] = []
    classified: list[dict[str, Any]] = []
    winners: list[dict[str, Any]] = []
    underperformers: list[dict[str, Any]] = []
    stats_summary: dict[str, float] = {"median_views": 0.0, "avg_views": 0.0, "baseline_views": 0.0, "avg_avp": 0.0}

    # Skip heavy YouTube Analytics pull during lightweight emergency daily auto-refill if requested
    if refill_if_below is None:
        yt_data, yt_analytics = build_youtube_services()
        if yt_data is not None:
            records, notes = fetch_recent_shorts_metrics(
                yt_data,
                yt_analytics,
                expected_channel_name=expected_channel,
            )
            for n in notes:
                _log(f"Analytics note: {n}")
            if records:
                classified, stats_summary = classify_videos(records)
                winners, underperformers = select_learning_sample(classified)
                _log(
                    f"Classified {len(classified)} Shorts (>=48h): winners={len(winners)}, "
                    f"underperformers={len(underperformers)}, baseline={stats_summary['baseline_views']} views"
                )
                if not dry_run:
                    upserted = ensure_analytics_tab_and_upsert(sheets_svc, sheet_id, analytics_tab, classified)
                    _log(f"Upserted {upserted} rows into '{analytics_tab}' tab (RAW).")
                else:
                    _log(f"[dry-run] Would upsert {len(classified)} rows into '{analytics_tab}' tab.")
        else:
            _log("YouTube OAuth credentials missing; skipping YouTube Analytics pull cleanly and running queue check.")

    needed_topics = REFILL_BATCH_SIZE if pending_count < MIN_QUEUE_THRESHOLD else NORMAL_BATCH_SIZE
    _log(
        f"Topic replenishment plan: pending={pending_count}, threshold={MIN_QUEUE_THRESHOLD} -> requesting {needed_topics} topics."
    )

    published = load_published_topics()
    existing_for_dedup = list(queue_info["existing_topics"]) + published + [r.get("title", "") for r in classified]

    prompt = build_brain_prompt(
        learnings=learnings,
        winners=winners,
        underperformers=underperformers,
        stats_summary=stats_summary,
        needed_topics=needed_topics,
        recent_existing_topics=existing_for_dedup,
    )
    brain = call_gemini_brain(prompt)
    updated_learnings, cand_topics = merge_brain_output(learnings, brain, len(classified))
    accepted, skipped = deduplicate_topics(cand_topics, existing_for_dedup)
    _log(f"Gemini returned {len(cand_topics)} topic(s); accepted={len(accepted)}, duplicates_skipped={len(skipped)}")
    for s in skipped:
        _log(f"  Skipped duplicate: {s}")

    if dry_run:
        _log(f"[dry-run] Would save {LEARNINGS_PATH.name} ({len(updated_learnings['active_rules'])} rules) and append {len(accepted)} topics.")
        return 0

    if refill_if_below is None:
        save_learnings_atomic(updated_learnings, LEARNINGS_PATH)
        _log(f"Saved {LEARNINGS_PATH} (rules={len(updated_learnings['active_rules'])}, mistakes={len(updated_learnings['recent_mistakes'])}).")

    if accepted:
        appended = append_topics_to_sheet(sheets_svc, sheet_id, sheet_tab, queue_info, accepted)
        _log(f"Appended {appended} fresh deduplicated topics into '{sheet_tab}'.")
    else:
        _log("Warning: 0 new non-duplicate topics accepted after filtering.")
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Zero/low-token analytics self-learner and Google Sheet topic replenisher for Normal Things 3D."
    )
    parser.add_argument("--dry-run", action="store_true", help="Inspect without writing to Google Sheets or data/learnings.json.")
    parser.add_argument("--mock", action="store_true", help="Run built-in dual-scenario mock verification cleanly.")
    parser.add_argument(
        "--refill-if-below",
        type=int,
        default=None,
        metavar="N",
        help="Lightweight queue guard: exit 0 in 0 AI tokens if Pending >= N, else append 15 topics.",
    )
    args = parser.parse_args()

    try:
        return run_pipeline(
            dry_run=args.dry_run,
            mock=args.mock,
            refill_if_below=args.refill_if_below,
        )
    except Exception as exc:
        print(f"[self-learn] FATAL: {redact_secrets(str(exc))}", file=sys.stderr)
        traceback.print_exc()
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
