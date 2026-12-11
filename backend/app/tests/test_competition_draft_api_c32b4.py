import unittest
import copy
from uuid import UUID
from unittest.mock import patch
from sqlalchemy.dialects import postgresql
from app.services import competition_draft_writer_c42d as writer
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

from fastapi import HTTPException
from fastapi.routing import APIRoute
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from app.api.v1.auth import get_current_user
from app.api.v1.competition import (
    get_my_application,
    put_my_draft as route_put_my_draft,
    router,
)
from app.models.competition import CompetitionApplication
from app.models.competition_audit import CompetitionApplicationEvent
from app.schemas.competition import CompetitionDraftPut


class Result:
    def __init__(self, value=None, rows=()):
        self.value, self.rows = value, rows
    def scalar_one_or_none(self): return self.value
    def scalar_one(self):
        assert self.value is not None
        return self.value
    def all(self): return self.rows
    def mappings(self): return self
    def one(self): return self.value


class Session:
    def __init__(self, store):
        self.store = store
        self.data = copy.deepcopy(store.data)
    def add(self, obj):
        if isinstance(obj, CompetitionApplication):
            obj.organization_name = obj.organization_name or None
            obj.municipality = obj.municipality or None
            self.data['applications'].append(obj)
        else:
            if self.store.fail_audit:
                raise RuntimeError('synthetic audit failure')
            self.data['events'].append(obj)
    async def flush(self): pass
    async def commit(self): self.store.data = copy.deepcopy(self.data)
    async def rollback(self): self.data = copy.deepcopy(self.store.data)
    async def execute(self, stmt, parameters=None):
        compiled = stmt.compile(dialect=postgresql.dialect())
        sql, p = str(compiled), {**compiled.params, **(parameters or {})}
        if sql.startswith('SELECT clock_timestamp'):
            return Result(datetime.now(timezone.utc))
        if 'FROM public.competition_registration_intents' in sql:
            assert p['cid'] == self.store.contest.id
            assert p['uid'] in self.store.users
            assert "r.status = 'submitted'" in sql and 'FOR UPDATE OF r' in sql
            return Result(rows=[])  # Legacy draft fixture has no submitted registration.
        if 'FROM users' in sql:
            return Result(self.store.users.get(p['id_1']))
        if 'FROM competitions' in sql:
            return Result(self.store.contest)
        if 'FROM roles' in sql:
            return Result(rows=[('competition_participant',)] if p['user_id_1'] in self.store.roles else [])
        if 'FROM competition_memberships' in sql:
            return Result(rows=[(self.store.contest.id,p['user_id_1'],'competition_participant','approved','verifier',
                datetime.now(timezone.utc)-timedelta(days=2),None)] if p['user_id_1'] in self.store.members else [])
        if 'FROM competition_applications' in sql:
            return Result(next((a for a in self.data['applications'] if
                a.user_id==p['user_id_1'] and a.competition_id==p['competition_id_1']),None))
        if sql.startswith('UPDATE competition_applications'):
            app=next((a for a in self.data['applications'] if a.id==p['id_1'] and
                a.user_id==p['user_id_1'] and a.competition_id==p['competition_id_1'] and
                a.version==p['version_2'] and a.status==p['status_1']),None)
            if app:
                for field in ('position','municipality','organization_name'):
                    if field in p: setattr(app,field,p[field])
                app.version+=1
            return Result(app)
        if sql.startswith('INSERT INTO competition_draft_request_receipts'):
            if any(r['key_sha256']==p['key_sha256'] and r['user_id']==p['user_id'] for r in self.data['receipts']):
                return Result()
            row={**p,'id':p['server_receipt_id']}
            self.data['receipts'].append(row)
            return Result(row['id'])
        if sql.startswith('SELECT competition_draft_request_receipts'):
            return Result(next(r for r in self.data['receipts'] if
                r['key_sha256']==p['key_sha256_1'] and r['user_id']==p['user_id_1']))
        if sql.startswith('UPDATE competition_draft_request_receipts'):
            row=next(r for r in self.data['receipts'] if r['id']==p['id_1'])
            for k in ('state','application_id','event_id','event_type','application_version','response_snapshot'):
                row[k]=p[k]
            row['completed_at']=datetime.now(timezone.utc)
            return Result(row['id'])
        raise AssertionError('Unhandled SQL: '+sql)


