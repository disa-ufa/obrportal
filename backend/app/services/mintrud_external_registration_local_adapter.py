"""Synthetic PostgreSQL trial for external Mintrud registration.

Only the guarded local boundary may be used.
No real evidence, production participants, HTTP route or COMMIT path.
Synthetic registration numbers are not valid operational evidence.
"""

import asyncio
from collections import Counter
from datetime import date, datetime, timezone
from hashlib import sha256
from re import fullmatch
from uuid import UUID

from app.services.mintrud_external_registration_local_boundary import (
    open_local_trial_boundary,
)
from app.services.mintrud_external_registration_transaction import (
    build_staging_bundle,
    stage_locked_obligations,
)
from app.services.mintrud_external_registration_evidence import (
    REQUIRED_ARTIFACTS,
    build_evidence_manifest,
)


class ExternalRegistrationAdapterError(ValueError):
    pass


ALLOWED_DATABASE_CHANGES = frozenset({
    "status",
    "external_id",
    "accepted_at",
    "updated_at",
})


def _require(condition, code):
    if not condition:
        raise ExternalRegistrationAdapterError(code)


def validate_synthetic_numbers(*, external_set_id, records):
    """Keep synthetic trials separate from real registration numbers."""

    _require(
        isinstance(external_set_id, str)
        and fullmatch(r"9[0-9]{19}", external_set_id) is not None,
        "adapter.synthetic_set_required",
    )

    _require(
        isinstance(records, (list, tuple))
        and 1 <= len(records) <= 100
        and all(isinstance(row, dict) for row in records),
        "adapter.invalid_record_count",
    )

    numbers = [row.get("external_id") for row in records]

    _require(
        all(
            isinstance(value, str)
            and fullmatch(r"9[0-9]{19}", value) is not None
            for value in numbers
        ),
        "adapter.synthetic_numbers_required",
    )

    _require(
        len(set(numbers)) == len(numbers),
        "adapter.duplicate_registration_number",
    )

    return tuple(sorted(numbers))


def synthetic_manifest(operation_id):
    """Only deterministic synthetic fixture hashes, never real evidence."""

    try:
        parsed = UUID(operation_id)
        valid = (
            isinstance(operation_id, str)
            and str(parsed) == operation_id
            and parsed.version == 4
        )
    except (ValueError, TypeError, AttributeError):
        valid = False

    _require(valid, "adapter.invalid_operation_id")

    return build_evidence_manifest({
        key: sha256(
            (
                "SYNTHETIC-ROLLBACK-ONLY:"
                + operation_id + ":" + key
            ).encode("utf-8")
        ).hexdigest()
        for key in REQUIRED_ARTIFACTS
    })


def validate_frozen_participants(
    *,
    participants,
    members,
    protocol_date,
):
    """Compare frozen protocol membership with current locked membership."""

    _require(
        isinstance(participants, list)
        and len(participants) == len(members)
        and all(isinstance(row, dict) for row in participants),
        "adapter.frozen_membership_count_mismatch",
    )

    keys = (
        "enrollment_id",
        "obligation_id",
        "knowledge_check_result",
    )

    def frozen_key(row):
        return tuple(str(row.get(key)) for key in keys) + (
            str(row.get("knowledge_check_date")),
        )

    expected = Counter(frozen_key(row) for row in members)
    actual = Counter(frozen_key(row) for row in participants)

    _require(
        actual == expected,
        "adapter.frozen_membership_mismatch",
    )

    _require(
        all(
            row.get("knowledge_check_result") == "satisfactory"
            and str(row.get("knowledge_check_date"))
                == str(protocol_date)
            for row in participants
        ),
        "adapter.frozen_training_mismatch",
    )


