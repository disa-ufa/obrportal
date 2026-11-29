import asyncio
import base64
import unittest
from hashlib import sha256
from pathlib import Path
from unittest.mock import patch
from app.api.v1 import competition as api
from app.models.user import User
from app.services.competition_consent_rules import MAX_CONSENT_CONTENT_BYTES
from app.tests import test_competition_consent_c36c as baseline


class ConsentHardeningTests(unittest.IsolatedAsyncioTestCase):
    setUp = baseline.ConsentHttpTests.setUp
    request = baseline.ConsentHttpTests.request
    refused = baseline.ConsentHttpTests.refused

    def content(self, data, content_type='text/plain'):
        self.state.revision.content = data
        self.state.revision.content_type = content_type
        self.state.revision.content_sha256 = sha256(data).hexdigest()

    async def test_fresh_scalar_user_check(self):
        response = await self.request()
        self.assertEqual(response.status_code, 200)
        entity, locked, sql = self.session.trace[-1]
        self.assertIs(entity, User)
        self.assertTrue(locked)
        self.assertIn('SELECT users.is_active', sql)
        self.assertIn('users.id', sql)
        self.assertIn('FOR UPDATE', sql)

    async def test_disabled_before_request(self):
        self.user.is_active = False
        await self.refused()
        self.assertEqual(self.session.trace, [])
        self.assertEqual(self.session.rollbacks, 1)

    async def test_deactivated_during_competition_wait(self):
        # Authentication object remains active; final scalar DB result is false.
        self.session.after_lock = lambda: setattr(self.state, 'user_active', False)
        response = await self.refused()
        self.assertEqual(response.status_code, 403)
        self.assertTrue(self.user.is_active)
        self.assertEqual(self.session.rollbacks, 1)

    async def test_deactivation_completes_before_user_lock(self):
        await self.state.user_lock.acquire()
        self.state.user_active = False
        task = asyncio.create_task(self.request())
        await self.session.user_attempted.wait()
        self.assertFalse(task.done())
        self.assertIsNone(self.state.consent)
        self.state.user_lock.release()
        response = await task
        self.assertEqual(response.status_code, 403)
        self.assertIsNone(self.state.consent)
        self.assertEqual(self.state.events, [])
        self.assertEqual(self.session.commits, 0)
        self.assertEqual(self.session.rollbacks, 1)

    async def test_acceptance_serializes_before_later_deactivation(self):
        self.session.user_proceed = asyncio.Event()
        task = asyncio.create_task(self.request())
        await self.session.user_acquired.wait()
        attempted = asyncio.Event()
        disabled = asyncio.Event()

        async def deactivate():
            attempted.set()
            async with self.state.user_lock:
                self.state.user_active = False
                disabled.set()

        admin = asyncio.create_task(deactivate())
        await attempted.wait()
        self.assertFalse(disabled.is_set())
        self.session.user_proceed.set()
        response = await task
        await admin
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.session.commits, 1)
        self.assertTrue(disabled.is_set())

    async def test_missing_user_fails_closed(self):
        self.state.user_active = None
        await self.refused()

    async def test_exact_plain_utf8_bytes(self):
        data = 'СИНТЕТИЧЕСКИЙ ТЕСТ\r\nНе утверждён.\n'.encode('utf-8')
        self.content(data)
        response = await self.request(method='GET')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(base64.b64decode(response.json()['content_base64']), data)
        self.assertEqual(response.json()['content_sha256'], sha256(data).hexdigest())
        self.assertEqual((await self.request()).status_code, 200)
        self.assertEqual(self.state.revision.content, data)

    async def unsupported(self, content_type):
        self.content(b'SYNTHETIC ONLY', content_type)
        for method in ('GET', 'POST'):
            response = await self.refused(method=method)
            self.assertEqual(response.status_code, 409)
            self.assertNotIn('content_base64', response.json())

    async def test_html_rejected(self): await self.unsupported('text/html')
    async def test_svg_rejected(self): await self.unsupported('image/svg+xml')
    async def test_xhtml_rejected(self): await self.unsupported('application/xhtml+xml')
    async def test_javascript_rejected(self): await self.unsupported('application/javascript')
    async def test_mime_parameters_rejected(self): await self.unsupported('text/plain; charset=utf-8')

    async def test_invalid_utf8(self):
        self.content(b'\xff\xfeSYNTHETIC')
        await self.refused(method='GET')
        await self.refused()

    async def test_size_limit_exceeded(self):
        self.content(b'x' * (MAX_CONSENT_CONTENT_BYTES + 1))
        await self.refused(method='GET')
        await self.refused()

    async def test_size_limit_boundary(self):
        self.content(b'x' * MAX_CONSENT_CONTENT_BYTES)
        response = await self.request(method='GET')
        self.assertEqual(response.status_code, 200)
        self.assertEqual((await self.request()).status_code, 200)

    async def test_original_hash_not_recomputed_to_accept_tampering(self):
        self.state.revision.content += b'changed'
        await self.refused(method='GET')
        await self.refused()

    async def inconsistent_audit(self, change):
        first = await self.request()
        self.assertEqual(first.status_code, 200)
        consent = self.state.consent
        original_fields = dict(consent.__dict__)
        change()
        original_event_count = len(self.state.events)
        commits = self.session.commits
        response = await self.request()
        self.assertEqual(response.status_code, 409)
        self.assertEqual(response.json()['detail'], 'consent.evidence_inconsistent')
        self.assertIs(self.state.consent, consent)
        self.assertEqual(consent.__dict__, original_fields)
        self.assertEqual(len(self.state.events), original_event_count)
        self.assertEqual(self.session.pending, [])
        self.assertEqual(self.session.commits, commits)
        self.assertEqual(self.session.rollbacks, 1)

    async def test_audit_missing(self):
        await self.inconsistent_audit(lambda: self.state.events.clear())

    async def test_audit_foreign_application(self):
        await self.inconsistent_audit(lambda: setattr(self.state.events[0], 'application_id', 'other'))

    async def test_audit_foreign_revision(self):
        await self.inconsistent_audit(lambda: setattr(self.state.events[0], 'revision_id', 'other'))

    async def test_audit_foreign_actor(self):
        await self.inconsistent_audit(lambda: setattr(self.state.events[0], 'actor_user_id', 'other'))

    async def test_audit_foreign_consent(self):
        await self.inconsistent_audit(lambda: setattr(self.state.events[0], 'consent_id', 'other'))

    async def test_audit_wrong_type(self):
        await self.inconsistent_audit(lambda: setattr(self.state.events[0], 'event_type', 'other'))

    async def test_audit_wrong_time(self):
        await self.inconsistent_audit(lambda: setattr(self.state.events[0], 'created_at', None))

    async def test_audit_duplicate(self):
        await self.inconsistent_audit(lambda: self.state.events.append(self.state.events[0]))

    async def test_repeat_keeps_original_evidence(self):
        first = await self.request()
        consent = self.state.consent
        event = self.state.events[0]
        second = await self.request()
        self.assertEqual(first.json(), second.json())
        self.assertIs(self.state.consent, consent)
        self.assertIs(self.state.events[0], event)
        self.assertEqual(len(self.state.events), 1)

    async def test_deactivation_blocks_repeat(self):
        await self.request()
        consent = self.state.consent
        self.state.user_active = False
        response = await self.request()
        self.assertEqual(response.status_code, 403)
        self.assertIs(self.state.consent, consent)
        self.assertEqual(len(self.state.events), 1)
        self.assertEqual(self.session.commits, 1)

    async def test_default_denies_unchanged(self):
        self.assertFalse(api._is_consent_revision_approved(self.state.revision))
        self.assertIsNone(api._approved_submission_consent())
        await self.refused(trusted=False)