def make_session(user, competition, application=None):
    # Entirely synthetic transaction store.
    user.is_email_verified = True

    if application is not None:
        application.user_id = user.id
        application.competition_id = competition.id

    store = SimpleNamespace(
        data=dict(
            applications=[application] if application is not None else [],
            events=[],
            receipts=[],
        ),
        fail_audit=False,
        roles={user.id},
        members={user.id},
        users={user.id: user},
        contest=competition,
    )

    session = Session(store)

    for name in ("execute", "flush", "commit", "rollback"):
        setattr(
            session, name,
            AsyncMock(wraps=getattr(session, name))
        )

    session.add = MagicMock(wraps=session.add)

    return session


def owned_query(session):
    statements = [
        call.args[0] for call in session.execute.call_args_list
        if "FROM competition_applications" in str(call.args[0])
    ]
    assert len(statements) == 1
    return statements[0]


async def put_my_draft(payload, user, session):
    return await route_put_my_draft(
        payload,
        idempotency_key="C32B4-request-0001",
        current_user=user,
        session=session,
    )


class DraftApiTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        now = datetime.now(timezone.utc)

        self.competition = SimpleNamespace(
            id="competition-1",
            status="registration",
            applications_open_at=now - timedelta(days=1),
            applications_close_at=now + timedelta(days=1),
        )

        self.user = SimpleNamespace(
            id="user-1",
            is_active=True,
        )

        self.existing = SimpleNamespace(
            id="draft-1",
            status="draft",
            version=2,
            position="Учитель",
            organization_name="Школа",
            municipality="Уфа",
        )

        self.assertIs(writer.WRITES_ENABLED, False)
        gate = patch.object(writer, "WRITES_ENABLED", True)
        gate.start()
        self.addCleanup(gate.stop)
        self.select(None)

    def select(self, application):
        self.session = make_session(
            self.user, self.competition, application
        )

    async def test_get_empty_draft(self):
        self.select(None)

        result = await get_my_application(
            self.user,
            self.session,
        )

        self.assertIsNone(result)
        self.session.commit.assert_awaited_once()
        self.session.add.assert_not_called()
        self.session.flush.assert_not_awaited()
        self.assertEqual(self.session.store.data["receipts"], [])
        self.assertEqual(self.session.store.data["events"], [])

    async def test_get_owned_draft(self):
        self.select(self.existing)

        result = await get_my_application(
            self.user,
            self.session,
        )

        self.assertEqual(result["id"], "draft-1")

        sql = str(owned_query(self.session))

        self.assertIn(
            "competition_applications.user_id",
            sql,
        )
        self.assertIn(
            "competition_applications.competition_id",
            sql,
        )

    async def test_put_new_draft_and_audit(self):
        self.select(None)

        result = await put_my_draft(
            CompetitionDraftPut(position="  Учитель  "),
            self.user,
            self.session,
        )

        self.assertEqual(str(UUID(result["id"])), result["id"])
        self.assertEqual(
            self.session.store.data["applications"][0].id,
            result["id"]
        )
        self.assertEqual(result["position"], "Учитель")
        self.assertEqual(result["version"], 1)

        self.session.commit.assert_awaited_once()

        events = [
            call.args[0]
            for call in self.session.add.call_args_list
            if isinstance(
                call.args[0],
                CompetitionApplicationEvent,
            )
        ]

        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].event_type, "draft_created")
        self.assertEqual(
            events[0].actor_user_id,
            self.user.id,
        )
        self.assertEqual(len(self.session.store.data["receipts"]), 1)
        self.assertEqual(len(self.session.store.data["events"]), 1)
        self.assertEqual(
            self.session.store.data["receipts"][0]["state"],
            "completed"
        )

    async def test_update_with_correct_version(self):
        self.select(self.existing)

        result = await put_my_draft(
            CompetitionDraftPut(
                expected_version=2,
                position="Методист",
            ),
            self.user,
            self.session,
        )

        self.assertEqual(result["version"], 3)
        self.assertEqual(result["position"], "Методист")
        self.session.commit.assert_awaited_once()


    async def test_partial_update_keeps_other_fields(self):
        self.select(self.existing)

        result = await put_my_draft(
            CompetitionDraftPut(
                expected_version=2,
                position="Методист",
            ),
            self.user,
            self.session,
        )

        self.assertEqual(result["position"], "Методист")
        self.assertEqual(result["organization_name"], "Школа")
        self.assertEqual(result["municipality"], "Уфа")
        self.assertEqual(result["version"], 3)

    async def test_explicit_null_clears_only_selected_field(self):
        self.select(self.existing)

        result = await put_my_draft(
            CompetitionDraftPut(
                expected_version=2,
                municipality=None,
            ),
            self.user,
            self.session,
        )

        self.assertIsNone(result["municipality"])
        self.assertEqual(result["position"], "Учитель")
        self.assertEqual(result["organization_name"], "Школа")
        self.assertEqual(result["version"], 3)

    async def test_stale_version_rejected(self):
        self.select(self.existing)

        with self.assertRaises(HTTPException) as ctx:
            await put_my_draft(
                CompetitionDraftPut(expected_version=1),
                self.user,
                self.session,
            )

        self.assertEqual(ctx.exception.status_code, 409)
        self.session.commit.assert_not_awaited()

    async def test_submitted_not_editable(self):
        self.existing.status = "submitted"
        self.select(self.existing)

        with self.assertRaises(HTTPException) as ctx:
            await put_my_draft(
                CompetitionDraftPut(expected_version=2),
                self.user,
                self.session,
            )

        self.assertEqual(ctx.exception.status_code, 409)
        self.session.commit.assert_not_awaited()

    async def test_closed_registration_rejected(self):
        self.competition.status = "draft"
        self.select(None)

        with self.assertRaises(HTTPException) as ctx:
            await put_my_draft(
                CompetitionDraftPut(),
                self.user,
                self.session,
            )

        self.assertEqual(ctx.exception.status_code, 409)
        self.session.commit.assert_not_awaited()

    async def test_missing_dates_fail_closed(self):
        self.competition.applications_close_at = None
        self.select(None)

        with self.assertRaises(HTTPException) as ctx:
            await put_my_draft(
                CompetitionDraftPut(),
                self.user,
                self.session,
            )

        self.assertEqual(ctx.exception.status_code, 422)
        self.assertEqual(
            ctx.exception.detail, "draft.invalid_registration_window"
        )
        self.session.commit.assert_not_awaited()

    async def test_missing_competition(self):
        self.session = make_session(self.user, None)

        with self.assertRaises(HTTPException) as ctx:
            await get_my_application(
                self.user,
                self.session,
            )

        self.assertEqual(ctx.exception.status_code, 404)

    async def test_concurrent_create_conflict(self):
        self.select(None)

        self.session.flush.side_effect = IntegrityError(
            "INSERT",
            {},
            Exception("duplicate"),
        )

        with self.assertRaises(HTTPException) as ctx:
            await put_my_draft(
                CompetitionDraftPut(),
                self.user,
                self.session,
            )

        self.assertEqual(ctx.exception.status_code, 409)
        self.session.rollback.assert_awaited_once()

    def test_extra_input_rejected(self):
        with self.assertRaises(ValidationError):
            CompetitionDraftPut(
                user_id="different-user",
            )

    def test_routes_require_authentication(self):
        routes = [
            route
            for route in router.routes
            if isinstance(route, APIRoute)
        ]

        self.assertEqual(len(routes), 5)

        methods = set().union(
            *(route.methods for route in routes)
        )

        self.assertEqual(methods, {"GET", "PUT", "POST"})

        for route in routes:
            self.assertTrue("/my-application" in route.path or route.path == "/competitions/distant-teacher/consent")

            self.assertTrue(
                any(
                    dep.call is get_current_user
                    for dep in route.dependant.dependencies
                )
            )


    async def test_source_gate_denies_reads_and_writes(self):
        self.select(None)

        with patch.object(writer, "WRITES_ENABLED", False):
            for action in (
                lambda: get_my_application(self.user, self.session),
                lambda: put_my_draft(
                    CompetitionDraftPut(position="Synthetic"),
                    self.user, self.session
                ),
            ):
                with self.assertRaises(HTTPException) as exc:
                    await action()

                self.assertEqual(exc.exception.status_code, 503)
                self.assertEqual(
                    exc.exception.detail, "competition_draft_not_enabled"
                )

        self.session.execute.assert_not_awaited()
        self.session.add.assert_not_called()
        self.session.commit.assert_not_awaited()

    async def test_duplicate_request_replays_without_second_event(self):
        self.select(None)
        payload = CompetitionDraftPut(position="Synthetic")

        first = await put_my_draft(payload, self.user, self.session)
        second = await put_my_draft(payload, self.user, self.session)

        self.assertEqual(first, second)
        self.assertEqual(len(self.session.store.data["applications"]), 1)
        self.assertEqual(len(self.session.store.data["receipts"]), 1)
        self.assertEqual(len(self.session.store.data["events"]), 1)


if __name__ == "__main__":
    unittest.main()
