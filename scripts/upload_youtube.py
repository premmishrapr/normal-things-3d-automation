"""YouTube Data API v3 Shorts uploader with mandatory channel verification.

Authenticates via GOOGLE_CLIENT_ID, GOOGLE_CLIENT_SECRET, and
GOOGLE_REFRESH_TOKEN, verifies mine=True channel title matches
EXPECTED_CHANNEL_NAME (default 'Normal Things 3D'), respects DRY_RUN and
PRIVACY_STATUS, uploads output/short.mp4, and sets output/thumbnail.jpg.
"""
from __future__ import annotations

import json
import os
import time
from typing import Any

from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload

import peak_tracker
import trending_tags

DEFAULT_EXPECTED_CHANNEL = "Normal Things 3D"
VALID_PRIVACY = {"public", "unlisted", "private"}
RETRYABLE_STATUS_CODES = {500, 502, 503, 504}


def _build_youtube_client() -> Any:
    client_id = os.getenv("GOOGLE_CLIENT_ID", "").strip()
    client_secret = os.getenv("GOOGLE_CLIENT_SECRET", "").strip()
    refresh_token = os.getenv("GOOGLE_REFRESH_TOKEN", "").strip()

    missing = [
        name
        for name, val in (
            ("GOOGLE_CLIENT_ID", client_id),
            ("GOOGLE_CLIENT_SECRET", client_secret),
            ("GOOGLE_REFRESH_TOKEN", refresh_token),
        )
        if not val
    ]
    if missing:
        raise RuntimeError(
            f"Missing required YouTube OAuth environment variables: {', '.join(missing)}"
        )

    creds = Credentials(
        token=None,
        refresh_token=refresh_token,
        token_uri="https://oauth2.googleapis.com/token",
        client_id=client_id,
        client_secret=client_secret,
    )
    try:
        creds.refresh(Request())
    except Exception as exc:
        msg = str(exc)
        for secret_val in (client_id, client_secret, refresh_token):
            if secret_val and len(secret_val) >= 6:
                msg = msg.replace(secret_val, "[REDACTED]")
        raise RuntimeError(f"YouTube OAuth token refresh failed: {msg}") from None
    return build("youtube", "v3", credentials=creds, cache_discovery=False)


def verify_target_channel(youtube: Any, expected_name: str) -> str:
    """Safety check: confirm the authenticated YouTube channel matches EXPECTED_CHANNEL_NAME."""
    resp = youtube.channels().list(part="snippet", mine=True).execute()
    items = resp.get("items", [])
    if not items:
        raise RuntimeError(
            "YouTube API returned no channels for mine=True. Check OAuth refresh token."
        )

    channel = items[0]
    channel_id = str(channel.get("id", "unknown"))
    masked_id = f"{channel_id[:4]}...{channel_id[-4:]}" if len(channel_id) > 10 else channel_id
    actual_title = str(channel.get("snippet", {}).get("title", "")).strip()
    print(f"[youtube] Authenticated channel: '{actual_title}' (ID: {masked_id})", flush=True)

    if actual_title.lower() != expected_name.strip().lower():
        raise RuntimeError(
            f"Channel mismatch! Expected '{expected_name}', but authenticated as "
            f"'{actual_title}' ({masked_id}). Aborting upload to prevent posting to the wrong channel."
        )
    return actual_title


