"""Local contest registration HTTP boundary.

No public token disclosure, anonymous account takeover,
automatic educational role assignment or fake email delivery.
"""

from __future__ import annotations

from datetime import timedelta
from functools import partial

from typing import Literal

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, ConfigDict, Field
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services.competition_registration_local import local_operational_mode, registration_email_allowed
from app.core.redis import get_redis_client
from app.db.session import get_db
from app.models.base import utcnow
from app.models.user import User

from app.schemas.auth import (
    PublicRegistrationRequest,
    PublicRegistrationResendRequest,
    PublicRegistrationAcceptedResponse,
    SetPasswordRequest,
)

from app.services import competition_registration as registration

from app.services.email_delivery import (
    send_public_registration_email,
    is_email_delivery_configured,
)

from app.services.public_registration import (
    PUBLIC_REGISTRATION_ACCEPTED_STATUS,
    PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
    normalize_public_registration_email,
)

from app.services.public_registration_rate_limit import (
    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_EMAIL,
    consume_public_registration_rate_limit,
    consume_public_registration_resend_rate_limit,
    consume_password_setup_rate_limit,
    resolve_public_registration_client_identifier,
)

from app.services.user_password_tokens import (
    build_password_setup_url,
    create_user_password_token,
)

from app.services.password_mail_lifecycle import password_mail_intent, commit_mail_batch, dispatch_mail_batch

from app.api.v1.auth import (
    _request_ip,
    _request_user_agent,
    write_audit_event,
)


router = APIRouter(
    prefix="/competition-registration",
    tags=["competition-registration"],
)


class RegistrationRequest(PublicRegistrationRequest):
    requested_role: Literal["competition_participant", "competition_expert"] = "competition_participant"
    municipality: str = Field(min_length=1, max_length=255)
    organization_name: str = Field(min_length=1, max_length=512)
    position: str = Field(min_length=1, max_length=255)

    consent_revision_id: str = Field(min_length=1, max_length=128)
    consent_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")
    rules_reference: str = Field(min_length=1, max_length=512)
    rules_sha256: str = Field(pattern=r"^[0-9a-f]{64}$")


class CompletionResponse(BaseModel):
    status: Literal["ok"] = "ok"

    registration_status: Literal[
        "submitted",
        "expired",
        "consent_changed",
        "cancelled",
    ]

    return_to: Literal["/distant-teacher"] = "/distant-teacher"


def accepted_response():
    return PublicRegistrationAcceptedResponse(
        status=PUBLIC_REGISTRATION_ACCEPTED_STATUS,
        message=PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
    )


current_rules = registration.current_rules


def client_identifier(request):
    return resolve_public_registration_client_identifier(
        peer_host=_request_ip(request),
        forwarded_for=request.headers.get("x-forwarded-for"),
    )


async def rate_allowed(redis_client, request, email, *, resend=False):

    consume = (
        consume_public_registration_resend_rate_limit
        if resend
        else consume_public_registration_rate_limit
    )

    prefix = (
        "public_registration_resend"
        if resend
        else "public_registration"
    )

    limits = (
        (
            PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_EMAIL,
            email,
            getattr(settings, prefix + "_rate_limit_email_max_attempts"),
        ),
        (
            PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
            client_identifier(request),
            getattr(settings, prefix + "_rate_limit_client_max_attempts"),
        ),
    )

    try:
        for scope, identifier, limit in limits:

            decision = await consume(
                redis_client,
                scope=scope,
                identifier=identifier,
                limit=limit,
                window_seconds=getattr(
                    settings,
                    prefix + "_rate_limit_window_seconds",
                ),
                secret_key=settings.secret_key,
            )

            if not decision.allowed:
                return False

    except (RedisError, RuntimeError) as error:
        raise HTTPException(
            503, "competition.registration_rate_limit_unavailable"
        ) from error

    return True


async def require_delivery():
    if not is_email_delivery_configured(settings):
        raise HTTPException(
            503, "competition.registration_email_unavailable"
        )