def verify_database_delta(*, before, after, changes, recorded_at):
    """Verify all obligation columns, not just the new status."""

    _require(
        set(before) == set(after)
        == {row["obligation_id"] for row in changes}
        and len(before) == len(changes),
        "adapter.postcheck_scope_mismatch",
    )

    for change in changes:

        oid = change["obligation_id"]

        old = before[oid]
        current = after[oid]

        _require(
            set(old) == set(current),
            "adapter.postcheck_column_mismatch",
        )

        changed = {
            key for key in old
            if old[key] != current[key]
        }

        _require(
            changed.issubset(ALLOWED_DATABASE_CHANGES),
            "adapter.unexpected_database_change",
        )

        try:
            accepted_at = datetime.fromisoformat(
                current["accepted_at"]
            )
        except (ValueError, TypeError, KeyError):
            accepted_at = None

        _require(
            current["status"] == "accepted"
            and current["external_id"] == change["external_id"]
            and accepted_at == recorded_at
            and current["submitted_at"] is None,
            "adapter.postcheck_registration_mismatch",
        )

    return True


def verify_audit_delta(*, expected, actual):
    """Require exactly one operation event and every participant event."""

    def index(rows):
        result = {}

        for row in rows:
            key = (row["action"], row["entity_id"])

            _require(
                key not in result,
                "adapter.duplicate_audit_event",
            )

            result[key] = row

        return result

    _require(
        index(expected) == index(actual),
        "adapter.audit_postcheck_mismatch",
    )

    return True


async def _query(session, sql, params=None):
    from sqlalchemy import text

    result = await session.execute(
        text(sql),
        params or {},
    )

    return [dict(row) for row in result.mappings().all()]


async def _obligation_snapshot(session, ids):

    rows = await _query(
        session,
        """
        SELECT
            id::text AS id,
            to_jsonb(o) AS row
        FROM registry_obligations o
        WHERE id::text = ANY(CAST(:ids AS text[]))
        """,
        {"ids": list(ids)},
    )

    return {
        row["id"]: row["row"]
        for row in rows
    }


async def _history_counts(session, ids):

    rows = await _query(
        session,
        """
        SELECT
            o.id::text AS obligation_id,

            (
                SELECT COUNT(*)
                FROM registry_submission_attempts a
                WHERE a.obligation_id = o.id
            ) AS submission_attempt_count,

            (
                SELECT COUNT(*)
                FROM registry_submission_batch_items i
                WHERE i.obligation_id = o.id
            ) AS batch_item_count

        FROM registry_obligations o

        WHERE o.id::text = ANY(CAST(:ids AS text[]))
        """,
        {"ids": list(ids)},
    )

    return {
        row["obligation_id"]: row
        for row in rows
    }


async def _check_collisions(
    session,
    *,
    numbers,
    external_set_id,
    operation_id,
):
    """Authoritative check under the existing exclusive C fence."""

    collisions = await _query(
        session,
        """
        SELECT external_id
        FROM registry_obligations
        WHERE registry = 'mintrud'
          AND BTRIM(external_id)
              = ANY(CAST(:numbers AS text[]))

        UNION ALL

        SELECT i.external_id
        FROM registry_submission_batch_items i
        JOIN registry_submission_batches b
            ON b.id = i.batch_id
        WHERE b.registry = 'mintrud'
          AND BTRIM(i.external_id)
              = ANY(CAST(:numbers AS text[]))
        """,
        {"numbers": list(numbers)},
    )

    sets = await _query(
        session,
        """
        SELECT id
        FROM registry_submission_batches
        WHERE registry = 'mintrud'
          AND BTRIM(external_reference) = :set_id
        """,
        {"set_id": external_set_id},
    )

    audits = await _query(
        session,
        """
        SELECT id
        FROM audit_events
        WHERE action IN (
            'admin.mintrud_external_registration_operation',
            'admin.mintrud_external_registration_recorded'
        )
        AND (
            payload->>'operation_id' = :operation_id
            OR payload->>'external_set_id' = :set_id
            OR payload->>'external_id'
                = ANY(CAST(:numbers AS text[]))
        )
        """,
        {
            "operation_id": operation_id,
            "set_id": external_set_id,
            "numbers": list(numbers),
        },
    )

    _require(
        not collisions and not sets and not audits,
        "adapter.existing_registration_evidence",
    )


async def _load_audit(session, operation_id):

    return await _query(
        session,
        """
        SELECT
            actor_user_id,
            action,
            entity_type,
            entity_id,
            payload
        FROM audit_events
        WHERE action IN (
            'admin.mintrud_external_registration_operation',
            'admin.mintrud_external_registration_recorded'
        )
        AND payload->>'operation_id' = :operation_id
        """,
        {"operation_id": operation_id},
    )



