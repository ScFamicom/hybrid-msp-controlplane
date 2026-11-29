"""Control Plane FastAPI application (cloud, multi-tenant, metadata only).

Endpoints
---------
GET  /health
POST /api/v1/tenants                              # create tenant bound to an MSP
GET  /api/v1/tenants/{tenant_id}/license          # license check (mTLS fingerprint header)
POST /api/v1/tenants/{tenant_id}/heartbeat        # ping/version/status only — business payload rejected
POST /api/v1/releases                             # register a release; server signs it (HMAC-SHA256)
GET  /api/v1/releases/latest                      # latest signed manifest (mTLS fingerprint required)
GET  /api/v1/msp/{msp_id}/billing                 # exact Decimal billing: MRR, 25% MSP commission, 75% net
"""
from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
from typing import Optional

from fastapi import FastAPI, Header, HTTPException, Query, status

from . import database as db
from .models import (
    MSP_COMMISSION_RATE,
    PLAN_PRICES_EUR,
    SETUP_FEE_EUR_HT,
    HeartbeatRequest,
    LicenseStatusResponse,
    MspBillingSummary,
    ReleaseCreate,
    SignedReleaseManifest,
    TenantCreate,
)
from .security_guard import (
    enforce_clean_metadata,
    ensure_fingerprint_allowed,
    require_client_cert_fingerprint,
    scan_payload,
)


def _q2(value: Decimal) -> Decimal:
    return value.quantize(Decimal("0.01"))


