"""Real auth/token/mail orchestration; only DB/Redis/SMTP/clock I/O is fake.

No PostgreSQL isolation or durable delivery guarantee is inferred from this file.
"""
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from uuid import uuid4
from urllib.parse import urlsplit, parse_qs
import json
import re
import smtplib

import pytest
from fastapi import HTTPException
from redis.exceptions import RedisError
from sqlalchemy.sql.dml import Update

from app.api.v1 import auth
from app.core.config import settings
from app.models.user import User
from app.models.learner_profile import LearnerProfile
from app.models.role import Role, UserRole
from app.models.user_password_token import UserPasswordToken
from app.models.audit_event import AuditEvent
from app.services import password_mail_lifecycle as mail
from app.services.user_password_tokens import hash_password_token
from app.tests.test_mail_lifecycle import FakeSession, Row, request

EMAIL = "learner@example.com"
FLOWS = ("register", "resend", "recovery")
NOW = datetime.now(timezone.utc)


class RollbackReported(RuntimeError):
    pass


class FakeRedis:
    def __init__(self, blocked_scope=None, unavailable=False):
        self.calls = []
        self.blocked_scope = blocked_scope
        self.unavailable = unavailable

    async def eval(self, script, count, key, window):
        self.calls.append((key, window))
        if self.unavailable:
            raise RedisError("synthetic redis unavailable")
        return [10**7 if self.blocked_scope and
                (":" + self.blocked_scope + ":") in key else 1, 37]


class AuthSession(FakeSession):
    """External DB boundary; production endpoints, services and locks SQL run."""
    def __init__(self, flow, mode="eligible"):
        super().__init__()
        self.users = {}
        self.flow = flow
        self.mode = mode
        self.profile_present = mode != "missing_profile"
        self.role_present = mode != "missing_role"
        self.assignment_present = mode not in {"missing_assignment", "unrelated_inactive"}
        self.after_account_commit = None
        self.account_error = None
        self.recording_failure = False
        self.account_committed = False
        self.smtp_messages = []
        self.smtp_outcome = "sent"
        self.sensitive_values = []
        self.record_attempts = []
        self.role = Role(id="learner-role", code="learner_fl", name="Learner")
        if not (flow == "register" and mode in {"eligible", "phone_conflict"}):
            if mode != "missing":
                active = (flow == "recovery" and mode != "inactive") or mode == "active"
                self.subject = User(
                    id="learner", email=EMAIL, hashed_password="synthetic-existing-hash",
                    is_active=active, full_name="Synthetic Learner",
                )
                self.users[self.subject.id] = self.subject
        self.assignments = set(self.users) if self.assignment_present else set()
        self.profiles = {}
        for u in self.users.values():
            if self.profile_present and mode != "unrelated_inactive":
                self.profiles[u.id] = LearnerProfile(
                    id="profile", user_id=u.id, last_name="Synthetic",
                    first_name="Learner", email=EMAIL, source="public_registration",
                    personal_data_consent_at=NOW,
                )

    def add(self, obj):
        if isinstance(obj, User):
            if obj.id is None:
                obj.id = str(uuid4())
            self.users[obj.id] = obj
        if isinstance(obj, UserRole):
            self.assignments.add(obj.user_id)
        if isinstance(obj, LearnerProfile):
            self.profiles[obj.user_id] = obj
        if isinstance(obj, AuditEvent) and ".email_" in obj.action:
            self.record_attempts.append(obj)
        super().add(obj)

    async def execute(self, stmt, parameters=None):
        if parameters is not None:
            return await super().execute(stmt, parameters)
        if isinstance(stmt, Update):
            return await super().execute(stmt)
        entity = stmt.column_descriptions[0].get("entity")
        params = stmt.compile().params
        self.active = True
        self.events.append("read")
        if entity is User:
            if "id_1" in params:
                value = self.users.get(params["id_1"])
                if value is not None and "email_1" in params and value.email != params["email_1"]:
                    value = None
            elif "email_1" in params:
                value = next((u for u in self.users.values() if u.email == params["email_1"]), None)
            elif "phone_1" in params and self.mode == "phone_conflict":
                value = User(id="phone-owner", email="owner@example.com", is_active=True,
                             hashed_password="synthetic-owner-hash")
            else:
                value = None
            return Row(value)
        if entity is LearnerProfile:
            return Row(self.profiles.get(params.get("user_id_1")) if self.profile_present else None)
        if entity is Role:
            return Row(self.role if self.role_present else None)
        if entity is UserRole:
            return Row(UserRole(user_id=params.get("user_id_1"), role_id=self.role.id)
                       if params.get("user_id_1") in self.assignments else None)
        if entity is UserPasswordToken:
            return Row(self.tokens.get(params.get("id_1")))
        return Row(rows=())

    async def commit(self):
        account = any(isinstance(x, UserPasswordToken) for x in self.new) and not self.account_committed
        if account and self.account_error is not None:
            self.events.append("account_commit_unconfirmed")
            if self.account_error is RollbackReported:
                await self.rollback()
            raise self.account_error("synthetic account transaction outcome")
        if self.account_committed and self.recording_failure and self.record_attempts:
            self.events.append("record_commit_unconfirmed")
            raise ConnectionError("synthetic delivery recording outcome")
        await super().commit()
        if account:
            self.account_committed = True
            self.events.append("account_committed")
            if self.after_account_commit is not None:
                hook, self.after_account_commit = self.after_account_commit, None
                hook(self)


