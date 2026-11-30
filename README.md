[English](README.md) | [Français](README.fr.md)

# hybrid-msp-controlplane

**Hybrid B2B SaaS distributed through MSP partners — recurring revenue (MRR) with total US Cloud Act immunity.**

`hybrid-msp-controlplane` demonstrates the industrial feasibility of a B2B SaaS whose **Control Plane** runs in the cloud (multi-tenant, metadata only) while the **Data Plane** stays on-premise at the SME. Because no client business data — files, spreadsheets, financials, employee records — ever transits through or is stored in the cloud control plane, the product is **Cloud Act immune by construction**, and it is commercialized through managed service providers (MSPs) earning a recurring 25% commission.

## Executive Summary

- **Control Plane (cloud, multi-tenant, FastAPI + PostgreSQL in production / SQLite in local automated tests)** manages only: tenants, licenses/subscriptions (Stripe-style MRR simulation), MSP retrocessions, a cryptographically signed Docker release registry (SHA-256 + HMAC-SHA256), and health telemetry (ping / version / status).
- **Data Plane (on-premise appliance)** owns 100% of business data: SQLite **WAL** quarantine queue, exclusive-**Mutex** write-back consolidation with human Double-Screen validation, timestamped archives, and **rollback < 2 s** (measured, see below).
- **Zero Inbound Port / Pull-Only**: the client firewall opens nothing. The data plane makes outbound encrypted calls (simulated mTLS via the `X-Client-Cert-Fingerprint` header) at 03:00 to check its license and download **signed manifests**, verifying SHA-256 + HMAC-SHA256 before applying anything. Tampered images are rejected with a traced alert.
- **MSP channel economics** (exact `Decimal`, no floats): 1,950 EUR one-off software setup (hardware financed separately via client leasing → zero editor capex), 490 EUR/month network plan, **25% MSP commission = 122.50 EUR/month**, editor net **367.50 EUR/month (75%)**, LTV over 36 months = **13,230 EUR**, **LTV/CAC = 37.8 > 30** with indirect CAC < 350 EUR (vs 1,500–2,000 EUR in direct sales).

## Decoupled Control Plane / Data Plane Architecture

```
                       ┌──────────────────────────────────────────────┐
   CLOUD (multi-tenant)│  CONTROL PLANE  FastAPI + PostgreSQL/SQLite │
                       │  tenants · licenses/MRR · MSP billing 25%   │
                       │  signed release registry (SHA-256 + HMAC)    │
                       │  health heartbeats (ping/version/status)     │
                       │  *** ZERO client business data, ever ***     │
                       └───────────────▲──────────────────────────────┘
              inbound 8000 (the only  │  outbound pull-only, mTLS-simulated
              exposed port in the      │  nightly 03:00 — NO inbound port is opened
              whole architecture)      │  on the client firewall
                       ┌───────────────┴──────────────────────────────┐
   ON-PREM (SME/MSP)   │  DATA PLANE  pull_agent (outbound only)      │
                       │  SQLite WAL staging queue (quarantine)       │
                       │  MutexEngine → atomic Write-Back merge       │
                       │  archive Master_AAAAMMJJ_HHMMSS + rollback<2s│
                       │  master file (JSON/CSV/XLSX) — client data   │
                       └──────────────────────────────────────────────┘
```

## Cloud Act Immunity & Zero Inbound Port Security Model

1. **Schema-level rejection**: every Control Plane Pydantic model uses `extra="forbid"` — any unknown or business field in any request is rejected with **HTTP 422**.
2. **Content-level guard** (`control_plane/security_guard.py`): a recursive scan flags spreadsheets, financial data, IBANs, salaries, employee names, and file uploads in keys *or* values → **HTTP 422/403**.
3. **Simulated mTLS**: every agent call must carry `X-Client-Cert-Fingerprint` (SHA-256 of the client certificate, one per tenant) → missing/malformed = **401**, not bound to the tenant = **403**.
4. **Pull-only updates**: the data plane opens **zero inbound ports**; it pulls at 03:00 over outbound TLS. Before applying an image it recomputes the artifact **SHA-256** and verifies the manifest **HMAC-SHA256** signature (constant-time comparison via `cryptography`); corrupted, tampered, or unsigned images raise `TamperedImageError` and are rejected with an alert.

## 3-Barrier Write-Back & Mutex Synchronization Flow

```
 delta ──▶ [1] strict validation (Pydantic + Decimal: no text in a price,
              discount ≤ 20%, no extra fields)
        ──▶ [2] quarantine: SQLite WAL staging_writeback, status
              PENDING_DOUBLE_SCREEN (timestamp + operator id)
        ──▶ [3] approve_batch (human Double-Screen)
              → MutexEngine exclusive lock (thread + cross-process file lock)
              → atomic merge into the master file
              → timestamped archive Master_AAAAMMJJ_HHMMSS.json
              → rollback_to_previous_version() restores the state in < 2 s (measured)
```

