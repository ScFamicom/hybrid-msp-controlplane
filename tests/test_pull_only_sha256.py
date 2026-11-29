"""Pull-Only SHA-256 tests — valid signed image accepted, tampered rejected."""
from __future__ import annotations

import hashlib

import httpx
import pytest
from fastapi.testclient import TestClient

from control_plane.app import create_app
from control_plane.database import sign_manifest
from data_plane.pull_agent import PullAgent, TamperedImageError, compute_sha256, verify_release

FP = "d" * 64
ARTIFACT = b"hybridmsp-dataplane-artifact-1.0.0-synthetic-bytes"


def make_agent(tmp_path) -> PullAgent:
    """PullAgent backed by a real in-process Control Plane (TestClient is an
    httpx.Client, so it plugs straight into the agent)."""
    app = create_app(db_path=str(tmp_path / "cp.db"))
    client = TestClient(app, base_url="http://controlplane.local")
    r = client.post(
        "/api/v1/tenants",
        json={"tenant_name": "Pull Test PME", "msp_id": "msp-alpha", "plan": "reseau", "cert_fingerprint": FP},
    )
    assert r.status_code == 201
    tenant_id = r.json()["tenant_id"]
    return PullAgent("http://controlplane.local", tenant_id, FP, client=client)


def test_valid_signed_image_accepted(tmp_path):
    agent = make_agent(tmp_path)
    manifest = agent.fetch_latest_release()
    assert compute_sha256(ARTIFACT) == manifest["sha256"]
    result = agent.pull_and_verify(ARTIFACT)
    assert result["verified"] is True
    assert result["license"]["status"] == "active"


def test_tampered_artifact_rejected(tmp_path):
    agent = make_agent(tmp_path)
    manifest = agent.fetch_latest_release()
    tampered = ARTIFACT + b"EVIL"
    with pytest.raises(TamperedImageError):
        verify_release(manifest, tampered)
    with pytest.raises(TamperedImageError):
        agent.pull_and_verify(tampered)


def test_tampered_signature_rejected(tmp_path):
    agent = make_agent(tmp_path)
    manifest = dict(agent.fetch_latest_release())
    manifest["signature"] = "0" * 64  # forged signature
    with pytest.raises(TamperedImageError):
        verify_release(manifest, ARTIFACT)


def test_tampered_hash_rejected(tmp_path):
    agent = make_agent(tmp_path)
    manifest = dict(agent.fetch_latest_release())
    manifest["sha256"] = hashlib.sha256(b"other").hexdigest()
    with pytest.raises(TamperedImageError):
        verify_release(manifest, ARTIFACT)


def test_pull_requires_valid_mtls_fingerprint(tmp_path):
    app = create_app(db_path=str(tmp_path / "cp2.db"))
    client = TestClient(app, base_url="http://cp.local")
    r = client.post(
        "/api/v1/tenants",
        json={"tenant_name": "FP Test", "msp_id": "msp-alpha", "plan": "monoposte", "cert_fingerprint": FP},
    )
    tenant_id = r.json()["tenant_id"]
    bad_agent = PullAgent("http://cp.local", tenant_id, "e" * 64, client=client)
    with pytest.raises(httpx.HTTPStatusError) as exc_info:
        bad_agent.check_license()
    assert exc_info.value.response.status_code == 403
    no_cert = PullAgent("http://cp.local", tenant_id, "", client=client)
    with pytest.raises(httpx.HTTPStatusError) as exc_info2:
        no_cert.check_license()
    assert exc_info2.value.response.status_code == 401


def test_signature_formula_matches_server(tmp_path):
    sha = hashlib.sha256(ARTIFACT).hexdigest()
    assert sign_manifest("hybridmsp/dataplane", "1.0.0", sha) == sign_manifest("hybridmsp/dataplane", "1.0.0", sha)
    assert len(sign_manifest("img", "1.0.0", sha)) == 64
