import unittest
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
from fastapi import FastAPI
from app.api.v1 import competition as api
from app.api.v1.auth import get_current_user
from app.db.session import get_db


class SubmitTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime.now(timezone.utc)
        self.user = NS(id='synthetic-user', full_name='Synthetic Test',
                       email='synthetic@example.invalid', is_active=True,
                       is_email_verified=True)
        self.competition = NS(id='synthetic-competition', status='registration',
            applications_open_at=self.now-timedelta(days=1),
            applications_close_at=self.now+timedelta(days=1))
        self.application = NS(id='synthetic-application', user_id=self.user.id,
            competition_id=self.competition.id, status='draft', version=1,
            position='Synthetic', organization_name='Synthetic',
            municipality='Synthetic', submitted_at=None)
        self.consent = NS(application_id=self.application.id,
            consent_version='SYNTHETIC-TEST-ONLY', consent_text_sha256='a'*64,
            consented_at=self.now-timedelta(minutes=1))
        self.session = NS(execute=AsyncMock(return_value=MagicMock()), flush=AsyncMock(),
            commit=AsyncMock(), rollback=AsyncMock(), add=MagicMock())
        self.session.execute.return_value.scalars.return_value.first.return_value = self.consent
        self.session.execute.return_value.scalar_one.return_value = self.now
        self.session.execute.return_value.scalar_one_or_none.return_value = True

    async def request(self, *, approved=True, auth=True, body=None):
        app = FastAPI()
        app.include_router(api.router)
        app.dependency_overrides[get_db] = lambda: self.session
        if auth:
            app.dependency_overrides[get_current_user] = lambda: self.user
        policy = ('SYNTHETIC-TEST-ONLY', 'a'*64) if approved else None
        with patch.object(api, '_approved_submission_consent', return_value=policy), \
             patch.object(api, '_competition', AsyncMock(return_value=self.competition)), \
             patch.object(api, '_owned_application', AsyncMock(return_value=self.application)):
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),
                                         base_url='http://test') as client:
                return await client.post('/competitions/distant-teacher/my-application/submit',
                    json={'expected_version': 1} if body is None else body)

    async def rejected(self, **kwargs):
        response = await self.request(**kwargs)
        self.assertGreaterEqual(response.status_code, 400)
        self.session.commit.assert_not_awaited()
        self.session.add.assert_not_called()
        self.assertEqual(self.application.status, 'draft')
        return response

    async def test_default_is_disabled(self):
        self.assertIsNone(api._approved_submission_consent())
        await self.rejected(approved=False)
        self.session.execute.assert_not_awaited()
        self.session.rollback.assert_awaited_once()

    async def test_no_auth(self):
        await self.rejected(auth=False)

    async def test_ownership(self):
        self.application.user_id = 'other-synthetic-user'
        await self.rejected()

    async def test_missing_application(self):
        self.application = None
        response = await self.request()
        self.assertEqual(response.status_code, 404)
        self.session.add.assert_not_called()

    async def test_version_conflict(self):
        await self.rejected(body={'expected_version': 2})

    async def test_closed(self):
        self.competition.applications_close_at = self.now-timedelta(seconds=1)
        await self.rejected()

    async def test_incomplete(self):
        self.application.position = ' '
        await self.rejected()

    async def test_inactive(self):
        self.user.is_active = False
        await self.rejected()

    async def test_email_unverified(self):
        self.user.is_email_verified = False
        await self.rejected()

    async def test_missing_consent(self):
        self.session.execute.return_value.scalars.return_value.first.return_value = None
        await self.rejected()

    async def test_consent_version_mismatch(self):
        self.consent.consent_version = 'other'
        await self.rejected()

    async def test_consent_hash_mismatch(self):
        self.consent.consent_text_sha256 = 'b'*64
        await self.rejected()

    async def test_payload_forbidden(self):
        for field in ('user_id','status','submitted_at','consent_version','consent_text_sha256'):
            await self.rejected(body={'expected_version':1, field:'untrusted'})

    async def test_version_required(self):
        await self.rejected(body={})

    async def test_success_and_repeat(self):
        response = await self.request()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.application.status, 'submitted')
        self.assertEqual(self.application.version, 2)
        self.assertIsNotNone(self.application.submitted_at)
        self.session.flush.assert_awaited_once()
        self.session.commit.assert_awaited_once()
        event = self.session.add.call_args.args[0]
        self.assertEqual(event.event_type, 'application_submitted')
        self.assertEqual(event.actor_user_id, self.user.id)
        response = await self.request()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(self.session.add.call_count, 1)
        self.assertEqual(self.session.commit.await_count, 1)

    async def test_audit_failure_rolls_back(self):
        async def rollback():
            # Model the database transaction rollback in this in-memory fake.
            self.application.status = 'draft'
            self.application.version = 1
            self.application.submitted_at = None
        self.session.rollback.side_effect = rollback
        self.session.flush.side_effect = RuntimeError('synthetic audit failure')
        with self.assertRaises(RuntimeError):
            await self.request()
        self.session.rollback.assert_awaited_once()
        self.session.commit.assert_not_awaited()
        self.assertEqual(self.application.status, 'draft')


    async def deadline_after_lock(self, *, expired=False, status=None, future_start=False):
        before = self.now
        after = self.competition.applications_close_at if expired else before
        result = self.session.execute.return_value
        with patch.object(api, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = before

            async def acquire_consent_lock(*args, **kwargs):
                # Advance controlled wall time when the awaited lock is acquired.
                if 'competition_application_consents' in str(args[0]):
                    clock.now.return_value = after
                    result.scalar_one.return_value = after
                    if status is not None:
                        self.competition.status = status
                    if future_start:
                        self.competition.applications_open_at = before + timedelta(hours=1)
                return result

            self.session.execute.side_effect = acquire_consent_lock
            response = await self.request()
        return response

    def assert_deadline_refusal(self, response):
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['detail'], 'registration_closed')
        self.assertEqual(self.application.status, 'draft')
        self.assertEqual(self.application.version, 1)
        self.assertIsNone(self.application.submitted_at)
        self.session.add.assert_not_called()
        self.session.flush.assert_not_awaited()
        self.session.commit.assert_not_awaited()
        self.session.rollback.assert_awaited_once()

    async def test_registration_open_after_locks(self):
        response = await self.deadline_after_lock()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.application.status, 'submitted')
        self.session.commit.assert_awaited_once()

    async def test_deadline_expires_during_lock_wait(self):
        self.assert_deadline_refusal(await self.deadline_after_lock(expired=True))

    async def test_registration_status_rechecked_after_locks(self):
        self.assert_deadline_refusal(await self.deadline_after_lock(status='closed'))

    async def test_registration_start_rechecked_after_locks(self):
        self.assert_deadline_refusal(await self.deadline_after_lock(future_start=True))
