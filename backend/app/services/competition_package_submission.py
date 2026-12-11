"""Local package completeness and submission, reusing Workspace audit/snapshots."""
import asyncio
from contextlib import contextmanager
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit
import ipaddress
import re

from sqlalchemy import select, text

from app.core.config import settings
from app.models.competition_material import CompetitionMaterialVersion
from app.services import competition_material_dispatch as dispatch
from app.services import competition_package_policy as policy
from app.services.competition_workspace import Workspace, fail, PARTICIPANT


VIDEO_LINK_FIELDS = policy.PROFILE_PUBLICATION_LINK_FIELDS
REQUIRED_FILE_SLOTS = policy.REQUIRED_FILE_SLOTS - {'video_profile'}


def valid_video_url(value):
    if not isinstance(value, str) or not value or len(value)>2000:
        return False

    if any(c.isspace() or ord(c)<32 or ord(c)==127 for c in value):
        return False

    if chr(92) in value:
        return False

    try:
        u=urlsplit(value)

        if (
            u.scheme not in {'http','https'}
            or not u.hostname
            or u.username is not None
            or u.password is not None
        ):
            return False

        if u.port is not None and not 1<=u.port<=65535:
            return False

        host=u.hostname.rstrip('.').lower()

        try:
            address=ipaddress.ip_address(host)
        except ValueError:
            address=None

        if address is not None:
            return (
                address.is_global
                and not address.is_multicast
                and not address.is_reserved
            )

        if '.' not in host or host.endswith(
            ('.localhost','.local','.internal','.test','.invalid')
        ):
            return False

        host=host.encode('idna').decode('ascii')
        parts=host.split('.')

        if len(host)>253 or not any(c.isalpha() for c in parts[-1]):
            return False

        return all(
            re.fullmatch(r'[a-z0-9](?:[a-z0-9-]{0,61}[a-z0-9])?',part)
            for part in parts
        )

    except (ValueError,UnicodeError):
        return False


def video_links(profile):
    if not isinstance(profile,dict):
        return {}

    links=profile.get('links')

    if not isinstance(links,dict):
        return {}

    return {
        field:links[field]
        for field in VIDEO_LINK_FIELDS
        if valid_video_url(links.get(field))
    }


def participant_policy_view():
    view=policy.policy_view()

    view['files']=[
        rule for rule in view['files']
        if rule['slot']!='video_profile'
    ]

    for rule in view['files']:
        rule['preview']='none'
    view['download_only']=True

    for position in view['positions']:
        if position['key']=='video_profile':
            position['input_kind']='url'

    view['video_profile']={
        'input_kind':'url',
        'required':True,
        'minimum_links':1,
        'file_upload_enabled':False,
        'link_fields':list(VIDEO_LINK_FIELDS),
    }

    view['max_current_file_bytes']=sum(
        rule['max_bytes'] for rule in view['files']
    )

    return view


def enabled():
    return dispatch.configured() and settings.material_submission_enabled


@contextmanager
def application_gate(application_id):
    # Nonblocking to avoid lock inversion with the short Workspace transaction.
    import fcntl, os
    fd=os.open(dispatch.root()/('application-'+application_id+'.lock'),os.O_CREAT|os.O_RDWR|os.O_NOFOLLOW,0o600)
    try:
        try: fcntl.flock(fd,fcntl.LOCK_EX|fcntl.LOCK_NB)
        except BlockingIOError: fail(409,'package.operation_in_progress')
        yield
    finally: os.close(fd)


async def operations(w):
    result=[]
    for path in dispatch.root().iterdir():
        if not path.is_dir() or path.is_symlink(): continue
        request=path/'request.json'
        if not request.is_file(): continue
        job=dispatch.load(request)
        if job['actor_id']!=w.actor_id or job['slug']!=w.slug: continue
        item=await dispatch.status(w,job['operation_id'])
        item.update(slot=job['slot'],filename=job['filename'],expected_version=job['expected_version'])
        result.append(item)
    return result


async def details(w):
    app=await w.own_application()
    if not app: fail(404,'application.not_found')
    row=(await w.s.execute(text("""SELECT id,response FROM competition_workflow_events
        WHERE competition_id=:cid AND actor_user_id=:uid AND kind='package_details'
        AND subject_id=:aid ORDER BY occurred_at DESC,id DESC LIMIT 1"""),
        {'cid':w.c.id,'uid':w.actor_id,'aid':app.id})).mappings().first()
    return {'event_id':row['id'],'value':row['response']['value']} if row else {'event_id':None,'value':None}


