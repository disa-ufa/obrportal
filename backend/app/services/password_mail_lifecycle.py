"""Request-local mail dispatch. No SMTP until a confirmed outer commit.

No durable queue or retry guarantee. Eligibility is checked without holding
locks across SMTP; the last-check-to-send race is deliberately not hidden.
"""
from __future__ import annotations

import asyncio

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Callable

from sqlalchemy import select
from app.models.audit_event import AuditEvent
from app.models.user import User
from app.models.user_password_token import UserPasswordToken
from app.models.enrollment import Enrollment
from app.models.learner_profile import LearnerProfile
from app.models.role import Role, UserRole
from app.services.email_delivery import EmailDeliveryResult
from app.services.user_password_tokens import (
    hash_password_token, USER_PASSWORD_TOKEN_PURPOSE_INITIAL_PASSWORD_SETUP,
    USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET,
    USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP,
)


@dataclass(frozen=True)
class MailIntent:
    user_id: str
    email: str
    credential: str = field(repr=False)
    sender: Callable[[], EmailDeliveryResult] = field(repr=False)
    actor_id: str | None = None
    token_id: str | None = None
    token_hash: str | None = field(default=None, repr=False)
    purpose: str | None = None
    expires_at: datetime | None = None
    course_id: str | None = None
    ip_address: str | None = None
    user_agent: str | None = None
    required_learner_role_code: str | None = None
    required_active: bool | None = None
    audit_prefix: str | None = None
    audit_flow: str | None = None


def password_mail_intent(*, user, created_token, sender, actor_id=None,
                         ip_address=None, user_agent=None, expected_purpose=None,
                         required_active=None, audit_prefix=None, audit_flow=None,
                         required_learner_role_code=None):
    if audit_prefix not in {None, "public_registration", "password_recovery"}:
        raise ValueError("mail.audit_prefix_invalid")
    if expected_purpose not in {
        None, USER_PASSWORD_TOKEN_PURPOSE_INITIAL_PASSWORD_SETUP,
        USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET,
        USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP,
    }:
        raise ValueError("mail.expected_purpose_invalid")
    record = created_token.record
    # Bind the ephemeral callback to the persisted hash before any commit.
    if hash_password_token(created_token.raw_token) != record.token_hash:
        raise ValueError("mail.token_binding_invalid")
    return MailIntent(
        user_id=str(user.id), email=user.email, credential=user.hashed_password,
        sender=sender, actor_id=actor_id, token_id=str(record.id),
        token_hash=record.token_hash, purpose=expected_purpose or record.purpose,
        expires_at=record.expires_at, ip_address=ip_address, user_agent=user_agent,
        required_active=required_active, audit_prefix=audit_prefix, audit_flow=audit_flow,
        required_learner_role_code=required_learner_role_code,
    )


@dataclass
class CommittedMailBatch:
    _session: object = field(repr=False)
    _intents: tuple[MailIntent, ...] = field(repr=False)
    _transaction: object = field(repr=False)
    _used: bool = field(default=False, repr=False)


def _clean(session):
    return not (session.new or session.dirty or session.deleted)


def _idle(session):
    return not session.in_transaction() and _clean(session)


async def commit_mail_batch(session, intents):
    """Only a successful commit of this actual outer transaction grants delivery."""
    transaction = session.sync_session.get_transaction()
    if transaction is None or session.in_nested_transaction():
        raise RuntimeError("mail.outer_transaction_required")
    # Keep IntegrityError mapping in existing endpoints; exceptions never grant
    # a receipt, including connection loss with an unknown commit outcome.
    await session.commit()
    if not _idle(session):
        raise RuntimeError("mail.commit_not_confirmed_idle")
    return CommittedMailBatch(session, tuple(intents), transaction)


def _result(intent, status, detail, error=None):
    # Subject and arbitrary transport errors are not copied into persistence.
    return EmailDeliveryResult(status, intent.email, "", detail, error)


