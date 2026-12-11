"""Offline orchestration tests; FakeSession is the DB I/O boundary, not PostgreSQL."""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
import inspect
import json

import pytest
from fastapi import HTTPException
from starlette.requests import Request
from sqlalchemy.sql.dml import Update

from app.api.v1 import admin, rbac
from app.models.user import User
from app.models.user_password_token import UserPasswordToken
from app.models.audit_event import AuditEvent
from app.models.enrollment import Enrollment
from app.models.course import Course
from app.models.import_batch import ImportBatch, ImportRow
from app.services.email_delivery import EmailDeliveryResult
from app.services import password_mail_lifecycle as mail
from app.services.user_password_tokens import CreatedUserPasswordToken, hash_password_token
from app.services.learner_import_batches import (
    LearnerImportApplyResult, LearnerImportInvitationCandidate,
    LearnerImportCourseNotificationCandidate,
)

NOW = datetime.now(timezone.utc)
RAW = "synthetic-request-only-token"
CREDENTIAL = "synthetic-credential-hash"


class Row:
    def __init__(self, value=None, rows=()):
        self.value, self.rows = value, rows

    def scalar_one_or_none(self):
        return self.value

    def scalar(self):
        return self.value

    def scalar_one(self):
        return self.value

    def scalars(self):
        return self

    def all(self):
        return self.rows


class FakeSession:
    """Models I/O ordering only; does not emulate SQL isolation/locks/expiration."""
    def __init__(self, user=None, token=None):
        # AsyncSession exposes its synchronous transaction boundary separately.
        self.sync_session = self
        self.pending_competition_registration = False
        self.users = {}
        if user is not None:
            self.users[user.id] = user
        self.tokens = {}
        if token is not None:
            self.tokens[token.id] = token
        self.new, self.dirty, self.deleted = set(), set(), set()
        self.active = True
        self.nested = False
        self.events = []
        self.audits = []
        self.committed_audits = []
        self.commits = 0
        self.fail_commit = None
        self.fail_commit_error = ConnectionError
        self.batch = None
        self.enrollment = "enrollment"
        self.transaction = object()

    def in_transaction(self):
        return self.active

    def in_nested_transaction(self):
        return self.nested

    def get_transaction(self):
        return self.transaction if self.active else None

    async def execute(self, stmt, parameters=None):
        if parameters is not None:
            assert "FROM public.competition_registration_intents" in str(stmt)
            assert set(parameters) == {"uid"}
            self.active = True
            return Row(self.pending_competition_registration)
        self.active = True
        self.events.append("read")
        if isinstance(stmt, Update):
            params = stmt.compile().params
            for token in self.tokens.values():
                if token.user_id == params["user_id_1"] and token.purpose == params["purpose_1"]:
                    token.used_at = params["used_at"]
            return Row()
        entity = stmt.column_descriptions[0].get("entity")
        params = stmt.compile().params
        if entity is User:
            return Row(self.users.get(params.get("id_1")))
        if entity is UserPasswordToken:
            return Row(self.tokens.get(params.get("id_1")))
        if entity is Enrollment:
            return Row(self.enrollment)
        if entity is ImportBatch:
            return Row(self.batch)
        return Row(rows=())

    async def get(self, model, key):
        self.active = True
        if model is User:
            return self.users.get(key)
        if model is Course:
            return SimpleNamespace(title="Synthetic course")
        return None

    def add(self, obj):
        self.active = True
        self.new.add(obj)
        if isinstance(obj, UserPasswordToken):
            if obj.id is None:
                obj.id = str(uuid4())
            self.tokens[obj.id] = obj
        if isinstance(obj, AuditEvent):
            self.audits.append(obj)

    async def flush(self):
        self.events.append("flush")

    async def commit(self):
        self.commits += 1
        self.events.append("commit_attempt")
        if self.commits == self.fail_commit:
            raise self.fail_commit_error("synthetic commit outcome")
        self.events.append("commit")
        self.committed_audits = list(self.audits)
        self.active = False
        self.new.clear()

    async def rollback(self):
        self.events.append("rollback")
        self.active = False
        self.new.clear()


def user(uid="subject", *, active=False):
    return User(id=uid, email=uid + "@example.invalid", hashed_password=CREDENTIAL,
                is_active=active, full_name="Synthetic Subject")


def token_for(subject):
    return UserPasswordToken(
        id="token", user_id=subject.id, token_hash=hash_password_token(RAW),
        purpose="initial_password_setup", expires_at=NOW + timedelta(days=1),
        used_at=None, sent_at=None, delivery_target_email=subject.email,
    )


