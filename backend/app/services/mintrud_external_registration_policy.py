"""Pure planning policy for externally registered Mintrud records.

No database, filesystem, network or authorization operations.
A successful plan is not permission to persist registration.
Evidence authenticity must be established separately.
"""

from datetime import date
from re import fullmatch
from uuid import UUID


class ExternalRegistrationPolicyError(ValueError):
    pass


ALLOWED_SOURCE_STATUSES = frozenset({
    "pending_data",
    "ready",
    "approved",
})


def _require(condition, code):
    if not condition:
        raise ExternalRegistrationPolicyError(code)


def _uuid(value):
    try:
        return isinstance(value, str) and str(UUID(value)) == value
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


def plan_external_registration(
    *,
    protocol_id,
    external_set_id,
    registered_on,
    evidence_sha256,
    records,
    current_rows,
    existing_external_ids,
):
    """Validate all records, then return proposed changes.

    Never modify input rows. Never fabricate approval or submission
    history. Already accepted records require separate authoritative
    replay handling at the future transaction boundary.
    """

    _require(_uuid(protocol_id), "external.invalid_protocol")
    _require(_number(external_set_id), "external.invalid_set")
    _require(_date(registered_on), "external.invalid_date")
    _require(_sha256(evidence_sha256), "external.invalid_evidence_hash")

    _require(
        isinstance(records, (list, tuple))
        and 1 <= len(records) <= 100,
        "external.invalid_record_count",
    )

    _require(
        isinstance(current_rows, (list, tuple))
        and len(current_rows) == len(records),
        "external.scope_count_mismatch",
    )

    _require(
        isinstance(existing_external_ids, (list, tuple, set, frozenset))
        and all(_number(v) for v in existing_external_ids),
        "external.invalid_collision_evidence",
    )

    _require(
        all(isinstance(r, dict) for r in records)
        and all(isinstance(r, dict) for r in current_rows),
        "external.invalid_row",
    )

    for key in ("member_id", "enrollment_id", "obligation_id"):
        values = [r.get(key) for r in records]

        _require(
            all(_uuid(value) for value in values),
            "external.invalid_" + key,
        )

        _require(
            len(set(values)) == len(records),
            "external.duplicate_" + key,
        )

    external_ids = [r.get("external_id") for r in records]

    _require(
        all(_number(value) for value in external_ids),
        "external.invalid_registration_number",
    )

    _require(
        len(set(external_ids)) == len(records),
        "external.duplicate_registration_number",
    )

    _require(
        not (set(external_ids) & set(existing_external_ids)),
        "external.registration_number_collision",
    )

    by_id = {
        row.get("obligation_id"): row
        for row in current_rows
    }

    _require(
        len(by_id) == len(records)
        and set(by_id) == {r["obligation_id"] for r in records},
        "external.current_scope_mismatch",
    )

    changes = []

    for record in records:
        row = by_id[record["obligation_id"]]

        _require(
            row.get("protocol_id") == protocol_id
            and row.get("registry") == "mintrud"
            and all(
                row.get(key) == record[key]
                for key in (
                    "member_id",
                    "enrollment_id",
                    "obligation_id",
                )
            ),
            "external.identity_mismatch",
        )

        status = row.get("status")

        _require(
            status in ALLOWED_SOURCE_STATUSES
            and status == record.get("expected_status"),
            "external.status_mismatch",
        )

        _require(
            row.get("enrollment_status") == "completed"
            and row.get("knowledge_check_result") == "satisfactory",
            "external.training_not_confirmed",
        )

        _require(
            all(
                key in row and row[key] is None
                for key in (
                    "external_id",
                    "submitted_at",
                    "accepted_at",
                    "approval_invalidated_at",
                )
            ),
            "external.protected_history",
        )

        _require(
            row.get("submission_attempt_count") == 0
            and row.get("batch_item_count") == 0,
            "external.existing_submission_history",
        )

        approval = row.get("approval_event_id")
        fingerprint = row.get("approval_fingerprint")

        _require(
            "expected_approval_event_id" in record
            and "expected_approval_fingerprint" in record
            and approval == record["expected_approval_event_id"]
            and fingerprint == record["expected_approval_fingerprint"],
            "external.approval_baseline_changed",
        )

        if status == "approved":
            _require(
                _uuid(approval)
                and _sha256(fingerprint)
                and bool(row.get("approved_at")),
                "external.approval_metadata_missing",
            )
        else:
            _require(
                approval is None
                and fingerprint is None
                and row.get("approved_at") is None,
                "external.unexpected_approval_history",
            )

        changes.append({
            "member_id": record["member_id"],
            "enrollment_id": record["enrollment_id"],
            "obligation_id": record["obligation_id"],
            "previous_status": status,
            "target_status": "accepted",
            "external_id": record["external_id"],
            "external_set_id": external_set_id,
            "registered_on": registered_on,
            "evidence_sha256": evidence_sha256,
            "preserve_approval": status == "approved",
            "create_approval": False,
            "create_submission_attempt": False,
            "create_submission_batch": False,
        })

    return {
        "mode": "review_only",
        "protocol_id": protocol_id,
        "registration_source": "external_manual",
        "external_set_id": external_set_id,
        "record_count": len(changes),
        "write_authorized": False,
        "changes": changes,
    }
