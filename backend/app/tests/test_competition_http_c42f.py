"""Real FastAPI/JWT/writer smoke with in-memory SQL session double, never PG.

Run in a fresh isolated process. No main.py/startup hooks; dependency get_db
is overridden. Engine connect is patched to fail if accidentally attempted.
"""
import copy
import os
import secrets
import unittest
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace as NS
from unittest.mock import patch

os.environ['DATABASE_URL'] = 'postgresql+asyncpg://synthetic:synthetic@127.0.0.1:1/never_connect'
os.environ['SECRET_KEY'] = secrets.token_urlsafe(32)
os.environ['REDIS_URL'] = 'redis://127.0.0.1:1/0'

import httpx
from fastapi import FastAPI
from sqlalchemy.dialects import postgresql
from sqlalchemy.ext.asyncio import AsyncEngine
from app.api.v1.competition_cabinet import router
from app.db.session import get_db
from app.core.security import create_access_token
from app.models.competition import CompetitionApplication
from app.services import competition_draft_writer_c42d as writer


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
            return Result(rows=[('contest',p['user_id_1'],'competition_participant','approved','verifier',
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


class HttpSmoke(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        now=datetime.now(timezone.utc)
        self.store=NS(data=dict(applications=[],events=[],receipts=[]),fail_audit=False,
            roles={'u1','u2'}, members={'u1'},
            users={uid:NS(id=uid,hashed_password="http-fixture-"+uid,is_active=True,is_email_verified=True) for uid in ('u1','u2')},
            contest=NS(id='contest',status='registration',applications_open_at=now-timedelta(days=1),
                applications_close_at=now+timedelta(days=1)))
        app=FastAPI()
        app.include_router(router,prefix='/api/v1')
        async def session(): yield Session(self.store)
        app.dependency_overrides[get_db]=session
        self.client=httpx.AsyncClient(transport=httpx.ASGITransport(app=app,raise_app_exceptions=False),base_url='http://synthetic.invalid')
        self.engine_patch=patch.object(AsyncEngine,'connect',side_effect=AssertionError('NO DATABASE IO'))
        self.engine_patch.start()
        self.path='/api/v1/competitions/distant-teacher/my-application'
        self.headers={'Authorization':'Bearer '+create_access_token('u1',hashed_password=self.store.users['u1'].hashed_password),'Idempotency-Key':'C42F-request-0001'}
        self.gate=patch.object(writer,'WRITES_ENABLED',True); self.gate.start()

    async def asyncTearDown(self):
        await self.client.aclose(); self.gate.stop(); self.engine_patch.stop()

    async def put(self,payload,key=None):
        headers={**self.headers,**({'Idempotency-Key':key} if key else {})}
        return await self.client.put(self.path+'/draft',json=payload,headers=headers)

    async def test_roundtrip_replay_update_conflict(self):
        created=await self.put({'position':'Учитель'})
        self.assertEqual(created.status_code,200,created.text)
        again=await self.put({'position':'Учитель'})
        self.assertEqual(again.json(),created.json())
        loaded=await self.client.get(self.path,headers=self.headers)
        self.assertEqual(loaded.json(),created.json())
        updated=await self.put({'position':'Методист','expected_version':1},'C42F-request-0002')
        self.assertEqual(updated.status_code,200,updated.text)
        self.assertEqual(updated.json()['version'],2)
        self.assertEqual((await self.put({'position':'Учитель'})).json(),created.json())
        self.assertEqual((await self.put({'position':'Другое'})).status_code,409)
        self.assertEqual((await self.put({'expected_version':1,'position':'Старое'},'C42F-request-0003')).status_code,409)
        self.assertEqual(len(self.store.data['events']),2)
        self.assertEqual(len(self.store.data['receipts']),2)

    async def test_authorization_and_foreign_scope(self):
        self.assertEqual((await self.client.get(self.path)).status_code,401)
        self.assertEqual((await self.client.get(self.path,headers={'Authorization':'Bearer invalid'})).status_code,401)
        self.assertEqual((await self.put({'user_id':'u2'})).status_code,422)
        await self.put({'position':'Чужая анкета'})
        headers={**self.headers,'Authorization':'Bearer '+create_access_token('u2',hashed_password=self.store.users['u2'].hashed_password)}
        response=await self.client.get(self.path,headers=headers)
        self.assertEqual(response.status_code,403,response.text)
        self.assertNotIn('Чужая анкета',response.text)
        self.assertEqual((await self.client.put(self.path+'/draft',headers=headers,json={'expected_version':1,'position':'Подмена'})).status_code,403)
        self.assertEqual(self.store.data['applications'][0].position,'Чужая анкета')
        # Even a confirmed second participant cannot select/update the first owner's row.
        self.store.members.add('u2')
        own=await self.client.get(self.path,headers=headers)
        self.assertEqual(own.status_code,200,own.text)
        self.assertIsNone(own.json())
        self.assertEqual((await self.client.put(self.path+'/draft',headers=headers,
            json={'expected_version':1,'position':'Подмена'})).status_code,409)
        self.assertEqual(self.store.data['applications'][0].position,'Чужая анкета')

    async def test_role_and_email_checked_on_server(self):
        self.store.roles.clear()
        self.assertEqual((await self.put({'position':'Нет роли'})).status_code,403)
        self.store.roles.add('u1')
        self.store.users['u1'].is_email_verified=False
        self.assertEqual((await self.put({'position':'Нет подтверждения'})).status_code,403)
        self.assertEqual(len(self.store.data['applications']),0)

    async def test_atomic_rollback_and_closed_gate(self):
        self.store.fail_audit=True
        self.assertEqual((await self.put({'position':'Ошибка'})).status_code,500)
        self.assertEqual(self.store.data,dict(applications=[],events=[],receipts=[]))
        with patch.object(writer,'WRITES_ENABLED',False):
            self.assertEqual((await self.put({'position':'Запрещено'})).status_code,503)

    async def test_only_draft_routes_prepared(self):
        self.assertEqual(len(router.routes),2)
        response=await self.client.post(self.path+'/submit',headers=self.headers,json={'expected_version':1})
        self.assertEqual(response.status_code,404)


if __name__=='__main__': unittest.main()
