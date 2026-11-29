"""Real concurrency benchmark — Mutex stress-test + rollback timing.

1) Stress-test: 20 threads simultaneously submit deltas to the SQLite WAL
   quarantine queue and merge them into the master file under the exclusive
   Mutex lock. Verifies: 0 lost writes, 0 corruption, wall time, throughput.
2) Rollback: after a merge, measures the full rollback time (target < 2 s)
   over several runs.

Writes the measured numbers to ``benchmarks/CONCURRENCY_RESULTS.md`` and
prints them as JSON. Numbers are MEASURED, never invented.
"""
from __future__ import annotations

import json
import platform
import sys
import tempfile
import threading
import time
from decimal import Decimal
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from data_plane.mutex_engine import MutexEngine
from data_plane.writeback_queue import LineItem, WriteBackQueue

THREADS = 20
DELTAS_PER_THREAD = 25
ROLLBACK_RUNS = 5


def run_mutex_benchmark(workdir: Path) -> dict:
    db_path = workdir / "staging_writeback.db"
    master_path = workdir / "master.json"
    archive_dir = workdir / "archive"
    mutex = MutexEngine(workdir, name="writeback", timeout=30.0)
    queue = WriteBackQueue(db_path, master_path, archive_dir, mutex=mutex)

    errors: list[str] = []

    def worker(tid: int) -> None:
        try:
            for i in range(DELTAS_PER_THREAD):
                item = LineItem(
                    label=f"T{tid}-delta-{i}",
                    quantity=1 + (i % 5),
                    unit_price_eur=Decimal("19.99") + Decimal(tid),
                    discount_pct=Decimal("5.00"),
                )
                queue.submit(item, operator_id=f"op-{tid}")
                # every thread also tries to merge (contention on the Mutex)
                queue.approve_batch(approver_id=f"approver-{tid}")
        except Exception as exc:  # noqa: BLE001 — collected for the report
            errors.append(f"T{tid}: {exc!r}")

    start = time.perf_counter()
    threads = [threading.Thread(target=worker, args=(t,)) for t in range(THREADS)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    elapsed = time.perf_counter() - start

    expected = THREADS * DELTAS_PER_THREAD
    master = queue.master()
    actual = len(master["records"])
    # integrity: every record has a unique staging id and the master is valid JSON with expected shape
    staging_ids = [r["staging_id"] for r in master["records"]]
    corrupted = len(staging_ids) != len(set(staging_ids))
    # journal mode check
    import sqlite3
    conn = sqlite3.connect(db_path)
    wal = conn.execute("PRAGMA journal_mode").fetchone()[0]
    conn.close()

    return {
        "threads": THREADS,
        "deltas_per_thread": DELTAS_PER_THREAD,
        "expected_records": expected,
        "actual_records": actual,
        "lost_writes": expected - actual,
        "corruption_detected": corrupted or bool(errors),
        "errors": errors,
        "wall_time_seconds": round(elapsed, 4),
        "throughput_records_per_second": round(expected / elapsed, 2),
        "sqlite_journal_mode": wal,
        "mutex": mutex.metrics(),
        "master_version": master["version"],
        "archives_created": len(list(archive_dir.glob("Master_*.json"))),
    }


def run_rollback_benchmark(workdir: Path) -> dict:
    db_path = workdir / "rb_staging.db"
    master_path = workdir / "rb_master.json"
    archive_dir = workdir / "rb_archive"
    queue = WriteBackQueue(db_path, master_path, archive_dir)
    # push some data and merge so archives exist
    for i in range(10):
        queue.submit(
            LineItem(label=f"rb-{i}", quantity=1, unit_price_eur=Decimal("9.99"), discount_pct=Decimal("0")),
            operator_id="op-bench",
        )
    queue.approve_batch("approver-bench")
    for i in range(10, 20):
        queue.submit(
            LineItem(label=f"rb-{i}", quantity=2, unit_price_eur=Decimal("9.99"), discount_pct=Decimal("10")),
            operator_id="op-bench",
        )
    queue.approve_batch("approver-bench")  # creates the archive to roll back to

    times = []
    for _ in range(ROLLBACK_RUNS):
        result = queue.rollback_to_previous_version()
        times.append(result["elapsed_seconds"])
        # re-apply so the next rollback has an archive again
        queue.approve_batch("approver-bench")
    return {
        "runs": ROLLBACK_RUNS,
        "rollback_seconds": times,
        "avg_seconds": round(sum(times) / len(times), 6),
        "max_seconds": round(max(times), 6),
        "all_under_2s": all(t < 2.0 for t in times),
    }


def main() -> dict:
    repo_root = Path(__file__).resolve().parent.parent
    out_md = repo_root / "benchmarks" / "CONCURRENCY_RESULTS.md"

    # ignore_cleanup_errors: on Windows a lingering SQLite WAL handle must not
    # crash the benchmark after the results have been computed.
    with tempfile.TemporaryDirectory(prefix="hybridmsp-bench-", ignore_cleanup_errors=True) as tmp:
        workdir = Path(tmp)
        mdir = workdir / "mutex"
        mdir.mkdir(parents=True)
        bench1 = run_mutex_benchmark(mdir)
        rdir = workdir / "rollback"
        rdir.mkdir(parents=True)
        bench2 = run_rollback_benchmark(rdir)

    results = {
        "machine": {
            "platform": platform.platform(),
            "python": platform.python_version(),
            "cpu_count": platform.processor() or __import__("os").cpu_count(),
        },
        "mutex_stress": bench1,
        "rollback": bench2,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
    }

    md = f"""# Concurrency & Rollback Benchmark — MEASURED RESULTS

Generated: {results['generated_at']} — machine: {results['machine']['platform']} — Python {results['machine']['python']}

## 1. Mutex concurrency stress-test (SQLite WAL quarantine + merge)

| Metric | Value |
|---|---|
| Threads | {bench1['threads']} |
| Deltas per thread | {bench1['deltas_per_thread']} |
| Expected records | {bench1['expected_records']} |
| Actual records in master | {bench1['actual_records']} |
| Lost writes | {bench1['lost_writes']} |
| Corruption detected | {bench1['corruption_detected']} |
| Worker errors | {len(bench1['errors'])} |
| Wall time (s) | {bench1['wall_time_seconds']} |
| Throughput (records/s) | {bench1['throughput_records_per_second']} |
| SQLite journal mode | {bench1['sqlite_journal_mode']} |
| Mutex acquisitions | {bench1['mutex']['acquisitions']} |
| Mutex contentions | {bench1['mutex']['contentions']} |
| Max lock wait (ms) | {bench1['mutex']['max_wait_ms']} |
| Master version | {bench1['master_version']} |
| Timestamped archives created | {bench1['archives_created']} |

## 2. Rollback timing (target < 2 s)

| Metric | Value |
|---|---|
| Runs | {bench2['runs']} |
| Per-run rollback (s) | {bench2['rollback_seconds']} |
| Average (s) | {bench2['avg_seconds']} |
| Max (s) | {bench2['max_seconds']} |
| All runs under 2 s | {bench2['all_under_2s']} |
"""
    out_md.write_text(md, encoding="utf-8")
    print(json.dumps(results, indent=2))
    print(f"\nResults written to {out_md}")
    return results


if __name__ == "__main__":
    main()
