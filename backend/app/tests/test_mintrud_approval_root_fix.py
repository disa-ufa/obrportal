"""Targeted offline approval/reconciliation tests; no DB or live server."""
import os
os.environ['DATABASE_URL'] = 'postgresql+asyncpg://synthetic:synthetic@127.0.0.1:1/never_connect'

import unittest
from contextlib import ExitStack, asynccontextmanager
from datetime import datetime, timezone
from types import SimpleNamespace as NS
from unittest.mock import AsyncMock, Mock, patch
from uuid import uuid4
from fastapi import HTTPException
from app.api.v1 import admin
from app.services import registry_applicability_confirmation as confirmation
from app.services import mintrud_local_workflow as workflow
from app.services import registry_batch_transaction as transaction
from app.services.registry_batch_p0_policy import BatchApplicabilityInput, require_current_registry_batch_applicability
from app.models.audit_event import AuditEvent
from app.models.registry_applicability import RegistryApplicabilityRecord, RegistryApplicabilityEvent


class RootFixTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.ob = NS(id=str(uuid4()),enrollment_id=str(uuid4()),registry='mintrud',
            status='ready',approved_at=None,approved_by_user_id=None,
            approval_snapshot_json=None,approval_fingerprint=None,approval_event_id=None,
            approval_invalidated_at=None,approval_invalidation_reason=None,
            submitted_at=None,accepted_at=None,external_id=None,readiness_errors=[])
        self.current = NS(fingerprint='a'*64,evaluation=NS(registry='mintrud',status='required',
            rule_code='rule',rule_version='v1',reason='required'))
        self.record = NS(id=str(uuid4()),enrollment_id=self.ob.enrollment_id,registry='mintrud',
            decision='required',decision_version=1,source='auto',rule_code='rule',rule_version='v1',
            reason='required',input_fingerprint='a'*64)
        self.session=NS(info={transaction.KEY:NS(require_session=Mock())},
            scalar=AsyncMock(return_value='event-id'),flush=AsyncMock(),add=Mock(),
            execute=AsyncMock(),commit=AsyncMock(),rollback=AsyncMock(),in_transaction=lambda:True)

    async def test_new_approval_boundary_persists_event_and_audit_all_environments(self):
        with patch.object(confirmation,'load_current_registry_applicability_inputs',AsyncMock(return_value=self.current)), \
             patch.object(confirmation,'persist_registry_applicability',AsyncMock(return_value=(self.record,True))) as writer:
            evidence=await confirmation.ensure_mintrud_approval_applicability(self.session,self.ob,actor_id='actor')
        writer.assert_awaited_once()
        self.assertEqual(evidence['applicability_event_id'],'event-id')
        audit=self.session.add.call_args.args[0]
        self.assertIsInstance(audit,AuditEvent)
        self.assertEqual(audit.action,'admin.mintrud_applicability_confirmed')
        self.session.commit.assert_not_called()

    async def test_missing_transaction_denies_before_source_read(self):
        self.session.info.clear()

        with patch.object(
            confirmation,
            'load_current_registry_applicability_inputs',
            AsyncMock()
        ) as reader, patch.object(
            confirmation,
            'persist_registry_applicability',
            AsyncMock()
        ) as writer:

            with self.assertRaises(HTTPException) as exc:
                await confirmation.ensure_mintrud_approval_applicability(
                    self.session, self.ob, actor_id='actor'
                )

            self.assertEqual(
                exc.exception.detail['code'],
                'registry.applicability_transaction_required'
            )

        reader.assert_not_awaited()
        writer.assert_not_awaited()
        self.session.add.assert_not_called()
        self.session.flush.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    async def test_invalid_exclusive_fence_denies_before_source_read(self):
        fence = self.session.info[transaction.KEY]
        fence.require_session.side_effect = RuntimeError('invalid fence')

        with patch.object(
            confirmation,
            'load_current_registry_applicability_inputs',
            AsyncMock()
        ) as reader, patch.object(
            confirmation,
            'persist_registry_applicability',
            AsyncMock()
        ) as writer:

            with self.assertRaisesRegex(RuntimeError, 'invalid fence'):
                await confirmation.ensure_mintrud_approval_applicability(
                    self.session, self.ob, actor_id='actor'
                )

        fence.require_session.assert_called_once_with(
            self.session, 'exclusive'
        )
        reader.assert_not_awaited()
        writer.assert_not_awaited()
        self.session.add.assert_not_called()
        self.session.flush.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    async def test_nonrequired_rule_never_persists_approval(self):
        for decision in ('not_required', 'needs_review'):
            with self.subTest(decision=decision):
                self.current.evaluation.status = decision

                with patch.object(
                    confirmation,
                    'load_current_registry_applicability_inputs',
                    AsyncMock(return_value=self.current)
                ), patch.object(
                    confirmation,
                    'persist_registry_applicability',
                    AsyncMock()
                ) as writer:

                    with self.assertRaises(HTTPException) as exc:
                        await confirmation.ensure_mintrud_approval_applicability(
                            self.session, self.ob, actor_id='actor'
                        )

                    self.assertEqual(
                        exc.exception.detail['code'],
                        'registry.applicability_rule_not_required'
                    )

                writer.assert_not_awaited()

        self.session.add.assert_not_called()
        self.session.flush.assert_not_awaited()
        self.session.commit.assert_not_awaited()

    async def test_missing_applicability_event_denies_approval(self):
        self.session.scalar.return_value = None

        with patch.object(
            confirmation,
            'load_current_registry_applicability_inputs',
            AsyncMock(return_value=self.current)
        ), patch.object(
            confirmation,
            'persist_registry_applicability',
            AsyncMock(return_value=(self.record, True))
        ) as writer:

            with self.assertRaises(HTTPException) as exc:
                await confirmation.ensure_mintrud_approval_applicability(
                    self.session, self.ob, actor_id='actor'
                )

            self.assertEqual(
                exc.exception.detail['code'],
                'registry.applicability_event_missing'
            )

        writer.assert_awaited_once()
        self.session.add.assert_not_called()
        self.session.flush.assert_not_awaited()
        self.session.commit.assert_not_awaited()
        self.assertEqual(self.ob.status, 'ready')

    async def test_approved_missing_cannot_reapprove_or_infer_history(self):
        self.ob.status='approved';self.session.scalar.return_value=None
        with patch.object(confirmation,'load_current_registry_applicability_inputs',AsyncMock(return_value=self.current)), \
             patch.object(confirmation,'persist_registry_applicability',AsyncMock()) as writer:
            with self.assertRaises(HTTPException) as exc:
                await confirmation.ensure_mintrud_approval_applicability(self.session,self.ob,actor_id='actor')
        self.assertIn('missing',exc.exception.detail['code'])
        writer.assert_not_called()

    async def route(self, fail=False):
        # Exercise the actual admin handler and actual request rollback owner.
        enrollment=NS(id=self.ob.enrollment_id,course_id='course',user_id='user')
        self.session.execute.side_effect=[NS(scalar_one_or_none=lambda:enrollment),NS(scalar_one_or_none=lambda:NS())]
        @asynccontextmanager
        async def maker(): yield self.session
        async def persist(**kwargs):
            self.session.add(self.record)
            if fail is True: raise RuntimeError('applicability event insert failed')
            return self.record,True
        def approve(obligation,**kwargs):
            obligation.status='approved';obligation.approved_at=datetime.now(timezone.utc)
            obligation.approved_by_user_id='actor';obligation.approval_fingerprint='b'*64
            return NS(was_reapproval=False)
        with ExitStack() as stack:
            for name,value in dict(
                get_admin_mintrud_obligation_or_404=AsyncMock(return_value=self.ob),
                load_completion_document_context=AsyncMock(return_value=(NS(id='course'),NS(),NS(),None)),
                load_course_mintrud_learn_programs=AsyncMock(return_value=[]),
                resolve_mintrud_reporting_organization=Mock(return_value=None),
                evaluate_registry_readiness=Mock(return_value=NS(is_ready=True,as_error_payload=lambda:[])),
                build_registry_approval_snapshot=Mock(return_value={}),
                apply_registry_approval=Mock(side_effect=approve),
                create_admin_audit_event=AsyncMock(side_effect=RuntimeError('approval audit failed') if fail=='audit' else None),
                get_admin_mintrud_obligation_item_or_404=AsyncMock(return_value='view'),
            ).items(): stack.enter_context(patch.object(admin,name,value))
            stack.enter_context(patch.object(confirmation,'load_current_registry_applicability_inputs',AsyncMock(return_value=self.current)))
            stack.enter_context(patch.object(confirmation,'persist_registry_applicability',AsyncMock(side_effect=persist)))
            stack.enter_context(patch.object(transaction,'AsyncSessionLocal',maker))
            stack.enter_context(patch.object(transaction,'begin_registry_catalog_policy_fence',AsyncMock(return_value=NS(require_session=Mock()))))
            owner=transaction.get_registry_batch_db()
            await anext(owner)
            try:
                result=await admin.approve_admin_mintrud_obligation(self.ob.id,NS(),NS(id='actor'),self.session)
                self.assertEqual(result,'view')
                audit=admin.create_admin_audit_event.call_args.kwargs['payload']
                self.assertEqual(audit['applicability']['applicability_id'],self.record.id)
            finally: await owner.aclose()

    async def test_actual_approve_handler_commits_only_complete_evidence(self):
        await self.route()
        self.session.commit.assert_awaited_once()
        self.assertEqual(self.ob.status,'approved')

    async def test_applicability_failure_rolls_back_request_without_approval(self):
        with self.assertRaisesRegex(RuntimeError,'event insert failed'):
            await self.route(fail=True)
        self.session.commit.assert_not_called()
        self.session.rollback.assert_awaited_once()
        self.assertEqual(self.ob.status,'ready')

    async def test_approval_audit_failure_cannot_commit_partial_decision(self):
        with self.assertRaisesRegex(RuntimeError,'approval audit failed'):
            await self.route(fail='audit')
        self.session.commit.assert_not_called()
        self.session.rollback.assert_awaited_once()

    async def test_historical_reconcile_and_retry_have_no_duplicate_inserts(self):
        self.ob.status='approved';self.ob.approval_event_id=str(uuid4())
        initial={'decision_state':'missing','can_reconcile_missing_applicability':True,
            'reconciliation_approval_event_id':self.ob.approval_event_id}
        self.session.scalar.return_value=self.ob
        def add(obj):
            if isinstance(obj,RegistryApplicabilityRecord): obj.id=self.record.id
        self.session.add.side_effect=add
        with patch.object(workflow,'require_local_workspace',AsyncMock()), \
             patch.object(workflow,'read_review',AsyncMock(return_value=(initial,self.ob,self.current))):
            result=await workflow.reconcile_approved_missing_applicability(self.session,self.ob.id,'a'*64,
                self.ob.approval_event_id,'actor',expected_rule_version='v1',historical_review_ref='commission-review-123')
        self.assertTrue(result['saved'])
        objects=[call.args[0] for call in self.session.add.call_args_list]
        self.assertEqual(sum(isinstance(o,RegistryApplicabilityRecord) for o in objects),1)
        self.assertEqual(sum(isinstance(o,RegistryApplicabilityEvent) for o in objects),1)
        self.assertEqual(sum(isinstance(o,AuditEvent) for o in objects),1)
        self.session.add.reset_mock()
        self.session.scalar.side_effect=[self.ob,self.record,'audit','event']
        replay={**initial,'decision_state':'current','approval_current':True,'historical_export':False}
        with patch.object(workflow,'require_local_workspace',AsyncMock()), \
             patch.object(workflow,'read_review',AsyncMock(return_value=(replay,self.ob,self.current))):
            result=await workflow.reconcile_approved_missing_applicability(self.session,self.ob.id,'a'*64,
                self.ob.approval_event_id,'actor',expected_rule_version='v1',historical_review_ref='commission-review-123')
        self.assertFalse(result['saved']);self.assertTrue(result['idempotent_replay'])
        self.session.add.assert_not_called()
        self.assertEqual(self.ob.status,'approved')

    async def test_unproven_historical_rule_requires_explicit_review(self):
        self.session.scalar.return_value=self.ob
        with patch.object(workflow,'require_local_workspace',AsyncMock()), \
             patch.object(workflow,'read_review',AsyncMock(return_value=({},self.ob,self.current))):
            with self.assertRaises(HTTPException) as exc:
                await workflow.reconcile_approved_missing_applicability(self.session,self.ob.id,'a'*64,
                    'event','actor',expected_rule_version='v1')
        self.assertEqual(exc.exception.detail['code'],'mintrud.historical_rule_review_required')
        self.session.add.assert_not_called()

    def test_missing_decision_stays_blocked_for_xml(self):
        with self.assertRaisesRegex(ValueError,'applicability_missing'):
            require_current_registry_batch_applicability(registry='mintrud',
                entries=[BatchApplicabilityInput(self.ob,None,self.current)])

    async def test_group_preview_is_bounded_and_never_writes(self):
        from app.api.v1.mintrud_local_workflow import missing_applicability_preview
        aggregate=NS(approved_without_decision=3,with_batch_items=0,with_attempts=0,
            with_applicability_events=0,preliminary_no_history=3)
        self.session.execute.return_value=NS(one=lambda:aggregate)
        self.session.scalars=AsyncMock(return_value=NS(all=lambda:['a','b','c']))
        review={'obligation_id':'a','can_reconcile_missing_applicability':True,'issues':[]}
        with patch('app.api.v1.mintrud_local_workflow.read_review',AsyncMock(return_value=(review,self.ob,self.current))):
            result=await missing_applicability_preview(limit=2,after_id=None,_=None,session=self.session)
        self.assertEqual(len(result['items']),2)
        self.assertEqual(result['next_cursor'],'b')
        self.assertEqual(result['summary']['approved_without_decision'],3)
        self.assertIs(result['automatic_recovery_permitted'],False)
        self.session.add.assert_not_called();self.session.commit.assert_not_called()


if __name__=='__main__': unittest.main()