def configure(monkeypatch, flow, mode="eligible"):
    session = AuthSession(flow, mode)
    for name, value in {
        "public_registration_enabled": True, "email_delivery_enabled": True,
        "smtp_host": "synthetic.invalid", "smtp_port": 1,
        "email_from_address": "no-reply@example.com",
        # Current transport requires explicit external delivery and exactly one
        # TLS mode. The SMTP constructors below remain fake; socket guards stay on.
        "email_delivery_transport": "smtp", "email_external_delivery_enabled": True,
        "smtp_use_ssl": True, "smtp_use_tls": False, "smtp_auth_username": "",
    }.items():
        monkeypatch.setattr(settings, name, value)

    class SMTP:
        def __init__(self, *args, **kwargs):
            # Real endpoint -> lifecycle -> real mail formatter/transport ->
            # fake SMTP socket boundary. No application orchestration is stubbed.
            assert session.account_committed, "SMTP before confirmed account commit"
            assert not session.in_transaction(), "SMTP while DB transaction active"
            session.events.append("smtp")

        def __enter__(self):
            return self

        def __exit__(self, *args):
            return False

        def ehlo(self):
            return None

        def send_message(self, message, **kwargs):
            session.smtp_messages.append(message)
            body = message.get_body(preferencelist=("plain",)).get_content()
            urls = re.findall(r"https?://[^\s<>]+", body)
            url = next((u for u in urls if "token=" in u), "")
            if url:
                session.sensitive_values += [url, parse_qs(urlsplit(url).query)["token"][0]]
            if session.smtp_outcome == "failed":
                raise smtplib.SMTPDataError(550, b"synthetic rejection")
            if session.smtp_outcome == "unknown":
                raise smtplib.SMTPServerDisconnected("synthetic response lost")
            if session.smtp_outcome == "sensitive_exception":
                raise RuntimeError(" ".join(session.sensitive_values) + " synthetic-password")
            return {}

        def close(self):
            pass

    monkeypatch.setattr(smtplib, "SMTP", SMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", SMTP)
    from app.services import email_delivery, smtp_transport
    monkeypatch.setattr(
        email_delivery, "_run_smtp_worker",
        lambda payload, deadline: smtp_transport.attempt(payload),
    )
    return session


async def call(flow, session, redis=None):
    redis = redis or FakeRedis()
    if flow == "register":
        payload = auth.PublicRegistrationRequest(
            email=EMAIL, last_name="Synthetic", first_name="Learner",
            phone="+79990000001" if session.mode == "phone_conflict" else None,
            personal_data_consent=True, terms_accepted=True,
        )
        return await auth.register(payload, request(), session, redis)
    if flow == "resend":
        return await auth.resend_registration(
            auth.PublicRegistrationResendRequest(email=EMAIL), request(), session, redis,
        )
    return await auth.forgot_password(
        auth.ForgotPasswordRequest(email=EMAIL), request(), session, redis,
    )


def expected_purpose(flow):
    return "password_reset" if flow == "recovery" else "initial_password_setup"


def last_token(session):
    return next(reversed(session.tokens.values()))


def audit_prefix(flow):
    return "password_recovery" if flow == "recovery" else "public_registration"


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
async def test_real_flow_commit_release_then_smtp_and_result_recorded(monkeypatch, flow):
    session = configure(monkeypatch, flow)
    response = await call(flow, session)
    assert response.status == "accepted" and set(response.model_dump()) == {"status", "message"}
    assert len(session.smtp_messages) == 1
    assert session.events.index("account_committed") < session.events.index("smtp")
    assert session.events.index("rollback") < session.events.index("smtp")
    assert last_token(session).sent_at is not None
    assert last_token(session).purpose == expected_purpose(flow)
    assert session.committed_audits[-1].action == audit_prefix(flow) + ".email_sent"
    assert not session.in_transaction()
    assert session.sensitive_values, "Actual mail must contain the request-local token link"
    assert ("/reset-password?" if flow == "recovery" else "/set-password?") in session.sensitive_values[0]


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize("error", [RollbackReported, RuntimeError, ConnectionError, TimeoutError])
async def test_failed_rolled_back_or_unknown_account_commit_never_sends(monkeypatch, flow, error):
    session = configure(monkeypatch, flow)
    session.account_error = error
    with pytest.raises(error):
        await call(flow, session)
    assert session.smtp_messages == [] and not session.account_committed
    if error is RollbackReported:
        assert "rollback" in session.events


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize("change", [
    "email", "credential", "purpose", "expired", "used", "missing", "sent", "hash", "ownership", "active",
])
async def test_freshness_change_cancels_real_flow(monkeypatch, flow, change):
    session = configure(monkeypatch, flow)

    def change_after_commit(db):
        token = last_token(db)
        subject = db.users[token.user_id]
        if change == "email":
            subject.email = "changed@example.com"
        elif change == "credential":
            subject.hashed_password = "changed-credential-hash"
        elif change == "purpose":
            token.purpose = "initial_password_setup" if flow == "recovery" else "password_reset"
        elif change == "expired":
            # Advance only the delivery clock; hash/expiry snapshot are unchanged.
            expiry = token.expires_at

            class DeliveryClock:
                @classmethod
                def now(cls, tz):
                    return expiry + timedelta(seconds=1)

            monkeypatch.setattr(mail, "datetime", DeliveryClock)
        elif change == "used":
            token.used_at = NOW
        elif change == "missing":
            db.tokens.clear()
        elif change == "sent":
            token.sent_at = NOW
        elif change == "hash":
            token.token_hash = "changed-token-hash"
        elif change == "ownership":
            token.user_id = "another-user"
        elif change == "active":
            subject.is_active = not subject.is_active

    session.after_account_commit = change_after_commit
    response = await call(flow, session)
    assert response.status == "accepted" and session.smtp_messages == []
    assert session.committed_audits[-1].action == audit_prefix(flow) + ".email_cancelled"
    assert session.committed_audits[-1].payload["error"] == "delivery_no_longer_eligible"


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize("outcome", ["failed", "unknown", "sensitive_exception"])
async def test_smtp_failure_or_uncertainty_keeps_account_and_public_contract(monkeypatch, caplog, flow, outcome):
    session = configure(monkeypatch, flow)
    session.smtp_outcome = outcome
    response = await call(flow, session)
    assert response.status == "accepted" and set(response.model_dump()) == {"status", "message"}
    assert session.account_committed and len(session.smtp_messages) == 1
    assert last_token(session).sent_at is None
    state = "failed" if outcome == "failed" else "unknown"
    assert session.committed_audits[-1].action == audit_prefix(flow) + ".email_" + state
    evidence = json.dumps([a.payload for a in session.audits]) + caplog.text + response.model_dump_json()
    assert session.sensitive_values
    assert not any(secret in evidence for secret in session.sensitive_values), "Raw capability leaked"
    assert "synthetic-password" not in evidence
    assert session.events.index("account_committed") < session.events.index("smtp")


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
async def test_acceptance_recording_failure_keeps_generic_response_and_no_resend(monkeypatch, flow):
    session = configure(monkeypatch, flow)
    session.recording_failure = True
    response = await call(flow, session)
    assert response.status == "accepted" and session.account_committed
    assert len(session.smtp_messages) == 1 and session.record_attempts[-1].action.endswith(".email_sent")
    assert session.record_attempts[-1].payload["smtp_accepted_at"] is not None
    assert not any(".email_sent" in a.action for a in session.committed_audits)
    assert not session.in_transaction()


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["register", "resend"])
async def test_legitimate_inactive_initial_setup_remains_valid(monkeypatch, flow):
    session = configure(monkeypatch, flow)
    await call(flow, session)
    subject = session.users[last_token(session).user_id]
    assert not subject.is_active and len(session.smtp_messages) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["resend", "recovery"])
