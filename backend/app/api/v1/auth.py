from __future__ import annotations

from datetime import timedelta
from dataclasses import replace
from functools import partial

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.security import OAuth2PasswordBearer
from redis.asyncio import Redis
from redis.exceptions import RedisError
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.redis import get_redis_client
from app.core.security import create_access_token, decode_access_token, get_password_hash, verify_password
from app.db.session import get_db
from app.models.audit_event import AuditEvent
from app.models.base import utcnow
from app.models.organization import Organization  # noqa: F401
from app.models.role import Role, UserRole
from app.models.user import User
from app.services.email_delivery import (
    send_public_registration_email,
    send_password_reset_email,
    is_email_delivery_configured,
)
from app.services.password_mail_lifecycle import (
    password_mail_intent, commit_mail_batch, dispatch_mail_batch,
)
from app.services.public_registration import (
    PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
    PUBLIC_REGISTRATION_LEARNER_ROLE_CODE,
    PUBLIC_REGISTRATION_ACCEPTED_STATUS,
    normalize_public_registration_data,
    normalize_public_registration_email,
    prepare_public_registration,
    prepare_public_registration_resend,
)
from app.services.public_registration_rate_limit import (
    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_EMAIL,
    consume_public_registration_rate_limit,
    consume_public_registration_resend_rate_limit,
    consume_password_setup_rate_limit,
    resolve_public_registration_client_identifier,
    consume_password_recovery_rate_limit,
    consume_password_reset_rate_limit,
)
from app.services.user_password_tokens import (

    USER_PASSWORD_TOKEN_PURPOSE_INITIAL_PASSWORD_SETUP,
    build_password_setup_url,
    invalidate_all_user_password_tokens,
    has_pending_competition_registration,
    mark_user_password_token_used,
    USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET,
    create_user_password_token,
)
from app.schemas.auth import (
    CurrentUserResponse,
    CurrentUserRole,
    LoginRequest,
    PublicRegistrationAcceptedResponse,
    PublicRegistrationRequest,
    PublicRegistrationResendRequest,
    PublicRegistrationStatusResponse,
    SetPasswordRequest,
    SetPasswordResponse,
    TokenResponse,
    ForgotPasswordAcceptedResponse,
    ForgotPasswordRequest,
    ResetPasswordRequest,
    ResetPasswordResponse,
)


router = APIRouter(prefix="/auth", tags=["auth"])

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/v1/auth/login")


def _request_ip(request: Request) -> str | None:
    if request.client:
        return request.client.host
    return None


def _request_user_agent(request: Request) -> str | None:
    return request.headers.get("user-agent")


async def write_audit_event(
    session: AsyncSession,
    *,
    action: str,
    request: Request,
    actor_user_id: str | None = None,
    entity_type: str | None = None,
    entity_id: str | None = None,
    payload: dict | None = None,
) -> None:
    session.add(
        AuditEvent(
            actor_user_id=actor_user_id,
            action=action,
            entity_type=entity_type,
            entity_id=entity_id,
            ip_address=_request_ip(request),
            user_agent=_request_user_agent(request),
            payload=payload or {},
        )
    )


async def get_user_by_email(session: AsyncSession, email: str) -> User | None:
    result = await session.execute(select(User).where(User.email == email.lower().strip()))
    return result.scalar_one_or_none()


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    session: AsyncSession = Depends(get_db),
) -> User:
    payload = decode_access_token(token)

    if not payload:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user_id = payload.get("sub")

    if not user_id:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    result = await session.execute(
        select(User)
        .where(User.id == user_id)
        .execution_options(populate_existing=True)
    )
    user = result.scalar_one_or_none()

    if not user or not user.is_active:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User is inactive or not found",
            headers={"WWW-Authenticate": "Bearer"},
        )

    from app.core.security import (
        access_token_matches_credentials,
    )

    if not access_token_matches_credentials(
        payload,
        subject=user.id,
        hashed_password=user.hashed_password,
    ):
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication credentials",
            headers={"WWW-Authenticate": "Bearer"},
        )

    return user