async def _eligible(session, intent):
    if not _idle(session):
        raise RuntimeError("mail.transaction_active")
    try:
        user = (await session.execute(
            select(User).where(User.id == intent.user_id)
            .execution_options(populate_existing=True, autoflush=False)
        )).scalar_one_or_none()
        valid = (
            user is not None and str(user.id) == intent.user_id
            and user.email == intent.email
            and user.hashed_password == intent.credential
            and (intent.required_active is None or user.is_active == intent.required_active)
        )
        if intent.token_id is not None:
            token = (await session.execute(
                select(UserPasswordToken).where(
                    UserPasswordToken.id == intent.token_id
                ).execution_options(populate_existing=True, autoflush=False)
            )).scalar_one_or_none()
            valid = valid and (
                token is not None and str(token.user_id) == intent.user_id
                and token.token_hash == intent.token_hash
                and token.purpose == intent.purpose
                and intent.purpose in {
                    USER_PASSWORD_TOKEN_PURPOSE_INITIAL_PASSWORD_SETUP,
                    USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET,
                    USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP,
                }
                and token.delivery_target_email == intent.email
                and token.used_at is None and token.sent_at is None
                and token.expires_at == intent.expires_at
                and token.expires_at > datetime.now(timezone.utc)
                and (intent.purpose != USER_PASSWORD_TOKEN_PURPOSE_PASSWORD_RESET
                     or user.is_active)
            )
        else:
            valid = valid and user.is_active and bool(intent.course_id)
            if valid:
                enrollment = (await session.execute(
                    select(Enrollment.id).where(
                        Enrollment.user_id == intent.user_id,
                        Enrollment.course_id == intent.course_id,
                    ).execution_options(autoflush=False)
                )).scalar_one_or_none()
                valid = enrollment is not None
        if valid and intent.purpose == USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP:
            from app.core.config import settings
            from app.services import competition_registration as registration
            from app.services.competition_registration_local import registration_email_allowed
            valid = (
                settings.public_registration_enabled and not user.is_active
                and not user.is_email_verified and not user.mfa_enabled
                and token.created_by_user_id is None
                and registration_email_allowed(intent.email)
            )
            if valid:
                config = await registration.registration_context(session)
                docs = await registration.current_documents(
                    session, config, await registration.current_rules(session, config)
                )
                pending = await registration.one(session, '''
                    SELECT consent_revision_id, consent_text_sha256,
                           rules_document_ref, rules_text_sha256
                    FROM public.competition_registration_intents
                    WHERE competition_id=:cid AND user_id=:uid
                      AND setup_token_id=:tid AND email=:email
                      AND status='awaiting_email'
                ''', cid=config["id"], uid=intent.user_id,
                    tid=intent.token_id, email=intent.email)
                valid = bool(
                    pending and docs and await registration.registration_open(session, config)
                    and str(pending["consent_revision_id"]) == docs.consent_revision_id
                    and pending["consent_text_sha256"] == docs.consent_sha256
                    and pending["rules_document_ref"] == docs.rules_reference
                    and pending["rules_text_sha256"] == docs.rules_sha256
                )
        if valid and intent.required_learner_role_code is not None:
            # Registration/resend eligibility remains current. Recovery does
            # not require a learner profile or learner membership.
            profile = (await session.execute(
                select(LearnerProfile).where(LearnerProfile.user_id == intent.user_id)
                .execution_options(populate_existing=True, autoflush=False)
            )).scalar_one_or_none()
            role = (await session.execute(
                select(Role).where(Role.code == intent.required_learner_role_code)
                .execution_options(populate_existing=True, autoflush=False)
            )).scalar_one_or_none()
            valid = profile is not None and role is not None
            if valid:
                membership = (await session.execute(
                    select(UserRole).where(
                        UserRole.user_id == intent.user_id, UserRole.role_id == role.id,
                        UserRole.organization_id.is_(None),
                    ).execution_options(populate_existing=True, autoflush=False)
                )).scalar_one_or_none()
                valid = membership is not None
        return bool(valid)
    finally:
        # Even a read starts an SQLAlchemy transaction. Release it before SMTP.
        await session.rollback()


async def _record(session, intent, result, accepted_at):
    if not _idle(session):
        raise RuntimeError("mail.record_transaction_active")
    try:
        # Keep User -> Token ordering. KEY SHARE is only for FK existence;
        # no account lock survives this short result-recording transaction.
        users = {}
        for uid in sorted({intent.user_id, intent.actor_id} - {None}):
            users[uid] = (await session.execute(
                select(User).where(User.id == uid)
                .with_for_update(read=True, key_share=True)
                .execution_options(populate_existing=True)
            )).scalar_one_or_none()
        if users.get(intent.user_id) is None:
            raise RuntimeError("mail.record_subject_missing")
        if accepted_at is not None and intent.token_id is not None:
            token = (await session.execute(
                select(UserPasswordToken).where(UserPasswordToken.id == intent.token_id)
                .with_for_update().execution_options(populate_existing=True)
            )).scalar_one_or_none()
            if token is None or str(token.user_id) != intent.user_id:
                raise RuntimeError("mail.record_token_missing")
            if token.sent_at is None:
                token.sent_at = accepted_at
        audit_state = (
            "cancelled" if result.status == "skipped" and result.error in {
                "delivery_no_longer_eligible", "eligibility_unavailable",
            } else result.status
        )
        session.add(AuditEvent(
            actor_user_id=intent.actor_id if users.get(intent.actor_id) else None,
            action=("competition.registration_email_delivery"
                    if intent.purpose == USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP
                    else intent.audit_prefix + ".email_" + audit_state
                    if intent.audit_prefix else "account_mail." + result.status),
            entity_type="user_password_token" if intent.token_id else "user",
            entity_id=intent.token_id or intent.user_id,
            ip_address=intent.ip_address, user_agent=intent.user_agent,
            payload={
                "user_id": intent.user_id, "delivery_target_email": intent.email,
                "course_id": intent.course_id, "email_delivery_status": result.status,
                "email_delivery_error": result.error,
                "smtp_accepted_at": accepted_at.isoformat() if accepted_at else None,
                **({"delivery_status": result.status, "error_type": result.error}
                   if intent.purpose == USER_PASSWORD_TOKEN_PURPOSE_COMPETITION_SETUP else {}),
                **({
                    "email": intent.email, "flow": intent.audit_flow,
                    "delivery_status": result.status, "error": result.error,
                } if intent.audit_prefix else {}),
            },
        ))
        await session.commit()
        if not _idle(session):
            raise RuntimeError("mail.record_commit_not_idle")
        return result
    except Exception:
        await session.rollback()
        # SMTP acceptance is retained even when its DB recording is uncertain.
        return _result(
            intent, result.status,
            "SMTP acceptance confirmed; recording uncertain; do not retry automatically."
            if accepted_at else
            "Delivery outcome recording uncertain; do not retry automatically.",
            "delivery_recording_uncertain",
        )