def validate_details(value):
    if not isinstance(value,dict) or set(value)!={'sections','links','exercise_url'}:
        fail(422,'package.invalid_details')
    sections=value['sections']; links=value['links']
    if not isinstance(sections,dict) or set(sections)!=set(policy.PROFILE_SECTIONS)-{'photos'}:
        fail(422,'package.invalid_profile_sections')
    if not isinstance(links,dict) or set(links)!=set(policy.PROFILE_PUBLICATION_LINK_FIELDS):
        fail(422,'package.invalid_profile_links')
    for v in sections.values():
        if not isinstance(v,str) or len(v)>4000: fail(422,'package.invalid_profile_value')
    for field in VIDEO_LINK_FIELDS:
        link=links[field]
        if not isinstance(link,str) or (
            link and not valid_video_url(link)
        ):
            fail(422,'package.invalid_video_url')

    for v in [value['exercise_url']]:
        if not isinstance(v,str) or len(v)>2000: fail(422,'package.invalid_url')
        if v:
            u=urlsplit(v)
            if u.scheme not in {'http','https'} or not u.hostname or u.username or u.password:
                fail(422,'package.invalid_url')
    return value


async def save_details(w,body,key):
    app=await w.own_application()
    if not app: fail(404,'application.not_found')
    await w.registration()
    value=validate_details(body['value'])
    payload={'expected_version':body['expected_version'],'value':value}
    old=await w.replay(key,'package_details',payload)
    if old is not None: return old
    if app.status!='draft' or app.version!=body['expected_version']: fail(409,'application.version_or_state_conflict')
    with application_gate(app.id):
        if any(o['state'] in {'accepted','processing','awaiting_confirmation','review_required'} for o in await operations(w)):
            fail(409,'package.operation_in_progress')
        app.version+=1
        return await w.event(key,'package_details',payload,{'value':value,'application_version':app.version},subject=app.id)


async def package_versions(w):
    app=await w.own_application()
    if not app: return []
    materials=await w.material_list(app)
    result=[]
    for material in materials:
        if not material['slot_key'].startswith('package_v1_'): continue
        v=await w.s.get(CompetitionMaterialVersion,material['current_version_id'])
        if v and v.technical_status=='ready' and (v.validation_result or {}).get('policy')==policy.POLICY_ID:
            result.append(v)
    return result


def verify_files(records):
    base=Path(settings.material_publication_dir)
    from app.services.competition_package_objects import storage_key
    for v in records:
        if v['storage_key']!=storage_key(v['competition_id'],v['application_id'],v['operation_id']):
            fail(503,'material.integrity_failed')
        with dispatch.open_file(base/'originals'/v['storage_key'],v['size_bytes'],v['sha256']): pass
        binding=v['validation_result']['preview']
        if binding.get('schema')==dispatch.finalizer.ORIGINAL_ONLY_SCHEMA:
            if (set(binding)!={'schema','competition_id','application_id','material_id','version_id','slot','source_sha256'}
                or binding['competition_id']!=v['competition_id']
                or binding['application_id']!=v['application_id']
                or binding['material_id']!=v['material_id']
                or binding['version_id']!=v['id']
                or binding['source_sha256']!=v['sha256']
                or binding['slot']=='video_profile'
                or binding['slot'] not in {rule.slot for rule in policy.FILE_RULES}):
                fail(503,'material.integrity_failed')
            continue
        if binding.get('schema')!='contest-preview-bundle-v1':
            fail(503,'material.integrity_failed')
        manifest=base/'previews'/v['id']/'manifest.json'
        try: size=manifest.stat().st_size
        except OSError: fail(503,'material.content_unavailable')
        if size>65536: fail(503,'material.integrity_failed')
        with dispatch.open_file(manifest,size,binding['manifest_sha256']) as f: data=json.load(f)
        if len(data['pages'])!=binding['page_count']: fail(503,'material.integrity_failed')
        for page in data['pages']:
            with dispatch.open_file(manifest.parent/('page-%03d.png'%page['number']),page['size_bytes'],page['sha256']): pass


def record(v):
    return {k:getattr(v,k) for k in ['id','competition_id','application_id','material_id','operation_id','storage_key','size_bytes','sha256','validation_result']}


