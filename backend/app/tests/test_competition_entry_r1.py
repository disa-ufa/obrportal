"""ENTRY-R1 real app/JWT HTTP contracts with SELECT-only doubles, never PG."""
import os
import secrets
from contextlib import contextmanager
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS

# Synthetic, non-serving targets; no existing environment/DB is used.
os.environ["DATABASE_URL"] = "postgresql+asyncpg://synthetic:synthetic@127.0.0.1:1/never_connect"
os.environ["REDIS_URL"] = "redis://127.0.0.1:1/0"
os.environ["SECRET_KEY"] = secrets.token_urlsafe(32)

import httpx
import pytest
from sqlalchemy import Select
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncEngine

from app.main import app
from app.core.security import create_access_token
from app.db.session import get_db
from app.services.competition_membership_read_c41f import load_membership_entry_evidence

PATH = "/api/v1/competitions/distant-teacher/entry-status"
NOW = datetime(2026, 11, 30, 12, tzinfo=timezone.utc)
PARTICIPANT = "competition_participant"


class Result:
    def __init__(self, value=None, rows=()):
        self.value, self.rows = value, rows

    def scalar_one_or_none(self):
        return self.value

    def scalar_one(self):
        assert self.value is not None
        return self.value

    def all(self):
        return self.rows


class SelectOnlySession:
    def __init__(self):
        self.users = {u: NS(id=u, hashed_password="entry-fixture-"+u, is_active=True, is_email_verified=True) for u in ("u1", "u2")}
        self.competition = NS(id="contest", status="registration", timezone="Asia/Yekaterinburg",
            applications_open_at=NOW-timedelta(days=1), applications_close_at=NOW+timedelta(days=1))
        self.intake_enabled = True
        self.memberships = []
        self.roles = {"u1": [PARTICIPANT], "u2": [PARTICIPANT]}
        self.applications = {}
        self.statements = []
        self.mutation_attempts = []
        self.suppressed = False

    @property
    @contextmanager
    def no_autoflush(self):
        self.suppressed = True
        try:
            yield
        finally:
            self.suppressed = False

    def forbidden(self, *args, **kwargs):
        self.mutation_attempts.append((args, kwargs))
        raise AssertionError("No writes, flush, commit, rollback, locks or DDL allowed")

    add = add_all = delete = flush = commit = rollback = begin = forbidden

    async def execute(self, stmt, bound=None):
        if str(stmt).startswith("SELECT applications_enabled FROM public.competition_workspace_settings"):
            assert self.suppressed and bound == {"cid": "contest"}
            self.statements.append((str(stmt), bound))
            return Result(self.intake_enabled)
        assert isinstance(stmt, Select), "Only SELECT is allowed"
        assert stmt._for_update_arg is None, "No row locks"
        compiled = stmt.compile(dialect=postgresql.dialect())
        sql, params = str(compiled), compiled.params
        self.statements.append((sql, params))
        if "FROM users" in sql:
            return Result(self.users.get(params["id_1"]))
        assert self.suppressed, "All endpoint reads must suppress autoflush"
        if "FROM competitions" in sql:
            assert params["slug_1"] == "distant-teacher"
            return Result(self.competition)
        if sql.startswith("SELECT clock_timestamp()"):
            return Result(NOW)
        if "FROM competition_memberships" in sql:
            assert "state_1" not in params, "Entry reads all existing membership states"
            return Result(rows=[r for r in self.memberships
                if r[0] == params["competition_id_1"] and r[1] == params["user_id_1"]])
        if "FROM roles" in sql:
            assert "user_roles.organization_id IS NULL" in sql
            return Result(rows=[(r,) for r in self.roles.get(params["user_id_1"], [])
                if r in params["code_1"]])
        if "FROM competition_applications" in sql:
            assert sql.startswith("SELECT competition_applications.status ")
            return Result(self.applications.get((params["competition_id_1"], params["user_id_1"])))
        raise AssertionError("Unexpected SQL: " + sql)

    def membership(self, state="approved", *, user="u1", contest="contest", role=PARTICIPANT, **changes):
        evidence = dict(verifier="reviewer", verified_at=NOW-timedelta(days=2), revoked_at=None)
        if state in {"pending", "rejected"}:
            evidence.update(verifier=None, verified_at=None)
        if state == "revoked":
            evidence["revoked_at"] = NOW-timedelta(days=1)
        evidence.update(changes)
        self.memberships.append((contest, user, role, state,
            evidence["verifier"], evidence["verified_at"], evidence["revoked_at"]))


@pytest.fixture
def session(monkeypatch):
    s = SelectOnlySession()
    monkeypatch.setattr(AsyncEngine, "connect", s.forbidden)

    async def db():
        yield s

    # Preserve all unrelated overrides if this module runs in a shared process.
    previous = dict(app.dependency_overrides)
    app.dependency_overrides[get_db] = db
    yield s
    app.dependency_overrides.clear()
    app.dependency_overrides.update(previous)
    assert not s.mutation_attempts


