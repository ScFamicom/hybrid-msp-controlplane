"""Write-Back workflow with 3 barriers and rollback < 2 s.

Barrier 1 — strict type & business-bound validation (Pydantic v2 + Decimal):
    text in a price is rejected, a discount above the authorized ceiling
    (20 %) is rejected, negative quantities are rejected…

Barrier 2 — transactional quarantine in a SQLite **WAL** staging table
    (``staging_writeback``) with timestamp, operator id and status
    ``PENDING_DOUBLE_SCREEN``.

Barrier 3 — explicit human Double-Screen validation (``approve_batch``):
    exclusive Mutex lock → atomic merge into the local master file →
    timestamped archive ``Master_AAAAMMJJ_HHMMSS.json`` →
    ``rollback_to_previous_version()`` restores the previous state in < 2 s.
"""
from __future__ import annotations

import json
import shutil
import sqlite3
import time
from datetime import datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from typing import Any, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .mutex_engine import MutexEngine

MAX_DISCOUNT_PCT = Decimal("20.00")  # authorized discount ceiling
ROLLBACK_TARGET_SECONDS = 2.0


class Barrier1Violation(ValueError):
    """Raised when a write-back record fails Barrier 1 validation."""


class LineItem(BaseModel):
    """One write-back record. extra='forbid' rejects any smuggled field."""

    model_config = ConfigDict(extra="forbid")

    label: str = Field(min_length=1, max_length=80)
    quantity: int = Field(gt=0, le=1_000_000)
    unit_price_eur: Decimal = Field(ge=0, le=Decimal("1000000"))
    discount_pct: Decimal = Field(ge=0, le=MAX_DISCOUNT_PCT)

    @field_validator("unit_price_eur", mode="before")
    @classmethod
    def _no_text_in_price(cls, v: Any) -> Any:
        # Explicit, readable refusal of text smuggled into a price field.
        if isinstance(v, str):
            try:
                Decimal(v.strip())
            except InvalidOperation:
                raise Barrier1Violation(
                    f"Barrier 1: text is not allowed in a price field (got {v!r})"
                )
        return v

    @field_validator("discount_pct", mode="before")
    @classmethod
    def _discount_ceiling(cls, v: Any) -> Any:
        if isinstance(v, str):
            try:
                v = Decimal(v.strip())
            except InvalidOperation:
                raise Barrier1Violation(f"Barrier 1: invalid discount value {v!r}")
        if isinstance(v, Decimal) and v > MAX_DISCOUNT_PCT:
            raise Barrier1Violation(
                f"Barrier 1: discount {v}% exceeds the authorized ceiling {MAX_DISCOUNT_PCT}%"
            )
        return v


STAGING_SCHEMA = """
CREATE TABLE IF NOT EXISTS staging_writeback (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    payload     TEXT NOT NULL,               -- JSON of the validated LineItem
    operator_id TEXT NOT NULL,
    status      TEXT NOT NULL DEFAULT 'PENDING_DOUBLE_SCREEN'
                CHECK (status IN ('PENDING_DOUBLE_SCREEN','APPLIED','REJECTED')),
    created_at  TEXT NOT NULL
);
"""


def _utcnow() -> str:
    from datetime import timezone

    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _archive_name() -> str:
    # French format AAAA MM JJ _ HH MM SS
    return "Master_" + datetime.now().strftime("%Y%m%d_%H%M%S") + ".json"


