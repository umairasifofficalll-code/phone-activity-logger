"""Formatted multi-sheet Excel exporter for Phone Activity Logger."""

from __future__ import annotations

import os
from datetime import datetime
from pathlib import Path
from typing import Any

from openpyxl import Workbook
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from backend.database import ActivityDatabase

HEADER_FILL = PatternFill(start_color="1E293B", end_color="1E293B", fill_type="solid")
HEADER_FONT = Font(name="Calibri", size=11, bold=True, color="FFFFFF")

TITLE_FILL = PatternFill(start_color="0F172A", end_color="0F172A", fill_type="solid")
TITLE_FONT = Font(name="Calibri", size=15, bold=True, color="FFFFFF")

SUBTITLE_FONT = Font(name="Calibri", size=10, italic=True, color="475569")
SECTION_FILL = PatternFill(start_color="E2E8F0", end_color="E2E8F0", fill_type="solid")
SECTION_FONT = Font(name="Calibri", size=11, bold=True, color="0F172A")

ZEBRA_FILL = PatternFill(start_color="F8FAFC", end_color="F8FAFC", fill_type="solid")
DONE_FILL = PatternFill(start_color="DCFCE7", end_color="DCFCE7", fill_type="solid")
DONE_FONT = Font(name="Calibri", size=10, bold=True, color="166534")
ACTIVE_FILL = PatternFill(start_color="FEF3C7", end_color="FEF3C7", fill_type="solid")
ACTIVE_FONT = Font(name="Calibri", size=10, bold=True, color="92400E")
MISSED_FILL = PatternFill(start_color="FEE2E2", end_color="FEE2E2", fill_type="solid")
MISSED_FONT = Font(name="Calibri", size=10, bold=True, color="991B1B")

BODY_FONT = Font(name="Calibri", size=10, color="0F172A")
METRIC_FONT = Font(name="Calibri", size=11, bold=True, color="1E293B")

THIN_BORDER = Border(
    left=Side(style="thin", color="CBD5E1"),
    right=Side(style="thin", color="CBD5E1"),
    top=Side(style="thin", color="CBD5E1"),
    bottom=Side(style="thin", color="CBD5E1"),
)


def _style_table_sheet(
    ws: Any,
    headers: list[str],
    rows: list[list[Any]],
    col_widths: list[int],
    status_col_idx: int | None = None,
    direction_col_idx: int | None = None,
) -> None:
    """Apply consistent headers, zebra striping, borders, freeze pane, and auto-filter."""
    ws.views.sheetView[0].showGridLines = True
    ws.append(headers)

    for col_i in range(1, len(headers) + 1):
        cell = ws.cell(row=1, column=col_i)
        cell.fill = HEADER_FILL
        cell.font = HEADER_FONT
        cell.alignment = Alignment(horizontal="left", vertical="center")
        cell.border = THIN_BORDER
    ws.row_dimensions[1].height = 24

    for row_offset, values in enumerate(rows, start=2):
        ws.append(values)
        is_zebra = row_offset % 2 == 1
        for col_i in range(1, len(headers) + 1):
            cell = ws.cell(row=row_offset, column=col_i)
            cell.font = BODY_FONT
            cell.border = THIN_BORDER
            cell.alignment = Alignment(horizontal="left", vertical="center", wrap_text=False)
            if is_zebra:
                cell.fill = ZEBRA_FILL

        if status_col_idx is not None:
            sc = ws.cell(row=row_offset, column=status_col_idx)
            val = str(sc.value or "")
            if val == "Done":
                sc.fill = DONE_FILL
                sc.font = DONE_FONT
                sc.alignment = Alignment(horizontal="center", vertical="center")
            elif val == "Active":
                sc.fill = ACTIVE_FILL
                sc.font = ACTIVE_FONT
                sc.alignment = Alignment(horizontal="center", vertical="center")

        if direction_col_idx is not None:
            dc = ws.cell(row=row_offset, column=direction_col_idx)
            if str(dc.value or "").lower() == "missed":
                dc.fill = MISSED_FILL
                dc.font = MISSED_FONT

    ws.freeze_panes = "A2"
    last_col = get_column_letter(len(headers))
    last_row = max(len(rows) + 1, 2)
    ws.auto_filter.ref = f"A1:{last_col}{last_row}"

    for idx, width in enumerate(col_widths, start=1):
        ws.column_dimensions[get_column_letter(idx)].width = width


