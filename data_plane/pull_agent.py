"""Pull-Only update agent (Data Plane side).

Runs as a scheduled nightly job (03:00 local) on the SME appliance. It opens
**ZERO inbound port**: it only performs *outbound* HTTPS calls (simulated
mTLS via the ``X-Client-Cert-Fingerprint`` header) to the Control Plane to:

1. verify the tenant license,
2. fetch the latest signed Docker release manifest,
3. recompute the artifact SHA-256 and verify the HMAC-SHA256 manifest
   signature **before applying anything** — any tampered/corrupted/unsigned
   image is rejected with a traced alert (:class:`TamperedImageError`).
"""
from __future__ import annotations

import argparse
import hashlib
import logging
import os
import time
from datetime import datetime, timedelta
from typing import Optional

import httpx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives import hmac as crypto_hmac
from cryptography.hazmat.primitives.constant_time import bytes_eq

from control_plane.database import DEFAULT_SIGNING_KEY

log = logging.getLogger("pull_agent")

CERT_HEADER = "X-Client-Cert-Fingerprint"
NIGHTLY_HOUR = 3  # 03:00 local — pull-only maintenance window


class TamperedImageError(Exception):
    """Raised when an image/manifest fails SHA-256 or signature verification."""


def compute_sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _hmac_sha256_hex(key: str, message: str) -> str:
    """HMAC-SHA256 via the `cryptography` library (constant-time capable)."""
    mac = crypto_hmac.HMAC(key.encode("utf-8"), hashes.SHA256())
    mac.update(message.encode("utf-8"))
    return mac.finalize().hex()


def verify_release(manifest: dict, artifact: bytes, key: Optional[str] = None) -> bool:
    """Recompute SHA-256 of *artifact* and verify the manifest HMAC-SHA256
    signature (via `cryptography`, constant-time comparison).

    Returns True only if BOTH checks pass; raises TamperedImageError otherwise.
    """
    key = key or os.environ.get("CONTROL_PLANE_SIGNING_KEY", DEFAULT_SIGNING_KEY)
    digest = compute_sha256(artifact)
    if not bytes_eq(digest.encode("utf-8"), str(manifest.get("sha256", "")).encode("utf-8")):
        raise TamperedImageError(
            f"SHA-256 mismatch for {manifest.get('image')}:{manifest.get('version')} "
            f"(expected {manifest.get('sha256')}, computed {digest}) — image corrupted or tampered, REJECTED"
        )
    expected_sig = _hmac_sha256_hex(key, f"{manifest['image']}|{manifest['version']}|{manifest['sha256']}")
    provided_sig = str(manifest.get("signature", ""))
    if not bytes_eq(expected_sig.encode("utf-8"), provided_sig.encode("utf-8")):
        raise TamperedImageError(
            f"HMAC-SHA256 signature invalid for {manifest.get('image')}:{manifest.get('version')} — REJECTED"
        )
    return True


class PullAgent:
    """Outbound-only client. It never listens on any port."""

    def __init__(
        self,
        base_url: str,
        tenant_id: str,
        cert_fingerprint: str,
        client: Optional[httpx.Client] = None,
        timeout: float = 15.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.tenant_id = tenant_id
        self.cert_fingerprint = cert_fingerprint
        self._client = client
        self._timeout = timeout

    def _headers(self) -> dict:
        return {CERT_HEADER: self.cert_fingerprint}

    def _get_client(self) -> httpx.Client:
        if self._client is None:
            self._client = httpx.Client(base_url=self.base_url, timeout=self._timeout)
        return self._client

    # ------------------------------------------------------------- steps
    def check_license(self) -> dict:
        r = self._get_client().get(f"/api/v1/tenants/{self.tenant_id}/license", headers=self._headers())
        r.raise_for_status()
        return r.json()

    def fetch_latest_release(self) -> dict:
        r = self._get_client().get("/api/v1/releases/latest", headers=self._headers())
        r.raise_for_status()
        return r.json()

    def pull_and_verify(self, artifact_bytes: bytes, key: Optional[str] = None) -> dict:
        """Full nightly flow: license check → manifest fetch → crypto verify."""
        license_info = self.check_license()
        if license_info.get("status") != "active":
            raise TamperedImageError(f"license not active ({license_info.get('status')}) — update aborted")
        manifest = self.fetch_latest_release()
        verify_release(manifest, artifact_bytes, key=key)
        log.info(
            "RELEASE VERIFIED image=%s:%s sha256=%s…%s",
            manifest["image"], manifest["version"], manifest["sha256"][:8], manifest["sha256"][-8:],
        )
        return {"license": license_info, "manifest": manifest, "verified": True}


def seconds_until_next_3am(now: Optional[datetime] = None) -> float:
    now = now or datetime.now()
    target = now.replace(hour=NIGHTLY_HOUR, minute=0, second=0, microsecond=0)
    if target <= now:
        target += timedelta(days=1)
    return (target - now).total_seconds()


def run_once(base_url: str, tenant_id: str, cert_fingerprint: str, artifact_bytes: bytes) -> dict:
    agent = PullAgent(base_url, tenant_id, cert_fingerprint)
    return agent.pull_and_verify(artifact_bytes)


def main() -> None:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    parser = argparse.ArgumentParser(description="Pull-only nightly agent (03:00, zero inbound port)")
    parser.add_argument("--once", action="store_true", help="run one pull immediately instead of waiting for 03:00")
    parser.add_argument("--base-url", default=os.environ.get("CONTROL_PLANE_URL", "http://localhost:8000"))
    parser.add_argument("--tenant-id", default=os.environ.get("TENANT_ID", "tenant-demo"))
    parser.add_argument("--cert-fingerprint", default=os.environ.get("CLIENT_CERT_FINGERPRINT", ""))
    args = parser.parse_args()

    artifact = b"hybridmsp-dataplane-artifact-1.0.0-synthetic-bytes"  # simulated downloaded image blob
    if args.once:
        run_once(args.base_url, args.tenant_id, args.cert_fingerprint, artifact)
        return
    while True:
        wait = seconds_until_next_3am()
        log.info("next pull-only maintenance window in %.0f s (03:00, outbound only)", wait)
        time.sleep(wait)
        try:
            run_once(args.base_url, args.tenant_id, args.cert_fingerprint, artifact)
        except TamperedImageError as exc:
            log.error("ALERT: tampered/corrupted image rejected — %s", exc)


if __name__ == "__main__":
    main()
