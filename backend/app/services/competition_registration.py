"""Transactional contest registration.

HTTP callers must apply the established registration rate limits,
validate password policy, resolve published documents on the server
and write the existing security audit events before committing.

This service never commits, sends email or assigns educational roles.
"""

from __future__ import annotations

from datetime import timedelta

from dataclasses import dataclass
from hashlib import sha256
from uuid import uuid4

from fastapi import HTTPException
from sqlalchemy import select, text

from app.core.config import settings
from app.services.competition_intake import intake_open
from app.services.competition_registration_local import registration_email_allowed, registration_revision_allowed
from app.core.security import get_password_hash
from app.models.user import User
from app.models.user_password_token import UserPasswordToken
from app.services.competition_workspace import (
    Workspace,
    PARTICIPANT,
    EXPERT,
    enabled,
)
from app.services.public_registration import (
    normalize_public_registration_data,
)
from app.services.user_password_tokens import (
    USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP,
    create_user_password_token,
    hash_password_token,
    is_user_password_token_record_active,
    mark_user_password_token_used,
)


SLUG = "distant-teacher"

PURPOSE = USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP


@dataclass(frozen=True)
class RulesDocument:
    """Trusted document resolved by the server, never from client bytes."""

    reference: str
    content: bytes

    @property
    def digest(self):
        return sha256(self.content).hexdigest()


@dataclass(frozen=True)
class AcceptedDocuments:
    consent_revision_id: str
    consent_sha256: str
    rules_reference: str
    rules_sha256: str


@dataclass(frozen=True)
class RegistrationPrepared:
    user: User
    intent_id: str
    created_token: object


@dataclass(frozen=True)
class RegistrationCompleted:
    user: User
    token_id: str
    intent_id: str
    status: str
    membership_id: str | None


def fail(status, code):
    raise HTTPException(status_code=status, detail=code)


def required_text(value, maximum, field):
    if not isinstance(value, str):
        fail(422, f"competition.registration_invalid_{field}")

    value = value.strip()

    if not value or len(value) > maximum:
        fail(422, f"competition.registration_invalid_{field}")

    return value


async def one(session, sql, **params):
    result = await session.execute(text(sql), params)
    return result.mappings().one_or_none()


async def registration_context(session):
    from app.services.competition_workspace import runtime_profile
    from app.services.competition_runtime_profile import workspace_matches_profile
    profile = await runtime_profile(session)
    if profile is None:
        fail(503, "competition.workspace_not_enabled")

    await session.execute(
        text("SET LOCAL lock_timeout='3s'")
    )

    await session.execute(
        text("SET LOCAL statement_timeout='30s'")
    )

    await session.execute(text("""
        SELECT pg_advisory_xact_lock(
            hashtext('obrportal.competition.full-local-v1')
        )
    """))

    config = await one(session, """
        SELECT
            c.id,
            c.slug,
            c.status,
            c.active_registration_consent_revision_id,
            c.active_rules_revision_id,
            c.applications_open_at,
            c.applications_close_at,
            w.synthetic, w.applications_enabled
        FROM public.competitions c
        JOIN public.competition_workspace_settings w
          ON w.competition_id=c.id
        WHERE c.slug=:slug
        FOR UPDATE OF c,w
    """, slug=SLUG)

    if not config or not workspace_matches_profile(profile, config["synthetic"]):
        fail(503, "competition.registration_not_configured")

    return config


async def registration_open(session, config):
    now = (
        await session.execute(
            text("SELECT clock_timestamp()")
        )
    ).scalar_one()

    return intake_open(config.get("applications_enabled"), config["status"],
                       config["applications_open_at"], config["applications_close_at"], now)


async def current_rules(session, config):
    """Resolve the exact active, presentable archived rules revision."""

    revision_id = config["active_rules_revision_id"]

    if not revision_id:
        return None

    revision = await one(session, """
        SELECT
            id,
            content_type,
            content,
            content_sha256, publication_mode, approval_document_id, document_id, approval_details
        FROM public.competition_rules_revisions
        WHERE id=:rid
          AND competition_id=:cid
          AND revoked_at IS NULL
          AND effective_at<=clock_timestamp()
    """,
        rid=revision_id,
        cid=config["id"],
    )

    if revision is None or not registration_revision_allowed(revision, synthetic=config["synthetic"]):
        return None

    if revision["content_type"] != "text/plain":
        return None

    try:
        content = bytes(revision["content"])

        if not 1 <= len(content) <= 262144:
            return None

        decoded = content.decode("utf-8")

    except (UnicodeError, TypeError, ValueError):
        return None

    if not decoded.strip() or "\x00" in decoded:
        return None

    digest = sha256(content).hexdigest()

    if digest != revision["content_sha256"]:
        fail(409, "competition.rules_integrity_error")

    return RulesDocument(
        reference=str(revision["id"]),
        content=content,
    )


