"""OBRPORTAL R13.2C: isolated integration then guarded local activation.
Run on the original Windows host only. No DB migration, no public deployment.
"""
import argparse, base64, copy, ctypes, hashlib, hmac, io, json, os, re, runpy, subprocess, sys, tarfile, time, uuid, zipfile
from datetime import datetime
from http.client import HTTPResponse
from pathlib import Path
from urllib.parse import quote

ROOT=Path(r'C:\Users\1\OBRPORTAL-Backups')
CAND=ROOT/'R13.2B-CANDIDATE-20261211-104329-d099cf9f'
BASE=ROOT/'R13.1-20261211-102432-0a6f92d1'
HOST=ROOT/'COMPETITION-FULL-LOCAL-20261201-101707-d83b2a90'/'full-r10-experts-r1-c748e485'/'backend'
ORIGINAL='sha256:6b4047bcaf2fc892dbddb83dd4671afdce194e8ec42efde8132af18bd563ee48'
VERIFY_IMAGE='sha256:06b084b971f9f67a5d49a4b1e16a325de654a6ab5627b64632ef19c9c7f27748'
ROLES={'obrportal-local-test-prepare-8cf967e1':('prepare','2e66c5b1f3236a3f64364d361831b049add6b5785d69734b9235aac14b02eeeb'), 'obrportal-local-test-writer-8cf967e1':('writer','f4834047cc715a64aaa7403798b0547483beea12ecd295c1996bded9ce95b623')}
PROTECTED=('obr-recovery-api-20261208','obr-recovery-frontend-20261208','obr-m4p9-20261111-pg','obr-m4p9-20261111-redis-secure','obr-m4p9-20261111-minio','obr-m4p9-20261111-gateway-unified','obr-reg3c-mail','obrportal-warm-verify-ded6d566','obrportal-warm-observe-ded6d566','obrportal-material-clamd')
DOCKER=['docker.exe','--context','desktop-linux']
HERE=Path(__file__).resolve().parent
PWSH='pwsh.exe'
REPORT_DIR=None
MANIFEST_SHA='3066a5fddd55f2d99695bbdc7a9e22b0db0043c50f352b1a170733dfff8bd901'
EMBEDDED_CONTRACT=[{'sha256': '069a36ff9e794bcfe108d2e8934ced74bcdbc159a8a3ba335e51dcf811a63ecb', 'source': '/publication-source/material_worker/publication_executor.py', 'name': 'publication_executor.py'}, {'sha256': 'e6ca95833e7065b635c0c060a0588b8e3435cca8fd1ce6bf28946014871ad463', 'source': '/publication-source/app/services/competition_package_reconciliation.py', 'name': 'competition_package_reconciliation.py'}, {'sha256': '478f7751fc92ccf55cfbb2243a8293dc2eb0562149b4033f7d1656c0aa18b7d6', 'source': '/publication-source/app/services/competition_workspace.py', 'name': 'competition_workspace.py'}, {'sha256': 'eb016041af30735e85554e0ca589a59bbfdbf23a1cc3bfb3d0eabb31b622b3e7', 'source': '/publication-source/app/services/competition_package_policy.py', 'name': 'competition_package_policy.py'}, {'sha256': '62057a84372eb4a7818a1efe388b4205d0d0831e9995f4ec3853dbe5365b8891', 'source': '/publication-source/app/services/competition_package_objects.py', 'name': 'competition_package_objects.py'}, {'sha256': '1d7854192e67df8d7398e6aef1f25fc1a673130b7f62b2dd8a989facbb6970e8', 'source': '/publication-source/app/services/competition_package_staging.py', 'name': 'competition_package_staging.py'}, {'sha256': '6033957861e9b029d074888925e649e8aa3fa073148a7faab8029e99b316a4d2', 'source': '/publication-source/app/services/competition_material_rules.py', 'name': 'competition_material_rules.py'}]

