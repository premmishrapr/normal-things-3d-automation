"""Google Sheets topic tracker client for Normal Things 3D Shorts automation.

Dynamically scans the target tab to find the table header row (handling top
title banners / KPI scorecards), picks the first 'Pending' row (or honors
TOPIC_OVERRIDE), and updates Status / Video URL / Published Date safely when
DRY_RUN != 'true'.
"""
from __future__ import annotations

import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any

import gspread
from google.oauth2.service_account import Credentials

DEFAULT_SHEET_ID = ""
DEFAULT_SHEET_TAB = "Shorts Topics"

EXPECTED_COLUMNS = (
    "Sr. No.",
    "Topic / Everyday Object",
    "Starting Problem",
    "Absurd 3D Escalation",
    "Ironic Punchline",
    "Status",
    "Video URL",
    "Published Date",
)

SCOPES = (
    "https://www.googleapis.com/auth/spreadsheets",
    "https://www.googleapis.com/auth/drive",
)


@dataclass
class TopicSelection:
    """Represents a selected topic row from the Google Sheet or an override."""

    row_index: int | None
    sr_no: str
    topic: str
    starting_problem: str
    absurd_escalation: str
    ironic_punchline: str
    status: str
    col_map: dict[str, int]

    def to_dict(self) -> dict[str, Any]:
        return {
            "row_index": self.row_index,
            "sr_no": self.sr_no,
            "topic": self.topic,
            "starting_problem": self.starting_problem,
            "absurd_escalation": self.absurd_escalation,
            "ironic_punchline": self.ironic_punchline,
            "status": self.status,
            "col_map": self.col_map,
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "TopicSelection":
        raw_col_map = data.get("col_map") or {}
        return cls(
            row_index=data.get("row_index"),
            sr_no=str(data.get("sr_no", "")),
            topic=str(data.get("topic", "")),
            starting_problem=str(data.get("starting_problem", "")),
            absurd_escalation=str(data.get("absurd_escalation", "")),
            ironic_punchline=str(data.get("ironic_punchline", "")),
            status=str(data.get("status", "")),
            col_map={str(k): int(v) for k, v in raw_col_map.items()},
        )


def _load_service_account_info() -> dict[str, Any]:
    raw = os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip()
    if not raw:
        raise RuntimeError(
            "GOOGLE_SERVICE_ACCOUNT_JSON environment variable is required."
        )
    if os.path.isfile(raw):
        with open(raw, "r", encoding="utf-8") as f:
            return json.load(f)
    return json.loads(raw)


def _normalize(text: str) -> str:
    return " ".join(text.strip().lower().split())


def _redact_sheet_id(msg: str, sheet_id: str) -> str:
    """Scrub raw spreadsheet IDs so error logs remain safe on public repositories."""
    if not sheet_id or len(sheet_id) < 6:
        return msg
    return msg.replace(sheet_id, "[REDACTED_SHEET_ID]")


def find_header_row(rows: list[list[str]]) -> tuple[int, dict[str, int]]:
    """Scan all rows to locate the header row containing 'Topic / Everyday Object' and 'Status'.

    Returns (1-based header row index, {canonical_header: 1-based column index}).
    """
    required_norm = {_normalize("Topic / Everyday Object"), _normalize("Status")}
    expected_by_norm = {_normalize(col): col for col in EXPECTED_COLUMNS}

    for row_idx, row in enumerate(rows, start=1):
        norm_cells = {_normalize(cell): col_idx for col_idx, cell in enumerate(row, start=1) if cell.strip()}
        if required_norm.issubset(norm_cells.keys()):
            col_map: dict[str, int] = {}
            for norm_key, col_idx in norm_cells.items():
                canonical = expected_by_norm.get(norm_key)
                if canonical:
                    col_map[canonical] = col_idx
            return row_idx, col_map

    raise RuntimeError(
        "Could not find header row containing 'Topic / Everyday Object' and 'Status' in sheet."
    )


def _cell(row: list[str], col_map: dict[str, int], name: str) -> str:
    col = col_map.get(name)
    if col is None or col - 1 >= len(row):
        return ""
    return row[col - 1].strip()


class SheetsClient:
    """Client wrapper for reading and updating topic rows in Google Sheets."""

    def __init__(
        self,
        sheet_id: str | None = None,
        sheet_tab: str | None = None,
        dry_run: bool | None = None,
    ) -> None:
        self.sheet_id = (sheet_id or os.getenv("SHORTS_SHEET_ID") or DEFAULT_SHEET_ID).strip()
        self.sheet_tab = (sheet_tab or os.getenv("SHORTS_SHEET_TAB") or DEFAULT_SHEET_TAB).strip()
        if dry_run is None:
            self.dry_run = os.getenv("DRY_RUN", "false").strip().lower() == "true"
        else:
            self.dry_run = dry_run
        self._worksheet: gspread.Worksheet | None = None

    def connect(self) -> gspread.Worksheet:
        if self._worksheet is not None:
            return self._worksheet
        if not self.sheet_id:
            raise RuntimeError("SHORTS_SHEET_ID environment variable or GitHub Secret is required.")
        try:
            info = _load_service_account_info()
            creds = Credentials.from_service_account_info(info, scopes=SCOPES)
            client = gspread.authorize(creds)
            spreadsheet = client.open_by_key(self.sheet_id)
            self._worksheet = spreadsheet.worksheet(self.sheet_tab)
        except Exception as exc:
            raise RuntimeError(
                _redact_sheet_id(f"Google Sheets connection failed: {exc}", self.sheet_id)
            ) from None
        return self._worksheet

    def select_topic(self, topic_override: str | None = None) -> TopicSelection:
        override = (topic_override if topic_override is not None else os.getenv("TOPIC_OVERRIDE", "")).strip()

        # Allow ad-hoc topic override even if service account isn't set during local dry-run tests,
        # while preferring matching sheet row whenever credentials are available.
        has_sa = bool(os.getenv("GOOGLE_SERVICE_ACCOUNT_JSON", "").strip())
        if override and not has_sa:
            return TopicSelection(
                row_index=None,
                sr_no="OVERRIDE",
                topic=override,
                starting_problem=f"A completely ordinary {override} has a tiny everyday annoyance.",
                absurd_escalation="",
                ironic_punchline="",
                status="Override",
                col_map={},
            )

        ws = self.connect()
        try:
            rows = ws.get_all_values()
        except Exception as exc:
            raise RuntimeError(
                _redact_sheet_id(f"Failed reading Google Sheet rows: {exc}", self.sheet_id)
            ) from None
        header_row_idx, col_map = find_header_row(rows)

        if override:
            norm_override = _normalize(override)
            for idx in range(header_row_idx + 1, len(rows) + 1):
                row = rows[idx - 1]
                sr_no = _cell(row, col_map, "Sr. No.")
                topic = _cell(row, col_map, "Topic / Everyday Object")
                if not topic:
                    continue
                if _normalize(sr_no) == norm_override or norm_override in _normalize(topic):
                    return TopicSelection(
                        row_index=idx,
                        sr_no=sr_no,
                        topic=topic,
                        starting_problem=_cell(row, col_map, "Starting Problem"),
                        absurd_escalation=_cell(row, col_map, "Absurd 3D Escalation"),
                        ironic_punchline=_cell(row, col_map, "Ironic Punchline"),
                        status=_cell(row, col_map, "Status"),
                        col_map=col_map,
                    )
            return TopicSelection(
                row_index=None,
                sr_no="OVERRIDE",
                topic=override,
                starting_problem=f"A completely ordinary {override} has a minor everyday flaw.",
                absurd_escalation="",
                ironic_punchline="",
                status="Override",
                col_map=col_map,
            )

        for idx in range(header_row_idx + 1, len(rows) + 1):
            row = rows[idx - 1]
            topic = _cell(row, col_map, "Topic / Everyday Object")
            status = _cell(row, col_map, "Status")
            if topic and _normalize(status) == "pending":
                return TopicSelection(
                    row_index=idx,
                    sr_no=_cell(row, col_map, "Sr. No."),
                    topic=topic,
                    starting_problem=_cell(row, col_map, "Starting Problem"),
                    absurd_escalation=_cell(row, col_map, "Absurd 3D Escalation"),
                    ironic_punchline=_cell(row, col_map, "Ironic Punchline"),
                    status=status,
                    col_map=col_map,
                )

        raise RuntimeError(
            f"No rows with Status='Pending' found in tab '{self.sheet_tab}'."
        )

    def _update_fields(self, selection: TopicSelection, updates: dict[str, str]) -> None:
        if self.dry_run:
            print(f"[sheets] DRY_RUN=true -> skipping sheet update: {updates}", flush=True)
            return
        if selection.row_index is None:
            print(f"[sheets] No sheet row attached (custom override) -> skipping update: {updates}", flush=True)
            return

        ws = self.connect()
        batch_data = []
        for col_name, value in updates.items():
            col_idx = selection.col_map.get(col_name)
            if col_idx is None:
                print(f"[sheets] Warning: column '{col_name}' not found in header map; skipping.", flush=True)
                continue
            a1 = gspread.utils.rowcol_to_a1(selection.row_index, col_idx)
            batch_data.append({"range": a1, "values": [[value]]})

        if batch_data:
            try:
                ws.batch_update(batch_data, value_input_option="USER_ENTERED")
            except Exception as exc:
                raise RuntimeError(
                    _redact_sheet_id(
                        f"Failed updating Google Sheet row {selection.row_index}: {exc}",
                        self.sheet_id,
                    )
                ) from None
            print(f"[sheets] Updated row {selection.row_index}: {updates}", flush=True)

    def mark_in_progress(self, selection: TopicSelection) -> None:
        self._update_fields(selection, {"Status": "In Progress"})

    def mark_pending(self, selection: TopicSelection) -> None:
        """Reset Status back to Pending (no-op on sheet when DRY_RUN=true)."""
        self._update_fields(selection, {"Status": "Pending"})

    def mark_published(
        self,
        selection: TopicSelection,
        video_url: str,
        published_date: str | None = None,
    ) -> None:
        date_str = published_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
        self._update_fields(
            selection,
            {
                "Status": "Published",
                "Video URL": video_url,
                "Published Date": date_str,
            },
        )

    def mark_failed(self, selection: TopicSelection) -> None:
        self._update_fields(selection, {"Status": "Failed"})


def main() -> None:
    os.makedirs("data", exist_ok=True)
    client = SheetsClient()
    selection = client.select_topic()
    out_path = os.path.join("data", "topic.json")
    with open(out_path, "w", encoding="utf-8") as f:
        json.dump(selection.to_dict(), f, indent=2)
    print(json.dumps(selection.to_dict(), indent=2), flush=True)


if __name__ == "__main__":
    main()
