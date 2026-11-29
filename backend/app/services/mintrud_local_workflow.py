"""Local Mintrud review. Reads never persist; confirmation uses the existing writer."""
from datetime import datetime, timezone
from uuid import UUID
from sqlalchemy import select, text
from sqlalchemy.orm import load_only
from fastapi import HTTPException
from app.core.config import settings
from app.models.registry_obligation import RegistryObligation, RegistrySubmissionAttempt
from app.models.registry_applicability import RegistryApplicabilityRecord, RegistryApplicabilityEvent
from app.models.registry_submission_batch import RegistrySubmissionBatchItem
from app.models.enrollment import Enrollment
from app.models.course import Course
from app.models.user import User
from app.models.learner_profile import LearnerProfile
from app.models.mintrud_registry_context import MintrudRegistryContext
from app.models.mintrud_learn_program import MintrudLearnProgram, CourseMintrudLearnProgram
from app.models.audit_event import AuditEvent
from app.services.registry_applicability_db_inputs import load_current_registry_applicability_inputs
from app.services.registry_applicability_writer import persist_registry_applicability, PROTECTED_LIFECYCLE_STATUSES
from app.services.registry_applicability_export_guard import RegistryApplicabilityGateError
from app.services.registry_batch_p0_policy import BatchApplicabilityInput, require_current_registry_batch_applicability
from app.services.compliance_registry_approval import build_registry_approval_snapshot, evaluate_registry_approval
from app.services.compliance_registry_readiness import evaluate_registry_readiness
from app.services.mintrud_reporting_organization import resolve_mintrud_reporting_organization
from app.services.mintrud_protocol_export_preview import _xml_input_issues
from app.services.registry_batch_transaction import KEY
from app.services.registry_batch_replay import require_unexported_approval_events

DB='obrportal_m4p9_workspace_20261111'
HOST='obr-m4p9-20261111-pg'
ROLE='obrportal_m4p9_login'

def deny(code, message):
    raise HTTPException(409, {'code':code,'message':message})

async def require_local_workspace(session):
    url=session.get_bind().engine.url
    if (settings.environment!='local' or settings.production_exports_enabled or
        url.drivername!='postgresql+asyncpg' or url.host!=HOST or url.port!=5432 or
        url.database!=DB or url.username!=ROLE or url.query):
        deny('mintrud.workspace_unverified','Локальная рабочая база не подтверждена.')
    row=(await session.execute(text("SELECT current_database(), current_user, rolsuper OR rolcreatedb OR rolcreaterole OR rolreplication OR rolbypassrls FROM pg_roles WHERE rolname=current_user"))).one()
    if tuple(row)!=(DB,ROLE,False):
        deny('mintrud.workspace_unverified','Локальная рабочая база или ограниченная роль не подтверждена.')

PROTECTED_FIELDS=('approved_at','approved_by_user_id','approval_snapshot_json','approval_fingerprint','approval_event_id','approval_invalidated_at','submitted_at','accepted_at','external_id')

def review_policy(obligation, decision, current, has_history):
    protected=(has_history or obligation.status in PROTECTED_LIFECYCLE_STATUSES or
               any(getattr(obligation,k,None) is not None for k in PROTECTED_FIELDS))
    current_match=bool(decision and decision.input_fingerprint==current.fingerprint and
                       decision.rule_code==current.evaluation.rule_code and decision.rule_version==current.evaluation.rule_version and
                       decision.decision==current.evaluation.status and decision.source=='auto')
    reason=('Сохранённое решение актуально.' if current_match else
            'Есть утверждение или история. Нужна отдельная сверка; повторное утверждение запрещено.' if protected else
            'Ручное или историческое решение нельзя заменять автоматическим.' if decision and decision.source!='auto' else
            'Правило требует отдельного рассмотрения; автоматическое решение не сохраняется.' if current.evaluation.status=='needs_review' else
            'Решение устарело. Проверьте расчёт перед сохранением.' if decision else
            'Решение отсутствует. Проверьте расчёт перед сохранением.')
    return dict(decision_state='current' if current_match else 'stale' if decision else 'missing',
                decision_version=decision.decision_version if decision else 0,
                calculated_decision=current.evaluation.status, rule_code=current.evaluation.rule_code,
                rule_version=current.evaluation.rule_version, rule_reason=current.evaluation.reason,
                input_fingerprint=current.fingerprint, protected_history=bool(protected),
                can_save=not protected and not current_match and (decision is None or decision.source=='auto') and current.evaluation.status in ('required','not_required'),
                message=reason)

