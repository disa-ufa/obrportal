from __future__ import annotations

from app.services.registry_import_transaction import require_import_scope
from dataclasses import dataclass, field
from hashlib import sha256
from uuid import uuid4
from typing import Protocol

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.core.security import get_password_hash
from app.models.base import utcnow
from app.models.enrollment import Enrollment
from app.models.import_batch import ImportBatch, ImportRow
from app.models.learner_profile import LearnerProfile
from app.models.role import Role, UserRole
from app.models.user import User
from app.services.compliance_registry_approval_invalidation import (
    invalidate_registry_approvals_for_learner_profile,
    lock_registry_approvals_for_learner_profile,
)
from app.services.compliance_registry_readiness_propagation import (
    LEARNER_PROFILE_READINESS_FIELDS,
    refresh_registry_readiness_for_user,
)
from app.services.learner_import_parser import ParsedLearnerImportResult


class ImportBatchSession(Protocol):
    def add(self, instance: object) -> None:
        ...

    async def flush(self) -> None:
        ...


LEARNER_IMPORT_TYPE = "learner_roster"
LEARNER_IMPORT_ROLE_CODE = "learner_fl"


def compute_learner_import_source_digest(
    content: bytes,
) -> str:
    return sha256(content).hexdigest()


def build_learner_import_deduplication_key(
    *,
    source_digest: str,
    import_type: str = LEARNER_IMPORT_TYPE,
    organization_id: str | None = None,
    learning_group_id: str | None = None,
    course_id: str | None = None,
) -> str:
    normalized_digest = source_digest.strip().lower()

    if (
        len(normalized_digest) != 64
        or any(
            character not in "0123456789abcdef"
            for character in normalized_digest
        )
    ):
        raise ValueError(
            "Learner import source digest must be "
            "a 64-character SHA-256 hex string."
        )

    canonical_parts = (
        "learner-import-dedup-v1",
        import_type.strip().lower(),
        normalized_digest,
        str(organization_id or "").strip(),
        str(learning_group_id or "").strip(),
        str(course_id or "").strip(),
    )

    return sha256(
        "\x1f".join(canonical_parts).encode("utf-8")
    ).hexdigest()


async def find_learner_import_batch_by_deduplication_key(
    db: AsyncSession,
    *,
    deduplication_key: str,
    import_type: str = LEARNER_IMPORT_TYPE,
) -> ImportBatch | None:
    result = await db.execute(
        select(ImportBatch)
        .options(selectinload(ImportBatch.rows))
        .where(
            ImportBatch.import_type == import_type,
            ImportBatch.deduplication_key
            == deduplication_key,
        )
    )

    return result.scalar_one_or_none()


@dataclass(frozen=True)
class LearnerImportInvitationCandidate:
    row_id: str
    row_number: int
    user_id: str
    email: str
    course_id: str | None = None

@dataclass(frozen=True)
class LearnerImportCourseNotificationCandidate:
    row_id: str
    row_number: int
    user_id: str
    email: str
    course_id: str



@dataclass(frozen=True)
class LearnerImportApplyResult:
    created_users_count: int = 0
    updated_users_count: int = 0
    created_profiles_count: int = 0
    updated_profiles_count: int = 0
    created_enrollments_count: int = 0
    assigned_learner_roles_count: int = 0
    error_rows_count: int = 0
    invitation_candidates: tuple[LearnerImportInvitationCandidate, ...] = field(
        default_factory=tuple
    )
    course_notification_candidates: tuple[
        LearnerImportCourseNotificationCandidate,
        ...,
    ] = field(default_factory=tuple)


@dataclass(frozen=True)
class LearnerImportPreflightRow:
    row_id: str
    row_number: int
    email: str
    classification: str
    account_state: str
    user_id: str | None
    learner_profile_id: str | None
    enrollment_id: str | None
    user_action: str
    profile_action: str
    enrollment_action: str
    notification_action: str
    error_code: str | None = None
    error_message: str | None = None


@dataclass(frozen=True)
class LearnerImportPreflightResult:
    rows: tuple[LearnerImportPreflightRow, ...] = field(
        default_factory=tuple
    )
    new_users_count: int = 0
    existing_inactive_users_count: int = 0
    existing_active_users_count: int = 0
    existing_enrollments_count: int = 0
    identity_conflicts_count: int = 0
    invalid_rows_count: int = 0
    new_profiles_count: int = 0
    updated_profiles_count: int = 0
    new_enrollments_count: int = 0
    password_setup_invitations_count: int = 0
    new_course_notifications_count: int = 0


@dataclass(frozen=True)
class LearnerImportPreflightLookups:
    users_by_email: dict[str, User] = field(
        default_factory=dict
    )
    users_by_phone: dict[str, User] = field(
        default_factory=dict
    )
    profiles_by_user_id: dict[
        str,
        LearnerProfile,
    ] = field(default_factory=dict)
    profiles_by_snils: dict[
        str,
        LearnerProfile,
    ] = field(default_factory=dict)
    enrollments_by_user_id: dict[
        str,
        Enrollment,
    ] = field(default_factory=dict)