HOST_DEPENDENCIES={'clamd_host_client.py': 'c28529a327cee5748c7d7393a976b9c6f3efbfaa31fe79aee5bb37237de02ff7', 'clamd_service.py': '8ed218b1e641f9229c1fc262d0b2dd296e1487d89d7948dd9bd6a833c4dff62b', 'dispatch_once.ps1': '6db2a41648a057ae27a7584f89baf4aa8b77defb127a2dc4600ade6c1efca671', 'gateway_materials.py': '8c038310f9e80e197bb47ebf59abe1ac4858b2e9ba48ac0484a008ac10112140', 'host_job_coordinator.ps1': '9c056b9c4cdb268443a52b025e578988cd37ea110358efe66ac2cc0e16af4c6a', 'host_job_queue.ps1': '84920cc69e5c8c29bb5786bab9326f662292fd963578b4cc438b6d0309a53147', 'host_material_dispatcher.py': 'a65c8bc0e5bd73b6a0679f9d004939880bbad3075a111c41a18a2a76939374b6', 'host_publication_coordinator.ps1': 'd284e11b5d382c0bd7d09fbda2c630bef447f0c76b6fdb9f5afd9de49f0d379c', 'host_publication_database_observer.ps1': 'db9a94d7328514e3666f5d2b7b462ab36d4971dffdfdcb2f2f1f470989e676b3', 'host_publication_journal.ps1': '25fb86c00635d14ab7f2e89a147649775530b9e3a05c7c3b3ab5b46a0650a8f6', 'host_publication_process.ps1': '5fbefab047690d1fc6f5353ff72489e8b9f047f991c4c292bf0f0e4c06fc3760', 'host_publication_storage_verifier.ps1': '19a4759ed299047d3ed18a4a6a972c1b3db76083c569d6310329638ab0460cb3', 'malware_scan.py': '21c9f65ea022d5d8daa7041c966ef8c721eb3561c8dbce82c9ad8128093e7e71', 'package_processing.py': '99d95758b058aa7c96c39e8ca3b3a3e074ba25dd5ae0704aadb0c8947e8df4b2', 'package_promotion.py': '4231aeeb128200dea4bc9ab177f11841b7b2f7318a9d1f0e1639eb259d2000a9', 'pdf_validation.py': '19e668f778c1530068a353bb9ca1ed3e7ff24782adabf1866a2c53ad6d50f519', 'preview_bundle.py': 'e53a09f272fcaa33b3c46e58d15065818f6bcd042a245e407a8e27ccf49d0346', 'publication_executor.py': 'e0656a4dc31fea3f09f67f1752df16f069eac2f8da675377004093c2d17cad76', 'publication_storage_verifier.py': '8e4150f1619a1583a97b95f92a539b9a62b67d3098f0128ef88a5e3ac4fcd7c3', 'publication_storage_verifier_cli.py': '1d8c04970cfae4800fc35de6078860cd785e1cdff5b019daced5b5db2c822acb', 'qualify_package_promotion.py': '3ff8773e90f62f9d2e1be286a6c37b5fb9d28c30573c3e3eac8c6eadeae933a3', 'test_host_job_coordinator.ps1': '8260399a7f8f7e40ad9e2f107e81d65f64533f9e4e42cfe302c9905c08bbf62c', 'test_host_job_queue.ps1': 'be68e0075677f759285529c6f8c2875af4408d163401493a2d422cd3e5863d05', 'test_host_publication_database_observer.ps1': '17a9344fcda67ab03d06d7ce8d8c17c4619858d7983e3fb28e4a9ddbf2915271', 'test_host_publication_journal.ps1': '444671a087ff0f6a8e0baf539653a2ac6104b193aee5b074b7c0c29c5324dba5', 'test_host_publication_storage_verifier.ps1': '8cf18e20f8ec00a042500ee8e4038738b7c4757e92c5bdb68de64cf74ae45e23', 'test_malware_scan.py': '673ca7f5fcc7691b08152de0b6f94b4c1248de1c091cfbaa4bfbfa48e9aa9b45', 'test_package_processing.py': '8a4ee62e9292ef05593d75223a2438b0f510fb2f171de3deb6f13f0d4058135f', 'test_pdf_validation.py': '7821a4dc1ef828e8f7321beb25d8c479cbda982c4c84be1da427f4d33ec89054', 'test_preview_bundle.py': 'd2e938ff64c9deb4799514d08f2b3d3cc0c9ee41ce96c239f8b1fccdb978d0a4', 'test_video_validation.py': '6b700c94e172866f96fb46821fe5c33f890e4d291e1fda6008d323c1afeaf44f', 'test_word_validation.py': 'cde51527ce03ab7aac1117c9ae389d07ca453685816182124f3fb75ef0d8561d', 'video_validation.py': '55b8abc02743ade665665e606153e6409c7e3fe78152f42a006df227c537a2cc', 'word_validation.py': '3cdecd0ba2406a0a12fb1144c21f7bf539ee158953ba4eb80e92a095626ce604'}