async def _commit_registration_delivery(session, request, user, created_token):
    # Freeze data before committing; the executor never uses ORM objects.
    sender = partial(
        send_public_registration_email,
        recipient=user.email,
        user_email=user.email,
        setup_url=build_password_setup_url(
            settings.public_base_url, created_token.raw_token,
            path="/distant-teacher/set-password",
        ),
        expires_at=created_token.record.expires_at,
    )
    intent = password_mail_intent(
        user=user, created_token=created_token, sender=sender,
        expected_purpose=registration.PURPOSE, required_active=False,
        actor_id=str(user.id), ip_address=_request_ip(request),
        user_agent=_request_user_agent(request),
    )
    return await commit_mail_batch(session, [intent])


@router.get("/status")
async def registration_status(
    session: AsyncSession = Depends(get_db),
):
    config = await registration.registration_context(session)

    rules = await current_rules(session, config)

    docs = await registration.current_documents(
        session, config, rules
    )

    period_open = await registration.registration_open(
        session, config
    )

    blockers = []

    if not settings.public_registration_enabled:
        blockers.append("registration_disabled")

    if not period_open:
        blockers.append("registration_closed")

    if docs is None:
        blockers.append("documents_unavailable")

    if not settings.email_delivery_enabled:
        blockers.append("email_delivery_disabled")

    documents = None

    if docs is not None:

        consent = await registration.one(session, """
            SELECT content, content_type
            FROM public.competition_consent_revisions
            WHERE id=:id AND competition_id=:cid
        """,
            id=docs.consent_revision_id,
            cid=config["id"],
        )

        consent_text = None

        if consent and consent["content_type"].startswith("text/plain"):
            try:
                consent_text = bytes(
                    consent["content"]
                ).decode("utf-8")
            except UnicodeDecodeError:
                pass

        if consent_text is None:
            blockers.append("consent_not_presentable")

        documents = {
            "consent_revision_id": docs.consent_revision_id,
            "consent_sha256": docs.consent_sha256,
            "consent_text": consent_text,
            "rules_reference": docs.rules_reference,
            "rules_sha256": docs.rules_sha256,
            "rules_text": rules.content.decode("utf-8"),
            "test_only": bool(config["synthetic"] and local_operational_mode()),
        }

    return {
        "available": not blockers,
        "synthetic": config["synthetic"],
        "supported_roles": [registration.PARTICIPANT, registration.EXPERT],
        "period_open": period_open,
        "blockers": blockers,
        "documents": documents,
    }


@router.post(
    "/register",
    status_code=202,
    response_model=PublicRegistrationAcceptedResponse,
)
async def register(
    payload: RegistrationRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
):
    email = normalize_public_registration_email(
        payload.email
    )

    if not await rate_allowed(
        redis_client, request, email
    ):
        return accepted_response()

    await require_delivery()


    documents = registration.AcceptedDocuments(
        consent_revision_id=payload.consent_revision_id,
        consent_sha256=payload.consent_sha256,
        rules_reference=payload.rules_reference,
        rules_sha256=payload.rules_sha256,
    )

    try:

        prepared = await registration.prepare_registration(
            session,
            last_name=payload.last_name,
            first_name=payload.first_name,
            middle_name=payload.middle_name,
            email=payload.email,
            phone=payload.phone,
            municipality=payload.municipality,
            organization_name=payload.organization_name,
            position=payload.position,
            accepted_rules=payload.terms_accepted,
            accepted_personal_data=payload.personal_data_consent,
            accepted_documents=documents,
            requested_role=payload.requested_role,
        )

        if prepared is None:
            await session.rollback()
            return accepted_response()

        await write_audit_event(
            session,
            action="competition.registration_prepared",
            request=request,
            actor_user_id=prepared.user.id,
            entity_type="competition_registration_intent",
            entity_id=prepared.intent_id,
            payload={
                "status": "awaiting_email",
                "consent_revision_id": documents.consent_revision_id,
                "rules_sha256": documents.rules_sha256,
            },
        )

        receipt = await _commit_registration_delivery(
            session, request, prepared.user, prepared.created_token
        )

    except IntegrityError:
        await session.rollback()
        return accepted_response()

    except ValueError:
        await session.rollback()
        raise HTTPException(
            422, "competition.registration_invalid_fields"
        ) from None

    await dispatch_mail_batch(session, receipt)

    return accepted_response()