async def _send_without_blocking(sender):
    """Wait for one synchronous delivery without blocking the event loop.

    Do not abandon an already submitted SMTP operation on request
    cancellation. Its existing supervisor owns the process deadline.
    Only the caller records the result using its async DB session.
    """
    loop = asyncio.get_running_loop()
    future = loop.run_in_executor(None, sender)
    cancellation = None

    while True:
        try:
            delivered = await asyncio.shield(future)
            return delivered, cancellation

        except asyncio.CancelledError as exc:
            if cancellation is None:
                cancellation = exc

            # Handle cancellation racing with completion, including
            # cancellation of the executor future itself.
            if future.done():
                try:
                    return future.result(), cancellation
                except (Exception, asyncio.CancelledError):
                    return None, cancellation

            # Repeated cancellation must not abandon the sender.
            # Continue waiting for this same future, never resubmit.

        except Exception:
            # Preserve the existing conservative unknown outcome.
            return None, cancellation


async def dispatch_mail_batch(session, batch):
    if batch._session is not session or batch._used or not _idle(session):
        raise RuntimeError("mail.invalid_or_consumed_receipt")
    # A receipt is consumed before any read/send. Failures never auto retry.
    batch._used = True
    results = []
    for intent in batch._intents:
        cancellation = None
        try:
            eligible = await _eligible(session, intent)
        except Exception:
            if session.in_transaction():
                await session.rollback()
            result = _result(intent, "skipped", "Eligibility unavailable; mail not attempted.",
                             "eligibility_unavailable")
        else:
            if not eligible:
                result = _result(intent, "skipped", "Stale delivery cancelled.",
                                 "delivery_no_longer_eligible")
            else:
                if not _idle(session):
                    raise RuntimeError("mail.smtp_transaction_active")
                try:
                    delivered, cancellation = await _send_without_blocking(intent.sender)
                    if delivered is None:
                        raise RuntimeError("mail.sender_outcome_uncertain")
                    # Phase-aware transport codes are authoritative.
                    # Legacy class names are retained for compatible callers.
                    definitive = {
                        "missing_recipient", "SMTPRecipientsRefused",
                        "SMTPSenderRefused", "SMTPDataError",
                        "SMTPAuthenticationError", "SMTPConnectError",
                        "smtp_not_accepted", "smtp_invalid_timeout",
                        "smtp_invalid_message", "smtp_payload_too_large",
                        "smtp_deadline_before_start",
                        "external_recipient_not_authorized", "bridge_generation_not_ready",
                        "bridge_worker_unavailable", "invalid_smtp_tls_configuration",
                    }
                    if (delivered.status == "unknown" and
                            delivered.error in {"smtp_worker_cleanup_uncertain", "bridge_outcome_uncertain"}):
                        result = _result(intent, "unknown",
                                         "Mail outcome uncertain; do not retry automatically.",
                                         delivered.error)
                    elif delivered.status == "failed" and delivered.error not in definitive:
                        result = _result(intent, "unknown", "SMTP outcome uncertain; do not retry automatically.",
                                         "smtp_outcome_uncertain")
                    elif delivered.status in {"sent", "skipped", "failed"}:
                        result = _result(intent, delivered.status,
                                         "SMTP acceptance confirmed." if delivered.sent else
                                         "Mail not attempted." if delivered.status == "skipped" else
                                         "SMTP did not accept delivery.",
                                         None if delivered.sent or delivered.status == "skipped" else
                                         "smtp_delivery_rejected")
                    else:
                        result = _result(intent, "unknown", "SMTP outcome uncertain; do not retry automatically.",
                                         "smtp_outcome_uncertain")
                except Exception:
                    result = _result(intent, "unknown", "SMTP outcome uncertain; do not retry automatically.",
                                     "smtp_outcome_uncertain")
        accepted_at = datetime.now(timezone.utc) if result.sent else None
        result = await _record(session, intent, result, accepted_at)
        results.append(result)
        if cancellation is not None:
            # Record this attempt before propagating cancellation.
            # Remaining intents are not dispatched.
            raise cancellation
    return results