@pytest.mark.parametrize("mode", ["missing", "inactive"])
async def test_missing_or_ineligible_user_keeps_non_enumerating_response(monkeypatch, flow, mode):
    # For resend, active is ineligible; for recovery, inactive is ineligible.
    mode = "active" if flow == "resend" and mode == "inactive" else mode
    session = configure(monkeypatch, flow, mode)
    response = await call(flow, session)
    expected_type = auth.ForgotPasswordAcceptedResponse if flow == "recovery" else auth.PublicRegistrationAcceptedResponse
    assert isinstance(response, expected_type) and response.status == "accepted"
    assert set(response.model_dump()) == {"status", "message"}
    assert not session.tokens and session.smtp_messages == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["active", "phone_conflict", "unrelated_inactive"])
async def test_registration_non_enumeration_and_identity_eligibility(monkeypatch, mode):
    session = configure(monkeypatch, "register", mode)
    response = await call("register", session)
    assert response.model_dump() == {
        "status": auth.PUBLIC_REGISTRATION_ACCEPTED_STATUS,
        "message": auth.PUBLIC_REGISTRATION_ACCEPTED_MESSAGE,
    }
    assert not session.tokens and session.smtp_messages == []


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["missing_profile", "missing_role", "missing_assignment"])
async def test_resend_learner_profile_and_global_role_restrictions(monkeypatch, mode):
    session = configure(monkeypatch, "resend", mode)
    response = await call("resend", session)
    assert response.status == "accepted" and not session.tokens and not session.smtp_messages


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
@pytest.mark.parametrize("scope", ["email", "client"])
async def test_real_rate_limit_decision_preserved(monkeypatch, flow, scope):
    session = configure(monkeypatch, flow)
    redis = FakeRedis(blocked_scope=scope)
    if flow == "recovery":
        with pytest.raises(HTTPException) as exc:
            await call(flow, session, redis)
        assert exc.value.status_code == 429 and exc.value.headers["Retry-After"] == "37"
    else:
        response = await call(flow, session, redis)
        assert response.status == "accepted"
        assert any(a.action == "public_registration.rate_limited" for a in session.committed_audits)
    assert len(redis.calls) == (1 if scope == "email" else 2)
    assert not session.tokens and not session.smtp_messages
    assert all(EMAIL not in key for key, _ in redis.calls), "Redis key must stay keyed/hashed"


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
async def test_redis_failure_preserves_service_unavailable_and_no_send(monkeypatch, flow):
    session = configure(monkeypatch, flow)
    with pytest.raises(HTTPException) as exc:
        await call(flow, session, FakeRedis(unavailable=True))
    assert exc.value.status_code == 503 and not session.tokens and not session.smtp_messages


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["register", "resend"])
async def test_registration_feature_flag_preserved(monkeypatch, flow):
    session = configure(monkeypatch, flow)
    monkeypatch.setattr(settings, "public_registration_enabled", False)
    with pytest.raises(HTTPException) as exc:
        await call(flow, session)
    assert exc.value.status_code == 503 and not session.tokens and not session.smtp_messages


