"""Source-only contest package finalization candidate.

Requires an authenticated, freshly locked Workspace transaction.
The caller owns commit/rollback and must not hold that transaction
during network upload, scanning, conversion or file hashing.

Never construct VerifiedPublication from HTTP request fields.
The actual trusted validator and publication coordinator are
separate components and are not implemented by this module.
"""

from dataclasses import dataclass
import re
from uuid import uuid4, uuid5, NAMESPACE_URL

from fastapi import HTTPException
from sqlalchemy import select, func

from app.models.competition_material import (
    CompetitionMaterial,
    CompetitionMaterialVersion,
)

from app.models.competition_audit import (
    CompetitionApplicationEvent,
)

from app.services import competition_package_policy as policy

from app.services.competition_package_objects import (
    PublishedObject,
    canonical_uuid,
    storage_key,
    valid_hash,
)

from app.services.competition_material_rules import (
    assert_material_transition,
)


SLOT_PREFIX = "package_v1_"
EVENT_KIND = "package_material_upload_v1"

# Independent integration gate. Remains disabled until actual
# validation, storage isolation and HTTP/DB qualification pass.
FINALIZATION_ENABLED = False


class PackageFinalizationError(ValueError):
    def __init__(self, code, status=409):
        self.code = code
        self.status = status
        super().__init__(code)


@dataclass(frozen=True)
class VerifiedPublication:
    """Internal evidence contract, not proof by itself."""

    competition_id: str
    application_id: str
    actor_id: str
    operation_id: str
    slot: str
    filename: str
    declared_content_type: str
    detected_content_type: str
    policy_id: str
    policy_sha256: str
    validated_sha256: str
    scanned_sha256: str
    scanner_engine: str
    scan_clean: bool
    published: PublishedObject


def require_activation():
    if not (
        policy.UPLOAD_ENABLED is True
        and FINALIZATION_ENABLED is True
    ):
        raise PackageFinalizationError(
            "package.finalization_disabled", 503
        )


def db_slot(slot):
    policy.get_file_rule(slot)
    return SLOT_PREFIX + slot


def logical_slot(value):
    if not isinstance(value, str):
        raise PackageFinalizationError(
            "package.invalid_database_slot"
        )

    if not value.startswith(SLOT_PREFIX):
        raise PackageFinalizationError(
            "package.invalid_database_slot"
        )

    slot = value[len(SLOT_PREFIX):]

    policy.get_file_rule(slot)

    return slot


def operation_for(competition_id, application_id, actor_id, key):
    for value in (competition_id, application_id, actor_id):
        canonical_uuid(value)

    if (
        not isinstance(key, str)
        or re.fullmatch(r"[A-Za-z0-9._:-]{16,128}", key) is None
    ):
        raise PackageFinalizationError(
            "package.invalid_idempotency_key", 422
        )

    return str(uuid5(
        NAMESPACE_URL,
        ":".join((
            policy.POLICY_ID,
            competition_id,
            application_id,
            actor_id,
            key,
        )),
    ))


def validate_publication(
    receipt,
    *,
    competition_id,
    application_id,
    actor_id,
    key,
):
    if not isinstance(receipt, VerifiedPublication):
        raise PackageFinalizationError(
            "package.internal_evidence_required"
        )

    if (
        receipt.competition_id != competition_id
        or receipt.application_id != application_id
        or receipt.actor_id != actor_id
    ):
        raise PackageFinalizationError(
            "package.publication_scope_mismatch", 403
        )

    operation = operation_for(
        competition_id, application_id, actor_id, key
    )

    if receipt.operation_id != operation:
        raise PackageFinalizationError(
            "package.operation_mismatch"
        )

    if (
        receipt.policy_id != policy.POLICY_ID
        or receipt.policy_sha256 != policy.policy_sha256()
    ):
        raise PackageFinalizationError(
            "package.policy_evidence_mismatch"
        )

    published = receipt.published

    if not isinstance(published, PublishedObject):
        raise PackageFinalizationError(
            "package.publication_evidence_required"
        )

    if published.storage_key != storage_key(
        competition_id, application_id, operation
    ):
        raise PackageFinalizationError(
            "package.storage_scope_mismatch"
        )

    if not valid_hash(published.sha256):
        raise PackageFinalizationError(
            "package.invalid_content_hash"
        )

    policy.validate_upload_metadata(
        slot=receipt.slot,
        filename=receipt.filename,
        size_bytes=published.size_bytes,
        declared_content_type=receipt.declared_content_type,
    )

    policy.validate_detected_type(
        slot=receipt.slot,
        filename=receipt.filename,
        detected_content_type=receipt.detected_content_type,
    )

    if (
        receipt.validated_sha256 != published.sha256
        or receipt.scanned_sha256 != published.sha256
    ):
        raise PackageFinalizationError(
            "package.validation_hash_mismatch"
        )

    if (
        receipt.scan_clean is not True
        or not isinstance(receipt.scanner_engine, str)
        or re.fullmatch(
            r"[A-Za-z0-9._-]{1,64}",
            receipt.scanner_engine,
        ) is None
    ):
        raise PackageFinalizationError(
            "package.security_evidence_missing"
        )

    return {
        "decision": "passed",
        "policy": policy.POLICY_ID,
        "policy_sha256": receipt.policy_sha256,
        "validated_sha256": receipt.validated_sha256,
        "scanner_engine": receipt.scanner_engine,
        "scanned_sha256": receipt.scanned_sha256,
        "scan_clean": True,
    }


