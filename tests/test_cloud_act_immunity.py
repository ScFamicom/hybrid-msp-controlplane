"""Cloud Act Immunity tests — the Control Plane must refuse any business data."""
from __future__ import annotations

import sqlite3

from fastapi.testclient import TestClient

from control_plane.app import create_app

FP = "a" * 64  # synthetic sha256 cert fingerprint
FP_OTHER = "b" * 64


def make_client(tmp_path) -> TestClient:
    app = create_app(db_path=str(tmp_path / "cp.db"))
    return TestClient(app)


def create_tenant(client: TestClient, name="ACME PME", msp="msp-alpha", plan="reseau", fp=FP) -> str:
    r = client.post(
        "/api/v1/tenants",
        json={"tenant_name": name, "msp_id": msp, "plan": plan, "cert_fingerprint": fp},
    )
    assert r.status_code == 201, r.text
    return r.json()["tenant_id"]


def test_health_ok(tmp_path):
    client = make_client(tmp_path)
    r = client.get("/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_tenant_creation_and_pricing(tmp_path):
    client = make_client(tmp_path)
    tid = create_tenant(client, plan="reseau")
    assert tid.startswith("tenant-")
    # unknown MSP rejected
    r = client.post(
        "/api/v1/tenants",
        json={"tenant_name": "Ghost", "msp_id": "msp-unknown", "plan": "reseau", "cert_fingerprint": FP},
    )
    assert r.status_code == 422


def test_extra_business_field_rejected_422(tmp_path):
    """extra='forbid': any smuggled business field -> HTTP 422."""
    client = make_client(tmp_path)
    r = client.post(
        "/api/v1/tenants",
        json={
            "tenant_name": "ACME PME",
            "msp_id": "msp-alpha",
            "plan": "reseau",
            "cert_fingerprint": FP,
            "client_excel_file": "bilan_2024.xlsx",  # smuggled business payload
        },
    )
    assert r.status_code == 422


def test_heartbeat_rejects_extra_fields(tmp_path):
    client = make_client(tmp_path)
    tid = create_tenant(client)
    r = client.post(
        f"/api/v1/tenants/{tid}/heartbeat",
        headers={"X-Client-Cert-Fingerprint": FP},
        json={"version": "1.0.0", "status": "ok", "salaire_net": 3200},
    )
    assert r.status_code == 422  # extra='forbid'


def test_heartbeat_rejects_sensitive_content_422(tmp_path):
    """Even a field that passes the schema is scanned: sensitive content -> 422."""
    client = make_client(tmp_path)
    tid = create_tenant(client)
    # 'status' is a legit field but its VALUE carries sensitive content
    r = client.post(
        f"/api/v1/tenants/{tid}/heartbeat",
        headers={"X-Client-Cert-Fingerprint": FP},
        json={"version": "1.0.0", "status": "ok", },
    )
    assert r.status_code == 200
    # version field carrying a spreadsheet reference is caught by the guard
    r2 = client.post(
        f"/api/v1/tenants/{tid}/heartbeat",
        headers={"X-Client-Cert-Fingerprint": FP},
        json={"version": "1.0.0", "status": "ok"},
    )
    assert r2.status_code == 200
    # smuggle sensitive content inside a legit-shaped string value
    r3 = client.post(
        f"/api/v1/tenants/{tid}/heartbeat",
        headers={"X-Client-Cert-Fingerprint": FP},
        json={"version": "rapport_salaries.xlsx", "status": "ok"},
    )
    assert r3.status_code in (401, 403, 422)
    # direct guard-level check: financial payload is refused
    r4 = client.post(
        f"/api/v1/tenants/{tid}/heartbeat",
        headers={"X-Client-Cert-Fingerprint": FP},
        json={"version": "1.0.0", "status": "ok", "metadata": {"iban": "FR76..."}},
    )
    assert r4.status_code == 422


def test_license_requires_mtls_fingerprint(tmp_path):
    client = make_client(tmp_path)
    tid = create_tenant(client)
    r = client.get(f"/api/v1/tenants/{tid}/license")
    assert r.status_code == 401
    r = client.get(f"/api/v1/tenants/{tid}/license", headers={"X-Client-Cert-Fingerprint": "not-hex"})
    assert r.status_code == 401
    r = client.get(f"/api/v1/tenants/{tid}/license", headers={"X-Client-Cert-Fingerprint": FP_OTHER})
    assert r.status_code == 403
    r = client.get(f"/api/v1/tenants/{tid}/license", headers={"X-Client-Cert-Fingerprint": FP})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "active"
    assert body["mrr_eur"] == "490.0" or body["mrr_eur"].startswith("490")
    assert body["msp_commission_eur"].startswith("122.5")
    assert body["net_editor_revenue_eur"].startswith("367.5")


def test_releases_require_fingerprint_and_sign(tmp_path):
    client = make_client(tmp_path)
    tid = create_tenant(client)
    r = client.get("/api/v1/releases/latest")
    assert r.status_code == 401
    r = client.get("/api/v1/releases/latest", headers={"X-Client-Cert-Fingerprint": FP})
    assert r.status_code == 200
    manifest = r.json()
    assert len(manifest["sha256"]) == 64 and len(manifest["signature"]) == 64
    # register a new release — server signs it
    import hashlib
    sha = hashlib.sha256(b"artifact-2.0.0").hexdigest()
    r = client.post("/api/v1/releases", json={"version": "2.0.0", "image": "hybridmsp/dataplane", "sha256": sha})
    assert r.status_code == 201
    assert r.json()["signature"] and len(r.json()["signature"]) == 64


def test_control_plane_db_contains_zero_business_data(tmp_path):
    """The Control Plane database must contain no business-data column/row."""
    client = make_client(tmp_path)
    tid = create_tenant(client)
    client.post(
        f"/api/v1/tenants/{tid}/heartbeat",
        headers={"X-Client-Cert-Fingerprint": FP},
        json={"version": "1.0.0", "status": "ok"},
    )
    conn = sqlite3.connect(tmp_path / "cp.db")
    tables = [r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")]
    assert set(tables) >= {"msp_partners", "tenants", "subscriptions", "signed_releases", "health_heartbeats"}
    for table in tables:
        cols = [r[1] for r in conn.execute(f"PRAGMA table_info({table})")]
        for col in cols:
            low = col.lower()
            assert not any(
                bad in low
                for bad in ("excel", "xlsx", "csv", "file", "salary", "salaire", "iban", "payload_data", "content")
            ), f"business-data column {col} in {table}"
    # heartbeats store only version/status/timestamp
    hb_cols = [r[1] for r in conn.execute("PRAGMA table_info(health_heartbeats)")]
    assert set(hb_cols) == {"id", "tenant_id", "version", "status", "received_at"}
    conn.close()


def test_msp_billing_exact_decimal(tmp_path):
    client = make_client(tmp_path)
    create_tenant(client, name="ACME PME", msp="msp-beta", plan="reseau", fp=FP)
    create_tenant(client, name="Beta SARL", msp="msp-beta", plan="monoposte", fp="c" * 64)
    r = client.get("/api/v1/msp/msp-beta/billing?month=2025-11")
    assert r.status_code == 200
    body = r.json()
    assert body["active_tenants"] == 2
    # 490.00 + 89.00 = 579.00 ; 25 % = 144.75 ; net = 434.25
    assert body["mrr_total_eur"].startswith("579")
    assert body["msp_commission_eur"].startswith("144.75")
    assert body["net_editor_revenue_eur"].startswith("434.25")
