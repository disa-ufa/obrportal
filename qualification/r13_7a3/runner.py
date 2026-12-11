"""Runner-only orchestration; never run against local Docker or a live database."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import shutil
import subprocess
import sys
import tempfile
import time

MAIN = '5e372df734c0c88088b636241d8cf5abfcdc9c35'
TREE = 'fd72481d2be39f2151dcaf0bcc42816e25326b34'
HERE = Path(__file__).resolve().parent
OWNED = []
NONCE = ''
EVIDENCE = None


class BoundaryFailure(Exception):
    pass


def command(args, *, data=None, timeout=180, permit_failure=False):
    p = subprocess.run([str(x) for x in args], input=data, text=True,
                       stdout=subprocess.PIPE, stderr=subprocess.PIPE, timeout=timeout)
    if p.returncode and not permit_failure:
        # Never echo command arguments, SQL, mail, tokens or connection strings.
        codes = re.findall(r'(?:PUBLICATION_EXECUTOR_ERROR=|QUALIFICATION_ERROR=)[A-Za-z0-9._:-]+', p.stderr)
        raise BoundaryFailure('command_exit_' + str(p.returncode) + (':' + ','.join(codes) if codes else ''))
    return p


def record(name, value):
    (EVIDENCE / (name + '.json')).write_text(json.dumps(value, indent=2, sort_keys=True) + '\n')


def stage(name):
    print('QUALIFICATION_STAGE=' + name, flush=True)


def docker_create(args):
    cid = command(['docker', 'create', '--label', 'obr.r137=' + NONCE, *args]).stdout.strip()
    assert re.fullmatch('[a-f0-9]{64}', cid)
    OWNED.append(cid)
    return cid


def inspect(cid):
    value = json.loads(command(['docker', 'inspect', cid]).stdout)[0]
    assert value['Id'] == cid and value['Config']['Labels']['obr.r137'] == NONCE
    return value


def start(cid):
    inspect(cid)
    command(['docker', 'start', cid])


def execute(cid, args, data=None, timeout=180, user='1001:1001', permit_failure=False):
    inspect(cid)
    return command(['docker', 'exec', '-i', '--user', user, cid, *args], data=data,
                   timeout=timeout, permit_failure=permit_failure)


def oneshot(image, args, mounts=(), *, data=None, namespace='none', memory='2g', timeout=240, env=None):
    opts = ['-i', '--network', namespace, '--read-only', '--user', '1001:1001',
            '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
            '--memory', memory, '--pids-limit', '256', '--tmpfs', '/tmp:rw,nosuid,nodev,size=512m',
            '-e', 'HOME=/tmp', '-e', 'PYTHONPATH=/app:/app/material_worker']
    if env:
        opts += ['--env-file', env]
    for source, target, readonly in mounts:
        opts += ['--mount', f'type=bind,src={source},dst={target}' + (',readonly' if readonly else '')]
    cid = docker_create([*opts, image, *args])
    # start -a does not attach stdin unless -i is supplied.
    p = command(['docker', 'start', '-a', '-i', cid], data=data, timeout=timeout, permit_failure=True)
    container = inspect(cid)
    assert container['Config']['OpenStdin'] is True
    state = container['State']
    if p.returncode or state['ExitCode']:
        codes = re.findall(r'(?:PUBLICATION_EXECUTOR_ERROR=|QUALIFICATION_ERROR=)[A-Za-z0-9._:-]+', p.stderr + p.stdout)
        raise BoundaryFailure('isolated_process_exit_' + str(state['ExitCode']) + ':' + ','.join(codes))
    return p.stdout


def private(path):
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.chmod(0o700)
    return path


def run(subject):
    global NONCE
    assert os.environ.get('GITHUB_ACTIONS') == 'true'
    assert os.environ.get('RUNNER_ENVIRONMENT') == 'github-hosted'
    assert os.environ.get('GITHUB_REPOSITORY') == 'disa-ufa/obrportal'
    assert os.environ.get('GITHUB_REF') == 'refs/heads/codex/qualification-r13-7a2'
    assert command(['git', '-C', subject, 'rev-parse', 'HEAD']).stdout.strip() == MAIN
    assert command(['git', '-C', subject, 'rev-parse', 'HEAD^{tree}']).stdout.strip() == TREE
    assert not command(['git', '-C', subject, 'status', '--porcelain']).stdout.strip()
    available = int(next(x.split()[1] for x in Path('/proc/meminfo').read_text().splitlines() if x.startswith('MemAvailable:'))) * 1024
    free = shutil.disk_usage(subject).free
    record('identity', {'subject_commit': MAIN, 'subject_tree': TREE,
                        'harness_commit': os.environ['GITHUB_SHA'], 'runner': 'ubuntu-24.04 standard',
                        'available_ram_bytes': available, 'free_disk_bytes': free,
                        'reused_ci': {'run': 48790901298, 'backend': 3184, 'frontend': 495},
                        'local_runtime_access': False, 'private_data_inputs': False})
    if available < 7 * 1024**3 or free < 9 * 1024**3:
        raise BoundaryFailure('runner_resource_gate')
    NONCE = 'r137-' + secrets.token_hex(8)
    root = private(Path(tempfile.mkdtemp(prefix=NONCE + '-', dir=os.environ['RUNNER_TEMP'])))
    control = private(root / 'control')
    storage = private(root / 'storage')
    private(storage / '.material-dispatch')
    publication = private(root / 'publication')
    for n in ('stage', 'originals', 'previews'):
        private(publication / n)
    signatures = private(root / 'signatures')
    dbname = 'r137_' + secrets.token_hex(6)
    dbuser = 'fixture_' + secrets.token_hex(6)
    dbpass = secrets.token_hex(24)
    marker = secrets.token_hex(24)
    env = root / 'fixture.env'
    values = {
        'ENVIRONMENT': 'test', 'DATABASE_URL': f'postgresql+asyncpg://{dbuser}:{dbpass}@127.0.0.1:55432/{dbname}',
        'REDIS_URL': 'redis://127.0.0.1:6379/0', 'SECRET_KEY': secrets.token_hex(32),
        'PUBLIC_BASE_URL': 'http://127.0.0.1:18082', 'COMPETITION_WORKSPACE_ENABLED': 'true',
        'COMPETITION_WORKSPACE_MARKER': marker, 'COMPETITION_WORKSPACE_OPERATIONAL_ENABLED': 'false',
        'COMPETITION_REGISTRATION_LOCAL_OPERATIONAL_ENABLED': 'true',
        'PUBLIC_REGISTRATION_ENABLED': 'true', 'EMAIL_DELIVERY_ENABLED': 'true',
        'EMAIL_EXTERNAL_DELIVERY_ENABLED': 'false', 'EMAIL_FROM_ADDRESS': 'qualification@example.com',
        'SMTP_HOST': 'obr-reg3c-mail', 'SMTP_PORT': '2525', 'SMTP_USE_TLS': 'true', 'SMTP_USE_SSL': 'false',
        'SMTP_TIMEOUT_SECONDS': '10', 'MATERIAL_DISPATCH_ENABLED': 'true',
        'MATERIAL_SUBMISSION_ENABLED': 'true', 'DOCUMENT_STORAGE_DIR': '/fixture-storage',
        'MATERIAL_PUBLICATION_DIR': '/competition-packages', 'PRODUCTION_EXPORTS_ENABLED': 'false',
        'PYTHONPATH': '/app:/app/material_worker', 'HOME': '/tmp',
    }
    env.write_text(''.join(f'{k}={v}\n' for k, v in values.items()))
    env.chmod(0o600)
    (control / 'bootstrap.json').write_text(json.dumps({'database': dbname, 'user': dbuser,
        'password': dbpass, 'marker': marker, 'host': '127.0.0.1', 'port': 55432}))
    (control / 'bootstrap.json').chmod(0o600)
    stage('DEPENDENCY_SETUP')
    # Only new runner-generated keys. Neither the key nor fixture environment is an artifact.
    command(['openssl', 'req', '-x509', '-newkey', 'rsa:2048', '-nodes', '-days', '1',
             '-subj', '/CN=obr-reg3c-mail', '-addext', 'subjectAltName=DNS:obr-reg3c-mail',
             '-keyout', control / 'smtp.key', '-out', root / 'smtp.crt'])
    (control / 'smtp.key').chmod(0o600)
    shutil.copyfile(root / 'smtp.crt', control / 'smtp.crt')
    command(['docker', 'pull', 'postgres:16-alpine'], timeout=300)
    command(['docker', 'pull', 'redis:7-alpine'], timeout=300)
    command(['docker', 'build', '-t', NONCE + '-subject', subject / 'backend'], timeout=1000)
    testdocker = root / 'Dockerfile'
    testdocker.write_text(f'''FROM {NONCE}-subject
RUN apt-get update && apt-get install -y --no-install-recommends clamav clamav-freshclam poppler-utils qpdf ffmpeg libreoffice-writer && rm -rf /var/lib/apt/lists/*
RUN pip install aiosmtpd==1.4.6 olefile==0.47 defusedxml==0.7.1
COPY smtp.crt /usr/local/share/ca-certificates/r137-synthetic.crt
RUN update-ca-certificates
''')
    command(['docker', 'build', '-t', NONCE + '-test', '-f', testdocker, root], timeout=900)
    image = NONCE + '-test'
    package_info = command(['docker', 'run', '--rm', '--network', 'none', '-e', 'PYTHONPATH=/app:/app/material_worker', '--label', 'obr.r137=' + NONCE, image,
                            'sh', '-ec', 'for tool in clamscan freshclam qpdf pdftoppm ffmpeg ffprobe soffice libreoffice; do command -v "$tool"; done; python -c "import olefile, defusedxml, package_processing"; python -m pip freeze; dpkg-query -W clamav clamav-freshclam libreoffice-writer poppler-utils qpdf ffmpeg; clamscan --version']).stdout
    record('dependencies', {'installed_versions': package_info.splitlines(),
        'images': {tag: json.loads(command(['docker', 'image', 'inspect', tag]).stdout)[0]['Id']
                   for tag in [NONCE + '-subject', image, 'postgres:16-alpine', 'redis:7-alpine']}})
    # Definitions are downloaded once, before any application runtime is started.
    fc = root / 'freshclam.conf'
    fc.write_text('DatabaseDirectory /signatures\nDatabaseOwner root\nDatabaseMirror database.clamav.net\nDNSDatabaseInfo current.cvd.clamav.net\nConnectTimeout 20\nReceiveTimeout 90\nMaxAttempts 1\n')
    updater = docker_create(['--memory', '2g', '--pids-limit', '128',
        '--mount', f'type=bind,src={signatures},dst=/signatures',
        '--mount', f'type=bind,src={fc},dst=/freshclam.conf,readonly', image,
        'freshclam', '--config-file=/freshclam.conf', '--stdout'])
    scan_ready = False
    try:
        command(['docker', 'start', '-a', updater], timeout=420, permit_failure=True)
        state = inspect(updater)['State']
        scan_ready = state['ExitCode'] == 0 and not state['Running'] and all(
            len(list(signatures.glob(stem + '.c?d'))) == 1 for stem in ('main', 'daily', 'bytecode'))
    except subprocess.TimeoutExpired:
        scan_ready = False
    sigs = {p.name: {'sha256': hashlib.sha256(p.read_bytes()).hexdigest(), 'size_bytes': p.stat().st_size}
            for p in signatures.iterdir() if p.suffix in ('.cvd', '.cld')}
    record('scanner_database', {'official_freshclam_exit': inspect(updater)['State']['ExitCode'],
                                'ready': scan_ready, 'files': sigs, 'download_attempts': 1})
    stage('REUSE_7_VERIFIED_WORKER_NEGATIVES')
    record('strict', {'kind': 'reused_prior_unit_negatives_NOT_new_execution_NOT_real_scan_evidence', 'subject_commit': '5e372df734c0c88088b636241d8cf5abfcdc9c35', 'evidence': [{'run_id': 48810283321, 'strict_sha256': '18b018f70a5d446a111c78cc8a510929cc7ad9ebde3c76cfbd2d72ff2156a4c9', 'nodes': ['test_missing_scan_rejected', 'test_rejected_scan_denied', 'test_scan_hash_mismatch_denied', 'test_scan_size_mismatch_denied', 'test_scope_mismatch_denied', 'test_version_mismatch_denied'], 'result': 'PASS'}, {'run_id': 48811316451, 'strict_sha256': '2339ba67d92adf6f5f3879d7a43717dfbc3f8ae35baa22e3a9ee80dc107f4692', 'nodes': ['test_publication_failure_no_success_receipt'], 'result': 'PASS'}]})
    stage('ISOLATED_DATABASE_AND_HTTP')
    fixture = docker_create(['--network', 'none', '--read-only', '--user', '1001:1001',
        '--memory', '2g', '--pids-limit', '256', '--cap-drop', 'ALL', '--security-opt', 'no-new-privileges',
        '--add-host', 'obr-reg3c-mail:127.0.0.1', '--tmpfs', '/tmp:rw,nosuid,nodev,size=512m',
        '--env-file', env, '--mount', f'type=bind,src={HERE},dst=/harness,readonly',
        '--mount', f'type=bind,src={control},dst=/control',
        '--mount', f'type=bind,src={storage},dst=/fixture-storage',
        '--mount', f'type=bind,src={publication},dst=/competition-packages,readonly',
        image, 'sleep', 'infinity'])
    start(fixture)
    pg_env = root / 'pg.env'
    pg_env.write_text(f'POSTGRES_PASSWORD={secrets.token_hex(24)}\nPOSTGRES_DB=postgres\n')
    pg_env.chmod(0o600)
    pg = docker_create(['--network', 'container:' + fixture, '--env-file', pg_env,
        '--memory', '1g', '--pids-limit', '128', '--tmpfs', '/var/lib/postgresql/data:rw,size=1g',
        'postgres:16-alpine', 'postgres', '-p', '55432', '-c', 'max_connections=30', '-c', 'shared_buffers=64MB'])
    redis = docker_create(['--network', 'container:' + fixture, '--memory', '128m', '--pids-limit', '64',
        'redis:7-alpine', 'redis-server', '--bind', '127.0.0.1', '--save', '', '--appendonly', 'no', '--maxmemory', '64mb'])
    start(pg)
    start(redis)
    for _ in range(40):
        p = execute(pg, ['pg_isready', '-h', '127.0.0.1', '-p', '55432', '-U', 'postgres'],
                    user='postgres', permit_failure=True)
        if p.returncode == 0:
            break
        time.sleep(0.5)
    else:
        raise BoundaryFailure('postgres_startup')
    sql = f"CREATE ROLE {dbuser} LOGIN PASSWORD '{dbpass}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOBYPASSRLS;\nCREATE DATABASE {dbname} OWNER {dbuser};\nREVOKE ALL ON DATABASE {dbname} FROM PUBLIC;\nGRANT CONNECT ON DATABASE {dbname} TO {dbuser};\n"
    execute(pg, ['psql', '-X', '-v', 'ON_ERROR_STOP=1', '-p', '55432', '-U', 'postgres'], data=sql, user='postgres')
    execute(fixture, ['alembic', 'upgrade', 'head'], timeout=180)
    execute(fixture, ['python', '/harness/journey.py', 'bootstrap'])
    command(['docker', 'exec', '-d', '--user', '1001:1001', fixture, 'uvicorn', 'app.main:app',
             '--host', '127.0.0.1', '--port', '8000', '--no-access-log', '--log-level', 'critical'])
    for _ in range(40):
        p = execute(fixture, ['python', '-c', 'import urllib.request; urllib.request.urlopen("http://127.0.0.1:8000/health",timeout=1).read()'], permit_failure=True)
        if p.returncode == 0:
            break
        time.sleep(0.5)
    else:
        raise BoundaryFailure('http_startup')
    execute(fixture, ['python', '/harness/journey.py', 'registration'], timeout=120)
    shutil.copyfile(control / 'journey.json', EVIDENCE / 'journey.json')
    if not scan_ready:
        raise BoundaryFailure('official_scanner_definitions_unavailable_remaining_material_journey_BLOCKED')
    # Runtime namespace has only loopback services and no external network.
    namespace = 'container:' + fixture
    resource_evidence = {cid: {'image': inspect(cid)['Image'], 'network': inspect(cid)['HostConfig']['NetworkMode'],
                              'memory_limit_bytes': inspect(cid)['HostConfig']['Memory']} for cid in (fixture, pg, redis)}
    record('runtime_isolation', {'resources': resource_evidence, 'published_ports': False,
                               'repository_secrets_used': False, 'docker_socket_in_app': False})
    for index in range(7):
        stage('MATERIAL_' + str(index + 1))
        execute(fixture, ['python', '/harness/journey.py', 'upload', str(index)], timeout=120)
        request = json.loads((control / 'request.json').read_text())
        jobroot = private(root / ('job-' + str(index)))
        for n in ('stage', 'work', 'originals', 'previews'):
            private(jobroot / n)
        op = request['job']['operation_id']
        source = storage / '.material-dispatch' / op / 'payload'
        assert source.is_file() and not source.is_symlink()
        assert hashlib.sha256(source.read_bytes()).hexdigest() == request['job']['sha256']
        out = oneshot(image, ['python', '/harness/inside.py', 'process'],
            [(HERE, '/harness', True), (source, '/input/payload', True),
             (signatures, '/signatures', True), (jobroot, '/job', False)],
            data=json.dumps(request), env=env, memory='3g', timeout=240)
        processed = json.loads(out)
        request['processed'] = processed
        record('material_' + str(index + 1), {'operation_id': op, 'slot': request['job']['slot'],
            'sha256': request['job']['sha256'], 'size_bytes': request['job']['size_bytes'],
            'actual_scan': processed['scan'], 'processed': True})
        out = oneshot(image, ['python', '/app/material_worker/publication_executor.py', 'prepare'],
            [(jobroot, '/publication-job', True), (publication, '/publication-storage', False)],
            data=json.dumps(request), env=env)
        prepared = json.loads(out)
        # Negative receipt test uses an actually scanned and promoted object.
        request['prepared'] = prepared
        oneshot(image, ['python', '/harness/inside.py', 'receipt-negatives'],
                [(HERE, '/harness', True)], data=json.dumps(request), env=env)
        journal = root / ('journal-' + str(index) + '.json')
        journal.write_text(json.dumps({'schema': 'obrportal-host-publication-journal-v1', **prepared}, separators=(',', ':')))
        journal.chmod(0o600)
        request['journal_sha256'] = hashlib.sha256(journal.read_bytes()).hexdigest()
        request.update(connection=json.loads((control / 'bootstrap.json').read_text()), workspace_marker=marker)
        request['connection'].pop('marker')
        out = oneshot(image, ['python', '/app/material_worker/publication_executor.py', 'commit'],
            [(journal, '/publication-intent.json', True), (publication, '/publication-storage', True)],
            namespace=namespace, data=json.dumps(request), env=env)
        assert json.loads(out)['state'] == 'committed'
        (control / 'committed.json').write_text(json.dumps(request))
        execute(fixture, ['python', '/harness/journey.py', 'verify-material'], timeout=120)
        shutil.copyfile(control / 'journey.json', EVIDENCE / 'journey.json')
        value = json.loads((EVIDENCE / ('material_' + str(index + 1) + '.json')).read_text())
        value.update(promotion=True, receipt_negative_checks=True, finalize_committed=True,
                     owner_download_sha256_verified=True)
        record('material_' + str(index + 1), value)
    stage('SUBMISSION_COMMITTEE_AND_EXPERT')
    execute(fixture, ['python', '/harness/journey.py', 'submission'], timeout=120)
    shutil.copyfile(control / 'journey.json', EVIDENCE / 'journey.json')
    assert not command(['git', '-C', subject, 'status', '--porcelain', '--untracked-files=all']).stdout.strip()


def validate_evidence(path):
    files = list(path.iterdir())
    assert files and all(p.is_file() and p.suffix == '.json' and not p.is_symlink() for p in files)
    assert sum(p.stat().st_size for p in files) <= 50 * 1024**2
    forbidden = re.compile(r'(?i)postgres(?:ql)?\+?[^\s]*://|-----BEGIN .*PRIVATE KEY-----|gh[pousr]_[A-Za-z0-9]{20,}|Bearer [A-Za-z0-9._-]{20,}')
    for p in files:
        text = p.read_text()
        json.loads(text)
        assert not forbidden.search(text), 'evidence_sensitive_content'
    checksums = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in files if p.name != 'checksums.json'}
    (path / 'checksums.json').write_text(json.dumps(checksums, indent=2) + '\n')


def main():
    global EVIDENCE
    parser = argparse.ArgumentParser()
    parser.add_argument('--subject', type=Path)
    parser.add_argument('--evidence', type=Path)
    parser.add_argument('--check-evidence', type=Path)
    a = parser.parse_args()
    if a.check_evidence:
        validate_evidence(a.check_evidence)
        return 0
    EVIDENCE = a.evidence.resolve()
    EVIDENCE.mkdir(mode=0o700, parents=True)
    state = {'conclusion': 'IN_PROGRESS', 'application_modified': False, 'local_runtime_touched': False}
    code = 1
    try:
        run(a.subject.resolve())
        state['conclusion'] = 'PASS'
        code = 0
    except Exception as exc:
        state['conclusion'] = 'FAIL_OR_BLOCKED'
        state['exception_type'] = type(exc).__name__
        if isinstance(exc, BoundaryFailure):
            state['safe_reason'] = str(exc)
        # Traceback locations only; no variables, SQL or unsafe exception messages.
        import traceback
        state['locations'] = [{'file': Path(x.filename).name, 'line': x.lineno, 'function': x.name}
                              for x in traceback.extract_tb(exc.__traceback__)]
        print('QUALIFICATION_STOPPED=' + type(exc).__name__, flush=True)
    finally:
        cleanup = []
        for cid in reversed(OWNED):
            try:
                inspect(cid)
                command(['docker', 'rm', '-f', cid])
                cleanup.append({'container_id': cid, 'owned_cleanup': True})
            except Exception:
                cleanup.append({'container_id': cid, 'owned_cleanup': False})
        # Copy only fixed public report files, never private control/fixture files.
        if 'RUNNER_TEMP' in os.environ and NONCE:
            for root in Path(os.environ['RUNNER_TEMP']).glob(NONCE + '-*'):
                for name in ('strict.json', 'journey.json', 'failure.json'):
                    p = root / 'control' / name
                    if p.is_file():
                        shutil.copyfile(p, EVIDENCE / name)
        state['cleanup'] = cleanup
        record('result', state)
        validate_evidence(EVIDENCE)
    return code


if __name__ == '__main__':
    raise SystemExit(main())