def check_expected_version(app, expected):
    if type(expected) is not int or expected < 1:
        raise PackageFinalizationError(
            "package.invalid_expected_version", 422
        )

    if (
        app.status != "draft"
        or app.version != expected
    ):
        raise PackageFinalizationError(
            "package.application_version_or_state_conflict"
        )


def check_material_identity(material, application, slot):
    if (
        material.application_id != application.id
        or material.competition_id != application.competition_id
        or material.material_type != policy.MATERIAL_TYPE
        or material.slot_key != db_slot(slot)
    ):
        raise PackageFinalizationError(
            "package.material_identity_conflict"
        )


def expert_slot_visible(slot, material_type):
    """Policy filter only. Does not grant download access."""

    if material_type != policy.MATERIAL_TYPE:
        return False

    try:
        key = logical_slot(slot)
        return policy.get_file_rule(key).expert_visible is True

    except ValueError:
        return False


async def owned_application(workspace):
    if workspace.c.slug != policy.COMPETITION_SLUG:
        raise PackageFinalizationError(
            "package.competition_mismatch"
        )

    # Existing Workspace method requires approved participant
    # membership, active verified account and correct role.
    app = await workspace.own_application()

    if app is None:
        raise PackageFinalizationError(
            "package.application_not_found", 404
        )

    if (
        app.user_id != workspace.actor_id
        or app.competition_id != workspace.c.id
    ):
        raise PackageFinalizationError(
            "package.application_scope_mismatch", 403
        )

    return app


async def preflight(
    workspace,
    *,
    slot,
    filename,
    size_bytes,
    declared_content_type,
    expected_version,
    key,
):
    """Short authorization transaction before receiving bytes."""

    require_activation()

    app = await owned_application(workspace)

    await workspace.registration()

    check_expected_version(app, expected_version)

    rule = policy.validate_upload_metadata(
        slot=slot,
        filename=filename,
        size_bytes=size_bytes,
        declared_content_type=declared_content_type,
    )

    operation = operation_for(
        workspace.c.id,
        app.id,
        workspace.actor_id,
        key,
    )

    return {
        "competition_id": workspace.c.id,
        "application_id": app.id,
        "actor_id": workspace.actor_id,
        "application_version": app.version,
        "operation_id": operation,
        "slot": rule.slot,
        "max_bytes": rule.max_bytes,
        "policy_id": policy.POLICY_ID,
        "policy_sha256": policy.policy_sha256(),
    }