@pytest.mark.asyncio
async def test_registration_receipt_and_prepared_repr_hide_capability(monkeypatch):
    session = configure(monkeypatch, "register")
    data = auth.normalize_public_registration_data(
        last_name="Synthetic", first_name="Learner", middle_name=None, email=EMAIL, phone=None,
    )
    prepared = await auth._prepare_public_registration_transaction(
        session, data=data, request=request(),
    )
    raw = prepared.created_token.raw_token
    assert raw not in repr(prepared) and raw not in repr(prepared.delivery_receipt)
    assert session.smtp_messages == [] and prepared.delivery_receipt is not None
    await mail.dispatch_mail_batch(session, prepared.delivery_receipt)
    with pytest.raises(RuntimeError, match="consumed_receipt"):
        await mail.dispatch_mail_batch(session, prepared.delivery_receipt)
    assert len(session.smtp_messages) == 1
    token = last_token(session)
    assert token.token_hash == hash_password_token(raw) and "raw_token" not in token.__dict__


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", FLOWS)
async def test_token_hash_ttl_and_prior_invalidation_unchanged(monkeypatch, flow):
    from app.services import user_password_tokens
    monkeypatch.setattr(user_password_tokens, "utcnow", lambda: NOW)
    session = configure(monkeypatch, flow)
    # For register this also verifies a genuine new-user creation path.
    response = await call(flow, session)
    token = last_token(session)
    assert response.status == "accepted" and token.purpose == expected_purpose(flow)
    raw = session.sensitive_values[1]
    assert token.token_hash == hash_password_token(raw)
    expected_ttl = (
        timedelta(minutes=settings.password_recovery_token_expire_minutes)
        if flow == "recovery" else
        timedelta(hours=settings.public_registration_token_expire_hours)
    )
    assert token.expires_at - NOW == expected_ttl
    assert token.used_at is None


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["resend", "recovery"])
async def test_actual_issuer_invalidates_previous_token(monkeypatch, flow):
    session = configure(monkeypatch, flow)
    previous = UserPasswordToken(
        id="previous", user_id="learner", token_hash="previous-synthetic-hash",
        purpose=expected_purpose(flow), expires_at=NOW + timedelta(days=1),
        used_at=None, sent_at=None, delivery_target_email=EMAIL,
    )
    session.tokens[previous.id] = previous
    # Existing token does not itself constitute this request's account commit.
    response = await call(flow, session)
    assert response.status == "accepted" and previous.used_at is not None
    assert len(session.smtp_messages) == 1

@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["register", "resend"])
@pytest.mark.parametrize("change", ["profile", "role", "membership"])
async def test_registration_eligibility_revoked_after_commit_cancels_mail(monkeypatch, flow, change):
    session = configure(monkeypatch, flow)

    def revoke(db):
        if change == "profile":
            db.profiles.clear()
        elif change == "role":
            db.role_present = False
        else:
            db.assignments.clear()

    session.after_account_commit = revoke
    response = await call(flow, session)
    assert response.status == "accepted" and session.smtp_messages == []
    assert session.committed_audits[-1].action == "public_registration.email_cancelled"


@pytest.mark.asyncio
@pytest.mark.parametrize("mode", ["missing_profile", "missing_role", "missing_assignment"])
async def test_recovery_does_not_inherit_registration_learner_restrictions(monkeypatch, mode):
    session = configure(monkeypatch, "recovery", mode)
    response = await call("recovery", session)
    assert response.status == "accepted" and len(session.smtp_messages) == 1
    assert last_token(session).purpose == "password_reset"



# R4C-R2C3: registration origin is independent of mail outcome.
class CompletionSession(FakeSession):
    """Fake SQL I/O only; execute the actual set_password handler."""

    def __init__(self, subject, token, prior_audits):
        super().__init__(subject, token)
        self.audits = list(prior_audits)
        self.committed_audits = list(prior_audits)

    async def execute(self, stmt, parameters=None):
        if parameters is not None:
            return await super().execute(stmt, parameters)
        params = stmt.compile().params

        if isinstance(stmt, Update):
            assert "user_id_1" in params
            assert "used_at" in params

            self.active = True

            for token in self.tokens.values():
                if (
                    token.user_id == params["user_id_1"]
                    and token.used_at is None
                ):
                    if (
                        "purpose_1" not in params
                        or token.purpose == params["purpose_1"]
                    ):
                        token.used_at = params["used_at"]

            return Row()

        entity = stmt.column_descriptions[0].get("entity")

        if entity is UserPasswordToken:
            self.active = True

            assert "token_hash_1" in params
            assert "purpose_1" in params

            matches = [
                token for token in self.tokens.values()
                if token.token_hash == params["token_hash_1"]
                and token.purpose == params["purpose_1"]
                and token.used_at is None
                and token.expires_at > params["expires_at_1"]
                and (
                    "user_id_1" not in params
                    or token.user_id == params["user_id_1"]
                )
            ]

            assert len(matches) <= 1

            if not matches:
                return Row()

            token = matches[0]

            if stmt.column_descriptions[0]["name"] == "user_id":
                return Row(token.user_id)

            return Row(token)

        if entity is AuditEvent:
            self.active = True

            assert "entity_type_1" in params
            assert "entity_id_1" in params
            assert "action_1" in params

            matches = [
                event for event in self.committed_audits
                if event.entity_type == params["entity_type_1"]
                and event.entity_id == params["entity_id_1"]
                and event.action in params["action_1"]
            ]

            return Row(
                "synthetic-audit-id" if matches else None
            )

        return await super().execute(stmt)