class WriteBackQueue:
    def __init__(
        self,
        db_path: str | Path,
        master_path: str | Path,
        archive_dir: str | Path,
        mutex: Optional[MutexEngine] = None,
    ):
        self.db_path = Path(db_path)
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self.master_path = Path(master_path)
        self.master_path.parent.mkdir(parents=True, exist_ok=True)
        self.archive_dir = Path(archive_dir)
        self.archive_dir.mkdir(parents=True, exist_ok=True)
        self.mutex = mutex or MutexEngine(self.db_path.parent, name="writeback")
        self._init_master()
        conn = self._conn()
        try:
            conn.executescript(STAGING_SCHEMA)
            conn.commit()
        finally:
            conn.close()

    # ------------------------------------------------------------- internals
    def _conn(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=30)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        return conn

    def _init_master(self) -> None:
        if not self.master_path.exists():
            self.master_path.write_text(
                json.dumps({"version": 0, "records": []}, indent=2), encoding="utf-8"
            )

    def _read_master(self) -> dict:
        return json.loads(self.master_path.read_text(encoding="utf-8"))

    def _write_master(self, data: dict) -> None:
        tmp = self.master_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=2), encoding="utf-8")
        tmp.replace(self.master_path)  # atomic on same filesystem

    # ------------------------------------------------------------- barriers
    def submit(self, item: LineItem, operator_id: str) -> int:
        """Barrier 1 (already enforced by the model) + Barrier 2 (quarantine)."""
        conn = self._conn()
        try:
            cur = conn.execute(
                "INSERT INTO staging_writeback(payload, operator_id, status, created_at) VALUES (?,?,?,?)",
                (item.model_dump_json(), operator_id, "PENDING_DOUBLE_SCREEN", _utcnow()),
            )
            conn.commit()
            return int(cur.lastrowid)
        finally:
            conn.close()

    def pending_count(self) -> int:
        conn = self._conn()
        try:
            row = conn.execute(
                "SELECT COUNT(*) AS c FROM staging_writeback WHERE status='PENDING_DOUBLE_SCREEN'"
            ).fetchone()
            return int(row["c"])
        finally:
            conn.close()

    def approve_batch(self, approver_id: str) -> dict:
        """Barrier 3: Double-Screen approval + Mutex-locked atomic merge + archive."""
        if not approver_id:
            raise ValueError("Barrier 3 requires an explicit human approver id (Double Screen)")
        with self.mutex.locked():
            conn = self._conn()
            try:
                rows = conn.execute(
                    "SELECT id, payload, operator_id FROM staging_writeback"
                    " WHERE status='PENDING_DOUBLE_SCREEN' ORDER BY id"
                ).fetchall()
                if not rows:
                    return {"applied": 0, "approver": approver_id}
                master = self._read_master()
                applied_ids = []
                for row in rows:
                    record = json.loads(row["payload"])
                    record["staging_id"] = row["id"]
                    record["operator_id"] = row["operator_id"]
                    record["approved_by"] = approver_id
                    record["applied_at"] = _utcnow()
                    master["records"].append(record)
                    applied_ids.append(row["id"])
                master["version"] += 1
                # timestamped archive of the PREVIOUS state before overwriting
                archive_path = self.archive_dir / _archive_name()
                shutil.copyfile(self.master_path, archive_path)
                self._write_master(master)
                conn.executemany(
                    "UPDATE staging_writeback SET status='APPLIED' WHERE id = ?",
                    [(i,) for i in applied_ids],
                )
                conn.commit()
                return {"applied": len(applied_ids), "approver": approver_id,
                        "master_version": master["version"], "archive": archive_path.name}
            finally:
                conn.close()

    def rollback_to_previous_version(self) -> dict:
        """Restore the most recent timestamped archive; measure elapsed time.

        Target: < 2 seconds. Returns the measured duration and whether the
        target was met.
        """
        archives = sorted(self.archive_dir.glob("Master_*.json"))
        if not archives:
            raise FileNotFoundError("no archive available to roll back to")
        target = archives[-1]
        started = time.perf_counter()
        shutil.copyfile(target, self.master_path)
        restored = self._read_master()
        elapsed = time.perf_counter() - started
        return {
            "rolled_back": True,
            "restored_from": target.name,
            "master_version": restored.get("version"),
            "record_count": len(restored.get("records", [])),
            "elapsed_seconds": round(elapsed, 6),
            "within_2s_target": elapsed < ROLLBACK_TARGET_SECONDS,
        }

    def master(self) -> dict:
        return self._read_master()
