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

    title = str(script.get("youtube_title", "Normal Things 3D #Shorts")).strip()[:100]
    description = str(script.get("youtube_description", "#Shorts #NormalThings3D")).strip()
    tags = script.get("youtube_tags", ["Shorts", "NormalThings3D", "3DAnimation"])

    if dry_run:
        print(
            f"[youtube] DRY_RUN=true -> skipping upload. Would upload '{title}' "
            f"(privacy={privacy_status}, target='{expected_channel}')",
            flush=True,
        )
        return None

    youtube = _build_youtube_client()
    verify_target_channel(youtube, expected_channel)

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": tags,
            "categoryId": "23",  # Comedy
            "defaultLanguage": "en",
        },
        "status": {
            "privacyStatus": privacy_status,
            "selfDeclaredMadeForKids": False,
        },
    }

    media = MediaFileUpload(
        video_path,
        mimetype="video/mp4",
        chunksize=4 * 1024 * 1024,
        resumable=True,
    )
    request = youtube.videos().insert(
        part="snippet,status",
        body=body,
        media_body=media,
    )

    print(f"[youtube] Uploading '{title}' ({privacy_status})...", flush=True)
    response = None
    retry = 0
    while response is None:
        try:
            status, response = request.next_chunk()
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

    video_id = response["id"]
    shorts_url = f"https://youtube.com/shorts/{video_id}"
    print(f"[youtube] Upload complete! Video URL: {shorts_url}", flush=True)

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