@dataclass
class LearnerImportApplyLookups:
    identity: LearnerImportPreflightLookups
    learner_role_user_ids: set[str] = field(
        default_factory=set
    )


def resolve_learner_import_user(
    *,
    email: str,
    phone: str,
    lookups: LearnerImportPreflightLookups,
) -> tuple[User | None, str | None]:
    normalized_email = normalize_import_text(
        email
    ).lower()
    normalized_phone = normalize_import_text(
        phone
    )

    email_user = (
        lookups.users_by_email.get(
            normalized_email
        )
        if normalized_email
        else None
    )
    phone_user = (
        lookups.users_by_phone.get(
            normalized_phone
        )
        if normalized_phone
        else None
    )

    if (
        email_user is None
        and phone_user is not None
    ):
        return (
            None,
            (
                "Phone belongs to another user "
                "with a different email."
            ),
        )

    if (
        email_user is not None
        and phone_user is not None
        and email_user.id != phone_user.id
    ):
        return (
            None,
            "Email and phone belong to different users.",
        )

    if (
        email_user is not None
        and normalized_phone
    ):
        existing_phone = normalize_import_text(
            email_user.phone
        )

        if (
            existing_phone
            and existing_phone
            != normalized_phone
        ):
            return (
                None,
                (
                    "Email belongs to a user "
                    "with a different phone."
                ),
            )

    return email_user, None


LEARNER_IMPORT_PREFLIGHT_LOOKUP_CHUNK_SIZE = 1000


def chunk_learner_import_lookup_values(
    values: set[str],
) -> tuple[tuple[str, ...], ...]:
    chunk_size = (
        LEARNER_IMPORT_PREFLIGHT_LOOKUP_CHUNK_SIZE
    )

    if chunk_size <= 0:
        raise RuntimeError(
            "Learner import lookup chunk size "
            "must be greater than zero."
        )

    ordered_values = sorted(values)

    return tuple(
        tuple(
            ordered_values[
                start:start + chunk_size
            ]
        )
        for start in range(
            0,
            len(ordered_values),
            chunk_size,
        )
    )


async def load_learner_import_preflight_lookups(
    db: AsyncSession,
    *,
    rows: list[ImportRow],
    course_id: str | None,
) -> LearnerImportPreflightLookups:
    emails: set[str] = set()
    phones: set[str] = set()
    snils_values: set[str] = set()

    for row in rows:
        if row.status != "valid":
            continue

        data = row.normalized_data_json or {}
        email = normalize_import_text(
            data.get("email")
        ).lower()

        if not email:
            continue

        emails.add(email)

        phone = normalize_import_text(
            data.get("phone")
        )
        snils = normalize_import_text(
            data.get("snils")
        )

        if phone:
            phones.add(phone)

        if snils:
            snils_values.add(snils)

    email_chunks = (
        chunk_learner_import_lookup_values(
            emails
        )
    )
    phone_chunks = (
        chunk_learner_import_lookup_values(
            phones
        )
    )

    users_by_id: dict[str, User] = {}

    user_query_count = max(
        len(email_chunks),
        len(phone_chunks),
    )

    for chunk_index in range(user_query_count):
        user_conditions = []

        if chunk_index < len(email_chunks):
            user_conditions.append(
                User.email.in_(
                    email_chunks[chunk_index]
                )
            )

        if chunk_index < len(phone_chunks):
            user_conditions.append(
                User.phone.in_(
                    phone_chunks[chunk_index]
                )
            )

        result = await db.execute(
            select(User).where(
                or_(*user_conditions)
            )
        )

        for user in result.scalars().all():
            users_by_id[str(user.id)] = user

    users = tuple(users_by_id.values())

    users_by_email = {
        normalize_import_text(
            user.email
        ).lower(): user
        for user in users
        if normalize_import_text(user.email)
    }
    users_by_phone = {
        normalize_import_text(user.phone): user
        for user in users
        if normalize_import_text(user.phone)
    }

    user_ids = set(users_by_id)
    user_id_chunks = (
        chunk_learner_import_lookup_values(
            user_ids
        )
    )
    snils_chunks = (
        chunk_learner_import_lookup_values(
            snils_values
        )
    )

    profiles_by_id: dict[
        str,
        LearnerProfile,
    ] = {}

    profile_query_count = max(
        len(user_id_chunks),
        len(snils_chunks),
    )

    for chunk_index in range(
        profile_query_count
    ):
        profile_conditions = []

        if chunk_index < len(user_id_chunks):
            profile_conditions.append(
                LearnerProfile.user_id.in_(
                    user_id_chunks[chunk_index]
                )
            )

        if chunk_index < len(snils_chunks):
            profile_conditions.append(
                LearnerProfile.snils.in_(
                    snils_chunks[chunk_index]
                )
            )

        result = await db.execute(
            select(LearnerProfile).where(
                or_(*profile_conditions)
            )
        )

        for profile in result.scalars().all():
            profiles_by_id[
                str(profile.id)
            ] = profile

    profiles = tuple(
        profiles_by_id.values()
    )

    profiles_by_user_id = {
        str(profile.user_id): profile
        for profile in profiles
    }
    profiles_by_snils = {
        normalize_import_text(
            profile.snils
        ): profile
        for profile in profiles
        if normalize_import_text(profile.snils)
    }

    enrollments_by_user_id: dict[
        str,
        Enrollment,
    ] = {}

    if course_id:
        for user_id_chunk in user_id_chunks:
            result = await db.execute(
                select(Enrollment).where(
                    Enrollment.user_id.in_(
                        user_id_chunk
                    ),
                    Enrollment.course_id
                    == str(course_id),
                )
            )

            for enrollment in (
                result.scalars().all()
            ):
                enrollments_by_user_id[
                    str(enrollment.user_id)
                ] = enrollment

    return LearnerImportPreflightLookups(
        users_by_email=users_by_email,
        users_by_phone=users_by_phone,
        profiles_by_user_id=(
            profiles_by_user_id
        ),
        profiles_by_snils=profiles_by_snils,
        enrollments_by_user_id=(
            enrollments_by_user_id
        ),
    )


