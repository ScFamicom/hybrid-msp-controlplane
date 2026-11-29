"""Strict Pydantic v2 models for the Control Plane.

Every model uses ``extra="forbid"``: any unexpected field — especially any
business/client/financial field smuggled into a metadata API — is rejected
with HTTP 422 before it ever reaches the database (Cloud Act Immunity).
"""
from __future__ import annotations

from datetime import datetime
from decimal import Decimal
from enum import Enum
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field

# ---------------------------------------------------------------------------
# Thesis 3 (CAIO) pricing constants — editor's own SaaS pricing, never client data
# ---------------------------------------------------------------------------
PLAN_PRICES_EUR: dict[str, Decimal] = {
    "reseau": Decimal("490.00"),    # PME network plan, EUR HT / month
    "monoposte": Decimal("89.00"),  # single-workstation plan, EUR HT / month
}
SETUP_FEE_EUR_HT: Decimal = Decimal("1950.00")   # one-off software setup, excl. hardware leasing
MSP_COMMISSION_RATE: Decimal = Decimal("0.25")   # recurring MSP retrocession: 25 %


class Plan(str, Enum):
    reseau = "reseau"
    monoposte = "monoposte"


class TenantCreate(BaseModel):
    """Tenant creation payload — metadata only."""

    model_config = ConfigDict(extra="forbid")

    tenant_name: str = Field(min_length=3, max_length=80, pattern=r"^[A-Za-z0-9 _.-]+$")
    msp_id: str = Field(min_length=3, max_length=64, pattern=r"^[a-z0-9-]+$")
    plan: Plan
    cert_fingerprint: str = Field(
        pattern=r"^[0-9a-f]{64}$",
        description="SHA-256 fingerprint of the tenant mTLS client certificate",
    )


class LicenseStatusResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tenant_id: str
    status: Literal["active", "suspended", "revoked"]
    plan: Plan
    mrr_eur: Decimal
    msp_commission_eur: Decimal
    net_editor_revenue_eur: Decimal
    cert_fingerprint: str
    checked_at: datetime


class HeartbeatRequest(BaseModel):
    """Health heartbeat — ping/version/status ONLY.

    ``extra="forbid"`` plus the security_guard content scan make it impossible
    to push any business payload through this endpoint.
    """

    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    status: Literal["ok", "degraded", "down"]


class SignedReleaseManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    image: str = Field(min_length=5, max_length=200)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    signature: str = Field(pattern=r"^[0-9a-f]{64}$", description="HMAC-SHA256 of image|version|sha256")
    released_at: datetime


class ReleaseCreate(BaseModel):
    """Inbound release registration (operator-side); the server computes the
    HMAC signature itself."""

    model_config = ConfigDict(extra="forbid")

    version: str = Field(pattern=r"^\d+\.\d+\.\d+$")
    image: str = Field(min_length=5, max_length=200)
    sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class MspBillingSummary(BaseModel):
    model_config = ConfigDict(extra="forbid")

    msp_id: str
    month: str = Field(pattern=r"^\d{4}-\d{2}$")
    active_tenants: int
    mrr_total_eur: Decimal
    msp_commission_eur: Decimal       # 25 % retrocession, e.g. 122.50 on 490.00
    net_editor_revenue_eur: Decimal   # 75 %, e.g. 367.50 on 490.00
