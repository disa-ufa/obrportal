
from copy import deepcopy
from datetime import date, datetime, timezone
from hashlib import sha256
import json
from uuid import UUID

from app.services.mintrud_external_registration_replay import (
    build_receipt_identity,
)
from app.services.mintrud_external_registration_evidence import (
    build_external_registration_audit,
    fingerprint_evidence_manifest,
)
from app.services.mintrud_external_registration_local_adapter import (
    verify_database_delta,
)


class ExternalRegistrationReceiptError(ValueError):
    pass


SNAPSHOT_SCHEMA = (
    "obrportal.mintrud.external_obligation_snapshot.v1"
)

APPROVAL_FIELDS = (
    "approved_by_user_id",
    "approved_at",
    "approval_snapshot_json",
    "approval_fingerprint",
    "approval_event_id",
    "approval_invalidated_at",
    "approval_invalidation_reason",
)

PROTECTED_FIELDS = (
    "id",
    "registry",
    "enrollment_id",
    "status",
    "external_id",
    "accepted_at",
    "submitted_at",
    *APPROVAL_FIELDS,
    "last_error",
)

TIMESTAMP_FIELDS = (
    "accepted_at",
    "submitted_at",
    "approved_at",
    "approval_invalidated_at",
)


def require(condition, code):
    if not condition:
        raise ExternalRegistrationReceiptError(code)


def valid_uuid(value):
    try:
        return (
            type(value) is str
            and str(UUID(value)) == value
            and UUID(value).int != 0
        )
    except (ValueError, TypeError, AttributeError):
        return False


def utc_datetime(value):
    if isinstance(value, str):
        value = datetime.fromisoformat(value)

    require(
        isinstance(value, datetime)
        and value.tzinfo is not None
        and value.utcoffset() is not None,
        "receipt.invalid_timestamp",
    )

    return value.astimezone(timezone.utc)


def snapshot_sha256(row):
    require(
        type(row) is dict
        and set(PROTECTED_FIELDS) <= set(row),
        "receipt.snapshot_fields_missing",
    )

    snapshot = {
        key: deepcopy(row[key])
        for key in PROTECTED_FIELDS
    }

    for key in TIMESTAMP_FIELDS:
        if snapshot[key] is not None:
            snapshot[key] = utc_datetime(
                snapshot[key]
            ).isoformat()

    payload = json.dumps(
        {
            "schema": SNAPSHOT_SCHEMA,
            "row": snapshot,
        },
        ensure_ascii=True,
        sort_keys=True,
        separators=(",", ":"),
        allow_nan=False,
    ).encode("utf-8")

    return sha256(payload).hexdigest()