async def load_learner_import_apply_lookups(
    db: AsyncSession,
    *,
    rows: list[ImportRow],
    course_id: str | None,
    learner_role: Role | None,
) -> LearnerImportApplyLookups:
    identity = (
        await load_learner_import_preflight_lookups(
            db,
            rows=rows,
            course_id=course_id,
        )
    )

    existing_users_by_id: dict[
        str,
        User,
    ] = {}

    for user in identity.users_by_email.values():
        existing_users_by_id[
            str(user.id)
        ] = user

    for user in identity.users_by_phone.values():
        existing_users_by_id[
            str(user.id)
        ] = user

    learner_role_user_ids: set[str] = set()

    if learner_role is not None:
        user_id_chunks = (
            chunk_learner_import_lookup_values(
                set(existing_users_by_id)
            )
        )

        for user_id_chunk in user_id_chunks:
            result = await db.execute(
                select(UserRole.user_id).where(
                    UserRole.user_id.in_(
                        user_id_chunk
                    ),
                    UserRole.role_id
                    == str(learner_role.id),
                    UserRole.organization_id.is_(
                        None
                    ),
                )
            )

            learner_role_user_ids.update(
                str(user_id)
                for user_id
                in result.scalars().all()
            )

    return LearnerImportApplyLookups(
        identity=identity,
        learner_role_user_ids=(
            learner_role_user_ids
        ),
    )


async def assign_learner_role_from_apply_lookups(
    db: AsyncSession,
    *,
    user_id: str,
    learner_role: Role | None,
    lookups: LearnerImportApplyLookups,
) -> bool:
    if learner_role is None:
        return False

    normalized_user_id = str(user_id)

    if (
        normalized_user_id
        in lookups.learner_role_user_ids
    ):
        return False

    db.add(
        UserRole(
            user_id=normalized_user_id,
            role_id=str(learner_role.id),
            organization_id=None,
        )
    )
    await db.flush()

    return True


def remember_learner_import_apply_success(
    *,
    lookups: LearnerImportApplyLookups,
    user: User,
    profile: LearnerProfile,
    enrollment: Enrollment | None,
    learner_role_assigned: bool,
) -> None:
    user_id = normalize_import_text(user.id)

    if not user_id:
        raise RuntimeError(
            "Applied learner user must have an ID."
        )

    email = normalize_import_text(
        user.email
    ).lower()
    phone = normalize_import_text(
        user.phone
    )

    if email:
        lookups.identity.users_by_email[
            email
        ] = user

    if phone:
        lookups.identity.users_by_phone[
            phone
        ] = user

    lookups.identity.profiles_by_user_id[
        user_id
    ] = profile

    snils = normalize_import_text(
        profile.snils
    )

    if snils:
        lookups.identity.profiles_by_snils[
            snils
        ] = profile

    if enrollment is not None:
        lookups.identity.enrollments_by_user_id[
            user_id
        ] = enrollment

    if learner_role_assigned:
        lookups.learner_role_user_ids.add(
            user_id
        )


def import_user_will_update(
    user: User,
    data: dict,
) -> bool:
    full_name = normalize_import_text(
        data.get("full_name")
    )
    phone = normalize_import_text(
        data.get("phone")
    )

    return bool(
        (full_name and not user.full_name)
        or (phone and not user.phone)
    )


LEARNER_IMPORT_PROFILE_MUTABLE_FIELDS = (
    "last_name",
    "first_name",
    "middle_name",
    "phone",
    "email",
    "snils",
)


def learner_import_profile_changed_fields(
    profile: LearnerProfile,
    data: dict,
) -> tuple[str, ...]:
    changed_fields: list[str] = []

    for field_name in (
        LEARNER_IMPORT_PROFILE_MUTABLE_FIELDS
    ):
        value = normalize_import_text(
            data.get(field_name)
        )

        if value and not getattr(
            profile,
            field_name,
        ):
            changed_fields.append(
                field_name
            )

    return tuple(
        changed_fields
    )


