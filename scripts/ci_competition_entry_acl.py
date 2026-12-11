#!/usr/bin/env python3
"""Disposable PostgreSQL 16 qualification of the actual Entry ACL policy.

The 23-case body and semantic snapshots derive from ENTRY-R3B.5B-R2,
qualified runner SHA256 f538f8ae6845971727dda934dda53279d08fa8297deaef9dd30ea06f9c35ccc3.
Only local-stand preservation checks were removed. No working credentials or DB.
"""
from __future__ import annotations
import pathlib,json,subprocess,hashlib,time,uuid,traceback,re,sys,os,argparse,signal,contextlib,io
import check_competition_entry_release_acl as release_guard
ROOT=pathlib.Path(__file__).resolve().parents[1]
POLICY=ROOT/'scripts/competition_entry_acl.sql'
D=None;CID=None;NAME=None;TOKEN=None;IMAGE=None;IMAGE_ID=None;HOST=None
DB=None;RESULTS=[];COMMANDS=[];RELEASE_RESULTS=[]
LABEL='obrportal.ci.entry_acl'
def sha(p):return hashlib.sha256(pathlib.Path(p).read_bytes()).hexdigest()
def save(n,x):(D/n).write_text(json.dumps(x,ensure_ascii=False,indent=2),encoding='utf-8')
def docker(*args,data=None):
    if args[0] not in ('create','start','inspect','exec','rm','image'):
        raise RuntimeError('DOCKER_COMMAND_REFUSED')
    if args[0] in ('start','rm','exec'):
        target=args[2 if args[1] in ('-i','-f') else 1]
        if not CID or target!=CID:raise RuntimeError('OWNED_ID_REQUIRED')
    p=subprocess.run(['docker','--host',HOST,*args],input=data,stdout=subprocess.PIPE,stderr=subprocess.PIPE,timeout=90,env=release_guard.clean_environment())
    COMMANDS.append({'arguments':list(args),'exit_code':p.returncode});return p
def inspect_ids(ids):
    p=docker('inspect',*ids)
    if p.returncode:raise RuntimeError('OWNED_CONTAINER_UNAVAILABLE')
    return json.loads(p.stdout)
def own():
    c=inspect_ids([CID or NAME])[0]
    if (c['Name']!='/'+NAME or c['Config']['Labels'].get(LABEL)!=TOKEN
        or (CID and c['Id']!=CID) or c['Image']!=IMAGE_ID
        or c['HostConfig']['NetworkMode']!='none' or c['HostConfig'].get('PortBindings')
        or any(m['Type'] in ('bind','volume') for m in c['Mounts'])
        or '/var/lib/postgresql/data' not in c['HostConfig'].get('Tmpfs',{})):
        raise RuntimeError('OWNERSHIP_OR_ISOLATION_MISMATCH')
    return c
def sql(s,user='postgres',db=None):
    own();return docker('exec','-i',CID,'psql','-X','-w','-h','/var/run/postgresql','-U',user,'-d',db or DB,'-v','ON_ERROR_STOP=1','-At',data=s.encode())
def ok(s,user='postgres',db=None):
    p=sql(s,user,db);assert p.returncode==0,p.stderr.decode();return p.stdout.decode()