async def request(*, user="u1", query="", method="GET", path=PATH):
    headers = {"Authorization": "Bearer " + create_access_token(user, hashed_password="entry-fixture-"+user)} if user else {}
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic.invalid") as client:
        return await client.request(method, path+query, headers=headers)


def closed(data):
    for key in ("can_start_application", "can_update_draft", "can_upload_materials", "can_submit_application"):
        assert data["ui"][key] is False


@pytest.mark.asyncio
async def test_anonymous_denied_without_queries(session):
    response = await request(user=None)
    assert response.status_code == 401
    assert response.headers["www-authenticate"] == "Bearer"
    assert session.statements == []


@pytest.mark.asyncio
async def test_invalid_token_denied(session):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://synthetic.invalid") as client:
        response = await client.get(PATH, headers={"Authorization": "Bearer invalid"})
    assert response.status_code == 401
    assert session.statements == []


@pytest.mark.asyncio
async def test_unconfigured_contest(session):
    session.competition = None
    response = await request()
    assert response.status_code == 200
    data = response.json()
    assert data["competition_exists"] is False
    assert data["competition_status"] is None
    assert data["ui"]["state"] == "competition_unconfigured"
    assert data["memberships"] == []
    assert data["admission_verified"] is False
    closed(data)


@pytest.mark.asyncio
async def test_no_membership_denies_cabinet_even_with_own_application(session):
    session.applications[("contest", "u1")] = "draft"
    data = (await request()).json()
    assert data["memberships"] == []
    assert data["admission_verified"] is False
    assert data["ui"]["state"] == "admission_not_verified"
    assert data["ui"]["can_view_own_application"] is False
    assert data["application_status"] == "draft"  # Own status only, no contents.
    closed(data)


@pytest.mark.asyncio
@pytest.mark.parametrize("state", ["pending", "approved", "rejected", "revoked"])
async def test_membership_states_and_scoped_admission(session, state):
    session.membership(state)
    response = await request()
    assert response.status_code == 200
    data = response.json()
    assert data["memberships"] == [{"role_code": PARTICIPANT, "state": state}]
    assert data["admission_verified"] is (state == "approved")
    assert data["ui"]["state"] == ("eligible_read_only" if state == "approved" else "admission_not_verified")
    assert data["ui"]["can_view_own_application"] is False
    closed(data)


@pytest.mark.asyncio
@pytest.mark.parametrize("roles,with_membership", [(["admin"], False), (["learner"], False),
    (["admin"], True), (["learner"], True), ([PARTICIPANT], False), ([], True)])
async def test_global_role_alone_or_membership_alone_never_grants_admission(session, roles, with_membership):
    session.roles["u1"] = roles
    if with_membership:
        session.membership()
    data = (await request()).json()
    assert data["admission_verified"] is False
    assert data["ui"]["can_view_own_application"] is False
    closed(data)


@pytest.mark.asyncio
async def test_owner_scope_cannot_be_selected_by_caller(session):
    session.membership(user="u2")
    session.membership(contest="other-contest")
    session.applications[("contest", "u2")] = "submitted"
    session.applications[("other-contest", "u1")] = "rejected"
    data = (await request(query="?user_id=u2&competition_id=other-contest&role=admin")).json()
    assert data["memberships"] == []
    assert data["application_status"] is None
    assert data["admission_verified"] is False
    for sql, params in session.statements:
        if "FROM competition_memberships" in sql or "FROM competition_applications" in sql:
            assert params["user_id_1"] == "u1"
            assert params["competition_id_1"] == "contest"
    other = (await request(user="u2")).json()
    assert other["admission_verified"] is True
    assert other["application_status"] == "submitted"


@pytest.mark.asyncio
@pytest.mark.parametrize("changes", [dict(verifier="u1"), dict(verifier=None),
    dict(verified_at=None), dict(verified_at=NOW+timedelta(days=1)), dict(revoked_at=NOW)])
async def test_approved_row_requires_valid_provenance(session, changes):
    session.membership(**changes)
    data = (await request()).json()
    assert data["memberships"][0]["state"] == "approved"  # Factual state != verified admission.
    assert data["admission_verified"] is False


@pytest.mark.asyncio
async def test_unverified_email_does_not_grant_admission(session):
    session.membership()
    session.users["u1"].is_email_verified = False
    data = (await request()).json()
    assert data["memberships"][0]["state"] == "approved"
    assert data["admission_verified"] is False
    assert data["ui"]["state"] == "email_verification_required"


@pytest.mark.asyncio
async def test_inactive_user_denied(session):
    session.users["u1"].is_active = False
    assert (await request()).status_code == 401