async def completeness(w,integrity=True):
    app=await w.own_application()
    if not app: return {'ready':False,'reasons':['Создайте конкурсную заявку.'],'materials':[], 'missing':sorted(REQUIRED_FILE_SLOTS),'video_profile_ready':False}
    values=await details(w); ops=await operations(w); versions=await package_versions(w)
    statuses={o['result']['version_id']:o for o in ops if o['state']=='published' and o.get('result')}
    accepted=[v for v in versions if v.id in statuses]
    slots={v.validation_result['preview']['slot'] for v in accepted}
    missing=[
        slot for slot in policy.missing_required_file_slots(slots)
        if slot in REQUIRED_FILE_SLOTS
    ]; reasons=[]
    if missing: reasons.append('Загрузите обязательные материалы.')
    profile=values['value']
    saved_video_links=video_links(profile)

    if not saved_video_links:
        reasons.append('Укажите ссылку на медиавизитку.')
    if not profile or not any(v.strip() for v in profile['sections'].values()): reasons.append('Заполните информационную карту.')
    if not profile or not profile['exercise_url'].strip(): reasons.append('Укажите ссылку на интерактивный элемент.')
    pending=[o for o in ops if o['state'] in {'accepted','processing','awaiting_confirmation','review_required'}]
    if pending: reasons.append('Дождитесь завершения операций с материалами.')
    if app.status!='draft': reasons.append('Заявка уже подана или недоступна для редактирования.')
    if not enabled(): reasons.append('Подача пакета недоступна в этом окружении.')
    try: await w.registration()
    except Exception: reasons.append('Приём заявок закрыт.')
    from app.models.competition_audit import CompetitionApplicationConsent
    revision,now=await w.revision()
    consent=(await w.s.execute(select(CompetitionApplicationConsent).where(
        CompetitionApplicationConsent.application_id==app.id,CompetitionApplicationConsent.revision_id==revision.id))).scalar_one_or_none() if revision else None
    if consent is None: reasons.append('Подтвердите действующее согласие.')
    if not all(getattr(app,k) for k in ['position','organization_name','municipality']): reasons.append('Заполните поля заявки.')
    records=[record(v) for v in accepted]
    material_view=[{'id':v.id,'version_id':v.id,'slot':v.validation_result['preview']['slot'],
        'filename':v.original_filename,'version':v.version_number,'page_count':v.validation_result['preview'].get('page_count'),
        'uploaded_at':v.created_at.isoformat()} for v in accepted]
    version=app.version; state=app.status
    snapshot_row=(await w.s.execute(text("""SELECT response FROM competition_workflow_events WHERE
        competition_id=:cid AND actor_user_id=:uid AND kind='submission' AND subject_id=:aid
        ORDER BY occurred_at DESC LIMIT 1"""),{'cid':w.c.id,'uid':w.actor_id,'aid':app.id})).scalar_one_or_none()
    await w.s.rollback()
    if integrity:
        try: await asyncio.to_thread(verify_files,records)
        except Exception: reasons.append('Один из файлов отсутствует или повреждён.')
    return {'ready':not reasons,'application_version':version,'status':state,'required_count':len(REQUIRED_FILE_SLOTS),
        'accepted_required_count':len(slots & REQUIRED_FILE_SLOTS),
        'video_profile_ready':bool(saved_video_links),
        'video_profile_links':saved_video_links,'missing':missing,'pending':pending,
        'reasons':reasons,'materials':material_view,'details':values,'submitted_package':(snapshot_row or {}).get('package_snapshot')}


async def submit(w,expected,key):
    if not enabled(): fail(503,'package.submission_disabled')
    app=await w.own_application()
    if not app: fail(404,'application.not_found')
    old=await w.replay(key,'submission',{'expected_version':expected})
    if old is not None: return old
    aid=app.id; actor=w.actor_id; slug=w.slug
    with application_gate(aid):
        ready=await completeness(w)
        if not ready['ready']: fail(409,'package.incomplete')
        if ready['application_version']!=expected: fail(409,'submission.version_conflict')
        # completeness() rolled back its transaction before file hashing.
        # SET LOCAL settings must be restored before taking the write fence again.
        await w.s.execute(text("SET LOCAL lock_timeout='3s'"))
        await w.s.execute(text("SET LOCAL statement_timeout='30s'"))
        await w.s.execute(text("SELECT pg_advisory_xact_lock(hashtext('obrportal.competition.full-local-v1'))"))
        fresh=await Workspace(w.s,actor,slug).open(write=True)
        versions=await package_versions(fresh)
        ids={v.id for v in versions}
        if ids!={v['id'] for v in ready['materials']}: fail(409,'submission.version_conflict')
        if any(o['state'] in {'accepted','processing','awaiting_confirmation','review_required'} for o in await operations(fresh)):
            fail(409,'package.operation_in_progress')
        current=await details(fresh)
        if current!=ready['details']: fail(409,'submission.version_conflict')
        fresh._package_verified=ids
        fresh._package_snapshot={'materials':ready['materials'],'details':current}
        result=await fresh.submit(expected,key)
        await fresh.s.commit()
        return result
