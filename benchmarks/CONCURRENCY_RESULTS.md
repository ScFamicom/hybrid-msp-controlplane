# Concurrency & Rollback Benchmark — MEASURED RESULTS

Generated: 2026-11-30T20:45:20Z — machine: Windows-11-10.0.26300-SP0 — Python 3.14.7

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
| Wall time (s) | 15.9416 |
| Throughput (records/s) | 31.36 |
| SQLite journal mode | wal |
| Mutex acquisitions | 500 |
| Mutex contentions | 0 |
| Max lock wait (ms) | 2.015 |
| Master version | 346 |
| Timestamped archives created | 16 |

## 2. Rollback timing (target < 2 s)

| Metric | Value |
|---|---|
| Runs | 5 |
| Per-run rollback (s) | [0.003123, 0.002094, 0.001576, 0.001701, 0.002914] |
| Average (s) | 0.002282 |
| Max (s) | 0.003123 |
| All runs under 2 s | True |