async def current_documents(session, config, rules):
    if (
        not isinstance(rules, RulesDocument)
        or not rules.content
        or not rules.reference
        or len(rules.reference) > 512
    ):
        return None

    consent_id = config["active_registration_consent_revision_id"]

    if not consent_id:
        return None

    consent = await one(session, """
        SELECT id, content, content_sha256, content_type, publication_mode, approval_document_id, document_id, approval_details
        FROM public.competition_consent_revisions
        WHERE id=:revision_id
          AND competition_id=:cid
          AND revoked_at IS NULL
          AND effective_at<=clock_timestamp()
    """, revision_id=consent_id, cid=config["id"])

    if not consent or not registration_revision_allowed(consent, synthetic=config["synthetic"]):
        return None

    if consent["content_type"] != "text/plain":
        return None

    try:
        consent_text = bytes(consent["content"]).decode("utf-8")
        rules_text = rules.content.decode("utf-8")
    except (UnicodeError, TypeError, AttributeError):
        return None

    if not consent_text.strip() or not rules_text.strip():
        return None

    digest = sha256(bytes(consent["content"])).hexdigest()

    if digest != consent["content_sha256"]:
        fail(409, "competition.consent_integrity_error")

    return AcceptedDocuments(
        consent_revision_id=str(consent["id"]),
        consent_sha256=digest,
        rules_reference=rules.reference,
        rules_sha256=rules.digest,
    )


def validate_requested_role(role):
    if role not in (PARTICIPANT, EXPERT):
        fail(422, "competition.registration_invalid_role")
    return role


async def request_registration_membership(workspace, role, key):
    # Only called from the verified contest-registration transaction.
    validate_requested_role(role)
    if role == EXPERT:
        return await workspace.request_expert_registration(key)
    return await workspace.request_membership(PARTICIPANT, key)


