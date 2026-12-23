"""Offline regression of recovered contest boundaries; no database or SMTP."""
import base64
import hashlib
import json
import secrets
from datetime import datetime, timezone
from email.message import EmailMessage
from io import BytesIO
from types import SimpleNamespace
from uuid import uuid4

import pytest
from fastapi import HTTPException
from pydantic import ValidationError
from PIL import Image

# Load the auth router first, as the application does.
from app.api.v1 import auth as auth_api
from app.api.v1 import competition_registration as registration_api
from app.services import competition_email_templates as mail
from app.services import competition_material_dispatch as dispatch
from app.services import competition_package_database_observer_cli as observer
from app.services import competition_package_finalization as finalizer
from app.services import competition_package_finalization_preview as preview
from app.services import competition_package_image_validation as images
from app.services import competition_package_submission as submission
from app.services import competition_registration as registration
from app.services import competition_registration_local as local
from app.services import competition_runtime_profile as profiles
from app.services import competition_workspace as workspace
from app.services import email_bridge_transport as bridge


@pytest.mark.parametrize(
    ('criteria', 'maximum'),
    [(workspace.REGULATION_CRITERIA, 25), (workspace.LEGACY_OPERATIONAL_CRITERIA, 30)],
)
def test_operational_scores_respect_the_configured_scale(criteria, maximum):
    assignment = {
        'criteria': criteria,
        'finalized': True,
        'scores': {criterion['code']: criterion['max'] for criterion in criteria},
    }
    assert workspace.Workspace._result_assessment_totals([assignment], criteria) == (f'{maximum}.00', maximum)
    application_id = 'fixture'
    row = {
        'application_id': application_id,
        'work_code': 'work-' + hashlib.sha256(application_id.encode()).hexdigest()[:12],
        'score': f'{maximum}.00',
        'rank': 1,
    }
    snapshot = {'synthetic': False, 'method': 'competition-mean-v1', 'rows': [row]}
    workspace.validate_result_snapshot(snapshot, False, criteria)
    row['score'] = f'{maximum}.01'
    with pytest.raises(HTTPException) as error:
        workspace.validate_result_snapshot(snapshot, False, criteria)
    assert error.value.detail == 'results.invalid_published_snapshot'


def test_registration_http_contract():
    assert auth_api.competition_registration_router is registration_api.router
    body = dict(last_name='Synthetic', first_name='Participant',
                email='participant@example.invalid', personal_data_consent=True,
                terms_accepted=True, municipality='Synthetic municipality',
                organization_name='Synthetic organization', position='Teacher',
                consent_revision_id=str(uuid4()), consent_sha256='a'*64,
                rules_reference='synthetic-rules', rules_sha256='b'*64)
    request = registration_api.RegistrationRequest.model_validate(body)
    assert request.consent_sha256 == body['consent_sha256']
    for change in ({'rules_sha256':'invalid'}, {'personal_data_consent':False},
                   {'actor_id':str(uuid4())}, {'consent_revision_id':''}):
        with pytest.raises(ValidationError):
            registration_api.RegistrationRequest.model_validate({**body, **change})
    result = registration_api.accepted_response().model_dump()
    assert result['status'] == 'accepted'
    assert set(result) == {'status','message'}


def test_registration_document_and_text_contract():
    doc = registration.RulesDocument('synthetic', b'fixture document')
    assert doc.digest == hashlib.sha256(b'fixture document').hexdigest()
    assert registration.required_text('  Teacher  ', 20, 'position') == 'Teacher'
    for value in (None, '', '  ', 'a'*21):
        with pytest.raises(HTTPException) as error:
            registration.required_text(value, 20, 'position')
        assert error.value.status_code == 422


def test_mail_local_link_and_expiry():
    cfg = SimpleNamespace(email_from_name='Synthetic', email_from_address='sender@example.invalid', public_base_url='http://127.0.0.1:18082')
    token = secrets.token_urlsafe(24)
    arguments = dict(recipient='recipient@example.invalid', user_email='recipient@example.invalid',
                     expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc),
                     email_settings=cfg)
    for recovery, path in ((False,'set-password'), (True,'reset-password')):
        url = f'http://127.0.0.1:18082/distant-teacher/{path}?token={token}'
        message = mail.build_competition_email(url=url, recovery=recovery, **arguments)
        assert message['To'] == arguments['recipient']
        assert message.is_multipart()
        assert url in message.get_body(preferencelist=('plain',)).get_content()
        assert url in message.get_body(preferencelist=('html',)).get_content()
        for invalid in (url.replace('127.0.0.1', 'example.invalid'), url+'&extra=1',
                        url.replace(':18082', ':18083')):
            with pytest.raises(ValueError):
                mail.build_competition_email(url=invalid, recovery=recovery, **arguments)
        with pytest.raises(ValueError):
            mail.build_competition_email(url=url, recovery=recovery,
                **{**arguments, 'expires_at':datetime(2030, 1, 1)})