def setup(status="sent", error=None):
    subject = user()
    token = token_for(subject)
    session = FakeSession(subject, token)
    sends = []

    def send():
        assert not session.in_transaction()
        assert "commit" in session.events
        session.events.append("smtp")
        sends.append(subject.email)
        return EmailDeliveryResult(status, subject.email, "Synthetic", error=error)

    intent = mail.password_mail_intent(
        user=subject, created_token=CreatedUserPasswordToken(token, RAW), sender=send,
    )
    return session, subject, token, intent, sends


async def deliver(session, intent):
    receipt = await mail.commit_mail_batch(session, [intent])
    return (await mail.dispatch_mail_batch(session, receipt))[0]


@pytest.mark.asyncio
async def test_commit_and_read_release_precede_smtp_and_result_commit():
    session, _, token, intent, sends = setup()
    result = await deliver(session, intent)
    assert result.sent and len(sends) == 1 and token.sent_at is not None
    assert session.events.index("commit") < session.events.index("rollback") < session.events.index("smtp")
    assert session.commits == 2 and not session.in_transaction()
    assert session.committed_audits[-1].payload["smtp_accepted_at"] is not None


@pytest.mark.asyncio
async def test_rollback_cannot_grant_delivery():
    session, _, _, intent, sends = setup()
    await session.rollback()
    with pytest.raises(RuntimeError, match="outer_transaction_required"):
        await mail.commit_mail_batch(session, [intent])
    assert sends == []


@pytest.mark.asyncio
@pytest.mark.parametrize("error", [RuntimeError, ConnectionError, TimeoutError])
async def test_failed_or_unknown_commit_never_sends(error):
    session, _, _, intent, sends = setup()
    session.fail_commit, session.fail_commit_error = 1, error
    with pytest.raises(error):
        await deliver(session, intent)
    assert sends == []


@pytest.mark.asyncio
async def test_definitive_smtp_failure_retains_account_commit():
    session, _, token, intent, sends = setup("failed", "SMTPDataError")
    result = await deliver(session, intent)
    assert result.status == "failed" and session.commits == 2 and token.sent_at is None
    assert session.events.index("commit") < session.events.index("smtp") and len(sends) == 1


@pytest.mark.asyncio
async def test_uncertain_smtp_receipt_is_single_use():
    session, _, token, intent, sends = setup("failed", "SMTPServerDisconnected")
    receipt = await mail.commit_mail_batch(session, [intent])
    result, = await mail.dispatch_mail_batch(session, receipt)
    assert result.status == "unknown" and not result.sent and token.sent_at is None
    with pytest.raises(RuntimeError, match="consumed_receipt"):
        await mail.dispatch_mail_batch(session, receipt)
    assert len(sends) == 1


@pytest.mark.asyncio
async def test_accepted_recording_failure_keeps_acceptance_without_resend():
    session, _, _, intent, sends = setup()
    session.fail_commit = 2
    result = await deliver(session, intent)
    assert result.sent and result.error == "delivery_recording_uncertain"
    assert "acceptance confirmed" in result.detail and len(sends) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("change", [
    "missing_user", "missing_token", "hash", "email", "target_email", "expired",
    "used", "purpose", "credential", "already_sent", "user_identity",
])
async def test_stale_delivery_is_cancelled(change):
    session, subject, token, intent, sends = setup()
    if change == "missing_user":
        session.users.clear()
    elif change == "missing_token":
        session.tokens.clear()
    elif change == "hash":
        token.token_hash = "changed"
    elif change == "email":
        subject.email = "changed@example.invalid"
    elif change == "target_email":
        token.delivery_target_email = "changed@example.invalid"
    elif change == "expired":
        token.expires_at = NOW - timedelta(seconds=1)
    elif change == "used":
        token.used_at = NOW
    elif change == "purpose":
        token.purpose = "password_reset"
    elif change == "credential":
        subject.hashed_password = "changed"
    elif change == "already_sent":
        token.sent_at = NOW
    elif change == "user_identity":
        token.user_id = "another"
    result = await deliver(session, intent)
    assert result.status == "skipped" and sends == [] and not session.in_transaction()


@pytest.mark.asyncio
async def test_inactive_initial_setup_is_eligible():
    session, subject, _, intent, sends = setup()
    assert not subject.is_active
    assert (await deliver(session, intent)).sent and len(sends) == 1


@pytest.mark.asyncio
async def test_inactive_recovery_is_not_eligible():
    session, subject, token, _, sends = setup()
    token.purpose = "password_reset"
    intent = mail.password_mail_intent(user=subject,
        created_token=CreatedUserPasswordToken(token, RAW),
        sender=lambda: sends.append("forbidden"))
    assert (await deliver(session, intent)).status == "skipped" and sends == []


@pytest.mark.asyncio
async def test_active_mutation_refuses_dispatch_before_smtp():
    session, _, _, intent, sends = setup()
    receipt = await mail.commit_mail_batch(session, [intent])
    session.active = True
    with pytest.raises(RuntimeError, match="receipt"):
        await mail.dispatch_mail_batch(session, receipt)
    assert sends == []


