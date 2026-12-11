"""CI-only replay of UNIFY HTTP tests that require a marked loopback database."""
from __future__ import annotations

import json
import os
import secrets
import subprocess
import time

GROUPS = {
    'test_account_activities_api.py': ('unify_account_01', (
        'test_account_activities_aggregate_quiz_and_assignment_state',)),
    'test_account_lesson_progress_api.py': ('unify_account_01', (
        'test_learner_can_complete_lesson_and_detail_returns_progress',
        'test_lesson_auto_completion_rejects_repeat_mutation',
        'test_lesson_complete_rejects_foreign_enrollment_foreign_lesson_and_guest',
        'test_course_completion_requires_required_lessons',
        'test_lesson_complete_rejects_completed_course',
        'test_course_completion_falls_back_to_all_active_lessons_when_none_are_required',
        'test_course_auto_completion_ignores_incomplete_optional_lesson',)),
    'test_account_registry_readiness_propagation_api.py': ('unify_account_02', (
        'test_account_profile_snils_addition_refreshes_mintrud_to_ready',
        'test_account_profile_snils_removal_refreshes_mintrud_to_pending_data',
        'test_account_profile_change_invalidates_approved_mintrud',
        'test_account_profile_unrelated_field_does_not_refresh_registry',)),
    'test_admin_action_required_filters_api.py': ('unify_account_01', (
        'test_admin_enrollments_action_required_filter',)),
    'test_admin_mintrud_registry_api.py': ('unify_account_02', (
        'test_mintrud_admin_list_validate_and_permissions',
        'test_mintrud_admin_context_write_api',
        'test_mintrud_admin_approval_state_machine',
        'test_mintrud_admin_submission_attempt_history',
        'test_mintrud_admin_manual_submission_reconciliation',
        'test_mintrud_admin_submission_attempt_download',
        'test_mintrud_admin_export_preparation_api',
        'test_mintrud_rework_api_contract',
        'test_mintrud_portal_artifact_official_xml_contract',
        'test_mintrud_internal_export_rejects_stale_approval',)),
    'test_auth_rbac_admin_api.py': ('regression_test', (
        'test_admin_can_regenerate_generated_completion_document',
        'test_learner_can_start_and_complete_self_enrolled_course',
        'test_account_course_progress_dates_are_returned',
        'test_complete_course_creates_draft_document',
        'test_draft_completion_document_cannot_be_downloaded_by_learner',
        'test_admin_can_publish_completion_document_for_learner_download',
        'test_learner_course_completion_generates_draft_pdf_file',
        'test_completion_document_keeps_enrollment_course_and_user_integrity',
        'test_admin_can_publish_generated_completion_pdf_without_reupload',
        'test_public_can_verify_published_generated_completion_pdf',)),
    'test_learner_documents_backend_api_contract.py': ('unify_account_01', (
        'test_learner_documents_contract_fields_filters_and_public_verification',
        'test_learner_document_download_rejects_foreign_learner',)),
}
GUARDED_NODES = tuple(f'{file}::{name}' for file, (_, names) in GROUPS.items() for name in names)

RECOVERY_FILE = 'test_mintrud_recovery_flow_api.py'
RECOVERY_TEST = 'test_legacy_reapproval_batch_download_repeat_history_and_no_external_transition'
RECOVERY_NODE = RECOVERY_FILE + '::' + RECOVERY_TEST
RECOVERY_GROUP = {
    RECOVERY_FILE: ('unify_account_01', (RECOVERY_TEST,))
}


PROBE = '''import os, asyncio, asyncpg
from urllib.parse import urlsplit
from app.core.config import settings
u=urlsplit(os.environ['DATABASE_URL'])
assert set(os.listdir('/sys/class/net'))=={'lo'}
assert u.hostname=='127.0.0.1' and u.port==5432 and u.username=='obrtest'
assert settings.database_url==os.environ['DATABASE_URL']
assert not settings.production_exports_enabled and not settings.local_mintrud_xml_export_enabled and not settings.mintrud_production_read_enabled and not settings.email_delivery_enabled
async def main():
 c=await asyncpg.connect(user=u.username,password=u.password,host=u.hostname,port=u.port,database=u.path[1:])
 try:
  row=await c.fetchrow("SELECT current_database(),current_user,host(inet_server_addr()),current_setting('server_version_num'),shobj_description(d.oid,'pg_database'),rolsuper,rolcreatedb,rolcreaterole,rolreplication,rolbypassrls FROM pg_database d CROSS JOIN pg_roles r WHERE d.datname=current_database() AND r.rolname=current_user")
  assert tuple(row)==(u.path[1:],'obrtest','127.0.0.1','160013',os.environ['EXPECTED_DB_MARKER'],False,False,False,False,False)
 finally: await c.close()
asyncio.run(main());print('GUARDED_DB_IDENTITY=PASS')'''