def import_profile_will_update(
    profile: LearnerProfile,
    data: dict,
) -> bool:
    return bool(
        learner_import_profile_changed_fields(
            profile,
            data,
        )
    )


def import_enrollment_will_update(
    enrollment: Enrollment,
    batch: ImportBatch,
) -> bool:
    return bool(
        (
            batch.organization_id
            and not enrollment.organization_id
        )
        or (
            batch.learning_group_id
            and not enrollment.learning_group_id
        )
    )


def build_learner_import_preflight_result(
    rows: list[LearnerImportPreflightRow],
) -> LearnerImportPreflightResult:
    return LearnerImportPreflightResult(
        rows=tuple(rows),
        new_users_count=sum(
            item.classification == "new_user"
            for item in rows
        ),
        existing_inactive_users_count=sum(
            item.classification
            == "existing_inactive_user"
            for item in rows
        ),
        existing_active_users_count=sum(
            item.classification
            == "existing_active_user"
            for item in rows
        ),
        existing_enrollments_count=sum(
            item.classification
            == "existing_enrollment"
            for item in rows
        ),
        identity_conflicts_count=sum(
            item.classification
            == "identity_conflict"
            for item in rows
        ),
        invalid_rows_count=sum(
            item.classification == "invalid_row"
            for item in rows
        ),
        new_profiles_count=sum(
            item.profile_action == "created"
            for item in rows
        ),
        updated_profiles_count=sum(
            item.profile_action == "updated"
            for item in rows
        ),
        new_enrollments_count=sum(
            item.enrollment_action == "created"
            for item in rows
        ),
        password_setup_invitations_count=sum(
            item.notification_action
            == "password_setup_invitation"
            for item in rows
        ),
        new_course_notifications_count=sum(
            item.notification_action
            == "new_course_notification"
            for item in rows
        ),
    )


async def build_learner_import_preflight(
    db: AsyncSession,
    *,
    batch: ImportBatch,
) -> LearnerImportPreflightResult:
    preflight_rows: list[
        LearnerImportPreflightRow
    ] = []

    rows = sorted(
        batch.rows,
        key=lambda item: item.row_number,
    )

    lookups = (
        await load_learner_import_preflight_lookups(
            db,
            rows=rows,
            course_id=(
                str(batch.course_id)
                if batch.course_id
                else None
            ),
        )
    )

    for row in rows:
        data = row.normalized_data_json or {}
        email = normalize_import_text(
            data.get("email")
        ).lower()
        phone = normalize_import_text(
            data.get("phone")
        )
        snils = normalize_import_text(
            data.get("snils")
        )

        if row.status != "valid":
            error_message = (
                row.error_summary
                or "; ".join(
                    row.validation_errors_json or []
                )
                or "Import row is invalid."
            )

            preflight_rows.append(
                LearnerImportPreflightRow(
                    row_id=str(row.id),
                    row_number=row.row_number,
                    email=email,
                    classification="invalid_row",
                    account_state="unknown",
                    user_id=None,
                    learner_profile_id=None,
                    enrollment_id=None,
                    user_action="skipped",
                    profile_action="skipped",
                    enrollment_action="skipped",
                    notification_action="not_required",
                    error_code="validation_error",
                    error_message=error_message,
                )
            )
            continue

        if not email:
            preflight_rows.append(
                LearnerImportPreflightRow(
                    row_id=str(row.id),
                    row_number=row.row_number,
                    email=email,
                    classification="invalid_row",
                    account_state="unknown",
                    user_id=None,
                    learner_profile_id=None,
                    enrollment_id=None,
                    user_action="skipped",
                    profile_action="skipped",
                    enrollment_action="skipped",
                    notification_action="not_required",
                    error_code="email_required",
                    error_message=(
                        "Email is required for portal "
                        "registration."
                    ),
                )
            )
            continue

        user, user_conflict = (
            resolve_learner_import_user(
                email=email,
                phone=phone,
                lookups=lookups,
            )
        )

        if user_conflict:
            preflight_rows.append(
                LearnerImportPreflightRow(
                    row_id=str(row.id),
                    row_number=row.row_number,
                    email=email,
                    classification="identity_conflict",
                    account_state="unknown",
                    user_id=None,
                    learner_profile_id=None,
                    enrollment_id=None,
                    user_action="conflict",
                    profile_action="skipped",
                    enrollment_action="skipped",
                    notification_action="not_required",
                    error_code="identity_conflict",
                    error_message=user_conflict,
                )
            )
            continue

        snils_profile = (
            lookups.profiles_by_snils.get(snils)
            if snils
            else None
        )

        if (
            snils_profile is not None
            and (
                user is None
                or str(snils_profile.user_id)
                != str(user.id)
            )
        ):
            preflight_rows.append(
                LearnerImportPreflightRow(
                    row_id=str(row.id),
                    row_number=row.row_number,
                    email=email,
                    classification="identity_conflict",
                    account_state=(
                        "inactive"
                        if user is not None
                        and not user.is_active
                        else (
                            "active"
                            if user is not None
                            else "unknown"
                        )
                    ),
                    user_id=(
                        str(user.id)
                        if user is not None
                        else None
                    ),
                    learner_profile_id=None,
                    enrollment_id=None,
                    user_action="conflict",
                    profile_action="skipped",
                    enrollment_action="skipped",
                    notification_action="not_required",
                    error_code="snils_conflict",
                    error_message=(
                        "SNILS belongs to another "
                        "learner profile."
                    ),
                )
            )
            continue

        if user is None:
            preflight_rows.append(
                LearnerImportPreflightRow(
                    row_id=str(row.id),
                    row_number=row.row_number,
                    email=email,
                    classification="new_user",
                    account_state="new",
                    user_id=None,
                    learner_profile_id=None,
                    enrollment_id=None,
                    user_action="created",
                    profile_action="created",
                    enrollment_action=(
                        "created"
                        if batch.course_id
                        else "skipped"
                    ),
                    notification_action=(
                        "password_setup_invitation"
                    ),
                )
            )
            continue

        profile = (
            lookups.profiles_by_user_id.get(
                str(user.id)
            )
        )

        enrollment = (
            lookups.enrollments_by_user_id.get(
                str(user.id)
            )
            if batch.course_id
            else None
        )

        account_state = (
            "active"
            if user.is_active
            else "inactive"
        )

        if enrollment is not None:
            classification = "existing_enrollment"
        elif user.is_active:
            classification = "existing_active_user"
        else:
            classification = "existing_inactive_user"

        if profile is None:
            profile_action = "created"
        elif import_profile_will_update(
            profile,
            data,
        ):
            profile_action = "updated"
        else:
            profile_action = "unchanged"

        if not batch.course_id:
            enrollment_action = "skipped"
        elif enrollment is None:
            enrollment_action = "created"
        elif import_enrollment_will_update(
            enrollment,
            batch,
        ):
            enrollment_action = "updated"
        else:
            enrollment_action = "unchanged"

        if enrollment is not None:
            notification_action = "not_required"
        elif not user.is_active:
            notification_action = (
                "password_setup_invitation"
            )
        elif batch.course_id:
            notification_action = (
                "new_course_notification"
            )
        else:
            notification_action = "not_required"

        preflight_rows.append(
            LearnerImportPreflightRow(
                row_id=str(row.id),
                row_number=row.row_number,
                email=email,
                classification=classification,
                account_state=account_state,
                user_id=str(user.id),
                learner_profile_id=(
                    str(profile.id)
                    if profile is not None
                    else None
                ),
                enrollment_id=(
                    str(enrollment.id)
                    if enrollment is not None
                    else None
                ),
                user_action=(
                    "updated"
                    if import_user_will_update(
                        user,
                        data,
                    )
                    else "unchanged"
                ),
                profile_action=profile_action,
                enrollment_action=enrollment_action,
                notification_action=notification_action,
            )
        )

    return build_learner_import_preflight_result(
        preflight_rows
    )


