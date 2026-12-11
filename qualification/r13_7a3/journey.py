"""Synthetic, actual HTTP/JWT contest journey on this run's owned PostgreSQL."""
import asyncio
from datetime import datetime, timedelta, timezone
from email import policy as email_policy
from email.parser import BytesParser
import hashlib
import json
import logging
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import sys
import traceback
from urllib.parse import parse_qs, urlsplit
from uuid import uuid4

import httpx
from sqlalchemy import select, text

import app.db.base
from app.core.config import settings
from app.core.security import get_password_hash
from app.db.session import AsyncSessionLocal, engine
from app.models.user import User
from app.models.role import Role, UserRole

CONTROL = Path('/control')
CONTEXT = CONTROL / 'context.json'
PUBLIC = CONTROL / 'journey.json'
BASE = '/api/v1/competitions/distant-teacher/workspace'
REG = '/api/v1/auth/competition-registration'
logging.disable(logging.CRITICAL)
report = json.loads(PUBLIC.read_text()) if PUBLIC.exists() else {'checks': {}, 'http': [], 'materials': []}
ctx = json.loads(CONTEXT.read_text()) if CONTEXT.exists() else {}


class HTTPBoundaryFailure(Exception):
    pass


def mark(name, value=True):
    report['checks'][name] = value
    PUBLIC.write_text(json.dumps(report, indent=2))


def save():
    CONTEXT.write_text(json.dumps(ctx))
    CONTEXT.chmod(0o600)
    PUBLIC.write_text(json.dumps(report, indent=2))


def api(method, path, *, who=None, expected=200, **kw):
    headers = kw.pop('headers', {})
    if who:
        headers['Authorization'] = 'Bearer ' + ctx['tokens'][who]
    if method != 'GET':
        headers['Idempotency-Key'] = 'synthetic-' + uuid4().hex
    with httpx.Client(base_url='http://127.0.0.1:8000', trust_env=False, timeout=40) as c:
        response = c.request(method, path, headers=headers, **kw)
    # Never retain response bodies or tokens in public evidence.
    report['http'].append({'method': method, 'path': path.split('?')[0], 'status': response.status_code})
    PUBLIC.write_text(json.dumps(report, indent=2))
    if response.status_code != expected:
        detail = None
        try:
            value = response.json().get('detail')
            if isinstance(value, str) and re.fullmatch(r'[a-z_]+\.[a-z_]{1,100}', value):
                detail = value
        except Exception:
            pass
        report['last_failure'] = {'path': path, 'status': response.status_code, 'expected': expected, 'code': detail}
        save()
        raise HTTPBoundaryFailure()
    return response


async def guarded_session_check(s):
    fixture = json.loads((CONTROL / 'bootstrap.json').read_text())
    row = (await s.execute(text('SELECT current_database(),current_user,rolsuper,rolcreatedb,rolcreaterole,rolbypassrls FROM pg_roles WHERE rolname=current_user'))).one()
    assert tuple(row[:2]) == (fixture['database'], fixture['user'])
    assert row[0].startswith('r137_') and row[1].startswith('fixture_')
    assert not any(row[2:])
    return fixture