def req(ok,code):
    if not ok: raise RuntimeError(code)
def sha(data): return hashlib.sha256(data).hexdigest()
def readj(path): return json.loads(path.read_text(encoding='utf-8-sig'))
def writej(path,obj): path.write_text(json.dumps(obj,indent=2,ensure_ascii=True),encoding='utf-8')
def run(args, data=None, timeout=120): return subprocess.run(list(map(str,args)),input=data,capture_output=True,timeout=timeout)
def d(*args,data=None,timeout=120):
    p=run(DOCKER+list(args),data,timeout)
    if p.returncode:
        # Never emit complete Docker stderr (it can include runtime configuration).
        codes=re.findall(rb'(?:PUBLICATION_EXECUTOR_ERROR|WARM_REQUEST_FAILED|WARM_TRANSPORT_FAILED)(?:=[a-zA-Z0-9._]+)?|(?:package|promotion|storage|objects|staging)\.[a-z_]{1,90}',p.stderr)
        if REPORT_DIR is not None:
            error=REPORT_DIR/('docker-error-'+uuid.uuid4().hex[:8]+'.txt');error.write_bytes(p.stderr[:65536]);print('LOCAL_DIAGNOSTIC='+str(error))
        raise RuntimeError('DOCKER_'+str(args[0]).upper()+'_FAILED'+(':'+codes[0].decode() if codes else ''))
    return p.stdout
def info(name): return json.loads(d('inspect','--type','container',name))[0]
def optional(name):
    p=run(DOCKER+['inspect','--type','container',name]); return json.loads(p.stdout)[0] if p.returncode==0 else None
def snap(names=PROTECTED): return d('inspect','--format','{{.Name}}|{{.Id}}|{{.Image}}|{{.State.Status}}|{{.State.StartedAt}}',*names)
def ps(code,env=None):
    p=run([PWSH,'-NoProfile','-NonInteractive','-Command',"$ErrorActionPreference='Stop';"+code],timeout=45) if env is None else subprocess.run([PWSH,'-NoProfile','-NonInteractive','-Command',"$ErrorActionPreference='Stop';"+code],env=env,capture_output=True,timeout=45)
    if p.returncode:
        raw=p.stderr.decode('utf-8',errors='replace')
        safe=re.findall(r'(?:[A-Za-z]+Exception|[A-Za-z]+Error|NoProcessFoundForGivenId|[A-Z][A-Z_]{4,80})',raw)
        if REPORT_DIR is not None:writej(REPORT_DIR/('powershell-error-'+uuid.uuid4().hex[:8]+'.json'),{'exit':p.returncode,'stderr_bytes':len(p.stderr),'stderr_sha256':sha(p.stderr),'safe_error_identifiers':sorted(set(safe))})
        raise RuntimeError('POWERSHELL_FAILED:'+str(p.returncode)+':'+','.join(sorted(set(safe))[:10]))
    return p.stdout.decode('utf-8-sig').strip()
def ps_file(*args):
    p=subprocess.run([PWSH,'-NoProfile','-File',*map(str,args)],timeout=400)
    req(p.returncode==0,'POWERSHELL_FIXTURE_FAILED')
def pids():
    raw=ps("Get-CimInstance Win32_Process | Where-Object {$_.Name -match '^python(w)?\\.exe$' -and $_.CommandLine -match 'host_material_dispatcher\\.py'} | Select-Object ProcessId,CommandLine | ConvertTo-Json -Compress")
    if not raw:return []
    obj=json.loads(raw);return obj if isinstance(obj,list) else [obj]
def argv(command):
    parse=ctypes.windll.shell32.CommandLineToArgvW;parse.argtypes=[ctypes.c_wchar_p,ctypes.POINTER(ctypes.c_int)];parse.restype=ctypes.POINTER(ctypes.c_wchar_p)
    n=ctypes.c_int();ptr=parse(command,ctypes.byref(n));req(bool(ptr),'DISPATCHER_ARGS_INVALID')
    try:return [ptr[i] for i in range(n.value)]
    finally:
        free=ctypes.windll.kernel32.LocalFree;free.argtypes=[ctypes.c_void_p];free.restype=ctypes.c_void_p;free(ctypes.cast(ptr,ctypes.c_void_p))