async def build_current_user_response(session: AsyncSession, user: User) -> CurrentUserResponse:
    result = await session.execute(
        select(Role.code, Role.name, UserRole.organization_id)
        .join(UserRole, UserRole.role_id == Role.id)
        .where(UserRole.user_id == user.id)
        .order_by(Role.code)
    )

    roles = [
        CurrentUserRole(
            code=row.code,
            name=row.name,
            organization_id=row.organization_id,
        )
        for row in result.all()
    ]

    return CurrentUserResponse(
        id=user.id,
        email=user.email,
        full_name=user.full_name,
        is_active=user.is_active,
        is_email_verified=user.is_email_verified,
        mfa_enabled=user.mfa_enabled,
        roles=roles,
    )


@router.get(
    "/registration-status",
    response_model=PublicRegistrationStatusResponse,
)
async def registration_status() -> PublicRegistrationStatusResponse:
    return PublicRegistrationStatusResponse(
        enabled=settings.public_registration_enabled,
    )

def _send_auth_token_mail(*, flow, email, raw_token, expires_at, public_base_url):
    """Only invoked by the owned post-commit capability; no ORM access."""
    recovery = flow in {"recovery", "competition_recovery"}
    url = build_password_setup_url(
        public_base_url, raw_token,
        path=("/distant-teacher/reset-password" if flow == "competition_recovery"
              else "/reset-password" if recovery else "/set-password"),
    )
    if recovery:
        return send_password_reset_email(
            recipient=email, user_email=email, reset_url=url, expires_at=expires_at,
        )
    return send_public_registration_email(
        recipient=email, user_email=email, setup_url=url, expires_at=expires_at,
    )


async def _commit_auth_mail(session, *, user, created_token, flow, request):
    """Snapshot before commit; a failed/unknown commit never grants SMTP."""
    if user is None or created_token is None:
        await session.commit()
        return None
    recovery = flow in {"recovery", "competition_recovery"}
    intent = password_mail_intent(
        user=user, created_token=created_token,
        expected_purpose=(USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET if recovery
                          else USER_PASSWORD_TOKEN_PURPOSE_INITIAL_PASSWORD_SETUP),
        required_active=recovery,
        required_learner_role_code=(None if recovery else PUBLIC_REGISTRATION_LEARNER_ROLE_CODE),
        audit_prefix="password_recovery" if recovery else "public_registration",
        audit_flow=flow, ip_address=_request_ip(request),
        user_agent=_request_user_agent(request),
        sender=partial(
            _send_auth_token_mail, flow=flow, email=user.email,
            raw_token=created_token.raw_token,
            expires_at=created_token.record.expires_at,
            public_base_url=settings.public_base_url,
        ),
    )
    if not recovery:
        await write_audit_event(
            session,
            action="public_registration.token_issued",
            request=request,
            entity_type="user_password_token",
            entity_id=intent.token_id,
            payload={
                "flow": flow,
                "user_id": intent.user_id,
                "purpose": intent.purpose,
            },
        )
    return await commit_mail_batch(session, [intent])


async def _prepare_public_registration_transaction(
    session: AsyncSession,
    *,
    data,
    request: Request,
):
    try:
        await write_audit_event(
            session,
            action="public_registration.requested",
            request=request,
            entity_type="user",
            payload={"email": data.email},
        )

        prepared = await prepare_public_registration(
            session,
            data=data,
        )
        entity_id = (
            prepared.user.id
            if prepared.user is not None
            else None
        )

        await write_audit_event(
            session,
            action=f"public_registration.{prepared.outcome}",
            request=request,
            entity_type="user",
            entity_id=entity_id,
            payload={"email": data.email},
        )
        receipt = await _commit_auth_mail(
            session, user=prepared.user, created_token=prepared.created_token,
            flow="registration", request=request,
        )
        return replace(prepared, delivery_receipt=receipt)
    except IntegrityError:
        await session.rollback()

        await write_audit_event(
            session,
            action="public_registration.identity_conflict",
            request=request,
            entity_type="user",
            payload={
                "email": data.email,
                "reason": "concurrent_integrity_conflict",
            },
        )
        await session.commit()

        return None