async def bootstrap():
    global ctx
    async with AsyncSessionLocal.begin() as s:
        fixture = await guarded_session_check(s)
        assert not (await s.execute(text('SELECT 1 FROM competition_runtime_contract'))).first()
        assert (await s.execute(text('SELECT count(*) FROM users'))).scalar_one() == 0
        await s.execute(text("INSERT INTO competition_runtime_contract VALUES(1,'full-local-v1',:db,:sha)"),
                        {'db': fixture['database'], 'sha': hashlib.sha256(fixture['marker'].encode()).hexdigest()})
        roles = {}
        for code in ('competition_committee', 'competition_participant', 'competition_expert'):
            role = (await s.execute(select(Role).where(Role.code == code))).scalar_one_or_none()
            if role is None:
                role = Role(code=code, name='SYNTHETIC QUALIFICATION ' + code)
                s.add(role)
                await s.flush()
            roles[code] = role.id
        ctx = {'users': {}, 'tokens': {}, 'fixture_password': secrets.token_urlsafe(24)}
        for key in ('organizer', 'reviewer', 'expert'):
            user = User(email=f'r137-{key}-{uuid4().hex[:8]}@example.com',
                full_name='SYNTHETIC QUALIFICATION ' + key, is_active=True,
                is_email_verified=True, hashed_password=get_password_hash(ctx['fixture_password']))
            s.add(user)
            await s.flush()
            ctx['users'][key] = {'id': user.id, 'email': user.email}
        s.add(UserRole(user_id=ctx['users']['organizer']['id'], role_id=roles['competition_committee']))
        await s.execute(text('INSERT INTO competition_operator_grants(user_id,reviewer_user_id,can_create) VALUES(:u,:r,true)'),
                        {'u': ctx['users']['organizer']['id'], 'r': ctx['users']['reviewer']['id']})
    async with AsyncSessionLocal() as s:
        revision = (await s.execute(text('SELECT version_num FROM alembic_version'))).scalar_one()
        assert re.fullmatch(r'[A-Za-z0-9_]{1,100}', revision)
        report['alembic_revision'] = revision
    mark('owned_database_identity_and_limited_role')
    save()


async def documents(cid):
    async with AsyncSessionLocal.begin() as s:
        await guarded_session_check(s)
        for table, doc, pointer in (
            ('competition_rules_revisions', 'rules', 'active_rules_revision_id'),
            ('competition_consent_revisions', 'consent', 'active_registration_consent_revision_id')):
            content = ('РАБОЧАЯ ТЕСТОВАЯ РЕДАКЦИЯ — SYNTHETIC QUALIFICATION ONLY. '
                       'Не юридический документ; нет реальных персональных данных. ' + doc).encode()
            required = (await s.execute(text("""SELECT column_name FROM information_schema.columns
                WHERE table_schema='public' AND table_name=:table AND is_nullable='NO'
                AND column_default IS NULL AND is_identity='NO'"""), {'table': table})).scalars().all()
            supplied = {'id','competition_id','document_id','version','content_type','content',
                        'content_sha256','effective_at','publication_mode','approval_document_id',
                        'approval_details','registered_by_user_id','registered_at'}
            assert set(required) <= supplied, 'fixture_missing_required_column'
            rid = str(uuid4())
            await s.execute(text(f'''INSERT INTO {table}(id,competition_id,document_id,version,content_type,content,
                content_sha256,effective_at,publication_mode,approval_document_id,approval_details,registered_by_user_id,registered_at)
                VALUES(:id,:cid,:doc,'synthetic-v1','text/plain',:content,:sha,clock_timestamp()-interval '1 minute',
                'local_test',NULL,'LOCAL TEST ONLY: remote synthetic qualification',:actor,clock_timestamp())'''),
                {'id': rid, 'cid': cid, 'doc': 'synthetic-r137-' + doc, 'content': content,
                 'sha': hashlib.sha256(content).hexdigest(), 'actor': ctx['users']['organizer']['id']})
            await s.execute(text(f'UPDATE competitions SET {pointer}=:id WHERE id=:cid'), {'id': rid, 'cid': cid})


def login(who):
    token = api('POST', '/api/v1/auth/login', json={'email': ctx['users'][who]['email'],
                'password': ctx['fixture_password']}).json()['access_token']
    assert token and len(token.split('.')) == 3
    ctx['tokens'][who] = token
    me = api('GET', '/api/v1/auth/me', who=who).json()
    assert me['is_email_verified'] and me['is_active']
    ctx['users'][who]['id'] = me['id']


class Sink:
    def __init__(self):
        self.messages = []

    async def handle_DATA(self, server, session, envelope):
        assert session.ssl and len(envelope.rcpt_tos) == 1
        assert envelope.rcpt_tos[0].endswith('@example.com')
        self.messages.append(envelope.content)
        return '250 synthetic sink accepted'


