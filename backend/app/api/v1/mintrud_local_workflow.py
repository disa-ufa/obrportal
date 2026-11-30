"""Local-only read-only diagnostics and explicitly confirmed rule persistence."""
from uuid import UUID
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.exc import SQLAlchemyError, MultipleResultsFound
from app.api.v1.auth import get_current_user, oauth2_scheme
from app.api.v1.rbac import require_permission, get_user_permission_codes
from app.db.session import engine
from app.models.role import Role, UserRole
from app.services.registry_batch_transaction import get_registry_batch_db
from app.services.registry_release_gate import require_mintrud_batch_exports_enabled
from app.services.mintrud_local_workflow import require_local_workspace, read_review, confirm_review, reconcile_approved_missing_applicability

from app.services.mintrud_read_workspace import require_mintrud_read_workspace

router=APIRouter(prefix='/admin/mintrud/local-workflow',tags=['admin'])
export_router=APIRouter(prefix='/admin/mintrud', tags=['admin'])

from app.db.mintrud_reader import mintrud_readonly_session as readonly_db

async def export_readonly_db():
    async with AsyncSession(engine,autoflush=False,expire_on_commit=False) as session:
        try:
            await session.execute(text('SET TRANSACTION ISOLATION LEVEL REPEATABLE READ READ ONLY'))
            yield session
        finally: await session.rollback()

@export_router.get('/export-status')
async def batch_export_status(
    _=Depends(require_permission('mintrud.export')),
    session=Depends(export_readonly_db),
):
    """Permission and environment only; POST repeats all record-level guards."""
    try:
        await require_mintrud_batch_exports_enabled(session)
    except (HTTPException, SQLAlchemyError, OSError, TimeoutError):
        return {'enabled': False, 'read_only': True,
                'message': 'Разрешение на создание XML не подтверждено.'}
    return {'enabled': True, 'read_only': True,
            'message': 'Создание XML разрешено только для записей, прошедших серверные проверки.'}


@export_router.get('/obligations/{obligation_id}/export-readiness')
async def batch_export_readiness(
    obligation_id: UUID,
    _=Depends(require_permission('mintrud.export')),
    session=Depends(export_readonly_db),
):
    # Row eligibility is read-only. Environment authorization is checked by
    # export-status and again by the actual batch POST.
    try:
        result, obligation, _ = await read_review(session, str(obligation_id), general_export=True)
        raw_event = getattr(obligation, 'approval_event_id', None)
        event_id = str(raw_event) if raw_event is not None else None
        try:
            parsed = UUID(event_id)
            valid_event = parsed.version == 4 and str(parsed) == event_id
        except (ValueError, TypeError, AttributeError):
            valid_event = False

        eligible = result['batch_eligible'] is True and valid_event
        reason = result.get('block_reason')
        if not valid_event and reason in (None, 'registry.approval_history_unverified'):
            reason = 'approval.event_unverified'
        return {
            'obligation_id': str(obligation_id),
            'approval_event_id': event_id if eligible else None,
            'batch_eligible': eligible,
            'block_reason': None if eligible else reason or 'mintrud.readiness_unverified',
            'calculated_decision': result.get('calculated_decision'),
            'issue_codes': list(dict.fromkeys(issue['code'] for issue in result.get('issues', ()))),
            'read_only': True,
            'not_authorization_for_export': True,
        }
    except (ValueError, SQLAlchemyError, OSError, TimeoutError) as exc:
        raise HTTPException(409, 'Готовность к экспорту не подтверждена.') from exc


async def confirm_user(token=Depends(oauth2_scheme),session=Depends(get_registry_batch_db)):
    user=await get_current_user(token=token,session=session)
    codes=await get_user_permission_codes(user,session)
    admin=await session.scalar(select(Role.id).join(UserRole,UserRole.role_id==Role.id).where(UserRole.user_id==user.id,UserRole.organization_id.is_(None),Role.code=='admin').limit(1))
    if admin is None or not {'mintrud.read','mintrud.approve'}.issubset(codes):
        raise HTTPException(403,'Требуется администратор с правами просмотра и утверждения Минтруда.')
    return user

@router.get('/export-status')
async def export_status(_=Depends(require_permission('mintrud.read')),session=Depends(readonly_db)):
    try:
        await require_mintrud_batch_exports_enabled(session)
    except (HTTPException, SQLAlchemyError, OSError, TimeoutError):
        return {'enabled':False,'code':'registry.batch_export.disabled','message':'Создание XML-партий отключено или идентичность локальной базы не подтверждена. Подготовка данных и просмотр истории доступны.','read_only':True}
    return {'enabled':True,'code':'mintrud.local_export.available','message':'Локальное создание XML разрешено. Готовность, применимость, утверждение и история каждой записи проверяются отдельно.','read_only':True}

@router.get('/obligations/{obligation_id}')
async def review(obligation_id:UUID,_=Depends(require_permission('mintrud.read')),session=Depends(readonly_db)):
    try: return (await read_review(session,str(obligation_id)))[0]
    except (ValueError,SQLAlchemyError) as exc:
        raise HTTPException(409,{'code':'mintrud.review_unverified','message':'Достоверность данных не подтверждена. Нужна сверка связей и истории.'}) from exc