async def prepare_registration(
    session,
    *,
    last_name,
    first_name,
    middle_name,
    email,
    phone,
    municipality,
    organization_name,
    position,
    accepted_rules,
    accepted_personal_data,
    accepted_documents: AcceptedDocuments,
    requested_role: str = PARTICIPANT,
):
    """Prepare a new account and its registration intent atomically."""

    requested_role = validate_requested_role(requested_role)

    if not settings.public_registration_enabled:
        fail(503, "competition.registration_unavailable")

    if accepted_rules is not True or accepted_personal_data is not True:
        fail(422, "competition.registration_consent_required")

    config = await registration_context(session)

    if not await registration_open(session, config):
        fail(409, "competition.registration_closed")

    documents = await current_documents(
        session,
        config,
        await current_rules(session, config),
    )

    if documents is None:
        fail(409, "competition.registration_documents_unavailable")

    if documents != accepted_documents:
        fail(409, "competition.registration_documents_changed")

    data = normalize_public_registration_data(
        last_name=last_name,
        first_name=first_name,
        middle_name=middle_name,
        email=email,
        phone=phone,
    )

    required_text(data.last_name, 255, "last_name")
    required_text(data.first_name, 255, "first_name")
    required_text(data.full_name, 255, "full_name")
    required_text(data.email, 320, "email")

    if data.middle_name:
        required_text(data.middle_name, 255, "middle_name")

    if data.phone and len(data.phone) > 32:
        fail(422, "competition.registration_invalid_phone")

    municipality = required_text(
        municipality, 255, "municipality"
    )

    organization_name = required_text(
        organization_name, 512, "organization"
    )

    position = required_text(position, 255, "position")

    if not registration_email_allowed(data.email):
        fail(422, "competition.synthetic_email_required")

    existing = (
        await session.execute(
            select(User.id).where(User.email == data.email)
        )
    ).scalar_one_or_none()

    if existing is not None:
        # Never activate or alter an existing account anonymously.
        # The HTTP layer returns its generic registration response.
        return None

    if data.phone:
        phone_owner = (
            await session.execute(
                select(User.id).where(User.phone == data.phone)
            )
        ).scalar_one_or_none()

        if phone_owner is not None:
            return None

    user = User(
        email=data.email,
        phone=data.phone,
        full_name=data.full_name,
        hashed_password=get_password_hash(uuid4().hex),
        is_active=False,
        is_email_verified=False,
        mfa_enabled=False,
    )

    session.add(user)
    await session.flush()

    token = await create_user_password_token(
        session,
        user=user,
        expires_delta=timedelta(hours=settings.public_registration_token_expire_hours),
        purpose=PURPOSE,
        delivery_target_email=user.email,
        invalidate_existing=False,
    )

    intent_id = str(uuid4())

    await session.execute(text("""
        INSERT INTO public.competition_registration_intents (
            id,
            competition_id,
            user_id,
            setup_token_id,
            requested_role,
            last_name,
            first_name,
            middle_name,
            email,
            phone,
            municipality,
            organization_name,
            position,
            consent_revision_id,
            consent_text_sha256,
            rules_document_ref,
            rules_text_sha256,
            accepted_at,
            status
        )
        VALUES (
            :id,
            :cid,
            :uid,
            :token_id,
            :requested_role,
            :last_name,
            :first_name,
            :middle_name,
            :email,
            :phone,
            :municipality,
            :organization_name,
            :position,
            :consent_revision_id,
            :consent_sha256,
            :rules_reference,
            :rules_sha256,
            clock_timestamp(),
            'awaiting_email'
        )
    """), {
        "id": intent_id,
        "cid": config["id"],
        "uid": user.id,
        "token_id": token.record.id,
        "requested_role": requested_role,
        "last_name": data.last_name,
        "first_name": data.first_name,
        "middle_name": data.middle_name,
        "email": data.email,
        "phone": data.phone,
        "municipality": municipality,
        "organization_name": organization_name,
        "position": position,
        "consent_revision_id": documents.consent_revision_id,
        "consent_sha256": documents.consent_sha256,
        "rules_reference": documents.rules_reference,
        "rules_sha256": documents.rules_sha256,
    })

    await session.flush()

    return RegistrationPrepared(
        user=user,
        intent_id=intent_id,
        created_token=token,
    )