async def finalize(
    workspace,
    *,
    receipt,
    expected_version,
    key,
):
    """Use a fresh locked transaction after trusted publication.

    This function does not perform storage IO or commit.
    All mutations must commit together through the caller.
    """

    require_activation()

    app = await owned_application(workspace)

    evidence = validate_publication(
        receipt,
        competition_id=workspace.c.id,
        application_id=app.id,
        actor_id=workspace.actor_id,
        key=key,
    )

    if type(expected_version) is not int or expected_version < 1:
        raise PackageFinalizationError(
            "package.invalid_expected_version", 422
        )

    published = receipt.published

    payload = {
        "application_id": app.id,
        "operation_id": receipt.operation_id,
        "slot": receipt.slot,
        "filename": receipt.filename,
        "expected_version": expected_version,
        "policy_sha256": receipt.policy_sha256,
        "content_type": receipt.detected_content_type,
        "size_bytes": published.size_bytes,
        "sha256": published.sha256,
    }

    old = await workspace.replay(
        key, EVENT_KIND, payload
    )

    if old is not None:
        return old

    await workspace.registration()

    check_expected_version(app, expected_version)

    session = workspace.s

    material = (
        await session.execute(
            select(CompetitionMaterial)
            .where(
                CompetitionMaterial.application_id == app.id,
                CompetitionMaterial.slot_key == db_slot(
                    receipt.slot
                ),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    if material is None:

        material = CompetitionMaterial(
            id=str(uuid4()),
            application_id=app.id,
            competition_id=workspace.c.id,
            slot_key=db_slot(receipt.slot),
            material_type=policy.MATERIAL_TYPE,
            version=1,
        )

        session.add(material)

        await session.flush()

    check_material_identity(
        material, app, receipt.slot
    )

    # Follow the full version chain, not only the current
    # ready pointer: future failed operations must not
    # cause version number reuse.
    latest = (
        await session.execute(
            select(CompetitionMaterialVersion)
            .where(
                CompetitionMaterialVersion.material_id ==
                    material.id
            )
            .order_by(
                CompetitionMaterialVersion.version_number.desc()
            )
            .limit(1)
            .with_for_update()
        )
    ).scalar_one_or_none()

    if latest is not None:

        if (
            latest.application_id != app.id
            or latest.competition_id != workspace.c.id
        ):
            raise PackageFinalizationError(
                "package.version_scope_mismatch"
            )

        if latest.technical_status in (
            "reserved",
            "receiving",
            "quarantined",
            "commit_unknown",
        ):
            raise PackageFinalizationError(
                "package.previous_operation_pending"
            )

    if material.current_version_id is not None:

        current = await session.get(
            CompetitionMaterialVersion,
            material.current_version_id,
        )

        if (
            current is None
            or current.material_id != material.id
            or current.application_id != app.id
            or current.competition_id != workspace.c.id
            or current.technical_status != "ready"
        ):
            raise PackageFinalizationError(
                "package.current_version_invalid"
            )

    replaced = material.current_version_id is not None

    version = CompetitionMaterialVersion(
        material_id=material.id,
        application_id=app.id,
        competition_id=workspace.c.id,
        version_number=(
            latest.version_number + 1 if latest else 1
        ),
        previous_version_id=(
            latest.id if latest else None
        ),
        previous_version_number=(
            latest.version_number if latest else None
        ),
        operation_id=receipt.operation_id,
        technical_status="reserved",
        original_filename=receipt.filename,
        declared_content_type=receipt.declared_content_type,
        uploaded_by_user_id=workspace.actor_id,
    )

    session.add(version)

    await session.flush()

    for target in ("receiving", "quarantined"):

        assert_material_transition(
            version.technical_status,
            target,
            policy_approved=True,
        )

        version.technical_status = target

        await session.flush()

    await workspace.registration()

    assert_material_transition(
        version.technical_status,
        "ready",
        policy_approved=True,
        validation_passed=True,
    )

    version.technical_status = "ready"
    version.storage_backend = "private-local"
    version.storage_key = published.storage_key
    version.size_bytes = published.size_bytes
    version.sha256 = published.sha256
    version.detected_content_type = (
        receipt.detected_content_type
    )
    version.validation_result = evidence

    version.ready_at = (
        await session.execute(
            select(func.clock_timestamp())
        )
    ).scalar_one()

    await session.flush()

    material.current_version_id = version.id
    material.version += 1
    app.version += 1

    session.add(CompetitionApplicationEvent(
        application_id=app.id,
        actor_user_id=workspace.actor_id,
        event_type="material_ready",
        material_version_id=version.id,
        previous_status="draft",
        new_status="draft",
    ))

    if replaced:

        session.add(CompetitionApplicationEvent(
            application_id=app.id,
            actor_user_id=workspace.actor_id,
            event_type="material_replaced",
            material_version_id=version.id,
            previous_status="draft",
            new_status="draft",
        ))

    await session.flush()

    response = {
        "slot": receipt.slot,
        "material_id": material.id,
        "version_id": version.id,
        "version": version.version_number,
        "application_version": app.version,
        "replaced": replaced,
    }

    return await workspace.event(
        key,
        EVENT_KIND,
        payload,
        response,
        subject=version.id,
    )
