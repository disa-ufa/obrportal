import asyncio
import base64
import unittest
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from types import SimpleNamespace as NS
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from sqlalchemy.exc import IntegrityError
from app.api.v1 import competition as api
from app.api.v1.auth import get_current_user
from app.db.session import get_db
from app.models.competition import Competition, CompetitionApplication
from app.models.user import User
from app.models.competition_consent_revision import CompetitionConsentRevision
from app.models.competition_audit import CompetitionApplicationConsent, CompetitionApplicationEvent
from app.services.competition_consent_rules import validate_presentable_revision
from app.services.competition_application_rules import CompetitionValidationError

ROOT = '/competitions/distant-teacher'


class Result:
    def __init__(self, value): self.value = value
    def scalar_one_or_none(self):
        if isinstance(self.value, list):
            from sqlalchemy.orm.exc import MultipleResultsFound
            raise MultipleResultsFound()
        return self.value


class MemorySession:
    """Mock transaction store, not PostgreSQL. Serialize on competition lock."""
    def __init__(self, state):
        self.state = state
        self.pending = []
        self.held = False
        self.commits = self.rollbacks = 0
        self.trace = []
        self.fail_audit = self.fail_commit = self.unique_conflict = False
        self.after_lock = None
        self.before_user_lock = None
        self.user_held = False
        self.user_attempted = asyncio.Event()
        self.user_acquired = asyncio.Event()
        self.user_proceed = None
        self.attempted = asyncio.Event()
        self.acquired = asyncio.Event()
        self.proceed = None

    async def execute(self, stmt):
        entity = stmt.column_descriptions[0]['entity']
        self.trace.append((entity, stmt._for_update_arg is not None, str(stmt)))
        if entity is Competition:
            self.attempted.set()
            await self.state.lock.acquire()
            self.held = True
            self.acquired.set()
            if self.proceed is not None:
                await self.proceed.wait()
            return Result(self.state.competition)
        if entity is CompetitionApplication:
            return Result(self.state.application)
        if entity is CompetitionConsentRevision:
            return Result(self.state.revision)
        if entity is CompetitionApplicationConsent:
            if self.after_lock:
                self.after_lock()
            return Result(self.state.consent)
        if entity is CompetitionApplicationEvent:
            matches = [e for e in self.state.events if e.consent_id == self.state.consent.id
                       and e.event_type == 'consent_accepted']
            if len(matches) > 1:
                return Result(matches)
            return Result(matches[0] if matches else None)
        if entity is User:
            if self.before_user_lock:
                self.before_user_lock()
            self.user_attempted.set()
            await self.state.user_lock.acquire()
            self.user_held = True
            self.user_acquired.set()
            if self.user_proceed is not None:
                await self.user_proceed.wait()
            return Result(self.state.user_active)
        raise AssertionError(entity)

    def add(self, row):
        if self.fail_audit and isinstance(row, CompetitionApplicationEvent):
            raise RuntimeError('SYNTHETIC audit failure')
        self.pending.append(row)

    async def flush(self):
        if self.unique_conflict:
            raise IntegrityError('SYNTHETIC conflict', {}, Exception('synthetic'))
        for row in self.pending:
            if row.id is None:
                row.id = 'synthetic-consent' if isinstance(row, CompetitionApplicationConsent) else 'synthetic-event'

    async def commit(self):
        if self.fail_commit:
            raise RuntimeError('SYNTHETIC commit failure')
        for row in self.pending:
            if isinstance(row, CompetitionApplicationConsent): self.state.consent = row
            else: self.state.events.append(row)
        self.pending.clear()
        self.commits += 1
        self.release()

    async def rollback(self):
        self.pending.clear()
        self.rollbacks += 1
        self.release()

    def release(self):
        if self.user_held:
            self.state.user_lock.release()
            self.user_held = False
        if self.held:
            self.state.lock.release()
            self.held = False


class ConsentHttpTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.user = NS(id='synthetic-user', is_active=True)
        self.state = NS(lock=asyncio.Lock(), consent=None, events=[], user_active=True, user_lock=asyncio.Lock(),
            competition=NS(id='synthetic-competition', active_consent_revision_id='synthetic-revision'),
            application=NS(id='synthetic-application', user_id=self.user.id,
                competition_id='synthetic-competition', status='draft', version=1, submitted_at=None),
            revision=NS(id='synthetic-revision', competition_id='synthetic-competition',
                document_id='SYNTHETIC-ONLY', version='SYNTHETIC-TEST', content_type='text/plain',
                content=b'SYNTHETIC DOCUMENT - NOT APPROVED',
                content_sha256=sha256(b'SYNTHETIC DOCUMENT - NOT APPROVED').hexdigest(),
                effective_at=self.now-timedelta(days=1), revoked_at=None))
        self.session = MemorySession(self.state)

    async def request(self, *, body=None, method='POST', auth=True, trusted=True,
                      session=None, query=''):
        app = FastAPI()
        app.include_router(api.router)
        app.dependency_overrides[get_db] = lambda: session or self.session
        if auth:
            app.dependency_overrides[get_current_user] = lambda: self.user
        path = ROOT + ('/consent' if method=='GET' else '/my-application/consent')
        with patch.object(api, 'datetime', wraps=datetime) as clock:
            clock.now.return_value = self.now
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                async def send():
                    return await client.request(method,path+query,
                        **({'json':{'accepted':True,'revision_id':'synthetic-revision'} if body is None else body} if method=='POST' else {}))
                if trusted:
                    with patch.object(api,'_is_consent_revision_approved',return_value=True):
                        return await send()
                return await send()

    async def refused(self, **kwargs):
        response = await self.request(**kwargs)
        self.assertGreaterEqual(response.status_code,400)
        self.assertIsNone(self.state.consent)
        self.assertEqual(self.state.events,[])
        self.assertEqual(self.session.commits,0)
        self.assertEqual(self.session.pending,[])
        if self.state.application:
            self.assertEqual(self.state.application.status,'draft')
            self.assertEqual(self.state.application.version,1)
            self.assertIsNone(self.state.application.submitted_at)
        return response

    async def test_no_active_revision(self):
        self.state.competition.active_consent_revision_id=None
        await self.refused()

    async def test_missing_revision(self):
        self.state.revision=None
        await self.refused()

    async def test_revoked(self):
        self.state.revision.revoked_at=self.now
        await self.refused()

    async def test_future_effective(self):
        self.state.revision.effective_at=self.now+timedelta(seconds=1)
        await self.refused()

    async def test_naive_effective(self):
        self.state.revision.effective_at=self.now.replace(tzinfo=None)
        await self.refused()

    async def test_bad_hash(self):
        self.state.revision.content_sha256='0'*64
        await self.refused()

    async def test_missing_content(self):
        self.state.revision.content=None
        await self.refused()

    async def test_other_competition(self):
        self.state.revision.competition_id='other'
        await self.refused()

    async def test_no_authorization(self):
        await self.refused(auth=False)
        self.assertEqual(self.session.trace,[])

    async def test_inactive(self):
        self.user.is_active=False
        await self.refused()

    async def test_no_application(self):
        self.state.application=None
        await self.refused()

    async def test_foreign_application(self):
        self.state.application.user_id='other'
        await self.refused()

    async def test_application_other_competition(self):
        self.state.application.competition_id='other'
        await self.refused()

    async def test_non_draft(self):
        self.state.application.status='submitted'
        response=await self.request()
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.state.events,[])

    async def test_explicit_required(self):
        for accepted in (None,False,1,'true'):
            body={'revision_id':'synthetic-revision'}
            if accepted is not None: body['accepted']=accepted
            await self.refused(body=body)

    async def test_revision_required(self):
        await self.refused(body={'accepted':True})

    async def test_wrong_revision(self):
        await self.refused(body={'accepted':True,'revision_id':'other'})

    async def test_extra_fields(self):
        for field in ('user_id','actor_user_id','application_id','consent_id','content_sha256',
                      'version','consented_at','acceptance_method','approved'):
            await self.refused(body={'accepted':True,'revision_id':'synthetic-revision',field:'untrusted'})

    async def test_no_trusted_source(self):
        self.assertFalse(api._is_consent_revision_approved(self.state.revision))
        await self.refused(trusted=False,query='?approved=true&test=true&enabled=true')

    async def test_get_default_deny(self):
        await self.refused(method='GET',trusted=False)

    async def test_get_exact_bytes(self):
        response=await self.request(method='GET')
        self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['content_encoding'],'base64')
        self.assertEqual(base64.b64decode(response.json()['content_base64']),self.state.revision.content)
        self.assertEqual(response.json()['content_sha256'],self.state.revision.content_sha256)
        self.assertEqual(self.session.commits,0)
        self.assertEqual(self.session.rollbacks,1)

    async def test_success_and_idempotency(self):
        first=await self.request()
        self.assertEqual(first.status_code,200)
        consent=self.state.consent
        self.assertEqual(consent.actor_user_id,self.user.id)
        self.assertEqual(consent.acceptance_method,'authenticated_explicit_confirmation')
        self.assertEqual(consent.consented_at,self.now)
        self.assertEqual(consent.consent_version,self.state.revision.version)
        event=self.state.events[0]
        self.assertEqual((event.consent_id,event.revision_id,event.actor_user_id),
                         (consent.id,consent.revision_id,self.user.id))
        self.assertEqual(event.created_at,self.now)
        self.assertEqual(event.event_type,'consent_accepted')
        second=await self.request()
        self.assertEqual(second.json(),first.json())
        self.assertEqual(len(self.state.events),1)
        self.assertEqual([t[0] for t in self.session.trace[:4]],
                         [Competition,CompetitionApplication,CompetitionConsentRevision,CompetitionApplicationConsent])
        self.assertTrue(all(t[1] for t in self.session.trace))
        self.assertIn('competition_applications.user_id',self.session.trace[1][2])

    async def test_concurrent_acceptance(self):
        other=MemorySession(self.state)
        self.session.proceed=asyncio.Event()
        # Exercise actual lock contention using events, without time delays.
        app=FastAPI()
        app.include_router(api.router)
        sessions=iter([self.session,other])
        app.dependency_overrides[get_db]=lambda:next(sessions)
        app.dependency_overrides[get_current_user]=lambda:self.user
        with patch.object(api,'_is_consent_revision_approved',return_value=True), \
             patch.object(api,'datetime',wraps=datetime) as clock:
            clock.now.return_value=self.now
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://test') as client:
                async def send():
                    return await client.post(ROOT+'/my-application/consent',json={'accepted':True,'revision_id':'synthetic-revision'})
                first_task=asyncio.create_task(send())
                await self.session.acquired.wait()
                second_task=asyncio.create_task(send())
                await other.attempted.wait()
                self.assertFalse(other.acquired.is_set())
                self.session.proceed.set()
                first,second=await asyncio.gather(first_task,second_task)
        self.assertEqual(first.status_code,200)
        self.assertEqual(second.status_code,200)
        self.assertEqual(first.json(),second.json())
        self.assertEqual(len(self.state.events),1)

    async def test_unique_conflict_safe_refusal(self):
        self.session.unique_conflict=True
        response=await self.refused()
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.session.rollbacks,1)

    async def test_revoked_during_wait(self):
        self.session.after_lock=lambda:setattr(self.state.revision,'revoked_at',self.now)
        await self.refused()

    async def test_switched_during_wait(self):
        self.session.after_lock=lambda:setattr(self.state.competition,'active_consent_revision_id','other')
        await self.refused()

    async def test_effective_changes_during_wait(self):
        self.session.after_lock=lambda:setattr(self.state.revision,'effective_at',self.now+timedelta(days=1))
        await self.refused()

    async def test_audit_failure_rollback(self):
        self.session.fail_audit=True
        with self.assertRaises(RuntimeError): await self.request()
        self.assertIsNone(self.state.consent)
        self.assertEqual(self.state.events,[])
        self.assertEqual(self.session.rollbacks,1)
        self.assertEqual(self.session.commits,0)

    async def test_commit_failure_no_success(self):
        self.session.fail_commit=True
        with self.assertRaises(RuntimeError): await self.request()
        self.assertIsNone(self.state.consent)
        self.assertEqual(self.state.events,[])
        self.assertEqual(self.session.rollbacks,1)

    async def test_legacy_rejected_if_returned(self):
        self.state.consent=NS(application_id='synthetic-application',actor_user_id=None)
        response=await self.request()
        self.assertEqual(response.status_code,409)
        self.assertEqual(self.state.events,[])
        self.assertEqual(self.session.commits,0)

    async def test_submit_still_disabled(self):
        self.assertIsNone(api._approved_submission_consent())
        self.assertFalse(api._is_consent_revision_approved(self.state.revision))


class ConsentUnitTests(unittest.TestCase):
    def test_none_refused(self):
        with self.assertRaises(CompetitionValidationError):
            validate_presentable_revision(NS(active_consent_revision_id=None),None,
                now=datetime.now(timezone.utc),approved=False)

    def test_metadata_is_not_approval(self):
        revision=NS(approval_document_id='SYNTHETIC',approval_details='SYNTHETIC')
        self.assertFalse(api._is_consent_revision_approved(revision))