def build_receipt_payloads(
    *,
    request,
    manifest,
    recorded_at,
    before,
    after,
    audit_rows,
):
    # Pure preparation only:
    # no SQL, session, flush or commit.

    identity = build_receipt_identity(request)

    canonical = identity["request"]

    recorded_at = utc_datetime(recorded_at)

    evidence_sha = fingerprint_evidence_manifest(
        manifest
    )

    require(
        canonical["evidence_sha256"] == evidence_sha,
        "receipt.evidence_hash_mismatch",
    )

    registered_on = date.fromisoformat(
        canonical["registered_on"]
    )

    records = canonical["records"]

    ids = {
        row["obligation_id"]
        for row in records
    }

    require(
        type(before) is dict
        and type(after) is dict
        and set(before) == set(after) == ids,
        "receipt.obligation_scope_mismatch",
    )

    changes = []

    for record in records:

        oid = record["obligation_id"]

        old = before[oid]

        require(
            type(old) is dict
            and set(PROTECTED_FIELDS) <= set(old),
            "receipt.snapshot_fields_missing",
        )

        require(
            old["id"] == oid
            and old["registry"] == "mintrud"
            and old["enrollment_id"]
                == record["enrollment_id"]
            and old["status"]
                == record["expected_status"]
            and old["external_id"] is None
            and old["submitted_at"] is None
            and old["accepted_at"] is None,
            "receipt.before_identity_mismatch",
        )

        require(
            old["approval_event_id"]
                == record["expected_approval_event_id"]
            and old["approval_fingerprint"]
                == record["expected_approval_fingerprint"],
            "receipt.approval_baseline_mismatch",
        )

        preserved = (
            record["expected_status"] == "approved"
        )

        if preserved:

            require(
                valid_uuid(old["approved_by_user_id"])
                and old["approved_at"] is not None
                and type(old["approval_snapshot_json"]) is dict
                and bool(old["approval_snapshot_json"])
                and old["approval_invalidated_at"] is None
                and old["approval_invalidation_reason"] is None,
                "receipt.invalid_preserved_approval",
            )

        else:

            require(
                all(
                    old[key] is None
                    for key in APPROVAL_FIELDS
                ),
                "receipt.unexpected_approval_history",
            )

        changes.append({
            "member_id": record["member_id"],
            "enrollment_id": record["enrollment_id"],
            "obligation_id": oid,
            "external_id": record["external_id"],
            "previous_status": record["expected_status"],
            "target_status": "accepted",
            "preserve_approval": preserved,
            "external_set_id": canonical["external_set_id"],
            "registered_on": canonical["registered_on"],
            "evidence_sha256": evidence_sha,
            "create_approval": False,
            "create_submission_attempt": False,
            "create_submission_batch": False,
        })

    require(
        verify_database_delta(
            before=before,
            after=after,
            changes=changes,
            recorded_at=recorded_at,
        ) is True,
        "receipt.database_delta_invalid",
    )

    plan = {
        "mode": "review_only",
        "write_authorized": False,
        "registration_source": "external_manual",
        "protocol_id": canonical["protocol_id"],
        "external_set_id": canonical["external_set_id"],
        "record_count": len(changes),
        "changes": changes,
    }

    expected = build_external_registration_audit(
        plan=plan,
        manifest=manifest,
        actor_user_id=canonical["actor_user_id"],
        operation_id=canonical["operation_id"],
        recorded_at=recorded_at,
    )

    expected_rows = [
        expected["operation_event"],
        *expected["record_events"],
    ]

    expected_by_key = {
        (row["action"], row["entity_id"]): row
        for row in expected_rows
    }

    require(
        type(audit_rows) is list
        and len(audit_rows) == len(records) + 1,
        "receipt.audit_count_mismatch",
    )

    actual_by_key = {}

    audit_ids = set()

    for row in audit_rows:

        require(
            type(row) is dict
            and set(row) == {
                "id",
                "actor_user_id",
                "action",
                "entity_type",
                "entity_id",
                "payload",
            },
            "receipt.audit_fields_mismatch",
        )

        audit_id = row["id"]

        require(
            valid_uuid(audit_id)
            and audit_id not in audit_ids,
            "receipt.audit_id_invalid_or_duplicate",
        )

        key = (
            row["action"],
            row["entity_id"],
        )

        require(
            key not in actual_by_key
            and key in expected_by_key,
            "receipt.audit_scope_mismatch",
        )

        content = {
            name: value
            for name, value in row.items()
            if name != "id"
        }

        require(
            content == expected_by_key[key],
            "receipt.audit_content_mismatch",
        )

        audit_ids.add(audit_id)

        actual_by_key[key] = audit_id

    require(
        set(actual_by_key) == set(expected_by_key),
        "receipt.audit_scope_mismatch",
    )

    op_key = (
        "admin.mintrud_external_registration_operation",
        canonical["protocol_id"],
    )

    operation = {
        "operation_id": canonical["operation_id"],
        "protocol_id": canonical["protocol_id"],
        "actor_user_id": canonical["actor_user_id"],
        "external_set_id": canonical["external_set_id"],
        "registered_on": registered_on,
        "recorded_at": recorded_at,
        "expected_snapshot_sha256":
            canonical["expected_snapshot_sha256"],
        "evidence_sha256": evidence_sha,
        "request_sha256": identity["request_sha256"],
        "request_json": deepcopy(canonical),
        "evidence_manifest": deepcopy(manifest),
        "record_count": len(records),
        "audit_event_id": actual_by_key[op_key],
    }

    receipts = []

    for record in records:

        oid = record["obligation_id"]

        key = (
            "admin.mintrud_external_registration_recorded",
            oid,
        )

        receipts.append({
            "obligation_id": oid,
            "operation_id": canonical["operation_id"],
            "member_id": record["member_id"],
            "enrollment_id": record["enrollment_id"],
            "external_id": record["external_id"],
            "previous_status": record["expected_status"],
            "approval_preserved":
                record["expected_status"] == "approved",
            "before_sha256": snapshot_sha256(before[oid]),
            "after_sha256": snapshot_sha256(after[oid]),
            "audit_event_id": actual_by_key[key],
        })

    return {
        "mode": "rollback_only",
        "operation": operation,
        "records": receipts,
        "write_authorized": False,
        "commit_authorized": False,
        "commit_confirmed": False,
    }