def json_query(s):return json.loads(next(l for l in ok(s).splitlines() if l.startswith('{')))
SNAP=r"""SELECT json_build_object(
'roles',(SELECT json_agg(json_build_object('name',rolname,'login',rolcanlogin,'super',rolsuper,'inherit',rolinherit,'createdb',rolcreatedb,'createrole',rolcreaterole,'replicate',rolreplication,'bypass',rolbypassrls) ORDER BY rolname) FROM pg_roles WHERE rolname LIKE 'acl_%'),
'memberships',(SELECT coalesce(json_agg(json_build_object('role',r.rolname,'member',u.rolname,'grantor',g.rolname,'admin',m.admin_option,'inherit',m.inherit_option,'set',m.set_option) ORDER BY r.rolname,u.rolname,g.rolname),'[]') FROM pg_auth_members m JOIN pg_roles r ON r.oid=m.roleid JOIN pg_roles u ON u.oid=m.member JOIN pg_roles g ON g.oid=m.grantor WHERE r.rolname LIKE 'acl_%'),
'relations',(SELECT json_agg(json_build_object('name',c.relname,'owner',pg_get_userbyid(c.relowner),'rls',c.relrowsecurity,'force_rls',c.relforcerowsecurity,'acl',
(SELECT coalesce(json_agg(json_build_object('grantor',pg_get_userbyid(x.grantor),'grantee',CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,'privilege',x.privilege_type,'grantable',x.is_grantable) ORDER BY x.grantor,x.grantee,x.privilege_type),'[]') FROM aclexplode(coalesce(c.relacl,acldefault('r',c.relowner))) x),
'columns',(SELECT json_agg(json_build_object('name',a.attname,'acl',(SELECT coalesce(json_agg(json_build_object('grantor',pg_get_userbyid(x.grantor),'grantee',CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,'privilege',x.privilege_type,'grantable',x.is_grantable) ORDER BY x.grantor,x.grantee,x.privilege_type),'[]') FROM aclexplode(a.attacl) x)) ORDER BY a.attnum) FROM pg_attribute a WHERE a.attrelid=c.oid AND a.attnum>0 AND NOT a.attisdropped)) ORDER BY c.relname) FROM pg_class c JOIN pg_namespace n ON n.oid=c.relnamespace WHERE n.nspname='public' AND c.relkind='r'),
'schemas',(SELECT json_agg(json_build_object('name',n.nspname,'owner',pg_get_userbyid(n.nspowner),'acl',(SELECT json_agg(json_build_object('grantor',pg_get_userbyid(x.grantor),'grantee',CASE WHEN x.grantee=0 THEN 'PUBLIC' ELSE pg_get_userbyid(x.grantee) END,'privilege',x.privilege_type,'grantable',x.is_grantable) ORDER BY x.grantor,x.grantee,x.privilege_type) FROM aclexplode(coalesce(n.nspacl,acldefault('n',n.nspowner))) x)) ORDER BY n.nspname) FROM pg_namespace n WHERE n.nspname='public'))::text;"""
def snapshot():return json_query(SNAP)
def data_snapshot():
    tables=['competitions','competition_memberships','competition_applications','roles','user_roles']+['competition_closed_'+str(i) for i in range(1,9)]
    expressions=["'"+t+"',(SELECT md5(coalesce(string_agg(to_jsonb(t)::text,E'\\n' ORDER BY to_jsonb(t)::text),'')) FROM public."+t+' t)' for t in tables]
    return json_query('SELECT json_build_object('+','.join(expressions)+')::text;')
def policy(mode='verify',expect=None,source=None,dbvar=None):
    dbvar=DB if dbvar is None else dbvar
    own();body=source if source is not None else POLICY.read_bytes()
    p=docker('exec','-i',CID,'psql','-X','-w','-h','/var/run/postgresql','-U','postgres','-d',DB,'-v','ON_ERROR_STOP=1',
        '-v','entry_db='+dbvar,'-v','entry_login=acl_login','-v','entry_api_role=acl_api','-v','entry_owner=acl_owner','-v','entry_mode='+mode,'-f','-',data=body)
    if expect:assert p.returncode!=0 and expect in p.stderr.decode(),p.stderr.decode()
    else:assert p.returncode==0 and b'ENTRY_RUNTIME_ACL=PASS' in p.stdout,p.stderr.decode()
    return {'exit_code':p.returncode,'stdout':p.stdout.decode(),'stderr':p.stderr.decode()}
def record(n,name,result):RESULTS.append({'number':n,'name':name,'result':'PASS',**result});save('test-results.json',RESULTS);print('TEST_'+str(n)+'=PASS',flush=True)
def ordinary(n,name,fn,unchanged=True):
    before=snapshot();data_before=data_snapshot();result=fn();after=snapshot()
    assert data_before==data_snapshot(),'SYNTHETIC_DATA_CHANGED_'+str(n)
    if unchanged:assert before==after,'ACL_CHANGED_'+str(n)
    save('test-'+str(n)+'-snapshots.json',{'original':before,'after':after,'business_data_hashes_unchanged':data_before});record(n,name,{'policy':result,'fixture_restored':True})
def negative(n,name,setup,undo,mode='verify',error=None):
    before=snapshot();data_before=data_snapshot();ok(setup);bad=snapshot();assert bad!=before
    if n==3:release_tests(False,'partial_acl')
    save('test-'+str(n)+'-snapshots.json',{'original':before,'violation':bad})
    result=policy(mode,expect=error);refused=snapshot();assert refused==bad,'POLICY_MUTATED_DENIED_FIXTURE'
    ok(undo);restored=snapshot()
    save('test-'+str(n)+'-snapshots.json',{'original':before,'violation':bad,'after_policy_refusal':refused,'restored':restored,'business_data_hashes_unchanged':data_before})
    assert restored==before,'FIXTURE_UNDO_DIFFERENCE_'+str(n)
    assert data_before==data_snapshot(),'SYNTHETIC_DATA_CHANGED_'+str(n)
    record(n,name,{'policy':result,'fixture_restored':True})

