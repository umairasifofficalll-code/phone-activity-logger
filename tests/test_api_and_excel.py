"""Automated API and Excel verification tests for Phone Activity Logger."""

from __future__ import annotations

import os
from pathlib import Path

import openpyxl
import pytest
from fastapi.testclient import TestClient

import backend.excel_exporter as excel_exporter
from backend.app import create_app


@pytest.fixture()
def client_env(tmp_path: Path):
    app = create_app(data_dir=tmp_path)
    client = TestClient(app)
    api_key = app.state.config.api_key
    return client, api_key, tmp_path


def test_health_and_api_key_enforcement(client_env):
    client, api_key, _ = client_env

    # Health is public
    r = client.get("/api/health")
    assert r.status_code == 200
    assert r.json()["status"] == "ok"

    # Protected endpoints reject missing/bad keys
    assert client.get("/api/stats").status_code == 401
    assert client.get("/api/stats", headers={"X-API-Key": "wrong"}).status_code == 401

    # Header auth works
    r_hdr = client.get("/api/stats", headers={"X-API-Key": api_key})
    assert r_hdr.status_code == 200

    # Query param auth works
    r_q = client.get(f"/api/stats?api_key={api_key}")
    assert r_q.status_code == 200


def test_pairing_info_localhost_only(client_env):
    client, api_key, _ = client_env

    r_ok = client.get("/api/pairing-info")
    assert r_ok.status_code == 200
    body = r_ok.json()
    assert body["api_key"] == api_key
    assert f"#key={api_key}" in body["pairing_url"]
    assert body["qr_data_uri"].startswith("data:image/png;base64,")

    # Non-localhost client must be blocked
    remote_client = TestClient(client.app, client=("203.0.113.10", 51234))
    r_blocked = remote_client.get("/api/pairing-info")
    assert r_blocked.status_code == 403


def test_batch_sync_deduplication_and_excel_contents(client_env):
    client, api_key, data_dir = client_env
    headers = {"X-API-Key": api_key}

    payload = {
        "source": "android-test",
        "device": "Pixel 8",
        "app_usage": [
            {
                "date": "2026-12-01",
                "start_time": "09:00:00",
                "end_time": "09:15:00",
                "app_name": "WhatsApp",
                "package_name": "com.whatsapp",
                "duration_sec": 900,
                "category": "Messaging",
                "device": "Pixel 8",
            }
        ],
        "calls_sms": [
            {
                "date": "2026-12-01",
                "time": "10:05:00",
                "timestamp": "2026-12-01 10:05:00",
                "record_type": "call",
                "direction": "incoming",
                "contact_name": "Ali",
                "contact_number": "+923001234567",
                "duration_sec": 120,
                "summary": "Project discussion",
                "device": "Pixel 8",
            },
            {
                "date": "2026-12-01",
                "time": "10:20:00",
                "timestamp": "2026-12-01 10:20:00",
                "record_type": "sms",
                "direction": "outgoing",
                "contact_name": "Sara",
                "contact_number": "+923009876543",
                "duration_sec": 0,
                "summary": "Reached office",
                "device": "Pixel 8",
            },
        ],
        "tasks": [
            {
                "client_id": "task-101",
                "title": "Submit client invoice",
                "category": "Work",
                "priority": "High",
                "status": "Done",
                "notes": "Sent via email",
            }
        ],
    }

    r1 = client.post("/api/sync/batch", json=payload, headers=headers)
    assert r1.status_code == 200
    d1 = r1.json()
    assert d1["added"] == 4
    assert d1["skipped"] == 0
    assert d1["excel_updated"] is True
    assert d1["excel_locked"] is False

    # Re-submitting exact same batch deduplicates app_usage and calls_sms
    r2 = client.post("/api/sync/batch", json=payload, headers=headers)
    assert r2.status_code == 200
    d2 = r2.json()
    assert d2["details"]["app_added"] == 0
    assert d2["details"]["app_skipped"] == 1
    assert d2["details"]["calls_sms_added"] == 0
    assert d2["details"]["calls_sms_skipped"] == 2

    # Verify Excel workbook structure and contents
    excel_file = data_dir / "Phone_Activity_Log.xlsx"
    assert excel_file.exists()
    wb = openpyxl.load_workbook(excel_file, data_only=False)
    assert wb.sheetnames == ["Summary", "App_Usage", "Tasks_Done", "Calls_SMS"]

    ws_sum = wb["Summary"]
    assert str(ws_sum["C5"].value).startswith("=COUNTA(App_Usage!")
    assert str(ws_sum["C10"].value).startswith("=COUNTIF(Tasks_Done!")

    ws_apps = wb["App_Usage"]
    assert ws_apps["D2"].value == "WhatsApp"
    assert ws_apps["F2"].value == 15.0

    ws_tasks = wb["Tasks_Done"]
    assert ws_tasks["B2"].value == "Submit client invoice"
    assert ws_tasks["E2"].value == "Done"

    ws_calls = wb["Calls_SMS"]
    assert ws_calls.max_row == 3


