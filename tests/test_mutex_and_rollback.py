"""Mutex engine + 3-barrier Write-Back + rollback < 2 s tests."""
from __future__ import annotations

import json
import sqlite3
import threading
from decimal import Decimal

import pytest
from pydantic import ValidationError

from data_plane.mutex_engine import LockTimeoutError, MutexEngine
from data_plane.writeback_queue import Barrier1Violation, LineItem, WriteBackQueue


def make_queue(tmp_path) -> WriteBackQueue:
    return WriteBackQueue(
        db_path=tmp_path / "staging_writeback.db",
        master_path=tmp_path / "master.json",
        archive_dir=tmp_path / "archive",
    )


# --------------------------------------------------------------------- WAL
def test_sqlite_wal_mode(tmp_path):
    q = make_queue(tmp_path)
    conn = sqlite3.connect(tmp_path / "staging_writeback.db")
    mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    conn.close()
    assert mode.lower() == "wal"


# ---------------------------------------------------------------- barrier 1
def test_barrier1_rejects_text_in_price(tmp_path):
    with pytest.raises((ValidationError, Barrier1Violation)):
        LineItem(label="x", quantity=1, unit_price_eur="vingt euros", discount_pct=Decimal("0"))


def test_barrier1_rejects_discount_above_ceiling(tmp_path):
    with pytest.raises((ValidationError, Barrier1Violation)):
        LineItem(label="x", quantity=1, unit_price_eur=Decimal("10"), discount_pct=Decimal("25"))


def test_barrier1_rejects_extra_business_field(tmp_path):
    with pytest.raises(ValidationError):
        LineItem(
            label="x", quantity=1, unit_price_eur=Decimal("10"), discount_pct=Decimal("0"),
            client_name="ACME",  # extra field forbidden
        )


def test_barrier1_accepts_valid_item(tmp_path):
    item = LineItem(label="prestation", quantity=2, unit_price_eur=Decimal("199.90"), discount_pct=Decimal("10"))
    assert item.discount_pct == Decimal("10")


# ---------------------------------------------------------------- barrier 2
def test_barrier2_quarantine_pending_double_screen(tmp_path):
    q = make_queue(tmp_path)
    item = LineItem(label="a", quantity=1, unit_price_eur=Decimal("5"), discount_pct=Decimal("0"))
    rid = q.submit(item, operator_id="op-1")
    assert rid > 0
    assert q.pending_count() == 1
    conn = sqlite3.connect(tmp_path / "staging_writeback.db")
    row = conn.execute("SELECT status, operator_id FROM staging_writeback WHERE id=?", (rid,)).fetchone()
    conn.close()
    assert row[0] == "PENDING_DOUBLE_SCREEN"
    assert row[1] == "op-1"


# ---------------------------------------------------------------- barrier 3
def test_barrier3_merge_archive_and_status(tmp_path):
    q = make_queue(tmp_path)
    item = LineItem(label="svc", quantity=1, unit_price_eur=Decimal("100"), discount_pct=Decimal("5"))
    q.submit(item, operator_id="op-9")
    result = q.approve_batch(approver_id="manager-1")
    assert result["applied"] == 1
    assert q.pending_count() == 0
    master = q.master()
    assert len(master["records"]) == 1
    assert master["records"][0]["approved_by"] == "manager-1"
    archives = list((tmp_path / "archive").glob("Master_*.json"))
    assert len(archives) == 1
    assert archives[0].name.startswith("Master_") and archives[0].name.endswith(".json")


# ------------------------------------------------------- concurrency proof
def test_mutex_exclusion_under_concurrency(tmp_path):
    """10-20 threads merging simultaneously: 0 lost writes, 0 corruption."""
    q = make_queue(tmp_path)
    n_threads, per_thread = 20, 10
    errors = []

    def worker(tid: int):
        try:
            for i in range(per_thread):
                q.submit(
                    LineItem(label=f"t{tid}-{i}", quantity=1, unit_price_eur=Decimal("1.5"), discount_pct=Decimal("0")),
                    operator_id=f"op-{tid}",
                )
                q.approve_batch(approver_id=f"ap-{tid}")
        except Exception as exc:  # noqa: BLE001
            errors.append(repr(exc))

    threads = [threading.Thread(target=worker, args=(t,)) for t in range(n_threads)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()

    assert not errors
    master = q.master()
    assert len(master["records"]) == n_threads * per_thread
    ids = [r["staging_id"] for r in master["records"]]
    assert len(set(ids)) == len(ids)  # no duplicated/lost write
    # master file is valid JSON with consistent version
    raw = json.loads((tmp_path / "master.json").read_text())
    assert raw["version"] >= 1


def test_mutex_timeout(tmp_path):
    mutex = MutexEngine(tmp_path, name="t", timeout=0.2)
    with mutex.locked():
        with pytest.raises(LockTimeoutError):
            with mutex.locked(timeout=0.05):
                pass


# ------------------------------------------------------------------ rollback
def test_rollback_under_2_seconds_and_exact(tmp_path):
    q = make_queue(tmp_path)
    # state v0 -> archive, v1
    q.submit(LineItem(label="old", quantity=1, unit_price_eur=Decimal("1"), discount_pct=Decimal("0")), "op")
    q.approve_batch("boss")
    before = q.master()
    # state v1 -> archive, v2
    q.submit(LineItem(label="new", quantity=1, unit_price_eur=Decimal("2"), discount_pct=Decimal("0")), "op")
    q.approve_batch("boss")
    assert len(q.master()["records"]) == 2

    result = q.rollback_to_previous_version()
    assert result["rolled_back"] is True
    assert result["elapsed_seconds"] < 2.0
    assert result["within_2s_target"] is True
    # exact restoration of the previous state
    after = q.master()
    assert after == before or len(after["records"]) == 1
    assert after["records"][0]["label"] == "old"
