"""P6.3 production-build/unit/browser gate. No backend or database is started."""
from pathlib import Path
import argparse, hashlib, importlib.util, json, os, re, signal, subprocess, sys
ROOT=Path(__file__).resolve().parents[1]
BROWSERS={'creation':81,'submission':65,'results':19,'download':17,'navigation':22,'pending':14,'operator':119,'auth':18,'main-workflow':33,'mintrud-permission':14}
FILES={'creation':'frdo_batch_creation','submission':'frdo_submission_fence','results':'frdo_selected_results','download':'frdo_batch_download','navigation':'registry_batch_navigation','pending':'frdo_pending_storage','operator':'frdo_operator_workflow','auth':'frdo_auth_session','main-workflow':'frdo_main_workflow','mintrud-permission':'mintrud_permission_state'}

def verify_unit(log):
    counts={key:int(value) for key,value in re.findall(r'(?:#|ℹ)\s+(tests|pass|fail|skipped|cancelled)\s+(\d+)',log)}
    if counts.get('pass',0)<120 or counts.get('tests')!=counts.get('pass') or any(counts.get(k,1)!=0 for k in ['fail','skipped','cancelled']):
        raise ValueError('Unit tests missing, failed, skipped or cancelled: '+str(counts))
    return counts

def verify_browser(folder,name,log):
    proof=json.loads((folder/'browser-evidence.json').read_text(encoding='utf-8'))
    checks=proof.get('checks',[])
    if len(checks)<BROWSERS[name] or not re.search(r'PASS\s+'+str(len(checks))+r'\s+(?:browser )?checks',log):
        raise ValueError('Missing browser execution proof: '+name)
    runs=proof.get('runs',[proof])
    if any(run.get('errors',[]) or run.get('unexpected',[]) for run in runs):raise ValueError('Browser errors or unexpected requests')
    if name=='operator' and (proof.get('completeOperatorCycle') is not True or len(runs)<23):raise ValueError('Operator cycle missing')
    if not checks or any(not isinstance(c,str) or not c.strip() for c in checks):raise ValueError('Empty browser checks')
    if name=='main-workflow' and proof.get('completeMainWorkflow') is not True:raise ValueError('Main workflow incomplete')
    if name=='mintrud-permission' and proof.get('writes')!=[]:raise ValueError('Forbidden writes in permission fixture')
    return len(checks)

def run(out,name,command,cwd,env,limit):
    log=out/(name+'.log')
    with log.open('wb') as stream:
        child=subprocess.Popen(command,cwd=cwd,env=env,stdout=stream,stderr=subprocess.STDOUT,start_new_session=os.name!='nt')
        try:code=child.wait(timeout=limit)
        except subprocess.TimeoutExpired:
            if os.name=='nt':subprocess.run(['taskkill','/PID',str(child.pid),'/T','/F'],stdout=stream,stderr=subprocess.STDOUT)
            else:os.killpg(child.pid,signal.SIGKILL)
            child.wait();code=124
    (out/(name+'-exit.json')).write_text(json.dumps({'exit':code,'command':command,'timeout_seconds':limit}),encoding='utf-8')
    if code:raise RuntimeError(name+' failed: exit '+str(code)+'; see '+str(log))
    return log.read_text(encoding='utf-8',errors='replace')

def verify_unit_suites(folder):
    spec=importlib.util.spec_from_file_location('unit_runner',ROOT/'scripts/check_frdo_batch_creation.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
    proof=json.loads((folder/'unit-execution.json').read_text(encoding='utf8'))
    names=[row['name'] for row in proof['suites']]
    if proof.get('passed') is not True or names!=module.NODE_SUITES:raise ValueError('Mandatory suite set missing or reordered')
    for row in proof['suites']:
        source=ROOT/'frontend/tests'/(row['name']+'.test.mjs')
        if row['exit']!=0 or row['source_sha256']!=hashlib.sha256(source.read_bytes()).hexdigest():raise ValueError('Suite execution/source mismatch')
        log=(folder/(row['name']+'.log')).read_text(encoding='utf8');module.verify_cases(row['name'],log);counts=module.counters(log)
        if counts!=row['counts']:raise ValueError('Counters do not match actual log')
    return names

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--evidence',required=True);args=parser.parse_args()
    out=Path(args.evidence).resolve();out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):raise RuntimeError('Evidence directory must be empty: '+str(out))
    env={**os.environ,'PYTHONDONTWRITEBYTECODE':'1','PYTHONUTF8':'1','UI_BUILD_DIR':str(out/'build'),'UNIT_EVIDENCE_DIR':str(out/'unit-suites')}
    result={'passed':False,'browser_counts':{},'failures':{}}
    try:
        run(out,'secret-scan',[sys.executable,'scripts/secret_scan.py'],ROOT,env,90)
        run(out,'secret-scan-contract',[sys.executable,'scripts/test_secret_scan.py'],ROOT,env,90)
        # Scan only git-listed paths, preserving untracked sources and avoiding node_modules/build.
        paths=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=ROOT).decode('utf8').split('\0')
        for path in filter(None,paths):
            file=ROOT/path
            if file.is_file():
                data=file.read_bytes()
                if re.search(rb'^(<<<<<<< |=======\r?$|>>>>>>> )',data,re.M):raise ValueError('Conflict marker: '+path)
        run(out,'diff-check',['git','diff','--check'],ROOT,env,30)
        run(out,'build',['npm.cmd' if os.name=='nt' else 'npm','run','build','--','--outDir',str(out/'build')],ROOT/'frontend',env,180)
        log=run(out,'unit',[sys.executable,'scripts/check_frdo_batch_creation.py'],ROOT,env,600)
        result['unit']=verify_unit(log);result['unit_suites']=verify_unit_suites(out/'unit-suites')
        for name in BROWSERS:
            folder=out/name;folder.mkdir();env['UI_EVIDENCE_DIR']=str(folder)
            command=[sys.executable,'scripts/check_frdo_operator_workflow.py'] if name=='operator' else ['node','tests/'+FILES[name]+'.browser.mjs']
            cwd=ROOT if name=='operator' else ROOT/'frontend'
            try:
                log=run(out,name,command,cwd,env,270 if name=='operator' else 180)
                result['browser_counts'][name]=verify_browser(folder,name,log)
            except (RuntimeError,ValueError,OSError) as exc:
                result['failures'][name]=str(exc)
        if result['failures']:raise RuntimeError('Mandatory browser suites failed: '+', '.join(result['failures']))
        result['passed']=True
        print('Registry CI PASS: unit='+str(result['unit']['pass'])+' browser='+str(sum(result['browser_counts'].values())))
    finally:(out/'execution-proof.json').write_text(json.dumps(result,indent=2),encoding='utf8')
if __name__=='__main__':main()