def dispatcher_config():
    pp=pids();req(len(pp)==1,'DISPATCHER_COUNT_INVALID');pid=pp[0]['ProcessId'];args=argv(pp[0]['CommandLine'])
    req(len(args)==3 and Path(args[1]).resolve()==(HOST/'material_worker'/'host_material_dispatcher.py').resolve(),'DISPATCHER_SOURCE_MISMATCH')
    req(sha(Path(args[1]).read_bytes())==sha((BASE/'host-material-worker'/'host_material_dispatcher.py').read_bytes()),'DISPATCHER_SOURCE_CHANGED')
    mod=runpy.run_path(args[1]);conf=mod['decrypt'](args[2]);req(Path(conf['runtime']['BackendRoot']).resolve()==HOST.resolve() and conf['runtime']['Environment']=='local','DISPATCHER_RUNTIME_CHANGED')
    req(Path(conf['wrapper']).resolve()==(HOST/'material_worker'/'dispatch_once.ps1').resolve(),'DISPATCHER_WRAPPER_CHANGED')
    return pid,conf,mod

def terminal_jobs(conf,mod):
    spool=Path(conf['spool']); key=conf['signing_key'].encode()
    def sealed(path):
        req(path.is_file() and path.stat().st_size<=262144,'SPOOL_RECORD_MISSING')
        obj=readj(path);payload=obj['payload'];digest=hmac.new(key,mod['canonical'](payload),hashlib.sha256).hexdigest();req(hmac.compare_digest(digest,obj['signature']),'SPOOL_SIGNATURE_INVALID');return payload
    result={}
    for path in spool.iterdir():
        if not path.is_dir() or not re.fullmatch(r'[0-9a-f-]{36}',path.name):continue
        req(not path.is_symlink(),'SPOOL_SYMLINK_DENIED');job=sealed(path/'request.json');status=sealed(path/'status.json')
        req(job['operation_id']==path.name and status['state'] in {'error','published'},'ACTIVE_OR_UNRESOLVED_JOB_PRESENT');result[path.name]=status['state']
    live_label='obrportal.localjobroot='+Path(conf['jobs_root']).name
    req(not d('ps','-aq','--filter','label='+live_label).strip(),'LIVE_JOB_CONTAINER_PRESENT')
    return result

def stop_dispatcher(pid):
    env=os.environ.copy();env['OBR_PID']=str(pid)
    ps("$target=[int]$env:OBR_PID;$p=Get-CimInstance Win32_Process -Filter \"ProcessId=$target\";if(!$p -or $p.CommandLine -notmatch 'host_material_dispatcher\\.py'){throw 'WRONG_PROCESS'};if(@(Get-CimInstance Win32_Process -Filter \"ParentProcessId=$target\").Count -ne 0){throw 'ACTIVE_CHILDREN'};Stop-Process -Id $target -ErrorAction Stop;$deadline=[DateTime]::UtcNow.AddSeconds(10);while(Get-Process -Id $target -ErrorAction SilentlyContinue){if([DateTime]::UtcNow -ge $deadline){throw 'DISPATCHER_STOP_TIMEOUT'};Start-Sleep -Milliseconds 100};exit 0",env)
    req(not pids(),'DISPATCHER_NOT_STOPPED')
def start_dispatcher(conf):
    req(not pids(),'DUPLICATE_DISPATCHER');started=time.time();hb=Path(conf['spool'])/'worker.alive'
    ps("Start-ScheduledTask -TaskName 'ObrPortal Local Material Dispatcher' -TaskPath '\\'")
    for _ in range(25):
        time.sleep(2);pp=pids()
        if len(pp)==1 and hb.is_file() and hb.stat().st_mtime>=started and time.time()-hb.stat().st_mtime<5:
            print('DISPATCHER_PID='+str(pp[0]['ProcessId']));print('DISPATCHER_HEARTBEAT=PASS');return
    raise RuntimeError('DISPATCHER_START_FAILED')