async def complete_registration(
    session,
    *,
    raw_token,
    validated_password,
):
    """Consume the exact contest token and submit the admission request."""

    config = await registration_context(session)

    try:
        token_hash = hash_password_token(raw_token)
    except (ValueError, AttributeError):
        fail(400, "competition.invalid_setup_token")

    candidate = (
        await session.execute(
            select(UserPasswordToken.user_id).where(
                UserPasswordToken.token_hash == token_hash,
                UserPasswordToken.purpose == PURPOSE,
            )
        )
    ).scalar_one_or_none()

    if candidate is None:
        fail(400, "competition.invalid_setup_token")

    user = (
        await session.execute(
            select(User)
            .where(User.id == candidate)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    token = (
        await session.execute(
            select(UserPasswordToken)
            .where(
                UserPasswordToken.token_hash == token_hash,
                UserPasswordToken.purpose == PURPOSE,
                UserPasswordToken.user_id == candidate,
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    if (
        user is None
        or token is None
        or not is_user_password_token_record_active(
            token, purpose=PURPOSE
        )
    ):
        fail(400, "competition.invalid_setup_token")

    intent = await one(session, """
        SELECT
            id,
            user_id,
            setup_token_id,
            requested_role,
            email,
            status,
            consent_revision_id,
            consent_text_sha256,
            rules_document_ref,
            rules_text_sha256
        FROM public.competition_registration_intents
        WHERE competition_id=:cid
          AND user_id=:uid
          AND setup_token_id=:token_id
        FOR UPDATE
    """,
        cid=config["id"],
        uid=user.id,
        token_id=token.id,
    )

    if (
        not intent
        or intent["status"] != "awaiting_email"
        or user.is_active
        or user.is_email_verified
        or user.mfa_enabled
        or token.created_by_user_id is not None
        or token.delivery_target_email != user.email
        or intent["email"] != user.email
    ):
        fail(400, "competition.invalid_setup_token")

    requested_role = validate_requested_role(intent["requested_role"])

    accepted = AcceptedDocuments(
        consent_revision_id=str(intent["consent_revision_id"]),
        consent_sha256=intent["consent_text_sha256"],
        rules_reference=intent["rules_document_ref"],
        rules_sha256=intent["rules_text_sha256"],
    )

    current = await current_documents(
        session,
        config,
        await current_rules(session, config),
    )

    if not await registration_open(session, config):
        # Do not consume a valid email token or expire its intent just because
        # the committee paused intake. Resend remains possible after reopening.
        fail(409, "competition.registration_closed")

    if not settings.public_registration_enabled:
        result_status = "cancelled"

    elif current is None or current != accepted:
        result_status = "consent_changed"

    else:
        result_status = "submitted"

    user.hashed_password = get_password_hash(
        validated_password
    )

    user.is_active = True
    user.is_email_verified = True

    await mark_user_password_token_used(
        session, record=token
    )

    from app.services.user_password_tokens import invalidate_all_user_password_tokens
    await invalidate_all_user_password_tokens(session, user_id=user.id)
    await session.flush()

    membership_id = None

    if result_status == "submitted":

        workspace = await Workspace(
            session,
            user.id,
            SLUG,
        ).open(write=True)

        membership = await request_registration_membership(
            workspace,
            requested_role,
            "registration-intent-" + str(intent["id"]),
        )

        if membership.get("state") != "pending":
            fail(409, "competition.registration_membership_conflict")

        membership_id = membership["id"]

    result = await session.execute(text("""
        UPDATE public.competition_registration_intents
        SET
            status=CAST(:status AS varchar),
            membership_id=:membership_id,
            submitted_at=CASE
                WHEN CAST(:status AS varchar)='submitted'
                THEN clock_timestamp()
                ELSE NULL
            END,
            updated_at=clock_timestamp()
        WHERE id=:id
          AND status='awaiting_email'
    """), {
        "id": intent["id"],
        "status": result_status,
        "membership_id": membership_id,
    })

    if result.rowcount != 1:
        fail(409, "competition.registration_state_conflict")

    await session.flush()

    return RegistrationCompleted(
        user=user,
        token_id=str(token.id),
        intent_id=str(intent["id"]),
        status=result_status,
        membership_id=membership_id,
    )

async def submit_existing_registration(
    session,
    *,
    actor_id,
    last_name,
    first_name,
    middle_name,
    phone,
    municipality,
    organization_name,
    position,
    accepted_rules,
    accepted_personal_data,
    accepted_documents: AcceptedDocuments,
    requested_role: str = PARTICIPANT,
):
    """Submit an admission request for the authenticated account.

    actor_id must originate from the trusted authentication dependency.
    Never accept a target user ID or email address from the HTTP payload.

    Preserve account credentials, profile, roles and historical consents.
    The caller owns the transaction and security audit.
    """

    requested_role = validate_requested_role(requested_role)
    config = await registration_context(session)

    user = (
        await session.execute(
            select(User)
            .where(User.id == actor_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    if (
        user is None
        or not user.is_active
        or not user.is_email_verified
    ):
        fail(403, "competition.verified_account_required")

    if not registration_email_allowed(user.email):
        fail(422, "competition.synthetic_email_required")

    existing = await one(session, """
        SELECT id, state, version
        FROM public.competition_memberships
        WHERE competition_id=:cid
          AND user_id=:uid
          AND role_code=:role
    """,
        cid=config["id"],
        uid=user.id,
        role=requested_role,
    )

    if existing is not None:

        # Preserve pending, approved, rejected and revoked requests.
        # This is not permission to reopen or approve a membership.

        return {
            "status": "already_requested",
            "membership_id": str(existing["id"]),
            "membership_state": existing["state"],
            "membership_version": existing["version"],
        }

    if not settings.public_registration_enabled:
        fail(503, "competition.registration_unavailable")

    if not await registration_open(session, config):
        fail(409, "competition.registration_closed")

    if (
        accepted_rules is not True
        or accepted_personal_data is not True
    ):
        fail(422, "competition.registration_consent_required")

    documents = await current_documents(
        session,
        config,
        await current_rules(session, config),
    )

    if documents is None:
        fail(409, "competition.registration_documents_unavailable")

    if documents != accepted_documents:
        fail(409, "competition.registration_documents_changed")

    # Email belongs to the authenticated account.
    # The remaining normalized data are a contest-only snapshot.

    data = normalize_public_registration_data(
        last_name=last_name,
        first_name=first_name,
        middle_name=middle_name,
        email=user.email,
        phone=phone,
    )

    required_text(data.last_name, 255, "last_name")
    required_text(data.first_name, 255, "first_name")
    required_text(data.full_name, 255, "full_name")
    required_text(data.email, 320, "email")

    if data.email != user.email:
        fail(409, "competition.account_email_normalization_conflict")

    if data.middle_name:
        required_text(data.middle_name, 255, "middle_name")

    if data.phone and len(data.phone) > 32:
        fail(422, "competition.registration_invalid_phone")

    municipality = required_text(
        municipality, 255, "municipality"
    )

    organization_name = required_text(
        organization_name, 512, "organization"
    )

    position = required_text(
        position, 255, "position"
    )

    previous = await one(session, """
        SELECT id, status
        FROM public.competition_registration_intents
        WHERE competition_id=:cid
          AND user_id=:uid
          AND status IN ('awaiting_email', 'submitted')
        FOR UPDATE
    """,
        cid=config["id"],
        uid=user.id,
    )

    if previous is not None:

        if previous["status"] == "submitted":
            fail(409, "competition.registration_membership_conflict")

        # An independently activated, verified account may replace
        # an unfinished intent through explicit authenticated consent.
        # Never overwrite the original fields or consent evidence.

        result = await session.execute(text("""
            UPDATE public.competition_registration_intents
            SET status='cancelled',
                updated_at=clock_timestamp()
            WHERE id=:id
              AND status='awaiting_email'
        """), {
            "id": previous["id"],
        })

        if result.rowcount != 1:
            fail(409, "competition.registration_state_conflict")

    accepted_at = (
        await session.execute(
            text("SELECT clock_timestamp()")
        )
    ).scalar_one()

    intent_id = str(uuid4())

    workspace = await Workspace(
        session,
        user.id,
        SLUG,
    ).open(write=True)

    membership = await request_registration_membership(
        workspace,
        requested_role,
        "registration-intent-" + intent_id,
    )

    if membership.get("state") != "pending":
        fail(409, "competition.registration_membership_conflict")

    membership_id = membership["id"]

    # A verified existing account does not need a setup token.
    # The membership request and submitted intent commit together.

    await session.execute(text("""
        INSERT INTO public.competition_registration_intents (
            id,
            competition_id,
            user_id,
            setup_token_id,
            requested_role,
            last_name,
            first_name,
            middle_name,
            email,
            phone,
            municipality,
            organization_name,
            position,
            consent_revision_id,
            consent_text_sha256,
            rules_document_ref,
            rules_text_sha256,
            accepted_at,
            status,
            submitted_at,
            membership_id
        )
        VALUES (
            :id,
            :cid,
            :uid,
            NULL,
            :requested_role,
            :last_name,
            :first_name,
            :middle_name,
            :email,
            :phone,
            :municipality,
            :organization_name,
            :position,
            :consent_revision_id,
            :consent_sha256,
            :rules_reference,
            :rules_sha256,
            :accepted_at,
            'submitted',
            clock_timestamp(),
            :membership_id
        )
    """), {
        "id": intent_id,
        "cid": config["id"],
        "uid": user.id,
        "requested_role": requested_role,
        "last_name": data.last_name,
        "first_name": data.first_name,
        "middle_name": data.middle_name,
        "email": user.email,
        "phone": data.phone,
        "municipality": municipality,
        "organization_name": organization_name,
        "position": position,
        "consent_revision_id": documents.consent_revision_id,
        "consent_sha256": documents.consent_sha256,
        "rules_reference": documents.rules_reference,
        "rules_sha256": documents.rules_sha256,
        "accepted_at": accepted_at,
        "membership_id": membership_id,
    })

    await session.flush()

    return {
        "status": "submitted",
        "intent_id": intent_id,
        "membership_id": str(membership_id),
        "membership_state": "pending",
        "membership_version": membership["version"],
    }
