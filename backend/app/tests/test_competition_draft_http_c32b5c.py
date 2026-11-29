import unittest
from uuid import UUID
from unittest.mock import patch
from app.services import competition_draft_writer_c42d as writer
from app.tests.test_competition_draft_api_c32b4 import (
    make_session, owned_query,
)
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import httpx
from fastapi import FastAPI
from sqlalchemy.exc import IntegrityError

from app.api.v1.auth import get_current_user
from app.api.v1.competition import router
from app.db.session import get_db
from app.models.competition import CompetitionApplication
from app.models.competition_audit import CompetitionApplicationEvent


ROOT = "/api/v1/competitions/distant-teacher/my-application"


class ScalarResult:
    def __init__(self, value):
        self.value = value

    def scalar_one_or_none(self):
        return self.value


class CompetitionDraftHttpTests(unittest.IsolatedAsyncioTestCase):

    def setUp(self):
        now = datetime.now(timezone.utc)

        self.user = SimpleNamespace(id="user-1", is_active=True)

        self.competition = SimpleNamespace(
            id="competition-1",
            status="registration",
            applications_open_at=now - timedelta(days=1),
            applications_close_at=now + timedelta(days=1),
        )

        self.application = SimpleNamespace(
            id="application-1",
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

    def session(self, *results):
        competition = results[0] if results else self.competition
        application = results[1] if len(results) > 1 else None
        return make_session(self.user, competition, application)

    async def request(
        self,
        method,
        session,
        *,
        body=None,
        authenticated=True,
        token=None,
        key="C32B5C-request-0001",
    ):
        app = FastAPI()
        app.include_router(router, prefix="/api/v1")

        # All database dependencies are replaced by in-memory mocks.
        app.dependency_overrides[get_db] = lambda: session

        if authenticated:
            async def fake_authenticated_user():
                return self.user

            app.dependency_overrides[
                get_current_user
            ] = fake_authenticated_user

        headers = {}
        if key is not None and method == "PUT":
            headers["Idempotency-Key"] = key

        if token is not None:
            headers["Authorization"] = "Bearer " + token

        kwargs = {"headers": headers}

        if body is not None:
            kwargs["json"] = body

        transport = httpx.ASGITransport(app=app)

        async with httpx.AsyncClient(
            transport=transport,
            base_url="http://test.local",
        ) as client:
            return await client.request(
                method,
                ROOT + ("/draft" if method == "PUT" else ""),
                **kwargs,
            )

    async def test_01_anonymous_get_is_401(self):
        session = self.session()
        response = await self.request(
            "GET", session, authenticated=False
        )
        self.assertEqual(response.status_code, 401)
        session.execute.assert_not_awaited()

    async def test_02_anonymous_put_is_401(self):
        session = self.session()
        response = await self.request(
            "PUT", session,
            body={"position": "Учитель"},
            authenticated=False,
        )
        self.assertEqual(response.status_code, 401)
        session.commit.assert_not_awaited()

    async def test_03_invalid_token_is_401(self):
        session = self.session()
        response = await self.request(
            "GET", session,
            authenticated=False,
            token="bad-token",
        )
        self.assertEqual(response.status_code, 401)
        session.execute.assert_not_awaited()

    async def test_04_missing_competition_is_404(self):
        session = self.session(None)
        response = await self.request("GET", session)
        self.assertEqual(response.status_code, 404)

    async def test_05_get_without_draft(self):
        session = self.session(self.competition, None)
        response = await self.request("GET", session)
        self.assertEqual(response.status_code, 200)
        self.assertIsNone(response.json())
        session.commit.assert_awaited_once()
        session.add.assert_not_called()
        session.flush.assert_not_awaited()
        self.assertEqual(session.store.data["receipts"], [])
        self.assertEqual(session.store.data["events"], [])

    async def test_06_get_own_draft_scoped(self):
        session = self.session(
            self.competition, self.application
        )
        response = await self.request("GET", session)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json()["id"], "application-1"
        )

        statement = owned_query(session)
        sql = str(statement.compile(
            compile_kwargs={"literal_binds": True}
        ))

        self.assertIn("user-1", sql)
        self.assertIn("competition-1", sql)
        session.commit.assert_awaited_once()
        session.add.assert_not_called()
        session.flush.assert_not_awaited()
        self.assertEqual(session.store.data["receipts"], [])
        self.assertEqual(session.store.data["events"], [])

    async def test_07_create_draft_and_event(self):
        session = self.session(self.competition, None)
        response = await self.request(
            "PUT", session,
            body={"position": "  Учитель  "},
        )

        self.assertEqual(response.status_code, 200)
        created_id = response.json()["id"]
        self.assertEqual(str(UUID(created_id)), created_id)
        self.assertEqual(
            session.store.data["applications"][0].id, created_id
        )
        self.assertEqual(response.json()["version"], 1)
        self.assertEqual(response.json()["position"], "Учитель")

        events = [
            call.args[0]
            for call in session.add.call_args_list
            if isinstance(
                call.args[0], CompetitionApplicationEvent
            )
        ]

        self.assertEqual(len(events), 1)
        self.assertEqual(
            events[0].event_type, "draft_created"
        )
        self.assertEqual(
            events[0].actor_user_id, self.user.id
        )
        session.commit.assert_awaited_once()
        self.assertEqual(len(session.store.data["receipts"]), 1)
        self.assertEqual(len(session.store.data["events"]), 1)
        self.assertEqual(
            session.store.data["receipts"][0]["state"], "completed"
        )

    async def test_08_partial_update_preserves_data(self):
        session = self.session(
            self.competition, self.application
        )

        response = await self.request(
            "PUT", session,
            body={
                "expected_version": 2,
                "position": "Методист",
            },
        )

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertEqual(result["position"], "Методист")
        self.assertEqual(result["organization_name"], "Школа")
        self.assertEqual(result["municipality"], "Уфа")
        self.assertEqual(result["version"], 3)

    async def test_09_explicit_null_clears_one_field(self):
        session = self.session(
            self.competition, self.application
        )

        response = await self.request(
            "PUT", session,
            body={
                "expected_version": 2,
                "municipality": None,
            },
        )

        self.assertEqual(response.status_code, 200)
        result = response.json()
        self.assertIsNone(result["municipality"])
        self.assertEqual(result["position"], "Учитель")
        self.assertEqual(result["organization_name"], "Школа")

    async def test_10_stale_version_is_409(self):
        session = self.session(
            self.competition, self.application
        )

        response = await self.request(
            "PUT", session,
            body={
                "expected_version": 1,
                "position": "Методист",
            },
        )

        self.assertEqual(response.status_code, 409)
        session.commit.assert_not_awaited()

    async def test_11_missing_version_is_409(self):
        session = self.session(
            self.competition, self.application
        )

        response = await self.request(
            "PUT", session,
            body={"position": "Методист"},
        )

        self.assertEqual(response.status_code, 409)
        session.commit.assert_not_awaited()

    async def test_12_submitted_draft_is_locked(self):
        self.application.status = "submitted"
        session = self.session(
            self.competition, self.application
        )

        response = await self.request(
            "PUT", session,
            body={"expected_version": 2},
        )

        self.assertEqual(response.status_code, 409)
        session.commit.assert_not_awaited()

    async def test_13_closed_registration_is_409(self):
        self.competition.status = "draft"
        session = self.session(self.competition)

        response = await self.request(
            "PUT", session, body={}
        )

        self.assertEqual(response.status_code, 409)
        session.commit.assert_not_awaited()

    async def test_14_missing_dates_fail_closed(self):
        self.competition.applications_close_at = None
        session = self.session(self.competition)

        response = await self.request(
            "PUT", session, body={}
        )

        self.assertEqual(response.status_code, 422)
        self.assertEqual(
            response.json()["detail"], "draft.invalid_registration_window"
        )
        session.commit.assert_not_awaited()

    async def test_15_extra_input_is_422(self):
        session = self.session()

        response = await self.request(
            "PUT", session,
            body={"user_id": "another-user"},
        )

        self.assertEqual(response.status_code, 422)
        session.commit.assert_not_awaited()

    async def test_16_invalid_version_is_422(self):
        session = self.session()

        response = await self.request(
            "PUT", session,
            body={"expected_version": 0},
        )

        self.assertEqual(response.status_code, 422)
        session.commit.assert_not_awaited()

    async def test_17_duplicate_create_is_409(self):
        session = self.session(self.competition, None)

        session.flush.side_effect = IntegrityError(
            "INSERT",
            {},
            Exception("duplicate"),
        )

        response = await self.request(
            "PUT", session, body={}
        )

        self.assertEqual(response.status_code, 409)
        session.rollback.assert_awaited_once()
        session.commit.assert_not_awaited()


    async def test_18_missing_idempotency_key_is_422(self):
        session = self.session(self.competition, None)

        response = await self.request(
            "PUT", session,
            body={"position": "Synthetic"}, key=None
        )

        self.assertEqual(response.status_code, 422)
        session.execute.assert_not_awaited()
        session.add.assert_not_called()
        session.commit.assert_not_awaited()

    async def test_19_disabled_gate_rejects_get_and_put(self):
        session = self.session(self.competition, None)

        with patch.object(writer, "WRITES_ENABLED", False):
            for method in ("GET", "PUT"):
                response = await self.request(
                    method, session,
                    body={"position": "Synthetic"}
                    if method == "PUT" else None
                )
                self.assertEqual(response.status_code, 503)
                self.assertEqual(
                    response.json()["detail"],
                    "competition_draft_not_enabled"
                )

        session.execute.assert_not_awaited()
        session.add.assert_not_called()
        session.commit.assert_not_awaited()


if __name__ == "__main__":
    unittest.main()
