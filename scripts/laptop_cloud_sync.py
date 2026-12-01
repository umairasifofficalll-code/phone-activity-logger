"""Windows laptop auto-sync agent: pulls 24/7 Cloudflare D1 logs into local Excel."""

from __future__ import annotations

import argparse
import sys
import time
from pathlib import Path
from typing import Any, Optional

import httpx

PROJECT_ROOT = Path(__file__).resolve().parent.parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from backend.config import load_config
from backend.database import ActivityDatabase
from backend.excel_exporter import export_workbook
from backend.models import AppUsageIn, CallSmsIn, TaskIn


def _normalize_task_priority(val: Any) -> str:
    return val if val in ("Low", "Medium", "High") else "Medium"


def _normalize_task_status(val: Any) -> str:
    return "Done" if val == "Done" else "Active"


def _normalize_direction(val: Any) -> str:
    return val if val in ("incoming", "outgoing", "missed", "rejected", "unknown") else "unknown"


def sync_once(
    cloud_url: str,
    cloud_api_key: str,
    data_dir: Optional[Path] = None,
    http_client: Optional[httpx.Client] = None,
) -> dict[str, Any]:
    """Fetch snapshot from 24/7 Cloudflare Worker and merge into local SQLite + Excel."""
    base_url = cloud_url.strip().rstrip("/")
    if not base_url:
        raise ValueError("cloud_url is required")
    if not cloud_api_key.strip():
        raise ValueError("cloud_api_key is required")

    cfg = load_config(data_dir=data_dir)
    db = ActivityDatabase(cfg.db_path)

    owns_client = http_client is None
    client = http_client or httpx.Client(timeout=30.0)
    try:
        resp = client.get(
            f"{base_url}/api/export/snapshot",
            headers={"X-API-Key": cloud_api_key.strip()},
        )
        resp.raise_for_status()
        snapshot = resp.json()
    finally:
        if owns_client:
            client.close()

    app_items = [
        AppUsageIn(
            date=str(r.get("date") or "1970-01-01"),
            start_time=str(r.get("start_time") or "00:00:00"),
            end_time=str(r.get("end_time") or ""),
            app_name=str(r.get("app_name") or "Unknown App"),
            package_name=str(r.get("package_name") or "unknown"),
            duration_sec=max(0, int(r.get("duration_sec") or 0)),
            category=str(r.get("category") or "General"),
            device=str(r.get("device") or "Android"),
        )
        for r in snapshot.get("app_usage", [])
    ]

    call_items = [
        CallSmsIn(
            date=str(r.get("date") or "1970-01-01"),
            time=str(r.get("time") or ""),
            timestamp=str(r.get("timestamp") or ""),
            record_type="sms" if r.get("record_type") == "sms" else "call",
            direction=_normalize_direction(r.get("direction")),
            contact_name=str(r.get("contact_name") or ""),
            contact_number=str(r.get("contact_number") or ""),
            duration_sec=max(0, int(r.get("duration_sec") or 0)),
            summary=str(r.get("summary") or ""),
            device=str(r.get("device") or "Android"),
        )
        for r in snapshot.get("calls_sms", [])
    ]

    task_items = [
        TaskIn(
            client_id=r.get("client_id"),
            title=str(r.get("title") or "Untitled Task"),
            category=str(r.get("category") or "General"),
            priority=_normalize_task_priority(r.get("priority")),
            status=_normalize_task_status(r.get("status")),
            created_at=r.get("created_at"),
            completed_at=r.get("completed_at"),
            notes=str(r.get("notes") or ""),
        )
        for r in snapshot.get("tasks", [])
    ]

    app_added, app_skipped = db.insert_app_usage(app_items)
    calls_added, calls_skipped = db.insert_calls_sms(call_items)
    tasks_added, tasks_updated, _ = db.upsert_tasks(task_items)

    total_added = app_added + calls_added + tasks_added + tasks_updated
    total_skipped = app_skipped + calls_skipped
    db.log_sync("cloudflare-pull", total_added, total_skipped, client_ip="cloud")

    updated, locked, written = export_workbook(db, cfg.excel_path, cfg.excel_fallback_path)
    return {
        "app_added": app_added,
        "app_skipped": app_skipped,
        "calls_sms_added": calls_added,
        "calls_sms_skipped": calls_skipped,
        "tasks_added": tasks_added,
        "tasks_updated": tasks_updated,
        "excel_updated": updated,
        "excel_locked": locked,
        "excel_path": written,
    }


def main() -> int:
    parser = argparse.ArgumentParser(description="Sync 24/7 Cloudflare D1 logs into Laptop Excel.")
    parser.add_argument("--url", help="Cloudflare Worker base URL (overrides data/config.json)")
    parser.add_argument("--api-key", help="Cloudflare Worker API key (overrides data/config.json)")
    parser.add_argument("--once", action="store_true", help="Run a single sync and exit")
    parser.add_argument("--interval", type=int, default=60, help="Polling interval in seconds (default: 60)")
    args = parser.parse_args()

    cfg = load_config()
    cloud_url = (args.url or cfg.cloud_url or "").strip()
    cloud_api_key = (args.api_key or cfg.cloud_api_key or cfg.api_key or "").strip()

    if not cloud_url:
        print("Error: cloud_url is not configured in data/config.json and --url was not provided.", file=sys.stderr)
        return 1

    if args.url or args.api_key:
        cfg.cloud_url = cloud_url
        cfg.cloud_api_key = cloud_api_key
        cfg.save()

    while True:
        try:
            res = sync_once(cloud_url, cloud_api_key)
            print(
                f"[CloudSync] +{res['app_added']} apps, +{res['calls_sms_added']} calls/sms, "
                f"+{res['tasks_added']}/{res['tasks_updated']} tasks -> {res['excel_path']}"
            )
        except Exception as exc:
            print(f"[CloudSync] Sync paused (offline or error): {exc}", file=sys.stderr)

        if args.once:
            break
        time.sleep(max(10, args.interval))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