@router.post(
    "/register",
    response_model=PublicRegistrationAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def register(
    payload: PublicRegistrationRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
) -> PublicRegistrationAcceptedResponse:
    if not settings.public_registration_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Public registration is temporarily unavailable."
            ),
        )
    normalized_data = normalize_public_registration_data(
        last_name=payload.last_name,
        first_name=payload.first_name,
        middle_name=payload.middle_name,
        email=payload.email,
        phone=payload.phone,
    )
    client_identifier = (
        resolve_public_registration_client_identifier(
            peer_host=_request_ip(request),
            forwarded_for=request.headers.get(
                "x-forwarded-for"
            ),
        )
    )

    try:
        email_rate_limit = (
            await consume_public_registration_rate_limit(
                redis_client,
                scope=(
                    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_EMAIL
                ),
                identifier=normalized_data.email,
                limit=(
                    settings
                    .public_registration_rate_limit_email_max_attempts
                ),
                window_seconds=(
                    settings
                    .public_registration_rate_limit_window_seconds
                ),
                secret_key=settings.secret_key,
            )
        )

        if not email_rate_limit.allowed:
            await write_audit_event(
                session,
                action="public_registration.rate_limited",
                request=request,
                entity_type="user",
                payload={
                    "flow": "registration",
                    "scope": (
                        PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_EMAIL
                    ),
                    "retry_after_seconds": (
                        email_rate_limit.retry_after_seconds
                    ),
                },
            )
            await session.commit()

            return PublicRegistrationAcceptedResponse(
                status=PUBLIC_REGISTRATION_ACCEPTED_STATUS,
                message=PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
            )

        client_rate_limit = (
            await consume_public_registration_rate_limit(
                redis_client,
                scope=(
                    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT
                ),
                identifier=client_identifier,
                limit=(
                    settings
                    .public_registration_rate_limit_client_max_attempts
                ),
                window_seconds=(
                    settings
                    .public_registration_rate_limit_window_seconds
                ),
                secret_key=settings.secret_key,
            )
        )

        if not client_rate_limit.allowed:
            await write_audit_event(
                session,
                action="public_registration.rate_limited",
                request=request,
                entity_type="user",
                payload={
                    "flow": "registration",
                    "scope": (
                        PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT
                    ),
                    "retry_after_seconds": (
                        client_rate_limit.retry_after_seconds
                    ),
                },
            )
            await session.commit()

            return PublicRegistrationAcceptedResponse(
                status=PUBLIC_REGISTRATION_ACCEPTED_STATUS,
                message=PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
            )
    except HTTPException:
        raise
    except (RedisError, RuntimeError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Public registration is temporarily unavailable."
            ),
        ) from error
    prepared = await _prepare_public_registration_transaction(
        session,
        data=normalized_data,
        request=request,
    )

    if prepared is None:
        return PublicRegistrationAcceptedResponse(
            status=PUBLIC_REGISTRATION_ACCEPTED_STATUS,
            message=PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
        )

    if prepared.delivery_receipt is not None:
        await dispatch_mail_batch(session, prepared.delivery_receipt)

    return PublicRegistrationAcceptedResponse(
        status=PUBLIC_REGISTRATION_ACCEPTED_STATUS,
        message=PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
    )

