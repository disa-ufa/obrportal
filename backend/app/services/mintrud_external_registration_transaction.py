"""Rollback-only transaction core for external Mintrud registration.

Not an API or production writer.

The future database adapter must establish authorization, local database
identity, evidence authenticity, canonical source validation, C/S/D/O
locks, authoritative collision checks and complete protocol membership.

There is deliberately no COMMIT path.
"""

from copy import deepcopy
from datetime import datetime, timezone

from app.services.mintrud_external_registration_policy import (
    plan_external_registration,
)
from app.services.mintrud_external_registration_evidence import (
    build_external_registration_audit,
    fingerprint_evidence_manifest,
)


class ExternalRegistrationTransactionError(ValueError):
    pass


APPROVAL_FIELDS = (
    "approved_by_user_id",
    "approved_at",
    "approval_snapshot_json",
    "approval_fingerprint",
    "approval_event_id",
    "approval_invalidated_at",
    "approval_invalidation_reason",
)


def _require(condition, code):
    if not condition:
        raise ExternalRegistrationTransactionError(code)


def _approval_snapshot(obligation):
    return {
        key: deepcopy(getattr(obligation, key))
        for key in APPROVAL_FIELDS
    }


def build_staging_bundle(
    *,
    protocol_id,
    external_set_id,
    registered_on,
    manifest,
    actor_user_id,
    operation_id,
    recorded_at,
    records,
    current_rows,
    existing_external_ids,
):
    """Construct one coherent plan and its associated audit events."""

    plan = plan_external_registration(
        protocol_id=protocol_id,
        external_set_id=external_set_id,
        registered_on=registered_on,
        evidence_sha256=fingerprint_evidence_manifest(manifest),
        records=records,
        current_rows=current_rows,
        existing_external_ids=existing_external_ids,
    )

    audit = build_external_registration_audit(
        plan=plan,
        manifest=manifest,
        actor_user_id=actor_user_id,
        operation_id=operation_id,
        recorded_at=recorded_at,
    )

    return {
        "plan": plan,
        "audit": audit,
        "recorded_at": recorded_at,
        "mode": "rollback_only",
        "write_authorized": False,
    }