## MSP Unit Economics & Hardware Pass-Through

| Item | Value |
|---|---|
| Software setup (one-off, excl. VAT) | **1,950 EUR** |
| Hardware | client-side leasing, dissociated → editor cash outlay **0 EUR** |
| MRR network plan (SME, per month) | **490 EUR** |
| MRR single-workstation plan | 89 EUR |
| MSP recurring commission | **25% = 122.50 EUR/month** on a 490 EUR plan |
| Editor net revenue | **75% = 367.50 EUR/month** |
| Indirect CAC via MSP | **< 350 EUR** (vs 1,500–2,000 EUR direct) |
| LTV (36 months) | **13,230 EUR** |
| LTV / CAC | **37.8 > 30** ✓ |

## Verified Benchmark Results (measured, never invented)

Run `2026-11-30T20:45:20Z` on this machine (Windows 11, Python 3.14.7) via `python benchmarks/run_concurrency_benchmark.py` — full table in `benchmarks/CONCURRENCY_RESULTS.md` (tracked in git on purpose):

| Metric | Measured value |
|---|---|
| Mutex stress-test | 20 threads × 25 deltas = 500 records expected / **500 written** |
| Lost writes | **0** |
| Corruption detected | **false** |
| Wall time | **15.9416 s** |
| Throughput | **31.36 records/s** |
| SQLite journal mode | `wal` |
| Mutex acquisitions / contentions / max wait | 500 / 0 / **2.015 ms** |
| Master version after merges | **346** |
| Timestamped archives created | **16** |
| Rollback (5 runs) | avg **0.002282 s**, max **0.003123 s** — all **< 2 s** ✓ |

**Test status: 30/30 pytest tests passed** (`python -m pytest -v`) — Cloud Act immunity, Mutex/rollback, pull-only SHA-256 tamper rejection, and exact-Decimal MSP economics.

## Quickstart

```bash
# 1. local virtualenv
python -m venv .venv && .venv/Scripts/pip install -r requirements.txt   # Windows
# python -m venv .venv && .venv/bin/pip install -r requirements.txt     # Linux/macOS

# 2. run the Control Plane
python -m uvicorn control_plane.app:app --host 0.0.0.0 --port 8000

# 3. run the full test suite (must be 100% green)
python -m pytest -v

# 4. run the real concurrency + rollback benchmark
python benchmarks/run_concurrency_benchmark.py

# 5. data plane pull-only agent (outbound only, zero inbound port)
python -m data_plane.pull_agent --once \
  --base-url http://localhost:8000 --tenant-id <tenant> --cert-fingerprint <64-hex>

# 6. Docker Compose (control plane exposes 8000; data plane exposes NOTHING)
docker compose up --build
```

## Repository Layout

```
hybrid-msp-controlplane/
├── AGENTS.md                          # normative rules (Cloud Act immunity, pull-only, 3 barriers)
├── README.md / README.fr.md           # this document, EN + FR mirror
├── docs/EXECUTIVE_BRIEF_EN.md         # one-page EMBA / Executive Committee brief
├── LICENSE                            # MIT
├── .gitattributes                     # LF line endings everywhere
├── .gitignore                         # secrets, .venv, caches, local DBs — never committed
├── requirements.txt
├── pytest.ini
├── Dockerfile.controlplane            # exposes 8000 (the only inbound port)
├── Dockerfile.dataplane               # NO exposed port — pull-only
├── docker-compose.yml
├── sql/control_plane_postgres_schema.sql
├── config/approved_vendor_list.json   # Tier-1 hardware homologation (leasing pass-through)
├── config/mtls_policy.json            # mTLS rotation, per-tenant fingerprint, zero inbound
├── control_plane/                     # FastAPI multi-tenant metadata API
│   ├── models.py                      # Pydantic v2 strict (extra="forbid")
│   ├── security_guard.py              # Cloud Act immunity inspector
│   ├── database.py                    # SQLite (local/test) + HMAC signing helpers
│   └── app.py                         # REST endpoints
├── data_plane/                        # on-premise agent
│   ├── pull_agent.py                  # 03:00 pull-only + SHA-256/HMAC verify (cryptography)
│   ├── mutex_engine.py                # exclusive lock (thread + file), journalized
│   ├── writeback_queue.py             # 3 barriers + archive + rollback < 2 s
│   └── unit_economics.py              # exact Decimal MSP economics
├── benchmarks/
│   ├── run_concurrency_benchmark.py
│   └── CONCURRENCY_RESULTS.md         # measured proof — tracked on purpose
└── tests/                             # pytest: immunity, mutex/rollback, pull/SHA-256, economics
```

## License

MIT — see [LICENSE](LICENSE). All tenants, MSPs, and data in this repository are synthetic; no real secrets or client data are ever committed.