@router.post(
    "/resend-registration",
    response_model=PublicRegistrationAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def resend_registration(
    payload: PublicRegistrationResendRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
) -> PublicRegistrationAcceptedResponse:
    if not settings.public_registration_enabled:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Public registration is temporarily unavailable."
            ),
        )

    normalized_email = (
        normalize_public_registration_email(
            str(payload.email)
        )
    )
    client_identifier = (
        resolve_public_registration_client_identifier(
            peer_host=_request_ip(request),
            forwarded_for=request.headers.get(
                "x-forwarded-for"
            ),
        )
    )

    await write_audit_event(
        session,
        action="public_registration.resend_requested",
        request=request,
        entity_type="user",
        payload={
            "email": normalized_email,
        },
    )
    await session.commit()

    rate_limit_checks = (
        (
            PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_EMAIL,
            normalized_email,
            settings.public_registration_resend_rate_limit_email_max_attempts,
        ),
        (
            PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
            client_identifier,
            settings.public_registration_resend_rate_limit_client_max_attempts,
        ),
    )

    try:
        for (
            rate_limit_scope,
            rate_limit_identifier,
            rate_limit_max_attempts,
        ) in rate_limit_checks:
            decision = (
                await consume_public_registration_resend_rate_limit(
                    redis_client,
                    scope=rate_limit_scope,
                    identifier=rate_limit_identifier,
                    limit=rate_limit_max_attempts,
                    window_seconds=(
                        settings
                        .public_registration_resend_rate_limit_window_seconds
                    ),
                    secret_key=settings.secret_key,
                )
            )

            if not decision.allowed:
                await write_audit_event(
                    session,
                    action="public_registration.rate_limited",
                    request=request,
                    entity_type="user",
                    payload={
                        "email": normalized_email,
                        "flow": "resend",
                        "scope": rate_limit_scope,
                        "retry_after_seconds": (
                            decision.retry_after_seconds
                        ),
                    },
                )
                await session.commit()

                return PublicRegistrationAcceptedResponse(
                    status=(
                        PUBLIC_REGISTRATION_ACCEPTED_STATUS
                    ),
                    message=(
                        PUBLIC_REGISTRATION_ACCEPTED_MESSAGE
                    ),
                )
    except (RedisError, RuntimeError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Public registration is temporarily unavailable."
            ),
        ) from error

    prepared = await prepare_public_registration_resend(
        session,
        email=normalized_email,
    )
    receipt = await _commit_auth_mail(
        session, user=prepared.user, created_token=prepared.created_token,
        flow="resend", request=request,
    )
    if receipt is not None:
        await dispatch_mail_batch(session, receipt)

    return PublicRegistrationAcceptedResponse(
        status=PUBLIC_REGISTRATION_ACCEPTED_STATUS,
        message=PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
    )


@router.post(
    "/forgot-password",
    response_model=ForgotPasswordAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
) -> ForgotPasswordAcceptedResponse:
    return await _forgot_password_common(
        payload,
        request,
        session,
        redis_client,
        competition=False,
    )


