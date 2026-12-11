"""Internal database reconciliation for contest publications.

No HTTP interface, file deletion, writes, commits or automatic retry.
A matching row is not itself proof of a committed transaction.
The authoritative caller must use a fresh transaction after the
previous writer has finished, and independently verify storage.
"""

from copy import deepcopy

from sqlalchemy import text

from app.services import competition_package_finalization_preview as f
from app.services.competition_workspace import fingerprint


class ReconciliationError(ValueError):
    pass


def build_intent(*, receipt, key, expected_version):

    if type(expected_version) is not int or expected_version < 1:
        raise ReconciliationError(
            "reconciliation.invalid_expected_version"
        )

    evidence = f.validate_publication(
        receipt,
        competition_id=receipt.competition_id,
        application_id=receipt.application_id,
        actor_id=receipt.actor_id,
        key=key,
    )

    published = receipt.published
    binding = receipt.preview

    # Must match the qualified finalizer's exact
    # idempotency fingerprint contract.

    payload = {
        "application_id": receipt.application_id,
        "operation_id": receipt.operation_id,
        "slot": receipt.slot,
        "filename": receipt.filename,
        "expected_version": expected_version,
        "policy_sha256": receipt.policy_sha256,
        "content_type": receipt.detected_content_type,
        "size_bytes": published.size_bytes,
        "sha256": published.sha256,
        **f.publication_binding_payload(binding),
    }

    return {
        "schema": "obrportal-publication-intent-v1",
        "competition_id": receipt.competition_id,
        "application_id": receipt.application_id,
        "actor_id": receipt.actor_id,
        "operation_id": receipt.operation_id,
        "material_id": binding.material_id,
        "version_id": binding.version_id,
        "slot": receipt.slot,
        "slot_key": f.db_slot(receipt.slot),
        "material_type": f.policy.MATERIAL_TYPE,
        "key": key,
        "kind": f.EVENT_KIND,
        "expected_application_version": expected_version + 1,
        "request_sha256": fingerprint({
            "kind": f.EVENT_KIND,
            "payload": payload,
        }),
        "storage_key": published.storage_key,
        "size_bytes": published.size_bytes,
        "sha256": published.sha256,
        "filename": receipt.filename,
        "declared_content_type": receipt.declared_content_type,
        "detected_content_type": receipt.detected_content_type,
        "validation_result": deepcopy(evidence),
    }


def conflict(code):

    return {
        "state": "conflict",
        "code": code,
    }


async def inspect_record(session, *, intent):

    if intent.get("schema") != "obrportal-publication-intent-v1":
        raise ReconciliationError(
            "reconciliation.invalid_intent_schema"
        )

    # Use the same transaction fence as the application.
    # No transaction isolation override.

    await session.execute(
        text("""
            SELECT pg_advisory_xact_lock(
                hashtext(
                    'obrportal.competition.full-local-v1'
                )
            )
        """)
    )

    versions = (
        await session.execute(
            text("""
                SELECT
                    v.id,
                    v.operation_id,
                    v.material_id,
                    v.application_id,
                    v.competition_id,
                    v.uploaded_by_user_id,
                    v.version_number,
                    v.technical_status,
                    v.storage_backend,
                    v.storage_key,
                    v.size_bytes,
                    v.sha256,
                    v.original_filename,
                    v.declared_content_type,
                    v.detected_content_type,
                    v.validation_result,
                    v.ready_at,
                    m.slot_key,
                    m.material_type,
                    m.application_id AS material_application_id,
                    m.competition_id AS material_competition_id,
                    m.current_version_id
                FROM competition_material_versions v
                JOIN competition_materials m
                    ON m.id = v.material_id
                WHERE v.operation_id = :operation
                   OR v.id = :version
                   OR v.storage_key = :storage
            """),
            {
                "operation": intent["operation_id"],
                "version": intent["version_id"],
                "storage": intent["storage_key"],
            },
        )
    ).mappings().all()

    events = (
        await session.execute(
            text("""
                SELECT
                    kind,
                    subject_id,
                    request_sha256,
                    response
                FROM competition_workflow_events
                WHERE competition_id = :competition
                  AND actor_user_id = :actor
                  AND idempotency_key = :key
            """),
            {
                "competition": intent["competition_id"],
                "actor": intent["actor_id"],
                "key": intent["key"],
            },
        )
    ).mappings().all()

    if not versions and not events:

        return {
            "state": "absent",
        }

    if len(versions) != 1 or len(events) != 1:

        return conflict(
            "reconciliation.incomplete_or_ambiguous_record"
        )

    version = versions[0]
    event = events[0]

    fields = {
        "id": "version_id",
        "operation_id": "operation_id",
        "material_id": "material_id",
        "application_id": "application_id",
        "competition_id": "competition_id",
        "uploaded_by_user_id": "actor_id",
        "storage_key": "storage_key",
        "size_bytes": "size_bytes",
        "sha256": "sha256",
        "original_filename": "filename",
        "declared_content_type": "declared_content_type",
        "detected_content_type": "detected_content_type",
        "validation_result": "validation_result",
        "slot_key": "slot_key",
        "material_type": "material_type",
        "material_application_id": "application_id",
        "material_competition_id": "competition_id",
    }

    for database_field, intent_field in fields.items():

        if version[database_field] != intent[intent_field]:

            return conflict(
                "reconciliation.version_evidence_mismatch"
            )

    if (
        version["technical_status"] != "ready"
        or version["storage_backend"] != "private-local"
        or version["ready_at"] is None
    ):

        return conflict(
            "reconciliation.version_not_ready"
        )

    if (
        event["kind"] != intent["kind"]
        or event["subject_id"] != intent["version_id"]
        or event["request_sha256"] != intent["request_sha256"]
    ):

        return conflict(
            "reconciliation.workflow_event_mismatch"
        )

    response = event["response"]

    if not isinstance(response, dict):

        return conflict(
            "reconciliation.invalid_workflow_response"
        )

    expected_response = {
        "slot": intent["slot"],
        "material_id": intent["material_id"],
        "version_id": intent["version_id"],
        "version": version["version_number"],
        "application_version":
            intent["expected_application_version"],
    }

    for field, expected in expected_response.items():

        if response.get(field) != expected:

            return conflict(
                "reconciliation.workflow_response_mismatch"
            )

    if type(response.get("replaced")) is not bool:

        return conflict(
            "reconciliation.invalid_replacement_flag"
        )

    audit_count = (
        await session.execute(
            text("""
                SELECT count(*)
                FROM competition_application_events
                WHERE application_id = :application
                  AND actor_user_id = :actor
                  AND material_version_id = :version
                  AND event_type = 'material_ready'
            """),
            {
                "application": intent["application_id"],
                "actor": intent["actor_id"],
                "version": intent["version_id"],
            },
        )
    ).scalar_one()

    if audit_count != 1:

        return conflict(
            "reconciliation.ready_audit_missing_or_ambiguous"
        )

    return {
        "state": "matching_record",
        "version_id": intent["version_id"],
        "operation_id": intent["operation_id"],
        "current": (
            version["current_version_id"]
            == intent["version_id"]
        ),
        "response": deepcopy(response),
    }
