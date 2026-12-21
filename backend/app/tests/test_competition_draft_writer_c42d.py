"""Offline transaction-executor tests; no database or engine."""
import unittest
from dataclasses import replace
from datetime import datetime, timezone, timedelta
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock, patch
from app.services import competition_draft_writer_c42d as w
from app.services.competition_draft_guard_c42a import DraftWriteFacts, OwnedDraftSnapshot
from app.services.competition_role_scope_c41e import GlobalRoleEvidence, MembershipProof, PARTICIPANT_ROLE
from app.services.competition_application_rules import CompetitionValidationError
from app.tests.test_competition_draft_replay_c42c import identity, saved


class WriterTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        now = datetime.now(timezone.utc)
        roles = frozenset({PARTICIPANT_ROLE})
        self.facts = DraftWriteFacts('u-1', 'contest-2027', True, True,
            GlobalRoleEvidence('u-1', True, True, roles),
            MembershipProof('u-1', 'contest-2027', roles, True),
            'registration', now-timedelta(days=1), now+timedelta(days=1), now, True, applications_enabled=True)
        self.session = SimpleNamespace(execute=AsyncMock(), add=Mock(), flush=AsyncMock())
        self.application = SimpleNamespace(id='app-1', competition_id='contest-2027',
            user_id='u-1', status='draft', version=2, position='Учитель',
            municipality=None, organization_name=None)

    def result(self, value):
        return SimpleNamespace(scalar_one_or_none=lambda: value)

    async def save(self, facts=None, application=None, version=None):
        with patch.object(w, 'load_context', AsyncMock(return_value=(facts or self.facts, application))), \
             patch.object(w, 'load_submitted_registration', AsyncMock(return_value=None)):
            # This executor fixture exercises legacy drafts; registration query
            # behavior is exercised independently with real SQL and scoped doubles.
            return await w.save_draft(self.session, actor_id='u-1', changes={'position':'Учитель'},
                expected_version=version, idempotency_key='ABCDEF1234567890')

    async def test_create_event_and_receipt(self):
        self.session.execute.side_effect=[self.result('receipt-1'), self.result('receipt-1')]
        # ORM defaults normally populated by flush; emulate those in this offline test.
        async def flush():
            for call in self.session.add.call_args_list:
                obj=call.args[0]
                if isinstance(obj, w.Application):
                    obj.organization_name=None; obj.municipality=None
        self.session.flush.side_effect=flush
        response=await self.save()
        self.assertEqual(response['version'], 1)
        self.assertEqual(self.session.add.call_count, 2)
        self.assertEqual(self.session.add.call_args.args[0].event_type, 'draft_created')

    async def test_update_cas(self):
        facts=replace(self.facts, existing=OwnedDraftSnapshot('app-1','contest-2027','u-1','draft',1))
        self.session.execute.side_effect=[self.result('receipt-1'), self.result(self.application), self.result('receipt-1')]
        response=await self.save(facts,self.application,1)
        self.assertEqual(response['version'],2)
        sql=str(self.session.execute.call_args_list[1].args[0])
        for field in ('user_id','competition_id','version','status'):
            self.assertIn(field,sql)

    async def test_cas_loser_has_no_event(self):
        facts=replace(self.facts, existing=OwnedDraftSnapshot('app-1','contest-2027','u-1','draft',1))
        self.session.execute.side_effect=[self.result('receipt-1'), self.result(None)]
        with self.assertRaisesRegex(CompetitionValidationError, 'version_conflict'):
            await self.save(facts,self.application,1)
        self.session.add.assert_not_called()

    async def test_replay_has_no_mutation(self):
        row=saved(identity())
        receipt=SimpleNamespace(mappings=lambda: SimpleNamespace(one=lambda: row))
        self.session.execute.side_effect=[self.result(None),receipt]
        response=await self.save()
        self.assertEqual(response,row['response_snapshot'])
        self.session.add.assert_not_called()

    async def test_denied_before_reserving(self):
        for facts in (replace(self.facts,membership=None),replace(self.facts,account_active=False),
                      replace(self.facts,global_roles=None)):
            with self.assertRaises(CompetitionValidationError):
                await self.save(facts)
        self.session.execute.assert_not_called()

    async def test_receipt_failure_propagates(self):
        self.session.execute.side_effect=[self.result('receipt-1'),self.result(None)]
        with self.assertRaisesRegex(CompetitionValidationError,'incomplete'):
            await self.save()

    def test_activation_off(self):
        self.assertIs(w.WRITES_ENABLED,False)

    async def test_reopen_after_registration_closed(self):
        facts=replace(self.facts,competition_status='closed')
        with patch.object(w,'load_context',AsyncMock(return_value=(facts,self.application))):
            result=await w.read_draft(self.session,actor_id='u-1')
        self.assertEqual(result['id'],'app-1')

    async def test_route_rolls_back_executor_failure(self):
        # Exercise actual route transaction wrapper without importing live auth/DB config.
        import ast
        from pathlib import Path
        tree=ast.parse((Path(__file__).parents[1]/'api/v1/competition.py').read_text(encoding='utf-8'))
        node=next(n for n in tree.body if isinstance(n,ast.AsyncFunctionDef) and n.name=='_draft_operation')
        class HttpError(Exception):
            def __init__(self,status,detail):
                self.status_code=status
        from sqlalchemy.exc import IntegrityError
        scope=dict(HTTPException=HttpError,CompetitionValidationError=CompetitionValidationError,IntegrityError=IntegrityError)
        exec(compile(ast.Module(body=[node],type_ignores=[]),'<route-wrapper>','exec'),scope)
        session=SimpleNamespace(commit=AsyncMock(),rollback=AsyncMock())
        with self.assertRaises(HttpError) as error:
            await scope['_draft_operation'](session,'u-1')
        self.assertEqual(error.exception.status_code,503)
        session.commit.assert_not_called()
        with patch.object(w,'WRITES_ENABLED',True),patch.object(w,'save_draft',AsyncMock(side_effect=RuntimeError('audit failure'))):
            with self.assertRaises(RuntimeError):
                await scope['_draft_operation'](session,'u-1',
                    SimpleNamespace(model_dump=lambda **kw: {},expected_version=None),'ABCDEF1234567890')
        session.rollback.assert_awaited_once()
        session.commit.assert_not_called()


if __name__ == '__main__':
    unittest.main()
