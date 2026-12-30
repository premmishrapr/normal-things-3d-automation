# Path: scripts/get_youtube_token.py
"""One-time local helper to generate a YouTube OAuth refresh token with
YouTube Upload + Read + YouTube Analytics API v2 permissions for Normal Things 3D.

IMPORTANT: During the Google browser login consent screen, choose the
'Normal Things 3D' (@NormalThings3D) Brand Account / channel when prompted.

Usage:
  python scripts/get_youtube_token.py --client-secrets client_secret.json
  # Or using environment / .env vars YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET:
  python scripts/get_youtube_token.py
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = [
    "https://www.googleapis.com/auth/youtube.upload",
    "https://www.googleapis.com/auth/youtube.readonly",
    "https://www.googleapis.com/auth/yt-analytics.readonly",
]


def _load_env() -> None:
    env_file = Path(__file__).resolve().parent.parent / ".env"
    if not env_file.is_file():
        return
    for raw in env_file.read_text(encoding="utf-8", errors="ignore").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, val = line.split("=", 1)
        val = val.strip().strip('"').strip("'")
        os.environ.setdefault(key.strip(), val)


def main() -> int:
    _load_env()
    parser = argparse.ArgumentParser(description="Generate YouTube + Analytics OAuth refresh token.")
    parser.add_argument(
        "--client-secrets",
        default="",
        help="Path to downloaded Google OAuth Desktop client_secret JSON file.",
    )
    parser.add_argument(
        "--expected-channel",
        default=os.getenv("EXPECTED_CHANNEL_NAME", "Normal Things 3D"),
        help="Expected Brand Account / YouTube channel title.",
    )
    args = parser.parse_args()

    if args.client_secrets:
        flow = InstalledAppFlow.from_client_secrets_file(args.client_secrets, SCOPES)
    else:
        cid = (os.getenv("YOUTUBE_CLIENT_ID") or os.getenv("GOOGLE_CLIENT_ID") or "").strip()
        csec = (os.getenv("YOUTUBE_CLIENT_SECRET") or os.getenv("GOOGLE_CLIENT_SECRET") or "").strip()
        if not (cid and csec):
            print(
                "ERROR: Pass --client-secrets path/to/client_secret.json or set "
                "YOUTUBE_CLIENT_ID & YOUTUBE_CLIENT_SECRET in .env.",
                file=sys.stderr,
            )
            return 1
        client_config = {
            "installed": {
                "client_id": cid,
                "client_secret": csec,
                "auth_uri": "https://accounts.google.com/o/oauth2/auth",
                "token_uri": "https://oauth2.googleapis.com/token",
                "redirect_uris": ["http://localhost"],
            }
        }
        flow = InstalledAppFlow.from_client_config(client_config, SCOPES)

    creds = flow.run_local_server(port=0, prompt="consent", access_type="offline")
    if not creds.refresh_token:
        print(
            "ERROR: Google did not return a refresh_token. Revoke prior app access in Google Account "
            "permissions and re-run with prompt='consent'.",
            file=sys.stderr,
        )
        return 1

    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)
    ch = yt.channels().list(part="snippet,id", mine=True).execute()
    items = ch.get("items") or []
    if not items:
        print("WARNING: No YouTube channel returned for this Google account!", file=sys.stderr)
    else:
        title = items[0]["snippet"]["title"]
        cid = items[0]["id"]
        print(f"\nAuthenticated YouTube Channel: '{title}' (ID: {cid})")
        if args.expected_channel and title.lower() != args.expected_channel.lower():
            print(
                f"WARNING: Selected channel '{title}' does NOT match '{args.expected_channel}'! "
                "Re-run and pick the Brand Account in the OAuth prompt.",
                file=sys.stderr,
            )

    print("\nGranted Scopes:")
    for sc in SCOPES:
        print(f"  - {sc}")

    print("\nSave this refresh token into GitHub Secrets (YOUTUBE_REFRESH_TOKEN & GOOGLE_REFRESH_TOKEN):")
    print(f"REFRESH_TOKEN={creds.refresh_token}")
    print("\nDo NOT commit client_secret.json or refresh tokens to git.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