def stage_locked_obligations(
    *,
    bundle,
    obligations,
):
    """Stage ORM-compatible objects in memory.

    Caller must own the coordinated transaction and locked rows.
    Never call against an untrusted or production session.
    No SQL, flush or commit occurs in this function.
    """

    _require(
        isinstance(bundle, dict)
        and bundle.get("mode") == "rollback_only"
        and bundle.get("write_authorized") is False,
        "transaction.invalid_bundle",
    )

    plan = bundle["plan"]
    audit = bundle["audit"]
    timestamp = bundle["recorded_at"]

    _require(
        plan.get("mode") == "review_only"
        and plan.get("write_authorized") is False
        and audit.get("write_authorized") is False,
        "transaction.write_authority_forbidden",
    )

    _require(
        isinstance(timestamp, datetime)
        and timestamp.tzinfo is not None
        and timestamp.utcoffset() is not None,
        "transaction.invalid_timestamp",
    )

    timestamp = timestamp.astimezone(timezone.utc)

    changes = plan["changes"]
    events = audit["record_events"]
    operation = audit["operation_event"]

    _require(
        isinstance(changes, list)
        and 1 <= len(changes) <= 100
        and len(changes) == plan["record_count"]
        and len(events) == len(changes)
        and audit["event_count"] == len(changes) + 1,
        "transaction.audit_count_mismatch",
    )

    by_id = {str(row.id): row for row in obligations}

    _require(
        len(by_id) == len(obligations) == len(changes)
        and set(by_id) == {
            row["obligation_id"] for row in changes
        },
        "transaction.locked_scope_mismatch",
    )

    event_by_id = {
        event["entity_id"]: event for event in events
    }

    _require(
        len(event_by_id) == len(changes)
        and set(event_by_id) == set(by_id),
        "transaction.audit_scope_mismatch",
    )

    external_ids = [row["external_id"] for row in changes]

    _require(
        len(set(external_ids)) == len(changes),
        "transaction.duplicate_external_id",
    )

    _require(
        operation["entity_id"] == plan["protocol_id"]
        and operation["payload"]["record_count"] == len(changes)
        and operation["payload"]["external_set_id"]
            == plan["external_set_id"],
        "transaction.operation_scope_mismatch",
    )

    preserved = {}

    # Validate every object BEFORE the first mutation.
    for change in changes:
        oid = change["obligation_id"]
        row = by_id[oid]
        event = event_by_id[oid]
        payload = event["payload"]

        _require(
            change["target_status"] == "accepted"
            and change["previous_status"] in {
                "pending_data", "ready", "approved"
            }
            and row.status == change["previous_status"]
            and row.registry == "mintrud"
            and str(row.enrollment_id) == change["enrollment_id"],
            "transaction.locked_row_changed",
        )

        _require(
            row.external_id is None
            and row.submitted_at is None
            and row.accepted_at is None
            and row.approval_invalidated_at is None,
            "transaction.protected_history",
        )

        _require(
            event["action"]
                == "admin.mintrud_external_registration_recorded"
            and event["entity_type"] == "registry_obligation"
            and event["actor_user_id"] == operation["actor_user_id"]
            and payload["operation_id"]
                == operation["payload"]["operation_id"]
            and payload["protocol_id"] == plan["protocol_id"]
            and payload["obligation_id"] == oid
            and payload["enrollment_id"] == change["enrollment_id"]
            and payload["member_id"] == change["member_id"]
            and payload["external_id"] == change["external_id"]
            and payload["external_set_id"] == change["external_set_id"]
            and payload["registered_on"] == change["registered_on"]
            and payload["evidence_sha256"] == change["evidence_sha256"]
            and payload["previous_status"] == row.status
            and payload["target_status"] == "accepted"
            and payload["recorded_at"] == timestamp.isoformat(),
            "transaction.audit_payload_mismatch",
        )

        _require(
            all(
                change.get(key) is False
                for key in (
                    "create_approval",
                    "create_submission_attempt",
                    "create_submission_batch",
                )
            ),
            "transaction.fabricated_history",
        )

        snapshot = _approval_snapshot(row)

        if row.status == "approved":
            _require(
                bool(row.approved_by_user_id)
                and bool(row.approved_at)
                and bool(row.approval_event_id)
                and bool(row.approval_fingerprint)
                and isinstance(row.approval_snapshot_json, dict)
                and bool(row.approval_snapshot_json)
                and change["preserve_approval"] is True
                and payload["approval_preserved"] is True,
                "transaction.approval_metadata_missing",
            )
        else:
            _require(
                all(value is None for value in snapshot.values())
                and change["preserve_approval"] is False
                and payload["approval_preserved"] is False,
                "transaction.unexpected_approval_history",
            )

        preserved[oid] = snapshot

    # Only these three fields are staged.
    # Historical approval and readiness evidence is not rewritten.
    for change in changes:
        row = by_id[change["obligation_id"]]
        row.status = "accepted"
        row.external_id = change["external_id"]
        row.accepted_at = timestamp

    for change in changes:
        oid = change["obligation_id"]
        row = by_id[oid]

        _require(
            row.status == "accepted"
            and row.external_id == change["external_id"]
            and row.accepted_at == timestamp
            and row.submitted_at is None
            and _approval_snapshot(row) == preserved[oid],
            "transaction.poststage_integrity_failed",
        )

    return {
        "staged_records": len(changes),
        "preserved_approvals": sum(
            row["preserve_approval"] for row in changes
        ),
        "audit_events": audit["event_count"],
        "commit_authorized": False,
    }


async def execute_rollback_only(
    *,
    adapter,
    request,
):
    """Run an adapter-owned local trial; always roll back.

    Adapter is an internal dependency, NOT a caller/API supplied object.
    Actual local target guards and database locks are adapter requirements.
    This coordinator never calls commit or retries a failed operation.
    """

    _require(
        adapter.in_transaction() is False,
        "transaction.fresh_session_required",
    )

    try:
        await adapter.begin_verified_local_trial()

        _require(
            adapter.in_transaction() is True,
            "transaction.not_started",
        )

        evidence = await adapter.load_locked_evidence(request)

        bundle = build_staging_bundle(**evidence["bundle_inputs"])

        result = stage_locked_obligations(
            bundle=bundle,
            obligations=evidence["obligations"],
        )

        audit = bundle["audit"]

        await adapter.stage_audit_events([
            audit["operation_event"],
            *audit["record_events"],
        ])

        await adapter.flush()

        verified = await adapter.verify_staged_state(
            bundle=bundle
        )

        _require(
            verified is True,
            "transaction.database_postcheck_failed",
        )

    finally:
        if adapter.in_transaction():
            await adapter.rollback()

    _require(
        adapter.in_transaction() is False,
        "transaction.rollback_not_confirmed",
    )

    return {
        **result,
        "rollback_completed": True,
        "committed": False,
        "production_authorized": False,
    }
