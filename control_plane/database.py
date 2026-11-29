"""Persistence layer for the Control Plane.

Local automated tests (and the default local run) use **SQLite** (WAL mode).
Production Docker deployment uses **PostgreSQL** via ``DATABASE_URL`` with the
hand-written schema in ``sql/control_plane_postgres_schema.sql`` (identical
table/column names; metadata only — no client business data, ever).
"""
from __future__ import annotations

import hashlib
import hmac
import os
import sqlite3
import uuid
from datetime import datetime, timezone
from pathlib import Path

DEFAULT_DB_PATH = os.environ.get(
    "CONTROL_PLANE_DB_PATH",
    str(Path(__file__).resolve().parent.parent / "data" / "control_plane.db"),
)

# Synthetic, non-secret signing key for local/dev. Production injects a real
# secret via the CONTROL_PLANE_SIGNING_KEY environment variable (never in git).
DEFAULT_SIGNING_KEY = "dev-only-synthetic-signing-key-not-a-real-secret"


def signing_key() -> str:
    return os.environ.get("CONTROL_PLANE_SIGNING_KEY", DEFAULT_SIGNING_KEY)


def sign_manifest(image: str, version: str, sha256: str) -> str:
    """HMAC-SHA256 signature of a release manifest (image|version|sha256)."""
    msg = f"{image}|{version}|{sha256}".encode()
    return hmac.new(signing_key().encode(), msg, hashlib.sha256).hexdigest()


SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS msp_partners (
    msp_id          TEXT PRIMARY KEY,
    name            TEXT NOT NULL,
    commission_rate TEXT NOT NULL DEFAULT '0.25',
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS tenants (
    tenant_id        TEXT PRIMARY KEY,
    msp_id           TEXT NOT NULL REFERENCES msp_partners(msp_id),
    name             TEXT NOT NULL,
    plan             TEXT NOT NULL CHECK (plan IN ('reseau','monoposte')),
    status           TEXT NOT NULL DEFAULT 'active' CHECK (status IN ('active','suspended','revoked')),
    cert_fingerprint TEXT NOT NULL UNIQUE,
    created_at       TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS subscriptions (
    subscription_id INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id       TEXT NOT NULL REFERENCES tenants(tenant_id),
    plan            TEXT NOT NULL,
    mrr_eur         TEXT NOT NULL,
    setup_fee_eur_ht TEXT NOT NULL,
    status          TEXT NOT NULL DEFAULT 'active',
    created_at      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS signed_releases (
    version     TEXT PRIMARY KEY,
    image       TEXT NOT NULL,
    sha256      TEXT NOT NULL,
    signature   TEXT NOT NULL,
    released_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS health_heartbeats (
    id          INTEGER PRIMARY KEY AUTOINCREMENT,
    tenant_id   TEXT NOT NULL REFERENCES tenants(tenant_id),
    version     TEXT NOT NULL,
    status      TEXT NOT NULL,
    received_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_tenants_msp ON tenants(msp_id);
"""

SEED_MSP = [
    ("msp-alpha", "MSP Alpha (synthetic)"),
    ("msp-beta", "MSP Beta (synthetic)"),
    ("msp-gamma", "MSP Gamma (synthetic)"),
]


def utcnow() -> str:
    return datetime.now(timezone.utc).isoformat()


def new_tenant_id() -> str:
    return "tenant-" + uuid.uuid4().hex[:12]


def connect(db_path: str | None = None) -> sqlite3.Connection:
    path = db_path or DEFAULT_DB_PATH
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path, timeout=30)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA journal_mode=WAL")
    conn.execute("PRAGMA foreign_keys=ON")
    return conn


def init_db(db_path: str | None = None) -> str:
    """Create the schema if needed, seed synthetic MSPs and one signed release.

    Returns the db path used.
    """
    path = db_path or DEFAULT_DB_PATH
    conn = connect(path)
    try:
        conn.executescript(SCHEMA_SQL)
        now = utcnow()
        for msp_id, name in SEED_MSP:
            conn.execute(
                "INSERT OR IGNORE INTO msp_partners(msp_id, name, commission_rate, created_at) VALUES (?,?,?,?)",
                (msp_id, name, "0.25", now),
            )
        # Seed one valid signed release so a fresh deployment is pull-ready.
        image, version = "hybridmsp/dataplane", "1.0.0"
        artifact = b"hybridmsp-dataplane-artifact-1.0.0-synthetic-bytes"
        sha256 = hashlib.sha256(artifact).hexdigest()
        conn.execute(
            "INSERT OR IGNORE INTO signed_releases(version, image, sha256, signature, released_at) VALUES (?,?,?,?,?)",
            (version, image, sha256, sign_manifest(image, version, sha256), now),
        )
        conn.commit()
    finally:
        conn.close()
    return path