@pytest.mark.asyncio
async def test_sender_exception_does_not_leak_or_retry(caplog):
    session, subject, token, _, sends = setup()

    def sender():
        sends.append("attempt")
        raise RuntimeError(RAW + CREDENTIAL)

    intent = mail.password_mail_intent(
        user=subject, created_token=CreatedUserPasswordToken(token, RAW), sender=sender,
    )
    result = await deliver(session, intent)
    evidence = repr(result) + repr(intent) + repr(CreatedUserPasswordToken(token, RAW))
    evidence += json.dumps([a.payload for a in session.audits]) + caplog.text
    assert RAW not in evidence and CREDENTIAL not in evidence
    assert result.status == "unknown" and sends == ["attempt"]


def request():
    return Request({"type": "http", "method": "POST", "path": "/synthetic",
                    "headers": [], "client": ("127.0.0.1", 1)})


def admin_setup(monkeypatch, *, status="sent", error=None):
    subject = user()
    actor = user("actor", active=True)
    session = FakeSession(subject)
    session.users[actor.id] = actor
    sends = []

    def sender(**kwargs):
        assert not session.in_transaction()
        assert session.events.count("commit") >= 1
        sends.append(kwargs["recipient"])
        session.events.append("smtp")
        return EmailDeliveryResult(status, kwargs["recipient"], "Synthetic", error=error)

    # External SMTP boundary only; real invite/import/commit/dispatch/token issuer run.
    monkeypatch.setattr(admin, "send_password_setup_email", sender)
    monkeypatch.setattr(admin, "send_course_assignment_email", sender)
    return session, subject, actor, sends


@pytest.mark.asyncio
async def test_real_invite_is_post_commit_and_records_sent(monkeypatch):
    session, subject, actor, sends = admin_setup(monkeypatch)
    response = await admin.invite_user(subject.id, request(), actor, session)
    assert response.email_delivery_status == "sent" and sends == [subject.email]
    assert response.setup_url and next(iter(session.tokens.values())).sent_at
    assert session.audits[0].payload["email_delivery_status"] == "pending"
    assert all("token=" not in json.dumps(a.payload) for a in session.audits)


@pytest.mark.asyncio
async def test_real_invite_unknown_returns_explicit_committed_503(monkeypatch):
    session, subject, actor, sends = admin_setup(monkeypatch, status="failed", error="TimeoutError")
    with pytest.raises(HTTPException) as exc:
        await admin.invite_user(subject.id, request(), actor, session)
    assert exc.value.status_code == 503 and "Account committed" in exc.value.detail
    assert "do not retry" in exc.value.detail and len(sends) == 1


@pytest.mark.asyncio
async def test_real_invite_commit_failure_never_sends(monkeypatch):
    session, subject, actor, sends = admin_setup(monkeypatch)
    session.fail_commit = 1
    with pytest.raises(ConnectionError):
        await admin.invite_user(subject.id, request(), actor, session)
    assert sends == []


@pytest.mark.asyncio
async def test_existing_admin_permission_remains_required():
    dependency = inspect.signature(admin.invite_user).parameters["current_user"].default.dependency
    with pytest.raises(HTTPException) as exc:
        await dependency(current_user=user("unauthorized"), session=FakeSession())
    assert exc.value.status_code == 403 and "admin.users.write" in exc.value.detail
    assert inspect.signature(admin.apply_learner_import).parameters["current_user"].default.dependency is admin.require_registry_import_user


def import_setup(monkeypatch, *, status="sent", error=None, partial=False, course=False):
    session, subject, actor, sends = admin_setup(monkeypatch, status=status, error=error)
    if course:
        subject.is_active = True
    rows = [ImportRow(
        id="row1", batch_id="batch", row_number=2, status="applied",
        raw_data_json={}, normalized_data_json={}, validation_errors_json=[],
        created_at=NOW, updated_at=NOW,
    )]
    if partial:
        rows.append(ImportRow(
            id="row2", batch_id="batch", row_number=3, status="error",
            raw_data_json={}, normalized_data_json={}, validation_errors_json=[],
            error_summary="synthetic row conflict", created_at=NOW, updated_at=NOW,
        ))
    batch = ImportBatch(
        id="batch", import_type="learner_roster", status="applied",
        source_filename="synthetic.csv", total_rows=len(rows), valid_rows=len(rows),
        invalid_rows=0, created_users_count=1, updated_users_count=0,
        created_profiles_count=1, updated_profiles_count=0, created_enrollments_count=int(course),
        created_at=NOW, updated_at=NOW, rows=rows,
    )
    session.batch = batch

    async def boundary(**kwargs):
        session.active = True
        return batch

    async def preflight(*args, **kwargs):
        return SimpleNamespace(rows=tuple(SimpleNamespace(
            row_id=r.id, classification="new_user", account_state="inactive",
            user_action="created", profile_action="created", enrollment_action="not_required",
            notification_action="password_setup_invitation",
        ) for r in rows))

    async def apply(*args, **kwargs):
        session.events.append("row_processing_complete")
        candidates = tuple(LearnerImportInvitationCandidate(
            row_id=r.id, row_number=r.row_number, user_id=subject.id, email=subject.email,
        ) for r in rows)
        return LearnerImportApplyResult(
            created_users_count=1, error_rows_count=int(partial),
            invitation_candidates=() if course else candidates,
            course_notification_candidates=(LearnerImportCourseNotificationCandidate(
                "row1", 2, subject.id, subject.email, "course"),) if course else (),
        )

    # Approved pre-existing import scope/row-service test boundaries, unchanged
    # by R4B. Their DB semantics require separate PG qualification.
    monkeypatch.setattr(admin, "prepare_import_scope", boundary)
    monkeypatch.setattr(admin, "build_learner_import_preflight", preflight)
    monkeypatch.setattr(admin, "apply_learner_import_batch", apply)
    return session, subject, actor, sends


