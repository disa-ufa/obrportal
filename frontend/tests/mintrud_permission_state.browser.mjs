import assert from 'node:assert/strict';
import {preview} from 'vite';
import {chromium,browserPath} from './frdo_browser_runtime.mjs';
import {writeFile,mkdir} from 'node:fs/promises';
import {resolve} from 'node:path';
const out=process.env.UI_EVIDENCE_DIR;await mkdir(out,{recursive:true});
const server=await preview({build:{outDir:process.env.UI_BUILD_DIR},preview:{host:'127.0.0.1',port:4195,strictPort:true}});
const browser=await chromium.launch({headless:true,executablePath:browserPath});const context=await browser.newContext({serviceWorkers:'block'});
const checks=[],errors=[],writes=[];let allow=true,hold=false,release;const base='http://127.0.0.1:4195';
const row={id:'11111111-1111-4111-8111-111111111111',registry:'mintrud',status:'ready',applicability_decision:'required',regulatory_program_type:'vocational_training',user_full_name:'Synthetic',user_id:'synthetic-user',course_id:'synthetic-course',course_title:'Synthetic course',readiness_errors:[]};
const check=(ok,name)=>{assert.ok(ok,name);checks.push(name)};
await context.addInitScript(()=>{if(location.pathname==='/admin/registries'&&!sessionStorage.getItem('obrportal_access_token'))sessionStorage.setItem('obrportal_access_token','synthetic-A')});
await context.route('**/*',async route=>{
 const request=route.request(),url=new URL(request.url()),p=url.pathname;
 if(url.origin!==base)return route.abort();
 if(!p.startsWith('/api/')&&p!=='/health')return route.continue();
 const json=(data,status=200)=>route.fulfill({status,contentType:'application/json',body:JSON.stringify(data)});
 if(request.method()!=='GET'){writes.push(p);return json({detail:'writes forbidden in this fixture'},409)}
 if(p.endsWith('/auth/me'))return json({id:'synthetic-user',roles:[{code:'admin'}]});
 if(p.endsWith('/me/permissions')){if(hold){hold=false;await new Promise(r=>release=r)}return json({mintrud:{read:true,write:allow}})}
 if(p.endsWith('/courses'))return json([{id:'synthetic-course',title:'Synthetic course',mintrud_requirement_mode:'required',frdo_requirement_mode:'required'}]);
 if(p.includes('/courses/'))return json({id:'synthetic-course',mintrud_requirement_mode:'required',frdo_requirement_mode:'required'});
 if(p.endsWith('/obligations'))return json(p.includes('/mintrud/')?[row]:[]);
 if(p.includes('/protocol-drafts/by-obligation/'))return json({protocols:[{id:'22222222-2222-4222-8222-222222222222',protocol_number:'SYN'}]});
 if(p.includes('/catalog'))return json({items:[],total:0,offset:0});
 return json([]);
});
const page=await context.newPage();page.on('pageerror',e=>errors.push(e.message));
const main=()=>page.locator('[data-testid="admin-registries-page"]:visible');
try{
 await page.goto(base+'/admin/registries?registry=mintrud&registryView=work&mintrudView=learners');
 const search=main().locator('input[placeholder]').first();await search.waitFor();await search.fill('Synthetic filter');
 await page.getByRole('button',{name:'ФРДО',exact:true}).filter({visible:true}).first().click();
 await page.getByRole('button',{name:'Минтруд',exact:true}).filter({visible:true}).first().click();
 check(await search.inputValue()==='Synthetic filter','Mintrud filter survives registry round trip');
 allow=false;await page.evaluate(()=>window.dispatchEvent(new Event('focus')));
 const recommended=page.getByRole('button',{name:'Открыть связанный протокол',exact:true}).filter({visible:true});
 await recommended.waitFor();await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent==='Открыть связанный протокол'&&b.disabled));
 check(await recommended.isDisabled(),'readonly cannot open write-only protocol action');check(writes.length===0,'readonly sends no writes');
 allow=true;await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await recommended.waitFor();await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent==='Открыть связанный протокол'&&!b.disabled));
 await recommended.click();
 const verifiedLink=page.getByRole('link',{name:/Протокол SYN/}).filter({visible:true});await verifiedLink.waitFor();
 check(await verifiedLink.getAttribute('href')==='/admin/knowledge-protocols/22222222-2222-4222-8222-222222222222','verified protocol uses existing legacy route');
 check(await verifiedLink.getAttribute('target')==='_blank','protocol opens separately preserving registry context');
 const popupPromise=page.waitForEvent('popup');await verifiedLink.click();const popup=await popupPromise;await popup.waitForURL('**/admin/knowledge-protocols/22222222-2222-4222-8222-222222222222');check(await popup.evaluate(()=>sessionStorage.getItem('obrportal_access_token'))==='synthetic-A','protocol tab retains current session without URL token');check(await popup.evaluate(()=>window.opener===null),'protocol tab has no opener');await popup.close();
 check(await search.inputValue()==='Synthetic filter','return from protocol preserves filter in registry tab');
 hold=true;await page.getByRole('button',{name:'Утвердить',exact:true}).filter({visible:true}).click();
 for(let i=0;i<100&&!release;i++)await new Promise(r=>setTimeout(r,20));check(typeof release==='function','write awaits fresh permission response');allow=false;release();release=null;
 await page.getByTestId('admin-registries-error').filter({visible:true}).waitFor();check(writes.length===0,'revocation during permission GET prevents POST');
 allow=true;await page.evaluate(()=>window.dispatchEvent(new Event('focus')));await page.waitForFunction(()=>[...document.querySelectorAll('button')].some(b=>b.textContent==='Открыть связанный протокол'&&!b.disabled));
 hold=true;await page.getByRole('button',{name:'Утвердить',exact:true}).filter({visible:true}).click();for(let i=0;i<100&&!release;i++)await new Promise(r=>setTimeout(r,20));check(typeof release==='function','second write awaits permissions');
 await page.evaluate(()=>{sessionStorage.setItem('obrportal_access_token','synthetic-B');window.dispatchEvent(new Event('obrportal-auth-change'))});release();release=null;
 await page.waitForFunction(()=>[...document.querySelectorAll('[data-testid="admin-registries-page"] input[placeholder]')].every(e=>e.value!=='Synthetic filter'));
 check(writes.length===0,'actor change while permission GET prevents POST');check(await main().locator('input[placeholder]').first().inputValue()==='','new session has no old filter');
 check(errors.length===0,'no browser page errors');
}finally{if(release)release();await writeFile(resolve(out,'browser-evidence.json'),JSON.stringify({checks,errors,writes},null,2));await context.close();await browser.close();await server.httpServer.close()}
console.log('PASS '+checks.length+' checks');