def test_dispatch_signed_spool_rejects_tampering(tmp_path, monkeypatch):
    monkeypatch.setattr(dispatch, 'settings', SimpleNamespace(
        secret_key=secrets.token_urlsafe(32), material_dispatch_enabled=True,
        competition_workspace_enabled=True, environment='test',
        document_storage_dir=str(tmp_path)))
    spool = tmp_path / '.material-dispatch'
    spool.mkdir()
    assert dispatch.root() == spool
    identifier = str(uuid4())
    assert dispatch.directory(identifier) == spool / identifier
    with pytest.raises(HTTPException) as error:
        dispatch.directory('../outside')
    assert error.value.status_code == 404
    path = spool / 'synthetic.json'
    payload = {'operation':identifier, 'state':'published'}
    dispatch.write(path, payload)
    assert dispatch.load(path) == payload
    envelope = json.loads(path.read_bytes())
    envelope['payload']['state'] = 'error'
    path.write_text(json.dumps(envelope), encoding='utf-8')
    with pytest.raises(HTTPException) as error:
        dispatch.load(path)
    assert error.value.status_code == 503
    dispatch.settings.environment = 'production'
    with pytest.raises(HTTPException) as error:
        dispatch.root()
    assert error.value.status_code == 503


@pytest.mark.parametrize('wire,reason', [
    (b'', 'transport.wire_size_invalid'),
    (b'!', 'transport.invalid_base64'),
    (base64.b64encode(b'{"schema":1,"schema":2}'), 'transport.duplicate_json_key'),
    (base64.b64encode(b'{"value":NaN}'), 'transport.invalid_json_constant'),
    (base64.b64encode(b'{}'), 'transport.request_fields_invalid'),
])
def test_observer_rejects_malformed_requests(wire, reason):
    with pytest.raises(observer.TransportError, match=reason):
        observer.decode_request(wire)


@pytest.mark.parametrize('module', [finalizer, preview])
def test_finalizer_identity_and_closed_gate(module, monkeypatch):
    c, a, actor, other = (str(uuid4()) for _ in range(4))
    key = uuid4().hex
    first = module.operation_for(c, a, actor, key)
    assert first == module.operation_for(c, a, actor, key)
    assert first != module.operation_for(c, a, other, key)
    assert first != module.operation_for(c, a, actor, uuid4().hex)
    assert module.logical_slot(module.db_slot('application_form')) == 'application_form'
    with pytest.raises(module.PackageFinalizationError):
        module.operation_for(c, a, actor, 'short')
    with pytest.raises(module.PackageFinalizationError):
        module.logical_slot('application_form')
    monkeypatch.setattr(module, 'FINALIZATION_ENABLED', False)
    with pytest.raises(module.PackageFinalizationError) as error:
        module.require_activation()
    assert error.value.status == 503


def test_preview_identity_binding():
    c, a, b = (str(uuid4()) for _ in range(3))
    one = preview.new_material_id(c, a, 'application_form')
    assert one == preview.new_material_id(c, a, 'application_form')
    assert one != preview.new_material_id(c, b, 'application_form')
    assert one != preview.new_material_id(c, a, 'lesson_plan')
    with pytest.raises(preview.PackageFinalizationError):
        preview.new_version_id('invalid')
    assert preview.new_version_id(one) != preview.new_version_id(b)


def test_image_header_real_png_and_rejections():
    stream = BytesIO()
    Image.new('RGB', (12, 9)).save(stream, 'PNG')
    stream.seek(0)
    with Image.open(stream) as image:
        assert images.check_image_header(image, 'image/png') == 'image/png'
        with pytest.raises(images.PackageImageError, match='image.content_type_mismatch'):
            images.check_image_header(image, 'image/jpeg')
    for width,height in ((0,1),(images.MAX_EDGE+1,1),(8000,8000)):
        with pytest.raises(images.PackageImageError):
            images.check_dimensions(width,height)
    with pytest.raises(images.PackageImageError, match='image.internal_staging_required'):
        images.validate_image(staging_root=None, staged={})


def test_submission_video_is_link_only():
    assert submission.valid_video_url('https://example.org/video/one')
    for url in ('file:///tmp/x','http://127.0.0.1/x','http://10.0.0.1/x',
                'https://user@example.org/x','https://bad.internal/x',
                'https://example.org:0/x','https://example.org/a b'):
        assert not submission.valid_video_url(url), url
    view = submission.participant_policy_view()
    assert view['video_profile']['file_upload_enabled'] is False
    assert view['video_profile']['required'] is True
    assert all(rule['slot'] != 'video_profile' for rule in view['files'])
    assert view['download_only'] is True