def normalize_import_text(value: object) -> str:
    return str(value or "").strip()


async def create_import_batch_from_parse_result(
    db: ImportBatchSession,
    *,
    parse_result: ParsedLearnerImportResult,
    source_content_type: str | None = None,
    source_digest: str | None = None,
    organization_id: str | None = None,
    learning_group_id: str | None = None,
    course_id: str | None = None,
    uploaded_by_user_id: str | None = None,
    notes: str | None = None,
) -> ImportBatch:
    """Persist parsed learner import result as ImportBatch and ImportRow records.

    This function intentionally does not create users, learner profiles, or
    enrollments. It only stores the parsed rows and validation result so an
    operator can review the import before applying it.
    """

    normalized_source_digest = (
        source_digest.strip().lower()
        if source_digest
        else None
    )
    deduplication_key = (
        build_learner_import_deduplication_key(
            source_digest=normalized_source_digest,
            organization_id=organization_id,
            learning_group_id=learning_group_id,
            course_id=course_id,
        )
        if normalized_source_digest
        else None
    )

    batch = ImportBatch(
        import_type=LEARNER_IMPORT_TYPE,
        source_filename=parse_result.filename,
        source_content_type=source_content_type,
        source_digest=normalized_source_digest,
        deduplication_key=deduplication_key,
        status="parsed",
        organization_id=organization_id,
        learning_group_id=learning_group_id,
        course_id=course_id,
        total_rows=parse_result.total_rows,
        valid_rows=parse_result.valid_rows,
        invalid_rows=parse_result.invalid_rows,
        created_users_count=0,
        updated_users_count=0,
        created_profiles_count=0,
        updated_profiles_count=0,
        created_enrollments_count=0,
        uploaded_by_user_id=uploaded_by_user_id,
        notes=notes,
    )

    for parsed_row in parse_result.rows:
        batch.rows.append(
            ImportRow(
                row_number=parsed_row.row_number,
                status=parsed_row.status,
                raw_data_json=parsed_row.raw_data,
                normalized_data_json=parsed_row.normalized_data,
                validation_errors_json=parsed_row.validation_errors,
                error_summary="; ".join(parsed_row.validation_errors) or None,
            )
        )

    db.add(batch)
    await db.flush()

    return batch