def _receipt_request(
    *,
    actor_id,
    protocol_id,
    expected_snapshot_sha256,
    external_set_id,
    registered_on,
    operation_id,
    evidence_sha256,
    changes,
    before,
):
    return {
        "operation_id": operation_id,
        "actor_user_id": actor_id,
        "protocol_id": protocol_id,
        "expected_snapshot_sha256":
            expected_snapshot_sha256,
        "external_set_id": external_set_id,
        "registered_on": registered_on,
        "evidence_sha256": evidence_sha256,
        "records": [
            {
                "member_id": change["member_id"],
                "enrollment_id": change["enrollment_id"],
                "obligation_id": change["obligation_id"],
                "external_id": change["external_id"],
                "expected_status": change["previous_status"],
                "expected_approval_event_id":
                    before[change["obligation_id"]][
                        "approval_event_id"
                    ],
                "expected_approval_fingerprint":
                    before[change["obligation_id"]][
                        "approval_fingerprint"
                    ],
            }
            for change in changes
        ],
    }


def _verify_receipt_row(row, expected):
    _require(
        row is not None,
        "adapter.receipt_readback_missing",
    )

    for field, value in expected.items():
        _require(
            getattr(row, field) == value,
            "adapter.receipt_readback_mismatch:" + field,
        )


async def _stage_and_verify_receipts(
    *,
    session,
    fence,
    request,
    manifest,
    recorded_at,
    before,
    after,
    expected_audit,
):
    # Imports remain local to avoid a circular import.
    from sqlalchemy import select, text

    from app.models.mintrud_external_registration import (
        MintrudExternalRegistrationOperation,
        MintrudExternalRegistrationRecord,
    )

    from app.services.mintrud_external_registration_receipt import (
        build_receipt_payloads,
    )

    _require(
        session.in_transaction(),
        "adapter.receipt_transaction_required",
    )

    fence.require_session(session, "exclusive")

    audit_rows = await _query(
        session,
        """
        SELECT
            id::text AS id,
            actor_user_id,
            action,
            entity_type,
            entity_id,
            payload
        FROM audit_events
        WHERE action IN (
            'admin.mintrud_external_registration_operation',
            'admin.mintrud_external_registration_recorded'
        )
        AND payload->>'operation_id' = :operation_id
        """,
        {"operation_id": request["operation_id"]},
    )

    verify_audit_delta(
        expected=expected_audit,
        actual=[
            {
                key: value
                for key, value in row.items()
                if key != "id"
            }
            for row in audit_rows
        ],
    )

    payload = build_receipt_payloads(
        request=request,
        manifest=manifest,
        recorded_at=recorded_at,
        before=before,
        after=after,
        audit_rows=audit_rows,
    )

    _require(
        payload["mode"] == "rollback_only"
        and payload["write_authorized"] is False
        and payload["commit_authorized"] is False
        and payload["commit_confirmed"] is False,
        "adapter.receipt_authority_forbidden",
    )

    operation = payload["operation"]
    records = payload["records"]

    _require(
        len(records) == operation["record_count"]
        == len(request["records"]),
        "adapter.receipt_count_mismatch",
    )

    _require(
        set(operation) == set(
            MintrudExternalRegistrationOperation
            .__table__.columns.keys()
        )
        and all(
            set(row) == set(
                MintrudExternalRegistrationRecord
                .__table__.columns.keys()
            )
            for row in records
        ),
        "adapter.receipt_orm_contract_mismatch",
    )

    session.add(
        MintrudExternalRegistrationOperation(**operation)
    )

    await session.flush()

    session.add_all(
        MintrudExternalRegistrationRecord(**row)
        for row in records
    )

    await session.flush()

    # ROLLBACK alone does not execute deferred constraints.
    # Force them to run while the protected transaction is open.
    await session.execute(
        text("SET CONSTRAINTS ALL IMMEDIATE")
    )

    stored_operation = await session.scalar(
        select(MintrudExternalRegistrationOperation)
        .where(
            MintrudExternalRegistrationOperation.operation_id
            == operation["operation_id"]
        )
        .execution_options(populate_existing=True)
    )

    _verify_receipt_row(stored_operation, operation)

    stored_result = await session.scalars(
        select(MintrudExternalRegistrationRecord)
        .where(
            MintrudExternalRegistrationRecord.operation_id
            == operation["operation_id"]
        )
        .execution_options(populate_existing=True)
    )

    stored_records = stored_result.all()

    stored_by_id = {
        row.obligation_id: row
        for row in stored_records
    }

    _require(
        len(stored_records) == len(stored_by_id)
        == len(records)
        and set(stored_by_id) == {
            row["obligation_id"]
            for row in records
        },
        "adapter.receipt_readback_scope_mismatch",
    )

    for expected in records:
        _verify_receipt_row(
            stored_by_id[expected["obligation_id"]],
            expected,
        )

    fence.require_session(session, "exclusive")

    return {
        "operation_receipts_verified": 1,
        "record_receipts_verified": len(records),
        "receipt_audit_links_verified": len(audit_rows),
        "deferred_constraints_checked": True,
        "receipt_readback_verified": True,
    }