def _canonical_approval_event(obligation):
    raw = getattr(obligation, 'approval_event_id', None)
    if not isinstance(raw, str):
        return None
    try:
        parsed = UUID(raw)
    except (ValueError, TypeError, AttributeError):
        return None
    return raw if parsed.version == 4 and str(parsed) == raw else None


async def _add_legacy_reconcile_info(session, result, obligation, decision, current):
    """Never grant export here; expose only an explicitly confirmable local repair."""
    if settings.environment == 'production':
        result.update(can_save=False, can_reconcile_missing_applicability=False,
            reconciliation_approval_event_id=None,
            historical_rule_review_required=decision is None,
            reconciliation_block_reason='mintrud.production_read_only',
            message='В production доступен только просмотр. Сохранение и историческое восстановление здесь отключены.')
        return
    result['can_reconcile_missing_applicability'] = False
    result['reconciliation_approval_event_id'] = None
    result['historical_rule_review_required'] = decision is None
    result['reconciliation_block_reason'] = ('applicability.already_present' if decision is not None else
        'approval.not_current' if not result.get('approval_current', True) else
        'history.export_present' if result.get('historical_export') else
        'data.not_ready' if not result.get('data_eligible') else
        'rule.not_required' if current.evaluation.status != 'required' else
        'approval.evidence_missing')
    event_id = _canonical_approval_event(obligation)
    candidate = (
        decision is None and
        obligation.status == 'approved' and
        obligation.approved_at is not None and
        obligation.approval_snapshot_json is not None and
        bool(obligation.approval_fingerprint) and
        obligation.approval_invalidated_at is None and
        current.evaluation.status == 'required' and
        result.get('data_eligible') is True and
        result.get('historical_export') is False and
        event_id is not None
    )
    if not candidate:
        return
    # Even without a current row, historical event evidence is protected.
    prior_event = await session.scalar(
        select(RegistryApplicabilityEvent.id).where(
            RegistryApplicabilityEvent.enrollment_id == obligation.enrollment_id,
            RegistryApplicabilityEvent.registry == 'mintrud',
        ).limit(1)
    )
    if prior_event is not None:
        result['reconciliation_block_reason'] = 'applicability.event_history_present'
        return
    result['reconciliation_block_reason'] = None
    result['can_reconcile_missing_applicability'] = True
    result['reconciliation_approval_event_id'] = event_id