def _build_summary_sheet(ws: Any, last_updated: str) -> None:
    """Create a formula-driven Summary sheet compatible with all Excel versions."""
    ws.views.sheetView[0].showGridLines = True
    ws.merge_cells("A1:D1")
    ws["A1"] = "Phone Activity & Tasks Master Log"
    ws["A1"].fill = TITLE_FILL
    ws["A1"].font = TITLE_FONT
    ws["A1"].alignment = Alignment(horizontal="left", vertical="center", indent=1)
    ws.row_dimensions[1].height = 34

    ws.merge_cells("A2:D2")
    ws["A2"] = f"Last Updated: {last_updated}   |   Auto-synced from Android & Web"
    ws["A2"].font = SUBTITLE_FONT
    ws.row_dimensions[2].height = 20

    headers = ["Category", "Metric", "Value", "Notes"]
    for col_i, h in enumerate(headers, start=1):
        c = ws.cell(row=4, column=col_i, value=h)
        c.fill = HEADER_FILL
        c.font = HEADER_FONT
        c.alignment = Alignment(horizontal="left", vertical="center")
        c.border = THIN_BORDER
    ws.row_dimensions[4].height = 24

    kpis = [
        ("App Usage", "Total App Sessions", "=COUNTA(App_Usage!A2:A50000)", "Logged foreground app sessions"),
        ("App Usage", "Total Screen Time (Minutes)", "=ROUND(SUM(App_Usage!F2:F50000), 2)", "Sum of recorded durations"),
        ("App Usage", "Total Screen Time (Hours)", "=ROUND(SUM(App_Usage!F2:F50000)/60, 2)", "Converted to hours"),
        ("Tasks Checklist", "Total Tasks", "=COUNTA(Tasks_Done!B2:B50000)", "All Active and Done items"),
        ("Tasks Checklist", "Active (Pending) Tasks", '=COUNTIF(Tasks_Done!E2:E50000, "Active")', "Still in progress"),
        ("Tasks Checklist", "Done (Completed) Tasks", '=COUNTIF(Tasks_Done!E2:E50000, "Done")', "Marked completed"),
        (
            "Tasks Checklist",
            "Completion Rate (%)",
            '=IFERROR(ROUND((COUNTIF(Tasks_Done!E2:E50000,"Done")/COUNTA(Tasks_Done!B2:B50000))*100,1),0)',
            "Percentage of tasks marked Done",
        ),
        ("Calls & SMS", "Total Phone Calls", '=COUNTIF(Calls_SMS!C2:C50000, "call")', "Incoming + Outgoing + Missed"),
        ("Calls & SMS", "Incoming Calls", '=COUNTIFS(Calls_SMS!C2:C50000,"call",Calls_SMS!D2:D50000,"incoming")', "Answered incoming calls"),
        ("Calls & SMS", "Outgoing Calls", '=COUNTIFS(Calls_SMS!C2:C50000,"call",Calls_SMS!D2:D50000,"outgoing")', "Dialed calls"),
        ("Calls & SMS", "Missed Calls", '=COUNTIFS(Calls_SMS!C2:C50000,"call",Calls_SMS!D2:D50000,"missed")', "Unanswered calls"),
        (
            "Calls & SMS",
            "Total Call Duration (Minutes)",
            '=ROUND(SUMIF(Calls_SMS!C2:C50000,"call",Calls_SMS!G2:G50000)/60, 2)',
            "Total talk time in minutes",
        ),
        ("Calls & SMS", "Total SMS Messages", '=COUNTIF(Calls_SMS!C2:C50000, "sms")', "Sent and received SMS"),
    ]

    for row_idx, (cat, metric, formula, note) in enumerate(kpis, start=5):
        vals = [cat, metric, formula, note]
        for col_i, val in enumerate(vals, start=1):
            cell = ws.cell(row=row_idx, column=col_i, value=val)
            cell.border = THIN_BORDER
            cell.font = METRIC_FONT if col_i == 3 else BODY_FONT
            if row_idx % 2 == 1:
                cell.fill = ZEBRA_FILL
            cell.alignment = Alignment(
                horizontal="right" if col_i == 3 else "left",
                vertical="center",
            )
        ws.row_dimensions[row_idx].height = 20

    ws.column_dimensions["A"].width = 20
    ws.column_dimensions["B"].width = 32
    ws.column_dimensions["C"].width = 18
    ws.column_dimensions["D"].width = 38


