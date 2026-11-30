"""Pure evidence and audit contract for external Mintrud registration.

Does not persist data, verify cryptographic signatures, access storage,
authenticate actors or authorize registration.
"""

import hashlib
import json
from datetime import date, datetime, timezone
from re import fullmatch
from uuid import UUID


class ExternalRegistrationEvidenceError(ValueError):
    pass


REQUIRED_ARTIFACTS = frozenset({
    "source_json",
    "reconciliation_map",
    "original_import_xml",
    "submitted_set_xml",
    "registry_extract_pdf",
    "registry_extract_signature",
    "registry_export_xlsx",
})


def _require(condition, code):
    if not condition:
        raise ExternalRegistrationEvidenceError(code)


def _uuid(value, version=None):
    try:
        if not isinstance(value, str):
            return False
        parsed = UUID(value)
        return (
            parsed.int != 0
            and str(parsed) == value
            and (version is None or parsed.version == version)
        )
    except (ValueError, TypeError, AttributeError):
        return False


def _sha256(value):
    return (
        isinstance(value, str)
        and fullmatch(r"[0-9a-f]{64}", value) is not None
    )


def _number(value):
    return (
        isinstance(value, str)
        and fullmatch(r"[1-9][0-9]{0,31}", value) is not None
    )


def _date(value):
    try:
        return (
            isinstance(value, str)
            and date.fromisoformat(value).isoformat() == value
        )
    except (ValueError, TypeError):
        return False


def build_evidence_manifest(artifacts):
    """Validate supplied artifact digests, not their authenticity."""

    _require(
        isinstance(artifacts, dict)
        and set(artifacts) == REQUIRED_ARTIFACTS,
        "evidence.artifact_scope_mismatch",
    )

    _require(
        all(_sha256(value) for value in artifacts.values()),
        "evidence.invalid_artifact_hash",
    )

    return {
        "schema": "obrportal.mintrud.external_evidence.v1",
        "artifacts": dict(sorted(artifacts.items())),
        "signature_verification": "not_performed",
    }


def fingerprint_evidence_manifest(manifest):
    _require(
        isinstance(manifest, dict)
        and "artifacts" in manifest,
        "evidence.invalid_manifest",
    )

    expected = build_evidence_manifest(manifest["artifacts"])

    _require(
        manifest == expected,
        "evidence.manifest_changed",
    )

    canonical = json.dumps(
        expected,
        sort_keys=True,
        separators=(",", ":"),
        ensure_ascii=True,
    ).encode("utf-8")

    return hashlib.sha256(canonical).hexdigest()


def build_external_registration_audit(
    *,
    plan,
    manifest,
    actor_user_id,
    operation_id,
    recorded_at,
):
    """Return proposed audit events without modifying input data."""

    _require(
        _uuid(actor_user_id),
        "evidence.invalid_actor",
    )

    _require(
        _uuid(operation_id, version=4),
        "evidence.invalid_operation_id",
    )

    _require(
        isinstance(recorded_at, datetime)
        and recorded_at.tzinfo is not None
        and recorded_at.utcoffset() is not None,
        "evidence.invalid_recorded_at",
    )

    timestamp = recorded_at.astimezone(timezone.utc).isoformat()

    evidence_sha = fingerprint_evidence_manifest(manifest)

    _require(
        isinstance(plan, dict)
        and plan.get("mode") == "review_only"
        and plan.get("write_authorized") is False
        and plan.get("registration_source") == "external_manual",
        "evidence.invalid_plan",
    )

    protocol_id = plan.get("protocol_id")
    set_id = plan.get("external_set_id")

    _require(
        _uuid(protocol_id) and _number(set_id),
        "evidence.invalid_scope",
    )

    changes = plan.get("changes")

    _require(
        isinstance(changes, list)
        and type(plan.get("record_count")) is int
        and 1 <= len(changes) <= 100
        and len(changes) == plan["record_count"]
        and all(isinstance(r, dict) for r in changes),
        "evidence.invalid_record_count",
    )

    for key in (
        "member_id",
        "enrollment_id",
        "obligation_id",
        "external_id",
    ):
        values = [r.get(key) for r in changes]
        validator = _number if key == "external_id" else _uuid

        _require(
            all(validator(value) for value in values),
            "evidence.invalid_" + key,
        )

        _require(
            len(set(values)) == len(changes),
            "evidence.duplicate_" + key,
        )

    events = []
    registration_dates = set()

    for change in changes:

        old_status = change.get("previous_status")

        _require(
            isinstance(old_status, str)
            and old_status in {"approved", "ready", "pending_data"}
            and change.get("target_status") == "accepted",
            "evidence.invalid_status_transition",
        )

        _require(
            change.get("preserve_approval") is
                (old_status == "approved")
            and all(
                change.get(key) is False
                for key in (
                    "create_approval",
                    "create_submission_attempt",
                    "create_submission_batch",
                )
            ),
            "evidence.fabricated_history",
        )

        _require(
            change.get("external_set_id") == set_id
            and change.get("evidence_sha256") == evidence_sha
            and _date(change.get("registered_on")),
            "evidence.record_scope_mismatch",
        )

        registration_dates.add(change["registered_on"])

        events.append({
            "actor_user_id": actor_user_id,
            "action": "admin.mintrud_external_registration_recorded",
            "entity_type": "registry_obligation",
            "entity_id": change["obligation_id"],
            "payload": {
                "schema": "obrportal.mintrud.external_registration.v1",
                "operation_id": operation_id,
                "registration_source": "external_manual",
                "protocol_id": protocol_id,
                "member_id": change["member_id"],
                "enrollment_id": change["enrollment_id"],
                "obligation_id": change["obligation_id"],
                "external_set_id": set_id,
                "external_id": change["external_id"],
                "registered_on": change["registered_on"],
                "recorded_at": timestamp,
                "previous_status": old_status,
                "target_status": "accepted",
                "approval_preserved": change["preserve_approval"],
                "evidence_sha256": evidence_sha,
            },
        })

    _require(
        len(registration_dates) == 1,
        "evidence.mixed_registration_dates",
    )

    operation = {
        "actor_user_id": actor_user_id,
        "action": "admin.mintrud_external_registration_operation",
        "entity_type": "mintrud_knowledge_protocol",
        "entity_id": protocol_id,
        "payload": {
            "operation_id": operation_id,
            "registration_source": "external_manual",
            "external_set_id": set_id,
            "registered_on": next(iter(registration_dates)),
            "recorded_at": timestamp,
            "record_count": len(events),
            "evidence_sha256": evidence_sha,
            "evidence_manifest": build_evidence_manifest(
                manifest["artifacts"]
            ),
        },
    }

    return {
        "mode": "review_only",
        "write_authorized": False,
        "operation_event": operation,
        "record_events": events,
        "event_count": len(events) + 1,
    }