@pytest.mark.asyncio
async def test_real_import_outer_commit_then_mail_and_actual_counters(monkeypatch):
    session, subject, actor, sends = import_setup(monkeypatch)
    result = await admin.apply_learner_import("batch", request(), actor, session)
    assert sends == [subject.email] and result.invitations[0].row_number == 2
    assert result.invitations[0].email_delivery_status == "sent"
    summary = session.audits[-1].payload
    assert summary["sent_invitations_count"] == 1 and summary["failed_invitations_count"] == 0
    assert session.events.index("row_processing_complete") < session.events.index("commit") < session.events.index("smtp")


@pytest.mark.asyncio
async def test_real_import_rollback_never_sends(monkeypatch):
    session, _, actor, sends = import_setup(monkeypatch)

    async def abort(*args, **kwargs):
        raise ValueError("synthetic aborted import")

    monkeypatch.setattr(admin, "apply_learner_import_batch", abort)
    with pytest.raises(HTTPException) as exc:
        await admin.apply_learner_import("batch", request(), actor, session)
    assert exc.value.status_code == 400 and sends == [] and "rollback" in session.events


@pytest.mark.asyncio
async def test_real_import_unknown_outer_commit_never_sends(monkeypatch):
    session, _, actor, sends = import_setup(monkeypatch)
    session.fail_commit = 1
    with pytest.raises(ConnectionError):
        await admin.apply_learner_import("batch", request(), actor, session)
    assert sends == []


@pytest.mark.asyncio
async def test_real_import_excludes_failed_rows(monkeypatch):
    session, _, actor, sends = import_setup(monkeypatch, partial=True)
    result = await admin.apply_learner_import("batch", request(), actor, session)
    assert len(sends) == 1 and len(result.invitations) == 1
    assert result.rows[1].email_delivery_status == "not_required"


@pytest.mark.asyncio
@pytest.mark.parametrize("status,error", [("failed", "SMTPDataError"), ("skipped", None)])
async def test_real_import_counters_do_not_claim_success(monkeypatch, status, error):
    session, _, actor, sends = import_setup(monkeypatch, status=status, error=error)
    result = await admin.apply_learner_import("batch", request(), actor, session)
    assert result.invitations[0].email_delivery_status == status
    summary = session.audits[-1].payload
    assert summary["sent_invitations_count"] == 0 and summary[status + "_invitations_count"] == 1


@pytest.mark.asyncio
async def test_real_import_unknown_does_not_inflate_sent_counter(monkeypatch):
    session, _, actor, sends = import_setup(monkeypatch, status="failed", error="TimeoutError")
    with pytest.raises(HTTPException) as exc:
        await admin.apply_learner_import("batch", request(), actor, session)
    assert exc.value.status_code == 503 and "Import committed" in exc.value.detail
    assert session.audits[-1].payload["unknown_invitations_count"] == 1
    assert session.audits[-1].payload["sent_invitations_count"] == 0 and len(sends) == 1


@pytest.mark.asyncio
async def test_real_course_notification_is_post_commit(monkeypatch):
    session, _, actor, sends = import_setup(monkeypatch, course=True)
    result = await admin.apply_learner_import("batch", request(), actor, session)
    assert len(sends) == 1 and result.course_notifications[0].email_delivery_status == "sent"
    assert session.audits[-1].payload["sent_course_notifications_count"] == 1


@pytest.mark.asyncio
async def test_course_notification_cancelled_if_enrollment_removed(monkeypatch):
    session, _, actor, sends = import_setup(monkeypatch, course=True)
    session.enrollment = None
    result = await admin.apply_learner_import("batch", request(), actor, session)
    assert sends == [] and result.course_notifications[0].email_delivery_status == "skipped"