# Require every requested node to pass setup, call and teardown, not merely pytest exit 0.
PYTEST = '''import sys,pytest
nodes=sys.argv[1:]; expected=set(nodes)
class Observer:
 def __init__(self):self.reports={}
 def pytest_collection_finish(self,session):
  collected=[i.nodeid for i in session.items]
  if len(collected)!=len(nodes) or set(collected)!=expected:pytest.exit('GUARDED_COLLECTION_MISMATCH',returncode=2)
 def pytest_runtest_logreport(self,report):
  self.reports.setdefault(report.nodeid,[]).append((report.when,report.outcome,hasattr(report,'wasxfail')))
o=Observer()
code=pytest.main(['-q','--tb=short','-p','no:cacheprovider','-p','pytest_asyncio.plugin','--noconftest',*nodes],plugins=[o])
if code or set(o.reports)!=expected or any(v!=[('setup','passed',False),('call','passed',False),('teardown','passed',False)] for v in o.reports.values()):raise SystemExit(1)
print('GUARDED_CASES='+str(len(nodes))+'/'+str(len(nodes))+'_PASS')'''


def guarded_http_groups(image: str) -> None:
    # The ordinary local/production environment must not run this harness.
    if not (os.getenv('GITHUB_ACTIONS') == 'true' and os.getenv('CI') == 'true'
            and os.getenv('GITHUB_REPOSITORY') == 'disa-ufa/obrportal'
            and os.getenv('RUNNER_ENVIRONMENT') == 'github-hosted'
            and os.getenv('RUNNER_OS') == 'Linux' and os.getenv('RUNNER_TEMP')):
        raise RuntimeError('GUARDED_HTTP_REQUIRES_GITHUB_HOSTED_CI')
    if any(os.getenv(k) for k in ('DOCKER_CONTEXT', 'BUILDKIT_HOST', 'BUILDX_BUILDER')) or os.getenv('DOCKER_HOST') not in (None, '', 'unix:///var/run/docker.sock'):
        raise RuntimeError('GUARDED_HTTP_DOCKER_OVERRIDE')
    if len(GUARDED_NODES) != 35 or len(set(GUARDED_NODES)) != 35:
        raise RuntimeError('GUARDED_HTTP_NODE_SCOPE')

    def docker(*args, timeout=180, check=True):
        try:
            p = subprocess.run(['docker', *args], text=True, encoding='utf-8', errors='replace', capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            raise RuntimeError('GUARDED_DOCKER_TIMEOUT:'+args[0]) from None
        if check and p.returncode:
            raise RuntimeError('GUARDED_DOCKER_FAILED:'+args[0]+':'+str(p.returncode))
        return p

    def out(*args, **kwargs):
        return docker(*args, **kwargs).stdout.strip()

    if out('context','inspect','--format','{{.Endpoints.docker.Host}}') != 'unix:///var/run/docker.sock' or out('info','--format','{{.OSType}}') != 'linux':
        raise RuntimeError('GUARDED_DOCKER_NOT_LOCAL_LINUX')
    def image_id(ref):
        return out('image','inspect','--format','{{.Id}}',ref)
    image = image_id(image)
    redis = image_id(out('compose','images','-q','redis'))
    minio = image_id(out('compose','images','-q','minio'))
    # Do not use a floating PG version: the test guards require 16.13 exactly.
    pg_ref = 'postgres:16.13-alpine'
    docker('pull',pg_ref,timeout=300)
    pg_image = image_id(pg_ref)
    total = 0
    for file, (db, names) in (GROUPS | RECOVERY_GROUP).items():
        token = secrets.token_hex(6)
        label = 'obrportal.ci.guarded='+token
        marker = ('OBRPORTAL_STEP36F_SYNTHETIC_ONLY_'+token if db=='regression_test'
                  else 'OBRPORTAL_UNIFY_ACCOUNT_SYNTHETIC_ONLY_'+token+'_'+db)
        values = {k:secrets.token_hex(24) for k in ('pg','role','s3','jwt','admin','learner')}
        values['admin'] = 'Synthetic!'+values['admin']
        values['learner'] = 'Synthetic!'+values['learner']
        for v in values.values(): print('::add-mask::'+v,flush=True)
        owned = []
        def verify(cid,mode):
            info=json.loads(out('inspect',cid))[0]; h=info['HostConfig']
            if (info['Id']!=cid or info['Config']['Labels'].get('obrportal.ci.guarded')!=token
                or h['NetworkMode']!=mode or h.get('PortBindings') or h.get('PublishAllPorts')
                or h.get('Privileged') or h.get('Binds') or h.get('VolumesFrom') or h.get('PidMode')=='host'
                or h.get('Devices') or h.get('DeviceRequests') or any(m['Type']!='tmpfs' for m in info['Mounts'])):
                raise RuntimeError('GUARDED_CONTAINER_ISOLATION')
        def start(kind,mode,ref,options,command):
            cid=out('create','--pull','never','--name','obr-ci-guarded-'+kind+'-'+token,'--label',label,
                    '--network',mode,'--restart','no','--no-healthcheck',*options,ref,*command)
            owned.append(cid); verify(cid,mode); docker('start',cid); verify(cid,mode); return cid
        def wait(args,expected=None):
            for _ in range(90):
                p=docker(*args,timeout=10,check=False)
                if p.returncode==0 and (expected is None or p.stdout.strip()==expected):return
                time.sleep(1)
            raise RuntimeError('GUARDED_SERVICE_NOT_READY')
        def redact(s):
            for v in values.values():s=s.replace(v,'<SYNTHETIC>')
            return s
        app=None
        try:
            pg=start('pg','none',pg_image,['--memory','1024m','--pids-limit','256','--tmpfs','/var/lib/postgresql/data:rw,nosuid,nodev,size=768m',
                '-e','POSTGRES_USER=postgres','-e','POSTGRES_DB=postgres','-e','POSTGRES_PASSWORD='+values['pg'],
                '-e','POSTGRES_INITDB_ARGS=--auth-host=scram-sha-256'],['-c','listen_addresses=127.0.0.1'])
            wait(['exec',pg,'pg_isready','-h','127.0.0.1','-U','postgres','-d','postgres'])
            def sql(dbname,stmt):
                return out('exec',pg,'psql','-X','-U','postgres','-d',dbname,'-v','ON_ERROR_STOP=1','-qAt','-c',stmt)
            if sql('postgres','SHOW server_version_num')!='160013':raise RuntimeError('GUARDED_PG_VERSION')
            sql('postgres',"CREATE ROLE obrtest LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION NOBYPASSRLS PASSWORD '"+values['role']+"'")
            sql('postgres','CREATE DATABASE '+db+' OWNER obrtest TEMPLATE template0')
            sql('postgres',"COMMENT ON DATABASE "+db+" IS '"+marker+"'")
            for name in (db,'postgres','template1'):sql('postgres','REVOKE CONNECT ON DATABASE '+name+' FROM PUBLIC')
            mode='container:'+pg
            safe=['--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','65534:65534']
            rd=start('redis',mode,redis,[*safe,'--memory','128m','--tmpfs','/data:rw,nosuid,nodev,size=64m,mode=1777','--entrypoint','redis-server'],['--bind','127.0.0.1','--save','','--appendonly','no','--dir','/data'])
            wait(['exec',rd,'redis-cli','-h','127.0.0.1','PING'],'PONG')
            mi=start('minio',mode,minio,[*safe,'--memory','768m','--tmpfs','/data:rw,nosuid,nodev,size=512m,mode=1777','--tmpfs','/tmp:rw,nosuid,nodev,size=32m,mode=1777','-e','HOME=/tmp','-e','MINIO_BROWSER=off','-e','MINIO_UPDATE=off','-e','MINIO_ROOT_USER=synthetic'+token,'-e','MINIO_ROOT_PASSWORD='+values['s3'],'--entrypoint','/usr/bin/minio'],['server','/data','--address','127.0.0.1:9000','--console-address','127.0.0.1:9001'])
            env={'HOME':'/tmp','TMPDIR':'/tmp','PYTHONDONTWRITEBYTECODE':'1','PYTEST_DISABLE_PLUGIN_AUTOLOAD':'1','ENVIRONMENT':'local',
                 'DATABASE_URL':'postgresql+asyncpg://obrtest:'+values['role']+'@127.0.0.1:5432/'+db,
                 'EXPECTED_DB_MARKER':marker,'REDIS_URL':'redis://127.0.0.1:6379/0','SECRET_KEY':values['jwt'],
                 'S3_ENDPOINT_URL':'http://127.0.0.1:9000','S3_ACCESS_KEY':'synthetic'+token,'S3_SECRET_KEY':values['s3'],
                 'AWS_EC2_METADATA_DISABLED':'true','AWS_DEFAULT_REGION':'us-east-1','DOCUMENT_STORAGE_DIR':'/tmp/private',
                 'EMAIL_DELIVERY_ENABLED':'false','PUBLIC_REGISTRATION_ENABLED':'false','PRODUCTION_EXPORTS_ENABLED':'false',
                 'MINTRUD_PRODUCTION_READ_ENABLED':'false','LOCAL_MINTRUD_XML_EXPORT_ENABLED':'false',
                 'DOCUMENT_ORG_INN':'0000000000','DOCUMENT_ORG_NAME':'Synthetic Infrastructure','TEST_BASE_URL':'http://127.0.0.1:8000',
                 'TEST_ADMIN_EMAIL':'admin@obrportal.local','TEST_LEARNER_EMAIL':'learner@obrportal.local',
                 'TEST_ADMIN_PASSWORD':values['admin'],'TEST_LEARNER_PASSWORD':values['learner'],
                 'SEED_ADMIN_EMAIL':'admin@obrportal.local','SEED_DEMO_EMAIL':'learner@obrportal.local',
                 'SEED_ADMIN_PASSWORD':values['admin'],'SEED_DEMO_PASSWORD':values['learner'],'SEED_DEMO_ROLE':'learner_fl',
                 'UNIFY_ADMIN_TEST_DB_MARKER':marker,'UNIFY_LEARNER_TEST_DB_MARKER':marker}
            if db=='unify_account_02':env['UNIFY_MINTRUD_DISPOSABLE_MARKER']=marker
            if db=='regression_test' or file in RECOVERY_GROUP:env['OBRPORTAL_RECOVERY_DISPOSABLE_MARKER']=marker
            flags=[x for k,v in env.items() for x in ('-e',k+'='+v)]
            app=start('app',mode,image,[*safe,'--memory','1536m','--pids-limit','256','--tmpfs','/tmp:rw,nosuid,nodev,size=512m,mode=1777','--workdir','/app',*flags,'--entrypoint','python'],['-B','-c','import time;time.sleep(3600)'])
            def app_exec(*args,timeout=180):
                p=docker('exec',app,*args,timeout=timeout,check=False)
                if p.stdout:print(redact(p.stdout),end='',flush=True)
                if p.returncode:
                    print(redact(p.stderr),end='',flush=True);raise RuntimeError('GUARDED_APP_COMMAND_FAILED')
            app_exec('python','-B','-c',PROBE)
            app_exec('mkdir','-p','/tmp/private')
            wait(['exec',app,'curl','-fsS','--max-time','3','http://127.0.0.1:9000/minio/health/live'])
            app_exec('python','-B','-m','alembic','upgrade','head',timeout=240)
            actual_revision = sql(db,'SELECT version_num FROM alembic_version')
            if actual_revision != '20261204_reg3c_local':
                raise RuntimeError('GUARDED_ALEMBIC_HEAD')
            print('GUARDED_ALEMBIC_HEAD=PASS:20261204_reg3c_local',flush=True)
            for module in ('seed','seed_admin','seed_demo_user'):
                app_exec('python','-B','-m','app.db.'+module)
            if db=='regression_test':app_exec('python','-B','-m','app.db.seed_demo_organization')
            # Only the HTTP server enables registration for the RBAC profile; tests retain false.
            if file in RECOVERY_GROUP:
                assert db == 'unify_account_01'
                verify(pg,'none')
                verify(app,mode)
                app_exec('python','-B','-c',PROBE)
                print('RECOVERY_SERVER_ISOLATION=PASS',flush=True)
            docker('exec','-d','-e','PUBLIC_REGISTRATION_ENABLED='+('true' if db=='regression_test' else 'false'),'-e','PRODUCTION_EXPORTS_ENABLED='+('true' if file in RECOVERY_GROUP else 'false'),app,'sh','-c','exec python -B -m uvicorn app.main:app --host 127.0.0.1 --port 8000 --no-access-log > /tmp/ci-api.log 2>&1')
            wait(['exec',app,'curl','-fsS','--max-time','3','http://127.0.0.1:8000/health'])
            print('GUARDED_GROUP='+file+'|'+str(len(names)),flush=True)
            app_exec('python','-B','-c',PYTEST,*['app/tests/'+file+'::'+n for n in names],timeout=900)
            app_exec('python','-B','-c',PROBE)
            total+=len(names)
        except Exception:
            if app:
                p=docker('exec',app,'tail','-n','80','/tmp/ci-api.log',check=False)
                print(redact(p.stdout),flush=True)
            raise
        finally:
            errors=[]
            for cid in reversed(owned):
                try:
                    if out('inspect','--format','{{index .Config.Labels "obrportal.ci.guarded"}}',cid)!=token:
                        raise RuntimeError('GUARDED_CLEANUP_OWNERSHIP')
                    docker('rm','-f',cid)
                except RuntimeError:
                    errors.append(cid)
            if errors:raise RuntimeError('GUARDED_CLEANUP_REVIEW:'+','.join(errors))
            print('GUARDED_GROUP_CLEANUP=PASS',flush=True)
    if total!=36:raise RuntimeError('GUARDED_HTTP_TOTAL')
    print('UNIFY_GUARDED_HTTP=36/36_PASS',flush=True)
