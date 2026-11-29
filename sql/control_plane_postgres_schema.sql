-- ============================================================================
-- hybrid-msp-controlplane — Control Plane PostgreSQL schema (production)
-- Multi-tenant METADATA ONLY.
--
-- CLOUD ACT IMMUNITY POLICY (binding):
--   This schema MUST NOT contain any client business-data column: no files,
--   no spreadsheets, no financial amounts of the client, no employee names,
--   no salaries, no invoices. Only tenant identity, licensing/MRR simulation,
--   MSP retrocession, signed release registry and health telemetry.
--   Enforced by: absence of such columns (see constraint comments) +
--   application-level guard (control_plane/security_guard.py).
-- ============================================================================

CREATE TABLE IF NOT EXISTS msp_partners (
    msp_id            TEXT PRIMARY KEY,                 -- e.g. 'msp-alpha'
    name              TEXT NOT NULL,
    commission_rate   NUMERIC(5,4) NOT NULL DEFAULT 0.2500 CHECK (commission_rate >= 0 AND commission_rate <= 1),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
    -- NO client business data columns allowed here.
);

CREATE TABLE IF NOT EXISTS tenants (
    tenant_id         TEXT PRIMARY KEY,                 -- UUID recommended
    msp_id            TEXT NOT NULL REFERENCES msp_partners(msp_id),
    name              TEXT NOT NULL,
    plan              TEXT NOT NULL CHECK (plan IN ('reseau', 'monoposte')),
    status            TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'suspended', 'revoked')),
    cert_fingerprint  TEXT NOT NULL UNIQUE CHECK (cert_fingerprint ~ '^[0-9a-f]{64}$'),  -- SHA-256 of mTLS client cert
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
    -- NO client business data columns allowed here (Cloud Act immunity).
);

CREATE TABLE IF NOT EXISTS subscriptions (
    subscription_id   BIGSERIAL PRIMARY KEY,
    tenant_id         TEXT NOT NULL REFERENCES tenants(tenant_id),
    plan              TEXT NOT NULL CHECK (plan IN ('reseau', 'monoposte')),
    mrr_eur           NUMERIC(10,2) NOT NULL CHECK (mrr_eur IN (490.00, 89.00)),   -- SaaS MRR only, never client revenue
    setup_fee_eur_ht  NUMERIC(10,2) NOT NULL DEFAULT 1950.00,                        -- software setup, excl. hardware leasing
    status            TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active', 'cancelled')),
    created_at        TIMESTAMPTZ NOT NULL DEFAULT now()
    -- This table stores the EDITOR's own SaaS pricing, never client financials.
);

CREATE TABLE IF NOT EXISTS signed_releases (
    version           TEXT PRIMARY KEY,
    image             TEXT NOT NULL,                    -- docker image ref
    sha256            TEXT NOT NULL CHECK (sha256 ~ '^[0-9a-f]{64}$'),
    signature         TEXT NOT NULL CHECK (signature ~ '^[0-9a-f]{64}$'),  -- HMAC-SHA256 of image|version|sha256
    released_at       TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE TABLE IF NOT EXISTS health_heartbeats (
    id                BIGSERIAL PRIMARY KEY,
    tenant_id         TEXT NOT NULL REFERENCES tenants(tenant_id),
    version           TEXT NOT NULL,                    -- agent version string only
    status            TEXT NOT NULL CHECK (status IN ('ok', 'degraded', 'down')),
    received_at       TIMESTAMPTZ NOT NULL DEFAULT now()
    -- TELEMETRY ONLY: no payload column exists on purpose. Any business
    -- payload is rejected upstream by security_guard.py (HTTP 422/403).
);

CREATE INDEX IF NOT EXISTS idx_tenants_msp      ON tenants(msp_id);
CREATE INDEX IF NOT EXISTS idx_heartbeats_tenant ON health_heartbeats(tenant_id, received_at DESC);