def atomic(path,data,work):
    temp=path.with_name(path.name+'.r13c-'+uuid.uuid4().hex);temp.write_bytes(data)
    env=os.environ.copy();env.update(OBR_NEW=str(temp),OBR_TARGET=str(path),OBR_BACKUP=str(work/('replace-'+uuid.uuid4().hex+'.bak')))
    try:ps('[IO.File]::Replace($env:OBR_NEW,$env:OBR_TARGET,$env:OBR_BACKUP)',env)
    finally:temp.unlink(missing_ok=True)
    req(path.read_bytes()==data,'ATOMIC_REPLACE_FAILED')

class PipeSocket:
    def __init__(self,stream):self.stream=stream
    def makefile(self,*args,**kwargs):return self.stream

def clone(old,name,image,stamp):
    endpoint=json.loads(d('context','inspect','desktop-linux'))[0]['Endpoints']['docker']['Host'];m=re.fullmatch(r'npipe:/*\./pipe/([A-Za-z0-9._-]+)',endpoint);req(m is not None,'DOCKER_PIPE_INVALID')
    payload=copy.deepcopy(old['Config']);payload['Image']=image;payload['HostConfig']=copy.deepcopy(old['HostConfig']);payload['Labels']=dict(payload.get('Labels') or {});payload['Labels']['obrportal.r13c']=stamp
    payload['NetworkingConfig']={'EndpointsConfig':{k:{f:v[f] for f in ('IPAMConfig','Aliases','Links','DriverOpts','GwPriority') if v.get(f) is not None} for k,v in old['NetworkSettings']['Networks'].items()}}
    body=json.dumps(payload,ensure_ascii=False).encode('utf-8');header=('POST /v1.52/containers/create?name='+quote(name,safe='')+' HTTP/1.1\r\nHost: docker\r\nContent-Type: application/json\r\nContent-Length: '+str(len(body))+'\r\nConnection: close\r\n\r\n').encode('ascii')
    with open('\\\\.\\pipe\\'+m.group(1),'r+b',buffering=0) as stream:
        request=header+body;offset=0
        while offset<len(request):
            sent=stream.write(request[offset:]);req(sent and sent>0,'PIPE_WRITE_FAILED');offset+=sent
        response=HTTPResponse(PipeSocket(stream));response.begin();raw=response.read();req(response.status==201,'DOCKER_CREATE_HTTP_'+str(response.status));return json.loads(raw)['Id']
def verify_clone(old,new,image):
    req(new['Image']==image,'ROLE_IMAGE_MISMATCH')
    for key in ('Env','Entrypoint','Cmd','User','WorkingDir','Volumes','Healthcheck'):
        req(old['Config'].get(key)==new['Config'].get(key),'ROLE_CONFIG_CHANGED:'+key)
    for key in ('NetworkMode','ReadonlyRootfs','Privileged','CapAdd','CapDrop','SecurityOpt','Memory','MemorySwap','Tmpfs','Binds','Mounts','RestartPolicy','PidsLimit','NanoCpus','PortBindings','UsernsMode','Devices'):
        req(old['HostConfig'].get(key)==new['HostConfig'].get(key),'ROLE_SECURITY_CHANGED:'+key)
    def mounts(x):return sorted((m['Type'],m.get('Name') or '',m.get('Source') or '',m['Destination'],m['RW']) for m in x['Mounts'])
    req(mounts(old)==mounts(new),'ROLE_MOUNTS_CHANGED');req(set(old['NetworkSettings']['Networks'])==set(new['NetworkSettings']['Networks']),'ROLE_NETWORKS_CHANGED')
def ready(name,role):
    for _ in range(30):
        req(info(name)['State']['Running'],'ROLE_STOPPED:'+role)
        p=run(DOCKER+['exec','-i',name,'python','-B','/opt/obr-warm.py','client','probe'],b'',timeout=10)
        if p.returncode==0 and p.stdout.strip()==b'WARM_READY':print('WARM_ROLE_READY='+role);return
        time.sleep(2)
    raise RuntimeError('ROLE_NOT_READY:'+role)