async def find_user_for_import_row(
    db: AsyncSession,
    *,
    email: str,
    phone: str,
) -> tuple[User | None, str | None]:
    normalized_email = normalize_import_text(
        email
    ).lower()
    normalized_phone = normalize_import_text(
        phone
    )

    email_user: User | None = None
    phone_user: User | None = None

    if normalized_email:
        result = await db.execute(
            select(User).where(
                User.email == normalized_email
            )
        )
        email_user = result.scalar_one_or_none()

    if normalized_phone:
        result = await db.execute(
            select(User).where(
                User.phone == normalized_phone
            )
        )
        phone_user = result.scalar_one_or_none()

    lookups = LearnerImportPreflightLookups(
        users_by_email=(
            {
                normalized_email: email_user
            }
            if email_user is not None
            else {}
        ),
        users_by_phone=(
            {
                normalized_phone: phone_user
            }
            if phone_user is not None
            else {}
        ),
    )

    return resolve_learner_import_user(
        email=normalized_email,
        phone=normalized_phone,
        lookups=lookups,
    )


async def find_profile_for_user(db: AsyncSession, user_id: str) -> LearnerProfile | None:
    result = await db.execute(select(LearnerProfile).where(LearnerProfile.user_id == user_id))

    return result.scalar_one_or_none()


async def find_profile_by_snils(db: AsyncSession, snils: str) -> LearnerProfile | None:
    result = await db.execute(select(LearnerProfile).where(LearnerProfile.snils == snils))

    return result.scalar_one_or_none()


async def find_enrollment(
    db: AsyncSession,
    *,
    user_id: str,
    course_id: str,
) -> Enrollment | None:
    result = await db.execute(
        select(Enrollment).where(
            Enrollment.user_id == user_id,
            Enrollment.course_id == course_id,
        )
    )

    return result.scalar_one_or_none()


async def find_learner_import_role(
    db: AsyncSession,
) -> Role:
    result = await db.execute(
        select(Role).where(
            Role.code == LEARNER_IMPORT_ROLE_CODE
        )
    )
    learner_role = result.scalar_one_or_none()

    if learner_role is None:
        raise RuntimeError(
            "Learner import role "
            f"'{LEARNER_IMPORT_ROLE_CODE}' "
            "is not configured. Run the RBAC seed "
            "before applying learner imports."
        )

    return learner_role


async def find_global_user_role(
    db: AsyncSession,
    *,
    user_id: str,
    role_id: str,
) -> UserRole | None:
    result = await db.execute(
        select(UserRole).where(
            UserRole.user_id == user_id,
            UserRole.role_id == role_id,
            UserRole.organization_id.is_(None),
        )
    )

    return result.scalar_one_or_none()


async def assign_learner_role_if_available(
    db: AsyncSession,
    *,
    user_id: str,
    learner_role: Role | None,
) -> bool:
    if learner_role is None:
        return False

    existing_assignment = await find_global_user_role(
        db,
        user_id=user_id,
        role_id=str(learner_role.id),
    )
    if existing_assignment is not None:
        return False

    db.add(
        UserRole(
            user_id=user_id,
            role_id=str(learner_role.id),
            organization_id=None,
        )
    )
    await db.flush()

    return True


def apply_profile_data(
    profile: LearnerProfile,
    data: dict,
) -> tuple[str, ...]:
    changed_fields = (
        learner_import_profile_changed_fields(
            profile,
            data,
        )
    )

    for field_name in changed_fields:
        setattr(
            profile,
            field_name,
            normalize_import_text(
                data.get(field_name)
            ),
        )

    return changed_fields


def mark_import_row_error(row: ImportRow, message: str) -> None:
    errors = list(row.validation_errors_json or [])
    if message not in errors:
        errors.append(message)

    row.status = "error"
    row.validation_errors_json = errors
    row.error_summary = "; ".join(errors)