async def read_review(session, obligation_id, *, general_export=False):
    ob=await session.scalar(select(RegistryObligation).where(RegistryObligation.id==obligation_id,RegistryObligation.registry=='mintrud').execution_options(populate_existing=True))
    if ob is None: raise HTTPException(404,'Запись Минтруда не найдена.')
    dec=await session.scalar(select(RegistryApplicabilityRecord).where(RegistryApplicabilityRecord.enrollment_id==ob.enrollment_id,RegistryApplicabilityRecord.registry=='mintrud').execution_options(populate_existing=True))
    cur=await load_current_registry_applicability_inputs(session=session,obligation=ob)
    items=(await session.scalars(select(RegistrySubmissionBatchItem).where(RegistrySubmissionBatchItem.obligation_id==ob.id))).all()
    attempt=await session.scalar(select(RegistrySubmissionAttempt.id).where(RegistrySubmissionAttempt.obligation_id==ob.id).limit(1))
    result=review_policy(ob,dec,cur,bool(items) or attempt is not None)
    enrollment=await session.get(Enrollment,ob.enrollment_id)
    if enrollment is None:
        deny('mintrud.identity_link_missing', 'Связь с зачислением не подтверждена.')
    course=await session.get(Course,enrollment.course_id)
    if course is None:
        deny('mintrud.identity_link_missing', 'Связь с курсом не подтверждена.')
    learner=await session.scalar(select(User).options(load_only(User.id, raiseload=True)).where(User.id==enrollment.user_id))
    if learner is None:
        deny('mintrud.identity_link_missing', 'Связь со слушателем не подтверждена.')
    profile=await session.scalar(select(LearnerProfile).where(LearnerProfile.user_id==enrollment.user_id))
    context=await session.scalar(select(MintrudRegistryContext).where(MintrudRegistryContext.obligation_id==ob.id))
    programs=tuple((await session.scalars(select(MintrudLearnProgram).join(CourseMintrudLearnProgram,CourseMintrudLearnProgram.mintrud_learn_program_id==MintrudLearnProgram.id).where(CourseMintrudLearnProgram.course_id==course.id,MintrudLearnProgram.is_active.is_(True),MintrudLearnProgram.schema_version=='1.0.9'))).all())
    args=dict(registry='mintrud',enrollment=enrollment,course=course,learner_profile=profile,mintrud_context=context,mintrud_learn_programs=programs,mintrud_reporting_organization=resolve_mintrud_reporting_organization())
    readiness=evaluate_registry_readiness(**args,learner=learner)
    snapshot=build_registry_approval_snapshot(**args)
    issues=readiness.as_error_payload()+_xml_input_issues(snapshot)
    approval=evaluate_registry_approval(ob,current_snapshot=snapshot)
    # General export preview is separate from the existing local review contract.
    # Existing read_review() callers keep their original fail-closed behavior.
    if general_export:
        applicability_block = None
        try:
            require_current_registry_batch_applicability(registry='mintrud',entries=[BatchApplicabilityInput(ob,dec,cur)])
        except RegistryApplicabilityGateError as error:
            applicability_block = error.code
        exported=bool(items) or attempt is not None or bool(ob.submitted_at or ob.accepted_at or ob.external_id) or ob.status in ('exported','submitted','accepted','rejected','correction_required')
        replay_ok=False
        if ob.status=='approved':
            try:
                await require_unexported_approval_events(session,obligations=[ob],error_type=ValueError)
                replay_ok=True
            except ValueError: pass
        result.update(obligation_id=str(ob.id),issues=issues,approval_current=approval.is_current,
                      historical_export=exported,data_eligible=(ob.status=='approved' and approval.is_current and not exported and readiness.is_ready and not issues and replay_ok),batch_eligible=applicability_block is None and ob.status=='approved' and approval.is_current and readiness.is_ready and not issues and replay_ok,
                      read_only=True,not_authorization_for_export=True)
        if ob.status != 'approved':
            block = 'approval.status_not_approved'
        elif not readiness.is_ready or issues:
            block = 'mintrud.data_not_ready'
        elif not approval.is_current:
            block = 'approval.' + approval.reason
        elif applicability_block:
            block = applicability_block
        elif not replay_ok:
            block = ('registry.approval_already_exported'
                     if any(item.approval_event_id and item.approval_event_id == ob.approval_event_id for item in items)
                     else 'registry.approval_history_unverified')
        else:
            block = None
        result['block_reason'] = block
        await _add_legacy_reconcile_info(session, result, ob, dec, cur)
        return result,ob,cur
    try:
        require_current_registry_batch_applicability(registry='mintrud',entries=[BatchApplicabilityInput(ob,dec,cur)])
        gate=True
    except ValueError: gate=False
    exported=bool(items) or attempt is not None or bool(ob.submitted_at or ob.accepted_at or ob.external_id) or ob.status in ('exported','submitted','accepted','rejected','correction_required')
    replay_ok=False
    if ob.status=='approved' and not exported:
        try:
            await require_unexported_approval_events(session,obligations=[ob],error_type=ValueError)
            replay_ok=True
        except ValueError: pass
    result.update(obligation_id=str(ob.id),issues=issues,approval_current=approval.is_current,
                  historical_export=exported,data_eligible=(ob.status=='approved' and approval.is_current and not exported and readiness.is_ready and not issues and replay_ok),batch_eligible=gate and ob.status=='approved' and approval.is_current and not exported and readiness.is_ready and not issues and replay_ok,
                  read_only=True,not_authorization_for_export=True)
    await _add_legacy_reconcile_info(session, result, ob, dec, cur)
    return result,ob,cur

