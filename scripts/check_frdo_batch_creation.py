"""Bounded per-suite synthetic Node runner with real execution receipts."""
from pathlib import Path
import hashlib,json,os,re,subprocess,sys
ROOT=Path(__file__).resolve().parents[1]
NODE_SUITES=['frdo_browser_runtime','frdo_batch_creation','frdo_selected_submission','frdo_submission_fence','frdo_result_fence','frdo_selected_results','frdo_batch_download','registry_batch_card','registry_batch_navigation','registry_presentation','frdo_ci_config','frdo_main_integration','m1_export_access','admin_mintrud_access','mintrudProtocolModeRouting','mintrudProtocolWorkspaceDeepLink','adminPostLoginDestination']
REQUIRED_CASES={'frdo_main_integration': ['permission guard rejects unknown/write denied false', 'permission guard rejects unknown/write denied null', 'permission guard rejects unknown/write denied undefined', 'read remains available with no write permission', 'server permission revocation denies before POST', 'permission loss while permission GET waits prevents POST', 'actor change while permission GET waits prevents POST', 'permission rejection never reaches write API', 'read then permission revocation rejects subsequent write', 'verified permission allows exactly one write', 'recommended protocols use existing route and retain ambiguous choices', 'unconfirmed protocol assignment refuses navigation {}', 'protocol lookup rechecks permission and owner after await'], 'frdo_submission_fence': ['reservation is synchronous and restored by another owner', 'unavailable and corrupt storage fail closed'], 'frdo_result_fence': ['unchanged, wrong UUID/registry, conflicting, duplicate, missing date retain fence', 'unavailable storage refuses operation', 'corrupt journal cannot be reset by GET'], 'frdo_batch_download': ['duplicate request locked, independent batch and cleanup'], 'frdo_batch_creation': ['approved required vocational FRDO candidate preserved']}
def verify_cases(name,log):
    for case in REQUIRED_CASES.get(name,[]):
        if not re.search(r'^(?:ok \d+ - |✔ )'+re.escape(case)+r'(?: \(|$)',log,re.M):raise ValueError('Mandatory protective case missing: '+case)

def counters(log):
    result={k:int(v) for k,v in re.findall(r'(?:#|ℹ)\s+(tests|pass|fail|skipped|cancelled)\s+(\d+)',log)}
    if result.get('tests',0)<1 or result.get('tests')!=result.get('pass') or any(result.get(k,1)!=0 for k in ['fail','skipped','cancelled']):raise ValueError('Incomplete/failed/skipped unit suite')
    return result

def main():
    out=Path(os.environ['UNIT_EVIDENCE_DIR']).resolve();out.mkdir(parents=True,exist_ok=True)
    if any(out.iterdir()):raise RuntimeError('Unit evidence must be empty')
    proof={'suites':[],'passed':False};total=0
    try:
        for name in NODE_SUITES:
            source=ROOT/'frontend/tests'/(name+'.test.mjs');command=['node','--test','--test-timeout=20000',str(source)]
            run=subprocess.run(command,cwd=ROOT/'frontend',capture_output=True,timeout=60)
            (out/(name+'.log')).write_bytes(run.stdout+run.stderr)
            row={'name':name,'exit':run.returncode,'source_sha256':hashlib.sha256(source.read_bytes()).hexdigest()};proof['suites'].append(row)
            if run.returncode:raise RuntimeError('Unit failed: '+name)
            log=(run.stdout+run.stderr).decode('utf8',errors='replace');verify_cases(name,log);row['counts']=counters(log);total+=row['counts']['pass']
        proof['passed']=True
        print(f'# tests {total}\n# pass {total}\n# fail 0\n# skipped 0\n# cancelled 0')
    finally:(out/'unit-execution.json').write_text(json.dumps(proof,indent=2),encoding='utf8')
if __name__=='__main__':main()