@router.post(
    "/competition-registration/forgot-password",
    response_model=ForgotPasswordAcceptedResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def competition_forgot_password(
    payload: ForgotPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
) -> ForgotPasswordAcceptedResponse:

    if not is_email_delivery_configured(settings):
        raise HTTPException(503, "Password recovery is temporarily unavailable.")

    return await _forgot_password_common(
        payload,
        request,
        session,
        redis_client,
        competition=True,
    )


async def _forgot_password_common(
    payload: ForgotPasswordRequest,
    request: Request,
    session: AsyncSession,
    redis_client: Redis,
    *,
    competition: bool,
) -> ForgotPasswordAcceptedResponse:
    normalized_email = payload.email.lower().strip()
    client_identifier = (
        resolve_public_registration_client_identifier(
            peer_host=_request_ip(request),
            forwarded_for=request.headers.get(
                "x-forwarded-for"
            ),
        )
    )

    try:
        email_rate_limit = (
            await consume_password_recovery_rate_limit(
                redis_client,
                scope=(
                    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_EMAIL
                ),
                identifier=normalized_email,
                limit=(
                    settings
                    .password_recovery_rate_limit_email_max_attempts
                ),
                window_seconds=(
                    settings
                    .password_recovery_rate_limit_window_seconds
                ),
                secret_key=settings.secret_key,
            )
        )

        if not email_rate_limit.allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "Too many password recovery attempts. "
                    "Please try again later."
                ),
                headers={
                    "Retry-After": str(
                        email_rate_limit.retry_after_seconds
                    )
                },
            )

        client_rate_limit = (
            await consume_password_recovery_rate_limit(
                redis_client,
                scope=(
                    PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT
                ),
                identifier=client_identifier,
                limit=(
                    settings
                    .password_recovery_rate_limit_client_max_attempts
                ),
                window_seconds=(
                    settings
                    .password_recovery_rate_limit_window_seconds
                ),
                secret_key=settings.secret_key,
            )
        )

        if not client_rate_limit.allowed:
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                detail=(
                    "Too many password recovery attempts. "
                    "Please try again later."
                ),
                headers={
                    "Retry-After": str(
                        client_rate_limit.retry_after_seconds
                    )
                },
            )
    except HTTPException:
        raise
    except (RedisError, RuntimeError) as error:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=(
                "Password recovery is temporarily unavailable."
            ),
        ) from error

    if competition:
        from app.services import competition_registration
        await competition_registration.registration_context(session)

    await write_audit_event(
        session,
        action="password_recovery.requested",
        request=request,
        entity_type="user",
        payload={"email": normalized_email},
    )

    from app.services.competition_registration_local import registration_email_allowed
    user = None
    if not competition or registration_email_allowed(normalized_email):
        user = await get_user_by_email(session, normalized_email)
    created_token = None

    if user is not None:
        observed_email = user.email
        user = (
            await session.execute(
                select(User)
                .where(User.id == user.id, User.email == observed_email)
                .with_for_update()
                .execution_options(populate_existing=True)
            )
        ).scalar_one_or_none()

    if user is not None and user.is_active:
        created_token = await create_user_password_token(
            session,
            user=user,
            expires_delta=timedelta(minutes=settings.password_recovery_token_expire_minutes),
            purpose=(
                USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET
            ),
            delivery_target_email=user.email,
        )

        await write_audit_event(
            session,
            action="password_recovery.accepted",
            request=request,
            entity_type="user",
            entity_id=user.id,
            payload={"email": normalized_email},
        )
    else:
        await write_audit_event(
            session,
            action="password_recovery.accepted",
            request=request,
            entity_type="user",
            payload={"email": normalized_email},
        )

    receipt = await _commit_auth_mail(
        session, user=user, created_token=created_token,
        flow="competition_recovery" if competition else "recovery", request=request,
    )
    if receipt is not None:
        await dispatch_mail_batch(session, receipt)

    return ForgotPasswordAcceptedResponse(
        status="accepted",
        message=(
            "Если учетная запись существует, инструкции "
            "по восстановлению пароля отправлены "
            "на указанный адрес."
        ),
    )


