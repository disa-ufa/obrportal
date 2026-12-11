"""Provision an owned, attested disposable auth PG for the complete pytest run.

Only a CI-labelled runner may be targeted. The PG shares that runner's network
namespace, listens on loopback:55432, has no published ports or persistent data.
The host validates its exact ID/image/nonce before SQL and cleanup. Signing is
performed in a separate short-lived interpreter; no signing key is retained.
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import json
from pathlib import Path
import secrets
import subprocess
import time

LABEL = 'obrportal.ci.auth-stand'
TARGET_LABEL = 'obrportal.ci.auth-launch-target'


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runner-container', required=True)
    parser.add_argument('--docker-context')
    parser.add_argument('--image', default='postgres:16-alpine')
    parser.add_argument('--evidence', required=True, type=Path)
    parser.add_argument('pytest_args', nargs=argparse.REMAINDER)
    args = parser.parse_args()
    docker = ['docker'] + (['--context', args.docker_context] if args.docker_context else [])
    def run(argv, data=None, check=True, timeout=90):
        result = subprocess.run(docker + argv, input=data, capture_output=True, timeout=timeout)
        if check and result.returncode:
            raise RuntimeError('auth_launcher.command_failed:' + argv[0] + ':' + result.stderr.decode(errors='replace')[-1500:])
        return result
    def inspect(ident):
        return json.loads(run(['inspect', ident]).stdout)[0]
    target = inspect(args.runner_container)
    if target['Config']['Labels'].get(TARGET_LABEL) != 'true' or not target['State']['Running']:
        raise RuntimeError('auth_launcher.not_a_ci_runner')
    target_id = target['Id']
    image = json.loads(run(['image', 'inspect', args.image]).stdout)[0]['Id']
    nonce, marker = secrets.token_hex(32), secrets.token_hex(32)
    suffix = nonce[:32]
    db, role = 'obr_auth_test_' + suffix, 'obr_auth_role_' + suffix
    password = secrets.token_hex(32)
    name = 'obrportal-auth-ci-' + suffix
    args.evidence.mkdir(parents=True, exist_ok=True)
    cid = None
    def owned():
        item = inspect(cid)
        if (item['Id'] != cid or item['Name'] != '/' + name or item['Image'] != image
            or item['Config']['Labels'].get(LABEL) != nonce
            or item['HostConfig']['NetworkMode'] != 'container:' + target_id
            or item['HostConfig'].get('PortBindings')
            or any(m['Type'] in ('bind','volume') for m in item['Mounts'])
            or '/var/lib/postgresql/data' not in item['HostConfig'].get('Tmpfs', {})):
            raise RuntimeError('auth_launcher.ownership_or_isolation_mismatch')
        return item
    def sql(body, database='postgres'):
        owned()
        return run(['exec','-i',cid,'psql','-X','-w','-U','postgres','-p','55432','-d',database,'-At','-v','ON_ERROR_STOP=1'], body.encode()).stdout.decode().strip()
    try:
        cid = run(['create','--pull=never','--name',name,'--label',LABEL+'='+nonce,
            '--network','container:'+target_id,'--memory','512m','--pids-limit','128',
            '--tmpfs','/var/lib/postgresql/data:rw,nosuid,nodev,size=384m',
            '-e','POSTGRES_PASSWORD='+secrets.token_hex(32), args.image,
            '-c','port=55432','-c','listen_addresses=127.0.0.1']).stdout.decode().strip()
        owned();run(['start',cid])
        # Require the final server, not the initdb temporary server.
        for _ in range(120):
            result = run(['exec', cid, 'sh', '-ec', 'test "$(cat /proc/1/comm)" = postgres && exec pg_isready -q -t 1 -h /var/run/postgresql -p 55432 -U postgres -d postgres'], check=False)
            if result.returncode == 0:
                break
            time.sleep(.5)
        else:
            raise RuntimeError('auth_launcher.pg_not_ready')
        sql(f"CREATE ROLE {role} LOGIN PASSWORD '{password}' NOSUPERUSER NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION NOBYPASSRLS; CREATE DATABASE {db} OWNER {role};")
        sql(f"REVOKE ALL ON DATABASE {db} FROM PUBLIC; REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT USAGE,CREATE ON SCHEMA public TO {role};",db)
        system_id=sql('SELECT system_identifier FROM pg_control_system();')
        sql(f"""CREATE FUNCTION public.obr_auth_stand_identity()
        RETURNS TABLE(stand_nonce text, stand_marker text, server_system_identifier text, container_identity text)
        LANGUAGE sql SECURITY DEFINER SET search_path=pg_catalog AS $fn$
        SELECT '{nonce}'::text, '{marker}'::text, system_identifier::text, '{cid}'::text FROM pg_catalog.pg_control_system()
        $fn$;
        REVOKE ALL ON FUNCTION public.obr_auth_stand_identity() FROM PUBLIC;
        GRANT EXECUTE ON FUNCTION public.obr_auth_stand_identity() TO {role};""", db)
        definition_hash=sql("SELECT encode(sha256(convert_to(pg_get_functiondef('public.obr_auth_stand_identity()'::regprocedure),'UTF8')),'hex');",db)
        dsn=f'postgresql+asyncpg://{role}:{password}@127.0.0.1:55432/{db}'
        # Full public schema is required even for the isolated per-test schemas:
        # cross-flow pending-registration reads explicitly address public.
        def migrate(url, revision):
            result=run(['exec','-e','DATABASE_URL='+url,'-e','EMAIL_DELIVERY_ENABLED=false',target_id,'alembic','upgrade',revision])
            with (args.evidence/'migrations.log').open('ab') as stream:
                stream.write(result.stdout+result.stderr)
        migrate(dsn, '20261126_membership_reopen_guard')  # Previous main HEAD.
        sql("INSERT INTO public.users(id,email,hashed_password,is_active,is_email_verified,mfa_enabled,created_at,updated_at) VALUES ('schema-witness','schema-witness@example.invalid','synthetic-unusable-witness',false,false,false,clock_timestamp(),clock_timestamp());",db)
        witness=sql("SELECT to_jsonb(u)::text FROM public.users u WHERE id='schema-witness';",db)
        migrate(dsn, 'head')
        assert witness==sql("SELECT to_jsonb(u)::text FROM public.users u WHERE id='schema-witness';",db), 'UPGRADE_CHANGED_EXISTING_USER'
        fresh='obr_schema_fresh_'+suffix
        sql(f"CREATE DATABASE {fresh} OWNER {role};")
        sql(f"REVOKE ALL ON DATABASE {fresh} FROM PUBLIC; REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT USAGE,CREATE ON SCHEMA public TO {role};",fresh)
        migrate(dsn.rsplit('/',1)[0]+'/'+fresh, 'head')
        fingerprint="""SELECT json_build_object(
        'columns',(SELECT json_agg(row_to_json(c) ORDER BY table_name,ordinal_position) FROM (SELECT table_name,column_name,ordinal_position,column_default,is_nullable,data_type,character_maximum_length,udt_name FROM information_schema.columns WHERE table_schema='public') c),
        'constraints',(SELECT json_agg(row_to_json(c) ORDER BY relname,conname) FROM (SELECT t.relname,c.conname,pg_get_constraintdef(c.oid) AS definition FROM pg_constraint c JOIN pg_class t ON t.oid=c.conrelid JOIN pg_namespace n ON n.oid=t.relnamespace WHERE n.nspname='public') c),
        'indexes',(SELECT json_agg(row_to_json(i) ORDER BY tablename,indexname) FROM (SELECT tablename,indexname,indexdef FROM pg_indexes WHERE schemaname='public') i))::text;"""
        upgrade_schema, fresh_schema=sql(fingerprint,db),sql(fingerprint,fresh)
        assert upgrade_schema==fresh_schema, 'FRESH_AND_UPGRADE_SCHEMAS_DIFFER'
        (args.evidence/'schema-qualification.json').write_text(json.dumps(dict(
            fresh_to_head=True,previous_main_to_head=True,existing_user_byte_unchanged=True,
            previous_main_revision='20261126_membership_reopen_guard',
            schema_sha256=hashlib.sha256(upgrade_schema.encode()).hexdigest(),
            columns_constraints_indexes_identical=True),indent=2),encoding='utf-8')
        now=int(time.time())
        payload=dict(version=1,stand_nonce=nonce,stand_marker=marker,server_system_identifier=system_id,
            container_identity=cid,database=db,role=role,database_owner=role,launcher_owner_role='postgres',
            dsn=dsn,issued_at=now-1,expires_at=now+3500,attestation_definition_sha256=definition_hash)
        signer='''import json,sys,base64
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding,PublicFormat
p=json.load(sys.stdin); k=Ed25519PrivateKey.generate()
m=json.dumps(p,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
def sign(payload):
 message=json.dumps(payload,sort_keys=True,separators=(',',':'),ensure_ascii=False,allow_nan=False).encode()
 return dict(key_id='disposable-host-launcher',signature=base64.b64encode(k.sign(message)).decode(),payload=payload)
negative=[]
for field,value in [('stand_marker','0'*64),('server_system_identifier','1'),('attestation_definition_sha256','0'*64)]:
 negative.append(sign({**p,field:value}))
print(json.dumps(dict(public_key=base64.b64encode(k.public_key().public_bytes(Encoding.Raw,PublicFormat.Raw)).decode(),envelope=sign(p),negative_envelopes=negative)))
'''
        signed=json.loads(run(['exec','-i',target_id,'python','-c',signer],json.dumps(payload).encode()).stdout)
        pytest_args=args.pytest_args
        if pytest_args and pytest_args[0]=='--': pytest_args=pytest_args[1:]
        signed['pytest_args']=pytest_args or ['app/tests','-q']
        owned()
        result=run(['exec','-i',target_id,'python','scripts/run_authorized_pytest.py'],json.dumps(signed).encode(),check=False,timeout=3300)
        (args.evidence/'pytest.log').write_bytes(result.stdout+result.stderr)
        print((result.stdout+result.stderr).decode(errors='replace'),end='')
        (args.evidence/'result.json').write_text(json.dumps(dict(container_id=cid,image=image,
            target_id=target_id,system_identifier=system_id,stand_nonce=nonce,pytest_exit=result.returncode,
            role_unprivileged=True,ports_published=False,persistent_data=False),indent=2),encoding='utf-8')
        return result.returncode
    finally:
        if cid:
            owned();run(['rm','-f',cid])
            if run(['inspect',cid],check=False).returncode==0:
                raise RuntimeError('auth_launcher.cleanup_unconfirmed')
            (args.evidence/'cleanup.json').write_text(json.dumps(dict(container_id=cid,owned=True,absent=True)),encoding='utf-8')


if __name__=='__main__':
    raise SystemExit(main())