async def apply_learner_import_batch(
    db: AsyncSession,
    *,
    batch: ImportBatch,
) -> LearnerImportApplyResult:
    import_scope = require_import_scope(db, batch)
    if batch.status == "applied":
        raise ValueError(
            "Learner import batch has already been applied."
        )

    if batch.status != "parsed":
        raise ValueError(
            "Only parsed learner import batches can be applied."
        )

    counts = {
        "created_users_count": 0,
        "updated_users_count": 0,
        "created_profiles_count": 0,
        "updated_profiles_count": 0,
        "created_enrollments_count": 0,
        "assigned_learner_roles_count": 0,
        "error_rows_count": 0,
    }

    invitation_candidates: list[
        LearnerImportInvitationCandidate
    ] = []
    course_notification_candidates: list[
        LearnerImportCourseNotificationCandidate
    ] = []

    learner_role = await find_learner_import_role(
        db
    )

    valid_rows = sorted(
        [
            row
            for row in batch.rows
            if row.status == "valid"
        ],
        key=lambda row: row.row_number,
    )

    course_id = (
        str(batch.course_id)
        if batch.course_id
        else None
    )

    apply_lookups = (
        await load_learner_import_apply_lookups(
            db,
            rows=valid_rows,
            course_id=course_id,
            learner_role=learner_role,
        )
    )

    for row in valid_rows:
        data = row.normalized_data_json or {}

        email = normalize_import_text(
            data.get("email")
        ).lower()
        phone = normalize_import_text(
            data.get("phone")
        )
        full_name = normalize_import_text(
            data.get("full_name")
        )
        snils = normalize_import_text(
            data.get("snils")
        )

        if not email:
            mark_import_row_error(
                row,
                (
                    "Email is required for portal "
                    "registration."
                ),
            )
            counts["error_rows_count"] += 1
            continue

        row_counts = {
            key: 0
            for key in counts
            if key != "error_rows_count"
        }

        invitation_candidate = None
        course_notification_candidate = None

        user: User | None = None
        profile: LearnerProfile | None = None
        enrollment: Enrollment | None = None
        learner_role_assigned = False

        try:
            await import_scope.before_savepoint(db, batch, apply_lookups)
            async with db.begin_nested():
                user, user_conflict = (
                    resolve_learner_import_user(
                        email=email,
                        phone=phone,
                        lookups=(
                            apply_lookups.identity
                        ),
                    )
                )

                if user_conflict:
                    mark_import_row_error(
                        row,
                        user_conflict,
                    )
                    counts[
                        "error_rows_count"
                    ] += 1
                    continue

                snils_profile = (
                    apply_lookups
                    .identity
                    .profiles_by_snils
                    .get(snils)
                    if snils
                    else None
                )

                if (
                    snils_profile is not None
                    and (
                        user is None
                        or str(
                            snils_profile.user_id
                        )
                        != str(user.id)
                    )
                ):
                    mark_import_row_error(
                        row,
                        (
                            "SNILS belongs to another "
                            "learner profile."
                        ),
                    )
                    counts[
                        "error_rows_count"
                    ] += 1
                    continue

                import_scope.require_user(
                    user,
                    email=email,
                    phone=phone,
                    snils=snils,
                )
                if user is None:
                    user = User(
                        email=email,
                        phone=phone or None,
                        full_name=(
                            full_name or None
                        ),
                        hashed_password=(
                            get_password_hash(
                                f"Import-{uuid4().hex}"
                            )
                        ),
                        is_active=False,
                        is_email_verified=False,
                        mfa_enabled=False,
                    )
                    db.add(user)
                    await db.flush()

                    row_counts[
                        "created_users_count"
                    ] = 1
                elif import_user_will_update(
                    user,
                    data,
                ):
                    if (
                        full_name
                        and not user.full_name
                    ):
                        user.full_name = full_name

                    if phone and not user.phone:
                        user.phone = phone

                    row_counts[
                        "updated_users_count"
                    ] = 1

                user_id = str(user.id)

                profile = (
                    apply_lookups
                    .identity
                    .profiles_by_user_id
                    .get(user_id)
                )

                if profile is None:
                    profile = LearnerProfile(
                        user_id=user_id,
                        last_name=(
                            normalize_import_text(
                                data.get("last_name")
                            )
                            or None
                        ),
                        first_name=(
                            normalize_import_text(
                                data.get("first_name")
                            )
                            or None
                        ),
                        middle_name=(
                            normalize_import_text(
                                data.get("middle_name")
                            )
                            or None
                        ),
                        phone=phone or None,
                        email=email,
                        snils=snils or None,
                        source="learner_import",
                        personal_data_basis="import",
                        notes=(
                            f"Import batch {batch.id}, "
                            f"row {row.row_number}"
                        ),
                    )
                    db.add(profile)
                    await db.flush()

                    row_counts[
                        "created_profiles_count"
                    ] = 1
                elif import_profile_will_update(
                    profile,
                    data,
                ):
                    profile_changed_fields = (
                        learner_import_profile_changed_fields(
                            profile,
                            data,
                        )
                    )

                    await lock_registry_approvals_for_learner_profile(
                        db,
                        user_id=user_id,
                        changed_fields=(
                            profile_changed_fields
                        ),
                    )

                    applied_profile_changed_fields = (
                        apply_profile_data(
                            profile,
                            data,
                        )
                    )

                    if (
                        applied_profile_changed_fields
                        != profile_changed_fields
                    ):
                        raise RuntimeError(
                            "Learner import profile change "
                            "set changed during apply."
                        )

                    await db.flush()

                    await invalidate_registry_approvals_for_learner_profile(
                        db,
                        user_id=user_id,
                        changed_fields=(
                            profile_changed_fields
                        ),
                        invalidated_at=utcnow(),
                    )

                    if set(
                        profile_changed_fields
                    ).intersection(
                        LEARNER_PROFILE_READINESS_FIELDS
                    ):
                        await refresh_registry_readiness_for_user(
                            db,
                            user_id=user_id,
                        )

                    row_counts[
                        "updated_profiles_count"
                    ] = 1

                had_existing_enrollment = False
                created_enrollment = False

                if course_id:
                    enrollment = (
                        apply_lookups
                        .identity
                        .enrollments_by_user_id
                        .get(user_id)
                    )

                    had_existing_enrollment = (
                        enrollment is not None
                    )

                    import_scope.require_enrollment(
                        enrollment,
                        user=user,
                        course_id=course_id,
                        created_user=bool(
                            row_counts["created_users_count"]
                        ),
                        email=email,
                        phone=phone,
                        snils=snils,
                    )
                    if enrollment is None:
                        enrollment = Enrollment(
                            user_id=user_id,
                            course_id=course_id,
                            organization_id=(
                                str(
                                    batch.organization_id
                                )
                                if batch.organization_id
                                else None
                            ),
                            learning_group_id=(
                                str(
                                    batch.learning_group_id
                                )
                                if batch.learning_group_id
                                else None
                            ),
                            status="assigned",
                        )
                        db.add(enrollment)
                        await db.flush()

                        created_enrollment = True
                        row_counts[
                            "created_enrollments_count"
                        ] = 1
                    else:
                        if (
                            batch.organization_id
                            and not (
                                enrollment.organization_id
                            )
                        ):
                            enrollment.organization_id = (
                                str(
                                    batch.organization_id
                                )
                            )

                        if (
                            batch.learning_group_id
                            and not (
                                enrollment.learning_group_id
                            )
                        ):
                            enrollment.learning_group_id = (
                                str(
                                    batch.learning_group_id
                                )
                            )

                learner_role_assigned = (
                    await assign_learner_role_from_apply_lookups(
                        db,
                        user_id=user_id,
                        learner_role=learner_role,
                        lookups=apply_lookups,
                    )
                )

                if learner_role_assigned:
                    row_counts[
                        "assigned_learner_roles_count"
                    ] = 1

                row.status = "applied"
                row.user_id = user_id
                row.learner_profile_id = str(
                    profile.id
                )
                row.enrollment_id = (
                    str(enrollment.id)
                    if enrollment
                    else None
                )
                row.error_summary = None

                if not had_existing_enrollment:
                    if not user.is_active:
                        invitation_candidate = (
                            LearnerImportInvitationCandidate(
                                row_id=str(row.id),
                                row_number=(
                                    row.row_number
                                ),
                                user_id=user_id,
                                email=user.email,
                                course_id=course_id,
                            )
                        )
                    elif (
                        created_enrollment
                        and course_id
                    ):
                        course_notification_candidate = (
                            LearnerImportCourseNotificationCandidate(
                                row_id=str(row.id),
                                row_number=(
                                    row.row_number
                                ),
                                user_id=user_id,
                                email=user.email,
                                course_id=course_id,
                            )
                        )

                await db.flush()

        except IntegrityError:
            await db.refresh(row)

            mark_import_row_error(
                row,
                (
                    "Database constraint conflict "
                    "while applying learner import row."
                ),
            )
            counts["error_rows_count"] += 1

            apply_lookups = (
                await load_learner_import_apply_lookups(
                    db,
                    rows=valid_rows,
                    course_id=course_id,
                    learner_role=learner_role,
                )
            )
            continue

        if user is None or profile is None:
            raise RuntimeError(
                "Applied learner row is missing "
                "its user or learner profile."
            )

        remember_learner_import_apply_success(
            lookups=apply_lookups,
            user=user,
            profile=profile,
            enrollment=enrollment,
            learner_role_assigned=(
                learner_role_assigned
            ),
        )

        import_scope.remember_success(
            user=user,
            enrollment=enrollment,
            created_user=bool(row_counts["created_users_count"]),
            created_enrollment=bool(
                row_counts["created_enrollments_count"]
            ),
            email=email,
            phone=phone,
            snils=snils,
        )

        for key, value in row_counts.items():
            counts[key] += value

        if invitation_candidate is not None:
            invitation_candidates.append(
                invitation_candidate
            )

        if (
            course_notification_candidate
            is not None
        ):
            course_notification_candidates.append(
                course_notification_candidate
            )

    batch.created_users_count = counts[
        "created_users_count"
    ]
    batch.updated_users_count = counts[
        "updated_users_count"
    ]
    batch.created_profiles_count = counts[
        "created_profiles_count"
    ]
    batch.updated_profiles_count = counts[
        "updated_profiles_count"
    ]
    batch.created_enrollments_count = counts[
        "created_enrollments_count"
    ]

    batch.invalid_rows = len(
        [
            row
            for row in batch.rows
            if row.status in {
                "invalid",
                "error",
            }
        ]
    )
    batch.valid_rows = len(
        [
            row
            for row in batch.rows
            if row.status in {
                "valid",
                "applied",
            }
        ]
    )
    batch.status = "applied"

    await db.flush()

    return LearnerImportApplyResult(
        **counts,
        invitation_candidates=tuple(
            invitation_candidates
        ),
        course_notification_candidates=tuple(
            course_notification_candidates
        ),
    )
