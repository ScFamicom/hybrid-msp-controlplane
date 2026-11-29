# Concurrency & Rollback Benchmark — MEASURED RESULTS

Generated: 2026-11-29T12:58:29Z — machine: Windows-11-10.0.26300-SP0 — Python 3.14.7

## 1. Mutex concurrency stress-test (SQLite WAL quarantine + merge)

| Metric | Value |
|---|---|
| Threads | 20 |
| Deltas per thread | 25 |
| Expected records | 500 |
| Actual records in master | 500 |
| Lost writes | 0 |
| Corruption detected | False |
| Worker errors | 0 |
| Wall time (s) | 15.7805 |
| Throughput (records/s) | 31.68 |
| SQLite journal mode | wal |
| Mutex acquisitions | 500 |
| Mutex contentions | 0 |
| Max lock wait (ms) | 1.237 |
| Master version | 355 |
| Timestamped archives created | 17 |

## 2. Rollback timing (target < 2 s)

| Metric | Value |
|---|---|
| Runs | 5 |
| Per-run rollback (s) | [0.003739, 0.002265, 0.002101, 0.00235, 0.001586] |
| Average (s) | 0.002408 |
| Max (s) | 0.003739 |
| All runs under 2 s | True |
