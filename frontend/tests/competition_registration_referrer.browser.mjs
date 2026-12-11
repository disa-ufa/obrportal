import {readFile,writeFile} from 'node:fs/promises';
import {resolve,extname} from 'node:path';
import {chromium,browserPath} from './frdo_browser_runtime.mjs';
const base='http://127.0.0.1:18082',build=resolve(process.env.UI_BUILD_DIR||'work/reg3b-dist');
const browser=await chromium.launch({headless:true,executablePath:browserPath});
const results=[];
try{
 for(const path of ['set-password','reset-password']){
  const c=await browser.newContext({serviceWorkers:'block'});let leaked=0,external=0;
  await c.route('**/*',async r=>{const q=r.request(),u=new URL(q.url());if(u.origin!==base){external++;return r.abort();}if((q.headers()['referer']||'').includes('REG3B_PRIVACY_SYNTHETIC'))leaked++;
   if(u.pathname.startsWith('/api/'))return r.fulfill({contentType:'application/json',body:JSON.stringify(u.pathname.endsWith('/registration-status')?{enabled:true}:{})});
   const f=resolve(build,u.pathname.startsWith('/assets/')?'.'+u.pathname:'index.html');return r.fulfill({contentType:({'.js':'text/javascript','.css':'text/css','.html':'text/html'})[extname(f)]||'application/octet-stream',body:await readFile(f)});
  });
  const p=await c.newPage();await p.goto(base+'/distant-teacher/'+path+'?token=REG3B_PRIVACY_SYNTHETIC_VALUE');await p.getByTestId('competition-'+path+'-page').waitFor();await p.waitForURL(base+'/distant-teacher/'+path);results.push({page:path,requests_with_token_in_referer:leaked,external_requests:external});await c.close();
 }
}finally{await browser.close();}
const result=results.every(x=>x.requests_with_token_in_referer===0&&x.external_requests===0)?'PASS':'FAIL';
await writeFile(resolve(process.env.UI_EVIDENCE_DIR||'outputs',process.env.PRIVACY_EVIDENCE||'REG3B-referrer-checks.json'),JSON.stringify({result,kind:'isolated mocks; initial asset requests and API calls, no real token or backend requests',checks:results},null,2));
console.log(JSON.stringify({result,checks:results}));

if(result!=="PASS")process.exitCode=1;