async def reconcile_approved_missing_applicability(session, obligation_id, expected_fingerprint, expected_event, actor_id, *, expected_rule_version=None, historical_review_ref=None):
    """One-off local reconciliation of already approved, never exported obligation.

    The coordinated exclusive C fence + obligation row lock protect the decision.
    Inserts only a new applicability decision, its append-only event and audit.
    Existing approval, commission record and XML history are never mutated.
    """
    fence = session.info.get(KEY)
    if fence is None:
        deny('mintrud.transaction_required', 'Сверка требует защищённой транзакции.')
    fence.require_session(session, 'exclusive')
    await require_local_workspace(session)

    locked = await session.scalar(
        select(RegistryObligation).where(
            RegistryObligation.id == obligation_id,
            RegistryObligation.registry == 'mintrud',
        ).with_for_update().execution_options(populate_existing=True)
    )
    if locked is None:
        raise HTTPException(404, 'Запись Минтруда не найдена.')

    review, obligation, current = await read_review(session, obligation_id)
    # A current approval snapshot does not freeze the applicability rule.
    # Require the operator's traceable historical review; never infer history
    # from today's rule or a matching learner name.
    if expected_rule_version != current.evaluation.rule_version:
        deny('mintrud.rule_changed', 'Версия правила изменилась; повторите историческую сверку.')
    if not isinstance(historical_review_ref, str) or not historical_review_ref.strip():
        deny('mintrud.historical_rule_review_required', 'Нужно основание сверки исторической применимости: документ или номер решения.')
    if len(historical_review_ref) > 512:
        deny('mintrud.historical_review_ref_invalid', 'Основание сверки слишком длинное.')
    historical_review_ref = historical_review_ref.strip()
    if (review.get('decision_state') == 'current' and review.get('approval_current') is True
            and review.get('historical_export') is False
            and current.fingerprint == expected_fingerprint
            and obligation.approval_event_id == expected_event):
        record = await session.scalar(select(RegistryApplicabilityRecord).where(
            RegistryApplicabilityRecord.enrollment_id == obligation.enrollment_id,
            RegistryApplicabilityRecord.registry == 'mintrud'))
        audit = await session.scalar(select(AuditEvent.id).where(
            AuditEvent.entity_id == str(obligation.id),
            AuditEvent.entity_type == 'registry_obligation',
            AuditEvent.action == 'admin.mintrud_legacy_applicability_reconciled',
            AuditEvent.payload['input_fingerprint'].as_string() == expected_fingerprint,
            AuditEvent.payload['approval_event_id'].as_string() == expected_event,
            AuditEvent.payload['historical_review_ref'].as_string() == historical_review_ref,
            AuditEvent.payload['applicability_id'].as_string() == record.id,
        ).limit(1))
        event = await session.scalar(select(RegistryApplicabilityEvent.id).where(
            RegistryApplicabilityEvent.applicability_id == record.id,
            RegistryApplicabilityEvent.decision_version == 1,
            RegistryApplicabilityEvent.registry == 'mintrud',
            RegistryApplicabilityEvent.enrollment_id == obligation.enrollment_id,
            RegistryApplicabilityEvent.decision == 'required',
            RegistryApplicabilityEvent.source == 'auto',
            RegistryApplicabilityEvent.rule_code == current.evaluation.rule_code,
            RegistryApplicabilityEvent.rule_version == current.evaluation.rule_version,
            RegistryApplicabilityEvent.input_fingerprint == expected_fingerprint,
        )) if record and record.decision_version == 1 else None
        if audit and event:
            return {'saved': False, 'decision': 'required', 'decision_version': 1,
                'approval_preserved': True, 'xml_created': False, 'idempotent_replay': True}
    if (review['can_reconcile_missing_applicability'] is not True or
            current.fingerprint != expected_fingerprint or
            review['reconciliation_approval_event_id'] != expected_event):
        deny('mintrud.reconciliation_blocked',
             'История, расчёт или утверждение изменились. Обновите проверку; XML не создаётся.')

    now = datetime.now(timezone.utc)
    record = RegistryApplicabilityRecord(
        enrollment_id=obligation.enrollment_id,
        registry='mintrud', decision='required', source='auto',
        rule_code=current.evaluation.rule_code,
        rule_version=current.evaluation.rule_version,
        reason=current.evaluation.reason,
        input_fingerprint=current.fingerprint,
        decided_at=now, evaluated_at=now, decision_version=1,
    )
    session.add(record)
    await session.flush()
    session.add(RegistryApplicabilityEvent(
        applicability_id=record.id,
        enrollment_id=obligation.enrollment_id,
        registry='mintrud', decision='required', source='auto',
        rule_code=record.rule_code, rule_version=record.rule_version,
        reason=record.reason, input_fingerprint=record.input_fingerprint,
        decided_at=now, decision_version=1, created_at=now,
    ))
    session.add(AuditEvent(
        actor_user_id=actor_id,
        action='admin.mintrud_legacy_applicability_reconciled',
        entity_type='registry_obligation', entity_id=str(obligation.id),
        payload={
            'decision': 'required', 'decision_version': 1,
            'source': 'auto', 'rule_code': record.rule_code,
            'rule_version': record.rule_version,
            'reconciliation_only': True, 'existing_approval_preserved': True,
            'history_verified_empty': True, 'xml_created': False,
            'input_fingerprint': expected_fingerprint, 'approval_event_id': expected_event,
            'historical_review_ref': historical_review_ref,
            'evaluated_rule_version': expected_rule_version,
            'applicability_id': record.id, 'historical_review_attested': True,
            'historical_rule_reviewed_by': actor_id,
        },
    ))
    return {'saved': True, 'decision': 'required', 'decision_version': 1,
            'approval_preserved': True, 'xml_created': False}