def setup():
    ok('CREATE DATABASE '+DB+';',db='postgres')
    schema="CREATE ROLE acl_owner NOLOGIN; CREATE ROLE acl_api NOLOGIN; CREATE ROLE acl_login LOGIN NOINHERIT; CREATE ROLE acl_unexpected LOGIN NOINHERIT; GRANT acl_api TO acl_login WITH INHERIT TRUE, SET FALSE; ALTER SCHEMA public OWNER TO acl_owner; REVOKE ALL ON SCHEMA public FROM PUBLIC; GRANT USAGE ON SCHEMA public TO acl_api; SET ROLE acl_owner;"
    schema+='CREATE TABLE competitions(id int PRIMARY KEY,active_consent_revision_id int,slug text,title text,status text,timezone text,applications_open_at timestamptz,applications_close_at timestamptz,created_at timestamptz,updated_at timestamptz,private_note text);'
    schema+='CREATE TABLE competition_memberships(competition_id int,user_id int,role_code text,state text,verified_by_user_id int,verified_at timestamptz,revoked_at timestamptz,private_note text);'
    schema+='CREATE TABLE competition_applications(status text,competition_id int,user_id int,private_note text);'
    for i in range(1,9):schema+='CREATE TABLE competition_closed_'+str(i)+'(id int,private_note text); INSERT INTO competition_closed_'+str(i)+" VALUES(1,'synthetic');"
    schema+="CREATE TABLE roles(id int,code text); CREATE TABLE user_roles(role_id int,user_id int,organization_id int); GRANT SELECT ON roles,user_roles TO acl_api; INSERT INTO roles VALUES(1,'competition_participant'); INSERT INTO user_roles VALUES(1,1,NULL); INSERT INTO competitions(id,slug,title,status,timezone,private_note) VALUES(1,'distant-teacher','synthetic','draft','UTC','synthetic-private'); INSERT INTO competition_memberships(competition_id,user_id,role_code,state,private_note) VALUES(1,1,'participant','verified','synthetic-private'); INSERT INTO competition_applications VALUES('draft',1,1,'synthetic-private'); RESET ROLE;"
    ok(schema)
