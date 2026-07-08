"""Tiny SQLite-backed job store for the async measurement endpoint.

Why SQLite and not an in-memory dict: jobs survive an app restart, and it
works unchanged under multiple uvicorn workers on one machine. When you
outgrow one machine, swap this module for Celery + Redis (you already run
that pattern on EDCIP) — the route handlers won't need to change shape.
"""

import json
import os
import sqlite3
import uuid
from datetime import datetime, timezone

from app.config import settings


def _conn():
    os.makedirs(os.path.dirname(settings.JOB_DB_PATH) or ".", exist_ok=True)
    c = sqlite3.connect(settings.JOB_DB_PATH, timeout=10)
    c.execute("PRAGMA journal_mode=WAL")
    return c


def init_db():
    with _conn() as c:
        c.execute(
            """CREATE TABLE IF NOT EXISTS jobs (
                   id TEXT PRIMARY KEY,
                   status TEXT NOT NULL,
                   result TEXT,
                   error TEXT,
                   created_at TEXT NOT NULL,
                   updated_at TEXT NOT NULL
               )"""
        )


def _now():
    return datetime.now(timezone.utc).isoformat()


def create_job() -> str:
    job_id = uuid.uuid4().hex
    with _conn() as c:
        c.execute(
            "INSERT INTO jobs (id, status, created_at, updated_at) VALUES (?,?,?,?)",
            (job_id, "queued", _now(), _now()),
        )
    return job_id


def set_status(job_id: str, status: str, result: dict | None = None, error: str | None = None):
    with _conn() as c:
        c.execute(
            "UPDATE jobs SET status=?, result=?, error=?, updated_at=? WHERE id=?",
            (status, json.dumps(result) if result else None, error, _now(), job_id),
        )


def get_job(job_id: str) -> dict | None:
    with _conn() as c:
        row = c.execute(
            "SELECT id, status, result, error FROM jobs WHERE id=?", (job_id,)
        ).fetchone()
    if row is None:
        return None
    return {
        "job_id": row[0],
        "status": row[1],
        "result": json.loads(row[2]) if row[2] else None,
        "error": row[3],
    }