@router.post(
    "/resend",
    status_code=202,
    response_model=PublicRegistrationAcceptedResponse,
)
async def resend(
    payload: PublicRegistrationResendRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
):
    email = normalize_public_registration_email(
        payload.email
    )

    if not await rate_allowed(
        redis_client, request, email, resend=True
    ):
        return accepted_response()

    if not registration_email_allowed(email):
        return accepted_response()

    await require_delivery()

    config = await registration.registration_context(
        session
    )

    if (
        not settings.public_registration_enabled
        or not await registration.registration_open(session, config)
    ):
        raise HTTPException(
            409, "competition.registration_closed"
        )

    docs = await registration.current_documents(
        session,
        config,
        await current_rules(session, config),
    )

    if docs is None:
        raise HTTPException(
            409, "competition.registration_documents_unavailable"
        )

    user = (
        await session.execute(
            select(User)
            .where(User.email == email)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    if (
        user is None
        or user.is_active
        or user.is_email_verified
        or user.mfa_enabled
    ):
        await session.rollback()
        return accepted_response()

    intent = await registration.one(session, """
        SELECT *
        FROM public.competition_registration_intents
        WHERE competition_id=:cid
          AND user_id=:uid
          AND status='awaiting_email'
        FOR UPDATE
    """,
        cid=config["id"],
        uid=user.id,
    )

    if not intent or intent["email"] != user.email:
        await session.rollback()
        return accepted_response()

    previous = registration.AcceptedDocuments(
        consent_revision_id=intent["consent_revision_id"],
        consent_sha256=intent["consent_text_sha256"],
        rules_reference=intent["rules_document_ref"],
        rules_sha256=intent["rules_text_sha256"],
    )

    if previous != docs:
        await session.rollback()
        return accepted_response()

    token = await create_user_password_token(
        session,
        user=user,
        expires_delta=timedelta(hours=settings.public_registration_token_expire_hours),
        purpose=registration.PURPOSE,
        delivery_target_email=user.email,
        invalidate_existing=True,
    )

    result = await session.execute(text("""
        UPDATE public.competition_registration_intents
        SET setup_token_id=:token_id,
            updated_at=clock_timestamp()
        WHERE id=:id
          AND status='awaiting_email'
    """),
        {
            "token_id": token.record.id,
            "id": intent["id"],
        },
    )

    if result.rowcount != 1:
        await session.rollback()
        raise HTTPException(
            409, "competition.registration_state_conflict"
        )

    await write_audit_event(
        session,
        action="competition.registration_token_reissued",
        request=request,
        actor_user_id=user.id,
        entity_type="competition_registration_intent",
        entity_id=intent["id"],
        payload={"status": "awaiting_email"},
    )

    receipt = await _commit_registration_delivery(session, request, user, token)
    await dispatch_mail_batch(session, receipt)

    return accepted_response()


@router.post(
    "/set-password",
    response_model=CompletionResponse,
)
async def set_password(
    payload: SetPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
):
    try:
        decision = await consume_password_setup_rate_limit(
            redis_client,
            scope=PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
            identifier=client_identifier(request),
            limit=settings.password_setup_rate_limit_client_max_attempts,
            window_seconds=settings.password_setup_rate_limit_window_seconds,
            secret_key=settings.secret_key,
        )

    except (RedisError, RuntimeError) as error:
        raise HTTPException(
            503, "competition.password_setup_unavailable"
        ) from error

    if not decision.allowed:
        raise HTTPException(
            429, "competition.password_setup_rate_limited"
        )

    completed = await registration.complete_registration(
        session,
        raw_token=payload.token,
        validated_password=payload.password,
    )

    await write_audit_event(
        session,
        action="competition.registration_completed",
        request=request,
        actor_user_id=completed.user.id,
        entity_type="competition_registration_intent",
        entity_id=completed.intent_id,
        payload={
            "status": completed.status,
            "membership_id": completed.membership_id,
        },
    )

    await session.commit()

    return CompletionResponse(
        registration_status=completed.status,
    )