def upload_short(
    video_path: str = os.path.join("output", "short.mp4"),
    script_path: str = os.path.join("data", "script.json"),
    thumbnail_path: str = os.path.join("output", "thumbnail.jpg"),
) -> str | None:
    dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
    privacy_status = os.getenv("PRIVACY_STATUS", "public").strip().lower() or "public"
    if privacy_status not in VALID_PRIVACY:
        raise ValueError(
            f"Invalid PRIVACY_STATUS '{privacy_status}'. Must be one of {sorted(VALID_PRIVACY)}."
        )
    expected_channel = os.getenv("EXPECTED_CHANNEL_NAME", DEFAULT_EXPECTED_CHANNEL).strip()

    if not os.path.isfile(video_path):
        raise FileNotFoundError(f"Video file not found for upload: {video_path}")
    if not os.path.isfile(script_path):
        raise FileNotFoundError(f"Script metadata file not found: {script_path}")

    with open(script_path, "r", encoding="utf-8") as f:
        script = json.load(f)

    topic = str(script.get("topic", "Everyday Object")).strip()
    title = str(script.get("youtube_title", "Normal Things 3D #Shorts")).strip()[:100]
    raw_description = str(script.get("youtube_description", "#Shorts #NormalThings3D")).strip()
    raw_tags = script.get("youtube_tags", ["Shorts", "NormalThings3D", "3DAnimation"])
    run_slot = os.getenv("RUN_SLOT", peak_tracker.DEFAULT_SLOT).strip() or peak_tracker.DEFAULT_SLOT

    if dry_run:
        meta = trending_tags.select_trending_metadata(
            topic=topic,
            base_tags=raw_tags if isinstance(raw_tags, list) else [],
            youtube_client=None,
            enable_network=False,
        )
        print(
            f"[youtube] DRY_RUN=true -> skipping upload. Would upload '{title}' "
            f"(privacy={privacy_status}, target='{expected_channel}', slot={run_slot}, "
            f"tags={len(meta['tags'])}, hashtags={' '.join(meta['hashtags'][:5])})",
            flush=True,
        )
        return None

    youtube = _build_youtube_client()
    verify_target_channel(youtube, expected_channel)

    # Enrich tags & hashtags with live YouTube mostPopular & Search Suggest trends (460-char safe)
    meta = trending_tags.select_trending_metadata(
        topic=topic,
        base_tags=raw_tags if isinstance(raw_tags, list) else [],
        youtube_client=youtube,
        enable_network=True,
    )
    tags = meta["tags"]
    description = trending_tags.format_trending_description(
        raw_description,
        topic=topic,
        hashtags=meta["hashtags"],
    )
    print(
        f"[youtube] Trending metadata ({meta['source']}): {len(tags)} tags, hashtags={' '.join(meta['hashtags'])}",
        flush=True,
    )

    # Analyze daily channel performance by hour & decide immediate vs scheduled publishAt peak slot
    peak_plan = peak_tracker.plan_peak_publish(
        youtube,
        run_slot=run_slot,
        privacy_status=privacy_status,
    )
    sched = peak_plan["schedule"]
    upload_privacy = str(sched["upload_privacy"])
    publish_at = sched.get("publish_at")

    def _build_body(priv: str, pub_at: str | None) -> dict[str, Any]:
        status_block: dict[str, Any] = {
            "privacyStatus": priv,
            "selfDeclaredMadeForKids": False,
        }
        if pub_at and priv == "private":
            status_block["publishAt"] = pub_at
        return {
            "snippet": {
                "title": title,
                "description": description,
                "tags": tags,
                "categoryId": "23",  # Comedy
                "defaultLanguage": "en",
            },
            "status": status_block,
        }

    def _execute_resumable(body_payload: dict[str, Any]) -> dict[str, Any]:
        media = MediaFileUpload(
            video_path,
            mimetype="video/mp4",
            chunksize=4 * 1024 * 1024,
            resumable=True,
        )
        req = youtube.videos().insert(
            part="snippet,status",
            body=body_payload,
            media_body=media,
        )
        resp_obj = None
        retry = 0
        while resp_obj is None:
            try:
                status, resp_obj = req.next_chunk()
                if status:
                    print(f"[youtube] Upload progress: {int(status.progress() * 100)}%", flush=True)
            except HttpError as err:
                if err.resp.status in RETRYABLE_STATUS_CODES and retry < 5:
                    retry += 1
                    wait_s = 2 ** retry
                    print(f"[youtube] Transient HTTP {err.resp.status}; retrying in {wait_s}s...", flush=True)
                    time.sleep(wait_s)
                else:
                    raise
        return resp_obj

    print(
        f"[youtube] Uploading '{title}' (privacy={upload_privacy}"
        f"{', publishAt=' + publish_at if publish_at else ''})...",
        flush=True,
    )
    try:
        response = _execute_resumable(_build_body(upload_privacy, publish_at))
    except HttpError as err:
        # Fallback: if YouTube rejects future publishAt (400), upload immediately using privacy_status
        if publish_at and getattr(err.resp, "status", None) == 400:
            print(
                f"[youtube] Warning: publishAt={publish_at} rejected (HTTP 400); "
                f"retrying immediate upload with privacy='{privacy_status}'.",
                flush=True,
            )
            sched["mode"] = f"fallback_immediate_{privacy_status}"
            sched["publish_at"] = None
            response = _execute_resumable(_build_body(privacy_status, None))
        else:
            raise

    video_id = response["id"]
    shorts_url = f"https://youtube.com/shorts/{video_id}"
    print(f"[youtube] Upload complete! Video URL: {shorts_url}", flush=True)
    peak_tracker.record_peak_report(peak_plan, video_url=shorts_url, dry_run=dry_run)

    if os.path.isfile(thumbnail_path):
        try:
            youtube.thumbnails().set(
                videoId=video_id,
                media_body=MediaFileUpload(thumbnail_path, mimetype="image/jpeg"),
            ).execute()
            print(f"[youtube] Uploaded thumbnail from {thumbnail_path}", flush=True)
        except Exception as exc:
            print(f"[youtube] Warning: thumbnail upload skipped ({exc})", flush=True)

    return shorts_url


def main() -> None:
    upload_short()


if __name__ == "__main__":
    main()