async def run_local_synthetic_trial(
    *,
    actor_id,
    protocol_id,
    expected_snapshot_sha256,
    external_set_id,
    registered_on,
    operation_id,
    records,
):
    """Execute a real local flush followed by mandatory rollback.

    This is a test harness, not an authorized production operation.
    """

    from sqlalchemy import select
    from app.models.audit_event import AuditEvent
    from app.models.mintrud_knowledge_protocol import (
        MintrudKnowledgeProtocol,
    )
    from app.services.mintrud_protocol_signing import (
        require_signed_protocol,
    )
    from app.services.compliance_registry_approval import (
        fingerprint_registry_approval_snapshot,
    )

    numbers = validate_synthetic_numbers(
        external_set_id=external_set_id,
        records=records,
    )

    manifest = synthetic_manifest(operation_id)
    ids = [row["obligation_id"] for row in records]

    async with asyncio.timeout(120):

        async with open_local_trial_boundary(
            actor_id=actor_id,
            protocol_id=protocol_id,
            obligation_ids=ids,
            expected_snapshot_sha256=expected_snapshot_sha256,
        ) as boundary:

            session = boundary["session"]
            fence = boundary["fence"]
            members = boundary["members"]
            obligations = boundary["obligations"]

            fence.require_session(session, "exclusive")

            protocol = await session.scalar(
                select(MintrudKnowledgeProtocol)
                .where(
                    MintrudKnowledgeProtocol.id == protocol_id
                )
                .with_for_update()
                .execution_options(populate_existing=True)
            )

            _require(
                protocol is not None
                and require_signed_protocol(protocol)
                    == expected_snapshot_sha256,
                "adapter.signed_protocol_mismatch",
            )

            validate_frozen_participants(
                participants=protocol.recorded_snapshot[
                    "participants"
                ],
                members=members,
                protocol_date=protocol.protocol_date,
            )

            _require(
                protocol.signed_on
                    <= date.fromisoformat(registered_on)
                    <= datetime.now(timezone.utc).date(),
                "adapter.registration_date_mismatch",
            )

            await _check_collisions(
                session,
                numbers=numbers,
                external_set_id=external_set_id,
                operation_id=operation_id,
            )

            contexts = await _query(
                session,
                """
                SELECT
                    obligation_id::text AS obligation_id,
                    knowledge_check_date,
                    knowledge_check_result,
                    protocol_number,
                    reporting_scenario
                FROM mintrud_registry_contexts
                WHERE obligation_id::text
                    = ANY(CAST(:ids AS text[]))
                """,
                {"ids": ids},
            )

            _require(
                len(contexts) == len(ids)
                and {
                    row["obligation_id"]
                    for row in contexts
                } == set(ids),
                "adapter.context_scope_mismatch",
            )

            _require(
                all(
                    row["knowledge_check_date"]
                        == protocol.protocol_date
                    and row["knowledge_check_result"]
                        == "satisfactory"
                    and row["protocol_number"]
                        == protocol.protocol_number
                    and row["reporting_scenario"]
                        == "employer_self_training"
                    for row in contexts
                ),
                "adapter.context_mismatch",
            )

            history = await _history_counts(session, ids)

            _require(
                set(history) == set(ids),
                "adapter.history_scope_mismatch",
            )

            member_by_id = {
                row["obligation_id"]: row
                for row in members
            }

            current_rows = []

            for row in obligations:

                oid = str(row.id)
                member = member_by_id[oid]

                if row.status == "approved":
                    _require(
                        isinstance(
                            row.approval_snapshot_json, dict
                        )
                        and fingerprint_registry_approval_snapshot(
                            row.approval_snapshot_json
                        ) == row.approval_fingerprint,
                        "adapter.approval_fingerprint_mismatch",
                    )

                current_rows.append({
                    "member_id": member["member_id"],
                    "enrollment_id": member["enrollment_id"],
                    "obligation_id": oid,
                    "protocol_id": protocol_id,
                    "registry": row.registry,
                    "status": row.status,
                    "enrollment_status":
                        member["enrollment_status"],
                    "knowledge_check_result":
                        member["knowledge_check_result"],
                    "external_id": row.external_id,
                    "submitted_at": row.submitted_at,
                    "accepted_at": row.accepted_at,
                    "approved_at": row.approved_at,
                    "approval_event_id": row.approval_event_id,
                    "approval_fingerprint":
                        row.approval_fingerprint,
                    "approval_invalidated_at":
                        row.approval_invalidated_at,
                    **history[oid],
                })

            recorded_at = datetime.now(timezone.utc)

            before = await _obligation_snapshot(
                session, ids
            )

            bundle = build_staging_bundle(
                protocol_id=protocol_id,
                external_set_id=external_set_id,
                registered_on=registered_on,
                manifest=manifest,
                actor_user_id=actor_id,
                operation_id=operation_id,
                recorded_at=recorded_at,
                records=records,
                current_rows=current_rows,
                existing_external_ids=[],
            )

            result = stage_locked_obligations(
                bundle=bundle,
                obligations=obligations,
            )

            expected_audit = [
                bundle["audit"]["operation_event"],
                *bundle["audit"]["record_events"],
            ]

            session.add_all(
                AuditEvent(**event)
                for event in expected_audit
            )

            fence.require_session(session, "exclusive")

            await session.flush()

            after = await _obligation_snapshot(
                session, ids
            )

            verify_database_delta(
                before=before,
                after=after,
                changes=bundle["plan"]["changes"],
                recorded_at=recorded_at,
            )

            verify_audit_delta(
                expected=expected_audit,
                actual=await _load_audit(
                    session,
                    operation_id,
                ),
            )

            _require(
                await _history_counts(session, ids) == history,
                "adapter.submission_history_changed",
            )

            fence.require_session(session, "exclusive")

            receipt_request = _receipt_request(
                actor_id=actor_id,
                protocol_id=protocol_id,
                expected_snapshot_sha256=expected_snapshot_sha256,
                external_set_id=external_set_id,
                registered_on=registered_on,
                operation_id=operation_id,
                evidence_sha256=(
                    bundle["plan"]["changes"][0]["evidence_sha256"]
                ),
                changes=bundle["plan"]["changes"],
                before=before,
            )

            receipt_result = await _stage_and_verify_receipts(
                session=session,
                fence=fence,
                request=receipt_request,
                manifest=manifest,
                recorded_at=recorded_at,
                before=before,
                after=after,
                expected_audit=expected_audit,
            )

            _require(
                await _obligation_snapshot(session, ids) == after,
                "adapter.receipt_changed_obligations",
            )

            _require(
                await _history_counts(session, ids) == history,
                "adapter.receipt_changed_submission_history",
            )

            verify_audit_delta(
                expected=expected_audit,
                actual=await _load_audit(
                    session,
                    operation_id,
                ),
            )

            fence.require_session(session, "exclusive")

        # Boundary rolls back before returning here.
        _require(
            not session.in_transaction(),
            "adapter.rollback_not_confirmed",
        )

    return {
        **result,
        **receipt_result,
        "database_flush_verified": True,
        "audit_flush_verified": True,
        "rollback_completed": True,
        "synthetic_only": True,
        "real_evidence_used": False,
        "committed": False,
        "production_authorized": False,
    }