def tests():
    initial=snapshot();save('initial-acl.json',initial);data_before=data_snapshot();save('synthetic-data-before.json',data_before);release_tests(False)
    ordinary(1,'verify rejects absent ACL',lambda:policy(expect='PARTIAL_OR_MISSING_ACL'))
    ordinary(2,'rehearse exact grants and full rollback',lambda:policy('rehearse'))
    owner='SET ROLE acl_owner; ';reset=' RESET ROLE;'
    negative(3,'apply refuses partial ACL',owner+'GRANT SELECT(status) ON competitions TO acl_api;'+reset,owner+'REVOKE SELECT(status) ON competitions FROM acl_api;'+reset,'apply','PARTIAL_OR_MISSING_ACL')
    body=POLICY.read_bytes();marker=b'-- All postconditions are required before COMMIT.';assert body.count(marker)==1
    injected=body.replace(marker,b'SELECT 1/0;\n'+marker);(D/'test04-after-grant-fault.sql').write_bytes(injected)
    def after_grant_failure():
        r=policy('apply',expect='division by zero',source=injected)
        assert 'ACL_GRANTS_EXECUTED=3' in r['stdout'],'FAULT_DID_NOT_FOLLOW_GRANTS';return r
    ordinary(4,'post-GRANT error rolls back transaction',after_grant_failure)
    assert snapshot()==initial
    ordinary(5,'apply exact 20 column grants',lambda:policy('apply'),False)
    complete=snapshot();grants=[x for r in complete['relations'] for a in r['columns'] for x in a['acl'] if x['grantee']=='acl_api'];assert len(grants)==20 and all(x['privilege']=='SELECT' and not x['grantable'] and x['grantor']=='acl_owner' for x in grants)
    release_tests(True)
    ordinary(6,'verify complete ACL',lambda:policy())
    ordinary(7,'idempotent repeat apply',lambda:policy('apply'))
    ordinary(8,'rehearse complete ACL unchanged',lambda:policy('rehearse'))
    def login_read():
        output=ok("SELECT session_user,current_user; SELECT id,slug,status FROM competitions; SELECT competition_id,user_id,state FROM competition_memberships; SELECT status,competition_id,user_id FROM competition_applications;",user='acl_login')
        assert 'acl_login|acl_login' in output and '1|distant-teacher|draft' in output;return {'real_unix_socket_login':'acl_login','session_and_current_user_confirmed':True,'synthetic_rows_read':True}
    ordinary(9,'real limited login reads synthetic rows',login_read)
    for n,name,statement in [(10,'private columns denied','SELECT private_note FROM competitions;'),(11,'unrelated competition tables denied','SELECT * FROM competition_closed_1;'),(12,'INSERT denied',"INSERT INTO competition_applications VALUES('bad',1,1,'bad');"),(13,'UPDATE denied',"UPDATE competition_applications SET status='bad';"),(14,'DELETE denied','DELETE FROM competition_applications;')]:
        def denied(statement=statement):
            p=sql(statement,user='acl_login');assert p.returncode!=0 and b'permission denied' in p.stderr;return {'exit_code':p.returncode,'stderr':p.stderr.decode()}
        ordinary(n,name,denied)
    negative(15,'extra column rejected',owner+'GRANT SELECT(private_note) ON competitions TO acl_api;'+reset,owner+'REVOKE SELECT(private_note) ON competitions FROM acl_api;'+reset,error='UNAPPROVED_COLUMN_SELECT')
    negative(16,'whole table SELECT rejected and columns regranted',owner+'GRANT SELECT ON public.competition_applications TO acl_api;'+reset,owner+'REVOKE SELECT ON public.competition_applications FROM acl_api; GRANT SELECT(status,competition_id,user_id) ON public.competition_applications TO acl_api;'+reset,error='EXCESS_TABLE_PRIVILEGE')
    negative(17,'write privileges rejected',owner+'GRANT UPDATE ON competitions TO acl_api;'+reset,owner+'REVOKE UPDATE ON competitions FROM acl_api;'+reset,error='EXCESS_TABLE_PRIVILEGE')
    negative(18,'grant option rejected',owner+'GRANT SELECT(status) ON competitions TO acl_api WITH GRANT OPTION;'+reset,owner+'REVOKE GRANT OPTION FOR SELECT(status) ON competitions FROM acl_api RESTRICT;'+reset,error='EXCESS_COLUMN_PRIVILEGE')
    negative(19,'unexpected consumer rejected','GRANT acl_api TO acl_unexpected WITH INHERIT TRUE;','REVOKE acl_api FROM acl_unexpected;',error='UNEXPECTED_API_ROLE_CONSUMER')
    negative(20,'BYPASSRLS rejected','ALTER ROLE acl_api BYPASSRLS;','ALTER ROLE acl_api NOBYPASSRLS;',error='PRIVILEGED_APPLICATION_ROLE')
    negative(21,'unexpected RLS rejected',owner+'ALTER TABLE competitions ENABLE ROW LEVEL SECURITY;'+reset,owner+'ALTER TABLE competitions DISABLE ROW LEVEL SECURITY;'+reset,error='TABLE_CONTRACT_CHANGED')
    ordinary(22,'wrong target DB rejected',lambda:policy(expect='WRONG_DATABASE_OR_NONLOCAL_SOCKET',dbvar='wrong_database'))
    ordinary(23,'invalid mode rejected',lambda:policy('invalid',expect='INVALID_ENTRY_MODE'))
    assert snapshot()==complete
    groups=re.findall(r'GRANT SELECT\s*\((.*?)\)\s*ON TABLE public\.(\w+)\s*TO :"entry_api_role";',body.decode(),re.S)
    assert len(groups)==3 and sum(len(cols.split(',')) for cols,t in groups)==20
    revoke=owner+' '.join('REVOKE SELECT('+cols+') ON public.'+table+' FROM acl_api RESTRICT;' for cols,table in groups)+reset
    (D/'exact-20-revoke.sql').write_text(revoke);ok(revoke);assert snapshot()==initial
    save('exact-revoke-original-acl-restored.json',snapshot());policy('apply');assert snapshot()==complete
    assert data_snapshot()==data_before;save('synthetic-data-after.json',data_snapshot())
    save('additional-rollback-test.json',{'result':'PASS','exact_column_permissions_revoked':20,'returned_to_original_semantic_ACL':True,'subsequent_apply_safe_and_exact':True})

