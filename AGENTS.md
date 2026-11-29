# AGENTS.md — hybrid-msp-controlplane (Lot M3 / Thèse 3 CAIO)

Normative rules for every agent or contributor working in this repository.
These rules are **non-negotiable** and derive from the architectural thesis:
a hybrid B2B SaaS sold through MSP partners, reconciling recurring revenue
(MRR) with **total immunity to the US Cloud Act**.

## 1. Unbreachable Control Plane / Data Plane boundary (Cloud Act Immunity Policy)

- **Control Plane (cloud, multi-tenant, FastAPI + PostgreSQL in production / SQLite in local automated tests)**
  stores ONLY: tenants, licenses/subscriptions (Stripe-style MRR simulation),
  MSP retrocessions (25 %), cryptographically signed Docker release registry
  (SHA-256 + HMAC-SHA256), and health telemetry (ping / version / status).
- **ZERO business data, client file (Excel/CSV/…), financial column, employee
  name or salary may ever transit or be stored in the Control Plane.**
  Any inbound request whose payload contains business/client/financial fields
  MUST be rejected with **HTTP 400 / 422 / 403** by
  `control_plane/security_guard.py` (Pydantic `extra="forbid"` + recursive
  sensitive-content scan of keys and values).
- **Data Plane (on-premise at the SME)** owns 100 % of business data: SQLite
  WAL quarantine queue, master file, archives. It is the only place where
  client data may exist.

## 2. Zero Inbound Port — Pull-Only maintenance

- The client firewall opens **no inbound port**. The Data Plane alone initiates
  **outbound-only** encrypted calls (simulated mTLS / TLS, header
  `X-Client-Cert-Fingerprint`) to the Control Plane to check its license and
  download signed manifests.
- **Mandatory SHA-256 signature verification before applying any update.** Any
  corrupted, tampered or unsigned image MUST be rejected immediately with a
  traced alert (`data_plane/pull_agent.py` → `TamperedImageError`).

## 3. Write-Back workflow — 3 barriers

1. **Barrier 1 — strict type & business-bound validation** (Pydantic v2 +
   `Decimal`: reject text in a price, reject a discount above the authorized
   ceiling, …).
2. **Barrier 2 — transactional quarantine** in a SQLite **WAL** staging table
   (`data/staging_writeback.db`) with timestamp, operator id and status
   `PENDING_DOUBLE_SCREEN`.
3. **Barrier 3 — human Double-Screen validation (`approve_batch`)** →
   acquisition of the exclusive **Mutex** lock (`data_plane/mutex_engine.py`)
   → atomic merge into the local master file → timestamped archive
   `Master_AAAAMMJJ_HHMMSS` → `rollback_to_previous_version()` restoring the
   previous state in **< 2 seconds** (measured).

## 4. Mandatory verification commands (run from the repo root)

```bash
python -m pytest -v                                  # full test suite, must be 100 % green
python benchmarks/run_concurrency_benchmark.py       # Mutex concurrency stress-test + rollback timing
python -m uvicorn control_plane.app:app --port 8000  # run the Control Plane locally
```

## 5. Repository hygiene

- All work happens **inside** `hybrid-msp-controlplane/` only. Never create,
  modify or delete anything in the parent folder or sibling repositories.
- Never commit secrets, real keys, `.venv/`, `__pycache__/`, `data/*.db` or
  test archives (see `.gitignore`). Only synthetic tenants/data.
- Never `git push` automatically; commits are made explicitly by the owner.
