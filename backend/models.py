"""Pydantic schemas for Phone Activity Logger API."""

from __future__ import annotations

from typing import Any, Literal, Optional
from pydantic import BaseModel, Field


class AppUsageIn(BaseModel):
    date: str = Field(..., min_length=4, description="YYYY-MM-DD")
    start_time: str = Field(..., description="HH:MM:SS or ISO timestamp")
    end_time: str = Field("", description="HH:MM:SS or ISO timestamp")
    app_name: str = Field(..., min_length=1)
    package_name: str = Field("unknown")
    duration_sec: int = Field(0, ge=0)
    category: str = Field("General")
    device: str = Field("Android")


class CallSmsIn(BaseModel):
    date: str = Field(..., min_length=4, description="YYYY-MM-DD")
    time: str = Field("", description="HH:MM:SS")
    timestamp: str = Field("", description="ISO timestamp or epoch string")
    record_type: Literal["call", "sms"] = "call"
    direction: Literal["incoming", "outgoing", "missed", "rejected", "unknown"] = "unknown"
    contact_name: str = Field("")
    contact_number: str = Field("")
    duration_sec: int = Field(0, ge=0)
    summary: str = Field("")
    device: str = Field("Android")


class TaskIn(BaseModel):
    client_id: Optional[str] = None
    title: str = Field(..., min_length=1)
    category: str = Field("General")
    priority: Literal["Low", "Medium", "High"] = "Medium"
    status: Literal["Active", "Done"] = "Active"
    created_at: Optional[str] = None
    completed_at: Optional[str] = None
    notes: str = Field("")


class TaskUpdate(BaseModel):
    title: Optional[str] = None
    category: Optional[str] = None
    priority: Optional[Literal["Low", "Medium", "High"]] = None
    status: Optional[Literal["Active", "Done"]] = None
    notes: Optional[str] = None


class BatchSyncRequest(BaseModel):
    source: str = Field("android-client")
    device: str = Field("Android")
    app_usage: list[AppUsageIn] = Field(default_factory=list)
    calls_sms: list[CallSmsIn] = Field(default_factory=list)
    tasks: list[TaskIn] = Field(default_factory=list)


class MacroDroidWebhook(BaseModel):
    event_type: Literal["app", "call", "sms", "task"] = "app"
    title: str = ""
    app_name: str = ""
    package_name: str = "macrodroid"
    duration_sec: int = Field(0, ge=0)
    category: str = "General"
    direction: Literal["incoming", "outgoing", "missed", "rejected", "unknown"] = "unknown"
    contact_name: str = ""
    contact_number: str = ""
    summary: str = ""
    status: Literal["Active", "Done"] = "Done"
    priority: Literal["Low", "Medium", "High"] = "Medium"
    notes: str = ""
    device: str = "Android"
    timestamp: str = ""


class PublicUrlIn(BaseModel):
    public_url: Optional[str] = None


class SyncResponse(BaseModel):
    added: int
    skipped: int
    excel_updated: bool
    excel_locked: bool
    excel_path: str
    details: dict[str, Any] = Field(default_factory=dict)