async def _lock_password_reset_subject(
    session: AsyncSession,
    raw_token: str,
    *,
    purpose: str = USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET,
):
    """Lock account first, then revalidate and lock its reset token."""

    from app.models.user_password_token import UserPasswordToken

    from app.services.user_password_tokens import (
        hash_password_token,
        is_user_password_token_record_active,
    )

    try:
        digest = hash_password_token(raw_token)
    except ValueError:
        return None, None

    # This first lookup deliberately does not lock the token.
    # Issuance and consumption must use the same lock order.

    user_id = (
        await session.execute(
            select(UserPasswordToken.user_id)
            .where(
                UserPasswordToken.token_hash == digest,
                UserPasswordToken.purpose == purpose,
                UserPasswordToken.used_at.is_(None),
                UserPasswordToken.expires_at > utcnow(),
            )
        )
    ).scalar_one_or_none()

    if user_id is None:
        return None, None

    user = (
        await session.execute(
            select(User)
            .where(User.id == user_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    if user is None:
        return None, None

    token_record = (
        await session.execute(
            select(UserPasswordToken)
            .where(
                UserPasswordToken.token_hash == digest,
                UserPasswordToken.user_id == user_id,
                UserPasswordToken.purpose == purpose,
                UserPasswordToken.used_at.is_(None),
                UserPasswordToken.expires_at > utcnow(),
            )
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()

    # Check again using a fresh timestamp after lock acquisition.

    if (
        token_record is None
        or not is_user_password_token_record_active(
            token_record,
            purpose=purpose,
            now=utcnow(),
        )
        or token_record.delivery_target_email != user.email
    ):
        return None, None

    return user, token_record


@router.post(
    "/reset-password",
    response_model=ResetPasswordResponse,
)
async def reset_password(
    payload: ResetPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
) -> ResetPasswordResponse:
    identifier = resolve_public_registration_client_identifier(
        peer_host=_request_ip(request),
        forwarded_for=request.headers.get("x-forwarded-for"),
    )
    try:
        decision = await consume_password_reset_rate_limit(
            redis_client,
            scope=PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
            identifier=identifier,
            limit=settings.password_setup_rate_limit_client_max_attempts,
            window_seconds=settings.password_setup_rate_limit_window_seconds,
            secret_key=settings.secret_key,
        )
    except (RedisError, RuntimeError) as error:
        raise HTTPException(503, "Password recovery is temporarily unavailable.") from error
    if not decision.allowed:
        raise HTTPException(429, "Too many password recovery attempts.",
                            headers={"Retry-After": str(decision.retry_after_seconds)})
    user, token_record = await _lock_password_reset_subject(
        session,
        payload.token,
    )

    if token_record is None:
        await write_audit_event(
            session,
            action="password_recovery.reset_failed",
            request=request,
            entity_type="user_password_token",
            payload={
                "reason": "invalid_or_expired_token"
            },
        )
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Недействительная или просроченная "
                "ссылка восстановления пароля."
            ),
        )

    if user is None or not user.is_active:
        await write_audit_event(
            session,
            action="password_recovery.reset_failed",
            request=request,
            entity_type="user_password_token",
            entity_id=token_record.id,
            payload={
                "reason": "user_not_found_or_inactive"
            },
        )
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Недействительная или просроченная "
                "ссылка восстановления пароля."
            ),
        )

    user.hashed_password = get_password_hash(
        payload.password
    )

    await mark_user_password_token_used(
        session,
        record=token_record,
    )

    await invalidate_all_user_password_tokens(session, user_id=user.id)

    await write_audit_event(
        session,
        action="password_recovery.reset_success",
        request=request,
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        payload={
            "email": user.email,
            "purpose": token_record.purpose,
        },
    )
    await session.commit()

    return ResetPasswordResponse(status="ok")


@router.post("/set-password", response_model=SetPasswordResponse)
async def set_password(
    payload: SetPasswordRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
    redis_client: Redis = Depends(get_redis_client),
) -> SetPasswordResponse:
    user, token_record = await _lock_password_reset_subject(
        session,
        payload.token,
        purpose=USER_PASSWORD_TOKEN_PURPOSE_INITIAL_PASSWORD_SETUP,
    )

    if user is not None and token_record is not None:
        if await has_pending_competition_registration(session, user_id=user.id):
            token_record = None

    if token_record is None:
        client_identifier = (
            resolve_public_registration_client_identifier(
                peer_host=_request_ip(request),
                forwarded_for=request.headers.get(
                    "x-forwarded-for"
                ),
            )
        )

        try:
            decision = await consume_password_setup_rate_limit(
                redis_client,
                scope=PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT,
                identifier=client_identifier,
                limit=(
                    settings
                    .password_setup_rate_limit_client_max_attempts
                ),
                window_seconds=(
                    settings
                    .password_setup_rate_limit_window_seconds
                ),
                secret_key=settings.secret_key,
            )
        except (RedisError, RuntimeError) as error:
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail=(
                    "Password setup is temporarily unavailable."
                ),
            ) from error

        if not decision.allowed:
            await write_audit_event(
                session,
                action="public_registration.rate_limited",
                request=request,
                entity_type="user_password_token",
                payload={
                    "flow": "password_setup",
                    "scope": (
                        PUBLIC_REGISTRATION_RATE_LIMIT_SCOPE_CLIENT
                    ),
                    "retry_after_seconds": (
                        decision.retry_after_seconds
                    ),
                },
            )
            await session.commit()

            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=(
                    "Invalid or expired password setup token"
                ),
            )

        await write_audit_event(
            session,
            action="password_setup_failed",
            request=request,
            entity_type="user_password_token",
            payload={
                "reason": "invalid_or_expired_token"
            },
        )
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password setup token",
        )

    if user is None:
        await write_audit_event(
            session,
            action="password_setup_failed",
            request=request,
            entity_type="user_password_token",
            entity_id=token_record.id,
            payload={"reason": "user_not_found"},
        )
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Invalid or expired password setup token",
        )

    user.hashed_password = get_password_hash(payload.password)
    user.is_active = True
    user.is_email_verified = True

    await mark_user_password_token_used(session, record=token_record)
    await invalidate_all_user_password_tokens(session, user_id=user.id)

    await write_audit_event(
        session,
        action="password_setup_success",
        request=request,
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        payload={
            "email": user.email,
            "purpose": token_record.purpose,
        },
    )

    registration_origin_result = await session.execute(
        select(AuditEvent.id)
        .where(
            AuditEvent.entity_type
            == "user_password_token",
            AuditEvent.entity_id == token_record.id,
            AuditEvent.action.in_(
                (
                    "public_registration.token_issued",
                    "public_registration.email_sent",
                    "public_registration.email_failed",
                    "public_registration.email_unknown",
                    "public_registration.email_cancelled",
                )
            ),
        )
        .limit(1)
    )
    registration_origin_event_id = (
        registration_origin_result.scalar_one_or_none()
    )

    if registration_origin_event_id is not None:
        await write_audit_event(
            session,
            action="public_registration.completed",
            request=request,
            actor_user_id=user.id,
            entity_type="user",
            entity_id=user.id,
            payload={
                "email": user.email,
                "purpose": token_record.purpose,
                "setup_token_id": token_record.id,
            },
        )

    await session.commit()

    return SetPasswordResponse(
        status="ok",
        user_id=user.id,
        email=user.email,
    )