async def registration():
    from aiosmtpd.controller import Controller
    tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    tls.load_cert_chain(CONTROL / 'smtp.crt', CONTROL / 'smtp.key')
    sink = Sink()
    smtp = Controller(sink, hostname='127.0.0.1', port=2525, tls_context=tls, require_starttls=True)
    smtp.start()
    try:
        login('organizer')
        config = api('POST', '/api/v1/competition-workspace/competitions', who='organizer', json={
            'slug': 'distant-teacher', 'title': 'SYNTHETIC REMOTE QUALIFICATION ONLY',
            'timezone': 'Asia/Yekaterinburg',
            'applications_open_at': (datetime.now(timezone.utc) - timedelta(hours=1)).isoformat(),
            'applications_close_at': (datetime.now(timezone.utc) + timedelta(days=1)).isoformat()}).json()
        ctx['competition_id'] = config['id']
        config = api('POST', BASE + '/test-consent', who='organizer').json()
        await documents(config['id'])
        config = api('PUT', BASE + '/configuration', who='organizer', json={
            'expected_version': config['version'], **{k: config[k] for k in (
                'title', 'timezone', 'applications_open_at', 'applications_close_at')}, 'status': 'registration'}).json()
        mark('actual_http_controlled_contest_creation')
        docs_status = api('GET', REG + '/status').json()
        assert docs_status['available'] and docs_status['synthetic']
        docs = docs_status['documents']
        for who in ('applicant', 'foreign'):
            email = f'r137-{who}-{uuid4().hex[:8]}@example.com'
            ctx['users'][who] = {'email': email}
            before = len(sink.messages)
            api('POST', REG + '/register', expected=202, json={
                'last_name': 'Синтетический', 'first_name': 'Участник', 'middle_name': 'Тестовый',
                'email': email, 'phone': None, 'personal_data_consent': True, 'terms_accepted': True,
                'municipality': 'SYNTHETIC MUNICIPALITY', 'organization_name': 'SYNTHETIC ORGANIZATION',
                'position': 'SYNTHETIC TEACHER',
                **{k: docs[k] for k in ('consent_revision_id', 'consent_sha256', 'rules_reference', 'rules_sha256')}})
            assert len(sink.messages) == before + 1, 'smtp_acceptance_not_observed'
            msg = BytesParser(policy=email_policy.default).parsebytes(sink.messages[-1])
            body = '\n'.join(part.get_content() for part in msg.walk() if part.get_content_type() == 'text/plain')
            tokens = []
            for url in re.findall(r'https?://[^\s<>]+', body):
                tokens.extend(parse_qs(urlsplit(url).query).get('token', []))
            assert len(set(tokens)) == 1
            complete = api('POST', REG + '/set-password', json={'token': tokens[0], 'password': ctx['fixture_password']}).json()
            assert complete['registration_status'] == 'submitted'
            login(who)
            view = api('GET', BASE, who=who).json()
            membership = next(m for m in view['memberships'] if m['role_code'] == 'competition_participant')
            assert membership['state'] == 'pending'
            # Participant role comes only from actual organizer review.
            api('PUT', BASE + '/memberships/' + membership['id'], who='organizer', json={
                'expected_version': membership['version'], 'state': 'approved', 'reason': 'SYNTHETIC reviewed registration'})
            application = api('GET', BASE + '/application', who=who).json()
            assert application['status'] == 'draft' and application['organization_name'] == 'SYNTHETIC ORGANIZATION'
            ctx[who + '_application'] = application
            consent = api('GET', BASE + '/consent', who=who).json()
            accepted = api('POST', BASE + '/application/consent', who=who,
                           json={'accepted': True, 'revision_id': consent['revision_id']}).json()
            assert accepted['accepted'] is True
        mark('registration_actual_http')
        mark('confirmation_from_isolated_starttls_smtp_sink_NOT_external_delivery')
        mark('organizer_membership_review_and_application_creation')
        mark('explicit_current_revision_consent')
        api('POST', BASE + '/memberships', who='applicant', expected=422,
            json={'role': 'competition_expert'})
        api('POST', BASE + '/expert-memberships', who='applicant', expected=403,
            json={'user_id': ctx['users']['applicant']['id'], 'reason': 'SYNTHETIC denied escalation'})
        mark('self_service_role_escalation_denied')
        api('POST', BASE + '/expert-memberships', who='organizer',
            json={'user_id': ctx['users']['expert']['id'], 'reason': 'SYNTHETIC expert appointment'})
        login('expert')
        mark('organizer_expert_appointment')
        # Generate only harmless synthetic originals on the remote runner.
        fixtures = CONTROL / 'fixtures'
        fixtures.mkdir(mode=0o700)
        from reportlab.pdfgen import canvas
        from PIL import Image
        pdf = canvas.Canvas(str(fixtures / 'synthetic.pdf'))
        pdf.drawString(40, 750, 'SYNTHETIC REMOTE QUALIFICATION ONLY - no participant data')
        pdf.showPage()
        pdf.save()
        Image.new('RGB', (640, 480), 'blue').save(fixtures / 'synthetic.png')
        (fixtures / 'lesson.txt').write_text('Synthetic lesson plan\nObjectives, exercise and conclusion.\n')
        subprocess.run(['soffice', '-env:UserInstallation=file:///tmp/r137-lo-profile', '--headless',
            '--nologo', '--nodefault', '--nofirststartwizard', '--convert-to', 'docx', '--outdir', str(fixtures),
            str(fixtures / 'lesson.txt')], check=True, stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=60)
        assert (fixtures / 'lesson.docx').is_file()
        save()
    finally:
        smtp.stop()


