"""Tests for the Windows laptop 24/7 cloud-to-Excel auto-sync script."""

from __future__ import annotations

from pathlib import Path

import httpx
import openpyxl

from scripts.laptop_cloud_sync import sync_once


def _mock_client(snapshot_payload: dict) -> httpx.Client:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/api/export/snapshot"
        assert request.headers.get("X-API-Key") == "cloud-secret-123"
        return httpx.Response(200, json=snapshot_payload)

    return httpx.Client(transport=httpx.MockTransport(handler))


def test_cloud_sync_imports_and_deduplicates(tmp_path: Path):
    snapshot = {
        "exported_at": "2026-12-01 18:10:00",
        "app_usage": [
            {
                "date": "2026-12-01",
                "start_time": "14:00:00",
                "end_time": "14:20:00",
                "app_name": "Instagram",
                "package_name": "com.instagram.android",
                "duration_sec": 1200,
                "category": "Social",
                "device": "Pixel 8",
            }
        ],
        "calls_sms": [
            {
                "date": "2026-12-01",
                "time": "15:00:00",
                "timestamp": "2026-12-01 15:00:00",
                "record_type": "call",
                "direction": "missed",
                "contact_name": "Client A",
                "contact_number": "+923001111111",
                "duration_sec": 0,
                "summary": "Missed call",
                "device": "Pixel 8",
            },
            {
                "date": "2026-12-01",
                "time": "15:05:00",
                "timestamp": "2026-12-01 15:05:00",
                "record_type": "sms",
                "direction": "incoming",
                "contact_name": "Bank",
                "contact_number": "8558",
                "duration_sec": 0,
                "summary": "Payment received",
                "device": "Pixel 8",
            },
        ],
        "tasks": [
            {
                "client_id": "cloud-t1",
                "title": "Completed task while laptop was off",
                "category": "Personal",
                "priority": "High",
                "status": "Done",
                "created_at": "2026-12-01 13:00:00",
                "completed_at": "2026-12-01 13:45:00",
                "notes": "Synced via Cloudflare D1",
            }
        ],
    }

    with _mock_client(snapshot) as client:
        res1 = sync_once(
            cloud_url="https://phone-activity-logger.example.workers.dev",
            cloud_api_key="cloud-secret-123",
            data_dir=tmp_path,
            http_client=client,
        )
        assert res1["app_added"] == 1
        assert res1["calls_sms_added"] == 2
        assert res1["tasks_added"] == 1
        assert res1["excel_updated"] is True
        assert res1["excel_locked"] is False

        # Second identical poll skips duplicates and writes zero extra rows
        res2 = sync_once(
            cloud_url="https://phone-activity-logger.example.workers.dev",
            cloud_api_key="cloud-secret-123",
            data_dir=tmp_path,
            http_client=client,
        )
        assert res2["app_added"] == 0
        assert res2["app_skipped"] == 1
        assert res2["calls_sms_added"] == 0
        assert res2["calls_sms_skipped"] == 2
        assert res2["tasks_added"] == 0
        assert res2["tasks_updated"] == 1

    excel_file = tmp_path / "Phone_Activity_Log.xlsx"
    assert excel_file.exists()
    wb = openpyxl.load_workbook(excel_file, data_only=False)
    assert wb.sheetnames == ["Summary", "App_Usage", "Tasks_Done", "Calls_SMS"]
    assert wb["App_Usage"].max_row == 2
    assert wb["App_Usage"]["D2"].value == "Instagram"
    assert wb["Tasks_Done"].max_row == 2
    assert wb["Tasks_Done"]["E2"].value == "Done"
    assert wb["Calls_SMS"].max_row == 3
