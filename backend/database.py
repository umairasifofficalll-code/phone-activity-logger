"""SQLite persistence layer for Phone Activity Logger."""

from __future__ import annotations

import hashlib
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional

from backend.models import AppUsageIn, CallSmsIn, TaskIn, TaskUpdate


def utc_now_iso() -> str:
    """Return current local-friendly ISO timestamp without microseconds."""
    return datetime.now().strftime("%Y-%m-%d %H:%M:%S")


def compute_event_hash(*parts: Any) -> str:
    """Create a deterministic SHA-256 hash for event deduplication."""
    normalized = "|".join(str(p or "").strip().lower() for p in parts)
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


class ActivityDatabase:
    """Encapsulates all SQLite reads and writes."""

    def __init__(self, db_path: Path) -> None:
        self.db_path = db_path
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.init_schema()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        conn = sqlite3.connect(str(self.db_path), timeout=15.0)
        conn.row_factory = sqlite3.Row
        try:
            yield conn
            conn.commit()
        finally:
            conn.close()

    def init_schema(self) -> None:
        with self._connect() as conn:
            conn.executescript(
                """
                CREATE TABLE IF NOT EXISTS app_usage (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_hash TEXT UNIQUE,
                    date TEXT NOT NULL,
                    start_time TEXT NOT NULL,
                    end_time TEXT NOT NULL DEFAULT '',
                    app_name TEXT NOT NULL,
                    package_name TEXT NOT NULL DEFAULT 'unknown',
                    duration_sec INTEGER NOT NULL DEFAULT 0,
                    category TEXT NOT NULL DEFAULT 'General',
                    device TEXT NOT NULL DEFAULT 'Android',
                    synced_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS tasks (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    client_id TEXT UNIQUE,
                    title TEXT NOT NULL,
                    category TEXT NOT NULL DEFAULT 'General',
                    priority TEXT NOT NULL DEFAULT 'Medium',
                    status TEXT NOT NULL DEFAULT 'Active',
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    notes TEXT NOT NULL DEFAULT '',
                    updated_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS calls_sms (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_hash TEXT UNIQUE,
                    date TEXT NOT NULL,
                    time TEXT NOT NULL DEFAULT '',
                    timestamp TEXT NOT NULL DEFAULT '',
                    record_type TEXT NOT NULL,
                    direction TEXT NOT NULL DEFAULT 'unknown',
                    contact_name TEXT NOT NULL DEFAULT '',
                    contact_number TEXT NOT NULL DEFAULT '',
                    duration_sec INTEGER NOT NULL DEFAULT 0,
                    summary TEXT NOT NULL DEFAULT '',
                    device TEXT NOT NULL DEFAULT 'Android',
                    synced_at TEXT NOT NULL
                );

                CREATE TABLE IF NOT EXISTS sync_log (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    synced_at TEXT NOT NULL,
                    source TEXT NOT NULL,
                    records_added INTEGER NOT NULL DEFAULT 0,
                    records_skipped INTEGER NOT NULL DEFAULT 0,
                    client_ip TEXT NOT NULL DEFAULT ''
                );
                """
            )

    # ------------------------------------------------------------------
    # App Usage
    # ------------------------------------------------------------------
    def insert_app_usage(self, items: list[AppUsageIn], default_device: str = "Android") -> tuple[int, int]:
        added = 0
        skipped = 0
        now = utc_now_iso()
        with self._connect() as conn:
            for item in items:
                device = item.device or default_device
                ehash = compute_event_hash(
                    "app",
                    item.date,
                    item.start_time,
                    item.end_time,
                    item.package_name,
                    item.app_name,
                    item.duration_sec,
                    device,
                )
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO app_usage
                    (event_hash, date, start_time, end_time, app_name, package_name, duration_sec, category, device, synced_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ehash,
                        item.date,
                        item.start_time,
                        item.end_time,
                        item.app_name,
                        item.package_name,
                        int(item.duration_sec),
                        item.category,
                        device,
                        now,
                    ),
                )
                if cur.rowcount > 0:
                    added += 1
                else:
                    skipped += 1
        return added, skipped

    def list_app_usage(self, date: Optional[str] = None, limit: int = 500) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if date:
                rows = conn.execute(
                    "SELECT * FROM app_usage WHERE date = ? ORDER BY date DESC, start_time DESC, id DESC LIMIT ?",
                    (date, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM app_usage ORDER BY date DESC, start_time DESC, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Calls & SMS
    # ------------------------------------------------------------------
    def insert_calls_sms(self, items: list[CallSmsIn], default_device: str = "Android") -> tuple[int, int]:
        added = 0
        skipped = 0
        now = utc_now_iso()
        with self._connect() as conn:
            for item in items:
                device = item.device or default_device
                ts = item.timestamp or f"{item.date} {item.time}".strip()
                ehash = compute_event_hash(
                    item.record_type,
                    item.date,
                    item.time,
                    ts,
                    item.direction,
                    item.contact_number,
                    item.duration_sec,
                    item.summary,
                    device,
                )
                cur = conn.execute(
                    """
                    INSERT OR IGNORE INTO calls_sms
                    (event_hash, date, time, timestamp, record_type, direction, contact_name, contact_number, duration_sec, summary, device, synced_at)
                    VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    """,
                    (
                        ehash,
                        item.date,
                        item.time,
                        ts,
                        item.record_type,
                        item.direction,
                        item.contact_name,
                        item.contact_number,
                        int(item.duration_sec),
                        item.summary,
                        device,
                        now,
                    ),
                )
                if cur.rowcount > 0:
                    added += 1
                else:
                    skipped += 1
        return added, skipped

    def list_calls_sms(
        self,
        record_type: Optional[str] = None,
        date: Optional[str] = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        clauses: list[str] = []
        params: list[Any] = []
        if record_type:
            clauses.append("record_type = ?")
            params.append(record_type)
        if date:
            clauses.append("date = ?")
            params.append(date)
        where_sql = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(
                f"SELECT * FROM calls_sms {where_sql} ORDER BY date DESC, time DESC, id DESC LIMIT ?",
                params,
            ).fetchall()
            return [dict(r) for r in rows]

    # ------------------------------------------------------------------
    # Tasks (Active / Done)
    # ------------------------------------------------------------------
    def upsert_tasks(self, items: list[TaskIn]) -> tuple[int, int, list[dict[str, Any]]]:
        added = 0
        updated = 0
        results: list[dict[str, Any]] = []
        now = utc_now_iso()
        with self._connect() as conn:
            for item in items:
                client_id = item.client_id or str(uuid.uuid4())
                created_at = item.created_at or now
                completed_at = item.completed_at
                if item.status == "Done" and not completed_at:
                    completed_at = now
                elif item.status == "Active":
                    completed_at = None

                existing = conn.execute(
                    "SELECT * FROM tasks WHERE client_id = ?", (client_id,)
                ).fetchone()

                if existing:
                    conn.execute(
                        """
                        UPDATE tasks
                        SET title = ?, category = ?, priority = ?, status = ?,
                            completed_at = ?, notes = ?, updated_at = ?
                        WHERE client_id = ?
                        """,
                        (
                            item.title,
                            item.category,
                            item.priority,
                            item.status,
                            completed_at,
                            item.notes,
                            now,
                            client_id,
                        ),
                    )
                    updated += 1
                    row = conn.execute("SELECT * FROM tasks WHERE client_id = ?", (client_id,)).fetchone()
                else:
                    cur = conn.execute(
                        """
                        INSERT INTO tasks
                        (client_id, title, category, priority, status, created_at, completed_at, notes, updated_at)
                        VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)
                        """,
                        (
                            client_id,
                            item.title,
                            item.category,
                            item.priority,
                            item.status,
                            created_at,
                            completed_at,
                            item.notes,
                            now,
                        ),
                    )
                    added += 1
                    row = conn.execute("SELECT * FROM tasks WHERE id = ?", (cur.lastrowid,)).fetchone()
                if row:
                    results.append(dict(row))
        return added, updated, results

    def list_tasks(self, status: Optional[str] = None, limit: int = 500) -> list[dict[str, Any]]:
        with self._connect() as conn:
            if status:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE status = ? ORDER BY CASE status WHEN 'Active' THEN 0 ELSE 1 END, id DESC LIMIT ?",
                    (status, limit),
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY CASE status WHEN 'Active' THEN 0 ELSE 1 END, id DESC LIMIT ?",
                    (limit,),
                ).fetchall()
            return [dict(r) for r in rows]

    def update_task(self, task_id: int, patch: TaskUpdate) -> Optional[dict[str, Any]]:
        with self._connect() as conn:
            existing = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            if not existing:
                return None

            now = utc_now_iso()
            title = patch.title if patch.title is not None else existing["title"]
            category = patch.category if patch.category is not None else existing["category"]
            priority = patch.priority if patch.priority is not None else existing["priority"]
            status = patch.status if patch.status is not None else existing["status"]
            notes = patch.notes if patch.notes is not None else existing["notes"]

            completed_at = existing["completed_at"]
            if patch.status == "Done" and not completed_at:
                completed_at = now
            elif patch.status == "Active":
                completed_at = None

            conn.execute(
                """
                UPDATE tasks
                SET title = ?, category = ?, priority = ?, status = ?, completed_at = ?, notes = ?, updated_at = ?
                WHERE id = ?
                """,
                (title, category, priority, status, completed_at, notes, now, task_id),
            )
            row = conn.execute("SELECT * FROM tasks WHERE id = ?", (task_id,)).fetchone()
            return dict(row) if row else None

    def delete_task(self, task_id: int) -> bool:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM tasks WHERE id = ?", (task_id,))
            return cur.rowcount > 0

    # ------------------------------------------------------------------
    # Sync Logs & Summary Stats
    # ------------------------------------------------------------------
    def log_sync(self, source: str, added: int, skipped: int, client_ip: str = "") -> None:
        with self._connect() as conn:
            conn.execute(
                """
                INSERT INTO sync_log (synced_at, source, records_added, records_skipped, client_ip)
                VALUES (?, ?, ?, ?, ?)
                """,
                (utc_now_iso(), source, added, skipped, client_ip),
            )

    def get_stats(self) -> dict[str, Any]:
        with self._connect() as conn:
            app_row = conn.execute(
                "SELECT COUNT(*) AS cnt, COALESCE(SUM(duration_sec), 0) AS total_sec FROM app_usage"
            ).fetchone()
            calls_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_calls,
                    SUM(CASE WHEN direction = 'incoming' THEN 1 ELSE 0 END) AS incoming_calls,
                    SUM(CASE WHEN direction = 'outgoing' THEN 1 ELSE 0 END) AS outgoing_calls,
                    SUM(CASE WHEN direction = 'missed' THEN 1 ELSE 0 END) AS missed_calls,
                    COALESCE(SUM(duration_sec), 0) AS call_sec
                FROM calls_sms WHERE record_type = 'call'
                """
            ).fetchone()
            sms_row = conn.execute(
                "SELECT COUNT(*) AS total_sms FROM calls_sms WHERE record_type = 'sms'"
            ).fetchone()
            tasks_row = conn.execute(
                """
                SELECT
                    COUNT(*) AS total_tasks,
                    SUM(CASE WHEN status = 'Active' THEN 1 ELSE 0 END) AS active_tasks,
                    SUM(CASE WHEN status = 'Done' THEN 1 ELSE 0 END) AS done_tasks
                FROM tasks
                """
            ).fetchone()
            sync_rows = conn.execute(
                "SELECT * FROM sync_log ORDER BY id DESC LIMIT 10"
            ).fetchall()

            total_tasks = tasks_row["total_tasks"] or 0
            done_tasks = tasks_row["done_tasks"] or 0
            completion_rate = round((done_tasks / total_tasks) * 100, 1) if total_tasks > 0 else 0.0

            return {
                "app_sessions": app_row["cnt"] or 0,
                "screen_time_min": round((app_row["total_sec"] or 0) / 60.0, 2),
                "total_calls": calls_row["total_calls"] or 0,
                "incoming_calls": calls_row["incoming_calls"] or 0,
                "outgoing_calls": calls_row["outgoing_calls"] or 0,
                "missed_calls": calls_row["missed_calls"] or 0,
                "call_duration_min": round((calls_row["call_sec"] or 0) / 60.0, 2),
                "total_sms": sms_row["total_sms"] or 0,
                "total_tasks": total_tasks,
                "active_tasks": tasks_row["active_tasks"] or 0,
                "done_tasks": done_tasks,
                "completion_rate_pct": completion_rate,
                "recent_syncs": [dict(r) for r in sync_rows],
            }