def create_app(db_path: Optional[str] = None) -> FastAPI:
    db.init_db(db_path)
    path = db_path or db.DEFAULT_DB_PATH

    app = FastAPI(
        title="hybrid-msp-controlplane — Control Plane",
        version="1.0.0",
        description="Multi-tenant SaaS control plane. Metadata only — Cloud Act immune by design.",
    )

    # ------------------------------------------------------------------ misc
    @app.get("/health")
    def health() -> dict:
        return {"status": "ok", "plane": "control", "time": db.utcnow()}

    # -------------------------------------------------------------- tenants
    @app.post("/api/v1/tenants", status_code=status.HTTP_201_CREATED)
    def create_tenant(payload: TenantCreate):
        # Content scan on top of extra="forbid": defense in depth.
        enforce_clean_metadata(payload.model_dump())
        conn = db.connect(path)
        try:
            msp = conn.execute(
                "SELECT msp_id FROM msp_partners WHERE msp_id = ?", (payload.msp_id,)
            ).fetchone()
            if msp is None:
                raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "unknown msp_id")
            tenant_id = db.new_tenant_id()
            now = db.utcnow()
            mrr = PLAN_PRICES_EUR[payload.plan.value]
            conn.execute(
                "INSERT INTO tenants(tenant_id, msp_id, name, plan, status, cert_fingerprint, created_at)"
                " VALUES (?,?,?,?,'active',?,?)",
                (tenant_id, payload.msp_id, payload.tenant_name, payload.plan.value, payload.cert_fingerprint, now),
            )
            conn.execute(
                "INSERT INTO subscriptions(tenant_id, plan, mrr_eur, setup_fee_eur_ht, status, created_at)"
                " VALUES (?,?,?,?,'active',?)",
                (tenant_id, payload.plan.value, str(mrr), str(SETUP_FEE_EUR_HT), now),
            )
            conn.commit()
        finally:
            conn.close()
        return {
            "tenant_id": tenant_id,
            "msp_id": payload.msp_id,
            "plan": payload.plan.value,
            "mrr_eur": str(mrr),
            "setup_fee_eur_ht": str(SETUP_FEE_EUR_HT),
            "note": "software setup only; hardware is financed separately via client leasing (zero editor capex)",
        }

    # -------------------------------------------------------------- license
    @app.get("/api/v1/tenants/{tenant_id}/license", response_model=LicenseStatusResponse)
    def license_status(
        tenant_id: str,
        x_client_cert_fingerprint: Optional[str] = Header(default=None, alias="X-Client-Cert-Fingerprint"),
    ):
        fingerprint = require_client_cert_fingerprint(
            {"X-Client-Cert-Fingerprint": x_client_cert_fingerprint or ""}
        )
        conn = db.connect(path)
        try:
            tenant = conn.execute(
                "SELECT tenant_id, plan, status, cert_fingerprint FROM tenants WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()
            if tenant is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown tenant_id")
            ensure_fingerprint_allowed(fingerprint, {tenant["cert_fingerprint"]})
            sub = conn.execute(
                "SELECT mrr_eur FROM subscriptions WHERE tenant_id = ? AND status = 'active' ORDER BY subscription_id DESC LIMIT 1",
                (tenant_id,),
            ).fetchone()
        finally:
            conn.close()
        mrr = Decimal(sub["mrr_eur"]) if sub else Decimal("0.00")
        commission = _q2(mrr * MSP_COMMISSION_RATE)
        return LicenseStatusResponse(
            tenant_id=tenant_id,
            status=tenant["status"],
            plan=tenant["plan"],
            mrr_eur=mrr,
            msp_commission_eur=commission,
            net_editor_revenue_eur=_q2(mrr - commission),
            cert_fingerprint=fingerprint,
            checked_at=datetime.now(timezone.utc),
        )

    # ------------------------------------------------------------ heartbeat
    @app.post("/api/v1/tenants/{tenant_id}/heartbeat")
    def heartbeat(
        tenant_id: str,
        payload: HeartbeatRequest,
        x_client_cert_fingerprint: Optional[str] = Header(default=None, alias="X-Client-Cert-Fingerprint"),
    ):
        fingerprint = require_client_cert_fingerprint(
            {"X-Client-Cert-Fingerprint": x_client_cert_fingerprint or ""}
        )
        # Barrier: even with a valid model shape, scan the raw content for any
        # smuggled sensitive/business field -> HTTP 422.
        enforce_clean_metadata(payload.model_dump())
        conn = db.connect(path)
        try:
            tenant = conn.execute(
                "SELECT cert_fingerprint FROM tenants WHERE tenant_id = ?", (tenant_id,)
            ).fetchone()
            if tenant is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown tenant_id")
            ensure_fingerprint_allowed(fingerprint, {tenant["cert_fingerprint"]})
            conn.execute(
                "INSERT INTO health_heartbeats(tenant_id, version, status, received_at) VALUES (?,?,?,?)",
                (tenant_id, payload.version, payload.status, db.utcnow()),
            )
            conn.commit()
        finally:
            conn.close()
        return {"received": True, "tenant_id": tenant_id, "version": payload.version, "status": payload.status}

    # ------------------------------------------------------------- releases
    @app.post("/api/v1/releases", status_code=status.HTTP_201_CREATED, response_model=SignedReleaseManifest)
    def create_release(payload: ReleaseCreate):
        enforce_clean_metadata(payload.model_dump())
        signature = db.sign_manifest(payload.image, payload.version, payload.sha256)
        released_at = db.utcnow()
        conn = db.connect(path)
        try:
            conn.execute(
                "INSERT INTO signed_releases(version, image, sha256, signature, released_at) VALUES (?,?,?,?,?)"
                " ON CONFLICT(version) DO UPDATE SET image=excluded.image, sha256=excluded.sha256,"
                " signature=excluded.signature, released_at=excluded.released_at",
                (payload.version, payload.image, payload.sha256, signature, released_at),
            )
            conn.commit()
        finally:
            conn.close()
        return SignedReleaseManifest(
            version=payload.version,
            image=payload.image,
            sha256=payload.sha256,
            signature=signature,
            released_at=datetime.now(timezone.utc),
        )

    @app.get("/api/v1/releases/latest", response_model=SignedReleaseManifest)
    def latest_release(
        x_client_cert_fingerprint: Optional[str] = Header(default=None, alias="X-Client-Cert-Fingerprint"),
    ):
        fingerprint = require_client_cert_fingerprint(
            {"X-Client-Cert-Fingerprint": x_client_cert_fingerprint or ""}
        )
        conn = db.connect(path)
        try:
            known = {row["cert_fingerprint"] for row in conn.execute("SELECT cert_fingerprint FROM tenants")}
            ensure_fingerprint_allowed(fingerprint, known)
            row = conn.execute(
                "SELECT version, image, sha256, signature, released_at FROM signed_releases ORDER BY released_at DESC, version DESC LIMIT 1"
            ).fetchone()
        finally:
            conn.close()
        if row is None:
            raise HTTPException(status.HTTP_404_NOT_FOUND, "no signed release available")
        return SignedReleaseManifest(
            version=row["version"],
            image=row["image"],
            sha256=row["sha256"],
            signature=row["signature"],
            released_at=datetime.fromisoformat(row["released_at"]),
        )

    # -------------------------------------------------------------- billing
    @app.get("/api/v1/msp/{msp_id}/billing", response_model=MspBillingSummary)
    def msp_billing(msp_id: str, month: str = Query(default_factory=lambda: datetime.now(timezone.utc).strftime("%Y-%m"))):
        if not msp_id or len(msp_id) < 3:
            raise HTTPException(status.HTTP_422_UNPROCESSABLE_ENTITY, "invalid msp_id")
        conn = db.connect(path)
        try:
            msp = conn.execute("SELECT msp_id FROM msp_partners WHERE msp_id = ?", (msp_id,)).fetchone()
            if msp is None:
                raise HTTPException(status.HTTP_404_NOT_FOUND, "unknown msp_id")
            rows = conn.execute(
                "SELECT s.mrr_eur FROM subscriptions s JOIN tenants t ON t.tenant_id = s.tenant_id"
                " WHERE t.msp_id = ? AND t.status = 'active' AND s.status = 'active'",
                (msp_id,),
            ).fetchall()
        finally:
            conn.close()
        mrr_total = sum((Decimal(r["mrr_eur"]) for r in rows), Decimal("0.00"))
        commission = _q2(mrr_total * MSP_COMMISSION_RATE)
        return MspBillingSummary(
            msp_id=msp_id,
            month=month,
            active_tenants=len(rows),
            mrr_total_eur=_q2(mrr_total),
            msp_commission_eur=commission,
            net_editor_revenue_eur=_q2(mrr_total - commission),
        )

    # ------------------------------------------------------- debug/introspect
    @app.get("/api/v1/_debug/scan")
    def debug_scan(payload: dict):
        """Utility: show what the Cloud Act guard would flag in any payload."""
        return {"violations": scan_payload(payload)}

    return app


app = create_app()