@pytest.mark.asyncio
@pytest.mark.parametrize("status,start,end,open_now", [
    ("registration", NOW, NOW+timedelta(days=1), True),
    ("registration", NOW-timedelta(days=1), NOW, False),
    ("registration", NOW+timedelta(days=1), NOW+timedelta(days=2), False),
    ("registration", None, None, False),
    ("draft", NOW-timedelta(days=1), NOW+timedelta(days=1), False),
    ("review", NOW-timedelta(days=1), NOW+timedelta(days=1), True),
])
async def test_registration_window_reuses_read_model(session, status, start, end, open_now):
    session.membership()
    session.competition.status = status
    session.competition.applications_open_at = start
    session.competition.applications_close_at = end
    data = (await request()).json()
    assert data["competition_status"] == status
    assert data["admission_verified"] is True
    assert data["ui"]["registration_open"] is open_now
    assert data["ui"]["state"] == ("eligible_read_only" if open_now else "registration_closed")
    closed(data)


@pytest.mark.asyncio
async def test_approved_own_application_is_read_only_after_close(session):
    session.membership()
    session.applications[("contest", "u1")] = "submitted"
    session.competition.status = "review"
    session.intake_enabled = False
    response = await request()
    data = response.json()
    assert data["application_status"] == "submitted"
    assert data["ui"]["state"] == "existing_application_read_only"
    assert data["ui"]["can_view_own_application"] is True
    assert data["ui"]["registration_open"] is False
    assert response.headers["cache-control"] == "no-store"
    assert set(data) == {"competition_exists", "competition_status", "timezone", "applications_open_at",
        "applications_close_at", "evaluated_at", "memberships", "admission_verified", "role_scope_state",
        "application_status", "ui"}
    assert not any(word in response.text for word in ('"email"', '"user_id"', '"competition_id"', '"id"', 'reviewer'))
    closed(data)


@pytest.mark.asyncio
async def test_endpoint_is_select_only_and_does_not_touch_write_tables(session):
    session.membership()
    assert (await request()).status_code == 200
    assert len(session.statements) == 7  # Auth, competition, clock, intake, membership, role, own status.
    for sql, params in session.statements:
        assert sql.startswith("SELECT ")
        assert not any(word in sql.upper() for word in ("INSERT ", "UPDATE ", "DELETE ", "FOR UPDATE", "CREATE "))
        assert "receipt" not in sql and "event" not in sql and "consent" not in sql.split("FROM")[-1]
    assert session.mutation_attempts == []


@pytest.mark.asyncio
async def test_reader_rejects_wrong_scope_and_invalid_states(session):
    class UntrustedRows:
        async def execute(self, query):
            return Result(rows=[("contest", "u2", PARTICIPANT, "approved", "reviewer", NOW, None)])
    with pytest.raises(ValueError, match="membership_evidence_invalid"):
        await load_membership_entry_evidence(user=session.users["u1"], competition_id="contest",
            session=UntrustedRows(), evaluated_at=NOW)


def test_only_entry_get_is_registered_in_actual_main_app():
    routes = [r for r in app.routes if getattr(r, "path", "").startswith("/api/v1/competitions")]
    assert [(r.path, r.methods) for r in routes] == [(PATH, {"GET"})]
    assert "requestBody" not in app.openapi()["paths"][PATH]["get"]


@pytest.mark.asyncio
@pytest.mark.parametrize("method,path,expected", [("POST", PATH, 405), ("PUT", PATH, 405),
    ("GET", "/api/v1/competitions/distant-teacher/my-application", 404),
    ("PUT", "/api/v1/competitions/distant-teacher/my-application/draft", 404),
    ("POST", "/api/v1/competitions/distant-teacher/my-application/submit", 404),
    ("GET", "/api/v1/competitions/distant-teacher/consent", 404),
    ("POST", "/api/v1/competitions/distant-teacher/my-application/consent", 404),
    ("POST", "/api/v1/competitions/distant-teacher/my-application/materials/uploads", 404)])
async def test_other_competition_routes_remain_unavailable(session, method, path, expected):
    assert (await request(method=method, path=path)).status_code == expected


def test_all_write_and_frontend_gates_remain_closed():
    from pathlib import Path
    from app.api.v1.competition import _approved_submission_consent, _is_consent_revision_approved
    from app.api.v1.competition_materials import get_material_operations, get_material_policy
    from app.services import competition_draft_writer_c42d as writer
    from app.services import competition_draft_cas_sql_c42b as cas
    from app.services.competition_material_rules import (
        MATERIAL_UPLOAD_ENABLED, MaterialRulesError, require_material_upload_allowed,
    )
    assert writer.WRITES_ENABLED is False
    assert cas.LIVE_WRITER_ENABLED is False
    assert cas.PERSISTENT_REPLAY_RECEIPTS_ENABLED is False
    assert _approved_submission_consent() is None
    assert _is_consent_revision_approved(None) is False
    assert MATERIAL_UPLOAD_ENABLED is False
    assert get_material_operations() is None
    assert get_material_policy() is None
    with pytest.raises(MaterialRulesError, match="material.policy_not_approved"):
        require_material_upload_allowed()
    source = Path(__file__).resolve().parents[3]/"frontend/src/api/competitionActivation.mjs"
    assert "COMPETITION_CABINET_ENABLED = false" in source.read_text(encoding="utf-8")