def test_runtime_profile_separates_local_and_operational():
    cfg = SimpleNamespace(competition_workspace_enabled=True,
        competition_workspace_operational_enabled=False, environment='test',
        public_base_url='http://127.0.0.1:18082')
    assert profiles.configured_profile(cfg) == profiles.LOCAL_PROFILE
    cfg.public_base_url = 'https://portal.rcdo02.ru'
    assert profiles.configured_profile(cfg) is None
    cfg.environment = 'production'
    cfg.competition_workspace_operational_enabled = True
    assert profiles.configured_profile(cfg) == profiles.OPERATIONAL_PROFILE
    for url in ('http://portal.rcdo02.ru','https://other.invalid',
                'https://portal.rcdo02.ru:444','https://portal.rcdo02.ru/path',
                'https://portal.rcdo02.ru/?x=1'):
        cfg.public_base_url = url
        assert profiles.configured_profile(cfg) is None
    for profile, synthetic in ((profiles.LOCAL_PROFILE, False),
                               (profiles.OPERATIONAL_PROFILE, True), (None,False)):
        assert not profiles.workspace_matches_profile(profile, synthetic)
    assert profiles.workspace_matches_profile(profiles.LOCAL_PROFILE, True)
    assert profiles.workspace_matches_profile(profiles.OPERATIONAL_PROFILE, False)


def test_registration_revision_policy_rejects_demo_in_operational(monkeypatch):
    monkeypatch.setattr(local, 'local_operational_mode', lambda: True)
    revision = dict(publication_mode='local_test', approval_document_id=None,
                    content='РАБОЧАЯ ТЕСТОВАЯ РЕДАКЦИЯ\nFixture'.encode())
    assert local.registration_revision_allowed(revision, synthetic=True)
    assert not local.registration_revision_allowed(revision, synthetic=False)
    approved = dict(publication_mode='approved', approval_document_id='fixture-approval',
                    approval_details='Fixture metadata', document_id='fixture-edition',
                    content=b'Fixture text')
    # This is only metadata validation, not real approval of a document.
    assert local.registration_revision_allowed(approved, synthetic=False)
    for change in ({'approval_document_id':None}, {'approval_details':'local test only: fixture'},
                   {'document_id':'local-demo-only'}, {'content':revision['content']}):
        assert not local.registration_revision_allowed({**approved, **change}, synthetic=False)


def test_mail_bridge_recipient_and_generation_guards(tmp_path):
    address = 'recipient@synthetic.invalid'
    cfg = SimpleNamespace(email_external_recipient_allowlist=address,
                          email_external_delivery_enabled=True,
                          email_bridge_queue_dir=str(tmp_path),
                          email_bridge_generation=uuid4().hex)
    message = EmailMessage()
    message['To'] = address
    message.set_content('Synthetic fixture')
    assert bridge.permitted_external_message(message, cfg)
    assert bridge.queue_external_message(message, cfg) == (False, 'bridge_generation_not_ready')
    message['Cc'] = 'other@synthetic.invalid'
    assert not bridge.permitted_external_message(message, cfg)
    assert bridge.queue_external_message(message, cfg) == (False, 'external_recipient_not_authorized')
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("base", ["http://127.0.0.1:62658", "http://localhost:62658", "http://127.0.0.1:18082", "http://localhost"])
@pytest.mark.parametrize("recovery", [False, True])
def test_mail_binds_configured_local_origin(base, recovery):
    cfg = SimpleNamespace(email_from_name='Synthetic', email_from_address='sender@example.invalid', public_base_url=base)
    path = 'reset-password' if recovery else 'set-password'
    url = base + '/distant-teacher/' + path + '?token=' + 'a'*32
    arguments = dict(recipient='recipient@example.invalid', user_email='recipient@example.invalid',
                     expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc), email_settings=cfg, recovery=recovery)
    message = mail.build_competition_email(url=url, **arguments)
    assert url in message.get_body(preferencelist=('plain',)).get_content()
    assert url in message.get_body(preferencelist=('html',)).get_content()
    from urllib.parse import urlsplit
    parts = urlsplit(base)
    wrong_port = 18083 if (parts.port or 80) != 18083 else 18084
    for invalid in (url.replace(base, f'http://{parts.hostname}:{wrong_port}'),
                    url.replace(parts.hostname, 'example.invalid'),
                    url.replace(base, f'http://{parts.hostname}:0'),
                    url.replace('http:', 'https:'), url + '#fragment', url + '&extra=1',
                    url.replace('http://', 'http://user@'), url.replace('a'*32, 'short')):
        with pytest.raises(ValueError):
            mail.build_competition_email(url=invalid, **arguments)


@pytest.mark.parametrize("base", ["https://127.0.0.1:18082", "http://example.invalid:18082",
    "http://127.0.0.1:0", "http://user@127.0.0.1:18082", "http://127.0.0.1:18082/path", "http://127.0.0.1:18082?extra=1"])
def test_mail_rejects_nonlocal_or_ambiguous_configured_origin(base):
    cfg = SimpleNamespace(email_from_name='Synthetic', email_from_address='sender@example.invalid', public_base_url=base)
    with pytest.raises(ValueError):
        mail.build_competition_email(recipient='recipient@example.invalid', user_email='recipient@example.invalid',
            url=base+'/distant-teacher/set-password?token='+'a'*32, recovery=False,
            expires_at=datetime(2030, 1, 1, tzinfo=timezone.utc), email_settings=cfg)
