"""D12.R25: offline contracts for local historical Mintrud applicability restoration."""
import ast
from pathlib import Path
from types import SimpleNamespace as NS
from uuid import uuid4
import pytest
from app.services.mintrud_local_workflow import _add_legacy_reconcile_info


class ReadOnlySession:
    def __init__(self, event=None):
        self.event = event
        self.calls = 0
    async def scalar(self, stmt):
        self.calls += 1
        return self.event


def make_case(**overrides):
    event_id = str(uuid4())
    ob = NS(status='approved', approved_at=object(),
        approval_snapshot_json={'saved':True}, approval_fingerprint='x'*64,
        approval_invalidated_at=None, approval_event_id=event_id,
        enrollment_id=str(uuid4()))
    for key, value in overrides.items(): setattr(ob,key,value)
    cur=NS(evaluation=NS(status='required'))
    review={'data_eligible':True,'historical_export':False}
    return ob,cur,review


@pytest.mark.asyncio
async def test_only_complete_unexported_approved_can_reconcile():
    ob,cur,review=make_case()
    session=ReadOnlySession()
    await _add_legacy_reconcile_info(session,review,ob,None,cur)
    assert session.calls==1
    assert review['can_reconcile_missing_applicability'] is True
    assert review['reconciliation_approval_event_id']==ob.approval_event_id


@pytest.mark.asyncio
@pytest.mark.parametrize('obchanges,reviewchanges,existing,event',[
    ({'status':'pending_data'},{},False,None),
    ({'approval_invalidated_at':object()},{},False,None),
    ({'approval_event_id':'not-uuid'},{},False,None),
    ({},{'historical_export':True},False,None),
    ({},{'data_eligible':False},False,None),
    ({},{},True,None),
    ({},{},False,'protected-event-id'),
])
async def test_no_reconciliation_for_protected_or_uncertain(obchanges,reviewchanges,existing,event):
    ob,cur,review=make_case(**obchanges)
    review.update(reviewchanges)
    session=ReadOnlySession(event)
    await _add_legacy_reconcile_info(session,review,ob,NS() if existing else None,cur)
    assert review['can_reconcile_missing_applicability'] is False
    assert review['reconciliation_approval_event_id'] is None


def test_reconciliation_route_is_local_and_explicitly_audited():
    root=Path(__file__).resolve().parents[1]
    service=(root/'services/mintrud_local_workflow.py').read_text(encoding='utf-8')
    route=(root/'api/v1/mintrud_local_workflow.py').read_text(encoding='utf-8')
    tree=ast.parse(service)
    f=next(x for x in tree.body if isinstance(x,ast.AsyncFunctionDef)
           and x.name=='reconcile_approved_missing_applicability')
    body=ast.unparse(f)
    assert "fence.require_session(session, 'exclusive')" in body
    assert 'await require_local_workspace(session)' in body
    assert '.with_for_update()' in body
    assert "review['can_reconcile_missing_applicability']" in body
    assert 'RegistryApplicabilityEvent' in body
    assert "action='admin.mintrud_legacy_applicability_reconciled'" in body
    assert 'obligation.status =' not in body
    assert 'session.commit' not in body
    assert "@router.post('/obligations/{obligation_id}/reconcile-applicability')" in route
    assert "if body.confirmed is not True:" in route


def test_new_approval_validates_applicability_before_capture():
    root = Path(__file__).resolve().parents[1]
    source = (root / 'api/v1/admin.py').read_text(encoding='utf-8')
    tree = ast.parse(source)

    handler = next(
        node for node in tree.body
        if isinstance(node, ast.AsyncFunctionDef)
        and node.name == 'approve_admin_mintrud_obligation'
    )

    signature = ast.unparse(handler.args)

    assert 'get_registry_batch_db' in signature
    assert "require_registry_batch_permission('mintrud.approve')" in signature

    calls = [
        node for node in ast.walk(handler)
        if isinstance(node, ast.Call)
    ]

    def unique_call(name):
        found = [
            node for node in calls
            if ast.unparse(node.func) == name
        ]
        assert len(found) == 1, name
        return found[0]

    boundary = unique_call('ensure_mintrud_approval_applicability')
    capture = unique_call('apply_registry_approval')
    commit = unique_call('session.commit')

    assert boundary.lineno < capture.lineno < commit.lineno

    assert any(
        isinstance(node, ast.Await) and node.value is boundary
        for node in ast.walk(handler)
    )

    assert [ast.unparse(x) for x in boundary.args] == [
        'session', 'obligation'
    ]

    assert any(
        keyword.arg == 'actor_id'
        and ast.unparse(keyword.value) == 'str(current_user.id)'
        for keyword in boundary.keywords
    )

    assert "'applicability': applicability_evidence" in ast.unparse(handler)
