# Executive Brief — hybrid-msp-controlplane

**For:** Executive Committee / EMBA & CAIO thesis defense — one page.
**Subject:** A B2B SaaS that keeps recurring revenue while being immune, by construction, to the US Cloud Act.

## Business Problem

Selling SaaS to European SMEs today means putting their business data (files, accounting, HR data) into US-controlled cloud infrastructure — legally reachable under the US Cloud Act, and a hard "no" for regulated SMEs. Vendors that ignore this lose deals; vendors that put everything on-premise lose the SaaS economics (no central control plane, painful updates, exposed inbound ports). The open question: **can we keep SaaS recurring revenue (MRR) and MSP distribution without ever placing client data in a US-reachable cloud?**

## Architectural Trade-Off

We deliberately chose a **decoupled cloud Control Plane + on-premise pull-only Data Plane** over a naive all-cloud SaaS:

- **Control Plane (cloud, multi-tenant):** manages only tenants, licenses/MRR, MSP billing, a signed Docker release registry, and health pings. It contains **zero client business data** — which is what makes the product Cloud Act immune *by construction*, not by contract.
- **Data Plane (on-premise at the SME):** owns 100% of business data (SQLite WAL quarantine, master file, archives). It opens **zero inbound ports**; it pulls updates outbound at 03:00 with per-tenant mTLS fingerprints and verifies SHA-256 + HMAC-SHA256 before applying anything.
- The trade-off is operational (two components to run) but it is deterministic and auditable: sovereignty is enforced by the schema and the network, not by a privacy policy.

## Verified Performance & MSP Unit Economics

All figures below are **measured on this machine** (benchmark run `2026-11-30T20:45:20Z`, Windows 11, Python 3.14.7; full table in `benchmarks/CONCURRENCY_RESULTS.md`; **30/30 pytest tests passed**):

| Proof point | Measured value |
|---|---|
| Concurrency (Mutex + SQLite WAL) | 20 threads × 25 deltas → **500/500 writes, 0 lost, 0 corruption** |
| Throughput / wall time | **31.36 records/s / 15.9416 s**, max lock wait **2.015 ms** |
| Rollback after merge | max **0.003123 s** (avg 0.002282 s) — target < 2 s, **met with ~640× margin** |

| Unit economics (exact Decimal) | Value |
|---|---|
| Software setup (one-off) | 1,950 EUR — hardware leased separately by the client (editor capex: 0 EUR) |
| MRR per SME (network plan) | 490 EUR/month |
| MSP recurring commission | 25% = **122.50 EUR/month** → editor net **367.50 EUR/month (75%)** |
| LTV (36 months) / LTV:CAC | **13,230 EUR / 37.8** (> 30) with MSP CAC < 350 EUR vs 1,500–2,000 EUR direct |

## Risk & Compliance Controls

- **Cloud Act immunity:** strict schemas (`extra="forbid"`) + recursive content guard reject any business payload on the Control Plane (HTTP 422/403); the control-plane database has **no business-data column at all** (asserted by tests).
- **Zero inbound port:** data plane is pull-only (no `ports:` in compose, no `EXPOSE` in its Dockerfile); updates require a valid per-tenant mTLS fingerprint (401/403 otherwise).
- **Supply-chain integrity:** SHA-256 + HMAC-SHA256 verified before any update; tampered/unsigned images are rejected with a traced alert (tested).
- **Data integrity on-prem:** 3-barrier write-back (strict validation → WAL quarantine → human Double-Screen under exclusive Mutex) with timestamped archives and measured sub-2 s rollback.

## Business Transferability

The pattern is not specific to one product: any SaaS targeting regulated European SMEs (health, legal, finance, public sector) can adopt the same split — cloud control plane for commerce/licensing, on-prem data plane for client data — and the same MSP channel. The economics transfer directly: LTV/CAC of 37.8 through MSPs versus a sub-7 ratio in direct sales at 2,000 EUR CAC, with no hardware cash advanced by the editor.
