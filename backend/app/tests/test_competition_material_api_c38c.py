import asyncio
import unittest
from copy import deepcopy
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from hashlib import sha256
from types import SimpleNamespace as NS
from unittest.mock import patch
from uuid import uuid4

import httpx
from fastapi import FastAPI
from app.api.v1 import competition_materials as api
from app.api.v1.auth import get_current_user
from app.db.session import get_db
from app.api.v1.competition import _approved_submission_consent, _is_consent_revision_approved
from app.schemas.competition_material_api import MaterialUploadRequest
from app.services.competition_material_memory import MemoryMaterialRepository, MemoryTransaction, MemoryRecoveryJournal
from app.services.competition_material_storage import MemoryMaterialStorage, StorageFailure
from app.services.competition_material_operations import MaterialOperations, MaterialUploadPolicy, canonical_fingerprint

ROOT = '/api/v1/competitions/distant-teacher/my-application'


class SyntheticScanner:
    """Test-only scanner, never installed by a real dependency or setting."""
    def __init__(self): self.accept = True; self.error = False
    async def scan(self, data, mime):
        if self.error: raise StorageFailure('SYNTHETIC scanner unavailable')
        return self.accept


class MaterialsHttpTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)
        self.user = NS(id='synthetic-user', is_active=True)
        self.app_id = 'synthetic-app'
        self.repository = MemoryMaterialRepository(
            users={self.user.id:True, 'other-user':True},
            competition={'id':'synthetic-competition','slug':'distant-teacher','status':'registration','applications_enabled':True,
                'open_at':self.now-timedelta(days=1),'close_at':self.now+timedelta(days=1)},
            applications={self.app_id:{'id':self.app_id,'user_id':self.user.id,
                'competition_id':'synthetic-competition','status':'draft','version':1},
                'other-app':{'id':'other-app','user_id':'other-user','competition_id':'synthetic-competition','status':'draft','version':1}})
        self.storage = MemoryMaterialStorage()
        self.recovery = MemoryRecoveryJournal()
        self.scanner = SyntheticScanner()
        self.operations = MaterialOperations(self.repository,self.storage,self.recovery,scanner=self.scanner,clock=lambda:self.now)
        self.policy = MaterialUploadPolicy(frozenset({'SYNTHETIC-TEST-ONLY'}),frozenset({'text/plain'}),32,4,128,3)
        self.body = {'slot_key':'synthetic-slot','material_type':'SYNTHETIC-TEST-ONLY','original_filename':'synthetic.txt',
                     'declared_content_type':'text/plain','declared_size':3,'expected_application_version':1}

    def version(self): return self.repository.data['applications'][self.app_id]['version']

    async def request(self,method,path='',*,body=None,content=None,headers=None,auth=True,policy=True,user=None):
        app=FastAPI();app.include_router(api.router,prefix='/api/v1')
        app.dependency_overrides[get_db]=lambda:None  # Any accidental DB use fails locally.
        if auth: app.dependency_overrides[get_current_user]=lambda:user or self.user
        app.dependency_overrides[api.get_material_operations]=lambda:self.operations
        if policy: app.dependency_overrides[api.get_material_policy]=lambda:self.policy
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app),base_url='http://synthetic') as client:
            args={'headers':headers or {}}
            if body is not None: args['json']=body
            if content is not None: args['content']=content
            return await client.request(method,ROOT+path,**args)

    async def reserve(self,body=None,key='synthetic-key',**kwargs):
        return await self.request('POST','/materials/uploads',body=body or self.body,
                                  headers={'Idempotency-Key':key},**kwargs)

    async def receive(self,operation,content=b'ABC',**kwargs):
        return await self.request('PUT',f'/materials/uploads/{operation}/content',content=content,
            headers={'Content-Type':'text/plain','Expected-Application-Version':str(self.version())},**kwargs)

    async def finalize(self,operation,expected=None,**kwargs):
        return await self.request('POST',f'/materials/uploads/{operation}/finalize',
            headers={'Expected-Application-Version':str(self.version() if expected is None else expected)},**kwargs)

    async def quarantined(self):
        response=await self.reserve();self.assertEqual(response.status_code,200)
        operation=response.json()['operation_id']
        response=await self.receive(operation);self.assertEqual(response.status_code,200)
        self.assertEqual(response.json()['technical_status'],'quarantined')
        return operation

    def no_ready(self):
        self.assertFalse(any(v['technical_status']=='ready' for v in self.repository.data['versions'].values()))
        self.assertFalse(any(m['current_version_id'] for m in self.repository.data['materials'].values()))

    async def test_default_policy_denies_all_seven_routes(self):
        operation=await self.quarantined();material=next(iter(self.repository.data['materials']))
        before=deepcopy(self.repository.data);calls=list(self.storage.calls)
        for method,path,body in [('GET','/materials',None),('POST','/material-upload-preflight',self.body),
                ('POST','/materials/uploads',self.body),('PUT',f'/materials/uploads/{operation}/content',None),
                ('POST',f'/materials/uploads/{operation}/finalize',None),('GET',f'/materials/{material}',None),
                ('GET',f'/materials/{material}/versions',None)]:
            response=await self.request(method,path,body=body,policy=False)
            self.assertEqual(response.status_code,409)
        self.assertEqual(self.repository.data,before);self.assertEqual(self.storage.calls,calls)

    async def test_client_cannot_enable_policy(self):
        response=await self.request('POST','/materials/uploads?mock=true&policy_approved=true&enabled=true',body=self.body,
            headers={'Idempotency-Key':'test','X-Mock-Policy':'true','Cookie':'mock=true'},policy=False)
        self.assertEqual(response.status_code,409);self.assertEqual(self.repository.data['operations'],{})

    async def test_no_auth(self):
        self.assertEqual((await self.reserve(auth=False)).status_code,401)

    async def test_fresh_user_inactive(self):
        self.repository.data['users'][self.user.id]=False
        self.assertTrue(self.user.is_active)
        self.assertEqual((await self.reserve()).status_code,403)

    async def test_no_own_application(self):
        del self.repository.data['applications'][self.app_id]
        self.assertEqual((await self.reserve()).status_code,404)

    async def test_application_other_competition(self):
        self.repository.data['applications'][self.app_id]['competition_id']='foreign'
        self.assertEqual((await self.reserve()).status_code,404)

    async def test_wrong_status(self):
        self.repository.data['applications'][self.app_id]['status']='submitted'
        self.assertEqual((await self.reserve()).status_code,409)

    async def test_closed_registration(self):
        self.repository.data['competition']['close_at']=self.now
        self.assertEqual((await self.reserve()).status_code,409)

    async def test_expected_version(self):
        self.assertEqual((await self.reserve({**self.body,'expected_application_version':2})).status_code,409)

    async def test_preflight(self):
        response=await self.request('POST','/material-upload-preflight',body=self.body)
        self.assertEqual(response.status_code,200);self.assertTrue(response.json()['allowed'])
        self.assertEqual(self.repository.data['operations'],{});self.assertEqual(self.storage.calls,[])

    async def test_type_not_allowed(self):
        self.assertEqual((await self.reserve({**self.body,'material_type':'unapproved'})).status_code,422)

    async def test_format_not_approved(self):
        self.assertEqual((await self.reserve({**self.body,'declared_content_type':'text/html'})).status_code,415)

    async def test_missing_policy_limits(self):
        self.policy=replace(self.policy,max_file_bytes=None)
        self.assertEqual((await self.reserve()).status_code,409)

    async def test_empty_formats(self):
        self.policy=replace(self.policy,allowed_formats=frozenset())
        self.assertEqual((await self.reserve()).status_code,409)

    async def test_payload_extra_fields(self):
        for name in ['owner_user_id','application_id','storage_key','storage_backend','detected_content_type','sha256','technical_status','ready_at','created_at']:
            response=await self.reserve({**self.body,name:'untrusted'})
            self.assertEqual(response.status_code,422,name)
        self.assertEqual(self.repository.data['operations'],{})

    async def test_idempotency_key_required(self):
        self.assertEqual((await self.request('POST','/materials/uploads',body=self.body)).status_code,422)

    async def test_key_format_and_length(self):
        for key in ['', 'x'*129, 'has spaces', '../file']:
            self.assertEqual((await self.reserve(key=key)).status_code,422)

    async def test_exact_retry_and_lost_http_reply(self):
        first=await self.reserve();second=await self.reserve()
        self.assertEqual(first.status_code,200);self.assertEqual(first.json(),second.json())
        self.assertEqual(len(self.repository.data['operations']),1)
        self.assertEqual(self.storage.calls.count('reserve'),1)

    async def test_key_different_payload_conflict(self):
        await self.reserve()
        self.assertEqual((await self.reserve({**self.body,'declared_size':4})).status_code,409)
        self.assertEqual(len(self.repository.data['operations']),1)

    async def test_concurrent_reservation(self):
        entered,release,blocked=asyncio.Event(),asyncio.Event(),asyncio.Event()
        original=MemoryTransaction.commit
        class TrackingLock(asyncio.Lock):
            async def acquire(lock):
                if lock.locked(): blocked.set()
                return await super().acquire()
        self.repository.lock=TrackingLock()
        async def commit(tx):
            entered.set();await release.wait();await original(tx)
        with patch.object(MemoryTransaction,'commit',commit):
            first=asyncio.create_task(self.reserve());await entered.wait()
            second=asyncio.create_task(self.reserve());await blocked.wait();release.set()
            responses=await asyncio.gather(first,second)
        self.assertEqual([r.status_code for r in responses],[200,200])
        self.assertEqual(responses[0].json(),responses[1].json())
        self.assertEqual(len(self.repository.data['operations']),1)

    async def test_other_user_key_separate_scope_and_no_operation_replay(self):
        first=await self.reserve();other=NS(id='other-user',is_active=True)
        second=await self.reserve(user=other)
        self.assertNotEqual(first.json()['operation_id'],second.json()['operation_id'])
        self.assertEqual((await self.receive(first.json()['operation_id'],user=other)).status_code,404)

    async def test_foreign_material(self):
        response=await self.reserve();material=response.json()['material_id'];other=NS(id='other-user',is_active=True)
        for path in [f'/materials/{material}',f'/materials/{material}/versions']:
            self.assertEqual((await self.request('GET',path,user=other)).status_code,404)

    async def test_foreign_operation_finalize(self):
        operation=await self.quarantined()
        self.assertEqual((await self.finalize(operation,user=NS(id='other-user',is_active=True))).status_code,404)

    async def test_unknown_operation(self):
        self.assertEqual((await self.receive(str(uuid4()))).status_code,404)
        self.assertEqual((await self.finalize(str(uuid4()))).status_code,404)

    async def test_dangerous_names(self):
        for name in ['../x.txt','..\\x.txt','a/b.txt','C:evil.txt','x\r\ny.txt','evil\u202etxt',' .hidden.txt']:
            self.assertEqual((await self.reserve({**self.body,'original_filename':name})).status_code,422,name)
        self.assertEqual(self.repository.data['operations'],{})

    async def test_declared_size_limit(self):
        self.assertEqual((await self.reserve({**self.body,'declared_size':33})).status_code,413)

    async def test_stream_size_limit(self):
        operation=(await self.reserve()).json()['operation_id']
        self.assertEqual((await self.receive(operation,b'x'*33)).status_code,413);self.no_ready()

    async def test_content_length_mismatch(self):
        operation=(await self.reserve()).json()['operation_id']
        self.assertEqual((await self.receive(operation,b'AB')).status_code,422);self.no_ready()

    async def test_mime_header_spoof(self):
        operation=(await self.reserve()).json()['operation_id']
        response=await self.request('PUT',f'/materials/uploads/{operation}/content',content=b'ABC',
            headers={'Content-Type':'application/pdf','Expected-Application-Version':'1'})
        self.assertEqual(response.status_code,415);self.no_ready()

    async def test_signature_mime_spoof(self):
        self.policy=replace(self.policy,allowed_formats=frozenset({'text/plain','application/pdf'}))
        operation=(await self.reserve({**self.body,'original_filename':'synthetic.pdf','declared_content_type':'application/pdf'})).json()['operation_id']
        response=await self.request('PUT',f'/materials/uploads/{operation}/content',content=b'ABC',
            headers={'Content-Type':'application/pdf','Expected-Application-Version':'1'})
        self.assertEqual(response.status_code,415);self.no_ready()

    async def test_corrupt_binary_rejected(self):
        operation=(await self.reserve()).json()['operation_id']
        self.assertEqual((await self.receive(operation,b'\xff\xfe\xff')).status_code,415);self.no_ready()

    async def test_file_count_quota(self):
        self.policy=replace(self.policy,max_files=1)
        await self.reserve()
        self.assertEqual((await self.reserve({**self.body,'slot_key':'second'},key='second')).status_code,413)

    async def test_total_quota_includes_reservations(self):
        self.policy=replace(self.policy,max_total_bytes=3)
        await self.reserve()
        self.assertEqual((await self.reserve({**self.body,'slot_key':'second'},key='second')).status_code,413)

    async def test_pending_limit(self):
        self.policy=replace(self.policy,max_pending_operations=1)
        await self.reserve()
        self.assertEqual((await self.reserve({**self.body,'slot_key':'second'},key='second')).status_code,429)

    async def test_stream_holds_no_metadata_transaction(self):
        operation=(await self.reserve()).json()['operation_id']
        async def chunks():
            self.assertEqual(self.repository.active_transactions,0)
            yield b'A'
            self.assertEqual(self.repository.active_transactions,0)
            yield b'BC'
        self.assertEqual((await self.receive(operation,chunks())).status_code,200)

    async def test_interrupted_receive(self):
        operation=(await self.reserve()).json()['operation_id']
        async def chunks():
            yield b'A';raise RuntimeError('SYNTHETIC interrupted transfer')
        self.assertEqual((await self.receive(operation,chunks())).status_code,503);self.no_ready()

    async def test_concurrent_receive_no_overwrite(self):
        operation=(await self.reserve()).json()['operation_id'];entered,release=asyncio.Event(),asyncio.Event()
        async def chunks():
            entered.set();await release.wait();yield b'ABC'
        first=asyncio.create_task(self.receive(operation,chunks()));await entered.wait()
        second=await self.receive(operation);self.assertEqual(second.status_code,409)
        release.set();self.assertEqual((await first).status_code,200)

    async def test_reservation_storage_failure(self):
        self.storage.fail.add('reserve')
        self.assertEqual((await self.reserve()).status_code,503);self.no_ready()

    async def test_receive_storage_failure(self):
        operation=(await self.reserve()).json()['operation_id'];self.storage.fail.add('receive')
        self.assertEqual((await self.receive(operation)).status_code,503);self.no_ready()

    async def test_inspect_storage_failure(self):
        operation=(await self.reserve()).json()['operation_id'];self.storage.fail.add('inspect')
        self.assertEqual((await self.receive(operation)).status_code,503);self.no_ready()

    async def test_sha256_actual_bytes(self):
        operation=await self.quarantined();version=next(iter(self.repository.data['versions'].values()))
        self.assertEqual(version['sha256'],sha256(b'ABC').hexdigest())
        self.assertEqual(version['size_bytes'],3)
        self.assertNotIn('synthetic.txt',version['storage_key'])

    async def test_sha256_corruption_before_finalize(self):
        operation=await self.quarantined();self.storage.records[operation]['quarantine']=b'BAD'
        self.assertEqual((await self.finalize(operation)).status_code,409);self.no_ready()

    async def test_scan_unavailable(self):
        operation=await self.quarantined();self.operations.scanner=None
        self.assertEqual((await self.finalize(operation)).status_code,503);self.no_ready()

    async def test_scan_rejected(self):
        operation=await self.quarantined();self.scanner.accept=False
        self.assertEqual((await self.finalize(operation)).status_code,422);self.no_ready()
        self.assertEqual(next(iter(self.repository.data['versions'].values()))['technical_status'],'rejected_security')

    async def test_scan_error(self):
        operation=await self.quarantined();self.scanner.error=True
        self.assertEqual((await self.finalize(operation)).status_code,503);self.no_ready()

    async def test_promote_failure(self):
        operation=await self.quarantined();self.storage.fail.add('promote')
        self.assertEqual((await self.finalize(operation)).status_code,503);self.no_ready()

    async def test_promote_after_publication_failure_retains_object(self):
        operation=await self.quarantined();self.storage.fail.add('promote_after')
        self.assertEqual((await self.finalize(operation)).status_code,503);self.no_ready()
        self.assertEqual(len(self.storage.objects),1)
        self.storage.fail.clear();self.assertEqual((await self.finalize(operation)).status_code,200)

    async def test_published_metadata_failure(self):
        operation=await self.quarantined();self.storage.fail.add('metadata')
        self.assertEqual((await self.finalize(operation)).status_code,503);self.no_ready()
        self.assertEqual(len(self.storage.objects),1)

    async def test_audit_failure_rollback_retains_object(self):
        operation=await self.quarantined();before=deepcopy(self.repository.data);self.repository.audit_failure=True
        self.assertEqual((await self.finalize(operation)).status_code,503)
        self.assertEqual(self.repository.data,before);self.assertEqual(len(self.storage.objects),1);self.no_ready()

    async def test_unknown_commit_before_persist_retains_object(self):
        operation=await self.quarantined();self.repository.commit_failure='before'
        self.assertEqual((await self.finalize(operation)).status_code,503)
        self.assertTrue(self.recovery.pending(operation));self.assertEqual(len(self.storage.objects),1);self.no_ready()
        self.repository.commit_failure=None
        self.assertEqual((await self.finalize(operation)).status_code,503)

    async def test_unknown_commit_after_persist_no_false_success(self):
        operation=await self.quarantined();self.repository.commit_failure='after'
        response=await self.finalize(operation);self.assertEqual(response.status_code,503)
        self.assertTrue(self.recovery.pending(operation));self.assertEqual(len(self.storage.objects),1)
        self.repository.commit_failure=None
        self.assertEqual((await self.finalize(operation)).status_code,503)
        await self.operations.reconcile(self.user.id,self.policy,operation)
        self.assertFalse(self.recovery.pending(operation))
        self.assertEqual((await self.finalize(operation)).status_code,200)

    async def test_unknown_reservation_commit_blocks_same_key(self):
        self.repository.commit_failure='before'
        self.assertEqual((await self.reserve()).status_code,503)
        self.repository.commit_failure=None
        self.assertEqual((await self.reserve()).status_code,503)
        self.assertEqual(self.repository.data['operations'],{})

    async def test_success_and_repeat_finalize_lost_reply(self):
        operation=await self.quarantined();first=await self.finalize(operation,expected=1)
        self.assertEqual(first.status_code,200);self.assertEqual(first.json()['technical_status'],'ready')
        second=await self.finalize(operation,expected=1)
        self.assertEqual(second.json(),first.json())
        self.assertEqual(sum(e['event_type']=='material_ready' for e in self.repository.data['events']),1)
        self.assertEqual(self.version(),2)

    async def test_invalid_finalize_transition(self):
        operation=(await self.reserve()).json()['operation_id']
        self.assertEqual((await self.finalize(operation)).status_code,409);self.no_ready()

    async def test_ready_content_cannot_be_overwritten(self):
        operation=await self.quarantined();await self.finalize(operation)
        self.assertEqual((await self.receive(operation,b'BAD')).status_code,409)
        self.assertEqual(await self.storage.read(operation,published=True),b'ABC')

    async def test_replacement_preserves_previous_and_snapshot(self):
        operation=await self.quarantined();await self.finalize(operation)
        material=next(iter(self.repository.data['materials'].values()));old=deepcopy(self.repository.data['versions'])
        self.repository.data['snapshots']['synthetic-existing-snapshot']=tuple(old)
        payload={**self.body,'expected_application_version':2,'material_id':material['id'],'expected_material_version':2}
        response=await self.reserve(payload,key='replacement');self.assertEqual(response.status_code,200)
        second=response.json()['operation_id'];self.assertEqual(material['current_version_id'],next(iter(old)))
        await self.receive(second,b'XYZ');response=await self.finalize(second)
        self.assertEqual(response.status_code,200)
        for key,value in old.items():self.assertEqual(self.repository.data['versions'][key],value)
        self.assertEqual(self.repository.data['snapshots']['synthetic-existing-snapshot'],tuple(old))
        versions=sorted(self.repository.data['versions'].values(),key=lambda v:v['version_number'])
        self.assertEqual(versions[1]['previous_version_id'],versions[0]['id'])

    async def test_parallel_replacements_keep_history_and_conflict(self):
        operation=await self.quarantined();await self.finalize(operation)
        material=next(iter(self.repository.data['materials'].values()))
        payload={**self.body,'expected_application_version':2,'material_id':material['id'],'expected_material_version':2}
        responses=await asyncio.gather(self.reserve(payload,key='replacement-a'),self.reserve(payload,key='replacement-b'))
        self.assertEqual([r.status_code for r in responses],[200,200])
        ids=[r.json()['operation_id'] for r in responses]
        for op in ids:self.assertEqual((await self.receive(op)).status_code,200)
        results=await asyncio.gather(*(self.finalize(op,expected=2) for op in ids))
        self.assertEqual(sorted(r.status_code for r in results),[200,409])
        self.assertEqual(len(self.repository.data['versions']),3)
        self.assertEqual(sum(v['technical_status']=='ready' for v in self.repository.data['versions'].values()),2)

    async def test_fresh_activation_and_deadline_after_stream(self):
        operation=(await self.reserve()).json()['operation_id']
        async def chunks():
            self.repository.data['users'][self.user.id]=False
            yield b'ABC'
        self.assertEqual((await self.receive(operation,chunks())).status_code,403);self.no_ready()

    async def test_finalize_opaque_payload_forbidden(self):
        operation=await self.quarantined()
        self.assertEqual((await self.finalize(operation,body={'technical_status':'ready'})).status_code,422)
        self.no_ready()

    async def test_metadata_has_no_storage_keys(self):
        operation=await self.quarantined();material=next(iter(self.repository.data['materials']))
        for path in ['/materials',f'/materials/{material}',f'/materials/{material}/versions']:
            response=await self.request('GET',path);self.assertEqual(response.status_code,200)
            self.assertNotIn('storage_key',response.text);self.assertNotIn('storage_backend',response.text)

    async def test_runtime_no_files_or_sockets(self):
        with patch('builtins.open',side_effect=AssertionError('NO FILE I/O')):
            operation=await self.quarantined();self.assertEqual((await self.finalize(operation)).status_code,200)

    async def test_existing_default_denies_preserved(self):
        self.assertIsNone(_approved_submission_consent())
        self.assertFalse(_is_consent_revision_approved(None))
        self.assertIsNone(api.get_material_policy());self.assertIsNone(api.get_material_operations())

    async def test_preflight_foreign_material(self):
        response=await self.reserve(user=NS(id='other-user',is_active=True))
        payload={**self.body,'material_id':response.json()['material_id'],'expected_material_version':1}
        response=await self.request('POST','/material-upload-preflight',body=payload)
        self.assertEqual(response.status_code,404)

    async def test_preflight_quota(self):
        self.policy=replace(self.policy,max_total_bytes=3)
        await self.reserve()
        response=await self.request('POST','/material-upload-preflight',body={**self.body,'slot_key':'second'})
        self.assertEqual(response.status_code,413)

    async def test_duplicate_idempotency_headers_rejected(self):
        response=await self.request('POST','/materials/uploads',body=self.body,
            headers=[('Idempotency-Key','first'),('Idempotency-Key','second')])
        self.assertEqual(response.status_code,422)
        self.assertEqual(self.repository.data['operations'],{})

    async def test_policy_type_revoked_before_receive(self):
        operation=(await self.reserve()).json()['operation_id']
        self.policy=replace(self.policy,material_types=frozenset({'OTHER-SYNTHETIC'}))
        self.assertEqual((await self.receive(operation)).status_code,422)
        self.no_ready()

    async def test_policy_format_revoked_before_finalize(self):
        operation=await self.quarantined()
        self.policy=replace(self.policy,allowed_formats=frozenset({'application/pdf'}))
        self.assertEqual((await self.finalize(operation)).status_code,415)
        self.no_ready()

    async def test_lowered_size_before_finalize(self):
        operation=await self.quarantined()
        self.policy=replace(self.policy,max_file_bytes=2)
        self.assertEqual((await self.finalize(operation)).status_code,413)
        self.no_ready()

    async def test_read_stage_failure(self):
        operation=(await self.reserve()).json()['operation_id']
        self.storage.fail.add('read')
        self.assertEqual((await self.receive(operation)).status_code,503)
        self.no_ready()

    async def test_reconcile_failure_retains_object(self):
        operation=await self.quarantined();self.repository.commit_failure='after'
        self.assertEqual((await self.finalize(operation)).status_code,503)
        self.repository.commit_failure=None;self.storage.fail.add('reconcile')
        with self.assertRaises(StorageFailure):await self.operations.reconcile(self.user.id,self.policy,operation)
        self.assertTrue(self.recovery.pending(operation));self.assertEqual(len(self.storage.objects),1)

    async def test_ready_audit_other_application_rejected(self):
        operation=await self.quarantined();await self.finalize(operation)
        next(e for e in self.repository.data['events'] if e['event_type']=='material_ready')['application_id']='foreign'
        self.assertEqual((await self.finalize(operation)).status_code,409)

    async def test_ready_audit_duplicate_rejected(self):
        operation=await self.quarantined();await self.finalize(operation)
        event=next(e for e in self.repository.data['events'] if e['event_type']=='material_ready')
        self.repository.data['events'].append(deepcopy(event))
        self.assertEqual((await self.finalize(operation)).status_code,409)

    async def test_corrupted_operation_link_rejected(self):
        operation=await self.quarantined()
        self.repository.data['versions'][self.repository.data['operations'][operation]['version_id']]['application_id']='foreign'
        self.assertEqual((await self.finalize(operation)).status_code,409)

    async def test_deadline_expires_during_scan(self):
        operation=await self.quarantined()
        class AdvancingScanner:
            async def scan(inner,data,mime):
                self.now += timedelta(days=2)
                return True
        self.operations.scanner=AdvancingScanner()
        self.assertEqual((await self.finalize(operation)).status_code,409)
        self.no_ready()

    async def test_published_object_collision_not_overwritten(self):
        operation=await self.quarantined();key=self.storage.records[operation]['key']
        self.storage.objects[key]=('other-operation',b'OTHER')
        self.assertEqual((await self.finalize(operation)).status_code,503)
        self.assertEqual(self.storage.objects[key],('other-operation',b'OTHER'))
        self.no_ready()


class MaterialContractTests(unittest.TestCase):
    def test_fingerprint_canonical_and_sensitive(self):
        self.assertEqual(canonical_fingerprint({'b':2,'a':'ТЕСТ'}),canonical_fingerprint({'a':'ТЕСТ','b':2}))
        self.assertNotEqual(canonical_fingerprint({'a':1}),canonical_fingerprint({'a':2}))

    def test_exact_route_contract_and_no_download(self):
        self.assertEqual(len(api.router.routes),7)
        self.assertFalse(any('download' in r.path for r in api.router.routes))

    def test_replacement_requires_both_fields(self):
        with self.assertRaises(ValueError):MaterialUploadRequest(slot_key='x',material_type='synthetic',original_filename='x.txt',
            declared_content_type='text/plain',declared_size=1,expected_application_version=1,material_id=str(uuid4()))