class ConfirmRequest(BaseModel):
    model_config=ConfigDict(extra='forbid')
    expected_version:int=Field(ge=0)
    expected_input_fingerprint:str=Field(pattern=r'^[a-f0-9]{64}$')
    confirmed:bool

@router.post('/obligations/{obligation_id}/confirm')
async def confirm(obligation_id:UUID,body:ConfirmRequest,user=Depends(confirm_user),session=Depends(get_registry_batch_db)):
    if body.confirmed is not True: raise HTTPException(422,'Требуется явное подтверждение расчёта.')
    try:
        result=await confirm_review(session,str(obligation_id),body.expected_version,body.expected_input_fingerprint,str(user.id))
        await session.commit()
        return result
    except HTTPException:
        await session.rollback()
        raise
    except (ValueError,SQLAlchemyError) as exc:
        await session.rollback()
        raise HTTPException(409,{'code':'mintrud.review_blocked','message':'Решение не сохранено. Повторите проверку; при наличии утверждения или истории нужна отдельная сверка.'}) from exc

class LegacyReconcileRequest(BaseModel):
    model_config = ConfigDict(extra='forbid')
    expected_input_fingerprint: str = Field(pattern=r'^[a-f0-9]{64}$')
    expected_approval_event_id: UUID
    expected_rule_version: str = Field(min_length=1, max_length=64)
    historical_review_ref: str = Field(min_length=1, max_length=512)
    confirmed: bool = Field(strict=True)


@router.post('/obligations/{obligation_id}/reconcile-applicability')
async def reconcile_approved_applicability(
    obligation_id: UUID,
    body: LegacyReconcileRequest,
    user=Depends(confirm_user),
    session=Depends(get_registry_batch_db),
):
    if body.confirmed is not True:
        raise HTTPException(422, 'Требуется явное подтверждение сверки применимости.')
    try:
        result = await reconcile_approved_missing_applicability(
            session, str(obligation_id), body.expected_input_fingerprint,
            str(body.expected_approval_event_id), str(user.id),
            expected_rule_version=body.expected_rule_version,
            historical_review_ref=body.historical_review_ref,
        )
        await session.commit()
        return result
    except HTTPException:
        await session.rollback()
        raise
    except (ValueError, SQLAlchemyError) as exc:
        await session.rollback()
        raise HTTPException(409, {
            'code': 'mintrud.reconciliation_conflict',
            'message': 'Сверка не выполнена. Обновите состояние, историю и расчёт применимости.',
        }) from exc


@router.get('/missing-applicability-preview')
async def missing_applicability_preview(
    limit: int = Query(25, ge=1, le=100), after_id: UUID | None = None,
    _=Depends(require_permission('mintrud.read')), session=Depends(readonly_db),
):
    """Global aggregate + bounded, cursor-paged review; no reconciliation writes."""
    from app.mintrud_missing_applicability_inventory import INVENTORY_SQL, summarize
    from app.models.registry_obligation import RegistryObligation
    from app.models.registry_applicability import RegistryApplicabilityRecord
    aggregate = summarize((await session.execute(INVENTORY_SQL)).one())
    stmt = select(RegistryObligation.id).where(
        RegistryObligation.registry == 'mintrud', RegistryObligation.status == 'approved',
        ~select(RegistryApplicabilityRecord.id).where(
            RegistryApplicabilityRecord.enrollment_id == RegistryObligation.enrollment_id,
            RegistryApplicabilityRecord.registry == 'mintrud',
        ).exists(),
    ).order_by(RegistryObligation.id).limit(limit + 1)
    if after_id is not None:
        stmt = stmt.where(RegistryObligation.id > str(after_id))
    ids = list((await session.scalars(stmt)).all())
    items = []
    for oid in ids[:limit]:
        try:
            r, ob, cur = await read_review(session, oid)
            items.append({**{k: r.get(k) for k in (
                'obligation_id', 'approval_current', 'historical_export', 'decision_state',
                'calculated_decision', 'rule_code', 'rule_version', 'input_fingerprint',
                'can_reconcile_missing_applicability', 'reconciliation_approval_event_id',
                'historical_rule_review_required', 'reconciliation_block_reason',
            )}, 'enrollment_id': ob.enrollment_id, 'approved_at': ob.approved_at,
                'issues': [issue['code'] for issue in r['issues']],
                'historical_rule_evidence': 'operator_review_required',
                'automatic_recovery_permitted': False})
        except (ValueError, HTTPException, MultipleResultsFound):
            items.append({'obligation_id': oid, 'can_reconcile_missing_applicability': False,
                'reconciliation_block_reason': 'identity_or_review_unverified'})
    return {'summary': aggregate, 'items': items, 'next_cursor': ids[limit-1] if len(ids)>limit else None,
        'read_only': True, 'database_writes': 0, 'automatic_recovery_permitted': False}
