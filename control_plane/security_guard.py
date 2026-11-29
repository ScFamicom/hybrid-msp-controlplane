"""Cloud Act Immunity Guard — strict inspector for the Control Plane.

Two layers of defense:

1. Schema layer: every Pydantic model uses ``extra="forbid"`` so any unknown
   field (any business/client field) is rejected with HTTP 422.
2. Content layer: :func:`scan_payload` recursively inspects every key and
   string value of an inbound JSON payload and flags sensitive content
   (spreadsheets, financial data, salaries, employee names, file uploads…).
   Any hit is rejected with HTTP 422; an attempt to reach tenant resources
   without a valid mTLS client-certificate fingerprint is rejected with
   HTTP 401 (missing) or 403 (forged / bound to another tenant).
"""
from __future__ import annotations

import re
from typing import Any

from fastapi import HTTPException, status

# Lowercase substrings that must NEVER appear in keys or string values of a
# Control Plane payload. Tuned to catch exfiltration attempts of client
# business data (Cloud Act surface) while never matching legitimate metadata
# fields (tenant ids, versions, statuses, image refs, hashes…).
SENSITIVE_PATTERNS: list[str] = [
    # files / spreadsheets
    "xlsx", "xlsm", ".xls", "csv", "tableur", "spreadsheet", "excel",
    "fichier", "file_content", "attachment", "upload", "blob",
    # financial data
    "iban", "bic", "swift", "bank", "banque", "compte_bancaire",
    "salary", "salaire", "payroll", "paie", "remuneration",
    "chiffre_affaires", "ca_ht", "ca_ttc", "marge", "margin",
    "invoice", "facture", "devis", "quote", "amount", "montant",
    "prix", "price", "tarif_client", "tax", "impot",
    # personal / employee data
    "employee", "salarie", "prenom", "nom_famille", "ssn", "nir",
    "date_naissance", "adresse_postale",
]

_SENSITIVE_RE = re.compile("|".join(re.escape(p) for p in SENSITIVE_PATTERNS), re.IGNORECASE)
_FINGERPRINT_RE = re.compile(r"^[0-9a-f]{64}$")

CERT_HEADER = "X-Client-Cert-Fingerprint"


def scan_payload(obj: Any, path: str = "$") -> list[str]:
    """Return the list of sensitive-content violations found in *obj*."""
    violations: list[str] = []
    if isinstance(obj, dict):
        for key, value in obj.items():
            if _SENSITIVE_RE.search(str(key)):
                violations.append(f"{path}.{key} (sensitive key)")
            violations.extend(scan_payload(value, f"{path}.{key}"))
    elif isinstance(obj, (list, tuple)):
        for idx, value in enumerate(obj):
            violations.extend(scan_payload(value, f"{path}[{idx}]"))
    elif isinstance(obj, str):
        if _SENSITIVE_RE.search(obj):
            violations.append(f"{path} (sensitive value)")
    return violations


def enforce_clean_metadata(payload: Any) -> None:
    """Raise HTTP 422 if *payload* carries any sensitive/business content."""
    violations = scan_payload(payload)
    if violations:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail={
                "error": "CLOUD_ACT_IMMUNITY_VIOLATION",
                "message": "Control Plane accepts metadata only; business/client data is forbidden.",
                "violations": violations,
            },
        )


def require_client_cert_fingerprint(headers: Any) -> str:
    """Extract and validate the simulated mTLS client-cert fingerprint header.

    Raises HTTP 401 when absent/malformed.
    """
    raw = headers.get(CERT_HEADER)
    if not raw:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="missing mTLS client certificate fingerprint "
                   f"(header '{CERT_HEADER}') — pull-only agent must authenticate",
        )
    fingerprint = raw.strip().lower()
    if not _FINGERPRINT_RE.match(fingerprint):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="malformed client certificate fingerprint (expected 64 hex chars, SHA-256)",
        )
    return fingerprint


def ensure_fingerprint_allowed(fingerprint: str, allowed: set[str]) -> None:
    """Raise HTTP 403 when the fingerprint is not registered for this tenant."""
    if fingerprint not in allowed:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="client certificate fingerprint not registered for this tenant",
        )