@router.post("/login", response_model=TokenResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    session: AsyncSession = Depends(get_db),
) -> TokenResponse:
    user = await get_user_by_email(session, payload.email)

    if not user or not verify_password(payload.password, user.hashed_password):
        await write_audit_event(
            session,
            action="login_failed",
            request=request,
            entity_type="user",
            payload={"email": payload.email, "reason": "invalid_credentials"},
        )
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid email or password",
        )

    if not user.is_active:
        await write_audit_event(
            session,
            action="login_failed",
            request=request,
            actor_user_id=user.id,
            entity_type="user",
            entity_id=user.id,
            payload={"email": user.email, "reason": "inactive_user"},
        )
        await session.commit()

        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="User is inactive",
        )

    access_token = create_access_token(
        subject=user.id,
        expires_delta=timedelta(minutes=settings.access_token_expire_minutes),
        hashed_password=user.hashed_password,
    )

    await write_audit_event(
        session,
        action="login_success",
        request=request,
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        payload={"email": user.email},
    )
    await session.commit()

    return TokenResponse(access_token=access_token)


@router.get("/me", response_model=CurrentUserResponse)
async def me(
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> CurrentUserResponse:
    return await build_current_user_response(session, current_user)


from app.schemas.auth import OwnPermissionsResponse


@router.get("/me/permissions", response_model=OwnPermissionsResponse)
async def own_permissions(
    request: Request,
    response: Response,
    current_user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db),
) -> dict:
    # Local import avoids auth <-> rbac's existing dependency cycle.
    from app.api.v1.rbac import get_user_permission_codes

    if request.query_params:
        raise HTTPException(status_code=422, detail="This endpoint accepts no query parameters")
    codes = await get_user_permission_codes(current_user, session)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Vary"] = "Authorization"
    return {"mintrud": {"read": "mintrud.read" in codes, "write": "mintrud.write" in codes}}


# Dedicated contest HTTP boundary; auth dependencies are already defined.
from app.api.v1.competition_registration import router as competition_registration_router

router.include_router(competition_registration_router)