def test_tasks_crud_lifecycle(client_env):
    client, api_key, _ = client_env
    headers = {"X-API-Key": api_key}

    # Create Active task
    r_create = client.post(
        "/api/tasks",
        json={"title": "Review quarterly report", "category": "Work", "priority": "High", "status": "Active"},
        headers=headers,
    )
    assert r_create.status_code == 200
    task = r_create.json()["item"]
    task_id = task["id"]
    assert task["status"] == "Active"
    assert task["completed_at"] is None

    # Mark Done
    r_patch = client.patch(f"/api/tasks/{task_id}", json={"status": "Done"}, headers=headers)
    assert r_patch.status_code == 200
    done_task = r_patch.json()["item"]
    assert done_task["status"] == "Done"
    assert done_task["completed_at"] is not None

    # Filter by status
    r_done = client.get("/api/tasks?status=Done", headers=headers)
    assert len(r_done.json()["items"]) == 1
    r_active = client.get("/api/tasks?status=Active", headers=headers)
    assert len(r_active.json()["items"]) == 0

    # Delete
    r_del = client.delete(f"/api/tasks/{task_id}", headers=headers)
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True


def test_macrodroid_webhooks(client_env):
    client, api_key, _ = client_env
    headers = {"X-API-Key": api_key}

    for body in [
        {"event_type": "app", "app_name": "YouTube", "duration_sec": 300},
        {"event_type": "call", "direction": "missed", "contact_name": "Mom", "contact_number": "111222"},
        {"event_type": "sms", "direction": "incoming", "contact_name": "Bank", "summary": "OTP 1234"},
        {"event_type": "task", "title": "Paid electricity bill", "status": "Done"},
    ]:
        r = client.post("/api/webhooks/macrodroid", json=body, headers=headers)
        assert r.status_code == 200
        assert r.json()["added"] == 1

    # Also test GET query param webhook
    r_get = client.get(
        f"/api/webhooks/macrodroid?api_key={api_key}&event_type=task&title=Quick+Note&status=Active"
    )
    assert r_get.status_code == 200
    assert r_get.json()["added"] == 1


def test_excel_file_lock_fallback(client_env, monkeypatch):
    client, api_key, data_dir = client_env
    headers = {"X-API-Key": api_key}

    real_replace = os.replace

    def flaky_replace(src, dst):
        if str(dst).endswith("Phone_Activity_Log.xlsx"):
            raise PermissionError("Simulated Excel open lock")
        return real_replace(src, dst)

    monkeypatch.setattr(excel_exporter.os, "replace", flaky_replace)

    r = client.post(
        "/api/tasks",
        json={"title": "Logged while Excel open", "status": "Active"},
        headers=headers,
    )
    assert r.status_code == 200
    body = r.json()
    assert body["excel_locked"] is True
    assert body["excel_path"].endswith("Phone_Activity_Log_latest.xlsx")
    assert (data_dir / "Phone_Activity_Log_latest.xlsx").exists()