def release_tests(complete,phase=None):
    system_id=ok('SELECT system_identifier FROM pg_control_system();').strip()
    base=['--database',DB,'--connection-role','postgres','--runtime-login','acl_login',
          '--api-role','acl_api','--owner','acl_owner','--schema','public',
          '--expected-system-identifier',system_id,'--container-id',CID,'--docker-host',HOST]
    cases=[(phase or ('complete_acl' if complete else 'missing_acl'),base,0 if complete else 1)]
    if complete:
        for key,value in [('expected-system-identifier','1111111111111111111'),('owner','acl_unexpected'),
                          ('api-role','acl_unexpected'),('runtime-login','acl_unexpected'),
                          ('connection-role','acl_unexpected'),('database','acl_wrong_database')]:
            args=list(base);args[args.index('--'+key)+1]=value;cases.append(('wrong_'+key,args,1))
        args=list(base);args[args.index('--schema')+1]='private';cases.append(('wrong_schema',args,2))
        cases.append(('missing_target_arguments',[],2))
        args=list(base);args[args.index('--connection-role')+1]='acl_login';cases.append(('limited_runtime_login_verifies',args,0))
    for name,args,expected in cases:
        before=snapshot();data=data_snapshot();capture=io.StringIO()
        with contextlib.redirect_stdout(capture),contextlib.redirect_stderr(capture):
            try:code=release_guard.main(args)
            except SystemExit as exc:code=exc.code
        after=snapshot();assert before==after and data==data_snapshot(),'RELEASE_GUARD_MUTATED_TARGET'
        assert code==expected,(name,code,capture.getvalue())
        RELEASE_RESULTS.append({'name':name,'result':'PASS','exit_code':code,'expected_exit_code':expected,'semantic_acl_before':before,'semantic_acl_after':after,'output':capture.getvalue()})
        save('release-guard-tests.json',RELEASE_RESULTS)
    if complete:
        # Exercise the actual identity SQL against a genuine PostgreSQL session
        # whose identity differs from the declared expectation. No DB mock.
        before=snapshot();data=data_snapshot()
        args,body=release_guard.build_request(release_guard.parser().parse_args(base))
        args[args.index('verify_connection_role=postgres')]='verify_connection_role=acl_unexpected'
        response=release_guard.execute(args,body)
        assert response.returncode!=0 and b'TARGET_IDENTITY_MISMATCH' in response.stderr
        after=snapshot();assert before==after and data==data_snapshot()
        RELEASE_RESULTS.append({'name':'real_session_expected_role_mismatch','result':'PASS','exit_code':response.returncode,'semantic_acl_before':before,'semantic_acl_after':after})
        save('release-guard-tests.json',RELEASE_RESULTS)


def cleanup():
    global CID
    c=own();CID=c['Id'];save('temporary-container-final.json',c)
    oom=c['State']['OOMKilled']
    p=docker('rm','-f',CID)
    if p.returncode:raise RuntimeError('OWNED_CLEANUP_FAILED')
    probe=docker('inspect',CID)
    if probe.returncode==0 or b'no such object' not in probe.stderr.lower():raise RuntimeError('CLEANUP_NOT_CONFIRMED')
    save('cleanup.json',{'result':'PASS','container_id':CID,'label_checked':True,'absent_after_removal':True,'oom_detected':oom})
    if oom:raise RuntimeError('ISOLATED_POSTGRES_OOM')