def upload(index):
    from app.services import competition_material_dispatch as dispatch
    slots = ['application_form', 'personal_data_consent', 'nomination_protocol',
             'lesson_plan', 'presentation', 'interactive_instruction', 'poster']
    slot = slots[index]
    filename, content_type = ('lesson.docx', 'application/vnd.openxmlformats-officedocument.wordprocessingml.document') if slot == 'lesson_plan' else (
        ('synthetic.png', 'image/png') if slot == 'poster' else ('synthetic.pdf', 'application/pdf'))
    application = api('GET', BASE + '/application', who='applicant').json()
    payload = (CONTROL / 'fixtures' / filename).read_bytes()
    response = api('POST', BASE + '/materials', who='applicant', expected=202,
        params={'filename': filename, 'slot': slot, 'expected_version': application['version']},
        headers={'Content-Type': content_type, 'Content-Length': str(len(payload))}, content=payload).json()
    assert response['state'] == 'accepted'
    operation = response['operation_id']
    job = dispatch.load(Path('/fixture-storage/.material-dispatch') / operation / 'request.json')
    assert job['actor_id'] == ctx['users']['applicant']['id'] and job['sha256'] == hashlib.sha256(payload).hexdigest()
    plan = job['plan']
    job.update({k: plan[k] for k in ('competition_id', 'application_id', 'material_id', 'version_id')})
    request = {'job': job, 'plan': plan, 'actor_id': job['actor_id'], 'slug': job['slug'],
               'key': job['key'], 'expected_version': job['expected_version']}
    (CONTROL / 'request.json').write_text(json.dumps(request))
    (CONTROL / 'request.json').chmod(0o600)


def verify_material():
    from app.services import competition_material_dispatch as dispatch
    request = json.loads((CONTROL / 'committed.json').read_text())
    plan, job = request['plan'], request['job']
    # Only after the real CLI transaction returned committed. Status uses the
    # same HMAC-protected dispatch writer as the trusted host coordinator.
    dispatch.write(Path('/fixture-storage/.material-dispatch') / job['operation_id'] / 'status.json',
                   {'state': 'published', 'result': {'version_id': plan['version_id']}})
    url = BASE + '/material-versions/' + plan['version_id'] + '/content'
    original = api('GET', url, who='applicant').content
    assert len(original) == job['size_bytes'] and hashlib.sha256(original).hexdigest() == job['sha256']
    api('GET', url, who='foreign', expected=404)
    api('GET', url, who='expert', expected=404)
    operation = api('GET', BASE + '/material-operations/' + job['operation_id'], who='applicant').json()
    assert operation['state'] == 'published'
    report['materials'].append({'slot': job['slot'], 'version_id': plan['version_id'],
        'sha256': job['sha256'], 'size_bytes': job['size_bytes'], 'owner_download_integrity': True,
        'foreign_denied': True, 'unassigned_expert_denied': True})
    mark('owner_download_integrity_and_foreign_material_denial')
    save()