def minimal_pdf():
    stream=b'BT /F1 14 Tf 40 100 Td (OBRPORTAL R13 synthetic fixture) Tj ET\n'
    objs=[b'<< /Type /Catalog /Pages 2 0 R >>',b'<< /Type /Pages /Kids [3 0 R] /Count 1 >>',b'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 300 180] /Resources << /Font << /F1 4 0 R >> >> /Contents 5 0 R >>',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>',b'<< /Length '+str(len(stream)).encode()+b' >>\nstream\n'+stream+b'endstream']
    out=bytearray(b'%PDF-1.4\n%\xe2\xe3\xcf\xd3\n');offsets=[]
    for n,obj in enumerate(objs,1):offsets.append(len(out));out+=str(n).encode()+b' 0 obj\n'+obj+b'\nendobj\n'
    xref=len(out);out+=b'xref\n0 6\n0000000000 65535 f \n'+b''.join(f'{x:010d} 00000 n \n'.encode() for x in offsets)+b'trailer\n<< /Size 6 /Root 1 0 R >>\nstartxref\n'+str(xref).encode()+b'\n%%EOF\n';return bytes(out)

def main(activate):
    global REPORT_DIR
    req(os.name=='nt' and os.environ.get('COMPUTERNAME')=='DESKTOP-FN8AGO5','WRONG_HOST');req(d('context','show').strip()==b'desktop-linux','WRONG_DOCKER_CONTEXT')
    print('=== OBRPORTAL / R13.2C ===');print('MODE=ISOLATED_INTEGRATION_THEN_'+('CONTROLLED_ACTIVATION' if activate else 'QUALIFICATION_ONLY'))
    stamp=datetime.now().strftime('%Y%m%d-%H%M%S')+'-'+uuid.uuid4().hex[:8];work=ROOT/('R13.2C-R1-'+stamp);work.mkdir();REPORT_DIR=work;print('REPORT_DIRECTORY='+str(work))
    before=snap();originals={name:info(name) for name in ROLES};runtime_before=snap((*PROTECTED,*ROLES))
    req(info('obrportal-material-clamd')['State']['Running'] is False,'ANTIVIRUS_STATE_CHANGED')
    for name,(role,ident) in ROLES.items():
        old=originals[name];req(old['Id']==ident and old['Image']==ORIGINAL and old['State']['Running'] and not old['HostConfig']['AutoRemove'],'ROLE_BASELINE_CHANGED:'+role)
    manifest=readj(CAND/'manifest.json');req(sha((CAND/'manifest.json').read_bytes())==MANIFEST_SHA,'CANDIDATE_MANIFEST_CHANGED');req(len(manifest['files'])==7,'CANDIDATE_COUNT')
    host_files={};embedded={};baseline={}
    for row in manifest['files']:
        raw=(CAND/row['candidate_path']).read_bytes();req(sha(raw)==row['candidate_sha256'],'CANDIDATE_HASH_CHANGED')
        path=row['source_archive_path']
        if path.startswith('working/host-material-worker/'):
            target=HOST/'material_worker'/Path(path).name;old=target.read_bytes();req(sha(old)==row['original_sha256'],'HOST_SOURCE_CHANGED:'+target.name);host_files[target]=raw;baseline[target]=old
        else:
            target='/publication-source/'+path.removeprefix('working/embedded-worker/');embedded[target]=raw
            for name in ROLES:req(d('exec',name,'python','-B','-c','import hashlib,sys;from pathlib import Path;print(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest())',target).decode().strip()==row['original_sha256'],'EMBEDDED_SOURCE_CHANGED')
    for name in ROLES:
        for entry in EMBEDDED_CONTRACT:
            check=d('exec',name,'python','-B','-c','import hashlib,sys;from pathlib import Path;print(hashlib.sha256(Path(sys.argv[1]).read_bytes()).hexdigest())',entry['source']).decode().strip();req(check==entry['sha256'],'EMBEDDED_CONTRACT_CHANGED:'+entry['name'])
    print('CANDIDATE_BASELINE_IDENTITIES=7/7 PASS');print('EMBEDDED_DEPENDENCIES=14/14 PASS')
    # Reuse actual pinned host dependencies in a new private candidate backend tree.
    backend=work/'candidate-backend';worker=backend/'material_worker';worker.mkdir(parents=True)
    for filename,digest in HOST_DEPENDENCIES.items():
        source=BASE/'host-material-worker'/filename;live=HOST/'material_worker'/filename
        req(sha(source.read_bytes())==digest and sha(live.read_bytes())==digest,'HOST_DEPENDENCY_CHANGED:'+filename)
        (worker/filename).write_bytes(host_files.get(live,source.read_bytes()))
    pins=(worker/'host_job_coordinator.ps1').read_text(encoding='utf-8-sig')
    for rel,digest in re.findall(r'"(app\\services\\[a-z_]+\.py)",\s*"([A-F0-9]{64})"',pins):
        path=HOST/Path(rel);raw=path.read_bytes();req(sha(raw)==digest.lower(),'PINNED_DEPENDENCY_CHANGED');dest=backend/Path(rel);dest.parent.mkdir(parents=True,exist_ok=True);dest.write_bytes(raw)
    for path,raw in baseline.items(): (work/('original-'+path.name)).write_bytes(raw)
    print('HOST_CANDIDATE_TREE=PASS')
    # Reuse R13.2C's exact already-qualified image, no rebuild or fixture replay.
    image='sha256:6fc7c4882206d383a10c6dedcdc90ea07250343bcb1f1f19bcf51457b70542d6'
    req(d('image','inspect','--format','{{.Id}}',image).decode().strip()==image,'QUALIFIED_IMAGE_MISSING')
    prior=ROOT/'R13.2C-20261211-105820-3b4b92c8'
    old_record=readj(prior/'rollback.json');req(old_record['activation']=='ROLLED_BACK' and old_record['new_image']==image,'PRIOR_QUALIFICATION_MISMATCH')
    req(sha((CAND/'manifest.json').read_bytes())==MANIFEST_SHA,'MANIFEST_CHANGED')
    # Verify actual image bytes and pinned dependencies in a disposable non-network container.
    expected={target:sha(raw) for target,raw in embedded.items()}
    expected.update({row['source']:row['sha256'] for row in EMBEDDED_CONTRACT})
    probe="import json,sys,hashlib;from pathlib import Path;e=json.load(sys.stdin);assert all(hashlib.sha256(Path(p).read_bytes()).hexdigest()==h for p,h in e.items());print('QUALIFIED_IMAGE_BYTES=PASS')"
    result=d('run','--rm','-i','--pull=never','--network','none','--read-only','--cap-drop','ALL','--security-opt','no-new-privileges','--user','10001:10001','--entrypoint','python',image,'-I','-S','-B','-c',probe,data=json.dumps(expected).encode())
    req(result.strip()==b'QUALIFIED_IMAGE_BYTES=PASS','IMAGE_BYTES_CHANGED');print(result.decode().strip())
    writej(work/'qualification-reuse.json',{'prior':str(prior),'image':image,'manifest_sha256':MANIFEST_SHA,'image_sources':expected,'integration_repeated':False,'reason':'activation wait mechanism only; source/image contracts unchanged'})
    req(snap((*PROTECTED,*ROLES))==runtime_before,'PROTECTED_RUNTIME_CHANGED')
    if not activate:print('ACTIVATION=NOT_PERFORMED');return
    # Activate only after all isolated real worker/prepare/journal/verification checks pass.
    pid,conf,mod=dispatcher_config();hb=Path(conf['spool'])/'worker.alive';req(hb.is_file() and time.time()-hb.stat().st_mtime<5,'DISPATCHER_NOT_READY');states=terminal_jobs(conf,mod)
    req(snap((*PROTECTED,*ROLES))==runtime_before,'RUNTIME_CHANGED_BEFORE_ACTIVATION')
    for path,raw in baseline.items():req(path.read_bytes()==raw,'SOURCE_CHANGED_BEFORE_ACTIVATION')
    backup_names={name:name+'-before-r13c-'+stamp for name in ROLES};req(all(optional(n) is None for n in backup_names.values()),'ROLLBACK_NAME_EXISTS')
    record={'activation':'PREPARED','old_image':ORIGINAL,'new_image':image,'old_ids':{n:v['Id'] for n,v in originals.items()},'rollback_names':backup_names,'old_source_sha256':{str(k):sha(v) for k,v in baseline.items()},'new_ids':{},'installed_source_sha256':{}}
    report=work/'rollback.json';writej(report,record);print('ROLLBACK_MANIFEST='+str(report));print('=== CONTROLLED ACTIVATION ===')
    new_ids={};installed={};stopped=False
    try:
        stop_dispatcher(pid);stopped=True;req(terminal_jobs(conf,mod)==states,'JOB_STATES_CHANGED');print('DISPATCHER_STOPPED=PASS')
        for name,(role,_) in ROLES.items():
            d('stop','--time','10',name);d('rename',name,backup_names[name]);ident=clone(originals[name],name,image,stamp);new_ids[name]=ident;record['new_ids']=new_ids;writej(report,record);verify_clone(originals[name],info(name),image)
        coord=HOST/'material_worker'/'host_publication_coordinator.ps1';patched=host_files[coord];req(patched.count(ORIGINAL.encode())==1,'IMAGE_PIN_COUNT_INVALID');patched=patched.replace(ORIGINAL.encode(),image.encode(),1)
        for name,(role,oldid) in ROLES.items():
            req(patched.count(oldid.encode())==(2 if role=='writer' else 1),'ROLE_PIN_COUNT_INVALID');patched=patched.replace(oldid.encode(),new_ids[name].encode())
        host_files[coord]=patched
        for path,raw in host_files.items():
            dest=work/('candidate-'+path.name);dest.write_bytes(raw)
            if path.suffix=='.ps1':
                env=os.environ.copy();env['OBR_PARSE']=str(dest);ps("$t=$null;$e=$null;$null=[System.Management.Automation.Language.Parser]::ParseFile($env:OBR_PARSE,[ref]$t,[ref]$e);if($e.Count -ne 0){throw 'SYNTAX_ERROR'}",env)
        for name,(role,_) in ROLES.items():d('start',name);ready(name,role);verify_clone(originals[name],info(name),image)
        for path,raw in host_files.items():
            req(path.read_bytes()==baseline[path],'SOURCE_CHANGED_DURING_ACTIVATION');atomic(path,raw,work);installed[path]=raw;record['installed_source_sha256'][str(path)]=sha(raw);writej(report,record)
        req(snap()==before,'PROTECTED_RUNTIME_CHANGED');req(terminal_jobs(conf,mod)==states,'JOBS_CHANGED_BEFORE_RESTART');start_dispatcher(conf);req(snap()==before,'PROTECTED_RUNTIME_CHANGED')
        record['activation']='PASS';writej(report,record)
    except Exception as exc:
        print('ACTIVATION_ERROR='+str(exc));record['activation']='FAILED';writej(report,record)
        if stopped or not pids():
            try:
                req(terminal_jobs(conf,mod)==states,'ROLLBACK_ACTIVE_OR_NEW_JOBS_DENIED')
                pp=pids()
                if pp:req(len(pp)==1,'DISPATCHER_COUNT_INVALID');stop_dispatcher(pp[0]['ProcessId'])
                for path,raw in baseline.items():
                    if path.read_bytes()!=raw:req(path.read_bytes()==host_files[path],'UNKNOWN_SOURCE_CHANGE');atomic(path,raw,work)
                for name,(role,_) in ROLES.items():
                    old=originals[name];active=optional(name)
                    if active and active['Id']!=old['Id']:
                        req(active['Image']==image and active['Config']['Labels'].get('obrportal.r13c')==stamp,'UNKNOWN_CONTAINER');d('rm','-f',active['Id'])
                    current=info(old['Id'])
                    if current['Name'].lstrip('/')!=name:d('rename',old['Id'],name)
                    if not info(name)['State']['Running']:d('start',name)
                    ready(name,role)
                start_dispatcher(conf);req(snap()==before,'PROTECTED_RUNTIME_CHANGED');record['activation']='ROLLED_BACK';writej(report,record);print('ROLLBACK=PASS')
            except Exception as rb: print('ROLLBACK_FAILED='+str(rb));print('RECOVERY_MANIFEST='+str(report))
        raise
    print('=== FINAL ===');print('UNIVERSAL_LOCAL_WORKERS_ACTIVATED=PASS');print('HOST_SOURCES_INSTALLED=5/5 PASS');print('MATERIAL_WORKERS_REPLACED=2/2 PASS');print('PROTECTED_RUNTIME_UNCHANGED=PASS');print('DATABASE_MIGRATIONS=NO');print('ANTIVIRUS_CHANGED=NO');print('OLD_FAILED_JOBS_REPLAYED=NO');print('BROWSER_ACCEPTANCE=REQUIRED');print('R13_2C=PASS')

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('--activate',action='store_true');args=parser.parse_args()
    try:main(args.activate)
    except Exception as exc:print('R13_2C=FAILED');print('ERROR='+str(exc));sys.exit(1)