def main():
    global D,CID,NAME,TOKEN,IMAGE,IMAGE_ID,HOST,DB
    if not __debug__:raise RuntimeError('Assertions must be enabled')
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--image',default='postgres:16-alpine')
    p.add_argument('--docker-host',default=release_guard.LOCAL_DOCKER_HOST)
    p.add_argument('--evidence',required=True,type=pathlib.Path)
    p.add_argument('--cleanup-only',action='store_true');a=p.parse_args()
    D=a.evidence.resolve();HOST=a.docker_host
    if HOST!=release_guard.LOCAL_DOCKER_HOST:raise RuntimeError('LOCAL_DOCKER_ONLY')
    if a.cleanup_only:
        state=D/'owned-container.json'
        if not state.exists():return 0
        if (D/'cleanup.json').exists():return 0
        meta=json.loads(state.read_text());CID=meta['id'];NAME=meta['name'];TOKEN=meta['token'];IMAGE_ID=meta['image_id']
        cleanup();return 0
    if D.exists() and any(D.iterdir()):raise RuntimeError('Fresh evidence directory required')
    D.mkdir(parents=True,exist_ok=True)
    IMAGE=a.image;meta=docker('image','inspect',IMAGE)
    if meta.returncode:raise RuntimeError('Existing PostgreSQL 16 image required; no pull performed')
    image=json.loads(meta.stdout)[0];IMAGE_ID=image['Id']
    if 'PG_MAJOR=16' not in image['Config'].get('Env',[]):raise RuntimeError('PostgreSQL 16 required')
    TOKEN=uuid.uuid4().hex;NAME='obr-entry-acl-'+TOKEN;DB='aclq_'+TOKEN[:12]
    save('owned-container.json',{'id':None,'name':NAME,'token':TOKEN,'image_id':IMAGE_ID})
    error=None;removed=False
    def interrupted(*_):raise InterruptedError('Qualification interrupted')
    signal.signal(signal.SIGTERM,interrupted)
    try:
        p=docker('create','--pull=never','--name',NAME,'--label',LABEL+'='+TOKEN,'--network','none',
                 '--tmpfs','/var/lib/postgresql/data:rw,nosuid,nodev,size=512m',
                 '--tmpfs','/var/run/postgresql:rw,nosuid,nodev,size=16m','--tmpfs','/tmp:rw,nosuid,nodev,size=16m',
                 '--env','POSTGRES_HOST_AUTH_METHOD=trust',IMAGE_ID,'postgres','-c','listen_addresses=',
                 '-c','app.acl_test_marker='+TOKEN)
        if p.returncode:raise RuntimeError('Temporary PostgreSQL create failed')
        CID=p.stdout.decode().strip();own()
        save('owned-container.json',{'id':CID,'name':NAME,'token':TOKEN,'image_id':IMAGE_ID})
        if docker('start',CID).returncode:raise RuntimeError('Temporary PostgreSQL start failed')
        # initdb starts a temporary server before exec of the final one.
        # Do not qualify ACL against that temporary server.
        for _ in range(120):
            ready = docker('exec', CID, 'sh', '-ec', 'test "$(cat /proc/1/comm)" = postgres && exec pg_isready -q -t 1 -h /var/run/postgresql -p 5432 -U postgres -d postgres')
            if ready.returncode == 0:
                break
            time.sleep(.5)
        else:
            raise RuntimeError('FINAL_POSTGRES_NOT_READY')
        expected=TOKEN+'||t|t'
        assert ok("SELECT current_setting('app.acl_test_marker'),current_setting('listen_addresses'),inet_server_addr() IS NULL,current_setting('server_version_num')::int BETWEEN 160000 AND 169999;",db='postgres').strip()==expected
        save('temporary-container-before.json',own());setup();tests()
    except BaseException as exc:
        error=type(exc).__name__;save('failure.json',{'error':error,'diagnostic':traceback.format_exc()})
    finally:
        # A failed create may still have allocated our uniquely labelled name.
        if CID:
            cleanup();removed=True
        else:
            probe=docker('inspect',NAME)
            if probe.returncode==0:CID=json.loads(probe.stdout)[0]['Id'];cleanup();removed=True
            elif b'no such object' in probe.stderr.lower():removed=True
    passed=not error and len(RESULTS)==23 and removed and (D/'additional-rollback-test.json').exists()
    save('commands.json',COMMANDS)
    report={'result':'PASS' if passed else 'FAIL','ACL_POLICY_TESTS':str(len(RESULTS))+'/23',
            'EXACT_REVOKE_ROLLBACK':'PASS' if passed else 'NOT_COMPLETED',
            'SYNTHETIC_DATA_PRESERVED':'PASS' if passed else 'NOT_COMPLETED',
            'release_guard_cases':len(RELEASE_RESULTS),'temporary_container_removed':removed,
            'policy_sha256':sha(POLICY),'qualified_runner_origin_sha256':'f538f8ae6845971727dda934dda53279d08fa8297deaef9dd30ea06f9c35ccc3'}
    save('report.json',report);print(json.dumps(report),flush=True);return 0 if passed else 1

if __name__=='__main__':
    try:sys.exit(main())
    except Exception:
        print('ENTRY_ACL_QUALIFICATION=FAIL (see protected evidence)',file=sys.stderr);sys.exit(1)