def submission():
    app = api('GET', BASE + '/application', who='applicant').json()
    value = {'sections': {key: 'SYNTHETIC QUALIFICATION ONLY' for key in
        ('general', 'employment', 'education', 'social_activity', 'publication', 'contacts')},
        'links': {'video_organization_url': 'https://example.com/synthetic-video', 'video_vk_url': ''},
        'exercise_url': 'https://example.com/synthetic-exercise'}
    api('PUT', BASE + '/package-details', who='applicant', json={'expected_version': app['version'], 'value': value})
    ready = api('GET', BASE + '/package-readiness', who='applicant').json()
    report['readiness'] = {k: ready[k] for k in ('ready', 'required_count', 'accepted_required_count', 'video_profile_ready')}
    assert ready['ready'] and ready['required_count'] == ready['accepted_required_count'] == 7
    submitted = api('POST', BASE + '/application/submit', who='applicant',
                    json={'expected_version': ready['application_version']}).json()
    assert submitted['status'] == 'submitted'
    mark('full_required_package_actual_submission')
    config = api('GET', BASE, who='organizer').json()['configuration']
    api('PUT', BASE + '/configuration', who='organizer', json={
        'expected_version': config['version'], **{k: config[k] for k in (
            'title', 'timezone', 'applications_open_at', 'applications_close_at')}, 'status': 'review'})
    aid = ctx['applicant_application']['id']
    reviewed = api('PUT', BASE + '/applications/' + aid + '/review', who='organizer', json={
        'expected_version': submitted['version'], 'status': 'admitted', 'reason': 'SYNTHETIC committee review'}).json()
    assert reviewed['status'] == 'admitted'
    mark('committee_application_admission')
    api('GET', BASE + '/applications/' + aid, who='expert', expected=404)
    api('POST', BASE + '/applications/' + aid + '/assignments', who='organizer', json={'expert_id': ctx['users']['expert']['id']})
    detail = api('GET', BASE + '/applications/' + aid, who='expert').json()
    assert detail['application']['id'] == aid and len(detail['materials']) == 7
    for material in report['materials']:
        body = api('GET', BASE + '/material-versions/' + material['version_id'] + '/content', who='expert').content
        assert hashlib.sha256(body).hexdigest() == material['sha256']
    api('GET', BASE + '/applications/' + aid, who='foreign', expected=404)
    mark('assigned_expert_application_and_download_access')
    mark('cross_role_access_control')
    save()


async def main():
    try:
        mode = sys.argv[1]
        if mode == 'bootstrap':
            await bootstrap()
        elif mode == 'registration':
            await registration()
        elif mode == 'upload':
            upload(int(sys.argv[2]))
        elif mode == 'verify-material':
            verify_material()
        elif mode == 'submission':
            submission()
        else:
            raise ValueError()
    except Exception as exc:
        diagnostic = {}
        pending = [exc]
        seen = set()
        while pending:
            error = pending.pop()
            if id(error) in seen:
                continue
            seen.add(id(error))
            for field in ('sqlstate', 'constraint_name', 'column_name', 'table_name'):
                value = getattr(error, field, None)
                if isinstance(value, str) and re.fullmatch(r'[A-Za-z0-9_]{1,120}', value):
                    diagnostic[field] = value
            pending.extend(x for x in (getattr(error, 'orig', None), error.__cause__) if isinstance(x, BaseException))
        (CONTROL / 'failure.json').write_text(json.dumps({'phase': sys.argv[1],
            'exception_type': type(exc).__name__, 'database_diagnostic': diagnostic, 'last_http_failure': report.get('last_failure'),
            'locations': [{'file': Path(x.filename).name, 'line': x.lineno, 'function': x.name}
                          for x in traceback.extract_tb(exc.__traceback__)]}, indent=2))
        print('QUALIFICATION_ERROR=' + type(exc).__name__, file=sys.stderr)
        return 2
    finally:
        await engine.dispose()
    return 0


if __name__ == '__main__':
    raise SystemExit(asyncio.run(main()))
