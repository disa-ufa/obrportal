"""Prepare an external-registration review request.

This module hashes supplied artifact bytes.
It does not authenticate actors, verify signatures, authorize
registration, access storage, contact external systems or write data.
"""

from hashlib import sha256

from app.services.mintrud_external_registration_evidence import (
    REQUIRED_ARTIFACTS,
    build_evidence_manifest,
    fingerprint_evidence_manifest,
)

from app.services.mintrud_external_registration_replay import (
    REQUEST_FIELDS,
    normalize_request,
    fingerprint_request,
)


class ExternalRegistrationIntakeError(ValueError):
    pass


MAX_ARTIFACT_BYTES = 32 * 1024 * 1024
MAX_TOTAL_BYTES = 64 * 1024 * 1024

PAYLOAD_FIELDS = REQUEST_FIELDS - {
    "actor_user_id",
    "evidence_sha256",
}


def _require(condition, code):
    if not condition:
        raise ExternalRegistrationIntakeError(code)


def prepare_registration_review(
    *,
    actor_user_id,
    payload,
    artifact_bytes,
):
    """Build a detached request for subsequent trusted validation.

    actor_user_id must eventually originate from authenticated context.
    This pure helper does not establish that authentication itself.
    """

    _require(
        type(payload) is dict
        and set(payload) == PAYLOAD_FIELDS,
        "intake.invalid_payload_scope",
    )

    _require(
        type(artifact_bytes) is dict
        and set(artifact_bytes) == REQUIRED_ARTIFACTS,
        "intake.invalid_artifact_scope",
    )

    hashes = {}
    total = 0

    for name in sorted(REQUIRED_ARTIFACTS):

        data = artifact_bytes[name]

        _require(
            type(data) is bytes,
            "intake.artifact_bytes_required",
        )

        _require(
            0 < len(data) <= MAX_ARTIFACT_BYTES,
            "intake.invalid_artifact_size",
        )

        total += len(data)

        _require(
            total <= MAX_TOTAL_BYTES,
            "intake.total_size_exceeded",
        )

        hashes[name] = sha256(data).hexdigest()

    manifest = build_evidence_manifest(hashes)

    evidence_hash = fingerprint_evidence_manifest(
        manifest
    )

    request = normalize_request({
        **payload,
        "actor_user_id": actor_user_id,
        "evidence_sha256": evidence_hash,
    })

    return {
        "mode": "review_only",
        "request": request,
        "request_sha256": fingerprint_request(request),
        "evidence_manifest": manifest,
        "artifact_count": len(hashes),
        "artifact_bytes_hashed": True,
        "signature_verified": False,
        "artifact_contents_verified": False,
        "registry_reconciliation_verified": False,
        "actor_authenticated": False,
        "write_authorized": False,
        "committed": False,
    }