async def finish_setup(subject, token, raw, prior_audits, expected):
    session = CompletionSession(subject, token, prior_audits)
    password = "Synthetic!Pass2026"

    response = await auth.set_password(
        auth.SetPasswordRequest(
            token=raw,
            password=password,
        ),
        request(),
        session,
        FakeRedis(),
    )

    assert response.status == "ok"
    assert response.user_id == subject.id
    assert subject.is_active
    assert subject.is_email_verified
    assert auth.verify_password(password, subject.hashed_password)
    assert token.used_at is not None

    completed = [
        event for event in session.committed_audits
        if event.action == "public_registration.completed"
    ]

    assert len(completed) == int(expected)

    if expected:
        assert completed[0].payload["setup_token_id"] == token.id

    assert session.commits == 1
    assert not session.in_transaction()


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["register", "resend"])
@pytest.mark.parametrize(
    "outcome",
    ["sent", "unknown", "recording_failed"],
)
async def test_origin_survives_mail_outcome(
    monkeypatch, flow, outcome,
):
    session = configure(monkeypatch, flow)

    def verify_at_commit(db):
        token = last_token(db)

        markers = [
            event for event in db.committed_audits
            if event.action == "public_registration.token_issued"
        ]

        assert len(markers) == 1
        assert markers[0].entity_type == "user_password_token"
        assert markers[0].entity_id == token.id

        assert markers[0].payload == {
            "flow": "registration" if flow == "register" else "resend",
            "user_id": token.user_id,
            "purpose": token.purpose,
        }

        assert not db.smtp_messages

    session.after_account_commit = verify_at_commit

    session.smtp_outcome = (
        "unknown" if outcome == "unknown" else "sent"
    )

    session.recording_failure = (
        outcome == "recording_failed"
    )

    response = await call(flow, session)

    assert response.status == "accepted"
    assert len(session.smtp_messages) == 1

    token = last_token(session)
    raw = session.sensitive_values[1]

    evidence = json.dumps([
        event.payload
        for event in session.committed_audits
    ])

    assert raw not in evidence

    if outcome == "recording_failed":
        assert not any(
            ".email_" in event.action
            for event in session.committed_audits
        )

    await finish_setup(
        session.users[token.user_id],
        token,
        raw,
        session.committed_audits,
        True,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("scenario,expected", [
    ("email_sent", True),
    ("email_failed", True),
    ("email_unknown", True),
    ("email_cancelled", True),
    ("other_action", False),
    ("other_token", False),
    ("other_entity", False),
    ("no_audit", False),
])
async def test_legacy_registration_origin_is_token_specific(
    scenario, expected,
):
    subject = User(
        id="setup-subject",
        email=EMAIL,
        hashed_password="synthetic-existing-hash",
        is_active=False,
    )

    raw = "synthetic-legacy-setup-token-" + uuid4().hex

    token = UserPasswordToken(
        id="setup-token",
        user_id=subject.id,
        token_hash=hash_password_token(raw),
        purpose="initial_password_setup",
        expires_at=datetime.now(timezone.utc) + timedelta(days=1),
        used_at=None,
        sent_at=None,
        delivery_target_email=subject.email,
    )

    action = (
        "public_registration." + scenario
        if scenario.startswith("email_")
        else "public_registration.token_issued"
    )

    if scenario == "other_action":
        action = "account_mail.sent"

    prior = [] if scenario == "no_audit" else [
        AuditEvent(
            action=action,
            entity_type=(
                "user"
                if scenario == "other_entity"
                else "user_password_token"
            ),
            entity_id=(
                "different-token"
                if scenario == "other_token"
                else token.id
            ),
            payload={},
        )
    ]

    await finish_setup(
        subject, token, raw, prior, expected,
    )


@pytest.mark.asyncio
async def test_recovery_has_no_registration_origin(monkeypatch):
    session = configure(monkeypatch, "recovery")

    await call("recovery", session)

    assert not any(
        event.action == "public_registration.token_issued"
        for event in session.committed_audits
    )


@pytest.mark.asyncio
@pytest.mark.parametrize("flow", ["register", "resend"])
async def test_unconfirmed_commit_does_not_send_or_claim_marker_in_fake_db(
    monkeypatch, flow,
):
    session = configure(monkeypatch, flow)
    session.account_error = ConnectionError

    with pytest.raises(ConnectionError):
        await call(flow, session)

    assert not session.smtp_messages

    # This proves the fake-session contract only.
    # An actual PostgreSQL commit outcome may remain unknown.
    assert not any(
        event.action == "public_registration.token_issued"
        for event in session.committed_audits
    )


@pytest.mark.asyncio
async def test_registration_origin_does_not_authorize_invalid_token():
    subject = User(
        id="setup-subject",
        email=EMAIL,
        hashed_password="synthetic-existing-hash",
        is_active=False,
    )

    raw = "synthetic-expired-setup-token-" + uuid4().hex

    token = UserPasswordToken(
        id="expired-setup-token",
        user_id=subject.id,
        token_hash=hash_password_token(raw),
        purpose="initial_password_setup",
        expires_at=datetime.now(timezone.utc) - timedelta(days=1),
        used_at=None,
        sent_at=None,
        delivery_target_email=subject.email,
    )

    prior = [
        AuditEvent(
            action="public_registration.token_issued",
            entity_type="user_password_token",
            entity_id=token.id,
            payload={},
        )
    ]

    session = CompletionSession(subject, token, prior)

    with pytest.raises(HTTPException) as exc:
        await auth.set_password(
            auth.SetPasswordRequest(
                token=raw,
                password="Synthetic!Pass2026",
            ),
            request(),
            session,
            FakeRedis(),
        )

    assert exc.value.status_code == 400
    assert not subject.is_active
    assert token.used_at is None

    assert not any(
        event.action == "public_registration.completed"
        for event in session.committed_audits
    )


# R4D.2A: worker classification and supervisor unit tests.

def smtp_worker_payload():
    import base64
    from email.message import EmailMessage

    message = EmailMessage()
    message["From"] = "sender@example.invalid"
    message["To"] = "recipient@example.invalid"
    message["Subject"] = "Synthetic message"
    message.set_content("synthetic-body-capability")

    return {
        "host": "synthetic.invalid",
        "port": 1,
        "timeout": 2.0,
        "use_ssl": False,
        "use_tls": True,
        "username": "synthetic-user",
        "password": "synthetic-mail-secret",
        "sender": "sender@example.invalid",
        "recipient": "recipient@example.invalid",
        "message": base64.b64encode(
            message.as_bytes()
        ).decode("ascii"),
    }


@pytest.mark.parametrize("scenario,expected", [
    ("sent", ("sent", None)),
    ("close_error", ("sent", None)),
    ("connect_error", ("failed", "smtp_not_accepted")),
    ("ehlo_error", ("failed", "smtp_not_accepted")),
    ("tls_error", ("failed", "smtp_not_accepted")),
    ("auth_error", ("failed", "smtp_not_accepted")),
    ("sender_refused", ("failed", "smtp_not_accepted")),
    ("recipient_refused", ("failed", "smtp_not_accepted")),
    ("data550", ("failed", "smtp_not_accepted")),
    ("data451", ("failed", "smtp_not_accepted")),
    ("data354", ("unknown", "smtp_outcome_uncertain")),
    ("disconnect", ("unknown", "smtp_outcome_uncertain")),
    ("runtime_error", ("unknown", "smtp_outcome_uncertain")),
    ("refused_map", ("unknown", "smtp_outcome_uncertain")),
])
def test_r4d_worker_classifies_smtp_phase(
    monkeypatch, scenario, expected,
):
    from app.services import smtp_transport

    events = []

    class SMTP:
        def __init__(self, host, port, **kwargs):
            events.append("connect")
            assert host == "synthetic.invalid"
            assert port == 1
            assert kwargs["timeout"] == 2.0

            if scenario == "connect_error":
                raise OSError("synthetic-mail-secret")

        def ehlo(self):
            events.append("ehlo")

            if scenario == "ehlo_error":
                raise ConnectionError("synthetic-mail-secret")

            return 250, b"synthetic"

        def starttls(self, *, context):
            events.append("tls")
            assert context.check_hostname

            if scenario == "tls_error":
                raise RuntimeError("synthetic-mail-secret")

        def login(self, username, password):
            events.append("auth")
            assert username == "synthetic-user"
            assert password == "synthetic-mail-secret"

            if scenario == "auth_error":
                raise smtplib.SMTPAuthenticationError(
                    535, b"synthetic-mail-secret"
                )

        def send_message(self, message, **kwargs):
            events.append("data")

            assert kwargs == {
                "from_addr": "sender@example.invalid",
                "to_addrs": ["recipient@example.invalid"],
            }

            assert "synthetic-body-capability" in (
                message.get_body(
                    preferencelist=("plain",)
                ).get_content()
            )

            if scenario == "sender_refused":
                raise smtplib.SMTPSenderRefused(
                    550, b"synthetic-mail-secret",
                    "sender@example.invalid",
                )

            if scenario == "recipient_refused":
                raise smtplib.SMTPRecipientsRefused({
                    "recipient@example.invalid":
                        (550, b"synthetic-mail-secret")
                })

            if scenario.startswith("data"):
                raise smtplib.SMTPDataError(
                    int(scenario[4:]),
                    b"synthetic-mail-secret",
                )

            if scenario == "disconnect":
                raise smtplib.SMTPServerDisconnected(
                    "synthetic-mail-secret"
                )

            if scenario == "runtime_error":
                raise RuntimeError("synthetic-mail-secret")

            if scenario == "refused_map":
                return {
                    "recipient@example.invalid":
                        (550, b"synthetic")
                }

            return {}

        def close(self):
            events.append("close")

            if scenario == "close_error":
                raise OSError("synthetic-mail-secret")

        def quit(self):
            pytest.fail("QUIT must not be used")

    monkeypatch.setattr(
        smtp_transport.smtplib, "SMTP", SMTP
    )

    result = smtp_transport.attempt(
        smtp_worker_payload()
    )

    assert result == expected

    assert "synthetic-mail-secret" not in repr(result)
    assert "synthetic-body-capability" not in repr(result)

    if scenario in {
        "connect_error", "ehlo_error",
        "tls_error", "auth_error",
    }:
        assert "data" not in events
    else:
        assert events.count("data") == 1
        assert events.count("close") == 1
        assert events.index("tls") < events.index("auth")
        assert events.index("auth") < events.index("data")


def test_r4d_implicit_tls_does_not_starttls_again(monkeypatch):
    from app.services import smtp_transport

    events = []

    class SMTP:
        def __init__(self, host, port, *, timeout, context):
            events.append("ssl")
            assert context.check_hostname

        def ehlo(self):
            events.append("ehlo")
            return 250, b"synthetic"

        def starttls(self, **kwargs):
            pytest.fail("Implicit TLS must not use STARTTLS")

        def login(self, username, password):
            events.append("auth")

        def send_message(self, message, **kwargs):
            events.append("data")
            return {}

        def close(self):
            events.append("close")

    monkeypatch.setattr(
        smtp_transport.smtplib, "SMTP_SSL", SMTP
    )

    payload = smtp_worker_payload()
    payload["use_ssl"] = True

    assert smtp_transport.attempt(payload) == ("sent", None)
    assert events == ["ssl", "ehlo", "auth", "data", "close"]


@pytest.mark.parametrize("scenario,expected", [
    ("sent", ("sent", None)),
    ("failed", ("failed", "smtp_not_accepted")),
    ("unknown", ("unknown", "smtp_outcome_uncertain")),
    ("timeout", ("unknown", "smtp_outcome_uncertain")),
    ("bad_json", ("unknown", "smtp_outcome_uncertain")),
    ("nonzero", ("unknown", "smtp_outcome_uncertain")),
    ("spawn_error", ("unknown", "smtp_outcome_uncertain")),
    ("kill_error", ("unknown", "smtp_worker_cleanup_uncertain")),
    ("unexpected_status", ("unknown", "smtp_outcome_uncertain")),
])
def test_r4d_supervisor_handles_child_result(
    monkeypatch, scenario, expected,
):
    import time
    import subprocess

    from app.services import email_delivery

    calls = []

    class Child:
        returncode = None
        stdin = None
        stdout = None

        def poll(self):
            return self.returncode

        def communicate(self, *, input, timeout):
            calls.append("communicate")

            assert 0 < timeout <= 2.0
            assert b"synthetic-mail-secret" in input

            if scenario in {"timeout", "kill_error"}:
                raise subprocess.TimeoutExpired(
                    "synthetic-worker", timeout
                )

            self.returncode = (
                1 if scenario == "nonzero" else 0
            )

            outputs = {
                "sent": b'["sent",null]',
                "failed": b'["failed","smtp_not_accepted"]',
                "unknown": b'["unknown","smtp_outcome_uncertain"]',
                "bad_json": b"synthetic-mail-secret",
                "nonzero": b'["sent",null]',
                "unexpected_status": b'["sent","arbitrary"]',
            }

            return outputs[scenario], None

        def kill(self):
            calls.append("kill")

            if scenario == "kill_error":
                raise OSError("synthetic-mail-secret")

            self.returncode = -9

        def wait(self, *, timeout):
            calls.append("wait")
            assert timeout == 1.0
            return self.returncode

    def spawn(args, **kwargs):
        calls.append("spawn")

        assert "synthetic-mail-secret" not in repr(args)
        assert "synthetic-mail-secret" not in repr(kwargs)

        assert args[1:4] == ["-I", "-S", "-B"]
        assert args[-1].endswith("smtp_transport.py")

        assert kwargs["stdin"] == subprocess.PIPE
        assert kwargs["stdout"] == subprocess.PIPE
        assert kwargs["stderr"] == subprocess.DEVNULL
        assert kwargs["close_fds"]
        assert kwargs["bufsize"] == 0

        assert set(kwargs["env"]) <= {
            "PATH", "SystemRoot", "WINDIR"
        }

        if scenario == "spawn_error":
            raise OSError("synthetic-mail-secret")

        return Child()

    monkeypatch.setattr(
        email_delivery.subprocess, "Popen", spawn
    )

    outcome = email_delivery._run_smtp_worker(
        smtp_worker_payload(),
        time.monotonic() + 2.0,
    )

    assert outcome == expected
    assert calls.count("spawn") == 1
    assert "synthetic-mail-secret" not in repr(outcome)

    if scenario == "timeout":
        assert calls == [
            "spawn", "communicate", "kill", "wait"
        ]

    if scenario == "kill_error":
        assert calls == [
            "spawn", "communicate", "kill"
        ]


@pytest.mark.parametrize("scenario,status,error", [
    ("disabled", "skipped", None),
    ("missing", "failed", "missing_recipient"),
    ("nan", "failed", "smtp_invalid_timeout"),
    ("zero", "failed", "smtp_invalid_timeout"),
    ("multi", "failed", "smtp_invalid_message"),
])
def test_r4d_invalid_or_disabled_delivery_never_spawns(
    monkeypatch, scenario, status, error,
):
    from email.message import EmailMessage
    from app.services import email_delivery

    config = SimpleNamespace(
        email_delivery_transport="smtp",
        email_delivery_enabled=scenario != "disabled",
        smtp_host="synthetic.invalid",
        smtp_port=1,
        smtp_timeout_seconds={
            "nan": float("nan"),
            "zero": 0.0,
        }.get(scenario, 2.0),
        email_from_address="sender@example.invalid",
        smtp_use_ssl=False,
        smtp_use_tls=False,
        smtp_auth_username="",
        smtp_auth_value=None,
    )

    message = EmailMessage()
    message["From"] = config.email_from_address
    message["Subject"] = "Synthetic message"
    message.set_content("synthetic")

    if scenario != "missing":
        message["To"] = (
            "first@example.invalid, second@example.invalid"
            if scenario == "multi"
            else "recipient@example.invalid"
        )

    def forbidden(*args, **kwargs):
        pytest.fail("Worker must not be started")

    monkeypatch.setattr(
        email_delivery, "_run_smtp_worker", forbidden
    )

    result = email_delivery.send_email_message(
        message,
        email_settings=config,
    )

    assert result.status == status
    assert result.error == error


@pytest.mark.asyncio
@pytest.mark.parametrize("status,error,expected_error", [
    ("sent", None, None),
    ("failed", "smtp_not_accepted", "smtp_delivery_rejected"),
    ("unknown", "smtp_outcome_uncertain", "smtp_outcome_uncertain"),
    (
        "unknown",
        "smtp_worker_cleanup_uncertain",
        "smtp_worker_cleanup_uncertain",
    ),
])
async def test_r4d_lifecycle_preserves_transport_outcome(
    status, error, expected_error,
):
    from app.tests.test_mail_lifecycle import setup

    session, _, token, intent, sends = setup(
        status, error
    )

    receipt = await mail.commit_mail_batch(
        session, [intent]
    )

    result, = await mail.dispatch_mail_batch(
        session, receipt
    )

    assert result.status == status
    assert result.error == expected_error
    assert len(sends) == 1
    assert (token.sent_at is not None) == (status == "sent")

    assert session.committed_audits[-1].payload[
        "email_delivery_error"
    ] == expected_error

    with pytest.raises(
        RuntimeError, match="consumed_receipt"
    ):
        await mail.dispatch_mail_batch(session, receipt)

    assert len(sends) == 1


# R4D.2C: actual thread/executor scheduling with fake DB and SMTP I/O.
@pytest.mark.asyncio
@pytest.mark.parametrize(
    "outcome",
    ["sent", "failed", "unknown", "raise"],
)
@pytest.mark.parametrize("cancel_request", [False, True])
async def test_r4d_async_delivery_and_request_cancellation(
    monkeypatch, outcome, cancel_request,
):
    import asyncio
    import threading

    from dataclasses import replace

    from app.services import password_mail_lifecycle as lifecycle
    from app.services.email_delivery import EmailDeliveryResult
    from app.services.user_password_tokens import (
        CreatedUserPasswordToken,
        hash_password_token,
    )
    from app.tests.test_mail_lifecycle import (
        setup,
        user,
        token_for,
    )

    session, subject, token, intent, _ = setup()

    main_thread = threading.get_ident()
    main_loop = asyncio.get_running_loop()

    # ORM/SQL boundary must remain on the original event loop.
    for method_name in ("execute", "commit", "rollback"):
        original = getattr(session, method_name)

        async def checked(*args, _original=original, **kwargs):
            assert threading.get_ident() == main_thread
            assert asyncio.get_running_loop() is main_loop
            return await _original(*args, **kwargs)

        monkeypatch.setattr(
            session, method_name, checked
        )

    started = threading.Event()
    release = threading.Event()
    finished = threading.Event()

    attempts = []
    remaining_attempts = []

    recipient = subject.email

    def send():
        attempts.append(threading.get_ident())

        try:
            # Fake session state check only. No ORM operation here.
            assert not session.active
            assert threading.get_ident() != main_thread

            started.set()

            if not release.wait(5.0):
                raise RuntimeError("synthetic_release_timeout")

            if outcome == "raise":
                raise RuntimeError("synthetic-sensitive-error")

            error = {
                "sent": None,
                "failed": "smtp_not_accepted",
                "unknown": "smtp_outcome_uncertain",
            }[outcome]

            return EmailDeliveryResult(
                outcome,
                recipient,
                "Synthetic",
                error=error,
            )

        finally:
            finished.set()

    intent = replace(intent, sender=send)
    intents = [intent]

    second_token = None

    if cancel_request:
        # A genuinely separate eligible intent follows the first.
        other = user("second-subject")
        second_token = token_for(other)
        second_token.id = "second-token"

        second_raw = "synthetic-second-token"
        second_token.token_hash = hash_password_token(second_raw)

        session.users[other.id] = other
        session.tokens[second_token.id] = second_token

        def second_sender():
            remaining_attempts.append("attempt")
            return EmailDeliveryResult(
                "sent", other.email, "Synthetic"
            )

        second_intent = lifecycle.password_mail_intent(
            user=other,
            created_token=CreatedUserPasswordToken(
                second_token, second_raw
            ),
            sender=second_sender,
        )

        intents.append(second_intent)

    receipt = await lifecycle.commit_mail_batch(
        session, intents
    )

    task = asyncio.create_task(
        lifecycle.dispatch_mail_batch(
            session, receipt
        )
    )

    try:
        # The test coroutine must keep running while the actual
        # executor thread is blocked waiting on a threading.Event.
        for _ in range(250):
            if started.is_set():
                break

            await asyncio.sleep(0.01)

        assert started.is_set()
        assert not finished.is_set()
        assert not task.done()
        assert session.commits == 1
        assert not session.in_transaction()

        # Independent event-loop progress during SMTP.
        heartbeats = 0

        for _ in range(5):
            await asyncio.sleep(0.01)
            heartbeats += 1

        assert heartbeats == 5
        assert not finished.is_set()

        if cancel_request:
            task.cancel()
            await asyncio.sleep(0)

            assert not task.done()
            assert not finished.is_set()

            # A second cancellation must not start another send
            # or abandon the first operation.
            task.cancel()
            await asyncio.sleep(0)

            assert not task.done()
            assert session.commits == 1
            assert remaining_attempts == []

        release.set()

        if cancel_request:
            with pytest.raises(asyncio.CancelledError):
                await asyncio.wait_for(
                    asyncio.shield(task),
                    timeout=6.0,
                )

            assert task.cancelled()

        else:
            delivered = await asyncio.wait_for(
                asyncio.shield(task),
                timeout=6.0,
            )

            assert len(delivered) == 1

            expected_status = (
                "unknown" if outcome == "raise"
                else outcome
            )

            assert delivered[0].status == expected_status

    finally:
        release.set()

        await asyncio.gather(
            task,
            return_exceptions=True,
        )

    expected_status = (
        "unknown" if outcome == "raise"
        else outcome
    )

    expected_error = {
        "sent": None,
        "failed": "smtp_delivery_rejected",
        "unknown": "smtp_outcome_uncertain",
        "raise": "smtp_outcome_uncertain",
    }[outcome]

    assert finished.is_set()
    assert len(attempts) == 1
    assert attempts[0] != main_thread
    assert session.commits == 2
    assert not session.in_transaction()

    assert (
        token.sent_at is not None
    ) == (expected_status == "sent")

    assert len(session.committed_audits) == 1

    event = session.committed_audits[0]

    assert event.payload[
        "email_delivery_status"
    ] == expected_status

    assert event.payload[
        "email_delivery_error"
    ] == expected_error

    assert "synthetic-sensitive-error" not in repr(
        event.payload
    )

    assert remaining_attempts == []

    if second_token is not None:
        assert second_token.sent_at is None

    # A cancelled or completed receipt is still single-use.
    with pytest.raises(
        RuntimeError,
        match="consumed_receipt",
    ):
        await lifecycle.dispatch_mail_batch(
            session, receipt
        )

    assert len(attempts) == 1
    assert remaining_attempts == []