def export_workbook(
    db: ActivityDatabase,
    excel_path: Path,
    fallback_path: Path,
) -> tuple[bool, bool, str]:
    """Generate the formatted Excel workbook from SQLite data.

    Returns:
        (updated, excel_locked, path_written)
    """
    excel_path.parent.mkdir(parents=True, exist_ok=True)
    wb = Workbook()

    # 1. Summary
    ws_summary = wb.active
    ws_summary.title = "Summary"
    _build_summary_sheet(ws_summary, datetime.now().strftime("%Y-%m-%d %H:%M:%S"))

    # 2. App_Usage
    ws_apps = wb.create_sheet("App_Usage")
    app_rows = [
        [
            r["date"],
            r["start_time"],
            r["end_time"],
            r["app_name"],
            r["package_name"],
            round((r["duration_sec"] or 0) / 60.0, 2),
            r["category"],
            r["device"],
            r["synced_at"],
        ]
        for r in db.list_app_usage(limit=50000)
    ]
    _style_table_sheet(
        ws_apps,
        ["Date", "Start Time", "End Time", "App Name", "Package Name", "Duration (min)", "Category", "Device", "Synced At"],
        app_rows,
        [13, 12, 12, 24, 30, 15, 16, 16, 20],
    )

    # 3. Tasks_Done
    ws_tasks = wb.create_sheet("Tasks_Done")
    task_rows = [
        [
            r["id"],
            r["title"],
            r["category"],
            r["priority"],
            r["status"],
            r["created_at"],
            r["completed_at"] or "",
            r["notes"],
        ]
        for r in db.list_tasks(limit=50000)
    ]
    _style_table_sheet(
        ws_tasks,
        ["ID", "Task Title", "Category", "Priority", "Status", "Created At", "Completed At", "Notes"],
        task_rows,
        [8, 36, 16, 12, 12, 20, 20, 36],
        status_col_idx=5,
    )

    # 4. Calls_SMS
    ws_calls = wb.create_sheet("Calls_SMS")
    call_rows = [
        [
            r["date"],
            r["time"],
            r["record_type"],
            r["direction"],
            r["contact_name"],
            r["contact_number"],
            r["duration_sec"],
            r["summary"],
            r["device"],
            r["synced_at"],
        ]
        for r in db.list_calls_sms(limit=50000)
    ]
    _style_table_sheet(
        ws_calls,
        ["Date", "Time", "Type", "Direction", "Contact Name", "Phone Number", "Duration (sec)", "Summary / Preview", "Device", "Synced At"],
        call_rows,
        [13, 11, 10, 13, 22, 18, 15, 34, 15, 20],
        direction_col_idx=4,
    )

    tmp_path = excel_path.with_name(f".~tmp_{excel_path.name}")
    wb.save(str(tmp_path))

    try:
        os.replace(str(tmp_path), str(excel_path))
        return True, False, str(excel_path)
    except PermissionError:
        # Target workbook is open in Excel on Windows: write fallback without losing data
        try:
            if fallback_path.exists():
                fallback_path.unlink()
        except PermissionError:
            pass
        os.replace(str(tmp_path), str(fallback_path))
        return True, True, str(fallback_path)