async def confirm_review(session, obligation_id, expected_version, expected_fingerprint, actor_id):
    # The request dependency acquired exclusive C before authentication or any SQL.
    fence=session.info.get(KEY)
    if fence is None: deny('mintrud.transaction_required','Повторите операцию в новой транзакции.')
    fence.require_session(session,'exclusive')
    await require_local_workspace(session)
    result,ob,cur=await read_review(session,obligation_id)
    if result['decision_version']!=expected_version or cur.fingerprint!=expected_fingerprint:
        deny('mintrud.review_changed','Данные изменились. Повторите предварительную проверку.')
    if not result['can_save']:
        deny('mintrud.review_blocked',result['message'])
    record,changed=await persist_registry_applicability(session=session,enrollment_id=ob.enrollment_id,evaluation=cur.evaluation,source='auto',input_fingerprint=cur.fingerprint)
    if changed:
        session.add(AuditEvent(actor_user_id=actor_id,action='admin.mintrud_applicability_confirmed',entity_type='registry_obligation',entity_id=str(ob.id),payload={'decision':record.decision,'decision_version':record.decision_version,'source':'auto','rule_code':cur.evaluation.rule_code,'rule_version':cur.evaluation.rule_version}))
    return {'saved':changed,'decision':record.decision,'decision_version':record.decision_version}
