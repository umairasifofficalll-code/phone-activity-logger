"""FastAPI application for Phone Activity Logger."""

from __future__ import annotations

import base64
import io
import socket
from datetime import datetime
from pathlib import Path
from typing import Any, Optional

import qrcode
from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request, status
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.staticfiles import StaticFiles

from backend.config import AppConfig, load_config
from backend.database import ActivityDatabase
from backend.excel_exporter import export_workbook
from backend.models import (
    AppUsageIn,
    BatchSyncRequest,
    CallSmsIn,
    MacroDroidWebhook,
    PublicUrlIn,
    SyncResponse,
    TaskIn,
    TaskUpdate,
)

FRONTEND_DIR = Path(__file__).resolve().parent.parent / "frontend"
LOCALHOST_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}


def _get_lan_ips() -> list[str]:
    ips: list[str] = []
    try:
        hostname = socket.gethostname()
        for info in socket.getaddrinfo(hostname, None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
            s.connect(("8.8.8.8", 80))
            ip = s.getsockname()[0]
            if ip and not ip.startswith("127.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def _build_qr_data_uri(payload: str) -> str:
    qr = qrcode.QRCode(version=1, box_size=8, border=2)
    qr.add_data(payload)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#0F172A", back_color="#FFFFFF")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    encoded = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{encoded}"


def create_app(data_dir: Optional[Path] = None) -> FastAPI:
    cfg: AppConfig = load_config(data_dir=data_dir)
    db = ActivityDatabase(cfg.db_path)

    state: dict[str, Any] = {
        "excel_locked": False,
        "last_excel_path": str(cfg.excel_path),
    }

    # Ensure initial Excel workbook exists on startup
    if not cfg.excel_path.exists():
        _, locked, written = export_workbook(db, cfg.excel_path, cfg.excel_fallback_path)
        state["excel_locked"] = locked
        state["last_excel_path"] = written

    app = FastAPI(title="Phone Activity Logger", version="1.0.0")
    app.state.config = cfg
    app.state.db = db
    app.state.excel_state = state

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=False,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if FRONTEND_DIR.exists():
        app.mount("/static", StaticFiles(directory=str(FRONTEND_DIR)), name="static")

    def require_api_key(
        x_api_key: Optional[str] = Header(default=None, alias="X-API-Key"),
        api_key: Optional[str] = Query(default=None),
    ) -> str:
        provided = x_api_key or api_key
        if not provided or provided != cfg.api_key:
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing API key",
            )
        return provided

    def require_localhost(request: Request) -> None:
        client_host = request.client.host if request.client else ""
        if client_host not in LOCALHOST_HOSTS:
            raise HTTPException(
                status_code=status.HTTP_403_FORBIDDEN,
                detail="This endpoint is only accessible from the laptop itself",
            )

    def _rebuild_excel() -> tuple[bool, bool, str]:
        updated, locked, written = export_workbook(db, cfg.excel_path, cfg.excel_fallback_path)
        state["excel_locked"] = locked
        state["last_excel_path"] = written
        return updated, locked, written

    @app.get("/", response_class=HTMLResponse)
    def serve_index() -> HTMLResponse:
        index_file = FRONTEND_DIR / "index.html"
        if not index_file.exists():
            return HTMLResponse("<h1>Phone Activity Logger</h1><p>Frontend not found.</p>")
        return HTMLResponse(index_file.read_text(encoding="utf-8"))

    @app.get("/api/health")
    def health() -> dict[str, Any]:
        return {"status": "ok", "version": "1.0.0"}

    @app.get("/api/pairing-info", dependencies=[Depends(require_localhost)])
    def pairing_info() -> dict[str, Any]:
        lan_ips = _get_lan_ips()
        local_urls = [f"http://127.0.0.1:{cfg.port}"] + [
            f"http://{ip}:{cfg.port}" for ip in lan_ips
        ]
        base_url = (cfg.public_url or (local_urls[1] if len(local_urls) > 1 else local_urls[0])).rstrip("/")
        pairing_url = f"{base_url}/#key={cfg.api_key}"
        return {
            "api_key": cfg.api_key,
            "port": cfg.port,
            "local_urls": local_urls,
            "public_url": cfg.public_url,
            "pairing_url": pairing_url,
            "qr_data_uri": _build_qr_data_uri(pairing_url),
            "excel_path": str(cfg.excel_path),
            "excel_locked": state["excel_locked"],
        }

    @app.post("/api/admin/public-url", dependencies=[Depends(require_localhost)])
    def set_public_url(body: PublicUrlIn) -> dict[str, Any]:
        cfg.public_url = body.public_url.strip().rstrip("/") if body.public_url else None
        cfg.save()
        return {"public_url": cfg.public_url}

    @app.get("/api/stats", dependencies=[Depends(require_api_key)])
    def get_stats() -> dict[str, Any]:
        stats = db.get_stats()
        stats["excel_path"] = str(cfg.excel_path)
        stats["excel_fallback_path"] = str(cfg.excel_fallback_path)
        stats["excel_locked"] = state["excel_locked"]
        stats["last_excel_path"] = state["last_excel_path"]
        stats["public_url"] = cfg.public_url
        return stats

    @app.post("/api/sync/batch", response_model=SyncResponse, dependencies=[Depends(require_api_key)])
    def batch_sync(payload: BatchSyncRequest, request: Request) -> SyncResponse:
        app_added, app_skipped = db.insert_app_usage(payload.app_usage, default_device=payload.device)
        call_added, call_skipped = db.insert_calls_sms(payload.calls_sms, default_device=payload.device)
        task_added, task_updated, _ = db.upsert_tasks(payload.tasks)

        total_added = app_added + call_added + task_added + task_updated
        total_skipped = app_skipped + call_skipped

        client_ip = request.client.host if request.client else ""
        db.log_sync(payload.source, total_added, total_skipped, client_ip=client_ip)
        updated, locked, written = _rebuild_excel()

        return SyncResponse(
            added=total_added,
            skipped=total_skipped,
            excel_updated=updated,
            excel_locked=locked,
            excel_path=written,
            details={
                "app_added": app_added,
                "app_skipped": app_skipped,
                "calls_sms_added": call_added,
                "calls_sms_skipped": call_skipped,
                "tasks_added": task_added,
                "tasks_updated": task_updated,
            },
        )

    @app.get("/api/app-usage", dependencies=[Depends(require_api_key)])
    def get_app_usage(date: Optional[str] = None, limit: int = 500) -> dict[str, Any]:
        return {"items": db.list_app_usage(date=date, limit=limit)}

    @app.post("/api/app-usage", response_model=SyncResponse, dependencies=[Depends(require_api_key)])
    def add_app_usage(item: AppUsageIn, request: Request) -> SyncResponse:
        added, skipped = db.insert_app_usage([item], default_device=item.device)
        client_ip = request.client.host if request.client else ""
        db.log_sync("manual-app", added, skipped, client_ip=client_ip)
        updated, locked, written = _rebuild_excel()
        return SyncResponse(added=added, skipped=skipped, excel_updated=updated, excel_locked=locked, excel_path=written)

    @app.get("/api/calls-sms", dependencies=[Depends(require_api_key)])
    def get_calls_sms(
        record_type: Optional[str] = None,
        date: Optional[str] = None,
        limit: int = 500,
    ) -> dict[str, Any]:
        return {"items": db.list_calls_sms(record_type=record_type, date=date, limit=limit)}

    @app.post("/api/calls-sms", response_model=SyncResponse, dependencies=[Depends(require_api_key)])
    def add_calls_sms(item: CallSmsIn, request: Request) -> SyncResponse:
        added, skipped = db.insert_calls_sms([item], default_device=item.device)
        client_ip = request.client.host if request.client else ""
        db.log_sync("manual-call-sms", added, skipped, client_ip=client_ip)
        updated, locked, written = _rebuild_excel()
        return SyncResponse(added=added, skipped=skipped, excel_updated=updated, excel_locked=locked, excel_path=written)

    @app.get("/api/tasks", dependencies=[Depends(require_api_key)])
    def get_tasks(status_filter: Optional[str] = Query(default=None, alias="status"), limit: int = 500) -> dict[str, Any]:
        return {"items": db.list_tasks(status=status_filter, limit=limit)}

    @app.post("/api/tasks", dependencies=[Depends(require_api_key)])
    def create_task(task: TaskIn, request: Request) -> dict[str, Any]:
        added, upd, rows = db.upsert_tasks([task])
        client_ip = request.client.host if request.client else ""
        db.log_sync("task-create", added + upd, 0, client_ip=client_ip)
        _, locked, written = _rebuild_excel()
        return {
            "item": rows[0] if rows else None,
            "excel_locked": locked,
            "excel_path": written,
        }

    @app.patch("/api/tasks/{task_id}", dependencies=[Depends(require_api_key)])
    def patch_task(task_id: int, patch: TaskUpdate, request: Request) -> dict[str, Any]:
        row = db.update_task(task_id, patch)
        if not row:
            raise HTTPException(status_code=404, detail="Task not found")
        client_ip = request.client.host if request.client else ""
        db.log_sync("task-update", 1, 0, client_ip=client_ip)
        _, locked, written = _rebuild_excel()
        return {"item": row, "excel_locked": locked, "excel_path": written}

    @app.delete("/api/tasks/{task_id}", dependencies=[Depends(require_api_key)])
    def delete_task(task_id: int, request: Request) -> dict[str, Any]:
        deleted = db.delete_task(task_id)
        if not deleted:
            raise HTTPException(status_code=404, detail="Task not found")
        client_ip = request.client.host if request.client else ""
        db.log_sync("task-delete", 0, 0, client_ip=client_ip)
        _, locked, written = _rebuild_excel()
        return {"deleted": True, "excel_locked": locked, "excel_path": written}

    @app.api_route("/api/webhooks/macrodroid", methods=["POST", "GET"], response_model=SyncResponse, dependencies=[Depends(require_api_key)])
    async def macrodroid_webhook(request: Request) -> SyncResponse:
        data: dict[str, Any] = dict(request.query_params)
        if request.method == "POST":
            try:
                body = await request.json()
                if isinstance(body, dict):
                    data.update({k: v for k, v in body.items() if v is not None})
            except Exception:
                pass

        # Remove auth query param before validation
        data.pop("api_key", None)
        webhook = MacroDroidWebhook(**data)

        now = datetime.now()
        date_str = now.strftime("%Y-%m-%d")
        time_str = now.strftime("%H:%M:%S")
        if webhook.timestamp and " " in webhook.timestamp:
            parts = webhook.timestamp.split(" ", 1)
            date_str, time_str = parts[0], parts[1]

        added = 0
        skipped = 0
        if webhook.event_type == "app":
            item = AppUsageIn(
                date=date_str,
                start_time=time_str,
                end_time=time_str,
                app_name=webhook.app_name or webhook.title or "Unknown App",
                package_name=webhook.package_name or "macrodroid",
                duration_sec=webhook.duration_sec,
                category=webhook.category,
                device=webhook.device,
            )
            added, skipped = db.insert_app_usage([item], default_device=webhook.device)
        elif webhook.event_type in ("call", "sms"):
            item = CallSmsIn(
                date=date_str,
                time=time_str,
                timestamp=webhook.timestamp or f"{date_str} {time_str}",
                record_type=webhook.event_type,
                direction=webhook.direction,
                contact_name=webhook.contact_name,
                contact_number=webhook.contact_number,
                duration_sec=webhook.duration_sec,
                summary=webhook.summary or webhook.title,
                device=webhook.device,
            )
            added, skipped = db.insert_calls_sms([item], default_device=webhook.device)
        elif webhook.event_type == "task":
            task = TaskIn(
                title=webhook.title or webhook.summary or "Phone Task",
                category=webhook.category,
                priority=webhook.priority,
                status=webhook.status,
                notes=webhook.notes,
            )
            t_added, t_upd, _ = db.upsert_tasks([task])
            added = t_added + t_upd

        client_ip = request.client.host if request.client else ""
        db.log_sync("macrodroid", added, skipped, client_ip=client_ip)
        updated, locked, written = _rebuild_excel()
        return SyncResponse(
            added=added,
            skipped=skipped,
            excel_updated=updated,
            excel_locked=locked,
            excel_path=written,
        )

    @app.post("/api/excel/rebuild", dependencies=[Depends(require_api_key)])
    def rebuild_excel() -> dict[str, Any]:
        updated, locked, written = _rebuild_excel()
        return {
            "excel_updated": updated,
            "excel_locked": locked,
            "excel_path": written,
        }

    @app.get("/api/export/snapshot", dependencies=[Depends(require_api_key)])
    def export_snapshot() -> dict[str, Any]:
        return {
            "exported_at": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
            "app_usage": db.list_app_usage(limit=50000),
            "calls_sms": db.list_calls_sms(limit=50000),
            "tasks": db.list_tasks(limit=50000),
        }

    @app.get("/api/export/excel", dependencies=[Depends(require_api_key)])
    def download_excel() -> FileResponse:
        _, locked, written = _rebuild_excel()
        target = Path(written)
        if not target.exists():
            raise HTTPException(status_code=404, detail="Excel file not generated")
        filename = "Phone_Activity_Log_latest.xlsx" if locked else "Phone_Activity_Log.xlsx"
        return FileResponse(
            path=str(target),
            filename=filename,
            media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        )

    return app


app = create_app()
